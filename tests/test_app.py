"""The app door: pages and a JSON API over the same service layer as `/mcp`.

What these hold is the plan's A5 and the scope rule: every route answers what
the matching tool answers, a write is refused below the scope its tool needs,
and the app layer holds no SQL of its own.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from qanat.mcp_http import create_app
from qanat.store import Store

QANAT_YAML = """\
project: apptest
store: ./data/q.duckdb
stages:
  - {id: raw, kind: raw}
  - {id: normalized, kind: normalized}
  - {id: metrics, kind: metrics}
corpus: {documents: raw.documents, spans: normalized.spans, facts: normalized.facts}
time_columns:
  metrics.pe: date
  metrics.roe: date
"""

JOBS_YAML = """\
ingestion_job_definitions:
  - {id: documents, to: [raw.documents], connector: seed, key: [id],
     options: {path: ./seed/documents.csv}}
  - {id: prices, to: [raw.prices], connector: seed, key: [subject, as_of],
     options: {path: ./seed/prices.csv}}
transform_job_definitions:
  - {id: parse_facts, from: [raw.documents], to: [normalized.facts],
     script: transforms/parse_facts.sql}
  - {id: split_sections, from: [raw.documents], to: [normalized.spans],
     script: transforms/split_sections.sql}
  - {id: pe, from: [raw.prices], to: [metrics.pe], script: transforms/metrics/pe.sql,
     key: [subject, date, document]}
  - {id: roe, from: [normalized.facts], to: [metrics.roe],
     script: transforms/metrics/roe.sql, key: [subject, date, document]}
