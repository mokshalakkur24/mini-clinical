# Mini Clinical Data Platform

Dumroo Hackathon 2026, Problem 3. Turns four raw CSV files of synthetic patients into one clean,
private DuckDB file, answers the research question, and lets researchers count patients without seeing records.

## Run it

Needs Python 3.10 or newer.

```
pip install -r requirements.txt
python run.py --data path/to/coherent-clinical-data-csv
python -m pytest
```

See everything in one go, including the bad inputs:

```
python demo.py --data path/to/coherent-clinical-data-csv
```

Open the web page, where you choose filters, get a count or a clear refusal, and see how each filter narrows the group
(API documentation is at http://127.0.0.1:8000/docs):

```
python serve.py
```

`--data` accepts any folder with the same four files. `--out` changes the results folder (default `output`).
The first run creates `private/secret.key`. Keep it out of GitHub: whoever has it could recompute the made-up IDs.

## What you get

| File in `output/` | What it holds |
|---|---|
| `clinical.duckdb` | Clean, private tables: `patients`, `conditions`, `medications`, `observations` |
| `rejected_rows.csv` | Every row left out: file, row number and reason. No IDs or values |
| `rule_report.csv` | How many rows each rule rejected, changed, flagged or kept |

Row numbers count data rows, so the first row under the header is 1.

## How it works, file by file

1. **`run.py`** calls the steps in order. Raw details stay in a temporary folder that is deleted at the end.
2. **`pipeline/loading.py`** copies each CSV into a staging table as plain text and numbers the rows. Rows with the wrong number of columns are logged here.
3. **`pipeline/cleaning.py`** gives each row the first problem that applies, or none. Rows with a problem go to the log; the rest get real dates, numbers and units.
4. **`pipeline/drug_names.py`** turns a prescription description into generic ingredients. Brand names are looked up in `reference/drug_brands.csv`.
5. **`reference/lab_units.csv`** lists, for each lab test and unit, how to reach the one standard unit.
6. **`pipeline/privacy.py`** swaps names, addresses and IDs for made-up ones, shifts dates, then searches the result for original details and stops the run if it finds any.
7. **`pipeline/report.py`** checks that rows read = rows kept + rows rejected, and stops the run if not. Then it writes the reports.
8. **`pipeline/research.py`** holds the research question as one SQL query.
9. **`pipeline/api.py`** answers count questions, and `pipeline/page.html` is the web page that asks them. `serve.py` starts both.
10. **`demo.py`** runs the real data, then the made-up bad inputs in `examples/bad_inputs`, then queries that try to single someone out.
11. **`pipeline/what_if.py`** asks the research question again with one rule changed. `python what_if.py` shows exact numbers to the data owner. The web page only says whether 10 or more patients are affected.

## Privacy

- **Made-up IDs:** a hash of the original and a secret key. The same key always gives the same ID, so results can be repeated.
- **Dropped completely:** birthplace, city, county, ZIP, location and money columns.
- **Date shifting (bonus):** each patient's dates all move back by the same 1 to 365 days, so gaps between events stay exact. The run stops if the research answer changes.
- **Age:** worked out before shifting, because leap years can make it a day wrong afterwards.
- **Small counts:** the API refuses any count under 10. Zero gets the same reply as one, so a refusal reveals nothing about who exists.

### Several queries that together reveal one person

Example: 26 people have diabetes and 25 of them take metformin. Each count is allowed alone, but subtracting them shows that one person does not take it.

**Built (my own feature):** the API remembers the group behind every answer. It refuses a new count if one group sits inside the other and they differ by fewer than 10 people. The total number of patients and the research answer are published, so both count as already answered. On the real data this means the research question is answered, but the same question with tests from any date is refused.

**Not built, and how I would do it:**
- Three or more queries combined can still get around a pairwise check. I would limit the number of queries per researcher and check combinations.
- The memory is lost when the API restarts. I would store it in a file.
- A refusal is itself a small hint. Adding a little random noise to every count would cover that, at the cost of exact answers.
- Callers are not identified. I would add logins and an audit log.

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

- The API covers one diagnosis, one drug and one lab test per question. Age means age at the first prescription of that drug.
- `clinical.duckdb` holds one row per event. Researchers should get the API, not the file.
- Gender, race and ethnicity are kept, so a rare combination could still stand out in the file.
- ECG recordings and images stay as raw data. The leak check reads text, not pictures.
- A lab test missing from `lab_units.csv` keeps its unit as written and is counted in the report as `numeric_test_missing_from_unit_table`.
- A brand missing from `drug_brands.csv` keeps its own name.
- Only HbA1c has a possible-value range so far. Other odd values pass through, such as creatinine of 89 mg/dL.
- A diagnosis with an impossible start date is rejected, so it does not count as a diagnosis.

Data: Coherent Data Set, MITRE, CC BY 4.0. Not included here.
