# AI log (working notes, rewrite in your own words before submitting)

## What AI was used for
- Claude compared the three problem statements and suggested Problem 3.
- Claude profiled the four files and computed the answer (66) with pandas and with separate SQL, before the pipeline existed.
- Claude wrote the first version of step 1: loading, cleaning, reports, research query, tests and README.

## What it got wrong, and the fix
- The first medication query failed: DuckDB did not allow a computed column to be reused inside the same SELECT. Fixed by splitting it into two steps.
- The first report query worked on DuckDB 2.0 but failed on 1.4. Found by running the tests on both versions, then fixed.

## What I changed or rejected
- (Fill in as you go. Judges ask for this, and only you can write it.)