"""

CIK = "0000320193"


def build(root: Path) -> Path:
    """A project on disk with a corpus, two metrics and prices, already written."""
    (root / "qanat.yaml").write_text(QANAT_YAML)
    (root / "jobs.yaml").write_text(JOBS_YAML)
    (root / "transforms" / "metrics").mkdir(parents=True)
    for name in ("parse_facts", "split_sections"):
        (root / "transforms" / f"{name}.sql").write_text("SELECT * FROM raw__documents")
    (root / "transforms" / "metrics" / "pe.sql").write_text(
        "SELECT subject, as_of AS date, close AS value, "
        "'prices' AS document, as_of AS known FROM raw__prices")
    (root / "transforms" / "metrics" / "roe.sql").write_text(
        "SELECT document AS subject, as_of AS date, value FROM normalized__facts")
    (root / "data").mkdir()
    s = Store(str(root / "data" / "q.duckdb"))
    keys = json.dumps({"ticker": "AAPL", "company_name": "Apple Inc.", "cik": CIK})
    s.write("raw.documents", pd.DataFrame({
        "id": ["A25", "A24"], "entity": [CIK, CIK], "doc_type": ["10-K", "10-K"],
        "published_at": pd.to_datetime(["2025-11-01", "2024-11-01"]),
        "period_end": pd.to_datetime(["2025-09-27", "2024-09-28"]),
        "source_keys": [keys, keys]}), mode="replace")
    s.write("normalized.spans", pd.DataFrame({
        "document": ["A25", "A25", "A24"], "section": ["Item 1", "Item 7", "Item 1"],
        "char_start": [0, 500, 0], "char_end": [500, 900, 300],
        "n_chars": [500, 400, 300], "rule": ["ordered", "title", "ordered"],
        "text": ["Item 1. Business", "Item 7. MD&A", "Item 1. Business"],
        "as_of": pd.to_datetime(["2025-11-01", "2025-11-01", "2024-11-01"])}),
        mode="replace")
    s.write("normalized.facts", pd.DataFrame({
        "document": ["A25", "A24"], "concept": ["us-gaap:Revenues"] * 2,
        "dims": ["{}"] * 2,
        "period_start": pd.to_datetime(["2024-09-29", "2023-10-01"]),
        "period_end": pd.to_datetime(["2025-09-27", "2024-09-28"]),
        "is_instant": [False, False], "value": [391_035e6, 383_285e6],
        "unit": ["iso4217:USD"] * 2, "decimals": ["-6"] * 2,
        "as_of": pd.to_datetime(["2025-11-01", "2024-11-01"])}), mode="replace")
    s.write("raw.prices", pd.DataFrame({
        "subject": [CIK, CIK, "0000789019", "0000789019"],
        "as_of": pd.to_datetime(["2024-11-01", "2025-11-01"] * 2),
        "close": [10.0, 12.0, 40.0, 35.0]}), mode="replace")
    # A metric row names the filing it came from, so `What I hold` can say which
    # filings have reached it without guessing from nearby dates.
    metric_key = ["subject", "date", "document"]
    for ref, values in (("metrics.pe", [28.0, 31.0, 35.0, 33.0]),
                        ("metrics.roe", [1.5, 1.6, 0.35, 0.33])):
        s.write(ref, pd.DataFrame({
            "subject": [CIK, CIK, "0000789019", "0000789019"],
            "date": pd.to_datetime(["2024-11-01", "2025-11-01"] * 2),
            "value": values,
            "document": ["A24", "A25", "M24", "M25"],
            "known": pd.to_datetime(["2024-11-01", "2025-11-01"] * 2)}),
            mode="replace", key=metric_key)
    s.close()
    return root


def client(root: Path, scope: str = "authoring", token: str | None = None) -> TestClient:
    return TestClient(create_app(str(root), scope, token=token, doors=("mcp", "app")),
                      base_url="http://127.0.0.1")


@pytest.fixture
def app(tmp_path: Path) -> TestClient:
    c = client(build(tmp_path))
    yield c
    c.app.state.qanat_session.close()


def test_the_page_and_its_files_are_served(app):
    assert "<title>Qanat</title>" in app.get("/").text
    assert app.get("/static/app.js").status_code == 200
    assert app.get("/static/../api.py").status_code == 404


def test_health_says_what_this_scope_can_do(app):
    h = app.get("/api/health").json()
    assert h["project"] == "apptest" and h["scope"] == "authoring"
    assert h["can"]["save_filter"] and h["can"]["define_metric"]


def test_without_the_app_flag_there_are_no_pages(tmp_path):
    c = TestClient(create_app(str(build(tmp_path)), "authoring"),
                   base_url="http://127.0.0.1")
    try:
        assert c.get("/api/health").status_code == 404
    finally:
        c.app.state.qanat_session.close()


def test_a_write_below_its_tools_scope_is_refused(tmp_path):
    c = client(build(tmp_path), scope="research")
    try:
        assert c.get("/api/health").json()["can"]["save_filter"] is False
        r = c.put("/api/filters/x", json={"clauses": [{"metric": "pe", "op": "<", "value": 30}]})
        assert r.status_code == 403 and "--scope authoring" in r.json()["detail"]
        assert c.get("/api/filters").status_code == 200
        assert c.post("/api/screen", json={"clauses": [{"metric": "pe", "op": "<", "value": 30}],
                                           "as_of": "2025-12-01"}).status_code == 200
    finally:
        c.app.state.qanat_session.close()


def test_the_page_shell_passes_without_the_token_and_the_api_does_not(tmp_path):
    c = client(build(tmp_path), token="sekrit")
    try:
        assert c.get("/").status_code == 200
        assert c.get("/static/app.css").status_code == 200
        assert c.get("/api/health").status_code == 401
        ok = c.get("/api/health", headers={"Authorization": "Bearer sekrit"})
        assert ok.status_code == 200
    finally:
        c.app.state.qanat_session.close()


def test_the_find_route_takes_several_forms_comma_separated(app, monkeypatch):
    """The page posts one string; the service gets the list.

    Comma-separated because `companies` on this same endpoint already is, and a
    page posting two lists should not have two ways of writing one.
    """
    seen = {}

    def fake_find(store, project, companies, **kw):
        seen.update(companies=companies, **kw)
        return {"found": 0, "filings": [], "form": kw.get("form")}

    monkeypatch.setattr("qanat.filings.find", fake_find)

    assert app.get("/api/filings/find?companies=AAPL,MSFT&form=10-K,10-Q").status_code == 200
    assert seen["companies"] == ["AAPL", "MSFT"]
    assert seen["form"] == ["10-K", "10-Q"]

    app.get("/api/filings/find?companies=AAPL&form=10-K")
    assert seen["form"] == ["10-K"], "one form still works"

    app.get("/api/filings/find?companies=AAPL")
    assert seen["form"] is None, "nothing ticked is every form, not an empty filter"

    app.get("/api/filings/find?companies=AAPL&form=")
    assert seen["form"] is None, "an empty string is not a form"


def test_the_find_tool_and_the_find_route_take_the_same_forms():
    """Both doors over one service, so neither may be narrower than the other."""
    from qanat import mcp

    tool = next(x for x in mcp.TOOLS if x["name"] == "find_filings")
    form = tool["inputSchema"]["properties"]["form"]
    assert form["type"] == ["string", "array"]
    assert form["items"] == {"type": "string"}


# ------------------------------------------------- what is not transformed yet
def a_document(store, doc_id: str, form: str, filed: str) -> None:
    """One more filing in the corpus, with nothing downstream of it."""
    keys = json.dumps({"ticker": "AAPL", "company_name": "Apple Inc.", "cik": CIK})
    store.write("raw.documents", pd.DataFrame({
        "id": [doc_id], "entity": [CIK], "doc_type": [form],
        "published_at": pd.to_datetime([filed]),
        "period_end": pd.to_datetime([filed]),
        "source_keys": [keys]}), mode="append", key=["id"])


def test_nothing_is_pending_when_every_filing_has_been_transformed(app):
    from qanat.catalog import pending

    s = app.app.state.qanat_session
    out = pending(s.store, s.project)
    assert out["counts"] == {"facts": 0, "sections": 0, "filings": 0, "stale": 0}
    assert out["filings"] == []
    assert out["metrics"] == ["pe", "roe"]
    assert out["stale"] == [], "nothing has been overtaken by what it reads"


def test_a_freshly_ingested_filing_is_the_only_thing_pending(app):
    """The button's whole job: offer a pass for what arrived, not for the corpus."""
    from qanat.catalog import pending

    s = app.app.state.qanat_session
    a_document(s.store, "A26", "10-Q", "2026-08-01")

    out = pending(s.store, s.project)
    assert out["counts"]["filings"] == 1
    assert [r["document"] for r in out["filings"]] == ["A26"]
    row = out["filings"][0]
    assert row["facts"] is True and row["sections"] is True
    assert row["metrics"] == ["pe", "roe"]
    assert row["form"] == "10-Q" and row["ticker"] == "AAPL"
    # **`counts` has no per-filing metric total.** Whether a metric should run
    # again is a question about the run log, not a sum over filings -- summing it
    # is what let a backfilled filing be skipped.
    assert out["counts"] == {"facts": 1, "sections": 1, "filings": 1, "stale": 0}


