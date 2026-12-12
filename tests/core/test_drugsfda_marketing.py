"""A Drugs@FDA answer cites where every fact came from, and says when it cannot know (audit D4).

``marketing_status`` was read from MarketingStatus.txt and MarketingStatus_Lookup.txt,
but neither row was cited, so the value could not be traced back. And a table missing
from the preserved archive read the same as a table with no rows: a missing
Products.txt gave ``products: []``, which reads as "FDA lists no products".
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from odd.core import drugsfda
from odd.core.drugsfda import find_application
from tests.core.test_core_pipeline import ELIQUIS_SET_ID, ELIQUIS_VERSION, pipeline
from tests.core.test_drugsfda import (
    archive_bytes,
    eliquis_reference,
    install_fixture_archive,
    spl_with_application,
    stored_archive,
)

XFAIL = pytest.mark.xfail(
    strict=True, reason="audit D4: marketing rows are not cited; a missing table reads as none"
)


def _archive(*, without: tuple[str, ...] = (), lookup: str | None = None) -> bytes:
    """The test archive, with some members left out or the lookup table replaced."""

    source = zipfile.ZipFile(io.BytesIO(archive_bytes()))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in source.namelist():
            if name in without:
                continue
            body = source.read(name)
            if name == "MarketingStatus_Lookup.txt" and lookup is not None:
                body = lookup.encode()
            archive.writestr(name, body)
    return buffer.getvalue()


def _find(tmp_path: Path, body: bytes) -> drugsfda.LinkResult:
    path, digest = stored_archive(tmp_path, body)
    return find_application(
        path, eliquis_reference(), archive_sha256=digest, archive_raw_path="raw/a.zip"
    )


@XFAIL
def test_the_rows_a_marketing_status_was_read_from_are_cited(tmp_path: Path) -> None:
    result = _find(
        tmp_path,
        _archive(
            lookup=(
                "MarketingStatusID\tMarketingStatusDescription\n"
                "1\tPrescription\n3\tDiscontinued\n"
            )
        ),
    )

    assert result.facts["products"][0]["marketing_status"] == "Prescription"
    cited = [(row["table_name"], row["row_raw_text"]) for row in result.rows]
    assert ("MarketingStatus.txt", "1\t202155\t001") in cited
    # Only the lookup row the status was read from, not the whole lookup table.
    assert [text for table, text in cited if table == "MarketingStatus_Lookup.txt"] == [
        "1\tPrescription"
    ]


@XFAIL
@pytest.mark.parametrize(
    ("member", "field"),
    [("Products.txt", "products"), ("Submissions.txt", "submissions")],
)
def test_a_missing_table_is_unknown_not_an_empty_list(
    tmp_path: Path, member: str, field: str
) -> None:
    result = _find(tmp_path, _archive(without=(member,)))

    assert result.status == "EXACT"
    assert result.facts[field] == "UNKNOWN"
    assert member in (result.diagnostic or "")


@XFAIL
@pytest.mark.parametrize("member", ["MarketingStatus.txt", "MarketingStatus_Lookup.txt"])
def test_a_missing_marketing_table_is_named(tmp_path: Path, member: str) -> None:
    result = _find(tmp_path, _archive(without=(member,)))

    assert result.facts["products"][0]["marketing_status"] == "UNKNOWN"
    assert member in (result.diagnostic or "")


def test_a_table_with_no_matching_rows_is_still_an_empty_list(tmp_path: Path) -> None:
    """Present and read to the end with nothing for this application: that is FDA's answer."""

    source = zipfile.ZipFile(io.BytesIO(archive_bytes()))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in source.namelist():
            body = source.read(name).decode()
            if name == "Submissions.txt":
                body = body.splitlines()[0] + "\n"
            archive.writestr(name, body)

    result = _find(tmp_path, buffer.getvalue())

    assert result.facts["submissions"] == []


@XFAIL
def test_a_record_written_before_this_change_is_reported_as_an_older_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_fixture_archive(monkeypatch, archive_bytes())
    core = pipeline(tmp_path, xml_body=spl_with_application())
    core.acquire("Eliquis", set_id=ELIQUIS_SET_ID)
    payload = core.extract(ELIQUIS_SET_ID, ELIQUIS_VERSION, include_drugsfda=True).payload
    assert core.verify(payload).ok is True

    del payload["regulatory_sources"][0]["record_version"]
    report = core.verify(payload)

    assert report.ok is False
    assert any(
        "unverifiable_version" in check.message for check in report.checks if not check.ok
    )
