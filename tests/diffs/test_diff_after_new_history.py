"""A diff asked for again after a newer history was stored (audit D6).

A diff's identity is its two documents and the diff engine version; the
DailyMed history it was ordered against is recorded inside it. Storing a newer
history and asking for the same pair again used to rebuild the diff against the
newest history, collide with the stored one, and stop with
DiffArtifactConflict.

The stored diff is now returned as it is, rebuilt against the history it was
made from, and the result says that a newer history exists. Nothing stored
changes and no identifier changes.
"""

from __future__ import annotations

import io
import json
from dataclasses import replace
from datetime import timedelta

import pytest

from odd.cli.main import run_cli
from odd.models import DailyMedHistory
from tests.odd002_support import SET_ID, temporal_service

XFAIL = pytest.mark.xfail(
    reason="audit D6: the same pair after a newer history stops with a conflict",
    strict=True,
)


def store_newer_history(application, lineage_id: str) -> str:
    """Store a second history for the lineage, newer than the one already there."""

    _old_snapshot, entries = application.repository.get_history_entries(lineage_id)
    newer = DailyMedHistory(
        source_document_id=SET_ID,
        title="newer history",
        entries=entries,
        source_url="https://dailymed.example/history/newer",
        retrieved_at=application.clock() + timedelta(days=1),
        raw_body=b'{"newer": true}',
        payload={},
    )
    snapshot_id, inserted = application.repository.store_history_snapshot(newer)
    assert inserted
    return snapshot_id


@pytest.fixture
def stored(tmp_path):
    application, old_id, new_id = temporal_service(tmp_path)
    first = application.diff_documents(old_id, new_id)
    lineage_id = application.repository.get_lineage_id_for_document(old_id)
    return application, old_id, new_id, first, lineage_id


@XFAIL
def test_the_same_pair_after_a_newer_history_returns_the_stored_diff(stored) -> None:
    application, old_id, new_id, first, lineage_id = stored
    newer = store_newer_history(application, lineage_id)

    again = application.diff_documents(old_id, new_id)

    assert again.already_stored is True
    assert again.canonical_json == first.canonical_json
    assert again.canonical_sha256 == first.canonical_sha256
    assert again.diff.ordering.history_snapshot_id == first.diff.ordering.history_snapshot_id
    assert again.newer_history_snapshot_id == newer


@XFAIL
def test_asking_by_version_behaves_the_same(stored) -> None:
    application, _old_id, _new_id, first, lineage_id = stored
    newer = store_newer_history(application, lineage_id)

    again = application.diff_versions(SET_ID, "29", "30")

    assert again.canonical_json == first.canonical_json
    assert again.newer_history_snapshot_id == newer


@XFAIL
def test_the_same_history_says_nothing_newer(stored) -> None:
    application, old_id, new_id, first, _lineage_id = stored

    again = application.diff_documents(old_id, new_id)

    assert again.canonical_json == first.canonical_json
    assert again.newer_history_snapshot_id is None


def test_nothing_stored_changes_and_the_diff_still_verifies(stored) -> None:
    application, old_id, new_id, first, lineage_id = stored
    store_newer_history(application, lineage_id)
    try:
        application.diff_documents(old_id, new_id)
    except Exception:  # noqa: BLE001 - before the fix this is the conflict
        pass

    kept = application.repository.get_diff_artifact(first.diff.diff_id)
    result = application.verify_diff(first.diff.diff_id)

    assert kept is not None
    assert bytes(kept["canonical_json"]) == first.canonical_json
    assert result.ok is True


@XFAIL
@pytest.mark.parametrize("format_name", ["json", "text"])
def test_the_command_line_says_a_newer_history_exists(stored, format_name: str) -> None:
    application, old_id, new_id, _first, lineage_id = stored
    newer = store_newer_history(application, lineage_id)
    stdout, stderr = io.StringIO(), io.StringIO()

    code = run_cli(
        ["diff", "--old-document", old_id, "--new-document", new_id, "--format", format_name],
        service=application,
        stdout=stdout,
        stderr=stderr,
    )

    assert code == 0, stderr.getvalue()
    if format_name == "json":
        payload = json.loads(stdout.getvalue())
        assert payload["newer_history_snapshot_id"] == newer
        assert "older history" in payload["history_note"]
    else:
        assert "older history" in stdout.getvalue()
        assert newer in stdout.getvalue()


def test_a_newer_history_is_kept_out_of_the_canonical_diff(stored) -> None:
    """The note sits beside the artifact, never inside it, so the bytes stay the same."""

    application, old_id, new_id, first, lineage_id = stored
    store_newer_history(application, lineage_id)
    try:
        again = application.diff_documents(old_id, new_id)
    except Exception:  # noqa: BLE001 - before the fix this is the conflict
        return
    assert "newer_history" not in json.loads(again.canonical_json)
    assert again.diff.diff_id == first.diff.diff_id


@XFAIL
def test_a_newer_history_with_other_dates_still_returns_the_stored_diff(stored) -> None:
    """The stored versions are dated from the diff's own history, not the newer one."""

    application, old_id, new_id, first, lineage_id = stored
    _snapshot, entries = application.repository.get_history_entries(lineage_id)
    redated = tuple(
        replace(
            entry,
            published_date=entry.published_date - timedelta(days=1)
            if entry.published_date is not None
            else None,
        )
        for entry in entries
    )
    newer = DailyMedHistory(
        source_document_id=SET_ID,
        title="newer history, other dates",
        entries=redated,
        source_url="https://dailymed.example/history/redated",
        retrieved_at=application.clock() + timedelta(days=2),
        raw_body=b'{"redated": true}',
        payload={},
    )
    newer_id, _inserted = application.repository.store_history_snapshot(newer)

    again = application.diff_documents(old_id, new_id)

    assert again.canonical_json == first.canonical_json
    assert again.newer_history_snapshot_id == newer_id
    assert application.verify_diff(first.diff.diff_id).ok is True


@XFAIL
def test_a_diff_stored_before_any_history_keeps_its_ordering(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A diff made with no history is rebuilt with no history, never the newest."""

    application, old_id, new_id = temporal_service(tmp_path)
    repository = application.repository
    real_entries = repository.get_history_entries
    real_document = repository.get_stored_document
    # Make the first diff as it would have been made before any history was stored.
    monkeypatch.setattr(
        repository, "get_history_entries", lambda lineage_id, snapshot_id=None: (None, ())
    )
    monkeypatch.setattr(
        repository,
        "get_stored_document",
        lambda document_id, **_kwargs: real_document(document_id, use_history=False),
    )
    first = application.diff_documents(old_id, new_id)
    monkeypatch.setattr(repository, "get_history_entries", real_entries)
    monkeypatch.setattr(repository, "get_stored_document", real_document)

    again = application.diff_documents(old_id, new_id)

    assert first.diff.ordering.history_snapshot_id is None
    assert again.canonical_json == first.canonical_json
    assert again.newer_history_snapshot_id is not None
    assert application.verify_diff(first.diff.diff_id).ok is True
