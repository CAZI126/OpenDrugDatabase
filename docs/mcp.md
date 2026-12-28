# ODD over MCP

## What this is for

An AI client usually cannot answer a drug question from a label safely, because
the whole label is too large to read and a summary of it is no longer evidence.
ODD's MCP server exists so the client can work the other way round: see what a
preserved document contains, ask for the few sections it actually needs, and
receive each passage with the position it was taken from and the digest that
proves it was not altered.

**ODD transports primary sources. It does not make medical judgements.** It
returns official labeling, the FDA record linked to it by exact application
identity, and the exact location every passage came from. Deciding what any of
that means for a patient is the reader's responsibility, not ODD's.

Two rules matter more than any feature here:

- **ODD never chooses between matching documents.** If a name matches several
  preserved labels, all of them come back and the caller names the one it wants.
- **Nothing is invented.** What the sources do not state is reported as
  `UNKNOWN`, and anything that cannot be established at all comes back as a
  structured error rather than a plausible-looking answer.

The server is a caller of `odd.core`, not a second implementation. Every answer
comes from the same pipeline the `odd` command line drives, so the two cannot
drift into disagreeing about what a document says.

**Every tool reads, and only reads.** No tool call retrieves anything over the
network, and none writes into the data root. That includes Drugs@FDA: the archive
is consulted only where one is already preserved, and having none to read is
reported as `NOT_PRESERVED`, which is a different answer from the archive being
read and not naming the application, which is `NOT_FOUND`. Retrieval stays where
it was always explicit — the CLI:

```console
odd extract --set-id <id> --include-drugsfda
```

## Installation

The MCP SDK is an optional extra, so a normal install stays dependency-free:

```console
python -m pip install -e ".[mcp]"
```

## Starting the server

The server speaks MCP over stdio and retrieves nothing on its own — it reads the
documents already preserved under the data root:

```console
odd catalog build --data-dir data
odd catalog verify --data-dir data
python -m odd.mcp --data-dir data
```

Build the catalog explicitly after preserving or adding documents.
`odd_find_documents` reads `catalog/manifest.json` and
`catalog/documents.jsonl` only; it never parses label XML, writes a catalog, or
falls back to a corpus scan during an MCP call. The catalog is a deterministic,
rebuildable derivative and is not primary evidence. `catalog_freshness` is
therefore reported as `NOT_CHECKED_DURING_QUERY`; the explicit verify command
performs the raw-manifest count and identity-fingerprint comparison. Missing,
invalid, and unsupported catalogs return `CATALOG_NOT_BUILT`, `CATALOG_INVALID`,
and `CATALOG_SCHEMA_UNSUPPORTED`, respectively, with the build command in the
error guidance.

`odd-mcp --data-dir data` is the same entry point as a console script, and
`ODD_DATA_DIR` is used when `--data-dir` is omitted. To preserve a document for
the server to serve, use the existing CLI first:

```console
odd run --drug Eliquis --set-id e9481622-7cc6-418a-acb6-c5450daae9b0
```

A client configuration entry looks like this:

```json
{
  "mcpServers": {
    "odd": {
      "command": "python",
      "args": ["-m", "odd.mcp", "--data-dir", "/path/to/data"]
    }
  }
}
```

## Tools

### `odd_find_documents`

Which preserved documents could this question be about?

| input | type | required |
| --- | --- | --- |
| `query` | string | yes |

Matches the query, case-insensitively, against what each preserved document
states about itself: title, brand names, generic name, active ingredients.

Returns `candidate_count` and a `candidates` array. Each candidate carries
`set_id`, `source_version`, `document_title`, `brand_names`, `generic_name`,
`active_ingredients`, `effective_date`, `label_publisher`, `label_repository`,
`jurisdiction`, `source_url`, `raw_sha256`, and `raw_path`. `selection_performed`
is always `false`: several matches means several results, never a pick.

### `odd_get_section_index`

What is in the document, without reading it?

| input | type | required |
| --- | --- | --- |
| `set_id` | string | yes |
| `source_version` | string | only when several versions are preserved |

