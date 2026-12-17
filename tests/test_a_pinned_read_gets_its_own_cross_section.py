"""A pinned read is explained by the cross-section that produced it, or by none.

`internal issue: a-pinned-metric-read-gets-a-cross-section-that-did-not-produce-it.md`:
`Store.record_cross_section` replaces the anchor log per `(metric, date, bound)`,
and `Store.cross_section` read it back with **no execution filter** -- so a
reparse plus an edited formula that recomputes the same `(date, bound)` pairs
overwrote the earlier pass's anchors, and a read pinned to the earlier digest
got the old value explained by the new peers.

Measured before the fix: A's figure is 30.0 and its pinned rank is 2.0, while
the cross-section handed back alongside it held B at 50.0 -- **a rank of 2 for a
figure of 30.0 cannot come from a cross-section whose only peer is 50.0.** The
number and its explanation contradicted each other, which is the one thing
storing the anchors instead of re-deriving them exists to prevent
(`src/qanat/cross_section.py:51`).

The fix is read-side: the anchor row already carries the execution that wrote
it, so the trace is given the execution of the row it resolved and asks only for
that execution's cross-section. A pinned execution whose anchors a later pass
overwrote therefore answers *nothing is recorded* -- which `cross_section.sentence`
already says in words -- rather than answering with somebody else's peers.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from qanat.catalog import trace_value
from qanat.project import load
from qanat.runner import run_definition
from qanat.store import Store

A = "0000000001"
B = "0000000002"

DATE = "2026-01-10"
A_KNOWN = "2026-01-10"
B_KNOWN = "2026-01-21"

#: Read after both filings are public, so the bound is B's day and both
#: subjects are in the cross-section.
AS_OF = "2026-01-25"

#: A is the higher figure, so with B at 10.0 in the cross-section A ranks 2.
PE_V1 = pd.DataFrame({
    "subject": [A, B],
    "date": pd.to_datetime([DATE, DATE]),
    "value": [30.0, 10.0],
    "document": ["FA", "FB"],
    "known": pd.to_datetime([A_KNOWN, B_KNOWN]),
})

#: B's figure corrected upward past A's. Same filing, same publication day --
#: this is a reparse of the same filings, not a new one, so the bounds the
#: second pass computes are the pairs the first one already wrote.
PE_V2 = PE_V1.assign(value=[30.0, 50.0])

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

DOCUMENTS = pd.DataFrame({
    "id": ["FA", "FB"],
    "entity": [A, B],
    "doc_type": ["10-K", "10-K"],
    "published_at": pd.to_datetime([A_KNOWN, B_KNOWN]),
    "period_end": pd.to_datetime([DATE, DATE]),
    "source_keys": [f'{{"cik": "{A}"}}', f'{{"cik": "{B}"}}'],
})

RANK_SQL = """\
SELECT subject,
       date,
       CAST(rank() OVER (PARTITION BY date ORDER BY value) AS DOUBLE) AS value,
       document,
       known
