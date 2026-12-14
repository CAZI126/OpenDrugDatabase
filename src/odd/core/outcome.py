"""One trust word for every core result (PBI #37, A5 + A6).

The table this module implements is sealed in ``docs/transport_outcome_table.md`` (v3).
Change both together, and only with PO approval.
"""

from __future__ import annotations

from enum import StrEnum

from odd.errors import ErrorCategory


class TransportOutcome(StrEnum):
    SUCCESS = "SUCCESS"
    TRANSPORT_ONLY = "TRANSPORT_ONLY"
    FAIL = "FAIL"


# Rule 1: every error is FAIL. Spelled out per category so that a new category
# without a decision fails the test suite instead of silently getting a default.
ERROR_OUTCOMES: dict[ErrorCategory, TransportOutcome] = {
    ErrorCategory.NETWORK_FAILURE: TransportOutcome.FAIL,
    ErrorCategory.AMBIGUOUS_SOURCE_SELECTION: TransportOutcome.FAIL,
    ErrorCategory.SOURCE_NOT_FOUND: TransportOutcome.FAIL,
    ErrorCategory.MALFORMED_METADATA: TransportOutcome.FAIL,
    ErrorCategory.MALFORMED_XML: TransportOutcome.FAIL,
    ErrorCategory.MALFORMED_ARCHIVE: TransportOutcome.FAIL,
    ErrorCategory.UNSUPPORTED_DOCUMENT_STRUCTURE: TransportOutcome.FAIL,
    ErrorCategory.RAW_HASH_CONFLICT: TransportOutcome.FAIL,
    ErrorCategory.DUPLICATE_DOCUMENT: TransportOutcome.FAIL,
    ErrorCategory.PARSER_FAILURE: TransportOutcome.FAIL,
    ErrorCategory.DATABASE_FAILURE: TransportOutcome.FAIL,
    ErrorCategory.PROVENANCE_VALIDATION_FAILURE: TransportOutcome.FAIL,
    ErrorCategory.LINEAGE_MISMATCH: TransportOutcome.FAIL,
    ErrorCategory.AMBIGUOUS_DOCUMENT_VERSION: TransportOutcome.FAIL,
    ErrorCategory.DIFF_ARTIFACT_CONFLICT: TransportOutcome.FAIL,
    ErrorCategory.DIFF_VERIFICATION_FAILURE: TransportOutcome.FAIL,
    ErrorCategory.UTILIZATION_INPUT_INVALID: TransportOutcome.FAIL,
    ErrorCategory.CANDIDATE_LOOKUP_FAILED: TransportOutcome.FAIL,
    ErrorCategory.CANDIDATE_METADATA_INVALID: TransportOutcome.FAIL,
    ErrorCategory.NO_CANDIDATE: TransportOutcome.FAIL,
    ErrorCategory.NO_ACCEPTABLE_CANDIDATE: TransportOutcome.FAIL,
    ErrorCategory.AMBIGUOUS_SELECTION: TransportOutcome.FAIL,
    ErrorCategory.RAW_FETCH_FAILED: TransportOutcome.FAIL,
    ErrorCategory.VERIFICATION_FAILED: TransportOutcome.FAIL,
    ErrorCategory.BATCH_ARTIFACT_CONFLICT: TransportOutcome.FAIL,
    ErrorCategory.ENRICHMENT_INCOMPLETE: TransportOutcome.FAIL,
    ErrorCategory.ENRICHMENT_BUDGET_EXHAUSTED: TransportOutcome.FAIL,
    ErrorCategory.SOURCE_DRIFT: TransportOutcome.FAIL,
    ErrorCategory.ENRICHMENT_ARTIFACT_CONFLICT: TransportOutcome.FAIL,
}

# Rule 2: results that are not errors, per command.
_STATUS_OUTCOMES: dict[tuple[str, str], TransportOutcome] = {
    ("fetch", "fetched"): TransportOutcome.TRANSPORT_ONLY,
    ("fetch", "already_stored"): TransportOutcome.TRANSPORT_ONLY,
    ("fetch", "ambiguous"): TransportOutcome.FAIL,
    ("fetch", "unknown"): TransportOutcome.FAIL,
    ("verify", "verified"): TransportOutcome.SUCCESS,
    ("verify", "verification_failed"): TransportOutcome.FAIL,
    ("run", "verified"): TransportOutcome.SUCCESS,
    ("run", "indexed"): TransportOutcome.TRANSPORT_ONLY,
    # Table v3: a section filter matched nothing, so the bundle holds no section.
    ("run", "no_matching_sections"): TransportOutcome.TRANSPORT_ONLY,
    # Table v3: an application-number filter (slice or whole bundle) matched nothing.
    ("run", "no_matching_applications"): TransportOutcome.TRANSPORT_ONLY,
    ("run", "verification_failed"): TransportOutcome.FAIL,
    ("run", "ambiguous"): TransportOutcome.FAIL,
    ("run", "unknown"): TransportOutcome.FAIL,
}


def outcome_for_error(category: ErrorCategory) -> TransportOutcome:
    """Rule 1. An unknown category is FAIL, never anything better."""

    return ERROR_OUTCOMES.get(category, TransportOutcome.FAIL)


def outcome_for_result(
    command: str,
    status: str,
    *,
    set_id_pinned: bool = False,
    version_pinned: bool = False,
    is_index: bool = False,
) -> TransportOutcome:
    """Rules 2 and 3. A command or status not in the table is FAIL."""

    if command == "extract":
        return TransportOutcome.TRANSPORT_ONLY
    outcome = _STATUS_OUTCOMES.get((command, status), TransportOutcome.FAIL)
    if outcome is not TransportOutcome.SUCCESS:
        return outcome
    if command == "run" and not (set_id_pinned and version_pinned):
        # Rule 3 (A6): DailyMed chose the document or the version. Never SUCCESS.
        return TransportOutcome.TRANSPORT_ONLY
    if command == "verify" and (not version_pinned or is_index):
        # Table v2: verifying cannot upgrade a latest-mode result, and an index
        # has no passages to verify (``run --index-only`` is TRANSPORT_ONLY too).
        # "Index" is decided by the loaded content, never by the file name typed.
        return TransportOutcome.TRANSPORT_ONLY
    return outcome
