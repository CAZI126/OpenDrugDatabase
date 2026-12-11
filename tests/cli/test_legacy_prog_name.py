"""The legacy CLI names itself the way it is installed (audit #54).

pyproject.toml installs this parser as ``odd-legacy``; ``odd`` is the core
entry point. A usage line that says ``odd`` points the reader at the other
program.
"""

from __future__ import annotations

import pytest

from odd.cli.main import build_parser


@pytest.mark.xfail(strict=True, reason="audit #54: the usage line says odd")
def test_the_usage_line_names_odd_legacy() -> None:
    usage = build_parser().format_usage()

    assert usage.startswith("usage: odd-legacy ")