def test_a_form_with_no_section_vocabulary_is_never_pending_sections(app):
    """n/a is not work to do, or the button never goes quiet.

    An 8-K has no sections to find, which is the honest answer rather than a
    confident wrong offset -- so it gets no `sections` key at all.
    """
    from qanat.catalog import pending

    s = app.app.state.qanat_session
    a_document(s.store, "A27", "8-K", "2026-09-01")

    row = next(r for r in pending(s.store, s.project)["filings"] if r["document"] == "A27")
    assert "sections" not in row, "n/a must not be reported as pending"
    assert row["facts"] is True, "an 8-K still has facts to parse"
    assert pending(s.store, s.project)["counts"]["sections"] == 0


def test_pending_and_the_holdings_page_cannot_disagree(app):
    """Both answer *has this filing got somewhere*, so one rule serves both."""
    from qanat.catalog import pending, progress

    s = app.app.state.qanat_session
    a_document(s.store, "A26", "10-Q", "2026-08-01")

    drawn = {r["document"]: r for r in progress(s.store, s.project, "AAPL")["filings"]}
    left = {r["document"]: r for r in pending(s.store, s.project)["filings"]}
    all_metrics = progress(s.store, s.project, "AAPL")["metrics"]

    for doc, row in drawn.items():
        p_row = left.get(doc, {})
        assert p_row.get("facts", False) is (row["facts"] == 0), doc
        if row["sections"] is None:
            assert "sections" not in p_row, f"{doc} is n/a on one side only"
        else:
            assert p_row.get("sections", False) is (row["sections"] == 0), doc
        reached = set(row["metrics"])
        assert set(p_row.get("metrics", [])) == set(all_metrics) - reached, doc


def test_pending_narrows_to_one_filer_by_ticker(app):
    from qanat.catalog import pending

    s = app.app.state.qanat_session
    a_document(s.store, "A26", "10-Q", "2026-08-01")

    one = pending(s.store, s.project, filer="AAPL")
    assert [r["document"] for r in one["filings"]] == ["A26"]
    assert one["counts"] == pending(s.store, s.project)["counts"]


def test_pending_says_which_corpus_line_is_missing(tmp_path):
    """A refusal naming the line to add, not an empty list that reads as done."""
    from qanat.catalog import CatalogError, pending
    from qanat.project import load

    root = build(tmp_path)
    (root / "qanat.yaml").write_text(
        (root / "qanat.yaml").read_text().replace(
            "corpus: {documents: raw.documents, spans: normalized.spans, "
            "facts: normalized.facts}", ""))
    project, _root = load(str(root))
    s = Store(str(root / "data" / "q.duckdb"))
    try:
        with pytest.raises(CatalogError) as exc:
            pending(s, project)
        assert "corpus: {documents:" in str(exc.value)
    finally:
        s.close()


def test_a_project_with_no_spans_table_says_so_rather_than_false(tmp_path):
    """The distinction `read_company` was fixed to make: not configured is not done."""
    from qanat.catalog import pending
    from qanat.project import load

    root = build(tmp_path)
    (root / "qanat.yaml").write_text(
        (root / "qanat.yaml").read_text().replace(" spans: normalized.spans,", ""))
    project, _root = load(str(root))
    s = Store(str(root / "data" / "q.duckdb"))
    try:
        out = pending(s, project)
        assert "corpus: {spans:" in out["sections_unavailable"]
        assert all("sections" not in r for r in out["filings"])
        assert out["counts"]["sections"] == 0
    finally:
        s.close()


