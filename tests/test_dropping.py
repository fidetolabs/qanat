"""The door a rebuild needs: dropping one declared table, by name.

**This exists because an error message named a remedy the product did not
offer.** `sql_append` refuses a pass whose columns do not match the table it
would append to, and says the table has to be rebuilt -- and until `drop_table`
there was no subcommand and no tool that dropped one named table. `Store.drop`
was reachable only through `plan`'s `prune` flag, which is for orphans nothing
produces, so the one table a live transform writes was exactly what prune would
not touch. See `internal issue: a-rebuild-of-one-metric-table-has-no-door.md`.

So the test that matters here is the whole sequence, not the verb: the append
refuses, the table is dropped, the definition runs again, and the column the
transform started selecting is in the table. Every other test is one of the
refusals that keep the verb from being a way to lose data by accident.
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

DOCUMENTS = pd.DataFrame({
    "id": ["A25"],
    "entity": [CIK],
    "doc_type": ["10-K"],
    "published_at": pd.to_datetime(["2025-10-31"]),
    "period_end": pd.to_datetime(["2025-09-27"]),
    "source_keys": [KEYS],
    "body_path": [None],
})


def facts() -> pd.DataFrame:
    rows = []
    for concept, value in (("us-gaap:NetIncomeLoss", 100.0),
                           ("us-gaap:Revenues", 400.0)):
        rows.append({
            "document": "A25", "subject": CIK, "concept": concept,
            "dims": "{}", "period_start": pd.Timestamp("2024-09-29"),
            "period_end": pd.Timestamp("2025-09-27"), "is_instant": False,
            "value": value, "unit": "iso4217:USD", "decimals": "-6",
            "taxonomy": "us-gaap", "source": "sec",
            "fact_id": f"A25-{concept}", "as_of": pd.Timestamp("2025-10-31"),
        })
    return pd.DataFrame(rows)


@pytest.fixture
def session(tmp_path: Path):
    """A scaffolded project whose starter metric has already been written."""
    write_project(tmp_path, "dropper")
    project, root = load(tmp_path)
    store = Store(project.store_url(root))
    store.write("raw.documents", DOCUMENTS.copy(), mode="replace")
    store.write("normalized.facts", facts(), mode="replace")
    assert run_definition(store, project, root, "net_margin").ok
    store.close()

    s = mcp.Session(str(tmp_path))
    try:
        yield s
    finally:
        s.close()


def call(s: mcp.Session, name: str, args: dict | None = None):
    """One tool call through the dispatcher an stdio client talks to."""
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


def entry(name: str) -> dict:
    return next(t for t in mcp.TOOLS if t["name"] == name)


def rows_of(s: mcp.Session, ref: str) -> int:
    info = s.store.table_info(ref)
    return info.rows if info else 0


# ---- the surface ---------------------------------------------------------------
def test_dropping_a_table_is_offered_at_the_scope_that_runs_the_pass():
    """**The remedy has to be reachable from where the refusal is read.**

    The append refuses inside a pass, and a pass is `run_project` at `full`. A
    `drop_table` a rung higher would leave the asymmetry the issue was filed
    for: an error message naming a tool its reader cannot see.
    """
    assert entry("drop_table")["scope"] == entry("run_project")["scope"] == "full"
    assert "drop_table" in {t["name"] for t in mcp.tools_for(mcp.DEFAULT_SCOPE)}
    assert entry("drop_table")["writes"] is True
    said = entry("drop_table")["description"].lower()
    assert "destructive" in said and "confirm" in said


def test_the_append_refusal_names_the_tool_that_drops_the_table(session):
    """The sentence a person reads has to name the verb that unblocks them."""
    with pytest.raises(ValueError) as exc:
        session.store.sql_append(
            "metrics.net_margin",
            "SELECT subject, date, value, document, known, 1 AS extra "
            "FROM metrics__net_margin",
            ["subject", "date", "document"])
    assert "drop_table" in str(exc.value)
    assert "rebuilt" in str(exc.value)


# ---- show, then act ------------------------------------------------------------
def test_without_confirm_it_drops_nothing_and_says_what_would_go(session):
    before = rows_of(session, "metrics.net_margin")
    assert before

    out = call(session, "drop_table", {"table": "metrics.net_margin"})

    assert out["dropped"] is False
    assert out["project"] == "dropper"
    assert out["rows"] == before
    assert "value" in out["columns"] and "document" in out["columns"]
    assert out["writers"] == ["net_margin"]
    assert "net_margin" in out["rebuild"]
    assert out["cost"], "a drop with no stated cost is a quiet replacement"
    assert rows_of(session, "metrics.net_margin") == before, "it dropped it anyway"


def test_with_confirm_the_table_goes_and_the_definition_rebuilds_it(session):
    before = rows_of(session, "metrics.net_margin")

    went = call(session, "drop_table",
                {"table": "metrics.net_margin", "confirm": True})
    assert went["dropped"] is True
    assert went["rows"] == before
    assert not session.store.exists("metrics.net_margin")
    assert went["job"] and went["execution"], "a drop that is not in the run log"

    # The honest sequence's second half: the definition writes it again.
    back = call(session, "run_project", {"definition": "net_margin"})
    assert back["ok"], back
    assert rows_of(session, "metrics.net_margin") == before


def test_the_whole_sequence_the_append_refusal_asks_for(session):
    """Edit the transform to carry a new column, and get it carried.

    The refusal, the drop, the re-run, the column. This is the issue's own
    reproduction, answered end to end.
    """
    script = Path(session.root) / "transforms" / "metrics" / "net_margin.sql"
    script.write_text(script.read_text().replace(
        "CAST(ni.as_of AS DATE)       AS known",
        "CAST(ni.as_of AS DATE)       AS known,\n"
        "       ni.value                     AS net_income"))

    s = mcp.Session(str(session.path))
    try:
        failed = call(s, "run_project", {"definition": "net_margin"})
        assert not failed["ok"]
        assert "drop_table" in json.dumps(failed)

        call(s, "drop_table", {"table": "metrics.net_margin", "confirm": True})
        again = call(s, "run_project", {"definition": "net_margin"})
        assert again["ok"], again

        cols = {c for c, _ in s.store.table_info("metrics.net_margin").columns}
        assert "net_income" in cols, "the column the transform selects is not there"
        assert s.store.table_info("metrics.net_margin").rows
    finally:
        s.close()


# ---- what it refuses -----------------------------------------------------------
def test_it_needs_a_table(session):
    assert "is required" in refusal(session, "drop_table", {})


def test_it_refuses_a_table_this_project_does_not_declare(session):
    said = refusal(session, "drop_table", {"table": "metrics.nope"})
    assert "metrics.nope" in said
    assert "metrics.net_margin" in said, "a refusal that does not say what is there"


def test_it_refuses_a_corpus_table_and_names_the_door_for_those(session):
    """**The filings are not rebuildable by a run and the verb must not pretend.**

    A metric table is a function of the rows underneath it. The documents,
    their facts and their sections are the rows, and dropping them loses the
    corpus -- so this points at `remove_filing`, which takes one filing out
    with everything derived from it, and refuses.
    """
    for ref in ("raw.documents", "normalized.facts", "normalized.spans"):
        said = refusal(session, "drop_table", {"table": ref, "confirm": True})
        assert "remove_filing" in said, f"{ref}: {said}"
        assert session.store.exists(ref) or ref == "normalized.spans"


def test_a_table_the_store_does_not_hold_is_refused_rather_than_logged(session):
    """A second drop is a refusal, not a job that removed nothing.

    An execution row saying zero rows went is indistinguishable in the log from
    a drop of an empty table, so the absence is said here instead.
    """
    call(session, "drop_table", {"table": "metrics.net_margin", "confirm": True})

    said = refusal(session, "drop_table",
                   {"table": "metrics.net_margin", "confirm": True})
    assert "metrics.net_margin" in said
    assert "nothing to drop" in said.lower()