Returns one entry per section with `section_code`, `section_title`,
`content_status`, `text_length`, `depth`, `sequence_index`,
`parent_sequence_index` (the subsection relationship), `evidence_locator`,
`section_sha256`, and `text_sha256`.

`carries_section_text` is `false` and the entries have no text field. A digest
cannot be read back into the passage it covers, so the index stays free of the
document's words while remaining checkable against them.

### `odd_get_evidence_slice`

Read only the sections you named.

| input | type | required |
| --- | --- | --- |
| `set_id` | string | yes |
| `section_codes` | array of string | at least one of the two |
| `section_locators` | array of string | at least one of the two |
| `application_number` | string | no |
| `source_version` | string | only when several versions are preserved |
| `include_subsections` | boolean, default `false` | no |

Section codes and locators are matched **exactly**. A parent section is never
widened to its subsections unless `include_subsections` is `true`, so
`subsections_added_implicitly` is always `false` and `unexpected_section_codes`
is empty. A code the document does not
state appears in `section_codes_not_found` and is never fabricated.

With `include_subsections: true`, each named section also comes back with all
of its subsections, at every level, in document order, and the result carries
`include_subsections: true`. Each section returned only as a subsection carries
`returned_as_descendant_of`: the `evidence_locator` of the nearest named section
above it. Its content is the same as when it is named directly. With the switch
off (the default) the result is exactly what it was before the switch existed.
The switch takes only `true` or `false`; any other value, such as the text
`"false"` or the number `1`, is refused with `BAD_INCLUDE_SUBSECTIONS` rather
than guessed at.

A section that states no `<code>` is shown in the index as `section_code:
"UNKNOWN"`. That is not a code: name the section by its `evidence_locator` in
`section_locators`. Asking for the code `UNKNOWN` returns nothing for it, plus
`codeless_section_locators` listing every such section's locator.

