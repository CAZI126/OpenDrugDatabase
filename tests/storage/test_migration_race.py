"""Two processes may run ``initialize_schema`` on the same new database.

Each one reads the applied versions first and then takes the write lock.
If the other process applied a migration in between, the late process
must skip it rather than create the same tables a second time.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

import pytest

import odd.storage.sqlite as sqlite_module
from odd.storage.sqlite import SQLiteRepository

_real_connect = sqlite3.connect


def _install_racing_connect(monkeypatch: pytest.MonkeyPatch, path: Path) -> list[str]:
    """Let another repository finish all migrations just before our first lock."""
    events: list[str] = []

    class RacingConnection(sqlite3.Connection):
        def execute(self, sql: str, *args: Any) -> sqlite3.Cursor:  # type: ignore[override]
            if sql == "BEGIN IMMEDIATE" and not events:
                events.append("other process migrated")
                monkeypatch.setattr(sqlite_module.sqlite3, "connect", _real_connect)
                SQLiteRepository(path).initialize_schema()
            return super().execute(sql, *args)

    def racing_connect(database: Any, *args: Any, **kwargs: Any) -> sqlite3.Connection:
        return _real_connect(database, *args, factory=RacingConnection, **kwargs)

    monkeypatch.setattr(sqlite_module.sqlite3, "connect", racing_connect)
    return events


@pytest.mark.xfail(
    strict=True, reason="K16: migrations are re-applied after another process applied them"
)
def test_late_process_skips_migrations_applied_meanwhile(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "odd.sqlite3"
    events = _install_racing_connect(monkeypatch, path)

    SQLiteRepository(path).initialize_schema()

    assert events == ["other process migrated"]
    with _real_connect(path) as connection:
        versions = sorted(
            str(row[0]) for row in connection.execute("SELECT version FROM schema_migrations")
        )
    assert versions == ["1", "2", "3", "4", "5"]


def test_initialize_schema_is_still_idempotent(tmp_path: Path) -> None:
    path = tmp_path / "odd.sqlite3"
    SQLiteRepository(path).initialize_schema()
    SQLiteRepository(path).initialize_schema()
    with _real_connect(path) as connection:
        count = connection.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
    assert count == 5
