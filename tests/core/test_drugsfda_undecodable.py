"""Bytes a Drugs@FDA row cannot decode are recorded, not hidden (audit D10).

Rows were read with ``errors="replace"``: a byte that is not UTF-8 became U+FFFD
and nothing said so. The re-read during verification replaced it the same way,
so a changed byte still compared equal. A row that needed replacing now records
how many replacements were made and the digest of its own bytes, and the re-read
compares those bytes. A row that decodes cleanly is recorded as before.
"""

from __future__ import annotations

import io
import json
import shutil
import zipfile
from pathlib import Path

import pytest

from odd.core.drugsfda import find_application
from odd.provenance.hashing import sha256_bytes
from tests.core.test_core_pipeline import ELIQUIS_SET_ID, ELIQUIS_VERSION, pipeline
from tests.core.test_drugsfda import (
    APPLICATIONS_HEADER,
    archive_bytes,
    eliquis_reference,
    install_fixture_archive,
    spl_with_application,
    stored_archive,
)

LATIN1_ROW = b"202155\tNDA\t\tSOCI\xc9T\xc9 PHARMA"


def _with_applications(raw: bytes, header: bytes = APPLICATIONS_HEADER.encode()) -> bytes:
    """``archive_bytes`` with Applications.txt replaced by these raw bytes."""

    source = zipfile.ZipFile(io.BytesIO(archive_bytes()))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in source.namelist():
            body = source.read(name)
            if name == "Applications.txt":
                body = header + b"\n" + raw + b"\n"
            archive.writestr(name, body)
    return buffer.getvalue()


def _application_row(tmp_path: Path, body: bytes) -> dict:
    path, digest = stored_archive(tmp_path, body)
    result = find_application(
        path, eliquis_reference(), archive_sha256=digest, archive_raw_path="raw/a.zip"
    )
    assert result.status == "EXACT"
    return next(r for r in result.rows if r["table_name"] == "Applications.txt")


def test_a_row_with_undecodable_bytes_records_them(tmp_path: Path) -> None:
    row = _application_row(tmp_path, _with_applications(LATIN1_ROW))

    assert row["row_raw_text"] == "202155\tNDA\t\tSOCI�T� PHARMA"
    assert row["row_replaced_sequences"] == 2
    assert row["row_bytes_sha256"] == sha256_bytes(LATIN1_ROW)


def test_a_row_that_decodes_cleanly_is_recorded_as_before(tmp_path: Path) -> None:
    row = _application_row(tmp_path, archive_bytes())

    assert "row_replaced_sequences" not in row
    assert "row_bytes_sha256" not in row
    assert "header_replaced_sequences" not in row


def test_a_replacement_character_written_in_the_source_is_not_counted(tmp_path: Path) -> None:
    row = _application_row(
        tmp_path, _with_applications("202155\tNDA\t\tA � SPONSOR".encode())
    )

    assert "row_replaced_sequences" not in row


def test_an_undecodable_header_is_recorded_on_its_rows(tmp_path: Path) -> None:
    header = APPLICATIONS_HEADER.encode() + b"\tNOTE\xff"
    row = _application_row(
        tmp_path, _with_applications(b"202155\tNDA\t\tBRISTOL MYERS SQUIBB\tx", header)
    )

    assert row["header_replaced_sequences"] == 1


def _bundle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: bytes):
    install_fixture_archive(monkeypatch, body)
    core = pipeline(tmp_path, xml_body=spl_with_application())
    core.acquire("Eliquis", set_id=ELIQUIS_SET_ID)
    payload = core.extract(ELIQUIS_SET_ID, ELIQUIS_VERSION, include_drugsfda=True).payload
    return core, payload


def _applications_row(payload: dict) -> dict:
    rows = payload["regulatory_sources"][0]["link"]["fda_evidence"]["rows"]
    return next(r for r in rows if r["table_name"] == "Applications.txt")