Each returned section carries `section_code`, `section_title`, `text`, `tables`,
`highlights` (the section's Highlights excerpts, each with its `xml_locator`),
`images` (see below),
`text_flattens_tables` (true when `text` runs table rows together; read rows
from `tables`), and an `evidence` block with `xml_locator`, `section_sha256`, `text_sha256`, `raw_path`,
and `raw_sha256`. The `document` block carries the source URL, version, effective
date, publisher, jurisdiction, and raw digest.

**Read numbers from `text_marked`, not `text`** (odd-tracker #53). Each section and each table
cell also carries `text_marked` (odd-markup, see `markup_version`). In `text`, a superscript or
subscript sticks to the number before it: omeprazole's "41 %, footnote 1" (`41<sup>1</sup>`)
reads `411` in `text` and `41^{1}` in `text_marked`. A full audit of 3,872 local labels found
1,751 such places in 317 labels. `text` is kept as it is because the section digests are
computed from it.

A table cell's `text`, a table caption, a table footnote's `text` and a Highlights `text`
leave a space where a footnote or a footnote reference sits (`tables_schema_version`
`odd-section-tables/1.3.0`, odd-tracker #46): `1<footnote>note</footnote>5` reads `1 5` in a
cell, not `15`. The section `text` is not changed by this (its digest is computed from it),
so read numbers next to a footnote from `text_marked` there too.

A footnote reference (`<footnoteRef IDREF="f1"/>`) is shown in `text_marked` as
`[footnote: f1]` where it sits, or `[footnote]` when it names nothing or names something
that is not a plain XML name (`markup_version`
`odd-markup/1.2.0`, audit D1 in odd-tracker #54); before, it left no trace and
`1<footnoteRef/>5` read `15` there. A table cell also lists the footnotes it refers to in
`footnote_refs` (`odd-section-tables/1.4.0`), as stated in the source, beside
`footnote_ids`, which lists the footnotes written inside the cell. A reference inside a
footnote's own body is not counted for the cell. Highlights `text_marked` shows references
the same way. A slice written before these versions is reported as
`unverifiable_version`; rebuild it to verify it.

Since `odd-markup/1.3.0` (audit D9 in odd-tracker #54), a list item keeps the start of its
content on the mark's line (`- Take with food.`, not `-` and the text on the next line),
unless the item opens with a nested list, which stays on its own lines. Whatever is inside a
`<table>` but outside its caption and cells follows the `[table: N]` mark on the next line
instead of being left out: loose words, and the marks of footnotes, images and nested tables
placed there. A footnote placed there shows only its mark, as in a cell; its body is in that
table's `footnotes`. `text` is unchanged.

A section shows a figure only as `[image: ID]` in `text_marked`. Its caption is the
`<text>` of the `<observationMedia>` that ID names, which often sits in another part of the
document, outside the section's `<text>`. Each section now carries `images`
(`odd-section-tables/1.5.0`, audit D2 in odd-tracker #54): one entry per image its own
heading, Highlights excerpts or `<text>` shows, in source order. `place` says which field
shows its `[image: ...]` mark: `{"in": "heading"}` (`heading_marked`), `{"in": "highlights",
"index": i}`, `{"in": "tables", "index": n}` (a cell, caption or footnote of that table) or
`{"in": "text"}` (`text_marked`); within one place the entries follow the marks in order.
Since `odd-section-tables/1.6.0` (audit D9 review), an image inside a table but outside its
caption, cells and footnotes is placed where that table's own mark shows (`text`, or the
cell, caption or footnote of an outer table that holds it), because its mark follows the
`[table: N]` mark there; before, it was placed in that table though no field of it showed
the mark.
An entry also gives `referenced_object`, `status`, the figure's `xml_locator`, `caption`,
`caption_marked` and `file` (the image file the figure's `<value>` names). A figure with no
`<text>` has the caption `""`. The plain `caption` keeps a footnote's words in place, since a
figure has no footnote list beside it as a table has. Nothing is guessed: a mark whose ID
names no figure has `status` `not_found`, an ID shared by two figures has `ambiguous`, and
both have no caption. Images of a child section belong to that section. `text` and the
section hash do not contain captions and are not changed.

Supplying `application_number` also returns the Drugs@FDA record under
`drugs_fda`, linked by **exact application-number identity only** — brand name,
ingredient, and sponsor never create a link, and a prefix or a bare number is a
different application. `drugs_fda.status` distinguishes three things, and
`network_attempted` is always `false`:

| status | what it means |
| --- | --- |
| `EXACT` | the preserved archive names this application under this identity |
| `NOT_FOUND` | the archive was read and names no such application |
| `NOT_PRESERVED` | no archive is preserved here, so there was nothing to read |
| `UNKNOWN` | no `application_number` was supplied, so FDA was not consulted |

Every FDA fact is cited by the archive row it was read from (`rows`): the application,
product and submission rows, and, since `odd-drugsfda-record/2.0.0` (audit D4 in
odd-tracker #54), the `MarketingStatus.txt` row and the `MarketingStatus_Lookup.txt` row a
product's `marketing_status` is read from. A status the source does not settle is `UNKNOWN`
and the `diagnostic` says why: an ID the lookup does not state, an ID the lookup states with
two different descriptions, or a product with two different statuses. A table missing from the preserved archive was
never read, so its part of the record is `UNKNOWN` (for example `products: "UNKNOWN"`) and
the link's `diagnostic` names the table; an empty list means the table was read to the end
and states nothing for this application. An FDA record, or an index's FDA counts, written
before this version is reported as `unverifiable_version`; rebuild it to verify it.

### `odd_verify_document`

Does any of it still hold up against the preserved bytes?

| input | type | required |
| --- | --- | --- |
| `set_id` | string | yes |
| `application_number` | string | no |
| `source_version` | string | only when several versions are preserved |
| `unii` | string | no |

Re-hashes the preserved raw source, re-resolves every section anchor against it,
and re-checks source and version consistency. Returns `result` as `VERIFIED` or
`FAILED`, the individual `checks`, and `failure_reasons`.

`verified_source` says what was checked: `stored_file` when the stored evidence
bundle was read, or `rebuilt_in_memory` when the bundle was built in memory from
the preserved bytes (no bundle was stored yet, or an `application_number` was
named). It is `null` when the request failed before any bundle was read. A stored bundle
that cannot be read fails; it is not rebuilt.

Naming a `unii` also checks that the label declares that active ingredient, as
an ingredient substance or an active moiety (`active_ingredient_unii`). A label
that declares a different ingredient fails; a label that declares no UNII at all
fails as `UNKNOWN`; a blank `unii` fails. Without `unii` the block reports that
the check did not run.

Naming an `application_number` carries the same re-verification through to the
FDA link, so a slice and a verification cannot disagree about it. `drugs_fda_linkage`
then reports `archive_path`, `archive_sha256_expected` against
`archive_sha256_actual`, `exact_match_status`, `matched_application_number`, each
cited row's `zip_member`, `row_number` and `row_sha256`, and its own `result`.
With no archive preserved, that half is `NOT_PRESERVED` and the label's own
verification stands on its own rather than being dragged down with it.

A Drugs@FDA line that is not valid UTF-8 is still read, with U+FFFD in place of each part
Python cannot decode, but its row then also records `row_replaced_sequences` (how many
replacement characters were put in) and `row_bytes_sha256` (the digest of the line's own
bytes). When the table's header line needed replacing, the row records
`header_replaced_sequences` and `header_bytes_sha256` the same way (audit D10 in
odd-tracker #54). Re-verification re-reads those bytes, so a changed byte that reads as the
same U+FFFD is caught. A row that decodes cleanly carries none of these fields.

Bytes that no longer agree with their own immutable manifest are reported as
`FAILED` — that is the answer this tool exists to give. Only having nothing to
verify is an error.

### `odd_compose_answer`

| input | type | required |
|---|---|---|
| `set_id` | string | yes |
| `source_version` | string | only when several versions are preserved |
| `question_type` | string | no |
| `quotes` | array of strings (at most 12) | no |
| `max_chars` | integer | no |

Returns the whole preserved label as an answer body that ODD assembles itself (odd-tracker #40):

- a header with source, set_id, version, raw SHA-256 and retrieval time;
- the caller's quotes, if given: whole sentences copied from the label, listed in the caller's order,
  each followed by the section name that ODD looks up (the caller writes no words of their own);
- a top block of strongly worded warnings found by a fixed phrase list, headed "not complete";
- every section's original text, the Highlights included.

Every image is shown as a named marker that carries the label's own image description.

`question_type` (pediatric, geriatric, interactions, preg_lact, hepatic, renal, abuse, contra, boxed)
only moves the matching chapters to the top. Nothing is ever left out. Any other value is
refused with `BAD_ARGUMENT`, so a misspelt type is never answered in plain label order.
The check is case-sensitive; surrounding spaces are ignored, and a blank value means label order.

Before returning, ODD checks the body of the answer against the raw label:
- every text unit (paragraph, list item, table cell, title, caption), every piece of text written
  outside a unit, and every image marker must be a whole line of the body, as often as it occurs;
- the quotes and the top block do not count;
- the body must end with an `## END OF LABEL` line carrying the raw SHA-256 and the unit count, so
  a reader can see when an answer was cut on the way.

This is stricter than the sealed rule A, which only needs each unit somewhere in the answer.

Each quote must be one or more whole sentences inside one unit of the label (it may not start or
end in the middle of a sentence, so a condition in the same sentence cannot be dropped), with at
most 12 quotes and 3,000 characters in all. A quote that breaks this rule fails the whole call
with `ANSWER_INCOMPLETE`; a quote that is not whole sentences is named in `bad_quotes`
(odd-tracker #40, PREREG_40B: the free-text summary of the first design failed the Dev2 run,
see seals/pbi40/run/result/RESULT_40.md). The 3,000 characters count the normalized quotes
only, not the `- "` and `(section: …)` that ODD adds.

A sentence boundary is a space after `.`, `!` or `?` (closing quote marks allowed, a closing
parenthesis not), where the next sentence starts with a capital letter or an opening
quote, and the word before the period is not an abbreviation (`e.g.`, `U.S.`, `mg.`, `pts.`,
`approx.`, a single letter, …). A colon is not a boundary. This choice can only make a quote
fail: a quote that a reader would call whole sentences may still be refused (for example after
`(see Warnings.)`, `Take once daily.Do not crush.`, a sentence that ends in a unit such as
`40 mg.`, or bullet sentences joined with `•` in one unit). Choose another sentence, or the
whole unit, then.

Each quote is listed with every section where it stands as whole sentences, so a sentence that
occurs in two chapters names both. `quotes` that is not a list of text, or the old `summary`
argument, returns the error `BAD_QUOTES`. The result carries `schema_version`
`odd-answer/2.1.0` and `quotes`, the number of quotes listed.

Since `odd-answer/2.1.0` (odd-tracker #53), a `<sup>` element is written `^{x}` and a `<sub>`
element `_{x}` in the label text of the answer (the same marks as `text_marked`), and a note
above the body says so. Only `<sup>`/`<sub>` are marked: a superscript written as
`<content styleCode="superscript">` is not, in the answer or in `text_marked`. Inside the marks
the answer keeps its own rules (a line break is a space, a footnote is its text), so the
contents can differ from `text_marked`. Joined bare, a footnote mark stuck to the number before it: omeprazole's "41 %, footnote
1" (`41<sup>1</sup>`) read `411`. The marks are part of each unit, so a quote that contains a
superscript must contain its mark too. Characters `^ _ { }` that the label itself contains are
not escaped here (unlike `text_marked`).

A missing unit, or a whole tool result larger than `max_chars` (the full JSON, not only the text),
returns the error `ANSWER_INCOMPLETE` instead of a cut or partial answer. Pass your own input
limit as `max_chars`: ODD cannot know it otherwise.

The rules, the phrase list and the matching rule are sealed in odd-tracker
`seals/pbi40/PREREG_40.md`. The code is in `src/odd/answer.py`.

## Worked example: Eliquis

Preserve the document once with the CLI, then drive the four tools in order.

**1. Find it.**

```json
{"name": "odd_find_documents", "arguments": {"query": "apixaban"}}
```

```json
{
 "candidate_count": 1,
 "selection_performed": false,
 "candidates": [{
   "set_id": "e9481622-7cc6-418a-acb6-c5450daae9b0",
   "source_version": "30",
   "effective_date": "2025-04-17",
   "label_repository": "DailyMed",
   "jurisdiction": "United States",
   "raw_sha256": "d6549bce...e101e1aa",
   "source_url": "https://dailymed.nlm.nih.gov/dailymed/services/v2/spls/e9481622-7cc6-418a-acb6-c5450daae9b0.xml"
 }]
}
```

**2. See what it contains.**

```json
{"name": "odd_get_section_index",
 "arguments": {"set_id": "e9481622-7cc6-418a-acb6-c5450daae9b0"}}
```

**3. Take only the sections you need, with the FDA record.**

```json
{"name": "odd_get_evidence_slice",
 "arguments": {"set_id": "e9481622-7cc6-418a-acb6-c5450daae9b0",
               "section_codes": ["34067-9", "34071-1"],
               "application_number": "NDA202155"}}
```

`returned_section_codes` holds those two codes and nothing else;
`drugs_fda.status` is `EXACT`, and every FDA row carries its `zip_member`,
`row_number`, `row_sha256`, and the archive's own digest.

**4. Re-verify.**

```json
{"name": "odd_verify_document",
 "arguments": {"set_id": "e9481622-7cc6-418a-acb6-c5450daae9b0",
               "application_number": "NDA202155"}}
```

The preserved label is re-hashed, all 88 anchors are re-resolved from it, the
preserved FDA archive is re-hashed, and the cited rows are re-read from it by
member and row number — all without a single retrieval.

## Tests

```console
python -m pytest tests/mcp -q
```

`tests/mcp/test_tools.py` covers the tool surface, `tests/mcp/test_protocol.py`
drives the whole Eliquis question through a real MCP client session,
`tests/mcp/test_stdio_entry.py` starts `python -m odd.mcp` as a process and
speaks JSON-RPC to it, and `tests/mcp/test_offline.py` runs the whole surface
with connections off this machine refused at the socket, comparing the data root
file by file and digest by digest before and after every call. All of them run
from committed fixtures with no network access.
