"""A transform pass over the filings that need it, and not over the corpus.

What these hold is `driving-qanat-by-hand` A3 and A4, and the defect behind them:
one pass over everything meant ingesting one filing re-parsed every filing held,
and rebuilt the facts and spans tables from rows it had just recomputed.

The project here has **Python** parsers, because that is what `qanat init`
scaffolds and because the scope is applied in `ctx.read`. Each one appends the
documents it was handed to a log file, so a test can say what was parsed rather
than only what was written.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from qanat import runner
from qanat.catalog import pending, progress
from qanat.project import load
from qanat.store import Store

CIK = "0000320193"

QANAT_YAML = """\
project: scoped
store: ./data/q.duckdb
stages:
  - {id: raw, kind: raw}
  - {id: normalized, kind: normalized}
  - {id: metrics, kind: metrics}
corpus: {documents: raw.documents, facts: normalized.facts, spans: normalized.spans}
time_columns:
  raw.documents: published_at
  normalized.facts: as_of
  normalized.spans: as_of
  metrics.margin: date
"""

JOBS_YAML = """\
ingestion_job_definitions:
  - {id: documents, to: [raw.documents], connector: seed, key: [id],
     options: {path: ./seed/documents.csv}}
transform_job_definitions:
  - {id: parse_facts, from: [raw.documents], to: [normalized.facts],
     script: transforms/parse_facts.py, options: {reads: raw.documents}}
  - {id: parse_spans, from: [raw.documents], to: [normalized.spans],
     script: transforms/parse_spans.py, options: {reads: raw.documents}}
  - {id: margin, from: [normalized.facts], to: [metrics.margin],
     script: transforms/metrics/margin.sql, key: [subject, date, document]}
"""

#: The shape of a scaffolded parser: loop over what `ctx.read` hands back, and
#: build a frame from it. Nothing in it knows about a scope.
PARSER = '''\
import pandas as pd


def run(ctx):
    docs = ctx.read("raw.documents")
    with open(ctx.root / "{log}", "a") as fh:
        for d in docs.itertuples():
            fh.write(f"{{d.id}}\\n")
    rows = [{{"document": str(d.id), "subject": str(d.entity), "{col}": "{col}-" + str(d.id),
              "value": float(len(str(d.id))), "as_of": d.published_at}}
            for d in docs.itertuples()]
    return pd.DataFrame(rows)
'''

#: **One row per subject per filing day**, which is the shape the scaffold ships
#: and the shape that makes a metric answerable as of a past date. A metric
#: collapsing to one row per subject could not show the bug this file holds:
#: that a backfilled filing must get a row of its own.
#: The spans producer writes the columns the reading tools read, so `progress`
#: works over this project and the strict metric rule can be checked against
#: what the page actually draws.
SPANS_PARSER = '''\
import pandas as pd


def run(ctx):
    docs = ctx.read("raw.documents")
    with open(ctx.root / "parsed-spans.log", "a") as fh:
        for d in docs.itertuples():
            fh.write(f"{d.id}\\n")
    rows = [{"document": str(d.id), "section": "Item 1", "char_start": 0,
             "char_end": 100, "n_chars": 100, "rule": "ordered",
             "text": "Item 1. Business", "as_of": d.published_at}
            for d in docs.itertuples()]
    return pd.DataFrame(rows)
'''

MARGIN_SQL = """\
SELECT subject, CAST(as_of AS DATE) AS date, max(value) AS value,
       document, CAST(as_of AS DATE) AS known
