# Transport outcome table (PBI #37, A5 + A6)

Sealed before implementation on 2026-12-05 and resealed as version 3 on 2026-12-13. Changing this table needs PO approval and a
new seal.

Version 3, approved by the PO on 2026-12-13 and amended the same day with the PO's approval. Version 2 was approved on 2026-12-05 after an independent review found two gaps in version 1 (see the change log at the end).

ODD reports one of three outcomes for every core command result:

- **SUCCESS**: retrieval and every verification check passed, for a document the caller pinned by set_id and source version.
- **TRANSPORT_ONLY**: bytes were delivered and preserved, but not every identity or verification check has passed.
- **FAIL**: do not use the result.

## Rule 1: every error is FAIL

Any `ODDError` (all 29 categories below) makes the outcome FAIL. No error category is ever SUCCESS or TRANSPORT_ONLY.
A new category without a row here makes the test suite fail.

| Error category | Outcome |
|---|---|
| `network_failure` | FAIL |
| `ambiguous_source_selection` | FAIL |
| `source_not_found` | FAIL |
| `malformed_metadata` | FAIL |
| `malformed_xml` | FAIL |
| `malformed_archive` | FAIL |
| `unsupported_document_structure` | FAIL |
| `raw_hash_conflict` | FAIL |
| `duplicate_document` | FAIL |
| `parser_failure` | FAIL |
| `database_failure` | FAIL |
| `provenance_validation_failure` | FAIL |
| `lineage_mismatch` | FAIL |
| `ambiguous_document_version` | FAIL |
| `diff_artifact_conflict` | FAIL |
| `diff_verification_failure` | FAIL |
| `utilization_input_invalid` | FAIL |
| `candidate_lookup_failed` | FAIL |
| `candidate_metadata_invalid` | FAIL |
| `no_candidate` | FAIL |
| `no_acceptable_candidate` | FAIL |
| `ambiguous_selection` | FAIL |
| `raw_fetch_failed` | FAIL |
| `verification_failed` | FAIL |
| `batch_artifact_conflict` | FAIL |
| `enrichment_incomplete` | FAIL |
| `enrichment_budget_exhausted` | FAIL |
| `source_drift` | FAIL |
| `enrichment_artifact_conflict` | FAIL |

Examples required by #37: a response that is HTTP 200 but carries a different document (`provenance_validation_failure`),
a timeout and an exhausted HTTP 429 retry (`network_failure`), and an invalid request (any category) are all FAIL.

## Rule 2: results that are not errors

| Command | Result status | Outcome |
|---|---|---|
| fetch | `fetched`, `already_stored` | TRANSPORT_ONLY (nothing verified yet) |
| fetch, run | `ambiguous`, `unknown` | FAIL (no document was delivered) |
| extract | any | TRANSPORT_ONLY (not verified) |
| verify | `verified`, source version given by the caller, the loaded artifact is not an index | SUCCESS |
| verify | `verified`, no source version given, or the loaded artifact is an index | TRANSPORT_ONLY |
| verify | `verification_failed` | FAIL |
| run | `verified`, set_id and source version both given by the caller | SUCCESS |
| run | `verified`, set_id or source version not given (latest mode, A6) | TRANSPORT_ONLY |
| run | `indexed` (no verification ran) | TRANSPORT_ONLY |
| run | `no_matching_sections` (a `--section-code` or `--section-name` filter was given, and no section was returned) | TRANSPORT_ONLY |
| run | `no_matching_applications` (with `--include-drugsfda`, with or without `--slice` but not `--index-only`, an `--application-number` filter was given, and no FDA source for a requested number was returned) | TRANSPORT_ONLY |
| run | `verification_failed` | FAIL |
| any | a status not in this table | FAIL |

A run whose section filter matched nothing (v3): the caller asked for sections and got none, so a pinned run whose checks
passed would otherwise report SUCCESS for an answer with no section in it. It is TRANSPORT_ONLY in every mode, the same as
`extract`, which writes the same kind of bundle. This row and `no_matching_applications` stay TRANSPORT_ONLY even for a pinned run
whose checks all passed: part of what was asked for came back empty, so the answer is not the whole of what was asked. With `--slice`, which takes section codes only, a `--section-name` alone
asks for sections and gets none, so it counts too. A run whose checks failed stays `verification_failed` (FAIL): the
stronger answer wins. Blank filter values are not counted when deciding whether a filter was given.

