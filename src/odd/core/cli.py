"""The ``odd-core`` command line: the minimal path, and nothing attached to it.

This entry point deliberately imports only the core pipeline. It does not reach
the batch, enrichment, cohort, or research code paths, so the mainline stays
runnable and reviewable on its own.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any, TextIO

from odd.catalog import CatalogError, build_document_catalog, verify_document_catalog
from odd.core.batch import read_manifest, read_set_id_file, run_batch
from odd.core.evidence import UNKNOWN
from odd.core.outcome import TransportOutcome, outcome_for_error, outcome_for_result
from odd.core.pipeline import CorePipeline
from odd.core.selective import CORE_INDEX_SCHEMA_VERSION
from odd.errors import ODDError
from odd.provenance.canonical import canonical_json_bytes

# Neither success nor absence: the caller must narrow the identity, or the
# official listing was not observed completely enough to answer. ``extract``
# and ``run`` also use it when a section filter, or an application-number filter
# on a slice or a whole bundle, matched nothing (#54 K3), so a script can tell
# "nothing matched" from an error (exit 1).
_UNRESOLVED_EXIT = 2


def _no_section_matched(arguments: argparse.Namespace, payload: dict[str, Any]) -> bool:
    """True when a section filter was given and no section was returned."""

    if getattr(arguments, "index_only", False):
        return False
    codes = [value for value in arguments.section_code if value.strip()]
    names = [value for value in arguments.section_name if value.strip()]
    # A slice takes section codes only, so a heading alone asks for sections and
    # gets none: that is a filter that matched nothing too (outcome table v3).
    if not (codes or names):
        return False
    block = payload.get("completeness") if arguments.slice_only else payload.get("extraction")
    return isinstance(block, dict) and block.get("returned_section_count") == 0


def _no_application_matched(arguments: argparse.Namespace, payload: dict[str, Any]) -> bool:
    """True when a slice or a whole bundle asked for FDA rows by number and got none."""

    if getattr(arguments, "index_only", False):
        # An index is never SUCCESS (outcome table, Rule 3), so this status would add
        # nothing there; it is left as it was.
        return False
    if not arguments.include_drugsfda:
        return False
    if not any(value.strip() for value in arguments.application_number):
        return False
    # A slice keeps its FDA rows under regulatory_evidence, a whole bundle under
    # regulatory_sources; the request and the rule are the same (outcome table v3).
    key = "regulatory_evidence" if arguments.slice_only else "regulatory_sources"
    evidence = payload.get(key)
    if not isinstance(evidence, list):
        return False
    # For a label that names no application ODD keeps one row whose number reads
    # UNKNOWN; asking for "UNKNOWN" does not make that row a match. Otherwise the
    # rule for section codes holds: one requested number that matched is
    # something matched; none matched is an empty answer (outcome table v3).
    return not any(
        isinstance(source, dict)
        and str(source.get("application_number", UNKNOWN)).casefold() != UNKNOWN.casefold()
        for source in evidence
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="odd",
        description=(
            "Deliver official primary-source drug labeling to an AI with provenance and "
            "evidence locators, and verify it back against the preserved raw source."
        ),
    )
    _add_shared_options(parser)
    commands = parser.add_subparsers(dest="command", required=True)

    fetch = commands.add_parser(
        "fetch", help="retrieve the official source and preserve its exact bytes"
    )
    fetch.add_argument("--drug", required=True, help="official lookup term, e.g. Eliquis")
    fetch.add_argument("--set-id", help="official DailyMed set id, when the term is ambiguous")
    fetch.add_argument("--source-version", help="official SPL version")

    extract = commands.add_parser(
        "extract", help="extract sections from preserved bytes and write the AI bundle"
    )
    extract.add_argument("--set-id", required=True)
    extract.add_argument("--source-version")
    extract.add_argument("--drug", help="record the term the caller asked for")
    _add_section_filters(extract)
    _add_drugsfda_option(extract)
    _add_selective_options(extract)

    verify = commands.add_parser(
        "verify", help="walk a written bundle back to the preserved raw source"
    )
    verify.add_argument("--set-id", required=True)
    verify.add_argument("--source-version")
    _add_unii_option(verify)
    verify.add_argument(
        "--artifact",
        default="evidence.json",
        metavar="NAME",
        help=(
            "which written artifact to walk back: evidence.json (default), index.json, "
            "or a slice-<fingerprint>.json written by --slice"
        ),
    )

    run = commands.add_parser("run", help="fetch, extract, and verify in one pass")
    run.add_argument("--drug", required=True)
    run.add_argument("--set-id")
    run.add_argument("--source-version")
    _add_section_filters(run)
    _add_drugsfda_option(run)
    _add_unii_option(run)
    _add_selective_options(run)

    batch = commands.add_parser(
        "batch",
        help="put a caller-supplied list of official identities through the same path",
    )
    source = batch.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--manifest",
        type=Path,
        metavar="PATH",
        help=(
            "caller-written JSON manifest naming each document as drug, set_id, and "
            "source_version, in the order to convey them"
        ),
    )
    source.add_argument(
        "--set-id-file",
        type=Path,
        metavar="PATH",
        help="UTF-8 file with one official set id per line, in the order to process them",
    )
    batch.add_argument(
        "--drug",
        help=(
            "official lookup term to retrieve identities that are not preserved yet; "
            "without it, batch works only from already-preserved sources. A manifest "
            "row that names its own drug uses that instead"
        ),
    )
    batch.add_argument(
        "--verify-only",
        action="store_true",
        help=(
            "re-check already-preserved documents with no network access at all; "
            "identities that are not preserved are reported, never retrieved"
        ),
    )
    batch.add_argument(
        "--fetch-missing-by-set-id",
        action="store_true",
        help=(
            "retrieve identities that are not preserved yet by asking the official "
            "source for that set id alone, with no search and no drug name"
        ),
    )
    batch.add_argument(
        "--output", type=Path, metavar="PATH", help="write the batch report here as well"
    )
    _add_drugsfda_option(batch)

    catalog = commands.add_parser(
        "catalog",
        help="build or verify the derived metadata index used by MCP discovery",
    )
    catalog_commands = catalog.add_subparsers(dest="catalog_command", required=True)
    catalog_build = catalog_commands.add_parser(
        "build",
        help="build the catalog from preserved evidence or preserved raw SPL",
    )
    catalog_verify = catalog_commands.add_parser(
        "verify",
        help="verify catalog integrity and freshness without parsing SPL XML",
    )

    # Accept the shared options on either side of the subcommand.
    for subcommand in (fetch, extract, verify, run, batch, catalog):
        _add_shared_options(subcommand, subcommand_copy=True)
    for catalog_subcommand in (catalog_build, catalog_verify):
        _add_shared_options(catalog_subcommand, subcommand_copy=True)
    return parser


def _add_shared_options(
    parser: argparse.ArgumentParser, *, subcommand_copy: bool = False
) -> None:
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=argparse.SUPPRESS
        if subcommand_copy
        else Path(os.environ.get("ODD_DATA_DIR", "data")),
        help="data root holding raw/ and evidence/ (default: data)",
    )
    parser.add_argument(
        "--print-evidence",
        action="store_true",
        default=argparse.SUPPRESS if subcommand_copy else False,
        help="print the whole evidence bundle instead of a summary",
    )


def _add_selective_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--index-only",
        action="store_true",
        help=(
            "return a text-free index of what the document contains, so a caller can "
            "name the sections it wants instead of receiving the whole document"
        ),
    )
    parser.add_argument(
        "--slice",
        dest="slice_only",
        action="store_true",
        help=(
            "return only the named --section-code sections, matched exactly, never "
            "widened to their subsections unless --include-subsections is given"
        ),
    )
    parser.add_argument(
        "--include-subsections",
        action="store_true",
        help=(
            "with --slice only: also return every subsection of each named section, "
            "in document order, each marked with the named section it came with"
        ),
    )
    parser.add_argument(
        "--application-number",
        action="append",
        default=[],
        metavar="NUMBER",
        help="return only FDA rows for this application number (repeatable, exact match)",
    )


def _add_unii_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--unii",
        default=None,
        metavar="UNII",
        help=(
            "also check that the document declares this active-ingredient UNII "
            "(substance or active moiety); a mismatch or a document with no UNII fails"
        ),
    )


def _add_drugsfda_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--include-drugsfda",
        action="store_true",
        help=(
            "also preserve the official Drugs@FDA archive and cite what it states "
            "about this label's FDA application (off by default)"
        ),
    )


def _add_section_filters(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--section-code",
        action="append",
        default=[],
        metavar="LOINC",
        help="return only sections with this official section code (repeatable)",
    )
    parser.add_argument(
        "--section-name",
        action="append",
        default=[],
        metavar="TEXT",
        help="return only sections whose official heading contains this text (repeatable)",
    )


def main(argv: Sequence[str] | None = None, stream: TextIO | None = None) -> int:
    parser = build_parser()
    arguments = parser.parse_args(argv)
    if any(
        not value.strip()
        for value in (
            *(getattr(arguments, "section_code", None) or []),
            *(getattr(arguments, "section_name", None) or []),
        )
    ):
        # A blank value matches no section, yet the bundle records no filter, so
        # the answer and its own re-check disagree (#54 K3). Stop before reading.
        parser.error("--section-code and --section-name must not be blank")
    if (
        getattr(arguments, "slice_only", False)
        and not getattr(arguments, "index_only", False)
        and not getattr(arguments, "section_code", None)
        and not getattr(arguments, "section_name", None)
        and not getattr(arguments, "include_drugsfda", False)
    ):
        # A slice returns only what it is asked for; asked for nothing, it is an
        # empty answer that run would call a success (#54 K3). FDA rows come only
        # with --include-drugsfda, so --application-number alone asks for none.
        parser.error("--slice needs --section-code or --include-drugsfda")
    if getattr(arguments, "unii", None) is not None and getattr(arguments, "index_only", False):
        # --index-only skips verification, so a UNII check would be silently dropped.
        parser.error("--unii needs verification and cannot be combined with --index-only")
    if getattr(arguments, "include_subsections", False) and (
        not getattr(arguments, "slice_only", False) or getattr(arguments, "index_only", False)
    ):
        # --index-only wins over --slice, so the switch would be dropped silently.
        parser.error("--include-subsections applies to --slice only, not --index-only")
    if getattr(arguments, "index_only", False) and (
        getattr(arguments, "section_code", None) or getattr(arguments, "section_name", None)
    ):
        # An index names every section, so a filter would be dropped silently (#54 K3).
        parser.error("--section-code and --section-name cannot be combined with --index-only")
    if getattr(arguments, "slice_only", False) and getattr(arguments, "section_name", None):
        # A slice takes section codes only; the name would be dropped silently (#54 K3).
        parser.error("--section-name cannot be combined with --slice; use --section-code")
    pipeline = CorePipeline(data_root=arguments.data_dir)
    try:
        payload, code = _dispatch(pipeline, arguments)
    except CatalogError as error:
        _emit(error.as_dict(), stream)
        return 1
    except ODDError as error:
        _emit(
            {
                "error": error.as_dict(),
                "status": "error",
                "transport_outcome": outcome_for_error(error.category).value,
            },
            stream,
        )
        return 1
    if arguments.command not in _NO_OUTCOME_COMMANDS and "transport_outcome" not in payload:
        payload = {**payload, "transport_outcome": _result_outcome(arguments, payload).value}
    _emit(payload if arguments.print_evidence else _summarize(payload), stream)
    return code


# PBI #37 leaves these commands' output unchanged (docs/transport_outcome_table.md).
_NO_OUTCOME_COMMANDS = frozenset({"batch", "catalog"})


def _result_outcome(arguments: argparse.Namespace, payload: dict[str, Any]) -> TransportOutcome:
    return outcome_for_result(
        arguments.command,
        str(payload.get("status", "")),
        set_id_pinned=getattr(arguments, "set_id", None) is not None,
        version_pinned=getattr(arguments, "source_version", None) is not None,
    )


def _dispatch(
    pipeline: CorePipeline, arguments: argparse.Namespace
) -> tuple[dict[str, Any], int]:
    if arguments.command == "catalog":
        if arguments.catalog_command == "build":
            return (
                build_document_catalog(
                    pipeline.data_root,
                    parser=pipeline.parser,
                    clock=pipeline.clock,
                ),
                0,
            )
        return verify_document_catalog(pipeline.data_root), 0

    if arguments.command == "fetch":
        result = pipeline.acquire(
            arguments.drug,
            set_id=arguments.set_id,
            source_version=arguments.source_version,
        )
        return result.as_dict(), _UNRESOLVED_EXIT if result.raw is None else 0

    if arguments.command == "extract":
        evidence = pipeline.extract(
            arguments.set_id,
            arguments.source_version,
            requested_term=arguments.drug,
            section_codes=tuple(arguments.section_code),
            section_name_contains=tuple(arguments.section_name),
            include_drugsfda=arguments.include_drugsfda,
            index_only=arguments.index_only,
            slice_only=arguments.slice_only,
            application_numbers=tuple(arguments.application_number),
            include_subsections=arguments.include_subsections,
        )
        # A filter that matched nothing still writes its bundle, which says so;
        # the command must not call that a success either (#54 K3).
        if _no_section_matched(arguments, evidence.payload):
            status = "no_matching_sections"
        elif _no_application_matched(arguments, evidence.payload):
            status = "no_matching_applications"
        else:
            status = "extracted"
        return (
            {
                "evidence": evidence.payload,
                "evidence_path": str(evidence.path),
                "evidence_status": evidence.status,
                "status": status,
            },
            0 if status == "extracted" else _UNRESOLVED_EXIT,
        )

    if arguments.command == "batch":
        identities = (
            read_manifest(arguments.manifest)
            if arguments.manifest is not None
            else read_set_id_file(arguments.set_id_file)
        )
        batch_report = run_batch(
            pipeline,
            identities,
            drug=arguments.drug,
            include_drugsfda=arguments.include_drugsfda,
            fetch_missing_by_set_id=arguments.fetch_missing_by_set_id,
            verify_only=arguments.verify_only,
        )
        if arguments.output is not None:
            arguments.output.parent.mkdir(parents=True, exist_ok=True)
            arguments.output.write_bytes(canonical_json_bytes(batch_report) + b"\n")
        # A batch that ran is a batch that succeeded; per-item outcomes are inside.
        return batch_report, 0 if batch_report["status_counts"]["error"] == 0 else 1

    if arguments.command == "verify":
        evidence = pipeline.load_evidence(
            arguments.set_id, arguments.source_version, file_name=arguments.artifact
        )
        report = pipeline.verify(evidence.payload, expected_unii=arguments.unii)
        status = "verified" if report.ok else "verification_failed"
        return (
            {
                "evidence_path": str(evidence.path),
                "status": status,
                # Decided here, from what was loaded: an index is known by its
                # schema, not by the name the caller typed (table v2).
                "transport_outcome": outcome_for_result(
                    "verify",
                    status,
                    set_id_pinned=True,
                    version_pinned=arguments.source_version is not None,
                    is_index=evidence.payload.get("schema_version") == CORE_INDEX_SCHEMA_VERSION,
                ).value,
                "verification": report.as_dict(),
            },
            0 if report.ok else 1,
        )

    run = pipeline.run(
        arguments.drug,
        set_id=arguments.set_id,
        source_version=arguments.source_version,
        section_codes=tuple(arguments.section_code),
        section_name_contains=tuple(arguments.section_name),
        include_drugsfda=arguments.include_drugsfda,
        index_only=arguments.index_only,
        slice_only=arguments.slice_only,
        application_numbers=tuple(arguments.application_number),
        expected_unii=arguments.unii,
        include_subsections=arguments.include_subsections,
    )
    if run["status"] in {"ambiguous", "unknown"}:
        return run, _UNRESOLVED_EXIT
    if run["status"] == "verified" and _no_section_matched(arguments, run["evidence"]):
        # The checks passed on a bundle with no section in it. Not a success
        # (outcome table v3, #54 K3): say so, the way extract does.
        return {**run, "status": "no_matching_sections"}, _UNRESOLVED_EXIT
    if run["status"] == "verified" and _no_application_matched(arguments, run["evidence"]):
        # A slice or a whole bundle that asked for FDA rows by number and got none:
        # the same kind of empty answer, so the same kind of outcome (outcome table v3).
        return {**run, "status": "no_matching_applications"}, _UNRESOLVED_EXIT
    return run, 0 if run["status"] in {"verified", "indexed"} else 1


def _emit(payload: dict[str, Any], stream: TextIO | None) -> None:
    """Write UTF-8 JSON without wrapping the stdout buffer.

    Building a second TextIOWrapper over ``sys.stdout.buffer`` lets whichever
    wrapper is finalized first close the shared buffer, which silently discarded
    anything the other had written -- ``--help`` printed nothing at all.
    """

    text = canonical_json_bytes(payload).decode("utf-8") + "\n"
    if stream is not None:
        stream.write(text)
        return
    buffer = getattr(sys.stdout, "buffer", None)
    if buffer is None:
        sys.stdout.write(text)
        return
    buffer.write(text.encode("utf-8"))
    buffer.flush()


def _summarize(payload: dict[str, Any]) -> dict[str, Any]:
    """Replace section text with its length so a terminal stays readable."""

    evidence = payload.get("evidence")
    if not isinstance(evidence, dict):
        return payload
    sections = evidence.get("sections")
    if not isinstance(sections, list):
        return payload
    trimmed = dict(evidence)
    trimmed["sections"] = [
        {**section, "text": f"<{len(section.get('text', ''))} characters omitted>"}
        if isinstance(section, dict)
        else section
        for section in sections
    ]
    return {**payload, "evidence": trimmed}


if __name__ == "__main__":  # pragma: no cover - module entry point
    raise SystemExit(main())