FROM normalized__facts
GROUP BY subject, CAST(as_of AS DATE), document
"""


def build(root: Path) -> Path:
    (root / "qanat.yaml").write_text(QANAT_YAML)
    (root / "jobs.yaml").write_text(JOBS_YAML)
    (root / "transforms" / "metrics").mkdir(parents=True)
    (root / "transforms" / "parse_facts.py").write_text(
        PARSER.format(log="parsed-facts.log", col="concept"))
    (root / "transforms" / "parse_spans.py").write_text(SPANS_PARSER)
    (root / "transforms" / "metrics" / "margin.sql").write_text(MARGIN_SQL)
    (root / "data").mkdir()
    return root


def a_filing(store: Store, doc: str, filed: str, form: str = "10-K") -> None:
    store.write("raw.documents", pd.DataFrame({
        "id": [doc], "entity": [CIK], "doc_type": [form],
        "published_at": pd.to_datetime([filed]),
        "period_end": pd.to_datetime([filed])}), mode="append", key=["id"])


def parsed(root: Path, which: str = "facts") -> list[str]:
    """Which documents the parser was actually handed, newest call last."""
    log = root / f"parsed-{which}.log"
    return log.read_text().split() if log.exists() else []


def clear(root: Path) -> None:
    for which in ("facts", "spans"):
        (root / f"parsed-{which}.log").unlink(missing_ok=True)


@pytest.fixture
def ready(tmp_path: Path):
    """A project holding two filings, both fully transformed."""
    root = build(tmp_path)
    project, _ = load(str(root))
    store = Store(str(root / "data" / "q.duckdb"))
    a_filing(store, "A24", "2024-11-01")
    a_filing(store, "A25", "2025-11-01")
    runner.run(store, project, root, ingest=False)
    clear(root)
    try:
        yield store, project, root
    finally:
        store.close()


# ------------------------------------------------------- the pass that is left
def test_a_pass_over_what_is_pending_parses_only_what_is_pending(ready):
    """The defect, stated as a test: one new filing is one filing's work."""
    store, project, root = ready
    a_filing(store, "A26", "2026-08-01")

    out = runner.run(store, project, root, pending=True)
    assert out["ok"], out
    assert parsed(root, "facts") == ["A26"], "every other filing was re-parsed"
    assert parsed(root, "spans") == ["A26"]
    by_id = {r["definition"]: r for r in out["results"]}
    assert set(by_id) == {"parse_facts", "parse_spans", "margin"}
    # Each transform says what it covered, because under `pending` they differ.
    assert by_id["parse_facts"]["scoped_to"] == ["A26"]
    assert by_id["parse_spans"]["scoped_to"] == ["A26"]
    assert by_id["margin"]["scoped_to"] is None, "a metric cannot be scoped"


def test_a_pass_with_nothing_pending_runs_nothing_at_all(ready):
    """Pressed on a done project, it must not re-parse the corpus and report ok."""
    store, project, root = ready

    out = runner.run(store, project, root, pending=True)
    assert out["ok"] is True
    assert out["results"] == []
    assert out["note"] == "nothing was pending"
    assert parsed(root, "facts") == [], "a no-op pass opened a document"
    assert {s["definition"] for s in out["skipped"]} == {
        "parse_facts", "parse_spans", "margin"}
    assert "no filing is missing facts" in \
        next(s["why"] for s in out["skipped"] if s["definition"] == "parse_facts")


def test_a_no_op_pass_leaves_no_execution_behind(ready):
    """An execution that did nothing is the noise this exists to remove."""
    store, project, root = ready
    before = len(store.recent_executions(200))

    runner.run(store, project, root, pending=True)
    assert len(store.recent_executions(200)) == before


def test_a_scoped_pass_leaves_every_other_filings_rows_alone(ready):
    """Not a speed claim: the rows an earlier pass served are not rewritten."""
    store, project, root = ready
    before = store.read("normalized.facts")
    kept = before[before["document"] != "A26"].sort_values("document")

    a_filing(store, "A26", "2026-08-01")
    runner.run(store, project, root, pending=True)

    after = store.read("normalized.facts")
    mine = after[after["document"] != "A26"].sort_values("document")
    assert list(mine["document"]) == list(kept["document"])
    assert list(mine["value"]) == list(kept["value"])
    assert set(after["document"]) == {"A24", "A25", "A26"}


