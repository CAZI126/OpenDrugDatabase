"""Parse untrusted SPL bytes while refusing any document type declaration.

A byte-level search for ``<!DOCTYPE`` only sees the declaration when the
document is written in an ASCII-compatible encoding. UTF-16 SPL carries the
same declaration in two-byte units, so the parser itself must refuse it.
Entity declarations can only appear inside a DOCTYPE, so refusing the
DOCTYPE at its start also refuses every entity before any is expanded.
"""

from __future__ import annotations

from xml.etree import ElementTree

from odd.errors import UnsupportedDocumentStructure

DOCTYPE_REFUSED = "SPL XML with a DOCTYPE or entity declaration is unsupported"


class _DoctypeFound(Exception):
    """Raised from inside expat to stop parsing at the start of a DOCTYPE."""


class _DoctypeRefusingBuilder(ElementTree.TreeBuilder):
    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise _DoctypeFound


def parse_xml_without_doctype(xml_bytes: bytes) -> ElementTree.Element:
    """Return the root of ``xml_bytes``; refuse a DOCTYPE in any encoding.

    Malformed bytes still raise ``ElementTree.ParseError``, so each caller keeps
    its own error for them.
    """

    parser = ElementTree.XMLParser(target=_DoctypeRefusingBuilder())
    try:
        parser.feed(xml_bytes)
        return parser.close()
    except _DoctypeFound:
        raise UnsupportedDocumentStructure(DOCTYPE_REFUSED) from None