def test_a_bundle_with_a_recorded_replacement_verifies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, payload = _bundle(tmp_path, monkeypatch, _with_applications(LATIN1_ROW))

    report = core.verify(payload)

    assert report.ok is True, [c for c in report.checks if not c.ok]


def test_a_bundle_that_hides_the_replacement_fails_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, payload = _bundle(tmp_path, monkeypatch, _with_applications(LATIN1_ROW))
    row = _applications_row(payload)
    row.pop("row_replaced_sequences")
    row.pop("row_bytes_sha256")

    report = core.verify(payload)

    assert report.ok is False
    assert [item["reason"] for item in report.failures] == [
        "the row's undecodable bytes are not the ones the bundle records"
    ]


def test_a_different_undecodable_byte_fails_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, payload = _bundle(tmp_path, monkeypatch, _with_applications(LATIN1_ROW))
    # The same text after replacement, but other bytes in the archive.
    _applications_row(payload)["row_bytes_sha256"] = sha256_bytes(
        LATIN1_ROW.replace(b"\xc9", b"\xca")
    )

    report = core.verify(payload)

    assert report.ok is False
    assert [item["reason"] for item in report.failures] == [
        "the row's bytes differ from the bundle"
    ]



def test_mcp_linkage_shows_the_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.mcp.test_tools import tools

    install_fixture_archive(monkeypatch, _with_applications(LATIN1_ROW))
    surface = tools(tmp_path, with_application=True)
    surface.pipeline.extract(ELIQUIS_SET_ID, ELIQUIS_VERSION, include_drugsfda=True)

    result = surface.verify_document(ELIQUIS_SET_ID, application_number="NDA202155")

    assert result["result"] == "VERIFIED"
    rows = result["drugs_fda_linkage"]["rows"]
    replaced = [r for r in rows if "row_replaced_sequences" in r]
    assert [(r["zip_member"], r["row_replaced_sequences"]) for r in replaced] == [
        ("Applications.txt", 2)
    ]
    assert replaced[0]["row_bytes_sha256"] == sha256_bytes(LATIN1_ROW)


def _swap_archive(core, payload: dict, other: bytes) -> dict:
    """Preserve ``other`` properly and point the bundle at it, as if it were cited."""

    source = payload["regulatory_sources"][0]
    old, new = source["archive"]["raw_sha256"], sha256_bytes(other)
    here = core.data_root / source["archive"]["raw_path"]
    there = here.parent.parent / new
    shutil.copytree(here.parent, there)
    (there / here.name).write_bytes(other)
    for meta in there.iterdir():
        if meta.suffix == ".json":
            meta.write_text(meta.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")
    return json.loads(json.dumps(payload).replace(old, new))


def test_a_changed_undecodable_byte_in_the_archive_fails_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    core, payload = _bundle(tmp_path, monkeypatch, _with_applications(LATIN1_ROW))
    # Both archives read as the same text; only the bytes differ.
    other = _with_applications(LATIN1_ROW.replace(b"\xc9", b"\xca", 1))
    swapped = _swap_archive(core, payload, other)

    report = core.verify(swapped)

    assert report.ok is False
    assert "the row's bytes differ from the bundle" in [f["reason"] for f in report.failures]


@pytest.mark.xfail(strict=True, reason="audit D10 review: header bytes are only counted")
def test_a_changed_undecodable_byte_in_the_header_fails_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = b"202155\tNDA\t\tBRISTOL MYERS SQUIBB\tx"
    header = APPLICATIONS_HEADER.encode() + b"\tNOTE"
    core, payload = _bundle(tmp_path, monkeypatch, _with_applications(row, header + b"\xff"))
    swapped = _swap_archive(core, payload, _with_applications(row, header + b"\xfe"))

    report = core.verify(swapped)

    assert report.ok is False
    assert "the table header's bytes differ from the bundle" in [
        f["reason"] for f in report.failures
    ]
