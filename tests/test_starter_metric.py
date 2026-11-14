"""The metric `qanat init` ships, run over facts that restate each other.

**A 10-K reports the year before it as a comparative**, so a fiscal year is
normally reported twice: once in its own 10-K and again in the next one. The
starter formula used to keep only the newest year each filing reported and then
pick one filing per date, so the comparative was discarded twice over and a
restatement could not reach a row however the table was keyed.

These facts are synthetic on purpose. Apple restates its net margin rarely
enough that real filings cannot show the case the formula has to get right --
two filings speaking about one day and **disagreeing**.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from qanat.project import load
from qanat.runner import run_definition
from qanat.scaffold import write_project
from qanat.store import Store

CIK = "0000320193"

#: (document, published, period_start, period_end, net income, revenue)
#:
#: `A26` reports FY2026 and restates FY2025: 110/400 where `A25` said 100/400.
FILINGS = [
    ("A25", "2025-10-31", "2023-10-01", "2024-09-28", 90.0, 300.0),   # FY2024, comparative
    ("A25", "2025-10-31", "2024-09-29", "2025-09-27", 100.0, 400.0),  # FY2025, its own year
    ("A26", "2026-11-03", "2024-09-29", "2025-09-27", 110.0, 400.0),  # FY2025, RESTATED
    ("A26", "2026-11-03", "2025-09-28", "2026-09-26", 120.0, 400.0),  # FY2026, its own year
]

#: A 10-Q: it makes a filing day and reports no full year, so its value has to
#: be carried forward from the last year anybody had reported.
QUARTER = ("Q26", "2026-05-01", "2026-01-01", "2026-03-31", 30.0, 100.0)


def facts() -> pd.DataFrame:
    rows = []
    for doc, pub, start, end, ni, rev in [*FILINGS, QUARTER]:
        for concept, value in (("us-gaap:NetIncomeLoss", ni),
                               ("us-gaap:Revenues", rev)):
            rows.append({
                "document": doc, "subject": CIK, "concept": concept,
                "dims": "{}", "period_start": pd.Timestamp(start),
                "period_end": pd.Timestamp(end), "is_instant": False,
                "value": value, "unit": "iso4217:USD", "decimals": "-6",
                "taxonomy": "us-gaap", "source": "sec", "fact_id": f"{doc}-{concept}-{end}",
                "as_of": pd.Timestamp(pub),
            })
    return pd.DataFrame(rows)


@pytest.fixture
def filled(tmp_path: Path):
    write_project(tmp_path, "starter")
    project, root = load(tmp_path)
    store = Store(project.store_url(root))
    store.write("normalized.facts", facts(), mode="replace")
    assert run_definition(store, project, root, "net_margin").ok
    try:
        yield store, project, root
    finally:
        store.close()


def rows(store: Store) -> list[dict]:
    got = store.read("metrics.net_margin").sort_values(["date", "known"])
    return [{"date": str(r["date"])[:10], "value": round(float(r["value"]), 4),
             "document": r["document"], "known": str(r["known"])[:10]}
            for r in got.to_dict("records")]


def test_a_restated_year_writes_a_second_row_beside_the_first(filled):
    """**The whole plan, on the metric the product ships.** Both numbers stay."""
    store, _p, _r = filled
    at_2025 = [r for r in rows(store) if r["date"] == "2025-10-31"]

    assert len(at_2025) == 2, "one filing's answer replaced the other's"
    assert {r["document"] for r in at_2025} == {"A25", "A26"}
    assert {r["value"] for r in at_2025} == {0.25, 0.275}


def test_the_restating_row_is_known_after_the_day_it_is_about(filled):
    """`known > date` is what a restatement looks like, and what T-02 filters on."""
    store, _p, _r = filled
    late = [r for r in rows(store) if r["known"] > r["date"]]

    assert late, "nothing speaks about a day earlier than itself"
    assert all(r["document"] == "A26" for r in late)
    assert {r["date"] for r in late} == {"2025-10-31", "2026-05-01"}


def test_a_filing_day_with_no_year_of_its_own_carries_the_last_one_forward(filled):
    """A 10-Q reports no full year, so its date takes the newest year reported."""
    store, _p, _r = filled
    at_q = [r for r in rows(store) if r["date"] == "2026-05-01"]

    assert {r["document"] for r in at_q} == {"A25", "A26"}, "both speak to FY2025"
    assert all(r["known"] != r["date"] for r in at_q), "the numbers are not the 10-Q's"


def test_which_year_applies_is_decided_only_from_what_was_public_then(filled):
    """FY2026 was not public on 2025-10-31, so that day is still FY2025's."""
    store, _p, _r = filled
    at_2025 = {r["value"] for r in rows(store) if r["date"] == "2025-10-31"}

    assert 0.3 not in at_2025, "a day took a year reported after it"
    at_2026 = [r for r in rows(store) if r["date"] == "2026-11-03"]
    assert len(at_2026) == 1 and at_2026[0]["value"] == 0.3
    assert at_2026[0]["document"] == "A26", "only one filing has spoken about FY2026"


def test_a_corpus_of_one_filing_is_one_row_per_date(filled, tmp_path):
    """Nothing about this shape costs a project that holds no restatement."""
    write_project(tmp_path / "solo", "solo")
    project, root = load(tmp_path / "solo")
    store = Store(project.store_url(root))
    try:
        only = facts()
        store.write("normalized.facts", only[only["document"] == "A25"], mode="replace")
        assert run_definition(store, project, root, "net_margin").ok
        assert len(rows(store)) == 1
        assert rows(store)[0] == {"date": "2025-10-31", "value": 0.25,
                                  "document": "A25", "known": "2025-10-31"}
    finally:
        store.close()


def test_running_it_again_writes_nothing(filled):
    """A metric is keyed, so a pass that finds nothing new adds nothing."""
    store, project, root = filled
    before = len(rows(store))
    result = run_definition(store, project, root, "net_margin")
    assert result.ok and result.rows == 0
    assert len(rows(store)) == before
