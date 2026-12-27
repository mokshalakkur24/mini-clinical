"""Step F: a query API that only ever returns counts, and the web page that uses it.

Two rules protect patients:
1. A count under 10 is refused. Zero gets the same reply, so a refusal never
   tells the caller whether anyone matched.
2. The difference guard refuses a query that, next to one already answered,
   would isolate a group of 1 to 9 people.
"""
import csv
from pathlib import Path
from threading import Lock
from typing import Annotated

import duckdb
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse

from pipeline.research import SMALLEST_COUNT
from pipeline.what_if import try_other_choices

PAGE = Path(__file__).parent / "page.html"
FILTERS = {"diagnosis", "drug", "min_age", "lab", "lab_above", "lab_below", "lab_after_drug"}
TOO_SMALL = f"Refused: fewer than {SMALLEST_COUNT} patients match."
TOO_CLOSE = "Refused: together with an earlier answer, this would isolate a small group of patients."

# The research question as API filters. Its answer is published with the project.
RESEARCH_FILTERS = {"diagnosis": "44054006", "drug": "metformin", "min_age": 18,
                    "lab": "4548-4", "lab_above": 5.7, "lab_after_drug": True}

# Each patient's first date on a drug, and their age that day.
FIRST_USE = """(SELECT patient_id, min(start_date) AS first_date, arg_min(age_at_start, start_date) AS age
                FROM medications WHERE list_contains(string_split(generic_name, ' / '), ?)
                GROUP BY patient_id)"""


class DifferenceGuard:
    """Remembers which patients were behind each answer, for all callers together."""

    def __init__(self, *published: frozenset[str]):
        self._answered: set[frozenset[str]] = set(published)
        self._lock = Lock()

    def allows(self, group: frozenset[str]) -> bool:
        with self._lock:
            if group in self._answered:
                return True  # the same group again reveals nothing new
            for earlier in self._answered:
                nested = group < earlier or earlier < group
                if nested and abs(len(group) - len(earlier)) < SMALLEST_COUNT:
                    return False
            self._answered.add(group)
            return True


def find_patients(con, diagnosis=None, drug=None, min_age=None, lab=None,
                  lab_above=None, lab_below=None, lab_after_drug=False) -> frozenset[str]:
    """Patients who match every filter given. Values are always bound, never pasted into SQL."""
    parts, values = [], []
    drug = drug.strip().lower() if drug else None
    if diagnosis:
        parts.append("SELECT patient_id FROM conditions WHERE code = ?")
        values.append(diagnosis)
    if drug:
        parts.append(f"SELECT patient_id FROM {FIRST_USE} WHERE age >= ?")
        values += [drug, min_age or 0]
    if lab:
        low = float("-inf") if lab_above is None else lab_above
        high = float("inf") if lab_below is None else lab_below
        if lab_after_drug:  # a later day, never the same day
            parts.append(f"SELECT o.patient_id FROM observations o JOIN {FIRST_USE} f USING (patient_id) "
                         "WHERE o.date > f.first_date AND o.code = ? AND o.value > ? AND o.value < ?")
            values += [drug, lab, low, high]
        else:
            parts.append("SELECT patient_id FROM observations WHERE code = ? AND value > ? AND value < ?")
            values += [lab, low, high]
    return frozenset(row[0] for row in con.execute(" INTERSECT ".join(parts), values).fetchall())


def list_choices(con) -> dict:
    """What the page can offer. Anything held by fewer than 10 patients is not listed."""
    def rows(sql):
        return [dict(zip(("value", "name", "unit"), r)) for r in con.execute(sql, [SMALLEST_COUNT]).fetchall()]
    return {
        "diagnoses": rows("""SELECT code, min(description) FROM conditions
                             GROUP BY code HAVING count(DISTINCT patient_id) >= ? ORDER BY 2"""),
        "drugs": rows("""SELECT generic_name, generic_name FROM medications
                         GROUP BY ALL HAVING count(DISTINCT patient_id) >= ? ORDER BY 1"""),
        "labs": rows("""SELECT code, min(description), min(unit) FROM observations WHERE value IS NOT NULL
                        GROUP BY code HAVING count(DISTINCT patient_id) >= ? ORDER BY 2"""),
    }


