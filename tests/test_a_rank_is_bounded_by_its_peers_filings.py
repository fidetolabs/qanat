"""A rank as of a date, built from what its peers had published by then.

`internal issue: a-rank-as-of-a-date-can-embed-a-peer-value-that-was-not-public-then.md`:
a rank's value is a position in a whole date's cross-section, so it depends on
every peer's figure -- and those peers file on their own days. The row carries
one `document` and one `known`, computed from the ranked subject's own input, so
a rank read as of a date could embed a peer figure that was not public then and
nothing on the row said so.

**The real corpus cannot show it.** Measured on `qanat-check`, no metric table
holds a row whose `known` is after its `date`, and none holds a row with a
same-date peer whose `known` is later -- so the leak has no instances in that
data and a rebuild there proves only that nothing was broken. The case has to be
constructed, and this is it: two subjects on one date, where B's figure becomes
public eleven days after A's.

Under the old single pass A's rank on 2026-01-10 was computed against B's
2026-01-21 figure. Under the bounded path A is ranked against the data public on
its own day, and gets a **second** row when B's filing lands and the position
moves. Both the wrong old number and the two right new ones are asserted by
value.

The whole battery is here, including what `trace_metric_value` hands a caller
back: a library-level check of the cross-section log proves nothing about what
arrives at the other end of the tool.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from qanat import mcp
from qanat.project import load
from qanat.runner import run_definition
from qanat.store import Store

A = "0000000001"
B = "0000000002"

#: One date, two subjects, two publication days. A's PE is the higher of the
#: two, so with B in the cross-section A is second and without it A is first.
DATE = "2026-01-10"
A_KNOWN = "2026-01-10"
B_KNOWN = "2026-01-21"

PE = pd.DataFrame({
    "subject": [A, B],
    "date": pd.to_datetime([DATE, DATE]),
    "value": [30.0, 10.0],
    "document": ["FA", "FB"],
    "known": pd.to_datetime([A_KNOWN, B_KNOWN]),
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

#: The two filings the two figures came from. A trace resolves a filer through
#: this table, and names the filing a row carries out of it.
DOCUMENTS = pd.DataFrame({
    "id": ["FA", "FB"],
    "entity": [A, B],
    "doc_type": ["10-K", "10-K"],
    "published_at": pd.to_datetime([A_KNOWN, B_KNOWN]),
    "period_end": pd.to_datetime([DATE, DATE]),
    "source_keys": [f'{{"cik": "{A}"}}', f'{{"cik": "{B}"}}'],
})

#: The rank, exactly as an author would write it -- and it is never rewritten.
#: `metrics__pe` keeps saying `metrics__pe`; what moves is what that name
#: resolves to while one bound is open.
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
      cross_sectional: {cross_sectional}
"""


def build(tmp_path: Path, cross_sectional: bool) -> tuple[Store, object, Path]:
    (tmp_path / "qanat.yaml").write_text(QANAT_YAML)
    (tmp_path / "jobs.yaml").write_text(
        JOBS.format(cross_sectional="true" if cross_sectional else "false"))
    (tmp_path / "transforms").mkdir(exist_ok=True)
    (tmp_path / "transforms" / "pe_rank.sql").write_text(RANK_SQL)
    project, root = load(tmp_path)
    store = Store(project.store_url(root))
    store.write("raw.documents", DOCUMENTS.copy(), mode="replace")
    store.write("metrics.pe", PE.copy(), mode="replace",
                key=["subject", "date", "document", "known"])
    return store, project, root


def ranks(store: Store) -> list[dict]:
    got = store.read("metrics.pe_rank").sort_values(["subject", "known"])
    return [{"subject": r["subject"], "date": str(r["date"])[:10],
             "value": float(r["value"]), "document": r["document"],
             "known": str(r["known"])[:10]} for r in got.to_dict("records")]


@pytest.fixture
def leaking(tmp_path: Path):
    """The defect: one pass over the whole table, which is what shipped."""
    store, project, root = build(tmp_path, cross_sectional=False)
    try:
        assert run_definition(store, project, root, "pe_rank").ok
        yield store, project, root
    finally:
        store.close()


@pytest.fixture
def bounded(tmp_path: Path):
    """The fix: one pass per day an input became public."""
    store, project, root = build(tmp_path, cross_sectional=True)
    try:
        assert run_definition(store, project, root, "pe_rank").ok
        yield store, project, root
    finally:
        store.close()


# ---- the defect ---------------------------------------------------------------
def test_one_pass_gives_a_ranking_built_from_a_figure_nobody_could_see(leaking):
    """**The leak, by number.** A's row says it was public on 2026-01-10 and
    its value is 2 -- a position that can only be held by being measured against
    B, whose figure was eleven days away."""
    store, _p, _r = leaking
    got = ranks(store)

    assert len(got) == 2, got
    mine = next(r for r in got if r["subject"] == A)
    assert mine["known"] == A_KNOWN, "the row claims A's own publication day"
    assert mine["value"] == 2.0, (
        "A is second, which is only true once B's 2026-01-21 figure is in the "
        "cross-section")


# ---- the fix ------------------------------------------------------------------
def test_a_bounded_pass_ranks_against_what_was_public_on_the_day(bounded):
    """A on its own day is the only member of the cross-section, so it is
    first. **That is the number a reader on 2026-01-10 could have been given.**"""
    store, _p, _r = bounded
    mine = [r for r in ranks(store) if r["subject"] == A]

    first = next(r for r in mine if r["known"] == A_KNOWN)
    assert first["value"] == 1.0, (
        "A was ranked against a figure that was not public on its own `known`")
    assert first["document"] == "FA"


