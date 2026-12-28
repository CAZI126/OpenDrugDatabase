"""Hand an AI a map of the evidence first, then only the parts it asks for.

Delivering a whole label costs the reader most of its attention before it has
read anything relevant. Instead ODD can publish an index -- what sections exist,
what they are called, whether they carry text, and where each one lives -- and
then return exactly the passages the caller names.

The index states what the source contains. It does not recommend, rank, score,
summarize, or interpret, and it carries no section text and no FDA row text.
Choosing what to read is the caller's job; ODD only says what is there.

Retrieval is exact-match on the codes the caller names. A parent section is not
silently widened to its subsections here: the index reports each section's
content status, so a caller that asks for a section carrying no text can see
that and name the subsections it wants.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

from odd.constants import PARSER_VERSION
from odd.core.drugsfda import DRUGSFDA_RECORD_VERSION
from odd.core.evidence import UNKNOWN, relative_to_root
from odd.core.markup import MARKUP_VERSION
from odd.core.tables import (
    TABLES_SCHEMA_VERSION,
    footnote_ids,
    media_by_id,
    section_highlights,
    section_images,
    section_layout,
)
from odd.errors import ProvenanceValidationFailure
from odd.models import NormalizedDocument, RawDocument, SourceSection
from odd.parsers.spl.parser import build_locator_map, parse_document_root
from odd.provenance.canonical import canonical_json_bytes
from odd.provenance.hashing import sha256_bytes

CORE_INDEX_SCHEMA_VERSION = "odd-core-index/1.0.0"
CORE_SLICE_SCHEMA_VERSION = "odd-core-evidence-slice/1.6.0"

COMPLETE = "COMPLETE"
INCOMPLETE = "INCOMPLETE"
FOUND = "FOUND"
NOT_FOUND = "NOT_FOUND"
# A requested application number the label itself does not state. ODD links
# only the numbers a label states, so the FDA archive is never consulted for
# such a number, and this is not the archive's NOT_FOUND (audit D5).
NOT_IN_LABEL = "NOT_IN_LABEL"

_INDEX_NOTE = (
    "This index states what the source contains. It carries no section text and no "
    "FDA row text, and it does not recommend, rank, or select. Name the section codes, "
    "the evidence locators, and the application numbers you want, and ODD returns "
    "exactly those by exact match. A section that states no code of its own can still "
    "be named: use the evidence_locator reported here."
)

__all__ = [
    "CORE_INDEX_SCHEMA_VERSION",
    "CORE_SLICE_SCHEMA_VERSION",
    "build_index_payload",
    "build_slice_payload",
    "index_view",
    "regulatory_index",
    "select_exact_sections",
]


def index_view(payload: dict[str, Any]) -> dict[str, Any]:
    """Read an index's ``document`` block through the ``label_source`` shape.

    An index names the same preserved bytes the full bundle names, only under
    shorter keys. Restating them here lets verification re-use the existing
    provenance and document-identity checks unchanged instead of growing a
    second, subtly different copy of them.
    """

    document = payload.get("document")
    if not isinstance(document, dict):
        return {}
    return {
        "raw_path": document.get("raw_path"),
        "raw_sha256": document.get("raw_sha256"),
        "raw_metadata_path": document.get("raw_metadata_path"),
        "regulatory_recipient": document.get("regulatory_recipient"),
        "jurisdiction": document.get("jurisdiction"),
        "repository": document.get("repository"),
        "official_document_id": {
            "scheme": "dailymed_set_id",
            "value": document.get("set_id"),
        },
        "document_version": {
            "scheme": "dailymed_spl_version",
            "value": document.get("source_version"),
        },
    }


def select_exact_sections(
    sections: tuple[SourceSection, ...], codes: tuple[str, ...]
) -> tuple[SourceSection, ...]:
    """Return only sections whose official code exactly matches one that was named.

    No subsection widening, no name matching, no ordering by relevance.
    """

    wanted = {value.strip().casefold() for value in codes if value.strip()}
    return tuple(
        section
        for section in sections
        if (section.source_section_code or "").casefold() in wanted
    )


def select_exact_locators(
    sections: tuple[SourceSection, ...], locators: tuple[str, ...]
) -> tuple[SourceSection, ...]:
    """Return only sections whose recorded position exactly matches one that was named.

    A section position is the one identifier every section has. A section code is
    not: real labels carry sections with no ``<code>`` at all, and one document can
    hold several of them, so a code cannot name one passage. The position the index
    already reports can.

    The match is exact and nothing else. No prefix, no ancestor, no descendant, no
    title, no guess: a locator naming a parent does not pull in its children, and
    one naming a child does not pull in its siblings.
    """

    wanted = {value.strip() for value in locators if value.strip()}
    return tuple(section for section in sections if section.source_locator in wanted)


def build_index_payload(
    normalized: NormalizedDocument,
    raw: RawDocument,
    *,
    data_root: Path,
    requested_term: str | None = None,
    regulatory_sources: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Describe every section and every reachable FDA table, with no content."""

    identity = raw.identity
    document = normalized.document
    return {
        "schema_version": CORE_INDEX_SCHEMA_VERSION,
        "document": {
            "set_id": identity.source_document_id,
            "source_version": identity.source_version,
            "official_url": identity.source_url or UNKNOWN,
            "raw_sha256": identity.raw_sha256,
            "raw_path": relative_to_root(raw.label_path, data_root),
            "raw_metadata_path": relative_to_root(raw.metadata_path, data_root),
            "regulatory_recipient": identity.authority,
            "jurisdiction": identity.jurisdiction,
            "document_title": document.title or UNKNOWN,
            "requested_term": requested_term or UNKNOWN,
            "publisher": "National Library of Medicine",
            "repository": "DailyMed",
            "fda_approval_status": UNKNOWN,
            "parser_version": PARSER_VERSION,
        },
        # A digest is not content: it cannot be read back into the passage it
        # covers, but it does let the index be walked back to the preserved bytes
        # and lets a caller confirm that a slice it receives later carries the
        # very passage the index described.
        "sections": [
            {
                "section_code": section.source_section_code or UNKNOWN,
                "section_name": section.original_heading or UNKNOWN,
                "content_status": section.content_status.value,
                "text_length": len(section.original_text),
                "depth": section.depth,
                "sequence_index": section.sequence_index,
                "evidence_locator": section.source_locator,
                "section_sha256": section.section_sha256,
                "text_sha256": sha256_bytes(section.original_text.encode("utf-8")),
            }
            for section in normalized.sections
        ],
        "regulatory_index": regulatory_index(regulatory_sources or [], data_root=data_root),
        "completeness": {
            "section_index": COMPLETE,
            "section_count": len(normalized.sections),
            "regulatory_index": _regulatory_completeness(regulatory_sources or []),
        },
        "retrieval_note": _INDEX_NOTE,
    }


