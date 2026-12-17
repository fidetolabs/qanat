"""A cross-sectional pass run under a screen, measured rather than reasoned about.

`internal issue: a-cross-sectional-pass-under-a-screen-has-no-test.md`. `b33df78`
made a cross-sectional metric run once per `known` bound, and a screen as of a
date is a single point-in-time pass. The two together had **no test**: the only
screened coverage in the suite is the look-ahead battery over per-subject
metrics, which never reaches this path, so the property that matters most here
-- that a screen at `D` cannot cause a row dated after `D` to be written -- was
held by a docstring.

The fixture is the one the bound was built for: two subjects on one date, where
B's figure becomes public eleven days after A's. Screened at a day between the
two, the later bound must not run at all.

**Driven through `runner.run`, which is the door the product uses** -- the
`run_project` tool and the CLI both call it, and it is what opens the as-of
views. `run_definition(..., as_of=...)` alone does not open them, which is
`internal issue: a-screened-run-leaves-the-future-row-its-refusal-caught.md`.

`Store.known_bounds` is the guard the code names, and it turns out **not to be
the only one**: delete its `as_of` clamp alone and all five tests still pass,
because the later bound's pass then reads inputs that the as-of views have
already emptied of B and produces a row whose signature equals the earlier
bound's, which `cross_section._deduplicated` drops. Two independent guards, and
either suffices on this fixture. Remove BOTH -- the clamp and the deduplication
-- and 3 of the 5 fail, the pass stamping rows with a bound after the day
screened and the look-ahead check then failing the transform. That is the
measurement the issue asked for; the docstring claim that the clamp holds the
property is true but not the whole account.

**The second hole the issue names -- `trace_metric_value` with `version` pinned
on a cross-sectional metric -- is NOT covered here. It was measured instead, and
it leaks**: pinned to the first formula's digest, the value stays 2.0 while the
cross-section reports the peer's corrected figure of 50.0, which cannot produce
a rank of 2 against 30.0. Filed as
`internal issue: a-pinned-metric-read-gets-a-cross-section-that-did-not-produce-it.md`.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from qanat import runner
from qanat.project import load
from qanat.store import Store

A = "0000000001"
B = "0000000002"

DATE = "2026-01-10"
A_KNOWN = "2026-01-10"
B_KNOWN = "2026-01-21"
#: Between the two publication days: A's figure is public, B's is not.
BETWEEN = "2026-01-15"
AFTER = "2026-01-25"

PE = pd.DataFrame({
    "subject": [A, B],
    "date": pd.to_datetime([DATE, DATE]),
    "value": [30.0, 10.0],
    "document": ["FA", "FB"],
    "known": pd.to_datetime([A_KNOWN, B_KNOWN]),
})

DOCUMENTS = pd.DataFrame({
    "id": ["FA", "FB"],
    "entity": [A, B],
    "doc_type": ["10-K", "10-K"],
    "published_at": pd.to_datetime([A_KNOWN, B_KNOWN]),
    "period_end": pd.to_datetime([DATE, DATE]),
    "source_keys": [f'{{"cik": "{A}"}}', f'{{"cik": "{B}"}}'],
})

QANAT_YAML = """\
project: xs
store: ./data
stages:
  - id: raw
    kind: raw
  - id: metrics
    kind: metrics
time_columns:
  raw.documents: published_at
  metrics.pe: known
  metrics.pe_rank: known
corpus:
  documents: raw.documents
"""

RANK_SQL = """\
SELECT subject,
       date,
       CAST(rank() OVER (PARTITION BY date ORDER BY value) AS DOUBLE) AS value,
       document,
       known
FROM metrics__pe
"""

JOBS = """\
transform_job_definitions:
  - id: pe_rank
    from: [metrics.pe]
    to:   [metrics.pe_rank]
    script: transforms/pe_rank.sql
    key:  [subject, date, document, known]
    options:
      cross_sectional: true