def test_the_pending_route_answers_what_the_service_answers(app):
    from qanat.catalog import pending

    s = app.app.state.qanat_session
    a_document(s.store, "A26", "10-Q", "2026-08-01")

    r = app.get("/api/pending")
    assert r.status_code == 200, r.text
    assert r.json()["counts"] == pending(s.store, s.project)["counts"]
    one = app.get("/api/pending?filer=AAPL").json()
    assert [x["document"] for x in one["filings"]] == ["A26"]


def test_pending_reads_no_whole_table(app, monkeypatch):
    """The corpus is the big thing here. Counting it must not pull it."""
    from qanat import catalog

    issued: list[str] = []
    real = catalog.Store.query

    def spy(self, sql, params=None):
        issued.append(" ".join(str(sql).split()))
        return real(self, sql, params)

    monkeypatch.setattr(catalog.Store, "query", spy)
    s = app.app.state.qanat_session
    catalog.pending(s.store, s.project)

    for sql in issued:
        if "normalized__facts" in sql or "normalized__spans" in sql:
            assert "DISTINCT CAST(document" in sql, sql
        if "metrics__" in sql:
            # Which filings wrote rows, not the rows themselves.
            assert "DISTINCT CAST(document" in sql, sql


# ---------------------------------------------------- the transform controls
APP_JS = Path(__file__).resolve().parents[1] / "src" / "qanat" / "app" / "static" / "app.js"


def test_the_ingest_page_no_longer_offers_a_transform_button():
    """Two controls for one action, and this was the worse place for it.

    Find & ingest cannot say what else in the project is still missing facts,
    sections or metrics, so it could only ever offer a pass over everything.
    """
    js = APP_JS.read_text()
    found = js[js.index("function drawFound"):js.index("async function holdings")]
    assert "Run the transforms" not in found
    assert '#/holdings' in found, "the next step is not named"


def test_the_top_button_asks_only_for_what_is_pending():
    """Never a whole re-parse from a page: that is a decision, not a button."""
    js = APP_JS.read_text()
    assert "{ pending: true }" in js
    assert 'post("/api/run", {})' not in js, "a page asked for a whole pass"


def test_the_page_reads_whether_there_is_anything_to_do(app):
    """The button's state is the server's answer, not arithmetic in the page."""
    js = APP_JS.read_text()
    assert '"/api/pending"' in js
    assert "/api/pending?filer=" in js
    holdings = js[js.index("async function holdings"):js.index("async function removeFiling")]
    assert "nothing to transform" in holdings


def test_a_metric_control_appears_only_where_running_it_would_change_something():
    """A filing with no value for a metric that is not behind anything has been
    through it and simply has no number. That is `0 of 1`, not work pending."""
    js = APP_JS.read_text()
    assert "const stale = new Set(mine.stale || [])" in js
    assert "(row.metrics || []).some((m) => stale.has(m))" in js


def test_the_button_counts_two_kinds_of_work():
    """Per-filing work and per-transform work are different questions."""
    js = APP_JS.read_text()
    assert "missing facts or sections" in js
    assert "behind what it reads" in js
    assert "const work = n || behind" in js


def test_a_blocked_control_is_drawn_disabled_with_its_reason(app):
    """A control is shown only where it can do something, and the server says where."""
    js = APP_JS.read_text()
    assert "(row.blocked || {})[kind]" in js
    assert 'disabled title="${h(waiting)}"' in js


def test_a_row_control_posts_a_kind_and_one_filing(app):
    js = APP_JS.read_text()
    assert "{ kind: b.dataset.kind, documents: [b.dataset.acc] }" in js
    # The report of a pass survives the redraw the pass causes.
    assert "LAST_PASS" in js


def test_the_run_route_takes_a_kind_and_a_list_of_documents(app):
    """The route's shape, held here; what it then does is in test_scoped_pass."""
    r = app.post("/api/run", json={"kind": "sektions", "documents": ["A25"]})
    assert r.status_code >= 400
    assert "not a kind of transform" in r.text

    bad = app.post("/api/run", json={"documents": "A25"})
    assert bad.status_code == 400 and "list of accession" in bad.json()["detail"]


