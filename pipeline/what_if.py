"""How much does each decision matter? Ask the research question again with one rule changed."""
from pipeline.research import METFORMIN_QUESTION

# (what changes, the piece of the research query to replace, its replacement)
OTHER_CHOICES = [
    ("Count HbA1c tests from the same day too", "o.date > f.first_date", "o.date >= f.first_date"),
    ("Count HbA1c tests from any date", "o.date > f.first_date", "true"),
    ("Count an HbA1c of exactly 5.7%", "o.value > 5.7", "o.value >= 5.7"),
    ("Drop the age limit", "f.age >= 18", "true"),
    ("Need the diagnosis before metformin starts", "c.code = '44054006'",
     "c.code = '44054006' AND c.start_date <= f.first_date"),
    ("Start from the last metformin date, not the first", "min(start_date)", "max(start_date)"),
]


def try_other_choices(con, schema: str) -> list[tuple[str, int]]:
    results = []
    for label, original, changed in OTHER_CHOICES:
        if original not in METFORMIN_QUESTION:
            raise ValueError(f"the research query no longer contains: {original}")
        query = METFORMIN_QUESTION.replace(original, changed).format(schema=schema)
        results.append((label, con.execute(query).fetchone()[0]))
    return results
