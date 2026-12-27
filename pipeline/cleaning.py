"""Step B: apply the cleaning rules. Results go to the temporary `clean` schema.

Each table gets one pass. A row is given the FIRST problem that applies to it,
in the order written in the CASE. Rows with a problem go to `rejected`; the
rest go to the clean tables with proper types.
"""
from pathlib import Path

from pipeline.drug_names import generic_name

UNITS_FILE = Path(__file__).parent.parent / "reference" / "lab_units.csv"
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?(Z|[+-]\d{2}:?\d{2})?)?$"


def as_date(column: str) -> str:
    """SQL: calendar date as written, or NULL if it is not a real date."""
    return (
        f"CASE WHEN regexp_matches({column}, '{DATE_PATTERN}') "
        f"THEN TRY_CAST(substr({column}, 1, 10) AS DATE) END"
    )


def clean_all(con, today) -> None:
    con.execute("CREATE SCHEMA clean")
    # Age in completed years: year difference, minus 1 if the birthday is still to come.
    con.execute("""CREATE MACRO completed_years(born, day) AS
        year(day) - year(born) - (strftime(day, '%m%d') < strftime(born, '%m%d'))::INT""")
    con.execute("CREATE TABLE changes (source_file TEXT, rule TEXT, effect TEXT, n BIGINT)")
    con.execute("CREATE TABLE settings AS SELECT ?::DATE AS today", [today])
    clean_patients(con)
    clean_conditions(con)
    clean_medications(con)
    clean_observations(con)


def _split(con, table: str, columns: str) -> None:
    """Send rows of `checked` to the reject log or to the clean tables."""
    con.execute(
        f"INSERT INTO rejected SELECT '{table}.csv', row_number, problem FROM checked WHERE problem IS NOT NULL"
    )
    con.execute(f"CREATE TABLE clean.{table} AS SELECT {columns} FROM checked WHERE problem IS NULL")


def _note(con, table: str, rule: str, effect: str, condition: str) -> None:
    """Count accepted rows that a rule changed or flagged."""
    con.execute(
        f"INSERT INTO changes SELECT '{table}.csv', '{rule}', '{effect}', count(*) "
        f"FROM checked WHERE problem IS NULL AND ({condition})"
    )


def _copy_number(con, table: str) -> str:
    """SQL: 1 for the first of several fully identical rows, 2 for the next..."""
    names = [r[0] for r in con.execute(f"DESCRIBE raw_{table}").fetchall() if r[0] != "row_number"]
    every_column = ", ".join(f'r."{n}"' for n in names)
    return f"row_number() OVER (PARTITION BY {every_column} ORDER BY r.row_number)"


# Problems shared by conditions, medications and observations.
def _event_problems(date_column: str) -> str:
    return f"""
        WHEN nullif(PATIENT, '') IS NULL THEN 'missing_patient_id'
        WHEN NOT patient_listed THEN 'unknown_patient'
        WHEN birth_date IS NULL THEN 'patient_was_rejected'
        WHEN nullif(CODE, '') IS NULL THEN 'missing_code'
        WHEN nullif({date_column}, '') IS NULL THEN 'missing_date'
        WHEN event_date IS NULL THEN 'invalid_date'
        WHEN event_date < birth_date THEN 'date_before_birth'
        WHEN event_date > (SELECT today FROM settings) THEN 'date_in_future'
    """


def _event_source(con, table: str, date_column: str) -> str:
    """SQL: raw rows joined to their patient, with the date already read."""
    return f"""
        SELECT r.*, p.birth_date, p.death_date,
               r.PATIENT IN (SELECT Id FROM raw_patients) AS patient_listed,
               {as_date('r.' + date_column)} AS event_date,
               {_copy_number(con, table)} AS copy_number
        FROM raw_{table} r LEFT JOIN clean.patients p ON p.patient_id = r.PATIENT
    """


