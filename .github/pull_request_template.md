## What this changes

<!-- One or two sentences. Link the issue: "Closes #12". -->

## How it was tested

<!-- The command you ran and what it printed, e.g. `python -m pytest -q` → 52 passed.
     For a scanner change, show a word or line before and after with `scan(...).summary()`. -->

## Checklist

- [ ] Tests pass locally (`python -m pytest -q`), and behaviour changes have a new test
- [ ] No matra field added to records (structure is annotated; matra is computed)
- [ ] Uncertain cases raise a flag rather than being decided quietly; new flags are in the README table
- [ ] README updated if what the scanner does or reports has changed
- [ ] Corpus, guideline or card changes: I release them under CC BY-SA 4.0, and any new poet is out of copyright (life + 60)
- [ ] No record marked as human-checked (`meter.confirmed`, `annotator`) unless I checked it myself

## AI use

<!-- Required. See AI_POLICY.md. Either "None" or which tool and what it did.
     You must be able to explain every line of this change. -->
