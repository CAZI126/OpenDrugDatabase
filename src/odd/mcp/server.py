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

from odd.mcp._defaults import DEFAULT_HTTP_PORT, HTTP_PATH, LOOPBACK_HOST
from odd.mcp.tools import OddTools, ToolError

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
            "List every preserved document whose own title, brand name, generic "
            "name, or active ingredient matches the query. Returns all matches "
            "with their identities; ODD does not choose between them."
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
            "excerpts come back in `highlights`. Read numbers from `text_marked`, "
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
            return tools.find_documents(str(arguments.get("query", "")))
        if name == "odd_get_section_index":
            return tools.get_section_index(
                str(arguments.get("set_id", "")), arguments.get("source_version")
            )
        if name == "odd_find_in_document":
            terms = arguments.get("terms") or []
            if isinstance(terms, str):
                terms = [terms]
            if not isinstance(terms, list):
                raise ToolError("BLANK_QUERY", "terms must be a list of non-blank text")
            return tools.find_in_document(
                str(arguments.get("set_id", "")),
                terms,
                arguments.get("source_version"),
            )
        if name == "odd_get_evidence_slice":
            codes = arguments.get("section_codes") or []
            if isinstance(codes, str):
                codes = [codes]
            locators = arguments.get("section_locators") or []
            if isinstance(locators, str):
                locators = [locators]
            return tools.get_evidence_slice(
                str(arguments.get("set_id", "")),
                [str(code) for code in codes],
                arguments.get("application_number"),
                arguments.get("source_version"),
                [str(locator) for locator in locators],
                # Absent means off; anything else must be true or false, and the
                # tool refuses it otherwise rather than read "false" as on.
                arguments.get("include_subsections", False)
                if arguments.get("include_subsections") is not None
                else False,
            )
        if name == "odd_verify_document":
            return tools.verify_document(
                str(arguments.get("set_id", "")),
                arguments.get("application_number"),
                arguments.get("source_version"),
                arguments.get("unii"),
            )
        if name == "odd_compose_answer":
            max_chars = arguments.get("max_chars")
            return tools.compose_answer(
                str(arguments.get("set_id", "")),
                arguments.get("source_version"),
                arguments.get("question_type"),
                _quotes_argument(arguments),
                int(max_chars) if max_chars is not None else None,
            )
    except ToolError as error:
        return error.as_dict()
    return ToolError("UNKNOWN_TOOL", f"no such tool: {name}", tool=name).as_dict()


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


def create_http_app(
    *,
    data_root: Path | None = None,
    tools: OddTools | None = None,
    host: str = LOOPBACK_HOST,
    port: int = DEFAULT_HTTP_PORT,
) -> Any:
    """The same four tools, over MCP's streamable HTTP transport.

    Only the transport differs. The tool surface is exactly the one stdio
    serves -- the same ``create_server`` and the same read-only ``OddTools`` --
    so a client cannot reach anything over HTTP that it could not reach over a
    pipe. Retrieval, extraction and deletion are not exposed here because they
    are not exposed there.

    DNS-rebinding protection stays on, and the allowed hosts are the loopback
    address this is meant to be bound to. A browser page on some other origin
    therefore cannot drive this server by pointing at localhost.
    """

    import contextlib
    from collections.abc import AsyncIterator

    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
    from mcp.server.transport_security import TransportSecuritySettings
    from starlette.applications import Starlette
    from starlette.routing import Mount

    server = create_server(data_root=data_root, tools=tools)
    manager = StreamableHTTPSessionManager(
        app=server,
        security_settings=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[f"{host}:{port}", host, f"localhost:{port}", "localhost"],
            allowed_origins=[f"http://{host}:{port}", f"http://localhost:{port}"],
        ),
    )

    @contextlib.asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncIterator[None]:
        async with manager.run():
            yield

    async def handle(scope: Any, receive: Any, send: Any) -> None:
        await manager.handle_request(scope, receive, send)

    return Starlette(routes=[Mount(HTTP_PATH, app=handle)], lifespan=lifespan)


def run_http(
    *,
    data_root: Path | None = None,
    host: str = LOOPBACK_HOST,
    port: int = DEFAULT_HTTP_PORT,
) -> None:
    """Serve the four tools over HTTP on the loopback interface."""

    import uvicorn

    uvicorn.run(
        create_http_app(data_root=data_root, host=host, port=port),
        host=host,
        port=port,
        log_level="info",
    )
