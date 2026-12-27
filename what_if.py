"""For the data owner only:  python what_if.py

Shows the exact answer to the research question when one rule changes. Exact
differences can isolate a few people, so the web page only says small or large.
"""
import sys
from pathlib import Path

import duckdb

from pipeline.research import count_metformin_patients
from pipeline.what_if import try_other_choices

STORE = Path("output/clinical.duckdb")

if __name__ == "__main__":
    if not STORE.is_file():
        sys.exit(f"{STORE} not found. Run the pipeline first: python run.py --data <folder>")
    with duckdb.connect(str(STORE), read_only=True) as con:
        answer = count_metformin_patients(con, "main")
        print("For the data owner only. Do not publish these differences.\n")
        print(f"{answer:>5}         My rules")
        for label, n in try_other_choices(con, "main"):
            print(f"{n:>5}  ({n - answer:+d})   {label}")