def clean_patients(con) -> None:
    con.execute(f"""
        CREATE OR REPLACE TABLE checked AS
        WITH dated AS (
            SELECT *, {as_date('BIRTHDATE')} AS birth_date, {as_date('DEATHDATE')} AS death_read,
                   {_copy_number(con, 'patients')} AS copy_number
            FROM raw_patients r
        ), judged AS (
            SELECT *, CASE
                WHEN nullif(Id, '') IS NULL THEN 'missing_patient_id'
                WHEN nullif(BIRTHDATE, '') IS NULL THEN 'missing_date'
                WHEN birth_date IS NULL THEN 'invalid_date'
                WHEN birth_date > (SELECT today FROM settings) THEN 'date_in_future'
                WHEN copy_number > 1 THEN 'exact_duplicate'
            END AS first_problem
            FROM dated
        )
        SELECT *, death_read >= birth_date AS death_ok,
               coalesce(first_problem, CASE WHEN row_number() OVER (
                   PARTITION BY Id, first_problem IS NULL ORDER BY row_number) > 1
                   THEN 'patient_id_used_twice' END) AS problem
        FROM judged
    """)
    # Names, addresses and ID numbers are here only so privacy.py can replace them.
    _split(con, "patients", """
        Id AS patient_id, birth_date, CASE WHEN death_ok THEN death_read END AS death_date,
        nullif(GENDER, '') AS gender, nullif(RACE, '') AS race, nullif(ETHNICITY, '') AS ethnicity,
        nullif(trim(FIRST || ' ' || LAST), '') AS name, nullif(ADDRESS, '') AS address,
        nullif(SSN, '') AS ssn, nullif(DRIVERS, '') AS drivers, nullif(PASSPORT, '') AS passport
    """)
    _note(con, "patients", "unusable_death_date_cleared", "changed", "DEATHDATE <> '' AND death_ok IS NOT TRUE")


def clean_conditions(con) -> None:
    con.execute(f"""
        CREATE OR REPLACE TABLE checked AS
        SELECT *, {as_date('STOP')} AS stop_date, CASE {_event_problems('START')}
            WHEN copy_number > 1 THEN 'exact_duplicate' END AS problem
        FROM ({_event_source(con, 'conditions', 'START')})
    """)
    _split(con, "conditions", """
        PATIENT AS patient_id, nullif(ENCOUNTER, '') AS encounter_id, CODE AS code,
        DESCRIPTION AS description, event_date AS start_date, stop_date,
        coalesce(event_date > death_date, false) AS after_death
    """)
    _note(con, "conditions", "blank_stop_kept_as_ongoing", "kept", "coalesce(STOP, '') = ''")
    _note(con, "conditions", "unreadable_stop_date_cleared", "changed", "STOP <> '' AND stop_date IS NULL")
    _note(con, "conditions", "stop_before_start", "flagged", "stop_date < event_date")
    _note(con, "conditions", "dated_after_death", "flagged", "event_date > death_date")


def clean_medications(con) -> None:
    names = [r[0] for r in con.execute(
        "SELECT DISTINCT DESCRIPTION FROM raw_medications WHERE DESCRIPTION <> ''").fetchall()]
    con.execute("CREATE TABLE drug_names (description TEXT, generic TEXT)")
    if names:
        con.executemany("INSERT INTO drug_names VALUES (?, ?)", [(n, generic_name(n)) for n in names])
    con.execute(f"""
        CREATE OR REPLACE TABLE checked AS
        WITH judged AS (
            SELECT e.*, d.generic, {as_date('STOP')} AS stop_date, CASE {_event_problems('START')}
                WHEN d.generic IS NULL THEN 'missing_drug_name'
                WHEN copy_number > 1 THEN 'exact_duplicate' END AS problem
            FROM ({_event_source(con, 'medications', 'START')}) e
            LEFT JOIN drug_names d ON d.description = e.DESCRIPTION
        )
        -- Numbered among accepted rows only, so a rejected row never causes a flag.
        SELECT *, row_number() OVER (PARTITION BY PATIENT, START, CODE, problem IS NULL
                                     ORDER BY row_number) > 1 AS repeated
        FROM judged
    """)
    _split(con, "medications", """
        PATIENT AS patient_id, nullif(ENCOUNTER, '') AS encounter_id, CODE AS code,
        DESCRIPTION AS description, generic AS generic_name, event_date AS start_date, stop_date,
        completed_years(birth_date, event_date) AS age_at_start,
        coalesce(stop_date < event_date, false) AS stop_before_start,
        coalesce(event_date > death_date, false) AS after_death,
        repeated AS repeated_prescription
    """)
    _note(con, "medications", "timestamp_cut_to_date", "changed", "length(START) > 10")
    _note(con, "medications", "drug_name_made_generic", "changed", "generic <> DESCRIPTION")
    _note(con, "medications", "blank_stop_kept_as_ongoing", "kept", "coalesce(STOP, '') = ''")
    _note(con, "medications", "unreadable_stop_date_cleared", "changed", "STOP <> '' AND stop_date IS NULL")
    _note(con, "medications", "stop_before_start", "flagged", "stop_date < event_date")
    _note(con, "medications", "dated_after_death", "flagged", "event_date > death_date")
    _note(con, "medications", "same_patient_drug_and_start_time", "flagged", "repeated")