def test_the_later_peer_writes_a_second_row_rather_than_moving_the_first(bounded):
    """**Two rows, and that is the exactness.** B filing is a new fact about an
    old date, so A's position at 2026-01-21 is a second row carrying the later
    `known` -- and the row a reader was already given is still there."""
    store, _p, _r = bounded
    mine = sorted((r for r in ranks(store) if r["subject"] == A),
                  key=lambda r: r["known"])

    assert len(mine) == 2, mine
    assert [r["known"] for r in mine] == [A_KNOWN, B_KNOWN]
    assert [r["value"] for r in mine] == [1.0, 2.0]
    # Same subject, same date, same filing. Only `known` tells them apart, which
    # is why it is in `METRIC_KEY`.
    assert {r["date"] for r in mine} == {DATE}
    assert {r["document"] for r in mine} == {"FA"}


def test_a_peer_with_nothing_public_is_absent_rather_than_delaying_the_rank(bounded):
    """The ruling, stated as a row count and a value. B has no row at the earlier
    bound -- it is simply not in that cross-section -- and A's rank is not held
    back to wait for it, nor computed as though B were there."""
    store, _p, _r = bounded
    at_first = [r for r in ranks(store) if r["known"] == A_KNOWN]

    assert [r["subject"] for r in at_first] == [A]
    assert at_first[0]["value"] == 1.0, (
        "A's rank at its own bound counts a peer that had published nothing")


def test_a_rank_no_later_filing_moved_is_one_row(bounded):
    """The deduplication, and the whole table's shape. B's own position never
    changes after its filing lands, so it writes one row and not one per bound
    -- while A, whose position moved, writes two. Three rows, not two and not
    one per subject per bound."""
    store, _p, _r = bounded
    got = ranks(store)
    theirs = [r for r in got if r["subject"] == B]

    assert len(got) == 3, got
    assert len(theirs) == 1, theirs
    assert theirs[0]["known"] == B_KNOWN
    assert theirs[0]["value"] == 1.0, "B is the cheaper of the two"


def test_a_screen_as_of_each_day_gets_the_rank_that_was_true_then(bounded):
    """What the two rows are *for*. The same subject, the same date, read as of
    two days, and the answers differ -- which is the whole point of the bound."""
    from qanat.screen import metric_rows

    store, project, _r = bounded
    before = metric_rows(store, project, "pe_rank", "2026-01-15")
    after = metric_rows(store, project, "pe_rank", "2026-01-25")

    assert float(before[before["subject"] == A].iloc[0]["value"]) == 1.0
    assert float(after[after["subject"] == A].iloc[0]["value"]) == 2.0


# ---- the anchors, at the door a caller actually uses --------------------------
def test_trace_metric_value_names_every_peer_and_the_day_it_was_published(bounded):
    """**The acceptance line.** Through the tool, not the library: one entry per
    peer in the bound's cross-section, each naming the peer, the figure used, the
    filing and that filing's publication day, plus the bound itself."""
    store, _p, root = bounded
    store.close()
    s = mcp.Session(str(root))
    try:
        reply = mcp._dispatch(
            s, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "trace_metric_value",
                           "arguments": {"metric": "pe_rank", "filer": A,
                                         "as_of": "2026-01-25"}}},
            mcp.tools_for("authoring"))
        said = reply["result"]["content"][0]["text"]
        assert not reply["result"].get("isError"), said
        out = json.loads(said)
    finally:
        s.close()

    assert out["cross_sectional"] is True
    assert str(out["bound"])[:10] == B_KNOWN
    peers = {p["subject"]: p for p in out["cross_section"]}
    assert set(peers) == {A, B}, out["cross_section"]
    assert peers[A]["value"] == 30.0
    assert peers[A]["document"] == "FA"
    assert peers[A]["anchor"][:10] == A_KNOWN
    assert peers[B]["value"] == 10.0
    assert peers[B]["document"] == "FB"
    # **The anchor date is the point.** B's figure is in this cross-section
    # because it was published by the bound, and the row says which day that was.
    assert peers[B]["anchor"][:10] == B_KNOWN
    # And one sentence an agent can repeat back.
    note = out["cross_section_note"]
    assert "cross-sectional" in note and "2 peer" in note, note
    assert B_KNOWN in note, note


def test_the_earlier_bound_has_its_own_cross_section_of_one(bounded):
    """The anchors are per bound, not per metric. Read as of a day before B
    filed, the cross-section A's position came from holds only A."""
    store, _p, root = bounded
    store.close()
    s = mcp.Session(str(root))
    try:
        reply = mcp._dispatch(
            s, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "trace_metric_value",
                           "arguments": {"metric": "pe_rank", "filer": A,
                                         "as_of": "2026-01-15"}}},
            mcp.tools_for("authoring"))
        out = json.loads(reply["result"]["content"][0]["text"])
    finally:
        s.close()

    assert str(out["bound"])[:10] == A_KNOWN
    assert [p["subject"] for p in out["cross_section"]] == [A]
    assert "1 peer" in out["cross_section_note"], out["cross_section_note"]


def test_a_per_subject_metric_is_not_given_a_cross_section(leaking):
    """The bound. `pe_rank` without the option is an ordinary metric, and
    nothing about it claims to have peers."""
    from qanat.catalog import trace_value

    store, project, _r = leaking
    out = trace_value(store, project, "pe_rank", A, "2026-01-25")

    assert "cross_section" not in out
    assert "cross_sectional" not in out