def summarise_files(report: Path) -> list[dict]:
    """Rows read and removed per file, from the rule report beside the store."""
    if not report.is_file():
        return []
    files: dict[str, dict] = {}
    with open(report, encoding="utf-8") as f:
        for line in csv.DictReader(f):
            entry = files.setdefault(line["source_file"], {"file": line["source_file"], "read": 0, "removed": 0,
                                                           "corrected": 0})
            if line["effect"] == "total":
                entry["read"] = int(line["rows"])
            elif line["effect"] == "rejected":
                entry["removed"] += int(line["rows"])
            elif line["rule"].startswith(("unit_label", "value_converted")):
                entry["corrected"] += int(line["rows"])
    return list(files.values())


def create_app(store: Path) -> FastAPI:
    app = FastAPI(title="Mini Clinical Data Platform", description="Counts only. Never individual records.")
    database = duckdb.connect(str(store), read_only=True)
    app.state.database = database  # so the caller can close it (Windows locks open files)
    everyone = frozenset(row[0] for row in database.execute("SELECT patient_id FROM patients").fetchall())
    research = find_patients(database, **RESEARCH_FILTERS)
    # The total and the research answer are public, so both count as already answered.
    guard = DifferenceGuard(everyone, *([research] if len(research) >= SMALLEST_COUNT else []))
    overview = {
        "patients": len(everyone),
        **list_choices(database),
        "files": summarise_files(store.parent / "rule_report.csv"),
        # Only "small" or "large", because exact differences could isolate a few people.
        "what_if": [{"choice": label, "large": abs(n - len(research)) >= SMALLEST_COUNT}
                    for label, n in try_other_choices(database, "main")],
    }
    Number = Annotated[float | None, Query(allow_inf_nan=False)]

    @app.get("/", include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(PAGE)

    @app.get("/overview")
    def show_overview() -> dict:
        """What can be asked, and what happened to the raw files."""
        return overview

    @app.get("/count")
    def count(
        request: Request,
        diagnosis: Annotated[str | None, Query(description="SNOMED code, e.g. 44054006")] = None,
        drug: Annotated[str | None, Query(description="Generic name, e.g. metformin")] = None,
        min_age: Annotated[int | None, Query(ge=0, le=120, description="Age at first use of the drug")] = None,
        lab: Annotated[str | None, Query(description="LOINC code, e.g. 4548-4")] = None,
        lab_above: Number = None,
        lab_below: Number = None,
        lab_after_drug: Annotated[bool, Query(description="Only tests on a later day than first use")] = False,
    ) -> dict:
        """Count patients who match every filter. A lab filter means at least one such result."""
        # A misspelt filter must not be ignored: the count would look right and be wrong.
        unknown = set(request.query_params) - FILTERS
        if unknown:
            raise HTTPException(400, f"Unknown filter: {', '.join(sorted(unknown))}.")
        if not (diagnosis or drug or lab):
            raise HTTPException(400, "Give at least one of: diagnosis, drug, lab.")
        if not lab and (lab_above is not None or lab_below is not None or lab_after_drug):
            raise HTTPException(400, "lab_above, lab_below and lab_after_drug need a lab code.")
        if not drug and (min_age is not None or lab_after_drug):
            raise HTTPException(400, "min_age and lab_after_drug need a drug.")
        with database.cursor() as con:
            group = find_patients(con, diagnosis, drug, min_age, lab, lab_above, lab_below, lab_after_drug)
        if len(group) < SMALLEST_COUNT:
            raise HTTPException(403, TOO_SMALL)
        if not guard.allows(group):
            raise HTTPException(403, TOO_CLOSE)
        return {"patients": len(group)}

    return app