def clean_observations(con) -> None:
    # One line per test, unit and value range: how to reach the standard unit.
    con.execute(
        "CREATE TABLE unit_rules AS SELECT * FROM read_csv(?, header = true, columns = {"
        "'code': 'TEXT', 'unit_in': 'TEXT', 'value_from': 'DOUBLE', 'value_to': 'DOUBLE', "
        "'multiply': 'DOUBLE', 'add': 'DOUBLE', 'unit_out': 'TEXT', 'note': 'TEXT'})",
        [str(UNITS_FILE)],
    )
    con.execute(f"""
        CREATE OR REPLACE TABLE checked AS
        WITH events AS (
            SELECT *, TRY_CAST(VALUE AS DOUBLE) AS number,
                   CODE IN (SELECT code FROM unit_rules) AS known_test
            FROM ({_event_source(con, 'observations', 'DATE')})
        ), matched AS (
            SELECT e.*, u.unit_out, u.multiply, u."add" AS offset_,
                   (e.CODE, e.UNITS) IN (SELECT (code, unit_in) FROM unit_rules) AS known_unit
            FROM events e LEFT JOIN unit_rules u
              ON u.code = e.CODE AND u.unit_in = e.UNITS
             AND e.number >= coalesce(u.value_from, '-infinity'::DOUBLE)
             AND e.number <  coalesce(u.value_to, 'infinity'::DOUBLE)
        )
        SELECT *, CASE {_event_problems('DATE')}
            WHEN nullif(VALUE, '') IS NULL THEN 'missing_value'
            WHEN (known_test OR TYPE = 'numeric') AND (number IS NULL OR NOT isfinite(number))
                THEN 'value_not_a_number'
            WHEN known_test AND nullif(UNITS, '') IS NULL THEN 'missing_unit'
            WHEN known_test AND NOT coalesce(known_unit, false) THEN 'unit_not_recognised'
            WHEN known_test AND unit_out IS NULL THEN 'value_impossible_for_unit'
            WHEN copy_number > 1 THEN 'exact_duplicate' END AS problem
        FROM matched
    """)
    _split(con, "observations", """
        PATIENT AS patient_id, nullif(ENCOUNTER, '') AS encounter_id, CODE AS code,
        DESCRIPTION AS description, event_date AS date,
        CASE WHEN known_test THEN number * multiply + offset_
             WHEN TYPE = 'numeric' THEN number END AS value,
        CASE WHEN NOT known_test AND TYPE IS DISTINCT FROM 'numeric' THEN VALUE END AS text_value,
        coalesce(unit_out, nullif(UNITS, '')) AS unit,
        coalesce(event_date > death_date, false) AS after_death
    """)
    _note(con, "observations", "timestamp_cut_to_date", "changed", "length(DATE) > 10")
    _note(con, "observations", "unit_label_corrected", "changed",
          "unit_out <> UNITS AND multiply = 1 AND offset_ = 0")
    _note(con, "observations", "value_converted_to_standard_unit", "changed",
          "unit_out <> UNITS AND (multiply <> 1 OR offset_ <> 0)")
    _note(con, "observations", "blank_encounter_kept", "kept", "coalesce(ENCOUNTER, '') = ''")
    _note(con, "observations", "blank_unit_on_text_result_kept", "kept", "coalesce(UNITS, '') = ''")
    _note(con, "observations", "numeric_test_missing_from_unit_table", "flagged",
          "NOT known_test AND TYPE = 'numeric'")
    _note(con, "observations", "dated_after_death", "flagged", "event_date > death_date")
