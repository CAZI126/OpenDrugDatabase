"""Audit #54 K5: the DOCTYPE/ENTITY guard must hold in every encoding SPL may use."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from odd import answer
from odd.connectors.dailymed.client import HTTPResponse, _validate_xml_representation
from odd.diffs.source_identifiers import extract_section_xml_identifiers
from odd.enrichment.extractor import CandidateEvidenceExtractor
from odd.errors import MalformedXML, UnsupportedDocumentStructure
from odd.parsers.spl.parser import parse_document_root

_DOCUMENT = (
    '<document xmlns="urn:hl7-org:v3"><title>Take &dose; daily</title>'
    "<component><structuredBody/></component></document>"
)
_WITH_DOCTYPE = (
    '<?xml version="1.0" encoding="{encoding}"?>\n'
    '<!DOCTYPE document [<!ENTITY dose "10 mg">]>\n' + _DOCUMENT
)

BYPASS = pytest.mark.xfail(
    reason="#54 K5: the byte regex does not see a DOCTYPE written in UTF-16", strict=True
)
NO_GUARD = pytest.mark.xfail(
    reason="#54 K5: answer.py parses without any DOCTYPE guard", strict=True
)


def _utf16() -> bytes:
    return _WITH_DOCTYPE.format(encoding="UTF-16").encode("utf-16")


def _utf16le_with_bom() -> bytes:
    return b"\xff\xfe" + _WITH_DOCTYPE.format(encoding="UTF-16").encode("utf-16-le")


@BYPASS
@pytest.mark.parametrize("payload", [_utf16, _utf16le_with_bom])
def test_parser_refuses_a_utf16_doctype(payload: Callable[[], bytes]) -> None:
    with pytest.raises(UnsupportedDocumentStructure, match="DOCTYPE"):
        parse_document_root(payload())


@BYPASS
def test_section_identifiers_refuse_a_utf16_doctype() -> None:
    with pytest.raises(UnsupportedDocumentStructure):
        extract_section_xml_identifiers(_utf16())


@BYPASS
def test_enrichment_refuses_a_utf16_doctype() -> None:
    with pytest.raises(MalformedXML, match="DTD or entity"):
        CandidateEvidenceExtractor().spl_xml(
            _utf16(),
            ingredient_name="apixaban",
            expected_set_id="00000000-0000-4000-8000-000000000001",
            expected_source_version="1",
            source_url="https://dailymed.example/spl.xml",
            retrieved_at=datetime(2026, 12, 11, tzinfo=UTC),
        )


@NO_GUARD
@pytest.mark.parametrize(
    "payload",
    [lambda: _WITH_DOCTYPE.format(encoding="UTF-8").encode("utf-8"), _utf16],
)
def test_answer_checker_refuses_a_doctype(payload: Callable[[], bytes]) -> None:
    with pytest.raises(UnsupportedDocumentStructure):
        answer.parse_label(payload())
    with pytest.raises(UnsupportedDocumentStructure):
        answer.check_quotes(payload(), ["10 mg"])


def test_a_utf16_document_without_a_doctype_still_parses() -> None:
    body = _DOCUMENT.replace("&dose;", "10 mg").encode("utf-16")
    assert parse_document_root(body).tag == "{urn:hl7-org:v3}document"


@pytest.mark.xfail(
    reason="#54 K5: a UTF-8 byte-order mark is read as 'not XML'", strict=True
)
def test_a_utf8_byte_order_mark_is_still_xml() -> None:
    body = b"\xef\xbb\xbf" + _DOCUMENT.replace("&dose;", "10 mg").encode("utf-8")
    response = HTTPResponse(
        status_code=200,
        url="https://dailymed.example/spl.xml",
        body=body,
        headers={"content-type": "application/xml"},
    )
    _validate_xml_representation(body, response)
