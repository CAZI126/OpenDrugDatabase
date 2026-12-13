# Gold V2 weaknesses: reproductions and pass criteria

- `main` at the start: `b629c22ce3113c97ef562308aa12318cc38976e8` (merge of PR #12)
- Project tracker (private) at the start: `2a19962dc26b5eae040c594082d9a5848a4abec6`
- Working branch: `investigate/gold-v2-weaknesses` (merged as PR #13, `2b9cc3c`)
- Reproduction tests: `tests/repro/test_gold_v2_weaknesses.py` (three tests, first committed as `xfail(strict=True)`)
- Material: only the Eliquis (apixaban) fixtures already in this repository. None of the ten Gold V2 ingredients was used. No network access.

The pass criteria below were written **before** any fix, and were not moved after it
except where recorded. This document was first written in Japanese; that version is
kept in the git history (`2b9cc3c`).

Tracker numbers such as T#29 refer to the private project tracker, not to GitHub issues.

## Pass criteria

| | Failure | Fixed when | Must not change |
|---|---|---|---|
| R1 | S1-02 type (retrieval) | A section the index shows as `section_code: "UNKNOWN"`, requested by that `"UNKNOWN"`, gets an answer (or error) that names the `evidence_locator` of **every** section that states no code | Gold V2 `text`, `section_sha256`, and every output used for scoring |
| R2 | S1-09 type (AI answer) | **Every** section that has tables says, in the section and machine-readably, that its `text` flattens the table rows (`text_flattens_tables: true`) | Same. `text` itself is not changed (decision in T#3) |
| R3 | Missed Highlights | **All 9** Highlights excerpts of the document appear in a whole-document slice, as written | Same. Highlights go **outside** `text` and `section_sha256` |

R2 measures what ODD hands over. The AI answer itself has its own criterion:
**on table questions, no row the answer needs is dropped (0 dropped rows)**. That
cannot be measured without running an AI, so it is measured on the local machine as
the table set (T#33).

## Before the fix

All three tests fail under `pytest --runxfail tests/repro`, which reproduces the failures.

- R1: no route to either of the 2 sections that state no code
- R2: none of the 10 table sections carries a warning. Two body rows of the first table run together in `text` with no boundary
- R3: 0 of the 9 Highlights excerpts come back as written

Whole suite: 610 passed, 3 xfailed (no existing test changed).

## After the fix (2026-12-04, order R3 → R1 → R2)

| | Change | Result |
|---|---|---|
| R3 | Each section gains `highlights` (text, marked text, locator), outside `text` and `section_sha256`. Slice schema 1.4.0 → 1.5.0 | Pass under the revised criterion (see below) |
| R1 | A request for `"UNKNOWN"` returns `codeless_section_locators` and a note. `docs/mcp.md` brought up to date | Pass |
| R2 | `text_flattens_tables: true` on table sections; the tool description says to read rows from `tables` | Pass |

Parser, `section_sha256` and `text` were not touched. Whole suite: 613 passed.

### A criterion that failed (kept on record)
The first R3 criterion compared the excerpts as written, **whitespace included**.
After the fix all 9 excerpts came back in `highlights`, and **all 9 match the source
character for character once whitespace is ignored**, yet 7 still failed. ODD puts a
single space at every block boundary (source `EVENTS(B)` → `EVENTS (B)`), the same
rule it uses for every `text`. The criterion had not allowed for that rule.

The criterion was not changed without the product owner. **Decision (2026-12-04
14:00 JST): the R3 criterion becomes "all 9 Highlights excerpts appear in the slice,
identical once whitespace is ignored".** R3 passes under it. The original criterion
(whitespace included) is kept in the table above.

### Gold V2 check (2026-12-04, before merge)
On the local machine, the 10 Gold V2 documents were read with `main` (`b629c22`) and
with the branch (`e83d807`). Across all 630 sections the output is identical: `text`,
`text_marked`, headings, tables, evidence, and the section index. `verify` is ok for
all 10. The only additions are 85 `highlights` entries and `text_flattens_tables` on
51 sections. No slice files were stored locally (only `index.json`, whose schema is
unchanged), so nothing needed rebuilding.

### Left out of scope
- A marker in the section index for "this section has Highlights" needs a parser change, so it was left out.
- Figure captions (`observationMedia`) and `subject` are handled in T#29.
- Whether an AI drops rows (0 dropped rows) is measured with the table set in T#33.
