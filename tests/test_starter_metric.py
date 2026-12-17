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
#: A second filer, for the case where one company's filing is public on the day
#: screened and another's is not.
OTHER = "0000789019"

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


def facts(filings: list[tuple] | None = None) -> pd.DataFrame:
    rows = []
    for doc, pub, start, end, ni, rev in (filings or [*FILINGS, QUARTER]):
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


# ---- what was known then (T-02) ----------------------------------------------
#: **An amendment, which is the case a screen itself can show.** `A26` restates
#: FY2025 *and* reports FY2026, so the day it becomes public the newest year a
#: screen can see is FY2026 and the restatement is already history. A 10-K/A
#: restates one year and reports no newer one, so the same screen, on two dates,
#: returns two different numbers for the same fiscal year -- which is the whole
#: of A3.
AMENDMENT = [
    ("A25", "2025-10-31", "2024-09-29", "2025-09-27", 100.0, 400.0),   # FY2025
    ("A25A", "2026-11-20", "2024-09-29", "2025-09-27", 110.0, 400.0),  # RESTATED
]

AMENDED_DOCUMENTS = pd.DataFrame({
    "id": ["A25", "A25A"],
    "entity": [CIK] * 2,
    "doc_type": ["10-K", "10-K/A"],
    "published_at": pd.to_datetime(["2025-10-31", "2026-11-20"]),
    "period_end": pd.to_datetime(["2025-09-27", "2025-09-27"]),
    "source_keys": ['{"ticker": "AAPL", "cik": "0000320193"}'] * 2,
})


def a_project(root: Path):
    """A scaffolded project with a store, nothing written."""
    write_project(root, root.name)
    project, got = load(root)
    return Store(project.store_url(got)), project, got


@pytest.fixture
def amended(tmp_path: Path):
    store, project, root = a_project(tmp_path / "amended")
    store.write("raw.documents", AMENDED_DOCUMENTS.copy(), mode="replace")
    store.write("normalized.facts", facts(AMENDMENT), mode="replace")
    assert run_definition(store, project, root, "net_margin").ok
    try:
        yield store, project, root
    finally:
        store.close()


def test_a_screen_as_of_a_past_date_answers_from_the_filing_public_then(amended):
    """**A3.** FY2025 was 0.25 until the amendment restating it was filed on
    2026-11-20. A screen at 2026-01-01 must still say 0.25 -- the restatement
    had not been published, and reading it would be reading the future."""
    store, project, _r = amended
    assert screened(store, project, "2026-01-01") == [0.25], \
        "a screen returned a figure published in November 2026"
    assert screened(store, project, "2026-11-19") == [0.25]
    assert screened(store, project, "2026-12-01") == [0.275], \
        "the restatement is public now and is what a reader is given"


def test_neither_answer_depends_on_the_order_the_passes_ran(tmp_path):
    """**Newest write is not newest knowledge.** Run the metric over the
    amendment's facts first and the older filing's second, which is the order a
    backfill arrives in, and both answers are unchanged -- the tie inside a date
    breaks on `known`, not on which pass happened to run last."""
    store, project, root = a_project(tmp_path / "backwards")
    try:
        store.write("raw.documents", AMENDED_DOCUMENTS.copy(), mode="replace")
        store.write("normalized.facts", facts([AMENDMENT[1]]), mode="replace")
        assert run_definition(store, project, root, "net_margin").ok
        store.write("normalized.facts", facts([AMENDMENT[0]]), mode="append",
                    key=["document", "concept", "period_end"])
        assert run_definition(store, project, root, "net_margin").ok

        assert screened(store, project, "2026-01-01") == [0.25]
        assert screened(store, project, "2026-12-01") == [0.275]
        # And again, with nothing new to write.
        assert run_definition(store, project, root, "net_margin").ok
        assert screened(store, project, "2026-01-01") == [0.25]
        assert screened(store, project, "2026-12-01") == [0.275]
    finally:
        store.close()


def traced(store, project, as_of: str, version: str | None = None):
    from qanat.catalog import trace_value
    return trace_value(store, project, "net_margin", CIK, as_of, version)


