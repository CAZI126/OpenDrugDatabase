"""A slice can return a named section's descendants, but only when asked (#5).

By default a slice returns exactly the sections that were named and never
widens a parent to its children. With ``include_subsections`` on, each named
section comes back with all of its descendants, in document order, and each
descendant that was not itself named says which named section it came with.

The expected sections are worked out here from the locators alone (a
descendant's locator extends its ancestor's), independently of the parent
links the implementation follows.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from odd.core.selective import slice_fingerprint
from odd.provenance.hashing import sha256_bytes
from tests.core.test_core_pipeline import ELIQUIS_SET_ID, ELIQUIS_VERSION, ELIQUIS_XML, pipeline

INDICATIONS = "34067-9"
SPECIFIC_POPULATIONS = "43684-0"
_NESTED_AFTER = "<text><paragraph>The source hierarchy remains explicit.</paragraph></text>"
_NESTED = (
    "<component><section>"
    '<code code="99998-1" displayName="FIXTURE NESTED SUBSECTION"/>'
    "<title>1.1.1 Nested detail</title>"
    "<text><paragraph>A third level of the hierarchy.</paragraph></text>"
    "</section></component>"
)


def _nested_xml() -> bytes:
    text = ELIQUIS_XML.read_text(encoding="utf-8")
    assert text.count(_NESTED_AFTER) == 1
    return text.replace(_NESTED_AFTER, _NESTED_AFTER + _NESTED).encode("utf-8")


def _core(tmp_path: Path, xml_body: bytes | None = None) -> Any:
    core = pipeline(tmp_path, xml_body=xml_body) if xml_body else pipeline(tmp_path)
    core.acquire("Eliquis", set_id=ELIQUIS_SET_ID)
    return core


def _slice(core: Any, **options: Any) -> dict[str, Any]:
    return core.extract(
        ELIQUIS_SET_ID, ELIQUIS_VERSION, slice_only=True, offline=True, write=False, **options
    ).payload


def _index_locators(core: Any) -> list[tuple[str, str]]:
    index = core.extract(
        ELIQUIS_SET_ID, ELIQUIS_VERSION, index_only=True, offline=True, write=False
    ).payload
    return [(str(e["section_code"]), str(e["evidence_locator"])) for e in index["sections"]]


def _expected(core: Any, named: set[str]) -> list[str]:
    """Named sections and all their descendants, in document order, by locator alone."""

    return [
        locator
        for _, locator in _index_locators(core)
        if any(locator == n or locator.startswith(n + "/") for n in named)
    ]


def _returned(payload: dict[str, Any]) -> list[str]:
    return [item["evidence"]["xml_locator"] for item in payload["label_evidence"]]


def _locator_of(core: Any, code: str) -> str:
    return next(loc for c, loc in _index_locators(core) if c == code)


# Off: nothing changes.


def test_off_is_byte_identical_to_not_asking(tmp_path: Path) -> None:
    core = _core(tmp_path)
    plain = _slice(core, section_codes=(INDICATIONS,))
    off = _slice(core, section_codes=(INDICATIONS,), include_subsections=False)
    assert off == plain
    assert "include_subsections" not in off["request"]
    assert all("returned_as_descendant_of" not in item for item in off["label_evidence"])


def test_off_still_returns_only_the_named_parent(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _slice(core, section_codes=(INDICATIONS,))
    assert _returned(payload) == [_locator_of(core, INDICATIONS)]


def test_off_keeps_the_fingerprint_slices_have_always_had(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _slice(core, section_codes=(INDICATIONS,))
    assert slice_fingerprint(payload) == sha256_bytes(f"{INDICATIONS}|".encode())[:12]


# On: the named sections and all their descendants, nothing else.


def test_on_returns_the_parent_and_its_child(tmp_path: Path) -> None:
    core = _core(tmp_path)
    parent = _locator_of(core, INDICATIONS)
    payload = _slice(core, section_codes=(INDICATIONS,), include_subsections=True)
    assert _returned(payload) == _expected(core, {parent})
    assert len(_returned(payload)) == 2
    assert payload["request"]["include_subsections"] is True


def test_on_returns_every_child_of_a_parent_with_many(tmp_path: Path) -> None:
    core = _core(tmp_path)
    parent = _locator_of(core, SPECIFIC_POPULATIONS)
    payload = _slice(core, section_codes=(SPECIFIC_POPULATIONS,), include_subsections=True)
    assert _returned(payload) == _expected(core, {parent})
    assert len(_returned(payload)) == 7


def test_on_reaches_every_level_below(tmp_path: Path) -> None:
    core = _core(tmp_path, _nested_xml())
    parent = _locator_of(core, INDICATIONS)
    payload = _slice(core, section_codes=(INDICATIONS,), include_subsections=True)
    assert _returned(payload) == _expected(core, {parent})
    assert len(_returned(payload)) == 3


def test_each_descendant_says_which_named_section_it_came_with(tmp_path: Path) -> None:
    core = _core(tmp_path, _nested_xml())
    parent = _locator_of(core, INDICATIONS)
    payload = _slice(core, section_codes=(INDICATIONS,), include_subsections=True)
    first, *rest = payload["label_evidence"]
    assert "returned_as_descendant_of" not in first
    assert [item["returned_as_descendant_of"] for item in rest] == [parent, parent]


def test_a_named_child_is_not_marked_and_is_returned_once(tmp_path: Path) -> None:
    core = _core(tmp_path, _nested_xml())
    parent = _locator_of(core, INDICATIONS)
    child = _locator_of(core, "42229-5")
    payload = _slice(
        core,
        section_codes=(INDICATIONS,),
        section_locators=(child,),
        include_subsections=True,
    )
    returned = _returned(payload)
    assert returned == _expected(core, {parent, child})
    assert len(returned) == len(set(returned)) == 3
    marks = {
        item["evidence"]["xml_locator"]: item.get("returned_as_descendant_of")
        for item in payload["label_evidence"]
    }
    assert marks[child] is None
    # The nearest named section is the one recorded.
    assert marks[returned[2]] == child


def test_a_descendant_reads_the_same_as_when_named_directly(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _slice(core, section_codes=(SPECIFIC_POPULATIONS,), include_subsections=True)
    for item in payload["label_evidence"][1:]:
        locator = item["evidence"]["xml_locator"]
        direct = _slice(core, section_locators=(locator,))["label_evidence"]
        assert len(direct) == 1
        expected = dict(item)
        del expected["returned_as_descendant_of"]
        assert expected == direct[0]


def test_on_and_off_are_kept_as_different_slices(tmp_path: Path) -> None:
    core = _core(tmp_path)
    off = _slice(core, section_codes=(INDICATIONS,))
    on = _slice(core, section_codes=(INDICATIONS,), include_subsections=True)
    assert slice_fingerprint(on) != slice_fingerprint(off)


def test_a_section_with_no_children_comes_back_alone(tmp_path: Path) -> None:
    core = _core(tmp_path)
    options: dict[str, Any] = {"section_codes": ("34068-7",)}
    payload = _slice(core, include_subsections=True, **options)
    assert _returned(payload) == [_locator_of(core, "34068-7")]


# Verification.


def test_a_slice_with_subsections_verifies(tmp_path: Path) -> None:
    core = _core(tmp_path, _nested_xml())
    payload = _slice(core, section_codes=(INDICATIONS,), include_subsections=True)
    assert core.verify(payload).ok is True


def test_a_dropped_descendant_fails(tmp_path: Path) -> None:
    core = _core(tmp_path, _nested_xml())
    payload = _slice(core, section_codes=(INDICATIONS,), include_subsections=True)
    del payload["label_evidence"][-1]
    assert core.verify(payload).ok is False


def test_switching_the_request_off_after_the_fact_fails(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _slice(core, section_codes=(INDICATIONS,), include_subsections=True)
    forged = copy.deepcopy(payload)
    del forged["request"]["include_subsections"]
    assert core.verify(forged).ok is False
    forged = copy.deepcopy(payload)
    forged["request"]["include_subsections"] = "yes"
    assert core.verify(forged).ok is False


def test_an_edited_mark_fails(tmp_path: Path) -> None:
    core = _core(tmp_path)
    payload = _slice(core, section_codes=(INDICATIONS,), include_subsections=True)
    payload["label_evidence"][1]["returned_as_descendant_of"] = "/document[1]"
    assert core.verify(payload).ok is False


# Only slices take the switch.


@pytest.mark.parametrize("kind", ["index_only", "whole"])
def test_only_a_slice_takes_the_switch(tmp_path: Path, kind: str) -> None:
    core = _core(tmp_path)
    options: dict[str, Any] = {"index_only": True} if kind == "index_only" else {}
    with pytest.raises(ValueError, match="include_subsections"):
        core.extract(
            ELIQUIS_SET_ID,
            ELIQUIS_VERSION,
            offline=True,
            write=False,
            include_subsections=True,
            **options,
        )


def test_the_cli_refuses_the_switch_without_a_slice(tmp_path: Path) -> None:
    from odd.core.cli import main

    with pytest.raises(SystemExit) as stopped:
        main(
            [
                "extract",
                "--set-id",
                ELIQUIS_SET_ID,
                "--data-dir",
                str(tmp_path),
                "--include-subsections",
            ]
        )
    assert stopped.value.code == 2


# The switch is never dropped without a word (independent review of #5).


def test_an_index_request_refuses_the_switch_even_with_slice_set(tmp_path: Path) -> None:
    # index_only wins over slice_only, so the switch would be dropped silently.
    with pytest.raises(ValueError, match="include_subsections"):
        _slice(_core(tmp_path), index_only=True, include_subsections=True)


@pytest.mark.parametrize("value", ["false", "true", 1, 0, None])
def test_the_switch_takes_only_true_or_false(tmp_path: Path, value: Any) -> None:
    with pytest.raises(ValueError, match="include_subsections"):
        _slice(_core(tmp_path), section_codes=(SPECIFIC_POPULATIONS,), include_subsections=value)


def test_the_cli_refuses_the_switch_with_an_index(tmp_path: Path) -> None:
    from odd.core.cli import main

    with pytest.raises(SystemExit) as stopped:
        main(
            [
                "extract",
                "--set-id",
                ELIQUIS_SET_ID,
                "--data-dir",
                str(tmp_path),
                "--slice",
                "--index-only",
                "--include-subsections",
            ]
        )
    assert stopped.value.code == 2


def test_the_cli_slice_help_names_the_switch() -> None:
    from odd.core.cli import build_parser

    group = build_parser()._subparsers._group_actions  # type: ignore[union-attr]
    helps = [sub.format_help() for action in group for sub in action.choices.values()]
    text = " ".join(" ".join(helps).split())  # help text wraps lines
    assert "without widening a section to its subsections" not in text
    assert "unless --include-subsections" in text