def regulatory_index(
    regulatory_sources: list[dict[str, Any]], *, data_root: Path
) -> dict[str, Any]:
    """List the application numbers and tables reachable, without any row text."""

    if not regulatory_sources:
        return {
            "application_numbers": [],
            "archive_sha256": UNKNOWN,
            "available_tables": [],
            "matching_row_counts": {},
        }
    archive = regulatory_sources[0].get("archive", {})
    archive_path = data_root / str(archive.get("raw_path", ""))
    tables: list[str] = []
    try:
        with zipfile.ZipFile(archive_path) as handle:
            tables = sorted(handle.namelist())
    except (OSError, zipfile.BadZipFile):
        tables = []
    counts: dict[str, dict[str, int]] = {}
    numbers: list[str] = []
    for source in regulatory_sources:
        number = str(source.get("application_number", UNKNOWN))
        numbers.append(number)
        per_table: dict[str, int] = {}
        link = source.get("link")
        rows = (
            link.get("fda_evidence", {}).get("rows", [])
            if isinstance(link, dict)
            else []
        )
        for row in rows:
            if isinstance(row, dict):
                name = str(row.get("table_name", UNKNOWN))
                per_table[name] = per_table.get(name, 0) + 1
        counts[number] = dict(sorted(per_table.items()))
    return {
        "application_numbers": sorted(set(numbers)),
        # The per-table counts follow what an FDA record cites (audit D4).
        "record_version": DRUGSFDA_RECORD_VERSION,
        "archive_sha256": str(archive.get("raw_sha256", UNKNOWN)),
        "archive_raw_path": str(archive.get("raw_path", UNKNOWN)),
        "available_tables": tables,
        "matching_row_counts": counts,
    }


