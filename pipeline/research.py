"""Step E: the research question."""

SMALLEST_COUNT = 10

# {schema} is `clean` (original dates) or `store` (made-up IDs, shifted dates).
METFORMIN_QUESTION = """
WITH first_metformin AS (
    SELECT patient_id, min(start_date) AS first_date,
           -- Age was worked out before dates were shifted. Working it out again from
           -- shifted dates can be a day wrong around leap years and birthdays.
           arg_min(age_at_start, start_date) AS age
    FROM {schema}.medications
    WHERE list_contains(string_split(generic_name, ' / '), 'metformin')
    GROUP BY patient_id
)
SELECT count(*)
FROM first_metformin f
WHERE f.age >= 18
  AND EXISTS (SELECT 1 FROM {schema}.conditions c
              WHERE c.patient_id = f.patient_id AND c.code = '44054006')
  AND EXISTS (SELECT 1 FROM {schema}.observations o
              WHERE o.patient_id = f.patient_id AND o.code = '4548-4'
                AND o.value > 5.7
                AND o.date > f.first_date)  -- a later day, never the same day
"""


def count_metformin_patients(con, schema: str) -> int:
    return con.execute(METFORMIN_QUESTION.format(schema=schema)).fetchone()[0]


def safe_count(n: int) -> str:
    """Never show a count small enough to point at a person."""
    return f"{n} patients" if n >= SMALLEST_COUNT else f"withheld (fewer than {SMALLEST_COUNT} patients)"
