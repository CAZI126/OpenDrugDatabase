"""verify-diff replays the history the diff was made with (#54 K9).

A diff generated before any DailyMed history was known stores no history
snapshot. verify-diff then asked for the latest snapshot, so once history was
stored later it replayed a different ordering and called a correct diff
"differs from the stored artifact".
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from tests.odd002_support import temporal_service


def test_a_diff_made_without_history_still_verifies_after_history_arrives(
    tmp_path: Path,
) -> None:
    app, old_id, new_id = temporal_service(tmp_path)
    with sqlite3.connect(app.repository.path) as connection:
        snapshots = connection.execute("SELECT * FROM lineage_history_snapshots").fetchall()
        entries = connection.execute("SELECT * FROM lineage_history_entries").fetchall()
        assert snapshots and entries
        connection.execute("DELETE FROM lineage_history_entries")
        connection.execute("DELETE FROM lineage_history_snapshots")

    made = app.diff_documents(old_id, new_id).diff
    assert made.ordering.history_snapshot_id is None
    assert app.verify_diff(made.diff_id).ok

    with sqlite3.connect(app.repository.path) as connection:
        marks = ",".join("?" * len(snapshots[0]))
        connection.executemany(
            f"INSERT INTO lineage_history_snapshots VALUES ({marks})", snapshots
        )
        marks = ",".join("?" * len(entries[0]))
        connection.executemany(f"INSERT INTO lineage_history_entries VALUES ({marks})", entries)

    result = app.verify_diff(made.diff_id)
    assert result.ok, [check.message for check in result.checks if not check.ok]


def test_a_diff_made_with_history_still_verifies(tmp_path: Path) -> None:
    app, old_id, new_id = temporal_service(tmp_path)
    made = app.diff_documents(old_id, new_id).diff
    assert made.ordering.history_snapshot_id is not None
    assert app.verify_diff(made.diff_id).ok


def test_a_newer_history_snapshot_does_not_change_an_older_diff(tmp_path: Path) -> None:
    app, old_id, new_id = temporal_service(tmp_path)
    made = app.diff_documents(old_id, new_id).diff
    with sqlite3.connect(app.repository.path) as connection:
        (snapshot,) = connection.execute("SELECT * FROM lineage_history_snapshots").fetchall()
        entries = connection.execute("SELECT * FROM lineage_history_entries").fetchall()
        newer_id = "00000000-0000-4000-8000-0000000000ff"
        connection.execute(
            "INSERT INTO lineage_history_snapshots VALUES (?,?,?,?,?,?)",
            (newer_id, snapshot[1], snapshot[2], "2099-01-01T00:00:00Z", "f" * 64, snapshot[5]),
        )
        connection.executemany(
            "INSERT INTO lineage_history_entries VALUES (?,?,?,?,?,?)",
            [(newer_id, row[1], row[2], "2000-01-01", "Jan 01, 2000", row[5]) for row in entries],
        )

    result = app.verify_diff(made.diff_id)
    assert result.ok, [check.message for check in result.checks if not check.ok]


@pytest.mark.xfail(
    strict=True, reason="K9 review: older version dated from an earlier snapshot at diff time"
)
def test_a_diff_whose_newest_snapshot_lacks_the_older_version_still_verifies(
    tmp_path: Path,
) -> None:
    # The newest snapshot lists only the newer version, so when the diff is
    # made the older version's publication date comes from an earlier snapshot.
    # verify-diff must date it the same way.
    app, old_id, new_id = temporal_service(tmp_path)
    with sqlite3.connect(app.repository.path) as connection:
        (snapshot,) = connection.execute("SELECT * FROM lineage_history_snapshots").fetchall()
        (new_version,) = connection.execute(
            """
            SELECT sd.source_version FROM regulatory_documents rd
            JOIN source_documents sd ON sd.id = rd.source_document_row_id
            WHERE rd.id = ?
            """,
            (new_id,),
        ).fetchone()
        (entry,) = connection.execute(
            "SELECT * FROM lineage_history_entries WHERE source_version = ?", (new_version,)
        ).fetchall()
        newer_id = "00000000-0000-4000-8000-0000000000fe"
        connection.execute(
            "INSERT INTO lineage_history_snapshots VALUES (?,?,?,?,?,?)",
            (newer_id, snapshot[1], snapshot[2], "2099-01-01T00:00:00Z", "e" * 64, snapshot[5]),
        )
        connection.execute(
            "INSERT INTO lineage_history_entries VALUES (?,?,?,?,?,?)",
            (newer_id, entry[1], entry[2], entry[3], entry[4], 0),
        )

    made = app.diff_documents(old_id, new_id).diff
    assert made.ordering.history_snapshot_id == newer_id
    result = app.verify_diff(made.diff_id)
    assert result.ok, [check.message for check in result.checks if not check.ok]
