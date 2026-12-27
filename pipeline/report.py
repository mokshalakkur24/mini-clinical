"""Step D: prove that no row vanished, then write the two reports."""
from pathlib import Path


def quoted(path: Path) -> str:
    """A path that is safe inside '...' in SQL, even with an apostrophe in it."""
    return str(path).replace("'", "''")


def check_totals(con) -> None:
    """Rows read must equal rows kept plus rows rejected, for every file."""
    for source, read in con.execute("SELECT source_file, n FROM rows_read").fetchall():
        table = source.removesuffix(".csv")
        kept = con.execute(f"SELECT count(*) FROM clean.{table}").fetchone()[0]
        rejected = con.execute("SELECT count(*) FROM rejected WHERE source_file = ?", [source]).fetchone()[0]
        if read != kept + rejected:
            raise RuntimeError(f"{source}: read {read}, kept {kept}, rejected {rejected}")
        stored = con.execute(f"SELECT count(*) FROM store.{table}").fetchone()[0]
        if stored != kept:
            raise RuntimeError(f"{source}: {kept} clean rows but {stored} in the final store")


def write_reports(con, folder: Path) -> None:
    # Row numbers count data rows (the header is not row 1). No patient ID or
    # value is logged, so the reject log is itself safe to share.
    con.execute(f"COPY (SELECT * FROM rejected ORDER BY source_file, row_number) "
                f"TO '{quoted(folder / 'rejected_rows.csv')}' (HEADER)")
    con.execute(f"""
        COPY (
            SELECT * FROM (
                SELECT source_file, 'rows_read' AS rule, 'total' AS effect, n AS rows FROM rows_read
                UNION ALL SELECT source_file, reason, 'rejected', count(*) FROM rejected GROUP BY ALL
                UNION ALL SELECT * FROM changes WHERE n > 0
            ) ORDER BY source_file, effect = 'total' DESC, effect, rule
        ) TO '{quoted(folder / 'rule_report.csv')}' (HEADER)
    """)