def test_a_pass_over_nothing_pending_is_reported_as_such_over_http(app):
    """The whole point of the button knowing: pressing it does not re-parse."""
    r = app.post("/api/run", json={"pending": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] is True and body["results"] == []
    assert body["note"] == "nothing was pending"


# ------------------------------------------- the pages remember where you were
def test_the_nav_resumes_a_page_instead_of_resetting_it():
    """Four pages already keep their state in the URL; the nav threw it away.

    `index.html` writes each link once and bare, so clicking one meant *go to
    that page's empty state*. The browser's Back button always worked, which is
    what says the router was never the problem.
    """
    js = APP_JS.read_text()
    assert "const WHERE = {}" in js
    assert 'if (WHERE[a.dataset.view]) a.href = WHERE[a.dataset.view];' in js
    assert 'name !== "settings"' in js, "settings sends itself to #/settings/empty"


def test_the_route_takes_the_query_off_before_the_path():
    """`10-K/A` is a form, and a query read as path parts would break on it.

    Asserted on the names rather than on the call, because a quoted JS separator
    in this file reads to `test_no_call_anywhere_passes_text_alone_and_gets_ten_k_behaviour`
    as a one-argument call to the section splitter. That guard is right to be
    blunt; this test works around it rather than widening it.
    """
    js = APP_JS.read_text()
    route = js[js.index("async function route()"):js.index("// ---- home")]
    assert "const [path, query]" in route
    assert "const [name, ...rest]" in route
    assert route.index("const [path, query]") < route.index("const [name, ...rest]")


def test_the_search_is_part_of_the_route_and_its_answer_is_kept():
    js = APP_JS.read_text()
    assert "const SEARCHES = new Map()" in js
    filings = js[js.index("async function filings"):js.index("function drawFound")]
    assert "location.hash = next" in filings, "the search is not written to the hash"
    assert "SEARCHES.get(key)" in filings, "a known search is not drawn from memory"
    assert "SEARCHES.delete(p.toString())" in filings, "Find must always ask again"


def test_the_ticks_are_kept_and_a_landed_filing_stops_being_tickable():
    js = APP_JS.read_text()
    drawn = js[js.index("function drawFound"):js.index("// ---- what I hold")]
    assert "mem.picked.has(f.accession)" in drawn
    assert "mem.picked.add(c.dataset.acc)" in drawn
    assert "f.ingested_here = true" in drawn, "the kept answer goes stale after an ingest"


def test_a_filter_saved_on_the_page_is_the_one_mcp_lists(app):
    clauses = [{"metric": "pe", "op": "<", "value": 32}, {"metric": "roe", "op": ">", "value": 1}]
    saved = app.put("/api/filters/cheap", json={"clauses": clauses, "description": "d"})
    assert saved.status_code == 200, saved.text

    from qanat import mcp

    session = app.app.state.qanat_session
    out = mcp._dispatch(session, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                  "params": {"name": "list_filters", "arguments": {}}},
                        mcp.tools_for("authoring"))
    assert json.loads(out["result"]["content"][0]["text"])["filters"][0]["id"] == "cheap"

    by_name = app.post("/api/screen", json={"filter": "cheap", "as_of": "2025-12-01"}).json()
    inline = app.post("/api/screen", json={"clauses": clauses, "as_of": "2025-12-01"}).json()
    assert by_name["filter"] == "cheap" and inline["filter"] is None
    assert [r["subject"] for r in by_name["rows"] if r["passed"]] == [CIK]
    assert by_name["rows"] == inline["rows"]

    both = app.post("/api/screen", json={"filter": "cheap", "clauses": clauses,
                                         "as_of": "2025-12-01"})
    assert both.status_code == 400 and "not both" in both.json()["detail"]
    assert app.delete("/api/filters/cheap").status_code == 200
    assert app.get("/api/filters").json()["filters"] == []


def test_what_i_hold_shows_each_filing_and_its_stages(app):
    cos = app.get("/api/companies").json()
    assert cos["companies"][0]["ticker"] == "AAPL"
    p = app.get("/api/companies/AAPL/filings").json()
    assert [f["document"] for f in p["filings"]] == ["A25", "A24"]
    newest = p["filings"][0]
    assert newest["raw"] is True and newest["facts"] == 1 and newest["sections"] == 2
    assert newest["metrics"] == ["pe", "roe"]
    assert p["metrics"] == ["pe", "roe"]


def test_a_value_traces_back_to_the_filing_under_it(app):
    t = app.get("/api/metrics/pe/trace?company=AAPL&as_of=2025-12-01").json()
    assert t["value"] == 31.0
    assert t["computed_from"] == [{"from": "raw.prices", "definition": "pe"}]
    assert t["filing"]["document"] == "A25"
    assert t["facts"]["facts"][0]["concept"] == "us-gaap:Revenues"