"""


@pytest.fixture
def project(tmp_path: Path):
    (tmp_path / "qanat.yaml").write_text(QANAT_YAML)
    (tmp_path / "jobs.yaml").write_text(JOBS)
    (tmp_path / "transforms").mkdir(exist_ok=True)
    (tmp_path / "transforms" / "pe_rank.sql").write_text(RANK_SQL)
    loaded, root = load(tmp_path)
    store = Store(loaded.store_url(root))
    try:
        store.write("raw.documents", DOCUMENTS.copy(), mode="replace")
        store.write("metrics.pe", PE.copy(), mode="replace",
                    key=["subject", "date", "document", "known"])
        yield store, loaded, root
    finally:
        store.close()


def screened(project, as_of: str | None) -> dict:
    """One pass of the metric, as of a day -- the product's own door."""
    store, loaded, root = project
    out = runner.run(store, loaded, root, definition="pe_rank", as_of=as_of)
    assert out["ok"], out["results"]
    return out


def rows(store: Store) -> list[dict]:
    if not store.exists("metrics.pe_rank"):
        return []
    got = store.read("metrics.pe_rank").sort_values(["subject", "known"])
    return [{"subject": r["subject"], "value": float(r["value"]),
             "known": str(r["known"])[:10]} for r in got.to_dict("records")]


def test_a_screened_pass_writes_no_row_dated_after_the_day_screened(project):
    """**The property.** Screened at 2026-01-15, the 2026-01-21 bound is not a
    day this screen may know about, so no pass runs at it and no row carries
    it."""
    store, _p, _r = project

    screened(project, BETWEEN)

    got = rows(store)
    assert got, "the screened pass wrote nothing at all"
    assert {r["known"] for r in got} == {A_KNOWN}, got
    assert all(r["known"] <= BETWEEN for r in got), got


def test_a_screened_pass_ranks_against_what_was_public_on_that_day(project):
    """And the figure is the screened one, not merely a row with an early date:
    at 2026-01-15 only A is in the cross-section, so A is first and alone."""
    store, _p, _r = project

    out = screened(project, BETWEEN)

    assert out["results"][0]["rows"] == 1, out["results"]
    assert rows(store) == [{"subject": A, "value": 1.0, "known": A_KNOWN}]


def test_a_screened_pass_before_anything_was_public_writes_nothing(project):
    """A screen earlier than every publication day has no bound to run at. Not
    an error: `known_bounds` comes back empty and the pass reports 0 rows."""
    store, _p, _r = project

    out = screened(project, "2026-01-01")

    assert out["results"][0]["rows"] == 0, out["results"]
    assert rows(store) == []


def test_a_screened_pass_at_a_later_day_sees_the_bound_it_may_see(project):
    """The bound, so the clamp is not a blanket. Screened at 2026-01-25 both
    publication days are in the past, so both bounds run and A has two rows."""
    store, _p, _r = project

    screened(project, AFTER)

    got = rows(store)
    mine = [r for r in got if r["subject"] == A]
    assert [r["known"] for r in mine] == [A_KNOWN, B_KNOWN], got
    assert [r["value"] for r in mine] == [1.0, 2.0], got


def test_a_screened_pass_then_an_unscreened_one_keeps_both_bounds(project):
    """The screened row is not a lesser row. A screen at 2026-01-15 writes A's
    first position; the full pass afterwards adds the later bounds beside it
    rather than rewriting it, because `sql_append` never replaces."""
    store, _p, _r = project

    screened(project, BETWEEN)
    first = rows(store)
    screened(project, None)

    got = rows(store)
    assert first == [{"subject": A, "value": 1.0, "known": A_KNOWN}]
    assert len(got) == 3, got
    assert {(r["subject"], r["known"]) for r in got} == {
        (A, A_KNOWN), (A, B_KNOWN), (B, B_KNOWN)}, got
