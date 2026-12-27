"""Step D: the research question."""

SMALLEST_COUNT = 10

METFORMIN_QUESTION = """
WITH first_metformin AS (
    SELECT patient_id, min(start_date) AS first_date
    FROM store.medications
    WHERE list_contains(string_split(generic_name, ' / '), 'metformin')
    GROUP BY patient_id
)
SELECT count(*)
FROM first_metformin f
JOIN store.patients p USING (patient_id)
-- Age in completed years: year difference, minus 1 if the birthday is still to come.
WHERE year(f.first_date) - year(p.birth_date)
      - (strftime(f.first_date, '%m%d') < strftime(p.birth_date, '%m%d'))::INT >= 18
  AND EXISTS (SELECT 1 FROM store.conditions c
              WHERE c.patient_id = f.patient_id AND c.code = '44054006')
  AND EXISTS (SELECT 1 FROM store.observations o
              WHERE o.patient_id = f.patient_id AND o.code = '4548-4'
                AND o.value > 5.7
                AND o.date > f.first_date)  -- a later day, never the same day
"""


def count_metformin_patients(con) -> int:
    return con.execute(METFORMIN_QUESTION).fetchone()[0]


def safe_count(n: int) -> str:
    """Never show a count small enough to point at a person."""
    return f"{n} patients" if n >= SMALLEST_COUNT else f"withheld (fewer than {SMALLEST_COUNT} patients)"