def test_metrics_list_define_read_back_and_remove(app):
    assert {m["id"] for m in app.get("/api/metrics").json()["metrics"]} == {"pe", "roe"}
    sql = ("SELECT subject, as_of AS date, close * 2 AS value, "
           "'prices' AS document, as_of AS known FROM raw__prices")
    r = app.post("/api/metrics", json={"id": "double", "sql": sql, "unit": "USD"})
    assert r.status_code == 200, r.text
    assert app.get("/api/metrics/double/formula").json()["sql"].strip() == sql
    assert "double" in {m["id"] for m in app.get("/api/metrics").json()["metrics"]}
    bad = app.post("/api/metrics", json={"id": "bad", "sql": "SELECT nope FROM nowhere"})
    assert bad.status_code == 400
    asked = app.delete("/api/metrics/double")
    assert asked.status_code == 400 and "no filter saved" in asked.json()["detail"]
    gone = app.delete("/api/metrics/double?force=true")
    assert gone.status_code == 200, gone.text


def test_the_table_reader_honours_as_of(app):
    tables = {t["ref"] for t in app.get("/api/tables").json()["tables"]}
    assert {"raw.documents", "metrics.pe"} <= tables
    now = app.get("/api/tables/metrics.pe").json()
    then = app.get("/api/tables/metrics.pe?as_of=2025-01-01").json()
    assert now["sample"]["rows"] == 4 and then["sample"]["rows"] == 2
    assert app.get("/api/tables/metrics.pe/profile").status_code == 200
    assert app.get("/api/tables/metrics.pe/trace").json()["upstream"][0]["from"] == "raw.prices"
    assert app.get("/api/tables/raw.nope").status_code == 400


def test_coverage_definitions_and_executions_answer(app):
    assert app.get("/api/coverage").json()["to"]
    defs = app.get("/api/definitions").json()
    assert {d["id"] for d in defs["transforms"]} >= {"pe", "roe"}
    assert "executions" in app.get("/api/executions").json()


def test_an_unknown_route_is_a_404_not_the_page(app):
    assert app.get("/api/nope").status_code == 404


def test_the_app_layer_holds_no_sql():
    """A5. A route calls one service function; the store is only handed over."""
    api = (Path(__file__).parent.parent / "src" / "qanat" / "app" / "api.py").read_text()
    assert not re.search(r"\b(SELECT|INSERT|UPDATE|DELETE FROM|JOIN)\b", api)
    assert not re.search(r"store\.\w+\(", api), "a route reached into the store"


def test_rows_as_of_use_the_clock_the_project_declares(tmp_path):
    """`raw.documents` has `published_at`, which is none of the default names, and
    the project says so in `time_columns`. `sample_table` with `as_of` refused it
    as having no clock, because the read never asked the project."""
    root = build(tmp_path)
    (root / "qanat.yaml").write_text(QANAT_YAML.replace(
        "time_columns:\n", "time_columns:\n  raw.documents: published_at\n"))
    c = client(root)
    try:
        r = c.get("/api/tables/raw.documents?as_of=2025-01-01")
        assert r.status_code == 200, r.text
        assert [x["id"] for x in r.json()["sample"]["sample"]] == ["A24"]

        from qanat import mcp

        session = c.app.state.qanat_session
        out = mcp._dispatch(session, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                      "params": {"name": "sample_table", "arguments": {
                                          "ref": "raw.documents", "as_of": "2025-01-01"}}},
                            mcp.tools_for("data"))
        assert not out["result"].get("isError"), out
    finally:
        c.app.state.qanat_session.close()


# ---------------------------------------------------- the pipeline, and taking a filing out


def test_the_schedules_route_says_whether_a_clock_is_attached_here(app):
    """A schedule is declared in the project; a clock is a property of the
    program that is running. Under a server with no `--schedule`, nothing in
    this process reads a cron line, and saying so is the honest answer."""
    got = app.get("/api/schedules").json()
    assert got["clock_attached"] is False
    assert "nothing in this process reads a cron line" in got["note"]
    assert isinstance(got["schedules"], list)


def test_a_removal_preview_removes_nothing(app):
    acc = app.get("/api/companies/AAPL/filings").json()["filings"][0]["document"]
    before = app.get("/api/tables/raw.documents").json()["table"]["rows"]

    p = app.get(f"/api/filings/{acc}/removal").json()
    assert p["removed"] is False
    assert p["rows"] >= 1
    # The cost is returned as a sentence, so a caller has something to show.
    assert "changes answers already given" in p["cost"]
    assert app.get("/api/tables/raw.documents").json()["table"]["rows"] == before


def test_a_removal_takes_exactly_what_the_preview_named(app):
    """The number a person was shown is the number that goes."""
    acc = app.get("/api/companies/AAPL/filings").json()["filings"][0]["document"]
    p = app.get(f"/api/filings/{acc}/removal").json()
    promised = {(g["what"], g["table"]): g["rows"] for g in p["goes"]}

    d = app.delete(f"/api/filings/{acc}").json()
    assert d["removed"] is True
    assert {(w["what"], w["table"]): w["rows"] for w in d["went"]} == promised
    assert d["rows"] == p["rows"]