FROM metrics__pe
"""

#: The same answer, written differently, so the definition digest moves the way
#: an edited formula moves it. `ORDER BY value ASC` ranks exactly as `ORDER BY
#: value` does -- what changes is the spec's text and therefore its digest.
RANK_SQL_V2 = RANK_SQL.replace("ORDER BY value)", "ORDER BY value ASC)")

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


def _write_pe(store: Store, frame: pd.DataFrame) -> None:
    store.write("metrics.pe", frame.copy(), mode="replace",
                key=["subject", "date", "document", "known"])


def _digest(root: Path, project) -> str:
    from qanat.plan import definition_spec, digest

    return digest(definition_spec(project.definition("pe_rank"), root))


@pytest.fixture
def reparsed(tmp_path: Path):
    """Two passes over the same filings: the second corrects B and is edited.

    Yields the store, the project, the root and the **first** pass's digest --
    the version a kept answer would have been pinned to.
    """
    (tmp_path / "qanat.yaml").write_text(QANAT_YAML)
    (tmp_path / "jobs.yaml").write_text(JOBS)
    (tmp_path / "transforms").mkdir(exist_ok=True)
    (tmp_path / "transforms" / "pe_rank.sql").write_text(RANK_SQL)
    project, root = load(tmp_path)
    store = Store(project.store_url(root))
    try:
        store.write("raw.documents", DOCUMENTS.copy(), mode="replace")
        _write_pe(store, PE_V1)
        v1 = _digest(root, project)
        assert run_definition(store, project, root, "pe_rank").ok

        # The reparse: the input corrected and the formula edited, so the
        # second pass recomputes the same `(date, bound)` pairs under a new
        # digest. Reloaded, because the digest is taken off the spec on disk.
        _write_pe(store, PE_V2)
        (tmp_path / "transforms" / "pe_rank.sql").write_text(RANK_SQL_V2)
        project, root = load(tmp_path)
        v2 = _digest(root, project)
        assert v2 != v1, "the edited formula must move the digest"
        assert run_definition(store, project, root, "pe_rank").ok

        yield store, project, root, v1
    finally:
        store.close()


def test_the_pinned_value_is_the_one_the_pinned_formula_computed(reparsed):
    """The premise. Pinning to v1 still answers 2.0, the rank A held when B's
    figure was 10.0 -- so the explanation beside it is about that number."""
    store, project, _root, v1 = reparsed

    out = trace_value(store, project, "pe_rank", A, AS_OF, version=v1)

    assert out["value"] == 2.0, out
    assert out["cross_sectional"] is True
    assert out["bound"] == B_KNOWN, out["bound"]


def test_a_pinned_read_is_never_explained_by_a_figure_it_could_not_have_used(reparsed):
    """**The defect, by number.** A rank of 2.0 for a figure of 30.0 cannot come
    from a cross-section whose peer is 50.0. Before the fix the trace handed back
    exactly that."""
    store, project, _root, v1 = reparsed

    out = trace_value(store, project, "pe_rank", A, AS_OF, version=v1)
    peers = out["cross_section"]

    assert out["value"] == 2.0, out
    figures = {str(p["subject"]): p["value"] for p in peers}
    assert figures.get(B) != 50.0, (
        f"the pinned v1 value {out['value']} is explained by B at "
        f"{figures.get(B)}, which only the later pass computed: {peers}")


def test_an_overwritten_cross_section_reads_as_nothing_recorded(reparsed):
    """And it says so, rather than going quiet. The later pass deleted v1's
    anchors for that `(date, bound)`, so there is nothing of v1's left to show
    and the note is the one `sentence` writes for an unrecorded cross-section."""
    store, project, _root, v1 = reparsed

    out = trace_value(store, project, "pe_rank", A, AS_OF, version=v1)

    assert out["cross_section"] == [], out["cross_section"]
    assert "no cross-section is recorded" in out["cross_section_note"]
    assert "cannot be named" in out["cross_section_note"]


def test_the_unpinned_read_still_gets_the_cross_section_that_produced_it(reparsed):
    """The other side of the filter: an unpinned read passes no execution, so it
    keeps the newest anchors -- which are the ones that explain the newest row.

    Asserted on B, because B is the subject the second pass actually wrote a
    corrected row for: its rank among {30.0, 50.0} ascending is 2.0, and the
    cross-section handed back holds exactly those two figures. A's row was *not*
    corrected by that pass, and that is its own defect --
    `internal issue: a-corrected-cross-section-never-reaches-the-row-it-should-move.md`.
    """
    store, project, _root, _v1 = reparsed

    out = trace_value(store, project, "pe_rank", B, AS_OF)
    figures = {str(p["subject"]): p["value"] for p in out["cross_section"]}

    assert out["value"] == 2.0, out
    assert figures == {A: 30.0, B: 50.0}, out["cross_section"]
