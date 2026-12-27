"""Run the whole pipeline:  python run.py --data path/to/csv-folder"""
import argparse
import errno
import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

import duckdb

from pipeline.cleaning import clean_all
from pipeline.loading import InputError, load_all
from pipeline.privacy import PrivacyError, check_private, load_key, make_private
from pipeline.report import check_totals, quoted, write_reports
from pipeline.research import count_metformin_patients, safe_count

DEFAULT_KEY = Path("private/secret.key")


def run_pipeline(data_dir: Path, out_dir: Path, key: str, today: date | None = None) -> int:
    """Load, clean, make private, check, report and answer. Returns the exact count."""
    out_dir.mkdir(parents=True, exist_ok=True)
    # Original patient details only ever live in this temporary folder, which is
    # deleted when the run ends. Outputs move to out_dir only if every check passes.
    with tempfile.TemporaryDirectory(prefix="clinical-") as tmp:
        tmp_dir = Path(tmp)
        con = duckdb.connect(str(tmp_dir / "staging.duckdb"))
        try:
            con.execute(f"ATTACH '{quoted(tmp_dir / 'clinical.duckdb')}' AS store")
            load_all(con, data_dir, tmp_dir)
            clean_all(con, today or date.today())
            make_private(con, key)
            check_totals(con)
            check_private(con)
            answer = count_metformin_patients(con, "store")
            if answer != count_metformin_patients(con, "clean"):
                raise RuntimeError("date shifting changed the research answer")
            write_reports(con, tmp_dir)
        finally:
            con.close()
        for name in ("clinical.duckdb", "rejected_rows.csv", "rule_report.csv"):
            shutil.move(tmp_dir / name, out_dir / name)
    return answer


def main() -> int:
    parser = argparse.ArgumentParser(description="Mini Clinical Data Platform")
    parser.add_argument("--data", type=Path, required=True, help="folder holding the four CSV files")
    parser.add_argument("--out", type=Path, default=Path("output"), help="where results go")
    parser.add_argument("--key-file", type=Path, default=DEFAULT_KEY, help="secret key, created if missing")
    args = parser.parse_args()
    try:
        answer = run_pipeline(args.data, args.out, load_key(args.key_file))
    except (InputError, PrivacyError) as problem:
        print(f"Stopped: {problem}", file=sys.stderr)
        return 1
    except PermissionError as problem:
        print(f"Stopped: {problem.filename} is in use. Close Excel and the query API, then run again.", file=sys.stderr)
        return 1
    except OSError as problem:
        if problem.errno != errno.ENOSPC:
            raise
        print("Stopped: the disk is full. Free about 2 GB and run again.", file=sys.stderr)
        return 1
    print((args.out / "rule_report.csv").read_text(encoding="utf-8"))
    print("Passed: rows read = rows kept + rows rejected, for every file")
    print("Passed: no original name, address or ID found in the output")
    print("Passed: same answer before and after date shifting\n")
    print("Adults at first metformin, with type 2 diabetes and a later HbA1c above 5.7%:")
    print(f"  {safe_count(answer)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