def test_one_filing_one_definition_is_one_execution(ready):
    store, project, root = ready
    a_filing(store, "A26", "2026-08-01")

    out = runner.run(store, project, root, definition="parse_facts",
                     documents=["A26"], ingest=False)
    assert out["ok"], out
    assert [r["definition"] for r in out["results"]] == ["parse_facts"]
    assert parsed(root, "facts") == ["A26"]
    assert parsed(root, "spans") == [], "only the definition named ran"
    assert out["scoped_to"] == ["A26"]


def test_a_pass_with_no_scope_still_does_everything(ready):
    """The deliberate re-parse. The stored bytes exist for it and it must stay."""
    store, project, root = ready
    out = runner.run(store, project, root, ingest=False)
    assert out["ok"], out
    assert sorted(parsed(root, "facts")) == ["A24", "A25"]
    assert out["scoped_to"] is None
    assert out["skipped"] == []


def test_an_empty_scope_does_not_fall_through_to_everything(ready):
    """"Nothing was pending" must not become a full re-parse."""
    store, project, root = ready
    out = runner.run(store, project, root, documents=[], ingest=False)
    assert out["ok"] is True and out["results"] == []
    assert parsed(root, "facts") == []
    assert "nothing ran" in out["note"]


def test_pending_and_documents_cannot_both_be_asked_for(ready):
    store, project, root = ready
    with pytest.raises(ValueError, match="not both"):
        runner.run(store, project, root, pending=True, documents=["A25"])


# ------------------------------------------------------------ what it refuses
def test_a_sql_transform_cannot_be_scoped(ready):
    """A SQL script names its own inputs, so narrowing it would mean rewriting it."""
    store, project, root = ready
    out = runner.run(store, project, root, definition="margin",
                     documents=["A25"], ingest=False)
    assert out["results"][0]["status"] == "failed"
    assert "SQL script" in out["results"][0]["error"]


def test_a_scoped_pass_needs_a_document_column_to_replace_rows_by(ready):
    """Without one, nothing can say which of the table's rows this pass owns."""
    store, project, root = ready
    (root / "transforms" / "parse_facts.py").write_text(
        'import pandas as pd\n\n\n'
        'def run(ctx):\n'
        '    ctx.read("raw.documents")\n'
        '    return pd.DataFrame({"subject": ["x"], "value": [1.0]})\n')
    store.drop("normalized.facts")
    runner.run(store, project, root, definition="parse_facts", ingest=False)

    out = runner.run(store, project, root, definition="parse_facts",
                     documents=["A25"], ingest=False)
    assert out["results"][0]["status"] == "failed"
    assert "no 'document' column" in out["results"][0]["error"]


def test_a_screen_cannot_be_narrowed_to_named_filings(ready):
    """A screen reads the whole graph as it stood on a day."""
    store, project, root = ready
    with pytest.raises(ValueError, match="cannot be narrowed"):
        runner.run(store, project, root, definition="parse_facts",
                   documents=["A25"], as_of="2025-12-01")
    with pytest.raises(ValueError, match="cannot be narrowed"):
        runner.run(store, project, root, pending=True, as_of="2025-12-01")


def test_a_transform_cannot_read_around_its_scope_in_sql(ready):
    """`ctx.sql` naming the documents table would parse every filing held.

    The same door `ctx.sql` already closes on the clock, closed on the scope.
    """
    store, project, root = ready
    (root / "transforms" / "parse_facts.py").write_text(
        'import pandas as pd\n\n\n'
        'def run(ctx):\n'
        '    docs = ctx.sql("SELECT * FROM raw__documents")\n'
        '    return pd.DataFrame({"document": [str(d.id) for d in docs.itertuples()],\n'
        '                         "value": [1.0] * len(docs)})\n')
    out = runner.run(store, project, root, definition="parse_facts",
                     documents=["A25"], ingest=False)
    assert out["results"][0]["status"] == "failed"
    assert "reads around" in out["results"][0]["error"]

    whole = runner.run(store, project, root, definition="parse_facts", ingest=False)
    assert whole["ok"], "an unscoped pass may still name the table"