def test_a_trace_names_the_filing_its_own_row_came_from(amended):
    """`trace_value` used to take *the last filing at or before the date*. The
    row names the filing it came from, so the answer is read."""
    store, project, _r = amended
    early = traced(store, project, "2026-01-01")
    assert round(early["value"], 4) == 0.25
    assert early["filing"]["document"] == "A25"
    assert early["filing"]["form"] == "10-K"
    assert early["date"] == "2025-09-27" and early["known"] == "2025-10-31"
    assert early["facts"]["document"] == "A25", "the facts of some other filing"

    late = traced(store, project, "2026-12-01")
    assert round(late["value"], 4) == 0.275
    assert late["filing"]["document"] == "A25A"
    assert late["filing"]["form"] == "10-K/A"
    assert late["known"] == "2026-11-20"


def test_the_traced_filing_is_not_the_nearest_one(filled):
    """**The guess being replaced, caught in the act.** On 2026-06-01 the last
    filing at or before the date is the 10-Q filed 2026-05-01, which reports no
    full year and contributed no row. The value a screen sees there came from
    `A25`, and that is what a trace must name."""
    store, project, _r = filled
    got = traced(store, project, "2026-06-01")

    assert round(got["value"], 4) == 0.25
    assert got["filing"]["document"] == "A25", "the nearest filing, not the row's"
    assert got["filing"]["form"] == "10-K"


def test_a_trace_with_no_value_names_no_filing(filled):
    """Before anything was public there is no number, so there is no filing
    under it. Showing one would be the guess again, with nothing to guess at."""
    store, project, _r = filled
    got = traced(store, project, "2025-10-01")

    assert got["value"] is None and got["filing"] is None
    assert got["facts"]["facts"] == []


def test_a_screen_before_any_filing_says_the_subject_was_not_evaluated(tmp_path):
    """**A subject the metric says nothing about yet is not evaluated** -- not a
    fail, and not a number. One filer's 10-K is public on the day screened and
    the other's is a year away, so the two verdicts sit side by side.

    (A date before the *whole* corpus begins is refused outright by
    `_check_window`, which is why this needs a second filer to screen inside the
    window the corpus covers.)"""
    store, project, root = a_project(tmp_path / "pair")
    try:
        store.write("raw.documents", pd.DataFrame({
            "id": ["A25", "M26"],
            "entity": [CIK, OTHER],
            "doc_type": ["10-K", "10-K"],
            "published_at": pd.to_datetime(["2025-10-31", "2026-11-03"]),
            "period_end": pd.to_datetime(["2025-09-27", "2026-06-30"]),
            "source_keys": ['{"ticker": "AAPL", "cik": "0000320193"}',
                            '{"ticker": "MSFT", "cik": "0000789019"}'],
        }), mode="replace")
        mine = facts([AMENDMENT[0]])
        theirs = facts([("M26", "2026-11-03", "2025-07-01", "2026-06-30", 50.0, 200.0)])
        theirs["subject"] = OTHER
        store.write("normalized.facts", pd.concat([mine, theirs], ignore_index=True),
                    mode="replace")
        assert run_definition(store, project, root, "net_margin").ok

        from qanat.screen import run
        out = run(store, project,
                  clauses=[{"metric": "net_margin", "op": ">", "value": 0}],
                  as_of="2026-01-01", companies=[CIK, OTHER])
        rows_ = {r["subject"]: r for r in out["rows"]}

        assert rows_[CIK]["evaluated"] is True and rows_[CIK]["passed"] is True
        assert round(rows_[CIK]["values"]["net_margin"], 4) == 0.25
        later = rows_[OTHER]
        assert later["evaluated"] is False, "a filing from November 2026 was read"
        assert later["passed"] is None and later["values"]["net_margin"] is None
        assert out["counts"][0]["subjects"] == 2
        assert out["counts"][0]["evaluated"] == 1
        assert out["counts"][0]["dropped"] == 1
        assert out["counts"][0]["passed"] == 1
    finally:
        store.close()


