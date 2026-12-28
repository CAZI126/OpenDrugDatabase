"""MCP protocol wiring for the ODD tool surface.

Only the transport lives here. Every answer is produced by
:class:`odd.mcp.tools.OddTools`, which is the same core pipeline the CLI drives,
so the MCP server and the command line cannot drift into disagreeing about what
a document says.

Importing this module requires the ``mcp`` SDK. Nothing in ``odd.core`` imports
it, so the core stays installable with no dependencies at all.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import mcp.types as types
from mcp.server import Server

from odd.mcp.tools import OddTools, ToolError

BAD_ARGUMENT = "BAD_ARGUMENT"

SERVER_NAME = "odd"
SERVER_INSTRUCTIONS = (
    "ODD delivers official primary-source drug labeling with provenance and "
    "evidence locators. Work in this order: odd_find_documents to see which "
    "preserved documents a name matches, odd_get_section_index to see what a "
    "document contains without reading it, odd_get_evidence_slice to read only "
    "the sections you name, odd_compose_answer to get the whole label as an answer "
    "body that ODD assembles and checks, and odd_verify_document to re-check any of it "
    "against the preserved bytes. Every tool reads what is already preserved "
    "under the data root and retrieves nothing, so an FDA archive that was "
    "never preserved reads as NOT_PRESERVED rather than being fetched. ODD "
    "never chooses between matching documents and never states anything the "
    "sources do not; it transports primary sources and the positions the text "
    "was taken from, and it does not make medical judgements."
)

_SET_ID = {"type": "string", "description": "official DailyMed set id"}
_SOURCE_VERSION = {
    "type": "string",
    "description": "official SPL version; required only when several are preserved",
}
_APPLICATION_NUMBER = {
    "type": "string",
    "description": (
        "FDA application number, e.g. NDA123456. Matched by exact identity "
        "against an already-preserved Drugs@FDA archive; nothing is retrieved."
    ),
}
# Every tool reads preserved bytes and returns what they state. None of them
# retrieves anything, and none of them writes into the data root, so the hints
# below describe what the code does rather than asking for easier approval.
_READ_ONLY = types.ToolAnnotations(
    readOnlyHint=True,
    destructiveHint=False,
    idempotentHint=True,
    openWorldHint=False,
)

TOOL_DEFINITIONS: list[types.Tool] = [
    types.Tool(
        name="odd_find_documents",
        description=(
            "List every document in the preserved-document catalog whose own "
            "title, brand name, generic name, or active ingredient matches the "
            "query. Returns all matches with their identities; ODD does not choose "
            "between them. A document preserved after the catalog was last built "
            "is not listed until the catalog is rebuilt."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "drug or product name to match"}
            },
            "required": ["query"],
        },
        annotations=_READ_ONLY,
    ),
    types.Tool(
        name="odd_get_section_index",
        description=(
            "Return the index of every section in one preserved document: code, "
            "title, subsection relationship, evidence locator and digests. "
            "Carries no section text, so a caller can choose what to read."
        ),
        inputSchema={
            "type": "object",
            "properties": {"set_id": _SET_ID, "source_version": _SOURCE_VERSION},
            "required": ["set_id"],
        },
        annotations=_READ_ONLY,
    ),
    types.Tool(
        name="odd_find_in_document",
        description=(
            "List the sections of one preserved document whose own title or own "
            "text states any of the given terms (case-insensitive), with a count "
            "per term and the evidence locator of each. Carries no section text "
            "and ranks nothing: use it to see where a word occurs, then name those "
            "locators in odd_get_evidence_slice. Highlights are searched too and "
            "counted apart in highlights_hits; the contents of images are not "
            "searched."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "set_id": _SET_ID,
                "terms": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "1 to 10 words or phrases to look for",
                },
                "source_version": _SOURCE_VERSION,
            },
            "required": ["set_id", "terms"],
        },
        annotations=_READ_ONLY,
    ),
    types.Tool(
        name="odd_get_evidence_slice",
        description=(
            "Return only the sections you name, matched exactly by section code or "
            "by evidence locator, with the locator and digests for each. A parent "
            "section is never widened to its subsections unless "
            "include_subsections is true. Name a passage by "
            "section_codes, or by section_locators taken from the index when a "
            "section states no code of its own or several share one; at least one of "
            "the two is required. Supply application_number to also "
            "return what an already-preserved Drugs@FDA archive states about that "
            "exact application; with no archive preserved the FDA half comes back "
            "as NOT_PRESERVED, which is not the same as NOT_FOUND. When "
            "text_flattens_tables is true, `text` runs table rows together: read "
            "every row from `tables`, not from `text`. A section's Highlights "
            "excerpts come back in `highlights`, and the caption of each figure the "
            "section shows as [image: ...] in `images`. Read numbers from `text_marked`, "
            "not `text`: in `text` (and a table cell's `text`) a superscript or "
            "subscript sticks to the number before it, so 41 with footnote 1 reads "
            "411; `text_marked` writes it 41^{1}."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "set_id": _SET_ID,
                "section_codes": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "official section codes, matched exactly",
                },
                "section_locators": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "section positions exactly as odd_get_section_index reported "
                        "them in evidence_locator, matched exactly. Use these when a "
                        "section states no code of its own, or when several sections "
                        "share one code and you want one of them."
                    ),
                },
                "application_number": _APPLICATION_NUMBER,
                "source_version": _SOURCE_VERSION,
                "include_subsections": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "off unless set. When true, each named section also comes "
                        "back with all of its subsections, in document order, and "
                        "each subsection returned that way carries "
                        "returned_as_descendant_of: the evidence_locator of the "
                        "named section it came with."
                    ),
                },
            },
            "required": ["set_id"],
        },
        annotations=_READ_ONLY,
    ),
    types.Tool(
        name="odd_verify_document",
        description=(
            "Re-verify a bundle against the preserved raw source: raw SHA-256, "
            "every section anchor re-resolved, and source and version "
            "consistency. Name an application_number to carry the same "
            "re-verification through the FDA link -- the preserved archive is "
            "re-hashed, its cited rows re-read, and the exact-identity match "
            "recomputed. Name a unii to also check that the document declares "
            "that active ingredient (substance or active moiety); a document "
            "that declares no UNII fails that check as unknown. Returns VERIFIED "
            "or FAILED with the reasons."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "set_id": _SET_ID,
                "application_number": _APPLICATION_NUMBER,
                "source_version": _SOURCE_VERSION,
                "unii": {
                    "type": "string",
                    "description": (
                        "FDA UNII of the active ingredient you expect, e.g. from GSRS. "
                        "Matched against the substance and active-moiety codes the "
                        "label itself declares."
                    ),
                },
            },
            "required": ["set_id"],
        },
        annotations=_READ_ONLY,
    ),
    types.Tool(
        name="odd_compose_answer",
        description=(
            "Return the whole preserved label as an answer body that ODD itself "
            "assembles: every section's original text, the Highlights, and a named "
            "marker for every image (with the label's own image description). "
            "Superscripts are written ^{x} and subscripts _{x} (41^{1} is 41 with "
            "footnote 1, not 411). Nothing "
            "is left out; question_type only moves the matching chapters to the top. "
            "Units with strongly worded warnings (death, overdose, reach of children, "
            "contraindicated, ...) are copied into a top block that says it is not "
            "complete. You may pass up to 12 quotes (whole sentences copied from the "
            "label, at most 3,000 characters in all) to be listed on top; you cannot "
            "add words of your own, and ODD fails if a quote is not whole sentences "
            "inside one unit of the label. ODD checks that the "
            "answer holds every unit of the raw label before returning it, and fails "
            "instead of returning a cut or partial answer. Quote from this answer, do "
            "not retype the label."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "set_id": _SET_ID,
                "source_version": _SOURCE_VERSION,
                "question_type": {
                    "type": "string",
                    "description": (
                        "Optional. One of pediatric, geriatric, interactions, preg_lact, "
                        "hepatic, renal, abuse, contra, boxed. Only changes the order."
                    ),
                },
                "quotes": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": 12,
                    "description": (
                        "Optional. Whole sentences copied word for word from the label, "
                        "in the order you want them shown. No words of your own."
                    ),
                },
                "max_chars": {
                    "type": "integer",
                    "description": (
                        "Optional limit. An answer larger than this fails; it is never cut."
                    ),
                },
            },
            "required": ["set_id"],
        },
        annotations=_READ_ONLY,
    ),
]


def dispatch(tools: OddTools, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """Route one tool call, turning every failure into structured data."""

    try:
        if name == "odd_find_documents":
            return tools.find_documents(_text(arguments, "query") or "")
        if name == "odd_get_section_index":
            return tools.get_section_index(
                _text(arguments, "set_id") or "", _text(arguments, "source_version")
            )
        if name == "odd_find_in_document":
            terms = arguments.get("terms") or []
            if isinstance(terms, str):
                terms = [terms]
            if not isinstance(terms, list):
                raise ToolError("BLANK_QUERY", "terms must be a list of non-blank text")
            return tools.find_in_document(
                _text(arguments, "set_id") or "",
                terms,
                _text(arguments, "source_version"),
            )
        if name == "odd_get_evidence_slice":
            return tools.get_evidence_slice(
                _text(arguments, "set_id") or "",
                _text_list(arguments, "section_codes"),
                _text(arguments, "application_number"),
                _text(arguments, "source_version"),
                _text_list(arguments, "section_locators"),
                # Absent means off; anything else must be true or false, and the
                # tool refuses it otherwise rather than read "false" as on.
                arguments.get("include_subsections", False)
                if arguments.get("include_subsections") is not None
                else False,
            )
        if name == "odd_verify_document":
            return tools.verify_document(
                _text(arguments, "set_id") or "",
                _text(arguments, "application_number"),
                _text(arguments, "source_version"),
                _text(arguments, "unii"),
            )
        if name == "odd_compose_answer":
            return tools.compose_answer(
                _text(arguments, "set_id") or "",
                _text(arguments, "source_version"),
                _text(arguments, "question_type"),
                _quotes_argument(arguments),
                _whole_number(arguments, "max_chars"),
            )
    except ToolError as error:
        return error.as_dict()
    return ToolError("UNKNOWN_TOOL", f"no such tool: {name}", tool=name).as_dict()


def _bad_argument(key: str, expected: str, value: object) -> ToolError:
    return ToolError(
        BAD_ARGUMENT,
        f"{key} must be {expected}",
        argument=key,
        received_type=type(value).__name__,
    )


def _text(arguments: dict[str, Any], key: str) -> str | None:
    """#54 K14: a text argument is text or absent; anything else is refused."""

    value = arguments.get(key)
    if value is None or isinstance(value, str):
        return value
    raise _bad_argument(key, "text", value)