def test_an_ingestion_job_takes_no_scope(ready):
    store, project, root = ready
    with pytest.raises(ValueError, match="ingestion job"):
        runner.run(store, project, root, definition="documents",
                   documents=["A25"], ingest=False)


# -------------------------------------------------------------- the record
def test_a_scoped_pass_says_what_it_was_for(ready):
    """So "when were this filing's facts parsed?" has one answer."""
    store, project, root = ready
    a_filing(store, "A26", "2026-08-01")
    runner.run(store, project, root, definition="parse_facts",
               documents=["A26"], ingest=False)

    said = [e for e in store.recent_events(50) if "scoped to" in str(e.get("message", ""))]
    assert said, "the scope is not on the record"
    assert "A26" in str(said[0]["message"])


# ----------------------------------------------------------------- metrics
def test_a_metric_runs_whole_and_replaces_only_its_own_keys(ready):
    """A metric row is keyed by subject and date and names no filing.

    So it cannot be scoped by document -- and it does not need to be: it is
    keyed, so it adds and replaces by key and leaves every other row alone.
    """
    store, project, root = ready
    store.write("metrics.margin", pd.DataFrame({
        "subject": ["0000789019"], "date": pd.to_datetime(["2020-01-01"]),
        "value": [9.0], "document": ["M20"],
        "known": pd.to_datetime(["2020-01-01"])}),
        mode="append", key=["subject", "date", "document"])

    a_filing(store, "A26", "2026-08-01")
    out = runner.run(store, project, root, pending=True)
    assert out["ok"], out

    rows = store.read("metrics.margin")
    other = rows[rows["subject"] == "0000789019"]
    assert len(other) == 1 and float(other["value"].iloc[0]) == 9.0


def test_a_metric_nothing_has_moved_under_is_not_run(ready):
    store, project, root = ready
    out = runner.run(store, project, root, pending=True)
    assert "nothing it reads has moved" in \
        next(s["why"] for s in out["skipped"] if s["definition"] == "margin")


# ----------------------------------------------- pending, over the same project
def test_pending_sees_the_new_filing_and_then_sees_nothing(ready):
    store, project, root = ready
    assert pending(store, project)["counts"]["filings"] == 0

    a_filing(store, "A26", "2026-08-01")
    left = pending(store, project)
    assert [r["document"] for r in left["filings"]] == ["A26"]

    runner.run(store, project, root, pending=True)
    assert pending(store, project)["counts"]["filings"] == 0


# ------------------------------------------ one kind, asked for by name (T-04)
def test_a_kind_is_asked_for_by_name_and_the_project_says_which_definition(ready):
    """A page knows it wants *this filing's facts*. Which transform that is is
    the project's business."""
    store, project, root = ready
    a_filing(store, "A26", "2026-08-01")

    out = runner.run(store, project, root, kind="facts", documents=["A26"])
    assert out["ok"], out
    assert [r["definition"] for r in out["results"]] == ["parse_facts"]
    assert parsed(root, "facts") == ["A26"]
    assert parsed(root, "spans") == [], "asking for facts did not parse sections"


def test_asking_for_sections_leaves_facts_alone(ready):
    store, project, root = ready
    a_filing(store, "A26", "2026-08-01")

    runner.run(store, project, root, kind="sections", documents=["A26"])
    assert parsed(root, "spans") == ["A26"] and parsed(root, "facts") == []


def test_the_metrics_control_runs_them_whole_and_says_why(ready):
    """A metric names no filing, so there is nothing per-document to narrow."""
    store, project, root = ready
    out = runner.run(store, project, root, kind="metrics", documents=["A25"])
    assert out["ok"], out
    assert [r["definition"] for r in out["results"]] == ["margin"]
    assert out["scoped_to"] is None
    assert "keyed by subject and date" in out["note"]


