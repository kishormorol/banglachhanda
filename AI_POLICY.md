# AI policy

AI coding and writing tools are allowed here. The rules below exist because
this project produces a dataset, and a dataset can be damaged in ways tests do
not catch.

## Code and documentation

- **Disclose meaningful AI use** in the pull request: which tool, and what it
  did (wrote the first draft, wrote the tests, suggested the fix). Autocomplete
  of a line or two does not need a note.
- **You must understand and be able to explain every line you submit.** If a
  reviewer asks why a line is there and the answer is "the tool wrote it", the
  pull request will be closed.
- Run the tests yourself. Do not submit code you have not run.

## Annotations and labels

This is the rule that matters most here.

**Never submit AI-generated annotations or labels as human-checked.** The
dataset card says plainly that none of the pilot's labels have been checked by
a human. That statement has to stay true until a person has checked a record,
and it has to become true record by record, not by assumption.

In practice:

- Do not set `meter.confirmed`, `annotator`, `override_reason` or `licence` on a
  record from the output of a language model, a script or any other tool.
- Do not ask a model which meter a line is in and record its answer as a
  judgement. A model's scansion is a proposal, like the scanner's, and belongs
  in a clearly separate field or file if it belongs anywhere.
- If you used a tool to help you annotate (to look up a word, say), you are
  still the annotator only for what you checked yourself. Say what the tool did
  in `notes`.

Labels presented as human-checked when they are not would turn the corpus into
the kind of benchmark the project exists to avoid: one that encodes a guess and
calls it ground truth.

## GSoC proposals

A Google Summer of Code proposal must be your own writing. You may use tools to
check spelling and grammar. A proposal drafted by a model tells us nothing about
how you think, which is the only thing a proposal is for.

## Low-effort submissions

Maintainers may close, without detailed review, issues and pull requests that
look like unreviewed AI output: generic changes that do not fit the code,
invented problems, descriptions that do not match the diff, or contributors who
cannot answer questions about their own change.
