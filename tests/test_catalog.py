"""What a project holds, read bounded: pending, progress, a timeline's reads,
a table sampled as of a date, and a removal's own execution row.

**These were held in `tests/test_app.py`.** They are library tests and always
were -- each calls `catalog` or `removal` directly -- and they lived there only
because the pages were the caller that needed them. The pages are gone; the
behaviour is not, so it is held here instead of going with them. The tool-level
half of the same ground is `test_the_six_tools.py`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
from conftest import STORE_KIND

from qanat.store import Store

STORE_PATH = "./data" if STORE_KIND == "parquet" else "./data/q.duckdb"

QANAT_YAML = f"""\
project: catalogtest
store: {STORE_PATH}
stages:
  - {{id: raw, kind: raw}}
  - {{id: normalized, kind: normalized}}
  - {{id: metrics, kind: metrics}}
corpus: {{documents: raw.documents, spans: normalized.spans, facts: normalized.facts}}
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
    s = store_at(root)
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
    # A metric row names the filing it came from, so `progress` can say which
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


def store_at(root: Path) -> Store:
    return Store(str(root / "data") if STORE_KIND == "parquet"
                 else str(root / "data" / "q.duckdb"))


@pytest.fixture
def session(tmp_path: Path):
    """The project open as a tool call sees it -- store, project and root."""
    from qanat import mcp

    build(tmp_path)
    s = mcp.Session(str(tmp_path))
    yield s
    s.close()


def a_document(store: Store, doc_id: str, form: str, filed: str) -> None:
    """One more filing in the corpus, with nothing downstream of it."""
    keys = json.dumps({"ticker": "AAPL", "company_name": "Apple Inc.", "cik": CIK})
    store.write("raw.documents", pd.DataFrame({
        "id": [doc_id], "entity": [CIK], "doc_type": [form],
        "published_at": pd.to_datetime([filed]),
        "period_end": pd.to_datetime([filed]),
        "source_keys": [keys]}), mode="append", key=["id"])


# ------------------------------------------------- what is not transformed yet
def test_nothing_is_pending_when_every_filing_has_been_transformed(session):
    from qanat.catalog import pending

    out = pending(session.store, session.project)
    assert out["counts"] == {"facts": 0, "sections": 0, "filings": 0, "stale": 0}
    assert out["filings"] == []
    assert out["metrics"] == ["pe", "roe"]
    assert out["stale"] == [], "nothing has been overtaken by what it reads"


def test_a_freshly_ingested_filing_is_the_only_thing_pending(session):
    """What is owed is what arrived, not the corpus."""
    from qanat.catalog import pending

    a_document(session.store, "A26", "10-Q", "2026-08-01")

    out = pending(session.store, session.project)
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


def test_a_form_with_no_section_vocabulary_is_never_pending_sections(session):
    """n/a is not work to do, or what is owed never goes quiet.

    An 8-K has no sections to find, which is the honest answer rather than a
    confident wrong offset -- so it gets no `sections` key at all.
    """
    from qanat.catalog import pending

    a_document(session.store, "A27", "8-K", "2026-09-01")

    rows = pending(session.store, session.project)["filings"]
    row = next(r for r in rows if r["document"] == "A27")
    assert "sections" not in row, "n/a must not be reported as pending"
    assert row["facts"] is True, "an 8-K still has facts to parse"
    assert pending(session.store, session.project)["counts"]["sections"] == 0


def test_pending_and_progress_cannot_disagree(session):
    """Both answer *has this filing got somewhere*, so one rule serves both."""
    from qanat.catalog import pending, progress

    a_document(session.store, "A26", "10-Q", "2026-08-01")

    drawn = {r["document"]: r
             for r in progress(session.store, session.project, "AAPL")["filings"]}
    left = {r["document"]: r
            for r in pending(session.store, session.project)["filings"]}
    all_metrics = progress(session.store, session.project, "AAPL")["metrics"]

    for doc, row in drawn.items():
        p_row = left.get(doc, {})
        assert p_row.get("facts", False) is (row["facts"] == 0), doc
        if row["sections"] is None:
            assert "sections" not in p_row, f"{doc} is n/a on one side only"
        else:
            assert p_row.get("sections", False) is (row["sections"] == 0), doc
        reached = set(row["metrics"])
        assert set(p_row.get("metrics", [])) == set(all_metrics) - reached, doc


def test_pending_narrows_to_one_filer_by_ticker(session):
    from qanat.catalog import pending

    a_document(session.store, "A26", "10-Q", "2026-08-01")

    one = pending(session.store, session.project, filer="AAPL")
    assert [r["document"] for r in one["filings"]] == ["A26"]
    assert one["counts"] == pending(session.store, session.project)["counts"]


def test_pending_says_which_corpus_line_is_missing(tmp_path: Path):
    """A refusal naming the line to add, not an empty list that reads as done."""
    from qanat.catalog import CatalogError, pending
    from qanat.project import load

    root = build(tmp_path)
    (root / "qanat.yaml").write_text(
        (root / "qanat.yaml").read_text().replace(
            "corpus: {documents: raw.documents, spans: normalized.spans, "
            "facts: normalized.facts}", ""))
    project, _root = load(str(root))
    s = store_at(root)
    try:
        with pytest.raises(CatalogError) as exc:
            pending(s, project)
        assert "corpus: {documents:" in str(exc.value)
    finally:
        s.close()


