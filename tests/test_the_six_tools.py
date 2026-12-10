"""The six capabilities that lived only behind the pages, as tools.

**These are the tools the pages held**: a metric's timeline, a trace of one
value, how far a company's filings have got, what is left to do, what a removal
would take, and the removal. Each one is called the way an agent calls it --
through the dispatcher, with a JSON-RPC message, not by importing the service
function -- because the thing being tested is the door, and the service
functions have their own tests under `test_starter_metric.py` and
`test_scoped_pass.py`.

The corpus here is two filings disagreeing about one fiscal year: a 10-K and the
10-K/A that restates it. Apple restates its net margin rarely enough that real
filings cannot show that case, which is the same reason `test_starter_metric.py`
invents its facts.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest

from qanat import mcp
from qanat.project import load
from qanat.runner import run_definition
from qanat.scaffold import write_project
from qanat.store import Store

CIK = "0000320193"
KEYS = '{"ticker": "AAPL", "company_name": "Apple Inc.", "cik": "0000320193"}'

#: A 10-K and the amendment restating the year it reported: 110/400 where the
#: original said 100/400, so FY2025 is 0.25 and then 0.275.
FILINGS = [
    ("A25", "2025-10-31", "2024-09-29", "2025-09-27", 100.0, 400.0),
    ("A25A", "2026-11-20", "2024-09-29", "2025-09-27", 110.0, 400.0),
]

DOCUMENTS = pd.DataFrame({
    "id": ["A25", "A25A"],
    "entity": [CIK] * 2,
    "doc_type": ["10-K", "10-K/A"],
    "published_at": pd.to_datetime(["2025-10-31", "2026-11-20"]),
    "period_end": pd.to_datetime(["2025-09-27", "2025-09-27"]),
    "source_keys": [KEYS] * 2,
    "body_path": [None, None],
})

#: Sections for the amendment only, so the 10-K still owes them -- and the
#: 10-K/A has no Item vocabulary at all, so it owes nothing and is **n/a rather
#: than pending**, which is the other half of what `list_pending_work` answers.
SPANS = pd.DataFrame({
    "document": ["A25A"], "section": ["Item 1"], "char_start": [0],
    "char_end": [500], "n_chars": [500], "rule": ["ordered"],
    "text": ["Item 1. Business"], "as_of": pd.to_datetime(["2026-11-20"]),
})


def facts() -> pd.DataFrame:
    rows = []
    for doc, pub, start, end, ni, rev in FILINGS:
        for concept, value in (("us-gaap:NetIncomeLoss", ni),
                               ("us-gaap:Revenues", rev)):
            rows.append({
                "document": doc, "subject": CIK, "concept": concept,
                "dims": "{}", "period_start": pd.Timestamp(start),
                "period_end": pd.Timestamp(end), "is_instant": False,
                "value": value, "unit": "iso4217:USD", "decimals": "-6",
                "taxonomy": "us-gaap", "source": "sec",
                "fact_id": f"{doc}-{concept}-{end}", "as_of": pd.Timestamp(pub),
            })
    return pd.DataFrame(rows)


@pytest.fixture
def session(tmp_path: Path):
    """A real project with a restatement in it, opened as a tool call sees it."""
    write_project(tmp_path, "six")
    project, root = load(tmp_path)
    store = Store(project.store_url(root))
    store.write("raw.documents", DOCUMENTS.copy(), mode="replace")
    store.write("normalized.spans", SPANS.copy(), mode="replace")
    store.write("normalized.facts", facts(), mode="replace")
    assert run_definition(store, project, root, "net_margin").ok
    store.close()

    s = mcp.Session(str(tmp_path))
    try:
        yield s
    finally:
        s.close()


def call(s: mcp.Session, name: str, args: dict | None = None):
    """One tool call, through the dispatcher an stdio client talks to.

    The answer comes back as the JSON text the client would read, so a value
    that cannot be serialised fails here rather than on somebody's socket.
    """
    reply = mcp._dispatch(
        s, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": args or {}}},
        mcp.tools_for("authoring"))
    said = reply["result"]["content"][0]["text"]
    if reply["result"].get("isError"):
        raise AssertionError(f"{name} refused: {said}")
    return json.loads(said)


def refusal(s: mcp.Session, name: str, args: dict) -> str:
    reply = mcp._dispatch(
        s, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": name, "arguments": args}},
        mcp.tools_for("authoring"))
    assert reply["result"].get("isError"), f"{name} did not refuse"
    return reply["result"]["content"][0]["text"]


SIX = ("read_metric_timeline", "trace_metric_value", "list_filing_progress",
       "list_pending_work", "preview_filing_removal", "remove_filing")


def entry(name: str) -> dict:
    return next(t for t in mcp.TOOLS if t["name"] == name)


# ---- the surface ---------------------------------------------------------------
def test_each_of_the_six_is_a_tool_at_a_named_scope():
    offered = {t["name"] for t in mcp.tools_for(mcp.DEFAULT_SCOPE)}
    for name in SIX:
        assert name in offered, f"{name} is not offered at the default scope"
    for name in SIX[:4]:
        assert entry(name)["scope"] == "data", "a read of what is held is `data`"
    for name in ("preview_filing_removal", "remove_filing"):
        assert entry(name)["scope"] == "full", \
            "taking a filing out is the scope that put it in"


def test_the_destructive_one_says_so_and_the_preview_is_a_call_of_its_own():
    """**The dry-run door exists beside the removal, not inside it.** A flag on
    the removal would mean asking what a removal costs is asking for a removal.
    """
    removal, preview = entry("remove_filing"), entry("preview_filing_removal")

    said = removal["description"].lower()
    assert "destructive" in said and "irreversible" in said
    assert removal["writes"] is True

    assert preview["writes"] is False, "the preview is not a write"
    assert "removes nothing" in preview["description"].lower()
    # Callable on its own: nothing in its schema asks for the removal, and it
    # sits at a scope the removal does not raise.
    assert set(preview["inputSchema"]["properties"]) == {"accession"}
    assert preview["scope"] == removal["scope"]


def test_every_one_of_the_six_names_the_project_it_acted_on(session):
    """An agent holding two projects cannot mix them up."""
    for name, args in (
        ("read_metric_timeline", {"metric": "net_margin", "filer": "AAPL"}),
        ("trace_metric_value", {"metric": "net_margin", "filer": "AAPL",
                                "as_of": "2026-01-01"}),
        ("list_filing_progress", {"filer": "AAPL"}),
        ("list_pending_work", {}),
        ("preview_filing_removal", {"accession": "A25A"}),
        ("remove_filing", {"accession": "A25A"}),
    ):
        assert call(session, name, args)["project"] == "six", name


def test_each_of_the_six_says_what_it_needs_when_called_with_nothing(session):
    for name in ("read_metric_timeline", "trace_metric_value",
                 "list_filing_progress", "preview_filing_removal",
                 "remove_filing"):
        said = refusal(session, name, {})
        assert "is required" in said, f"{name}: {said}"
    # `list_pending_work` asks the whole project, so it needs nothing.
    assert call(session, "list_pending_work", {})["counts"]


# ---- the timeline: the picture, said -------------------------------------------
def test_the_timeline_tool_returns_a_row_per_filing_per_date(session):
    out = call(session, "read_metric_timeline",
               {"metric": "net_margin", "filer": "AAPL"})

    assert len(out["points"]) == 2, "one filing's answer replaced the other's"
    for p in out["points"]:
        assert p["document"] and p["known"], "a row that cannot name its filing"
    assert {f["document"] for f in out["filings"]} == {"A25", "A25A"}
    assert [f["form"] for f in out["filings"]] == ["10-K", "10-K/A"]


def test_the_timeline_tool_names_the_date_two_filings_disagree_about(session):
    """**A2, and the one thing the chart was for.** Without a picture, the
    disagreement has to be findable: the date named, and both values on rows
    that each name their filing and the day it became public.
    """
    out = call(session, "read_metric_timeline",
               {"metric": "net_margin", "filer": "AAPL"})

    assert [d["date"] for d in out["disagreements"]] == ["2025-09-27"]
    one = out["disagreements"][0]
    assert {(v["document"], v["known"], round(v["value"], 4))
            for v in one["values"]} == {("A25", "2025-10-31", 0.25),
                                        ("A25A", "2026-11-20", 0.275)}
    assert [v["form"] for v in one["values"]] == ["10-K", "10-K/A"]
    # And the sentence an agent repeats, with both filings and both numbers in it.
    for part in ("2025-09-27", "A25", "A25A", "0.25", "0.275"):
        assert part in one["says"], one["says"]


def test_a_date_only_one_filing_speaks_about_is_not_a_disagreement(session):
    """Most restatements change nothing, and a year only one filing reports is
    not a disagreement at all. Marking either would make the list useless."""
    out = call(session, "read_metric_timeline",
               {"metric": "net_margin", "filer": "AAPL"})
    dates = {p["date"] for p in out["points"]}
    assert dates == {"2025-09-27"}
    assert len(out["disagreements"]) == len(out["disagree"]) == 1


def test_an_unknown_metric_names_the_ones_this_project_has(session):
    said = refusal(session, "read_metric_timeline",
                   {"metric": "nosuch", "filer": "AAPL"})
    assert "net_margin" in said


# ---- the trace ------------------------------------------------------------------
def test_the_trace_tool_names_the_filing_the_row_came_from(session):
    early = call(session, "trace_metric_value",
                 {"metric": "net_margin", "filer": "AAPL", "as_of": "2026-01-01"})
    assert round(early["value"], 4) == 0.25
    assert early["filing"]["document"] == "A25" and early["filing"]["form"] == "10-K"
    assert early["date"] == "2025-09-27" and early["known"] == "2025-10-31"
    assert early["facts"]["document"] == "A25", "the facts of some other filing"
    assert early["computed_from"], "the tables the metric is computed from"

    late = call(session, "trace_metric_value",
                {"metric": "net_margin", "filer": "AAPL", "as_of": "2026-12-01"})
    assert round(late["value"], 4) == 0.275
    assert late["filing"]["document"] == "A25A"
    assert late["filing"]["form"] == "10-K/A"


def test_a_pinned_trace_is_still_a_read_as_of_a_date(session):
    from qanat.metrics import transform_id

    digest = (session.store.definition_version(transform_id("net_margin")) or {})["version"]
    out = call(session, "trace_metric_value",
               {"metric": "net_margin", "filer": "AAPL", "as_of": "2026-01-01",
                "version": digest})
    assert out["version"] == digest
    assert out["filing"]["document"] == "A25", "a pin does not lift the known bound"


# ---- how far the filings got, and what is left ---------------------------------
def test_the_progress_tool_says_which_metrics_each_filing_reached(session):
    out = call(session, "list_filing_progress", {"filer": "AAPL"})

    assert out["filer"]["cik"] == CIK
    assert out["metrics"] == ["net_margin"]
    rows = {r["document"]: r for r in out["filings"]}
    assert set(rows) == {"A25", "A25A"}
    for doc in ("A25", "A25A"):
        assert rows[doc]["metrics"] == ["net_margin"], "a filing that wrote a row"
        assert rows[doc]["facts"] == 2, "net income and revenue, for one year"
    assert rows["A25"]["sections"] == 0 and rows["A25A"]["sections"] == 1


def test_the_pending_tool_says_what_is_left_to_do(session):
    out = call(session, "list_pending_work", {})

    owed = {r["document"]: r for r in out["filings"]}
    assert "A25" in owed, "the 10-K has no sections and owes them"
    assert owed["A25"]["sections"] is True
    assert owed["A25"]["facts"] is False, "its facts are parsed"
    assert owed["A25"]["metrics"] == [], "it reached the metric"
    assert out["counts"]["sections"] == 1 and out["counts"]["facts"] == 0


def test_a_form_with_no_section_vocabulary_is_not_pending_sections(session):
    """**n/a, said as a missing key.** A 10-K/A has no Items to find, so
    counting it as work would mean the list never goes quiet."""
    out = call(session, "list_pending_work", {})
    owed = {r["document"]: r for r in out["filings"]}
    assert "A25A" not in owed, "the amendment owes nothing"

    marks = {r["document"]: r for r in
             call(session, "list_filing_progress", {"filer": "AAPL"})["filings"]}
    assert marks["A25A"]["form"] == "10-K/A"


def test_the_pending_tool_narrows_to_one_company_by_ticker(session):
    out = call(session, "list_pending_work", {"filer": "AAPL"})
    assert [r["document"] for r in out["filings"]] == ["A25"]
    assert all(r["filer"] == CIK for r in out["filings"])


# ---- the removal pair ------------------------------------------------------------
def held(store: Store, project) -> dict[str, int]:
    """Every row the removal could reach, counted per table."""
    return {ref: int(store.count_where(ref, "1=1"))
            for ref in ("raw.documents", "normalized.facts", "normalized.spans",
                        "metrics.net_margin")
            if store.exists(ref)}


def test_a_removal_preview_reports_a_count_and_removes_nothing(session):
    """**The property, not the number.** Counted across every table a removal
    touches, before and after: a preview that took one row would be a removal
    with a reassuring name.
    """
    before = held(session.store, session.project)
    out = call(session, "preview_filing_removal", {"accession": "A25A"})

    assert out["removed"] is False
    assert out["rows"] > 0 and out["goes"], "a preview with no count is no preview"
    assert out["filing"]["form"] == "10-K/A"
    assert "no longer return what it returned before" in out["cost"]
    assert held(session.store, session.project) == before, \
        "the preview removed rows"

    # And again: a second preview is the same answer and still removes nothing.
    again = call(session, "preview_filing_removal", {"accession": "A25A"})
    assert again["rows"] == out["rows"]
    assert held(session.store, session.project) == before


def test_a_removal_takes_exactly_what_the_preview_named(session):
    plan = call(session, "preview_filing_removal", {"accession": "A25A"})
    before = held(session.store, session.project)

    out = call(session, "remove_filing", {"accession": "A25A"})
    assert out["removed"] is True and out["rows"] == plan["rows"]
    assert out["execution"] and out["job"]

    after = held(session.store, session.project)
    assert sum(before.values()) - sum(after.values()) == plan["rows"]
    # The restatement's row is gone and the original's is untouched: a metric
    # row names its filing, so removing one filing does not take the other's.
    assert after["metrics.net_margin"] == before["metrics.net_margin"] - 1
    left = call(session, "read_metric_timeline",
                {"metric": "net_margin", "filer": "AAPL"})
    assert [p["document"] for p in left["points"]] == ["A25"]
    assert left["disagreements"] == [], "the disagreement went with the filing"


def test_a_removal_of_a_filing_this_project_does_not_hold_is_refused(session):
    for name in ("preview_filing_removal", "remove_filing"):
        said = refusal(session, name, {"accession": "0000-nope"})
        assert "0000-nope" in said and "holds no filing" in said


# ---- the refusal, through the tools ---------------------------------------------
def thin(store: Store) -> None:
    """Rewrite the metric table as one written before the source columns existed:
    `subject · date · value`, and no way to say which filing said any of it."""
    got = store.read("metrics.net_margin")[["subject", "date", "value"]].copy()
    # Deduped here, not by the store: a keyed write now refuses two rows one key
    # cannot tell apart. See `test_two_rows_with_one_key_are_refused.py`.
    got = got.drop_duplicates(subset=["subject", "date"], keep="last")
    store.write("metrics.net_margin", got, mode="replace")


def test_the_timeline_tool_refuses_a_table_that_cannot_name_its_filing(session):
    """**The shared refusal, through the door.** It arrives as a tool error with
    the reason on it, not as a traceback and not as an empty list of points."""
    thin(session.store)
    said = refusal(session, "read_metric_timeline",
                   {"metric": "net_margin", "filer": "AAPL"})

    assert "cannot name the filing" in said
    assert "metrics.net_margin" in said, "the refusal names the table"
    assert "missing document, known" in said, "and the columns"
    assert "CAST(as_of AS DATE) AS known" in said, "and what rebuilds it"
    assert not said.startswith(("CatalogError", "Traceback"))


def test_the_trace_tool_carries_the_same_refusal(session):
    """A trace reads what a screen reads, so it refuses what a screen refuses --
    and the sentence is the same one, because a caller who fixed one read has
    fixed all of them."""
    thin(session.store)
    said = refusal(session, "trace_metric_value",
                   {"metric": "net_margin", "filer": "AAPL", "as_of": "2026-01-01"})

    assert "cannot name the filing" in said
    assert "missing document, known" in said


def test_the_refusal_names_only_the_column_that_is_missing(session):
    """A table holding `document` and not `known` is told about `known`."""
    got = session.store.read("metrics.net_margin")[
        ["subject", "date", "value", "document"]].copy()
    got = got.drop_duplicates(subset=["subject", "date"], keep="last")
    session.store.write("metrics.net_margin", got, mode="replace")
    said = refusal(session, "read_metric_timeline",
                   {"metric": "net_margin", "filer": "AAPL"})

    assert "missing known" in said and "missing document" not in said