def test_no_screened_read_returns_a_row_known_after_the_as_of_date(filled):
    """**The leak battery, swept.** Every day across the corpus, for every row
    a screened read hands back: the day it became public is on or before the
    day being screened, and so is the day it is about."""
    store, project, _r = filled
    from qanat.screen import metric_rows

    seen = 0
    for day in pd.date_range("2025-01-01", "2027-06-01", freq="11D"):
        as_of = str(day)[:10]
        for _, r in metric_rows(store, project, "net_margin", as_of).iterrows():
            assert r["known"] <= as_of, f"look-ahead at {as_of}: {dict(r)}"
            assert r["date"] <= as_of, f"a year that had not closed at {as_of}"
            seen += 1
    assert seen > 50, "the sweep returned almost nothing and proved almost nothing"


def test_a_pinned_version_and_a_date_give_the_same_answer_twice(amended):
    """**The two axes compose.** `version` names the formula that answered and
    `as_of` names the day; pinning both is reproducible, and pinning a version
    does not lift the `known` bound -- a pinned read is still a read as of a
    date."""
    store, project, root = amended
    from qanat.metrics import transform_id

    digest = (store.definition_version(transform_id("net_margin")) or {})["version"]
    assert digest

    def pinned(as_of: str):
        from qanat.screen import metric_values
        got = metric_values(store, project, "net_margin", as_of, digest)
        return [round(float(v), 4) for v in got["value"]]

    assert pinned("2026-01-01") == [0.25]
    assert pinned("2026-01-01") == [0.25], "the same pin and date answered twice"
    assert pinned("2026-12-01") == [0.275]
    # A later pass over the same formula writes the same rows, and the pinned
    # answer does not move.
    assert run_definition(store, project, root, "net_margin").ok
    assert pinned("2026-01-01") == [0.25] and pinned("2026-12-01") == [0.275]
    assert pinned("2025-10-01") == [], "a pin must not see past the known bound"
    assert traced(store, project, "2026-01-01", digest)["filing"]["document"] == "A25"


def test_a_pin_nobody_recorded_answers_nothing_rather_than_guessing(amended):
    store, project, _r = amended
    from qanat.screen import metric_values

    got = metric_values(store, project, "net_margin", "2026-12-01", "nosuchdigest")
    assert got.empty


# ---- a table that cannot name its filing is refused, not narrowed (A6) -------
#: A metric table written the way one was before the source columns existed:
#: `subject · date · value` and no way to say which filing any of it came from.
#: Measured on a real project, every one of its six metric tables held exactly
#: this and nothing else.
def thin(store, keep: tuple[str, ...] = ("subject", "date", "value")) -> None:
    """Rewrite `metrics.net_margin` holding only `keep`. **Replaces it whole**,
    so the columns are gone from the table rather than left null."""
    got = store.read("metrics.net_margin")[list(keep)].copy()
    # The old writer deduped on the key, so a table from before the source columns
    # held one row per subject+date. Replicated here rather than asked of the store,
    # which now REFUSES a key that cannot tell two of the incoming rows apart
    # (`issues/two-filings-on-one-day-collide-on-a-subject-date-key.md`). A key on a
    # replace never meant anything anyway -- `write`'s own docstring says it applies
    # to an append.
    got = got.drop_duplicates(subset=["subject", "date"], keep="last")
    store.write("metrics.net_margin", got, mode="replace")


def test_a_screen_refuses_a_table_that_cannot_name_its_filing(filled):
    """**The defect this exists to close.** The read used to drop the `known`
    bound when the column was absent, so a screen at 2025-10-01 answered 0.25
    from a 10-K filed on the 31st -- a number nobody could have known.
    """
    from qanat.screen import ScreenError, metric_values

    store, project, _r = filled
    thin(store)
    with pytest.raises(ScreenError) as e:
        metric_values(store, project, "net_margin", "2025-10-01")

    said = str(e.value)
    assert "metrics.net_margin" in said, "the refusal names the table"
    assert "missing document, known" in said, "the refusal names the columns"
    assert "CAST(as_of AS DATE) AS known" in said, "and what rebuilds it"
    assert "The old table has to go first" in said, "and the awkward half of it"
    assert "source unknown" not in said, "the ruling was refuse, with no label"


