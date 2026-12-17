"""`run_definition(..., as_of=D)` is screened, so it reads the graph as of `D`.

`internal issue: a-screened-run-leaves-the-future-row-its-refusal-caught.md`
names two ways in. This file holds the second one: `runner.run` opened the
as-of views and `run_definition` did not, so the SAME argument meant two
different things depending on which door a caller took. Called directly, a
cross-sectional transform read the whole table, ran a bound later than `D`,
stamped rows with it, landed them, and only then failed the look-ahead check --
measured on this fixture as `status=failed` with 3 rows in `metrics.pe_rank`,
one of them stamped 2026-01-21 while screening 2026-01-15.

No shipped caller took that door (the `run_project` tool and the CLI both go
through `runner.run`), so this was a trap for the next caller rather than a
live symptom. The fix is that `as_of` opens the views wherever it is passed,
and nests: a caller that opened them already keeps ownership of closing them.

The first way in -- a transform that builds its own future timestamp, is
refused, and leaves its rows behind -- is NOT fixed here and stays open.
"""

from __future__ import annotations

import pytest
from test_a_cross_sectional_pass_under_a_screen import (  # noqa: F401
    A_KNOWN,
    BETWEEN,
    A,
    project,
    rows,
)

from qanat import runner


def test_a_direct_screened_call_opens_the_as_of_views(project):  # noqa: F811
    """The property: through the library door, screened at 2026-01-15, the
    2026-01-21 bound is not a day this screen may know about."""
    store, loaded, root = project

    out = runner.run_definition(store, loaded, root, "pe_rank", as_of=BETWEEN)

    assert out.ok, out.error
    got = rows(store)
    assert all(r["known"] <= BETWEEN for r in got), got
    assert got == [{"subject": A, "value": 1.0, "known": A_KNOWN}], got


def test_the_views_are_closed_again_afterwards(project):  # noqa: F811
    """It opened them, so it closes them: the next unscreened read is whole."""
    store, loaded, root = project

    runner.run_definition(store, loaded, root, "pe_rank", as_of=BETWEEN)

    assert store.as_of is None


def test_a_caller_that_already_opened_them_keeps_them_open(project):  # noqa: F811
    """Nesting. `runner.run` opens the views and then calls this; the inner
    call must not drop them out from under the outer `finally`."""
    store, loaded, root = project

    store.open_pit(BETWEEN, loaded.time_columns)
    try:
        out = runner.run_definition(store, loaded, root, "pe_rank", as_of=BETWEEN)
        assert out.ok, out.error
        assert store.as_of == BETWEEN, "the inner call closed the outer screen"
    finally:
        store.close_pit()
    assert store.as_of is None


@pytest.mark.parametrize("as_of", [None])
def test_an_unscreened_call_opens_nothing(project, as_of):  # noqa: F811
    """And no `as_of` still means no views, so an ordinary run is untouched."""
    store, loaded, root = project

    out = runner.run_definition(store, loaded, root, "pe_rank", as_of=as_of)

    assert out.ok, out.error
    assert store.as_of is None
    assert len(rows(store)) == 3, rows(store)