def test_a_removal_is_a_job_with_its_own_kind(app):
    """Not a job definition. `jobs.yaml` does not change, `_qanat_job.kind`
    takes a third word, and the accession is what the job is about."""
    acc = app.get("/api/companies/AAPL/filings").json()["filings"][0]["document"]
    app.delete(f"/api/filings/{acc}")

    e = app.get("/api/executions?limit=1").json()["executions"][0]
    assert e["kind"] == "removal"
    assert e["definition_id"] == acc
    assert e["status"] == "ok"
    assert e["rows_out"] >= 1
    # A removal has no definition, so there is no version to resolve.
    assert e["definition_version"] is None


def test_removing_a_filing_leaves_the_others_alone(app):
    rows = app.get("/api/companies/AAPL/filings").json()["filings"]
    acc = rows[0]["document"]
    kept = [r["document"] for r in rows[1:]]

    app.delete(f"/api/filings/{acc}")
    after = [f["document"] for f in app.get("/api/companies/AAPL/filings").json()["filings"]]
    assert acc not in after
    assert set(kept) <= set(after)


def test_removing_what_this_project_does_not_hold_is_refused_by_name(app):
    r = app.delete("/api/filings/9999999999-99-999999")
    assert r.status_code == 400
    assert "9999999999-99-999999" in r.json()["detail"]


def test_a_removal_does_not_touch_the_project_files(app, tmp_path):
    """A removal is not an edit to the project. `jobs.yaml` is byte-identical."""
    root = Path(app.app.state.qanat_session.root)
    jobs = root / "jobs.yaml"
    before = jobs.read_bytes() if jobs.is_file() else None

    acc = app.get("/api/companies/AAPL/filings").json()["filings"][0]["document"]
    app.delete(f"/api/filings/{acc}")

    assert (jobs.read_bytes() if jobs.is_file() else None) == before


# ------------------------------- a noteless metric table on the HTTP surface (A6)
def thin_the_metric(app, ref: str = "metrics.roe") -> None:
    """Rewrite one metric table as a pre-timeline one: no `document`, no `known`.

    Written through the session's own store, so the pages read exactly what a
    project built before those columns existed would hand them.
    """
    s = app.app.state.qanat_session
    got = s.store.read(ref)[["subject", "date", "value"]].copy()
    s.store.write(ref, got, mode="replace", key=["subject", "date"])


def test_the_timeline_route_refuses_a_noteless_table_with_a_reason(app):
    """**Not a 500 and not an empty chart.** A page that got `points: []` would
    draw \"this company has no history\", which is a different claim."""
    thin_the_metric(app)
    r = app.get(f"/api/metrics/roe/timeline?filer={CIK}")
    assert r.status_code == 400, r.text
    said = r.json()["detail"]
    assert "metrics.roe" in said and "missing document, known" in said
    assert "CAST(as_of AS DATE) AS known" in said


def test_the_screen_route_refuses_a_noteless_table_with_a_reason(app):
    thin_the_metric(app)
    r = app.post("/api/screen", json={"clauses": [{"metric": "roe", "op": "lt",
                                                   "value": 100}],
                                      "as_of": "2025-06-01"})
    assert r.status_code == 400, r.text
    assert "cannot name the filing" in r.json()["detail"]


def test_the_trace_route_refuses_a_noteless_table_with_a_reason(app):
    thin_the_metric(app)
    r = app.get(f"/api/metrics/roe/trace?company={CIK}&as_of=2025-06-01")
    assert r.status_code == 400, r.text
    assert "cannot name the filing" in r.json()["detail"]


def test_a_metric_with_both_columns_is_unaffected_on_every_route(app):
    """`metrics.pe` carries `document` and `known`, and nothing about it moved."""
    thin_the_metric(app)
    assert app.get(f"/api/metrics/pe/timeline?filer={CIK}").status_code == 200
    assert app.get(f"/api/metrics/pe/trace?company={CIK}&as_of=2025-11-02"
                   ).status_code == 200
    r = app.post("/api/screen", json={"clauses": [{"metric": "pe", "op": "lt",
                                                   "value": 100}],
                                      "as_of": "2025-11-02"})
    assert r.status_code == 200 and r.json()["rows"]


def test_the_metrics_list_still_answers_when_one_table_is_noteless(app):
    """The Metrics page lists before it draws. A metric that cannot be read is
    still a metric this project has, and hiding it would hide the problem."""
    thin_the_metric(app)
    r = app.get("/api/metrics")
    assert r.status_code == 200
    assert {m["id"] for m in r.json()["metrics"]} == {"pe", "roe"}


# ---------------------------------------------- the metric timeline (T-03, T-04)
def test_the_timeline_route_needs_a_company(app):
    r = app.get("/api/metrics/pe/timeline")
    assert r.status_code == 400 and "filer" in r.json()["detail"]


