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


def test_a_second_different_failure_is_kept_beside_the_first(tmp_path: Path) -> None:
    store = QuarantineStore(tmp_path)
    first = _record(store, error=ParserFailure("first error"))
    second = _record(store, error=ProvenanceValidationFailure("second, different error"))

    assert first != second
    assert json.loads(first.read_text())["diagnostic_message"] == "first error"
    assert json.loads(second.read_text())["diagnostic_message"] == "second, different error"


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


def test_the_same_failure_at_a_later_time_is_still_one_file(tmp_path: Path) -> None:
    # Found in review: the record holds recorded_at, so a retried fetch or a
    # resumed batch wrote one more file each time for the same failure.
    store = QuarantineStore(tmp_path)
    kwargs = {"set_id": "abc", "source_version": "1", "raw_sha256": HASH, "stage": "ingestion"}
    first = store.record(**kwargs, error=ParserFailure("same"), recorded_at=WHEN)
    later = store.record(
        **kwargs, error=ParserFailure("same"), recorded_at=datetime(2027, 1, 1, tzinfo=UTC)
    )
    other = store.record(
        **kwargs, error=ParserFailure("other"), recorded_at=datetime(2027, 1, 1, tzinfo=UTC)
    )
    other_later = store.record(
        **kwargs, error=ParserFailure("other"), recorded_at=datetime(2027, 2, 1, tzinfo=UTC)
    )

    assert later == first
    assert other_later == other != first
    assert len(list(first.parent.glob("failure*.json"))) == 2
    # The first time a failure was seen is what stays on file.
    assert json.loads(first.read_text())["recorded_at"].startswith("2026-12-11")


def test_explicit_record_id_cannot_mask_a_different_failure(tmp_path: Path) -> None:
    # Derive the fallback filename in a separate store, then occupy it via the API.
    reference = QuarantineStore(tmp_path / "reference")
    _record(reference, error=ParserFailure("first"))
    fallback = _record(reference, error=ParserFailure("second"))
    record_id = fallback.stem.removeprefix("failure-")

    store = QuarantineStore(tmp_path / "actual")
    first = _record(store, error=ParserFailure("first"))
    occupied = store.record(
        set_id="abc",
        source_version="1",
        raw_sha256=HASH,
        stage="ingestion",
        error=ParserFailure("explicit"),
        recorded_at=WHEN,
        quarantine_record_id=record_id,
    )
    assert occupied.name == fallback.name
    second = _record(store, error=ParserFailure("second"))
    assert len({first, occupied, second}) == 3
    assert json.loads(occupied.read_bytes())["diagnostic_message"] == "explicit"
    assert json.loads(second.read_bytes())["diagnostic_message"] == "second"
    assert _record(store, error=ParserFailure("second")) == second


def test_damaged_fallback_is_preserved_but_never_returned(tmp_path: Path) -> None:
    store = QuarantineStore(tmp_path)
    _record(store, error=ParserFailure("first"))
    damaged = _record(store, error=ParserFailure("second"))
    damaged.write_bytes(b"truncated")
    recovered = _record(store, error=ParserFailure("second"))
    assert recovered != damaged
    assert damaged.read_bytes() == b"truncated"
    assert json.loads(recovered.read_bytes())["diagnostic_message"] == "second"
    assert _record(store, error=ParserFailure("second")) == recovered
