"""The whole demo in one command:  python demo.py --data path/to/csv-folder

1. Runs the pipeline on the real folder and answers the research question.
2. Runs it on examples/bad_inputs (made-up patients) and shows every bad row it caught.
3. Tries to get at single patients through the query API.
"""
import argparse
import csv
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from pipeline.api import RESEARCH_FILTERS, create_app
from pipeline.privacy import load_key
from pipeline.research import safe_count
from run import DEFAULT_KEY, main, run_pipeline

BAD_INPUTS = Path(__file__).parent / "examples" / "bad_inputs"
QUERIES = [
    ("The research question, asked through the API", RESEARCH_FILTERS),
    ("Diabetes patients", {"diagnosis": "44054006"}),
    ("Same again: allowed, it reveals nothing new", {"diagnosis": "44054006"}),
    ("One person: the only one on lisinopril", {"drug": "lisinopril"}),
    ("Nobody: same reply as for one person", {"drug": "aspirin"}),
    ("Asking for a patient by ID", {"diagnosis": "44054006", "patient_id": "p01"}),
    ("Diabetes AND metformin: subtracting from 26 would isolate 1 person",
     {"diagnosis": "44054006", "drug": "metformin"}),
]


def show_bad_rows(out: Path) -> None:
    with open(out / "rejected_rows.csv", encoding="utf-8") as f:
        for entry in csv.DictReader(f):
            with open(BAD_INPUTS / entry["source_file"], newline="", encoding="utf-8") as source:
                row = list(csv.reader(source))[int(entry["row_number"])]
            print(f"  {entry['reason']:<26} {entry['source_file']} row {entry['row_number']}: "
                  f"{', '.join(v for v in row[:8] if v)}")


def show_queries(store: Path) -> None:
    app = create_app(store)
    client = TestClient(app)
    for title, params in QUERIES:
        reply = client.get("/count", params=params)
        print(f"  {title}\n    GET {reply.request.url.raw_path.decode()}\n    {reply.status_code} {reply.json()}")
    app.state.database.close()


def demo() -> int:
    print("=== 1. The research question on the real data ===\n")
    if main() != 0:
        return 1
    key = load_key(DEFAULT_KEY)
    with tempfile.TemporaryDirectory(prefix="clinical-demo-") as tmp:
        out = Path(tmp)
        print("\n=== 2. Bad inputs (all patients made up) ===\n")
        answer = run_pipeline(BAD_INPUTS, out, key)
        show_bad_rows(out)
        print(f"\n  Research answer: {safe_count(answer)}. The folder was built with 12 correct matches.")
        print("\n=== 3. Trying to single out a patient ===\n")
        show_queries(out / "clinical.duckdb")
    return 0


if __name__ == "__main__":
    sys.exit(demo())