def test_the_timeline_route_returns_every_vintage(app):
    r = app.get(f"/api/metrics/pe/timeline?filer={CIK}")
    assert r.status_code == 200, r.text
    out = r.json()
    assert {p["document"] for p in out["points"]} == {"A24", "A25"}
    assert {f["document"] for f in out["filings"]} == {"A24", "A25"}
    assert out["disagree"] == [], "these filings do not disagree"


def test_the_timeline_reads_no_whole_table(app, monkeypatch):
    """One company's rows, and the filings those rows name. Nothing wider.

    The same property `test_pending_reads_no_whole_table` holds for `pending`,
    asked of the read the chart is drawn from: a metric table is bounded by the
    filer, the corpus is bounded by the documents already found, and the two big
    normalized tables are not touched at all.
    """
    from qanat import catalog

    issued: list[str] = []
    real = catalog.Store.query

    def spy(self, sql, params=None):
        issued.append(" ".join(str(sql).split()))
        return real(self, sql, params)

    monkeypatch.setattr(catalog.Store, "query", spy)
    s = app.app.state.qanat_session
    out = catalog.timeline(s.store, s.project, "pe", CIK)
    assert out["points"], "nothing was read, so nothing is proved"

    assert issued, "the timeline issued no SQL at all"
    for sql in issued:
        assert "SELECT *" not in sql, sql
        assert " WHERE " in sql, f"an unbounded read: {sql}"
        if "metrics__" in sql:
            # This filer's rows, not the metric table.
            assert "WHERE CAST(subject AS VARCHAR) IN (" in sql, sql
        if "raw__documents" in sql:
            # Who the filer is, and the form of the filings already named.
            assert ("WHERE CAST(entity AS VARCHAR) IN (" in sql
                    or "WHERE CAST(id AS VARCHAR) IN (" in sql), sql
        assert "normalized__facts" not in sql, f"the corpus is not read here: {sql}"
        assert "normalized__spans" not in sql, f"the corpus is not read here: {sql}"


def test_the_page_does_not_scroll_sideways_on_a_narrow_window():
    """Measured at 375x812 in a browser: `scrollWidth` was 678 against a 375
    viewport on every page, because the header is four things in a row and the
    pages are a 240px column beside the rest, and neither can shrink. The chart
    itself was innocent -- it is `width: 100%` with a viewBox -- but it lives in
    the shell, so the Metrics page scrolled sideways with it. 375 and 375 now.
    """
    css = (Path(__file__).resolve().parents[1] / "src" / "qanat" / "app"
           / "static" / "app.css").read_text()
    narrow = css[css.index("@media (max-width: 760px)"):]
    assert ".top { flex-wrap: wrap" in narrow
    assert "nav { flex-wrap: wrap" in narrow
    assert ".split { grid-template-columns: 1fr; }" in narrow
    assert ".split > * { min-width: 0; }" in css, "a grid column cannot shrink"
    assert ".timeline { width: 100%" in css, "the chart must follow its card"


def test_the_chart_is_inline_svg_with_no_library():
    """The page is plain JS with nothing to compile and that does not change
    for a chart."""
    js = APP_JS.read_text()
    assert "function timelineSvg(out)" in js
    assert '<svg class="timeline"' in js
    shell = (Path(__file__).resolve().parents[1] / "src" / "qanat" / "app"
             / "static" / "index.html").read_text()
    assert shell.count("<script") == 1, "a library was added to the page"


def test_the_page_does_not_work_out_which_dates_disagree():
    """That is the server's answer. A page computing it is logic above the
    service layer, and it is the one thing this chart is for."""
    js = APP_JS.read_text()
    chart = js[js.index("function timelineSvg"):js.index("async function metrics")]
    assert "out.disagree" in chart
    assert "new Set(out.disagree)" in js, "the covers table reads it too"


def test_the_chart_does_not_shadow_the_html_escaper():
    """`h` is the escaper. Destructuring the plot height as `h` made every
    escape in the chart a type error, and the page rendered as one message."""
    js = APP_JS.read_text()
    chart = js[js.index("function timelineSvg"):js.index("async function metrics")]
    assert "const { w, l, r, t: top, b } = PLOT" in chart
    assert "h }" not in chart and "{ w, h," not in chart


def test_the_company_is_in_the_route_so_a_link_lands_on_the_same_chart():
    js = APP_JS.read_text()
    assert 'q.get("filer")' in js
    assert "#/metrics/${encodeURIComponent(one.id)}${f ? `?filer=" in js


def test_the_formula_box_asks_for_all_five_columns():
    js = APP_JS.read_text()
    assert "SELECT subject, date, value, document, known FROM" in js