A slice or a whole bundle whose application-number filter matched nothing (v3, amended): the caller asked for FDA rows by
application number and got no FDA source, so it answers `no_matching_applications` with exit 2, TRANSPORT_ONLY in every mode, for `run` and `extract`
alike. A label that names no application matches no number, `UNKNOWN` included: the row ODD keeps for such a label, whose number
reads `UNKNOWN`, is not a match. When no section matched either, the answer is
`no_matching_sections`. As with section codes, a filter where at least one requested number matched is not this case. An
index (`--index-only`) is not this case either: an index is never SUCCESS, so this status would add nothing there.

## Rule 3: latest mode is never SUCCESS (A6)

A run that let DailyMed choose the version (no source version given) or the document (no set_id given) is at most TRANSPORT_ONLY,
even when every check passed. Decided 2026-12-04. A later `verify` without a source version cannot turn such a result into SUCCESS.

An index carries no passages, so verifying it is at most TRANSPORT_ONLY, the same as `run --index-only`. Whether an artifact is an index
is decided by its content (its index schema), not by the file name the caller typed.

## Out of scope

`batch`, `catalog`, and the MCP tools keep their current fields in this PBI.

## Change log

- v1 (2026-12-05): first seal, sha256 b87a27828b2400c65be6ec55c5acb6de9603e0b90f9449fc931d0a45c178d64b.
- v2 (2026-12-05): an independent review found that `verify` gave SUCCESS without a source version (so latest mode followed by
  `verify` became SUCCESS) and for `index.json` (which `run --index-only` reports as TRANSPORT_ONLY). Cause: v1 treated latest
  mode as a `run`-only question. Approved by the PO.
- v2.1 (2026-12-05): wording only, to match the PO's approved meaning ("not an index", 目次でないとき). v2 named the file
  `index.json`; a second review showed that ` index.json` (with a space) or a renamed copy of an index still reached SUCCESS.
  v2 sha256 4fe546b9f2503a0d14ad05bb710b5e94386fab0b41bcb828c2c5ee7fdb67bce1.
- v3 (2026-12-13): an audit (odd-tracker #54, K3) found that a `run` whose section filter matched no section answered
  `verified` and exit 0 (SUCCESS when pinned), for a bundle with no sections. `extract` already answers
  `no_matching_sections` for the same kind of bundle. Added the `run` / `no_matching_sections` row (TRANSPORT_ONLY) and the
  paragraph under Rule 2. `--slice` with `--section-name` alone now also answers `no_matching_sections` (exit 2) for both
  `run` and `extract`; before, `extract` said `extracted` (exit 0) for it. `extract` stays TRANSPORT_ONLY. Approved by the PO (「表を直す」).
  v2.1 sha256 ddddd05a6fc949b74171a82f091048e065ba32985aae5bba8ee40372fee40e83.
- v3 amendment (2026-12-13): an independent review found that `--slice --include-drugsfda --application-number` with a number
  the label does not name returned a slice with no FDA source, and a pinned `run` answered `verified` and SUCCESS for it. Added
  the `run` / `no_matching_applications` row (TRANSPORT_ONLY) and its paragraph under Rule 2, and reworded "the one
  TRANSPORT_ONLY row where the checks may all have passed", which was not true (latest mode is another), and "the checks passed on
  nothing that was asked for", which was not true when the sections matched and no number did. v3 was not yet on main, so it
  was amended rather than numbered v4. Approved by the PO (「表を直す」). v3 before the amendment:
  sha256 ce97f5abff5b0545eac15bfe8d1633b9d4f5268c9dbadeeb84ed1162efdde3ac.
  The same day the row and its paragraph were widened to a whole bundle (no `--slice`), which had the same hole: a pinned
  `run` answered `verified` and SUCCESS with no FDA source. An index stays out. Approved by the PO (「直す」). v3 before
  this widening: sha256 bc202507ed5f2a8e2e1499b26f1f10e442f85c3e8cec2422635b36a3f6ccc451.
