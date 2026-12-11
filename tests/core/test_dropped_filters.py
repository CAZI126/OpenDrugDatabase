"""A filter the request cannot honour is refused, never dropped (#54 K3).

A slice takes section codes or locators; an index names every section. Before,
``--section-name`` on a slice and ``--section-code`` on an index were thrown
away without a word: the slice came back with 0 sections, status verified and
transport outcome SUCCESS, and its request block did not record the filter.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tests.core.test_core_pipeline import ELIQUIS_SET_ID, ELIQUIS_VERSION, pipeline


def _core(tmp_path: Path) -> Any:
    core = pipeline(tmp_path)
    core.acquire("Eliquis", set_id=ELIQUIS_SET_ID)
    return core


def _extract(core: Any, **options: Any) -> Any:
    return core.extract(ELIQUIS_SET_ID, ELIQUIS_VERSION, offline=True, write=False, **options)


@pytest.mark.xfail(strict=True, reason="#54 K3: filter dropped silently")
def test_a_slice_refuses_a_section_name_filter(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="section_name_contains"):
        _extract(_core(tmp_path), slice_only=True, section_name_contains=("DOSAGE",))


@pytest.mark.xfail(strict=True, reason="#54 K3: filter dropped silently")
@pytest.mark.parametrize(
    "options",
    [
        {"section_name_contains": ("DOSAGE",)},
        {"section_codes": ("34068-7",)},
        {"section_locators": ("/document[1]",)},
    ],
)
def test_an_index_refuses_every_section_filter(tmp_path: Path, options: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="index"):
        _extract(_core(tmp_path), index_only=True, **options)


@pytest.mark.xfail(strict=True, reason="#54 K3: filter dropped silently")
def test_a_whole_bundle_refuses_section_locators(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="section_locators"):
        _extract(_core(tmp_path), section_locators=("/document[1]",))


def test_the_filters_each_request_does_take_still_work(tmp_path: Path) -> None:
    core = _core(tmp_path)
    assert _extract(core, slice_only=True, section_codes=("34068-7",)).payload
    assert _extract(core, section_name_contains=("DOSAGE",)).payload
    assert _extract(core, index_only=True).payload


@pytest.mark.xfail(strict=True, reason="#54 K3: filter dropped silently")
@pytest.mark.parametrize(
    "flags",
    [
        ["--slice", "--section-name", "DOSAGE"],
        ["--index-only", "--section-name", "DOSAGE"],
        ["--index-only", "--section-code", "34068-7"],
    ],
)
def test_the_cli_refuses_a_filter_it_would_drop(tmp_path: Path, flags: list[str]) -> None:
    from odd.core.cli import main

    with pytest.raises(SystemExit) as stopped:
        main(["extract", "--set-id", ELIQUIS_SET_ID, "--data-dir", str(tmp_path), *flags])
    assert stopped.value.code == 2
