"""Turn a prescription description into its generic ingredient name(s).

'24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet' -> 'metformin'
'Acetaminophen 325 MG / HYDROcodone Bitartrate 7.5 MG Oral Tablet'
                                                 -> 'acetaminophen / hydrocodone'
"""
import csv
import re
from pathlib import Path

BRANDS_FILE = Path(__file__).parent.parent / "reference" / "drug_brands.csv"

# "NDA020503 200 ACTUAT", "24 HR", "Abuse-Deterrent 12 HR", "10 ML" at the start
LEADING = re.compile(r"^(abuse-deterrent\s+|nda\d+\s+|\d+(\.\d+)?\s*(ml|hr|actuat)\s+)+", re.I)
# The first strength, e.g. " 500 MG...". Everything after it is dose and form.
STRENGTH = re.compile(r"\s\d+(\.\d+)?\s*(mg|mcg|ug|g|unt|meq)\b.*$", re.I)
BRACKETED = re.compile(r"\[[^\]]*\]")
FORM = re.compile(r"\s+(transdermal patch|oral tablet|oral capsule|injection)$")
SALT = re.compile(
    r"\s+(hydrochloride|hydrocholoride|sulfate|acetate|bitartrate|hydrobromide|succinate|maleate|"
    r"propionate|monohydrate|bromide|sodium|potassium|macrocrystals|porcine|modified)$"
)
# Here the "salt" word is part of the drug itself.
KEEP_WHOLE = {"ferrous sulfate"}


def _load_brands() -> dict[str, str]:
    with open(BRANDS_FILE, newline="", encoding="utf-8") as f:
        return {row["brand"]: row["generic"] for row in csv.DictReader(f)}


BRANDS = _load_brands()


def _ingredient(text: str) -> str:
    name = LEADING.sub("", text.strip())
    name = STRENGTH.sub("", name)
    name = " ".join(name.lower().split())
    name = FORM.sub("", name)
    while name not in KEEP_WHOLE and SALT.search(name):
        name = SALT.sub("", name)
    return name


def generic_name(description: str) -> str:
    text = BRACKETED.sub("", description)
    lowered = text.lower()
    for brand, generic in BRANDS.items():
        if lowered.startswith(brand):
            return generic
    # A slash between letters-and-spaces separates ingredients; the one in
    # MG/ML, MG/HR or UNT/ML does not.
    parts = re.split(r"\s+/\s+|(?<=[a-z]{4})/(?=[A-Z][a-z]{3})", text)
    names = sorted({_ingredient(p) for p in parts} - {""})
    return " / ".join(names) or " ".join(lowered.split())
