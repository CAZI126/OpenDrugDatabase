"""Every quarantine record is kept, never answered by an older one (#54 K12).

QuarantineStore.record wrote failure.json only if it did not exist yet, then
returned its path either way. A second, different failure for the same
identity was dropped, and the caller was handed the first failure's file as
if it were the new record. The same happened when two set ids sanitize to
the same directory name.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from odd.errors import ParserFailure, ProvenanceValidationFailure
from odd.provenance.raw_store import QuarantineStore

HASH = "a" * 64
WHEN = datetime(2026, 12, 11, tzinfo=UTC)


def _record(store: QuarantineStore, *, set_id: str = "abc", error: object) -> Path:
    return store.record(
        set_id=set_id,
        source_version="1",
        raw_sha256=HASH,
        stage="ingestion",
        error=error,  # type: ignore[arg-type]
        recorded_at=WHEN,
    )


DROPPED = pytest.mark.xfail(
    reason="#54 K12: a second failure is dropped and the first file returned", strict=True
)


@DROPPED
def test_a_second_different_failure_is_kept_beside_the_first(tmp_path: Path) -> None:
    store = QuarantineStore(tmp_path)
    first = _record(store, error=ParserFailure("first error"))
    second = _record(store, error=ProvenanceValidationFailure("second, different error"))

    assert first != second
    assert json.loads(first.read_text())["diagnostic_message"] == "first error"
    assert json.loads(second.read_text())["diagnostic_message"] == "second, different error"


@DROPPED
def test_set_ids_that_share_a_directory_keep_their_own_records(tmp_path: Path) -> None:
    store = QuarantineStore(tmp_path)
    slash = _record(store, set_id="a/b", error=ParserFailure("for a/b"))
    underscore = _record(store, set_id="a_b", error=ParserFailure("for a_b"))

    assert json.loads(slash.read_text())["source_identity"]["set_id"] == "a/b"
    assert json.loads(underscore.read_text())["source_identity"]["set_id"] == "a_b"


def test_the_same_record_twice_is_one_file(tmp_path: Path) -> None:
    store = QuarantineStore(tmp_path)
    first = _record(store, error=ParserFailure("same"))
    again = _record(store, error=ParserFailure("same"))

    assert first == again
    assert len(list(first.parent.glob("failure*.json"))) == 1
