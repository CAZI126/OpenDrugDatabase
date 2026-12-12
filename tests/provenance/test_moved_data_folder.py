"""Audit D7: stored raw paths still resolve after the data folder is moved.

The database keeps the absolute path of each preserved raw file. When the data
folder is moved, those paths point at the old place. The stored rows are kept
as they are; reading falls back to the same file under the current raw store,
and the SHA-256 check still decides whether it is the right file.
"""

from __future__ import annotations

import shutil
import sqlite3
from pathlib import Path

import pytest

from odd.service import create_service
from tests.odd002_support import temporal_service
from tests.odd_support import SET_ID, FixedClock, fetched_service


def _move(tmp_path: Path):
    """Move the data folder, keep the database where it is, and reopen."""

    moved = tmp_path / "moved" / "data"
    moved.parent.mkdir()
    shutil.move(str(tmp_path / "data"), str(moved))
    return create_service(
        data_root=moved,
        database_path=tmp_path / "odd.sqlite3",
        clock=FixedClock(),
    )


def _stored_paths(database: Path) -> list[tuple[str, str]]:
    with sqlite3.connect(database) as connection:
        return connection.execute(
            "SELECT raw_path, metadata_path FROM source_documents ORDER BY id"
        ).fetchall()


def _check(result, name: str):
    return next(item for item in result.checks if item.name == name)


@pytest.fixture
def moved(tmp_path: Path):
    application = fetched_service(tmp_path)
    outcome = application.ingest(SET_ID)
    before = _stored_paths(application.repository.path)
    return _move(tmp_path), outcome.document_id, before, tmp_path


def test_verify_still_passes_after_the_data_folder_moves(moved) -> None:
    application, document_id, _before, _tmp = moved

    result = application.verify(document_id)

    assert _check(result, "raw_sha256").ok, _check(result, "raw_sha256").message
    assert _check(result, "raw_metadata").ok, _check(result, "raw_metadata").message
    assert result.ok is True


def test_the_stored_paths_are_not_rewritten(moved) -> None:
    application, document_id, before, _tmp = moved

    application.verify(document_id)

    assert _stored_paths(application.repository.path) == before


def test_a_changed_file_in_the_new_place_still_fails(moved) -> None:
    application, document_id, before, tmp_path = moved
    old_label = Path(before[0][0])
    new_label = tmp_path / "moved" / old_label.relative_to(tmp_path)
    new_label.write_bytes(new_label.read_bytes() + b"<!-- changed -->")

    result = application.verify(document_id)

    assert _check(result, "raw_sha256").ok is False
    assert result.ok is False


def test_a_file_missing_in_both_places_still_fails_and_names_the_stored_path(moved) -> None:
    application, document_id, before, tmp_path = moved
    old_label = Path(before[0][0])
    (tmp_path / "moved" / old_label.relative_to(tmp_path)).unlink()

    result = application.verify(document_id)

    check = _check(result, "raw_sha256")
    assert check.ok is False
    assert "could not be read" in check.message
    assert before[0][0] in check.message


def test_a_windows_path_stored_on_another_machine_still_resolves(moved) -> None:
    """A database copied from a Windows PC keeps paths like D:\\...\\label.xml."""

    application, document_id, before, _tmp = moved
    raw_path, metadata_path = before[0]
    tail = Path(raw_path).parts[-4:-1]
    windows = "D:\\OpenDrugDatabase\\data\\raw\\" + "\\".join(tail)
    with sqlite3.connect(application.repository.path) as connection:
        connection.execute(
            "UPDATE source_documents SET raw_path = ?, metadata_path = ?",
            (windows + "\\label.xml", windows + "\\metadata.json"),
        )
        connection.commit()

    result = application.verify(document_id)

    assert result.ok is True, [c.message for c in result.checks if not c.ok]


def test_only_the_label_and_metadata_names_are_looked_up(moved) -> None:
    application, document_id, before, _tmp = moved
    other = str(Path(before[0][0]).with_name("source.zip"))
    with sqlite3.connect(application.repository.path) as connection:
        connection.execute("UPDATE source_documents SET raw_path = ?", (other,))
        connection.commit()

    result = application.verify(document_id)

    assert _check(result, "raw_sha256").ok is False


def test_a_diff_still_works_after_the_data_folder_moves(tmp_path: Path) -> None:
    _application, old_id, new_id = temporal_service(tmp_path)

    application = _move(tmp_path)
    result = application.diff_documents(old_id, new_id)

    assert result.diff.old_document_id == old_id
    assert application.verify_diff(result.diff.diff_id).ok is True


def _copy(tmp_path: Path):
    """Copy the data folder and leave the old one in place."""

    copied = tmp_path / "copied" / "data"
    shutil.copytree(tmp_path / "data", copied)
    return create_service(
        data_root=copied,
        database_path=tmp_path / "odd.sqlite3",
        clock=FixedClock(),
    ), copied


def test_a_copy_left_in_the_old_place_is_not_read_instead(tmp_path: Path) -> None:
    """Verify reads the folder being used, not an old copy the database points at."""

    first = fetched_service(tmp_path)
    outcome = first.ingest(SET_ID)
    raw_path = Path(_stored_paths(first.repository.path)[0][0])
    application, copied = _copy(tmp_path)
    in_copy = copied / raw_path.relative_to(tmp_path / "data")
    in_copy.write_bytes(in_copy.read_bytes() + b"<!-- changed -->")

    result = application.verify(outcome.document_id)

    check = _check(result, "raw_sha256")
    assert check.ok is False
    assert str(in_copy) in check.message


def test_verify_names_the_path_it_read_after_a_move(moved) -> None:
    application, document_id, before, tmp_path = moved

    check = _check(application.verify(document_id), "raw_sha256")

    new_label = tmp_path / "moved" / Path(before[0][0]).relative_to(tmp_path)
    assert str(new_label) in check.message
    assert before[0][0] in check.message


def test_a_diff_keeps_the_stored_raw_path_in_its_metadata(tmp_path: Path) -> None:
    first, old_id, new_id = temporal_service(tmp_path)
    old_stored = first.repository.get_source_record(old_id)["raw_path"]
    new_stored = first.repository.get_source_record(new_id)["raw_path"]

    application = _move(tmp_path)
    result = application.diff_documents(old_id, new_id)

    assert old_stored != new_stored
    assert result.diff.old_provenance is not None
    assert result.diff.new_provenance is not None
    assert result.diff.old_provenance.raw_path == old_stored
    assert result.diff.new_provenance.raw_path == new_stored


def test_an_unmoved_folder_reads_the_stored_paths_and_says_nothing_new(tmp_path: Path) -> None:
    application = fetched_service(tmp_path)
    outcome = application.ingest(SET_ID)
    raw_path, metadata_path = _stored_paths(application.repository.path)[0]
    source = application.repository.get_source_record(outcome.document_id)

    check = _check(application.verify(outcome.document_id), "raw_sha256")

    assert application.repository.locate_raw_file(source, "raw_path") == Path(raw_path)
    assert application.repository.locate_raw_file(source, "metadata_path") == Path(metadata_path)
    assert check.ok is True
    assert "read from" not in check.message


def test_metadata_is_read_from_the_folder_in_use(moved) -> None:
    application, document_id, before, tmp_path = moved
    new_metadata = tmp_path / "moved" / Path(before[0][1]).relative_to(tmp_path)
    new_metadata.write_bytes(b"{}")

    result = application.verify(document_id)

    assert _check(result, "raw_metadata").ok is False
