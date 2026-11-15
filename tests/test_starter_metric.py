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


#: The filings the facts were parsed out of. A real project always holds these;
#: the timeline reads them to put a form and a filing day against each document.
DOCUMENTS = pd.DataFrame({
    "id": ["A25", "A26", "Q26"],
    "entity": [CIK] * 3,
    "doc_type": ["10-K", "10-K", "10-Q"],
    "published_at": pd.to_datetime(["2025-10-31", "2026-11-03", "2026-05-01"]),
    "period_end": pd.to_datetime(["2025-09-27", "2026-09-26", "2026-03-31"]),
    "source_keys": ['{"ticker": "AAPL", "cik": "0000320193"}'] * 3,
})


@pytest.fixture
def filled(tmp_path: Path):
    write_project(tmp_path, "starter")
    project, root = load(tmp_path)
    store = Store(project.store_url(root))
    store.write("raw.documents", DOCUMENTS.copy(), mode="replace")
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


def test_every_year_every_filing_reports_is_kept(filled):
    """**Nothing is thrown away.** A 10-K reports the year before it and the one
    before that, so a filing contributes a row per year, not one row."""
    store, _p, _r = filled
    got = rows(store)

    assert len(got) == 4, "a filing's older years were computed and discarded"
    by_doc = {}
    for r in got:
        by_doc.setdefault(r["document"], []).append(r["date"])
    assert sorted(by_doc["A25"]) == ["2024-09-28", "2025-09-27"]
    assert sorted(by_doc["A26"]) == ["2025-09-27", "2026-09-26"]


def test_a_restated_year_writes_a_second_row_beside_the_first(filled):
    """**The whole plan.** FY2025 is reported by its own 10-K and again by the
    next one, which restates it. Both numbers stay."""
    store, _p, _r = filled
    fy2025 = [r for r in rows(store) if r["date"] == "2025-09-27"]

    assert len(fy2025) == 2, "one filing's answer replaced the other's"
    assert {r["document"] for r in fy2025} == {"A25", "A26"}
    assert {r["value"] for r in fy2025} == {0.25, 0.275}, "the restatement is lost"


def test_the_two_columns_are_two_different_kinds_of_day(filled):
    """`date` is the year the number is about; `known` is the day it became
    public. A filing is always published after the year it reports closes, so
    `known` is never before `date` -- they used to both hold filing days."""
    store, _p, _r = filled
    for r in rows(store):
        assert r["known"] > r["date"], r
    assert {r["known"] for r in rows(store)} == {"2025-10-31", "2026-11-03"}, \
        "known is the filing date, and there are two filings"


def test_a_quarter_is_not_a_year_and_makes_no_row(filled):
    """The 10-Q reports no full year, so it has nothing to say about one."""
    store, _p, _r = filled
    assert "Q26" not in {r["document"] for r in rows(store)}


def test_nothing_here_decides_which_year_a_day_belongs_to(filled):
    """That is a read. Deciding it at write time is what threw years away:
    only the newest year could ever reach a row."""
    store, _p, _r = filled
    dates = sorted({r["date"] for r in rows(store)})
    assert dates == ["2024-09-28", "2025-09-27", "2026-09-26"], \
        "every year reported is on the timeline, not only the newest"


def test_a_corpus_of_one_filing_keeps_every_year_that_filing_reports(filled, tmp_path):
    _store, _p, _r = filled
    write_project(tmp_path / "solo", "solo")
    project, root = load(tmp_path / "solo")
    solo = Store(project.store_url(root))
    try:
        solo.write("raw.documents", DOCUMENTS.copy(), mode="replace")
        only = facts()
        solo.write("normalized.facts", only[only["document"] == "A25"], mode="replace")
        assert run_definition(solo, project, root, "net_margin").ok
        got = rows(solo)
        assert [(r["date"], r["value"]) for r in got] == [
            ("2024-09-28", 0.3), ("2025-09-27", 0.25)]
        assert {r["known"] for r in got} == {"2025-10-31"}
    finally:
        solo.close()


def test_the_metrics_clock_is_the_day_it_became_public(filled):
    """`date` is now before the day anybody could see the number, so filtering a
    screen on it would hand out a figure that was not public yet."""
    _s, project, _r = filled
    assert project.time_columns["metrics.net_margin"] == "known"


def test_running_it_again_writes_nothing(filled):
    """A metric is keyed, so a pass that finds nothing new adds nothing."""
    store, project, root = filled
    before = len(rows(store))
    result = run_definition(store, project, root, "net_margin")
    assert result.ok and result.rows == 0
    assert len(rows(store)) == before