def test_the_refusal_names_only_the_column_that_is_missing(filled):
    """A table carrying `document` and not `known` is told about `known`. A
    refusal that listed both would send somebody looking for a column they
    already have."""
    from qanat.screen import ScreenError, metric_values

    store, project, _r = filled
    thin(store, ("subject", "date", "value", "document"))
    with pytest.raises(ScreenError) as e:
        metric_values(store, project, "net_margin", "2025-10-01")

    said = str(e.value)
    assert "missing known" in said
    assert "missing document" not in said
    assert "holds date, document, subject, value" in said


def test_a_screen_over_a_window_refuses_rather_than_answering_the_early_dates(filled):
    """One date refused is every date refused: a window must not come back
    short with the dates it could read."""
    from qanat.screen import ScreenError, parse_clauses, screen

    store, project, _r = filled
    thin(store)
    with pytest.raises(ScreenError, match="cannot name the filing"):
        screen(store, project,
               parse_clauses([{"metric": "net_margin", "op": "lt", "value": 1}]),
               frm="2025-11-01", to="2026-11-01", every="1y")


def test_the_timeline_refuses_rather_than_drawing_blank_filings(filled):
    """The chart is *which filing said what*. Drawn from rows that name none,
    every point is blank and a reader reads the blanks as one filing."""
    from qanat.catalog import CatalogError, timeline

    store, project, _r = filled
    thin(store)
    with pytest.raises(CatalogError, match="cannot name the filing"):
        timeline(store, project, "net_margin", CIK)


def test_a_trace_refuses_from_a_table_that_names_no_filing(filled):
    """`trace_value` reads `metric_rows`, so it cannot show a number a screen
    would not -- including when the answer is a refusal."""
    from qanat.catalog import trace_value
    from qanat.screen import ScreenError

    store, project, _r = filled
    thin(store)
    with pytest.raises(ScreenError, match="cannot name the filing"):
        trace_value(store, project, "net_margin", CIK, "2026-01-01")


def test_a_pinned_read_is_refused_too(filled):
    """A pin names which formula answered, not which filing. It cannot stand in
    for a column that is not there."""
    from qanat.screen import ScreenError, metric_rows

    store, project, _r = filled
    thin(store)
    with pytest.raises(ScreenError, match="cannot name the filing"):
        metric_rows(store, project, "net_margin", "2026-01-01", version="whatever")


def test_a_table_holding_both_columns_is_read_as_before(filled):
    """**The other half of the ruling.** A proper table is untouched by any of
    this: the screen, the timeline and the trace all still answer."""
    from qanat.catalog import timeline, trace_value
    from qanat.screen import metric_values

    store, project, _r = filled
    got = metric_values(store, project, "net_margin", "2026-01-01")
    assert round(float(got.iloc[0]["value"]), 4) == 0.25

    assert len(timeline(store, project, "net_margin", CIK)["points"]) == 4
    traced = trace_value(store, project, "net_margin", CIK, "2026-01-01")
    assert traced["filing"]["document"] == "A25"


def test_rebuilding_the_table_makes_it_readable_again(filled):
    """The cost of refusing, measured rather than argued.

    **And the remedy is the one the refusal gives, including the awkward half.**
    The old table has to go before the pass runs: a keyed transform writes
    `append`, and an append cannot add a column a table does not have.

    That used to be **silent** -- the pass reported `ok`, the two new columns were
    dropped on the way in, and the read stayed refused with nothing saying the
    rebuild had not taken
    (`internal issue: an-append-writes-a-new-column-into-a-void.md`). The pass now
    fails and names the columns, which is what tells somebody to drop the table.
    """
    from qanat.screen import ScreenError, metric_values

    store, project, root = filled
    thin(store)
    with pytest.raises(ScreenError):
        metric_values(store, project, "net_margin", "2026-01-01")

    # A pass over the table as it stands cannot widen it, and says so.
    refused = run_definition(store, project, root, "net_margin")
    assert not refused.ok
    assert "document" in (refused.error or "") and "known" in (refused.error or "")
    with pytest.raises(ScreenError, match="cannot name the filing"):
        metric_values(store, project, "net_margin", "2026-01-01")

    # Dropped first, the same pass rebuilds it whole and the read answers again.
    store.drop("metrics.net_margin")
    assert run_definition(store, project, root, "net_margin").ok
    again = metric_values(store, project, "net_margin", "2026-01-01")
    assert round(float(again.iloc[0]["value"]), 4) == 0.25
