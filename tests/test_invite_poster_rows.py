"""Each poster row on the join page gets its own slice of the list.

The page script's ``rowSlices`` is run under node, taken from the template between
its ``rows:start`` and ``rows:end`` markers, so the test checks the shipped code.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

TEMPLATE = Path(__file__).parent.parent / "app" / "templates" / "_invite_backdrop.html"
ROWS = 4

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None, reason="node not installed"
)


def _slices(count: int) -> list[list[int]]:
    """Run the page's row slicing for ``count`` posters and return the index lists."""
    source = TEMPLATE.read_text()
    match = re.search(r"/\* rows:start \*/(.*?)/\* rows:end \*/", source, re.S)
    assert match, "rows:start/rows:end markers missing from the template"
    script = (
        f"{match.group(1)}\nconsole.log(JSON.stringify(rowSlices({count}, {ROWS})));"
    )
    out = subprocess.run(  # noqa: S603
        ["node", "-e", script],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return json.loads(out.stdout)


def test_a_long_list_gives_every_row_its_own_slice():
    rows = _slices(60)

    assert len(rows) == ROWS
    assert all(len(row) == 15 for row in rows)
    flat = [i for row in rows for i in row]
    assert sorted(flat) == list(range(60))


def test_a_long_row_repeats_nothing_within_itself():
    for row in _slices(60):
        assert len(set(row)) == len(row)


def test_a_medium_list_gives_every_row_the_whole_list_from_a_different_start():
    rows = _slices(30)

    for row in rows:
        assert sorted(row) == list(range(30))
    assert len({row[0] for row in rows}) == ROWS


def test_a_short_list_fills_each_row_by_repeating_within_it():
    rows = _slices(3)

    for row in rows:
        assert len(row) >= 10
        assert set(row) == {0, 1, 2}


def test_a_single_poster_still_fills_every_row():
    for row in _slices(1):
        assert row == [0] * len(row)
        assert len(row) >= 10