def _text_list(arguments: dict[str, Any], key: str) -> list[str]:
    """One text or a list of texts; a number or None inside is refused, not stringified."""

    value = arguments.get(key)
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return value
    raise _bad_argument(key, "text or a list of text", value)


def _whole_number(arguments: dict[str, Any], key: str) -> int | None:
    value = arguments.get(key)
    if value is None:
        return None
    if isinstance(value, bool):
        raise _bad_argument(key, "a whole number", value)
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    raise _bad_argument(key, "a whole number", value)


def _quotes_argument(arguments: dict[str, Any]) -> list[str]:
    """#40-B: quotes must be a list of text. The free-text summary of the first design is gone."""

    if "summary" in arguments:
        raise ToolError(
            "BAD_QUOTES",
            "summary is no longer accepted; pass quotes (whole sentences from the label)",
        )
    quotes = arguments.get("quotes")
    if quotes is None:
        return []
    if not isinstance(quotes, list) or not all(isinstance(q, str) for q in quotes):
        raise ToolError("BAD_QUOTES", "quotes must be a list of text")
    return quotes


def create_server(*, data_root: Path | None = None, tools: OddTools | None = None) -> Server:
    """Build the MCP server over one ODD data root."""

    surface = tools if tools is not None else OddTools(data_root=data_root)
    server: Server = Server(SERVER_NAME, instructions=SERVER_INSTRUCTIONS)

    @server.list_tools()
    async def list_tools() -> list[types.Tool]:
        return TOOL_DEFINITIONS

    @server.call_tool()
    async def call_tool(name: str, arguments: dict[str, Any]) -> list[types.TextContent]:
        payload = dispatch(surface, name, arguments or {})
        text = json.dumps(payload, ensure_ascii=False, indent=1, sort_keys=True)
        return [types.TextContent(type="text", text=text)]

    return server


async def run_stdio(*, data_root: Path | None = None) -> None:
    """Serve on stdio until the client disconnects."""

    from mcp.server.stdio import stdio_server

    server = create_server(data_root=data_root)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())