def test_a_project_with_no_spans_table_says_so_rather_than_false(tmp_path: Path):
    """The distinction `read_company` was fixed to make: not configured is not done."""
    from qanat.catalog import pending
    from qanat.project import load

    root = build(tmp_path)
    (root / "qanat.yaml").write_text(
        (root / "qanat.yaml").read_text().replace(" spans: normalized.spans,", ""))
    project, _root = load(str(root))
    s = store_at(root)
    try:
        out = pending(s, project)
        assert "corpus: {spans:" in out["sections_unavailable"]
        assert all("sections" not in r for r in out["filings"])
        assert out["counts"]["sections"] == 0
    finally:
        s.close()


# ------------------------------------------------------------- bounded reads
def test_pending_reads_no_whole_table(session, monkeypatch):
    """The corpus is the big thing here. Counting it must not pull it."""
    from qanat import catalog

    issued: list[str] = []
    real = catalog.Store.query

    def spy(self, sql, params=None):
        issued.append(" ".join(str(sql).split()))
        return real(self, sql, params)

    monkeypatch.setattr(catalog.Store, "query", spy)
    catalog.pending(session.store, session.project)

    for sql in issued:
        if "normalized__facts" in sql or "normalized__spans" in sql:
            assert "DISTINCT CAST(document" in sql, sql
        if "metrics__" in sql:
            # Which filings wrote rows, not the rows themselves.
            assert "DISTINCT CAST(document" in sql, sql


def test_the_timeline_reads_no_whole_table(session, monkeypatch):
    """One company's rows, and the filings those rows name. Nothing wider.

    The same property `test_pending_reads_no_whole_table` holds for `pending`,
    asked of the read a timeline is built from: a metric table is bounded by the
    filer, the corpus is bounded by the documents already named, and the two big
    normalized tables are not touched at all.
    """
    from qanat import catalog

    issued: list[str] = []
    real = catalog.Store.query

    def spy(self, sql, params=None):
        issued.append(" ".join(str(sql).split()))
        return real(self, sql, params)

    monkeypatch.setattr(catalog.Store, "query", spy)
    out = catalog.timeline(session.store, session.project, "pe", CIK)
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


# --------------------------------------------------- the clock a table declares
def test_rows_as_of_use_the_clock_the_project_declares(tmp_path: Path):
    """`raw.documents` has `published_at`, which is none of the default names, and
    the project says so in `time_columns`. `sample` with `as_of` refused it as
    having no clock, because the read never asked the project."""
    from qanat import mcp
    from qanat.catalog import sample

    root = build(tmp_path)
    (root / "qanat.yaml").write_text(QANAT_YAML.replace(
        "time_columns:\n", "time_columns:\n  raw.documents: published_at\n"))
    s = mcp.Session(str(root))
    try:
        got = sample(s.store, s.project, "raw.documents", as_of="2025-01-01")
        assert [x["id"] for x in got["sample"]] == ["A24"]

        out = mcp._dispatch(s, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                "params": {"name": "sample_table", "arguments": {
                                    "ref": "raw.documents", "as_of": "2025-01-01"}}},
                            mcp.tools_for("data"))
        assert not out["result"].get("isError"), out
    finally:
        s.close()


# ------------------------------------------- a metric table that cannot say
def test_the_metrics_list_still_answers_when_one_table_is_noteless(session):
    """A metric that cannot be read is still a metric this project has, and
    hiding it would hide the problem."""
    from qanat.metrics import listing

    got = session.store.read("metrics.roe")[["subject", "date", "value"]].copy()
    session.store.write("metrics.roe", got, mode="replace", key=["subject", "date"])

    assert {m["id"] for m in listing(session.project, session.store)} == {"pe", "roe"}


# ----------------------------------------------------- taking a filing back out
def test_a_removal_is_a_job_with_its_own_kind(session):
    """Not a job definition. `jobs.yaml` does not change, `_qanat_job.kind`
    takes a third word, and the accession is what the job is about."""
    from qanat.removal import remove

    remove(session.store, session.project, session.root, "A25")

    e = session.store.recent_executions(1)[0]
    assert e["kind"] == "removal"
    assert e["definition_id"] == "A25"
    assert e["status"] == "ok"
    assert e["rows_out"] >= 1
    # A removal has no definition, so there is no version to resolve.
    assert e["definition_version"] is None


def test_removing_a_filing_leaves_the_others_alone(session):
    from qanat.catalog import progress
    from qanat.removal import remove

    rows = progress(session.store, session.project, "AAPL")["filings"]
    acc = rows[0]["document"]
    kept = [r["document"] for r in rows[1:]]

    remove(session.store, session.project, session.root, acc)
    after = [f["document"] for f in
             progress(session.store, session.project, "AAPL")["filings"]]
    assert acc not in after
    assert set(kept) <= set(after)


def test_a_removal_does_not_touch_the_project_files(session):
    """A removal is not an edit to the project. `jobs.yaml` is byte-identical."""
    from qanat.removal import remove

    jobs = Path(session.root) / "jobs.yaml"
    before = jobs.read_bytes()

    remove(session.store, session.project, session.root, "A25")

    assert jobs.read_bytes() == before