def test_an_unknown_kind_is_refused_by_name(ready):
    store, project, root = ready
    with pytest.raises(ValueError, match="not a kind of transform"):
        runner.run(store, project, root, kind="sektions", documents=["A25"])
    with pytest.raises(ValueError, match="not both"):
        runner.run(store, project, root, kind="facts", definition="parse_facts")


def test_definitions_for_names_the_line_to_add_when_there_is_no_producer(tmp_path):
    root = build(tmp_path)
    (root / "jobs.yaml").write_text(JOBS_YAML.replace(
        "  - {id: parse_facts, from: [raw.documents], to: [normalized.facts],\n"
        "     script: transforms/parse_facts.py, options: {reads: raw.documents}}\n", ""))
    project, _ = load(str(root))
    with pytest.raises(ValueError, match="no transform writing its facts"):
        runner.definitions_for(project, "facts")


# ------------------------- a SQL parser cannot be narrowed, and is not an error
def sql_facts(root: Path) -> None:
    """Rewrite the facts parser as SQL, which names its own inputs."""
    (root / "transforms" / "parse_facts.py").unlink()
    (root / "transforms" / "parse_facts.sql").write_text(
        "SELECT CAST(id AS VARCHAR) AS document, CAST(entity AS VARCHAR) AS subject, "
        "'c' AS concept, 1.0 AS value, published_at AS as_of FROM raw__documents")
    (root / "jobs.yaml").write_text(
        (root / "jobs.yaml").read_text().replace(
            "script: transforms/parse_facts.py", "script: transforms/parse_facts.sql"))


def test_a_pending_pass_runs_a_sql_parser_whole_rather_than_failing(ready):
    """Pressing *run what is missing* must not error over how a transform was written."""
    store, project, root = ready
    sql_facts(root)
    project, _ = load(str(root))
    a_filing(store, "A26", "2026-08-01")

    out = runner.run(store, project, root, pending=True)
    assert out["ok"], out
    assert out["ran_whole"] == ["parse_facts"]
    assert "could not be narrowed" in out["note"]
    assert set(store.read("normalized.facts")["document"]) == {"A24", "A25", "A26"}


def test_a_row_control_on_a_sql_parser_falls_back_and_says_so(ready):
    store, project, root = ready
    sql_facts(root)
    project, _ = load(str(root))
    a_filing(store, "A26", "2026-08-01")

    out = runner.run(store, project, root, kind="facts", documents=["A26"])
    assert out["ok"], out
    assert out["ran_whole"] == ["parse_facts"]


def test_naming_the_definition_and_a_scope_is_still_refused(ready):
    """The API-level case: the caller named one definition and one scope."""
    store, project, root = ready
    sql_facts(root)
    project, _ = load(str(root))
    out = runner.run(store, project, root, definition="parse_facts",
                     documents=["A25"], ingest=False)
    assert out["results"][0]["status"] == "failed"
    assert "SQL script" in out["results"][0]["error"]


# --------------------------------- a metric reads facts, and may not be asked
# ------------------------------------------- for a filing that has none (T-05)
def test_a_filing_with_no_facts_is_blocked_on_metrics_and_says_so(ready):
    store, project, _root = ready
    a_filing(store, "A26", "2026-08-01")

    row = next(r for r in pending(store, project)["filings"] if r["document"] == "A26")
    assert row["metrics"] == ["margin"], "the value genuinely does not exist"
    assert row["blocked"]["metrics"] == "this filing's facts are not parsed yet"
    assert "facts" not in row["blocked"], "facts read the documents and wait on nothing"


def test_asking_for_one_filings_metrics_before_its_facts_is_refused(ready):
    """`ok` with 0 rows and an unchanged mark is worse than a refusal.

    It is what the author hit: the control was there, the click reported success,
    and nothing filled.
    """
    store, project, root = ready
    a_filing(store, "A26", "2026-08-01")

    with pytest.raises(ValueError, match="nothing to read for it"):
        runner.run(store, project, root, kind="metrics", documents=["A26"])


