"""Step A: read the CSV files into staging tables, exactly as written.

Every value stays text here. Cleaning happens later, so that a strange value
can be logged instead of crashing the load.
"""
import csv
from pathlib import Path

REQUIRED_COLUMNS = {
    "patients": ["Id", "BIRTHDATE", "DEATHDATE", "RACE", "ETHNICITY", "GENDER",
                 "FIRST", "LAST", "ADDRESS", "SSN", "DRIVERS", "PASSPORT"],
    "conditions": ["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"],
    "medications": ["START", "STOP", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION"],
    "observations": ["DATE", "PATIENT", "ENCOUNTER", "CODE", "DESCRIPTION", "VALUE", "UNITS", "TYPE"],
}


class InputError(Exception):
    """The data folder cannot be used at all (missing file or column)."""


def load_all(con, data_dir: Path, tmp_dir: Path) -> None:
    con.execute("CREATE TABLE rejected (source_file TEXT, row_number BIGINT, reason TEXT)")
    con.execute("CREATE TABLE rows_read (source_file TEXT, n BIGINT)")
    missing = [f"{t}.csv" for t in REQUIRED_COLUMNS if not (data_dir / f"{t}.csv").is_file()]
    if missing:
        raise InputError(f"{', '.join(missing)} not found in {data_dir}")
    for table, columns in REQUIRED_COLUMNS.items():
        _load_one(con, data_dir / f"{table}.csv", table, columns, tmp_dir)


def _load_one(con, source: Path, table: str, required: list[str], tmp_dir: Path) -> None:
    """Number every row and set aside rows with the wrong number of columns."""
    numbered = tmp_dir / f"{table}.csv"
    broken = []
    row_number = 0
    with (
        open(source, newline="", encoding="utf-8-sig", errors="replace") as src,
        open(numbered, "w", newline="", encoding="utf-8") as dst,
    ):
        reader = csv.reader(src)
        writer = csv.writer(dst)
        header = [name.strip() for name in next(reader, [])]
        absent = [c for c in required if c not in header]
        if absent:
            raise InputError(f"{source.name} has no column {', '.join(absent)}")
        writer.writerow(["row_number", *header])
        try:
            for row in reader:
                if not row:  # an empty line, not a record
                    continue
                row_number += 1
                if len(row) == len(header):
                    writer.writerow([row_number, *(value.strip() for value in row)])
                else:
                    broken.append((source.name, row_number, "wrong_number_of_columns"))
        except csv.Error as problem:
            raise InputError(f"{source.name}, line {reader.line_num}: {problem}") from problem
    con.execute(
        f"CREATE TABLE raw_{table} AS SELECT * REPLACE (row_number::BIGINT AS row_number) "
        "FROM read_csv(?, header = true, all_varchar = true, delim = ',', quote = '\"', escape = '\"')",
        [str(numbered)],
    )
    numbered.unlink()
    con.execute("INSERT INTO rows_read VALUES (?, ?)", [source.name, row_number])
    if broken:
        con.executemany("INSERT INTO rejected VALUES (?, ?, ?)", broken)
