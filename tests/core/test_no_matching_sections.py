"""A section filter that matches nothing is not reported as a success (audit #54, K3).

The bundle or slice is still written, and it still says ``returned_section_count``
is 0. What changes is the command's own answer: it names the outcome and exits
2 (not 1, which means an error), so a script that only reads the exit code is
not told it got sections.
"""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from odd.core.cli import main
from tests.core.test_core_pipeline import ELIQUIS_SET_ID, ELIQUIS_VERSION, pipeline

ABSENT_CODE = "00000-0"
PRESENT_CODE = "34067-9"


def run(tmp_path: Path, *extra: str) -> tuple[int, dict]:
    core = pipeline(tmp_path)
    core.acquire("Eliquis", set_id=ELIQUIS_SET_ID)
    out = io.StringIO()
    code = main(
        [
            "--data-dir", str(tmp_path / "data"),
            "extract", "--set-id", ELIQUIS_SET_ID, "--source-version", ELIQUIS_VERSION,
            *extra,
        ],
        stream=out,
    )
    return code, json.loads(out.getvalue())


@pytest.mark.parametrize(
    "extra",
    [
        ("--section-code", ABSENT_CODE),
        ("--section-name", "no heading has these words"),
        ("--slice", "--section-code", ABSENT_CODE),
    ],
)
def test_a_filter_that_matches_nothing_is_not_a_success(
    tmp_path: Path, extra: tuple[str, ...]
) -> None:
    code, report = run(tmp_path, *extra)

    assert report["status"] == "no_matching_sections"
    assert code == 2, "not 1, which means an error"
    assert Path(report["evidence_path"]).is_file(), "the bundle is still written"


@pytest.mark.parametrize(
    "extra",
    [
        (),
        ("--section-code", PRESENT_CODE),
        ("--section-code", PRESENT_CODE, "--section-code", ABSENT_CODE),
        ("--slice", "--section-code", PRESENT_CODE),
        # A blank filter is not a filter that matched nothing.
        ("--section-code", ""),
        ("--section-name", " "),
    ],
)
def test_a_filter_that_matches_something_is_still_extracted(
    tmp_path: Path, extra: tuple[str, ...]
) -> None:
    code, report = run(tmp_path, *extra)

    assert report["status"] == "extracted"
    assert code == 0


def test_a_slice_with_a_heading_filter_is_refused_not_extracted(tmp_path: Path) -> None:
    # A slice takes codes only. This used to be a case that was "still extracted"
    # (the heading filter was ignored); since PR #34 the parser refuses it instead.
    with pytest.raises(SystemExit) as refused:
        run(tmp_path, "--slice", "--section-name", "INDICATIONS")

    assert refused.value.code == 2
