"""Step C: turn the clean tables into the private store.

- Every ID, name and address becomes a made-up ID, worked out from the original
  and a secret key. Same key, same made-up ID. Without the key nobody can
  recompute the link, even if they know the original.
- Every date of a patient moves back by the same 1 to 365 days, also worked out
  from the key. Gaps between a patient's events stay exact.
"""
import re
import secrets
from pathlib import Path

EVENT_DATES = {
    "conditions": ["start_date", "stop_date"],
    "medications": ["start_date", "stop_date"],
    "observations": ["date"],
}
# Columns that hold words from the source files, where a name could hide.
FREE_TEXT = {
    "conditions": ["code", "description"],
    "medications": ["code", "description", "generic_name"],
    "observations": ["code", "description", "text_value", "unit"],
}

WORD = re.compile(r"[a-z0-9]+")


class PrivacyError(Exception):
    """Something identifying would have reached the output, so the run stops."""


def load_key(path: Path) -> str:
    """Read the secret key, creating one the first time."""
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_hex(32), encoding="ascii")
    key = path.read_text(encoding="ascii").strip()
    if len(key) < 32:
        raise PrivacyError(f"the key in {path} is too short; delete the file to get a new one")
    return key


def make_private(con, key: str) -> None:
    con.execute("SET VARIABLE secret_key = ?", [key])
    con.execute("""CREATE MACRO keyed_hash(kind, original) AS
        sha256(getvariable('secret_key') || '|' || kind || '|' || original)""")
    con.execute("""CREATE MACRO made_up_id(kind, original) AS
        kind || '-' || substr(keyed_hash(kind, original), 1, 16)""")
    con.execute("""
        CREATE TABLE people AS
        SELECT patient_id AS original_id, made_up_id('P', patient_id) AS new_id,
               1 + ('0x' || substr(keyed_hash('shift', patient_id), 1, 12))::BIGINT % 365 AS days_back
        FROM clean.patients
    """)
    # The patient ID is mixed into each of the other made-up IDs, so two people
    # who share an address do not get the same one and cannot be linked by it.
    con.execute("""
        CREATE TABLE store.patients AS
        SELECT new_id AS patient_id,
               made_up_id('N', original_id || name) AS name_id,
               made_up_id('A', original_id || address) AS address_id,
               made_up_id('S', original_id || ssn) AS ssn_id,
               made_up_id('D', original_id || drivers) AS drivers_id,
               made_up_id('X', original_id || passport) AS passport_id,
               birth_date - days_back::INT AS birth_date, death_date - days_back::INT AS death_date,
               gender, race, ethnicity
        FROM clean.patients JOIN people ON original_id = patient_id
        ORDER BY new_id
    """)
    for table, dates in EVENT_DATES.items():
        shifted = ", ".join(f"{d} - days_back::INT AS {d}" for d in dates)
        con.execute(f"""
            CREATE TABLE store.{table} AS
            SELECT * EXCLUDE (original_id, new_id, days_back)
                     REPLACE (new_id AS patient_id, made_up_id('E', encounter_id) AS encounter_id, {shifted})
            FROM clean.{table} JOIN people ON original_id = patient_id
            ORDER BY new_id
        """)
    con.execute("RESET VARIABLE secret_key")


def check_private(con) -> None:
    """Search the finished store for original details. Stop the run if any are found."""
    clashes = con.execute("SELECT count(*) - count(DISTINCT patient_id) FROM store.patients").fetchone()[0]
    if clashes:
        raise PrivacyError("two patients were given the same made-up ID")
    originals = con.execute("""
        SELECT DISTINCT lower(detail) FROM (
            SELECT unnest([patient_id, name, address, ssn, drivers, passport]) AS detail FROM clean.patients
        ) WHERE length(detail) >= 5
    """).fetchall()
    for table, columns in FREE_TEXT.items():
        for column in columns:
            texts = [t for (t,) in con.execute(f"SELECT DISTINCT lower({column}) FROM store.{table}").fetchall() if t]
            everything = "\n".join(texts)
            # Looking up whole words first is quick. Only details whose words all
            # appear get the slow search through the full text.
            seen = set(WORD.findall(everything))
            found = sum(seen.issuperset(WORD.findall(detail)) and detail in everything
                        for (detail,) in originals)
            if found:
                raise PrivacyError(f"{table}.{column} contains {found} original name(s), address(es) or ID(s)")