def test_parsing_the_facts_unblocks_it_and_then_the_metric_fills(ready):
    store, project, root = ready
    a_filing(store, "A26", "2026-08-01")
    runner.run(store, project, root, kind="facts", documents=["A26"])

    left = [r for r in pending(store, project)["filings"] if r["document"] == "A26"]
    assert not (left and left[0].get("blocked")), "still blocked after its facts landed"
    out = runner.run(store, project, root, kind="metrics", documents=["A26"])
    assert out["ok"] and out["results"][0]["rows"] > 0


def test_a_filing_that_already_has_facts_is_not_blocked(ready):
    """The two filings the fixture already transformed are ready by definition."""
    store, project, _root = ready
    assert pending(store, project)["filings"] == []


def test_the_top_button_is_unaffected_and_does_them_in_order(ready):
    """Which is what the author observed: only the top button filled the metric."""
    store, project, root = ready
    a_filing(store, "A26", "2026-08-01")

    out = runner.run(store, project, root, pending=True)
    assert out["ok"], out
    ran = [r["definition"] for r in out["results"]]
    assert ran.index("parse_facts") < ran.index("margin"), "the metric ran before its input"
    assert pending(store, project)["counts"]["filings"] == 0


def test_what_the_metrics_wait_on_is_read_off_the_project(ready):
    """A project whose metrics read something else is not told it waits on facts."""
    from qanat.catalog import _metrics_wait_on

    _store, project, root = ready
    assert _metrics_wait_on(project) == ["facts"]

    (root / "jobs.yaml").write_text((root / "jobs.yaml").read_text().replace(
        "from: [normalized.facts]", "from: [normalized.spans]"))
    (root / "transforms" / "metrics" / "margin.sql").write_text(
        "SELECT subject, max(as_of) AS date, 1.0 AS value, document, "
        "max(as_of) AS known FROM normalized__spans GROUP BY subject, document")
    other, _ = load(str(root))
    assert _metrics_wait_on(other) == ["sections"]


# ------------------- a metric is stale, not unreached (T-06, and the issue it
# ------------------- fixes: a filing reaching a metric it never contributed to)
def test_a_filing_reaches_a_metric_only_at_its_own_date(ready):
    """The mark sits beside Facts and Sections and must mean the same kind of thing.

    It used to ask whether the filer had a value dated at or after this filing,
    so **one newer filing marked every older one done** -- including filings
    nothing had parsed.
    """
    store, project, _root = ready
    a_filing(store, "A26", "2026-08-01")

    row = next(r for r in pending(store, project)["filings"] if r["document"] == "A26")
    assert row["metrics"] == ["margin"], "a newer filing's value marked this one done"

    drawn = {r["document"]: r for r in progress(store, project, CIK)["filings"]}
    assert drawn["A26"]["metrics"] == [], "progress and pending disagree"
    assert drawn["A25"]["metrics"] == ["margin"], "a filing with its own row reads as reached"


def test_backfilling_a_filing_writes_its_metric_row(ready):
    """The regression this plan introduced, as a test.

    The facts landed and the metric was skipped, so the row it should have
    written was missing for good -- nothing re-runs a transform that said `ok`.
    """
    store, project, root = ready
    a_filing(store, "A23", "2023-11-01")        # older than everything held

    out = runner.run(store, project, root, pending=True)
    assert out["ok"], out
    ran = {r["definition"] for r in out["results"]}
    assert "margin" in ran, "the metric was skipped over a backfilled filing"

    days = {str(d)[:10] for d in store.read("metrics.margin")["date"]}
    assert "2023-11-01" in days, "the backfilled filing never got its own row"
    assert {"2024-11-01", "2025-11-01"} <= days, "the rows already served are gone"


def test_pressing_it_twice_over_a_backfill_writes_nothing_the_second_time(ready):
    store, project, root = ready
    a_filing(store, "A23", "2023-11-01")
    runner.run(store, project, root, pending=True)

    again = runner.run(store, project, root, pending=True)
    assert again["results"] == [] and again["note"] == "nothing was pending"
    assert pending(store, project)["counts"] == {
        "facts": 0, "sections": 0, "filings": 0, "stale": 0}


