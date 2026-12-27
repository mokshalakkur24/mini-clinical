# Mini Clinical Data Platform

Dumroo Hackathon 2026, Problem 3. Turns four raw CSV files of synthetic patients into one clean
DuckDB file and answers the research question.

**Status:** step 1 of 4 is done (load, clean, reject log, research answer).
**The store still holds the original patient and encounter IDs until step 2 is built. Do not share `output/clinical.duckdb` yet.**

## Run it

Needs Python 3.10 or newer.

```
pip install -r requirements.txt
python run.py --data path/to/coherent-clinical-data-csv
python -m pytest
```

`--data` accepts any folder with the same four files. `--out` changes the results folder (default `output`).

## What you get

| File in `output/` | What it holds |
|---|---|
| `clinical.duckdb` | Clean tables: `patients`, `conditions`, `medications`, `observations` |
| `rejected_rows.csv` | Every row left out: file, row number and reason. No IDs or values |
| `rule_report.csv` | How many rows each rule rejected, changed, flagged or kept |

Row numbers count data rows, so the first row under the header is 1.

## How it works, file by file

1. **`run.py`** calls the steps in order. Raw details stay in a temporary folder that is deleted at the end.
2. **`pipeline/loading.py`** copies each CSV into a staging table as plain text and numbers the rows. Rows with the wrong number of columns are logged here.
3. **`pipeline/cleaning.py`** gives each row the first problem that applies, or none. Rows with a problem go to the log; the rest get real dates, numbers and units.
4. **`pipeline/drug_names.py`** turns a prescription description into generic ingredients. Brand names are looked up in `reference/drug_brands.csv`.
5. **`reference/lab_units.csv`** lists, for each lab test and unit, how to reach the one standard unit.
6. **`pipeline/report.py`** checks that rows read = rows kept + rows rejected, and stops the run if not. Then it writes the reports.
7. **`pipeline/research.py`** holds the research question as one SQL query.

## Rules and why

| Case | What happens | Why |
|---|---|---|
| Date or timestamp | Keep the calendar date as written | The brief asks for it; no time zone conversion |
| Impossible, future or before-birth date | Reject | The order of events cannot be trusted |
| Record for a patient not in `patients.csv` | Reject | Age cannot be checked |
| Fully identical row | Keep the first, reject the copies | Same event recorded twice |
| Same patient, drug and start time, other columns differ | Keep and flag | May be separate prescriptions; cannot change a count of patients |
| Prescription that stops before it starts | Keep and flag | The question only uses the start date |
| Dated after death | Keep and flag | Could be late paperwork, and deleting it would hide it |
| Blank stop date | Keep as empty | It means ongoing |
| Blank unit or value on a numeric lab test | Reject | Guessing a unit is unsafe |
| HbA1c in mmol/mol | Convert to % | Standard IFCC to NGSP equation |
| HbA1c outside 2 to 20% | Reject | Probably the wrong unit, for example 48 "%" |
| Globulin labelled g/L with a value under 10 | Relabel as g/dL, value unchanged | About 2.7 is normal in g/dL and impossible in g/L |
| Drug name | Lower-case ingredients, no dose, form, salt or brand | One name per drug |

## Limits

- A lab test missing from `lab_units.csv` keeps its unit as written and is counted in the report as `numeric_test_missing_from_unit_table`.
- A brand missing from `drug_brands.csv` keeps its own name.
- Only HbA1c has a possible-value range so far. Other odd values pass through, such as creatinine of 89 mg/dL.
- A diagnosis with an impossible start date is rejected, so it does not count as a diagnosis.

## Still to build

2. Stable made-up IDs and removal of identifying details
3. Query API with refusal of counts under 10, and the bad-input demo
4. Bonuses: date shifting, and one feature of my own

Data: Coherent Data Set, MITRE, CC BY 4.0. Not included here.
