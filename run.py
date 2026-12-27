"""Run the whole pipeline:  python run.py --data path/to/csv-folder"""
import argparse
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

import duckdb

from pipeline.cleaning import clean_all
from pipeline.loading import InputError, load_all
from pipeline.report import check_totals, quoted, write_reports
from pipeline.research import count_metformin_patients, safe_count


def run_pipeline(data_dir: Path, out_dir: Path, today: date | None = None) -> int:
    """Load, clean, report and answer. Returns the exact count, for tests."""
    out_dir.mkdir(parents=True, exist_ok=True)
    # Raw patient details only ever live in this temporary folder, which is
    # deleted when the run ends. Outputs move to out_dir only if all goes well.
    with tempfile.TemporaryDirectory(prefix="clinical-") as tmp:
        tmp_dir = Path(tmp)
        con = duckdb.connect(str(tmp_dir / "staging.duckdb"))
        try:
            con.execute(f"ATTACH '{quoted(tmp_dir / 'clinical.duckdb')}' AS store")
            load_all(con, data_dir, tmp_dir)
            clean_all(con, today or date.today())
            check_totals(con)
            write_reports(con, tmp_dir)
            answer = count_metformin_patients(con)
        finally:
            con.close()
        for name in ("clinical.duckdb", "rejected_rows.csv", "rule_report.csv"):
            shutil.move(tmp_dir / name, out_dir / name)
    return answer


def main() -> int:
    parser = argparse.ArgumentParser(description="Mini Clinical Data Platform")
    parser.add_argument("--data", type=Path, required=True, help="folder holding the four CSV files")
    parser.add_argument("--out", type=Path, default=Path("output"), help="where results go")
    args = parser.parse_args()
    try:
        answer = run_pipeline(args.data, args.out)
    except InputError as problem:
        print(f"Cannot run: {problem}", file=sys.stderr)
        return 1
    print((args.out / "rule_report.csv").read_text(encoding="utf-8"))
    print("Adults at first metformin, with type 2 diabetes and a later HbA1c above 5.7%:")
    print(f"  {safe_count(answer)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