def test_a_metric_that_ran_and_found_nothing_does_not_hold_the_button_open(ready):
    """Otherwise the strict rule makes the button permanent.

    A filing a formula legitimately yields no value for would sit in the pending
    list on every pass, and *nothing to transform* would never come back.
    """
    store, project, root = ready
    # A formula that yields nothing before 2024 -- the shape of a metric that
    # needs history a filing does not have behind it.
    (root / "transforms" / "metrics" / "margin.sql").write_text(
        "SELECT subject, CAST(as_of AS DATE) AS date, max(value) AS value, "
        "document, CAST(as_of AS DATE) AS known "
        "FROM normalized__facts WHERE as_of >= DATE '2024-01-01' "
        "GROUP BY subject, CAST(as_of AS DATE), document")
    project, _ = load(str(root))
    a_filing(store, "A23", "2023-11-01")

    runner.run(store, project, root, pending=True)

    left = pending(store, project)
    row = next((r for r in left["filings"] if r["document"] == "A23"), None)
    drawn = {r["document"]: r for r in progress(store, project, CIK)["filings"]}
    assert drawn["A23"]["metrics"] == [], "A23 is before the cutoff and has no value"
    assert row is None, "a filing with no value to have is not listed as work"
    assert left["counts"]["filings"] == 0, "the button would never go quiet"
    assert left["stale"] == [], "the metric ran; it is not behind anything"


def test_stale_is_read_off_the_run_log_and_not_the_row_dates(ready):
    """`freshness` compares the newest day each side holds and is blind to a backfill."""
    from qanat.catalog import freshness, stale

    store, project, root = ready
    assert stale(store, project) == []

    a_filing(store, "A23", "2023-11-01")
    runner.run(store, project, root, kind="facts", documents=["A23"])

    margin = next(s for s in project.transform_job_definitions if s.id == "margin")
    assert freshness(store, project, margin).get("behind") is False, \
        "the maxima did not move, which is why freshness cannot see this"
    assert "margin" in stale(store, project), "the run log says its input was rewritten"


def test_a_metric_runs_in_the_same_press_that_parses_the_facts_it_reads(ready):
    """The plan is made before anything runs, so the loop has to revive it."""
    store, project, root = ready
    a_filing(store, "A23", "2023-11-01")

    out = runner.run(store, project, root, pending=True)
    ran = [r["definition"] for r in out["results"]]
    assert ran.index("parse_facts") < ran.index("margin")
    assert "margin" not in {s["definition"] for s in out["skipped"]}, \
        "a transform that ran was also reported as skipped"


# ------------------ the timeline model: a point per filing date, shared freely
def test_two_filings_on_the_same_day_both_read_as_reached(ready):
    """A metric point belongs to a date, so every filing on that date has it.

    One metric row and two filings is not a conflict -- the row is keyed by
    subject and date, and both filings sit on that date.
    """
    store, project, root = ready
    a_filing(store, "A26a", "2026-08-01", form="10-K")
    a_filing(store, "A26b", "2026-08-01", form="10-K/A")
    runner.run(store, project, root, pending=True)

    drawn = {r["document"]: r for r in progress(store, project, CIK)["filings"]}
    assert drawn["A26a"]["metrics"] == ["margin"]
    assert drawn["A26b"]["metrics"] == ["margin"], "one date, so both filings reach it"
    assert pending(store, project)["counts"]["filings"] == 0


def test_every_filing_gets_a_point_of_its_own_when_the_formula_can(ready):
    """Including one backfilled behind everything else."""
    store, project, root = ready
    a_filing(store, "A23", "2023-11-01")
    a_filing(store, "A26", "2026-08-01")
    runner.run(store, project, root, pending=True)

    days = sorted(str(d)[:10] for d in store.read("metrics.margin")["date"])
    assert days == ["2023-11-01", "2024-11-01", "2025-11-01", "2026-08-01"]
