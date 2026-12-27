"""Step F: a query API that only ever returns counts.

Two rules protect patients:
1. A count under 10 is refused. Zero gets the same reply, so a refusal never
   tells the caller whether anyone matched.
2. The difference guard refuses a query that, next to one already answered,
   would isolate a group of 1 to 9 people.
"""
from pathlib import Path
from threading import Lock
from typing import Annotated

import duckdb
from fastapi import FastAPI, HTTPException, Query, Request

from pipeline.research import SMALLEST_COUNT

FILTERS = {"diagnosis", "drug", "lab", "lab_above", "lab_below"}
TOO_SMALL = f"Refused: fewer than {SMALLEST_COUNT} patients match."
TOO_CLOSE = "Refused: together with an earlier answer, this would isolate a small group of patients."


class DifferenceGuard:
    """Remembers which patients were behind each answer, for all callers together."""

    def __init__(self, everyone: frozenset[str]):
        # The total number of patients is in the rule report, so it counts as answered.
        self._answered: set[frozenset[str]] = {everyone}
        self._lock = Lock()

    def allows(self, group: frozenset[str]) -> bool:
        with self._lock:
            for earlier in self._answered:
                nested = group < earlier or earlier < group
                if nested and abs(len(group) - len(earlier)) < SMALLEST_COUNT:
                    return False
            self._answered.add(group)
            return True


def find_patients(con, diagnosis, drug, lab, above, below) -> frozenset[str]:
    """Patients who match every filter given. Values are always bound, never pasted into SQL."""
    parts, values = [], []
    if diagnosis:
        parts.append("SELECT patient_id FROM conditions WHERE code = ?")
        values.append(diagnosis)
    if drug:
        parts.append("SELECT patient_id FROM medications "
                     "WHERE list_contains(string_split(generic_name, ' / '), ?)")
        values.append(drug.strip().lower())
    if lab:
        parts.append("SELECT patient_id FROM observations WHERE code = ? AND value > ? AND value < ?")
        values += [lab, float("-inf") if above is None else above, float("inf") if below is None else below]
    return frozenset(row[0] for row in con.execute(" INTERSECT ".join(parts), values).fetchall())


def create_app(store: Path) -> FastAPI:
    app = FastAPI(title="Mini Clinical Data Platform", description="Counts only. Never individual records.")
    database = duckdb.connect(str(store), read_only=True)
    app.state.database = database  # so the caller can close it (Windows locks open files)
    everyone = frozenset(row[0] for row in database.execute("SELECT patient_id FROM patients").fetchall())
    guard = DifferenceGuard(everyone)
    Number = Annotated[float | None, Query(allow_inf_nan=False)]

    @app.get("/count")
    def count(
        request: Request,
        diagnosis: Annotated[str | None, Query(description="SNOMED code, e.g. 44054006")] = None,
        drug: Annotated[str | None, Query(description="Generic name, e.g. metformin")] = None,
        lab: Annotated[str | None, Query(description="LOINC code, e.g. 4548-4")] = None,
        lab_above: Number = None,
        lab_below: Number = None,
    ) -> dict:
        """Count patients who match every filter. A lab filter means at least one such result."""
        # A misspelt filter must not be ignored: the count would look right and be wrong.
        unknown = set(request.query_params) - FILTERS
        if unknown:
            raise HTTPException(400, f"Unknown filter: {', '.join(sorted(unknown))}.")
        if not (diagnosis or drug or lab):
            raise HTTPException(400, "Give at least one of: diagnosis, drug, lab.")
        if lab is None and (lab_above is not None or lab_below is not None):
            raise HTTPException(400, "lab_above and lab_below need a lab code.")
        with database.cursor() as con:
            group = find_patients(con, diagnosis, drug, lab, lab_above, lab_below)
        if len(group) < SMALLEST_COUNT:
            raise HTTPException(403, TOO_SMALL)
        if not guard.allows(group):
            raise HTTPException(403, TOO_CLOSE)
        return {"patients": len(group)}

    return app
