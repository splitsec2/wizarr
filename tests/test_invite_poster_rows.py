"""Each poster row on the join page gets its own slice of a shuffled list.

The page script's ``rowSlices`` and ``shuffled`` are run under node, taken from the
template between its ``rows:start`` and ``rows:end`` markers, so the test checks
the shipped code.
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


def _node(expression: str):
    """Evaluate a JavaScript *expression* with the page's row code and return its JSON."""
    source = TEMPLATE.read_text()
    match = re.search(r"/\* rows:start \*/(.*?)/\* rows:end \*/", source, re.S)
    assert match, "rows:start/rows:end markers missing from the template"
    # A fixed pseudo-random sequence, so a run always gives the same answer.
    seeded = (
        "var seed = 7; function random() { seed = (seed * 1664525 + 1013904223) "
        "mod 4294967296; return seed / 4294967296; }"
    ).replace("mod", chr(37))
    script = f"{match.group(1)}\n{seeded}\nconsole.log(JSON.stringify({expression}));"
    out = subprocess.run(  # noqa: S603
        ["node", "-e", script],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return json.loads(out.stdout)


def _slices(count: int) -> list[list[int]]:
    """Run the page's row slicing for ``count`` posters and return the index lists."""
    return _node(f"rowSlices({count}, {ROWS})")


def test_a_long_list_gives_every_row_its_own_slice():
    rows = _slices(60)

    assert len(rows) == ROWS
    assert all(len(row) == 15 for row in rows)
    flat = [i for row in rows for i in row]
    assert sorted(flat) == list(range(60))


def test_ninety_posters_give_rows_of_23_23_22_22_with_none_left_over():
    rows = _slices(90)

    assert [len(row) for row in rows] == [23, 23, 22, 22]
    flat = [i for row in rows for i in row]
    assert sorted(flat) == list(range(90))


@pytest.mark.parametrize("count", [56, 57, 58, 59, 61, 89, 90, 91, 100])
def test_the_rows_differ_by_at_most_one_poster_and_share_none(count):
    rows = _slices(count)

    lengths = [len(row) for row in rows]
    assert max(lengths) - min(lengths) <= 1
    flat = [i for row in rows for i in row]
    assert sorted(flat) == list(range(count))


def test_a_long_row_repeats_nothing_within_itself():
    for row in _slices(90):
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


def _ordered(count: int) -> list[int]:
    return list(range(count))


def test_shuffling_keeps_every_poster_once():
    out = _node(f"shuffled({_ordered(90)}, random)")

    assert sorted(out) == _ordered(90)


def test_shuffling_changes_the_order():
    assert _node(f"shuffled({_ordered(90)}, random)") != _ordered(90)


def test_shuffling_leaves_the_list_it_was_given_alone():
    out = _node(
        f"(function () {{ var l = {_ordered(10)}; shuffled(l, random); return l; }})()"
    )

    assert out == _ordered(10)


def test_a_different_random_sequence_gives_a_different_order():
    first = _node(f"shuffled({_ordered(90)}, random)")
    second = _node(
        f"(function () {{ random(); random(); return shuffled({_ordered(90)}, random); }})()"
    )

    assert first != second


def test_short_lists_shuffle_without_error():
    assert _node("shuffled([], random)") == []
    assert _node("shuffled([7], random)") == [7]


def test_shuffled_rows_are_not_bands_of_consecutive_release_dates():
    """The list is newest first; after the shuffle no row is a run of neighbours."""
    posters = _ordered(90)
    out = _node(
        f"(function () {{ var order = shuffled({posters}, random);"
        f" return rowSlices(order.length, {ROWS}).map(function (r) "
        "{ return r.map(function (i) { return order[i]; }); }); })()"
    )

    flat = [i for row in out for i in row]
    assert sorted(flat) == posters  # still 60 distinct posters, none twice on screen
    for row in out:
        assert row != sorted(row)
        assert row != list(range(row[0], row[0] + len(row)))


def test_the_page_shuffles_the_list_before_it_cuts_the_rows():
    source = TEMPLATE.read_text()

    assert "show(shuffled(loaded, Math.random))" in source


def test_the_page_takes_up_to_ninety_posters():
    assert "MAX = 90" in TEMPLATE.read_text()