def build_slice_payload(
    normalized: NormalizedDocument,
    raw: RawDocument,
    *,
    data_root: Path,
    requested_section_codes: tuple[str, ...],
    requested_section_locators: tuple[str, ...] = (),
    requested_application_numbers: tuple[str, ...] = (),
    include_drugsfda: bool = False,
    regulatory_sources: list[dict[str, Any]] | None = None,
    regulatory_archive: dict[str, str] | None = None,
    section_payload: Any,
    include_subsections: bool = False,
    label_application_numbers: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Return exactly the passages and FDA rows that were named, and nothing else.

    With ``include_subsections`` on (it is off unless asked for), each named
    section also brings all of its descendants, and each descendant that was not
    itself named records the nearest named section it came with. Off, the slice
    is exactly what it has always been, byte for byte.

    ``label_application_numbers`` are the approval identifiers the label itself
    states, in any form, or ``None`` when they were not read. Every requested
    application number gets an answer in ``completeness``: the link status when
    the archive was consulted for it, ``NOT_IN_LABEL`` when the label does not
    state it, and ``UNKNOWN`` when the label states it but no link was made
    (FDA not consulted, or a form ODD does not link).
    """

    identity = raw.identity
    raw_path = relative_to_root(raw.label_path, data_root)
    # Two ways of naming a passage exactly, and no third way of naming it loosely.
    # A section reached by either is returned once, in the document's own order.
    by_code = select_exact_sections(normalized.sections, requested_section_codes)
    by_locator = select_exact_locators(normalized.sections, requested_section_locators)
    chosen = {id(section) for section in (*by_code, *by_locator)}
    selected = tuple(section for section in normalized.sections if id(section) in chosen)
    descended = _descendants_of(normalized.sections, selected) if include_subsections else {}
    if descended:
        widened = {section.section_id for section in selected} | set(descended)
        selected = tuple(
            section for section in normalized.sections if section.section_id in widened
        )
    present_codes = {
        (section.source_section_code or "").casefold() for section in normalized.sections
    }
    present_locators = {section.source_locator for section in normalized.sections}
    sources = regulatory_sources or []
    wanted_numbers = {
        value.strip().casefold() for value in requested_application_numbers if value.strip()
    }
    # The "label states no identifier" placeholder is not an application, so a
    # request for the word UNKNOWN never selects it (audit D5).
    kept = [
        source
        for source in sources
        if not wanted_numbers
        or (
            str(source.get("application_number", "")) != UNKNOWN
            and str(source.get("application_number", "")).casefold() in wanted_numbers
        )
    ]
    return {
        "schema_version": CORE_SLICE_SCHEMA_VERSION,
        "request": {
            "set_id": identity.source_document_id,
            "source_version": identity.source_version,
            "requested_section_codes": sorted(
                {value.strip() for value in requested_section_codes if value.strip()}
            ),
            "requested_section_locators": sorted(
                {value.strip() for value in requested_section_locators if value.strip()}
            ),
            "requested_application_numbers": sorted(
                {value.strip() for value in requested_application_numbers if value.strip()}
            ),
            "include_drugsfda": include_drugsfda,
            **({"include_subsections": True} if include_subsections else {}),
        },
        "label_source": {
            "publisher": "National Library of Medicine",
            "repository": "DailyMed",
            "regulatory_recipient": identity.authority,
            "jurisdiction": identity.jurisdiction,
            "official_document_id": {
                "scheme": "dailymed_set_id",
                "value": identity.source_document_id,
            },
            "official_url": identity.source_url or UNKNOWN,
            "document_version": {
                "scheme": "dailymed_spl_version",
                "value": identity.source_version,
            },
            "fda_approval_status": UNKNOWN,
            "raw_sha256": identity.raw_sha256,
            "raw_path": raw_path,
            "raw_metadata_path": relative_to_root(raw.metadata_path, data_root),
        },
        "label_evidence": _with_descent_marks(
            _with_tables(
                [
                    section_payload(section, raw_path=raw_path, raw_sha256=identity.raw_sha256)
                    for section in selected
                ],
                raw,
            ),
            selected,
            descended,
        ),
        "tables_schema_version": TABLES_SCHEMA_VERSION,
        "markup_version": MARKUP_VERSION,
        "regulatory_evidence": kept,
        "completeness": {
            **(
                {"regulatory_archive": regulatory_archive} if include_drugsfda else {}
            ),
            "section_index": COMPLETE,
            "requested_section_codes": {
                code: (FOUND if code.casefold() in present_codes else NOT_FOUND)
                for code in sorted(
                    {value.strip() for value in requested_section_codes if value.strip()}
                )
            },
            "requested_section_locators": {
                locator: (FOUND if locator in present_locators else NOT_FOUND)
                for locator in sorted(
                    {value.strip() for value in requested_section_locators if value.strip()}
                )
            },
            "returned_section_count": len(selected),
            "regulatory_index": (
                _regulatory_completeness(sources) if include_drugsfda else UNKNOWN
            ),
            "requested_application_numbers": _application_answers(
                kept, requested_application_numbers, label_application_numbers
            ),
        },
    }


def _application_answers(
    kept: list[dict[str, Any]],
    requested: tuple[str, ...],
    stated: tuple[str, ...] | None,
) -> dict[str, str]:
    """Answer for every requested application number, and for every cited one.

    A number the archive was consulted for keeps its link status, exactly as
    before. Any other requested number is answered too, never dropped: the label
    not stating it is ``NOT_IN_LABEL``; the label stating it with no link made
    (not asked, no archive preserved, or a form ODD does not link) is
    ``UNKNOWN``. Matching is case-blind, as the selection of rows is, so a
    number is answered once, under its upper-case spelling as the label's are.
    """

    answers = {
        str(source.get("application_number", UNKNOWN)): str(
            source.get("link", {}).get("status", UNKNOWN)
        )
        for source in kept
    }
    answered = {number.casefold() for number in answers}
    in_label = None if stated is None else {number.casefold() for number in stated}
    for value in sorted({value.strip() for value in requested if value.strip()}):
        key = value.casefold()
        if key in answered:
            continue
        answered.add(key)
        answers[value.upper()] = (
            NOT_IN_LABEL if in_label is not None and key not in in_label else UNKNOWN
        )
    return answers


def _descendants_of(
    sections: tuple[SourceSection, ...], named: tuple[SourceSection, ...]
) -> dict[str, str]:
    """Every section below a named one that was not itself named.

    Maps each such section's id to the locator of the nearest named section
    above it, found by walking parent links upward.
    """

    by_id = {section.section_id: section for section in sections}
    named_ids = {section.section_id for section in named}
    found: dict[str, str] = {}
    for section in sections:
        if section.section_id in named_ids:
            continue
        parent = section.parent_section_id
        seen: set[str] = set()
        while parent is not None and parent in by_id and parent not in seen:
            seen.add(parent)
            if parent in named_ids:
                found[section.section_id] = by_id[parent].source_locator
                break
            parent = by_id[parent].parent_section_id
    return found


def _with_descent_marks(
    items: list[dict[str, Any]],
    sections: tuple[SourceSection, ...],
    descended: dict[str, str],
) -> list[dict[str, Any]]:
    """Say, on each section returned only as a descendant, which named section it came with."""

    for item, section in zip(items, sections, strict=True):
        if section.section_id in descended:
            item["returned_as_descendant_of"] = descended[section.section_id]
    return items


def _with_tables(items: list[dict[str, Any]], raw: RawDocument) -> list[dict[str, Any]]:
    """Add each returned section's tables, read again from the preserved bytes.

    The bytes are checked against the recorded digest before they are read, so
    the rows and cells come from exactly the document the slice names. ``text``
    is left exactly as it was.
    """

    if not items:
        return items
    root = parse_document_root(
        Path(raw.label_path).read_bytes(), expected_raw_sha256=raw.identity.raw_sha256
    )
    locators = build_locator_map(root)
    by_locator = {value: element for element, value in locators.items()}
    parents = {child: parent for parent in root.iter() for child in parent}
    names = footnote_ids(root)
    media = media_by_id(root)
    for item in items:
        locator = item["evidence"]["xml_locator"]
        element = by_locator.get(locator)
        if element is None:
            # The passage came from these same bytes, so this cannot happen; if it
            # does, an empty layout would be a silent false answer.
            raise ProvenanceValidationFailure(
                "a returned section's locator does not resolve in the preserved raw "
                "source, so its tables and marked text cannot be read",
                details={"xml_locator": locator},
            )
        try:
            layout = section_layout(element, parents=parents, names=names)
        except ProvenanceValidationFailure as error:
            raise ProvenanceValidationFailure(
                error.message, details={**error.details, "xml_locator": locator}
            ) from error
        item["tables"] = layout["tables"]
        item["text_marked"] = layout["text_marked"]
        item["heading_marked"] = layout["heading_marked"]
        # Highlights sit outside <text>: returned beside it, never dropped silently.
        item["highlights"] = section_highlights(element, locators=locators, names=names)
        # A figure's caption sits outside <text>, often in another section: returned
        # beside the [image: ...] marks it belongs to (audit D2).
        item["images"] = section_images(
            element, locators=locators, names=names, media=media
        )
    return items


def _regulatory_completeness(regulatory_sources: list[dict[str, Any]]) -> str:
    """The archive was read completely only if every link reached a settled answer."""

    if not regulatory_sources:
        return UNKNOWN
    statuses = {
        str(source.get("link", {}).get("status", UNKNOWN)) for source in regulatory_sources
    }
    return INCOMPLETE if UNKNOWN in statuses else COMPLETE


def slice_fingerprint(payload: dict[str, Any]) -> str:
    """Name a slice file after everything that decides what is in it.

    Two different requests must not land on one file name, or writing the second
    silently destroys the first. Locators decide the contents just as codes do,
    so they belong in the name.

    A request that names no locator keeps the fingerprint it has always had, so
    slice files already written stay reachable. Anything naming a locator,
    asking for subsections (#5), or asking for Drugs@FDA rows (audit D3, since
    those rows change the contents as much as a section does) is fingerprinted
    over canonical JSON instead,
    which separates the fields structurally rather than by a delimiter a value
    could itself contain. The
    two forms cannot be confused: canonical JSON begins with a brace, and no
    section code does.

    The request block is already sorted and de-duplicated, so [A, B] and
    [B, A, A] arrive here identical and hash alike.
    """

    request = payload.get("request", {})
    codes = request.get("requested_section_codes", [])
    locators = request.get("requested_section_locators", [])
    numbers = request.get("requested_application_numbers", [])
    subsections = request.get("include_subsections") is True
    drugsfda = request.get("include_drugsfda") is True
    if not locators and not subsections and not drugsfda:
        material = f"{','.join(codes)}|{','.join(numbers)}".encode()
    else:
        material = canonical_json_bytes({
            "requested_application_numbers": list(numbers),
            "requested_section_codes": list(codes),
            "requested_section_locators": list(locators),
            **({"include_subsections": True} if subsections else {}),
            **({"include_drugsfda": True} if drugsfda else {}),
        })
    return sha256_bytes(material)[:12]
