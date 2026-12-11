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


@pytest.mark.xfail(
    reason="#54 K9: verify-diff replays history recorded after the diff", strict=True
)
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