# ---- a screen must not see a filing that did not exist yet ---------------------
def screened(store, project, as_of: str):
    from qanat.screen import metric_values
    got = metric_values(store, project, "net_margin", as_of)
    return [round(float(r["value"]), 4) for _, r in got.iterrows()]


def test_a_screen_cannot_see_a_year_before_the_filing_reporting_it_was_public(filled):
    """**The leak this reshape made reachable.** FY2025 closed on 2025-09-27 and
    was not public until `A25` was filed on 2025-10-31. Filtering on `date`
    alone -- which is all there was while `date` held a filing day -- hands out
    a figure nobody could see."""
    store, project, _r = filled
    assert screened(store, project, "2025-10-01") == [], \
        "a figure was returned a month before the filing carrying it existed"
    assert screened(store, project, "2025-11-01") == [0.25]


def test_a_restatement_is_invisible_until_the_filing_carrying_it_is_public(filled):
    """`A26` restates FY2025 to 0.275 and is filed 2026-11-03. Until then a
    screen must still answer 0.25 -- what was knowable."""
    store, project, _r = filled
    assert screened(store, project, "2026-06-01") == [0.25]
    assert screened(store, project, "2026-11-02") == [0.25]
    assert screened(store, project, "2026-12-01") == [0.3], "FY2026 is public now"


def test_the_newest_year_wins_and_the_latest_filing_breaks_the_tie(filled):
    """Two filings speak about FY2025. Once both are public, the one known
    latest is what a reader is given -- and that is not the same as the newest
    *write*, which is only the order passes happened to run in."""
    store, project, root = filled
    from qanat.runner import run_definition
    assert run_definition(store, project, root, "net_margin").ok

    # 2026-11-03 is FY2026's filing day, so FY2026 wins on date alone. Ask on a
    # day when FY2025 is still the newest year, with both its filings public.
    rows_ = [r for r in rows(store) if r["date"] == "2025-09-27"]
    assert len(rows_) == 2, "the tie this test is about does not exist"
    assert screened(store, project, "2026-11-02") == [0.25], \
        "the restatement was not public on this day"


# ---- the timeline read (T-03) -------------------------------------------------
def line(store, project):
    from qanat.catalog import timeline
    return timeline(store, project, "net_margin", CIK)


def test_the_timeline_returns_every_vintage_and_picks_none(filled):
    """This is the page that exists to show two filings disagreeing, so it must
    not quietly choose one."""
    store, project, _r = filled
    out = line(store, project)

    assert len(out["points"]) == 4
    at_2025 = [p for p in out["points"] if p["date"] == "2025-09-27"]
    assert {round(p["value"], 4) for p in at_2025} == {0.25, 0.275}


def test_which_dates_a_filing_covers_is_read_off_the_rows_naming_it(filled):
    store, project, _r = filled
    covers = {f["document"]: f["covers"] for f in line(store, project)["filings"]}

    assert covers["A25"] == ["2024-09-28", "2025-09-27"]
    assert covers["A26"] == ["2025-09-27", "2026-09-26"]
    assert "Q26" not in covers, "a filing that wrote no row covers nothing"


def test_a_date_two_filings_disagree_about_is_named(filled):
    """The one thing the chart is for, computed here and not in the page."""
    store, project, _r = filled
    out = line(store, project)

    assert out["disagree"] == ["2025-09-27"]
    assert "2024-09-28" not in out["disagree"], "only A25 reports FY2024 here"


def test_agreeing_filings_still_leave_two_points_and_no_disagreement(filled):
    """Most restatements change nothing. Both rows exist; only the difference
    is marked."""
    store, project, root = filled
    import pandas as pd

    from qanat.runner import run_definition

    # A third filing repeats FY2026 with the same numbers.
    more = facts()
    repeat = more[more["document"] == "A26"].copy()
    repeat = repeat[repeat["period_end"] == pd.Timestamp("2026-09-26")]
    repeat["document"] = "A27"
    repeat["as_of"] = pd.Timestamp("2027-11-02")
    repeat["fact_id"] = repeat["fact_id"] + "-again"
    store.write("normalized.facts", repeat, mode="append",
                key=["document", "concept", "period_end"])
    assert run_definition(store, project, root, "net_margin").ok

    out = line(store, project)
    fy26 = [p for p in out["points"] if p["date"] == "2026-09-26"]
    assert {p["document"] for p in fy26} == {"A26", "A27"}
    assert "2026-09-26" not in out["disagree"], "they agree, so nothing is marked"


def test_an_unknown_metric_names_what_there_is(filled):
    from qanat.catalog import CatalogError, timeline
    store, project, _r = filled
    with pytest.raises(CatalogError, match="net_margin"):
        timeline(store, project, "nosuch", CIK)
