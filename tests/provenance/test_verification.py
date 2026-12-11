"""Independent verification failure detection."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from tests.odd_support import SET_ID, fetched_service


def test_section_hash_corruption_is_detected(tmp_path: Path) -> None:
    application = fetched_service(tmp_path)
    outcome = application.ingest(SET_ID)
    with sqlite3.connect(application.repository.path) as connection:
        connection.execute(
            "UPDATE source_sections SET original_text = 'corrupted' WHERE sequence_index = 8"
        )
        connection.commit()
    result = application.verify(outcome.document_id)
    section_check = next(item for item in result.checks if item.name == "section_sha256")
    deterministic_check = next(
        item for item in result.checks if item.name == "deterministic_normalization"
    )
    assert result.ok is False
    assert section_check.ok is False
    # The stored canonical blob still reproduces; row-level corruption is independently detected.
    assert deterministic_check.ok is True


def test_required_provenance_corruption_is_detected(tmp_path: Path) -> None:
    application = fetched_service(tmp_path)
    outcome = application.ingest(SET_ID)
    with sqlite3.connect(application.repository.path) as connection:
        connection.execute("UPDATE source_documents SET provider = ''")
        connection.commit()
    result = application.verify(outcome.document_id)
    check = next(item for item in result.checks if item.name == "required_provenance")
    assert result.ok is False
    assert check.ok is False
    assert "provider" in check.message


# #54 K2: the rows that show / get_sections / diffs actually serve must match the
# normalized document. Deleting a section row or rewriting the title used to pass
# all seven checks.
def _served_check(application, document_id: str):
    result = application.verify(document_id)
    return result, next(item for item in result.checks if item.name == "served_read_model")


@pytest.mark.xfail(strict=True, reason="#54 K2: served rows are not compared")
def test_intact_document_passes_the_served_read_model_check(tmp_path: Path) -> None:
    application = fetched_service(tmp_path)
    outcome = application.ingest(SET_ID)
    result, check = _served_check(application, outcome.document_id)
    assert result.ok is True
    assert check.ok is True


@pytest.mark.xfail(strict=True, reason="#54 K2: served rows are not compared")
def test_deleted_section_row_is_detected(tmp_path: Path) -> None:
    application = fetched_service(tmp_path)
    outcome = application.ingest(SET_ID)
    with sqlite3.connect(application.repository.path) as connection:
        leaf = connection.execute(
            """
            SELECT id FROM source_sections s WHERE document_id = ?
            AND NOT EXISTS (SELECT 1 FROM source_sections c WHERE c.parent_section_id = s.id)
            ORDER BY sequence_index DESC LIMIT 1
            """,
            (outcome.document_id,),
        ).fetchone()[0]
        connection.execute("DELETE FROM semantic_mappings WHERE section_id = ?", (leaf,))
        connection.execute("DELETE FROM source_sections WHERE id = ?", (leaf,))
        connection.commit()
    result, check = _served_check(application, outcome.document_id)
    assert result.ok is False
    assert check.ok is False


@pytest.mark.xfail(strict=True, reason="#54 K2: served rows are not compared")
def test_rewritten_document_title_is_detected(tmp_path: Path) -> None:
    application = fetched_service(tmp_path)
    outcome = application.ingest(SET_ID)
    with sqlite3.connect(application.repository.path) as connection:
        connection.execute("UPDATE regulatory_documents SET title = 'TAMPERED'")
        connection.commit()
    result, check = _served_check(application, outcome.document_id)
    assert result.ok is False
    assert check.ok is False
    assert "title" in check.message


@pytest.mark.xfail(strict=True, reason="#54 K2: served rows are not compared")
def test_reordered_sections_and_dropped_mapping_are_detected(tmp_path: Path) -> None:
    application = fetched_service(tmp_path)
    outcome = application.ingest(SET_ID)
    with sqlite3.connect(application.repository.path) as connection:
        connection.execute(
            "UPDATE source_sections SET sequence_index = 1000 WHERE sequence_index = 0"
        )
        connection.commit()
    _result, reordered = _served_check(application, outcome.document_id)
    assert reordered.ok is False

    other = fetched_service(tmp_path / "second")
    second = other.ingest(SET_ID)
    with sqlite3.connect(other.repository.path) as connection:
        connection.execute(
            "DELETE FROM semantic_mappings WHERE rowid = (SELECT min(rowid) FROM semantic_mappings)"
        )
        connection.commit()
    _result, dropped = _served_check(other, second.document_id)
    assert dropped.ok is False
