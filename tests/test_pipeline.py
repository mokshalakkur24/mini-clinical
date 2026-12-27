"""Tests on made-up patients only. Run with:  python -m pytest"""
import csv
import sys
from datetime import date
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
from pipeline.api import RESEARCH_FILTERS, find_patients
from pipeline.drug_names import generic_name
from pipeline.loading import InputError
from pipeline.privacy import PrivacyError, load_key
from pipeline.research import safe_count
from run import run_pipeline

METFORMIN = "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"
START = "2010-06-15T08:00:00Z"
KEY = "test-key-" * 5


class Clinic:
    """A tiny made-up data folder. `person` adds someone who should be counted."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.patients, self.conditions, self.medications, self.observations = [], [], [], []

    def person(self, pid, birth="1960-01-01", diagnosis="44054006", drug=METFORMIN, start=START,
               lab_date="2011-01-01T08:00:00Z", value="6.5", unit="%"):
        self.patients.append([pid, birth, "", "white", "nonhispanic", "F",
                              f"First-{pid}", "Last", f"1 {pid} Street", f"999-{pid}", f"S99-{pid}", ""])
        self.conditions.append(["2005-01-01", "", pid, "e1", diagnosis, "Diabetes"])
        self.medications.append([start, "", pid, "e1", "860975", drug])
        self.lab(pid, lab_date, value, unit)

    def lab(self, pid, when, value, unit="%"):
        self.observations.append([when, pid, "e1", "4548-4", "HbA1c", value, unit, "numeric"])

    def run(self, key=KEY):
        headers = {
            "patients": ["Id", "BIRTHDATE", "DEATHDATE", "RACE", "ETHNICITY", "GENDER",
                         "FIRST", "LAST", "ADDRESS", "SSN", "DRIVERS", "PASSPORT"],
            "conditions": ["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"],
            "medications": ["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"],
            "observations": ["DATE", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION", "VALUE", "UNITS", "TYPE"],
        }
        for table, header in headers.items():
            with open(self.folder / f"{table}.csv", "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerows([header, *getattr(self, table)])
        self.out = self.folder / "out"
        return run_pipeline(self.folder, self.out, key, today=date(2026, 12, 27))

    def reasons(self):
        with open(self.out / "rejected_rows.csv", encoding="utf-8") as f:
            return [(r["source_file"], int(r["row_number"]), r["reason"]) for r in csv.DictReader(f)]

    def query(self, sql):
        with duckdb.connect(str(self.out / "clinical.duckdb"), read_only=True) as con:
            return con.execute(sql).fetchall()


@pytest.fixture
def clinic(tmp_path):
    c = Clinic(tmp_path)
    c.person("base")  # always counted, so every expected answer below is 1 or 2
    return c


@pytest.mark.parametrize("details, counted", [
    (dict(birth="1992-06-15"), True),                      # 18th birthday is the start date
    (dict(birth="1992-06-16"), False),                     # one day short of 18
    (dict(diagnosis="38341003"), False),                   # no diabetes
    (dict(drug="Aspirin 81 MG Oral Tablet"), False),       # no metformin
    (dict(drug="Sitagliptin 50 MG / Metformin hydrochloride 500 MG Oral Tablet"), True),
    (dict(value="5.7"), False),                            # not above 5.7
    (dict(value="5.8"), True),
    (dict(lab_date="2010-06-15T23:00:00Z"), False),        # later that same day
    (dict(lab_date="2010-06-16T00:00:00Z"), True),         # next day
    (dict(value="48", unit="mmol/mol"), True),             # 6.5% once converted
    (dict(value="30", unit="mmol/mol"), False),            # 4.9% once converted
])
def test_research_question(clinic, details, counted):
    clinic.person("extra", **details)
    assert clinic.run() == (2 if counted else 1)
    # The API filters must agree with the research query in every one of these cases.
    with duckdb.connect(str(clinic.out / "clinical.duckdb"), read_only=True) as con:
        assert len(find_patients(con, **RESEARCH_FILTERS)) == (2 if counted else 1)


def test_earliest_metformin_date_is_used(clinic):
    clinic.person("extra", lab_date="2010-01-01T00:00:00Z")
    clinic.medications.append(["2009-01-01T00:00:00Z", "", "extra", "e1", "860975", METFORMIN])
    assert clinic.run() == 2


@pytest.mark.parametrize("lab, reason", [
    (("base", "2011-02-30T00:00:00Z", "9"), "invalid_date"),
    (("base", "2011-02-03 nonsense", "9"), "invalid_date"),
    (("base", "", "9"), "missing_date"),
    (("base", "1950-01-01T00:00:00Z", "9"), "date_before_birth"),
    (("base", "2090-01-01T00:00:00Z", "9"), "date_in_future"),
    (("ghost", "2011-02-03T00:00:00Z", "9"), "unknown_patient"),
    (("", "2011-02-03T00:00:00Z", "9"), "missing_patient_id"),
    (("base", "2011-02-03T00:00:00Z", ""), "missing_value"),
    (("base", "2011-02-03T00:00:00Z", "high"), "value_not_a_number"),
    (("base", "2011-02-03T00:00:00Z", "nan"), "value_not_a_number"),
    (("base", "2011-02-03T00:00:00Z", "9", ""), "missing_unit"),
    (("base", "2011-02-03T00:00:00Z", "9", "mg/dL"), "unit_not_recognised"),
    (("base", "2011-02-03T00:00:00Z", "48", "%"), "value_impossible_for_unit"),
    (("base", "2011-01-01T08:00:00Z", "6.5"), "exact_duplicate"),
])
def test_bad_lab_rows_are_logged_with_a_reason(clinic, lab, reason):
    clinic.lab(*lab)
    assert clinic.run() == 1
    assert clinic.reasons() == [("observations.csv", 2, reason)]


def test_row_with_missing_column_is_logged(clinic):
    clinic.conditions.insert(0, ["2005-01-01", "base"])
    clinic.run()
    assert clinic.reasons() == [("conditions.csv", 1, "wrong_number_of_columns")]


def test_patient_with_bad_birth_date_is_rejected_with_their_records(clinic):
    clinic.person("extra", birth="1960-13-01")
    assert clinic.run() == 1
    assert {r[2] for r in clinic.reasons()} == {"invalid_date", "patient_was_rejected"}


def test_second_row_for_same_patient_id_is_rejected(clinic):
    clinic.patients.append(["base", "2009-01-01", "", "white", "nonhispanic", "F", "Other", "Last", "", "", "", ""])
    assert clinic.run() == 1
    assert clinic.reasons() == [("patients.csv", 2, "patient_id_used_twice")]


def test_no_names_or_ids_in_reports(clinic):
    clinic.lab("ghost-id", "bad", "9")
    clinic.run()
    text = "".join((clinic.out / f).read_text() for f in ("rejected_rows.csv", "rule_report.csv"))
    assert "ghost-id" not in text and "base" not in text and "First-" not in text


def test_globulin_label_is_fixed_but_true_values_are_converted(clinic):
    for value in ("2.7", "27"):
        clinic.observations.append(["2011-01-01T08:00:00Z", "base", "e1", "10834-0", "Globulin", value, "g/L", "numeric"])
    clinic.run()
    rows = clinic.query("SELECT round(value, 3), unit FROM observations WHERE code = '10834-0'")
    assert rows == [(2.7, "g/dL")] * 2


def test_missing_file_gives_a_clear_message(tmp_path):
    with pytest.raises(InputError, match="patients.csv"):
        run_pipeline(tmp_path, tmp_path / "out", KEY)


@pytest.mark.parametrize("description, expected", [
    (METFORMIN, "metformin"),
    ("Acetaminophen 325 MG / HYDROcodone Bitartrate 7.5 MG Oral Tablet", "acetaminophen / hydrocodone"),
    ("Acetaminophen/Hydrocodone", "acetaminophen / hydrocodone"),
    ("NDA020503 200 ACTUAT Albuterol 0.09 MG/ACTUAT Metered Dose Inhaler", "albuterol"),
    ("Yaz 28 Day Pack", "drospirenone / ethinyl estradiol"),
    ("Sodium Chloride 9 MG/ML Injectable Solution", "sodium chloride"),
])
def test_generic_names(description, expected):
    assert generic_name(description) == expected


def test_small_counts_are_withheld():
    assert "9" not in safe_count(9)
    assert safe_count(10) == "10 patients"


def test_no_original_detail_reaches_the_store(clinic):
    clinic.person("someone")
    clinic.run()
    stored = "".join(str(clinic.query(f"SELECT * FROM {t}"))
                     for t in ("patients", "conditions", "medications", "observations"))
    for original in ("base", "someone", "First-", "Last", "Street", "999-", "S99-", "'e1'"):
        assert original not in stored


def test_made_up_ids_are_stable_and_depend_on_the_key(clinic):
    ids = []
    for key in (KEY, KEY, "another-key-" * 4):
        clinic.run(key)
        ids.append(clinic.query("SELECT patient_id, name_id, address_id FROM patients"))
    assert ids[0] == ids[1] != ids[2]


def test_every_date_of_a_patient_moves_by_the_same_amount(clinic):
    clinic.run()
    ((born, diagnosed, treated, tested),) = clinic.query("""
        SELECT birth_date, c.start_date, m.start_date, o.date FROM patients
        JOIN conditions c USING (patient_id) JOIN medications m USING (patient_id)
        JOIN observations o USING (patient_id)""")
    moved = {date(1960, 1, 1) - born, date(2005, 1, 1) - diagnosed,
             date(2010, 6, 15) - treated, date(2011, 1, 1) - tested}
    assert len(moved) == 1 and 1 <= moved.pop().days <= 365


def test_age_limit_survives_shifting_for_any_shift(clinic):
    for i in range(60):  # 60 people who turn 18 that day, each with their own shift
        clinic.person(f"adult{i}", birth="1992-06-15")
        clinic.person(f"minor{i}", birth="1992-06-16")
    assert clinic.run() == 61


def test_run_stops_if_a_name_is_hidden_in_a_result(clinic):
    clinic.observations.append(["2011-01-01T08:00:00Z", "base", "e1", "x", "Note", "Seen by First-base Last", "", "text"])
    with pytest.raises(PrivacyError):
        clinic.run()
    assert not (clinic.out / "clinical.duckdb").exists()


def test_key_is_created_once_and_reused(tmp_path):
    path = tmp_path / "private" / "secret.key"
    assert load_key(path) == load_key(path)
