"""The way forward from a correct refusal: widening one held table in place.

**This exists because a project ingested before the provenance columns existed
could never ingest again.** The incoming rows carry `_qanat_execution` and
`_qanat_written`; a `raw.documents` written under an older qanat does not; the
append is refused -- correctly, because an append that cannot carry an incoming
column used to drop it silently -- and nothing on the surface could close the
difference. Reads were perfect, writes were frozen, and the one shape that
obviously cleared it, dropping the table, takes the corpus with it. See
`internal issue: a-project-ingested-before-the-provenance-columns-can-never-ingest-again.md`.

So the test that matters here is the whole sequence: the append refuses, the
table is widened, the same pass runs again and lands. Every other test is one
of the refusals that keep the verb from being a way to change a table's shape by
accident, or one of the promises it makes about the rows already there -- they
keep their values, they read null rather than an invented execution, and the
row count does not move.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
from conftest import write_demo_project as write_project

from qanat import mcp
from qanat.project import load
from qanat.runner import run_definition
from qanat.store import ENGINE_COLS, Store, phys, shape_gap
from qanat.widening import WidenError, gap_for, preview, widen


# ---- helpers -------------------------------------------------------------------
def strip_provenance(store: Store, ref: str) -> None:
    """Make a table look like one written before the engine's columns existed.

    There is no supported way to write such a table any more, which is the whole
    point -- the only ones in the world were written by an older qanat. This
    takes the two columns back off a table this suite just wrote, so the frozen
    state can be reproduced without shipping a fixture database.
    """
    name = phys(ref)
    cols = ", ".join(f'"{c}"' for c in ENGINE_COLS)
    with store._lock:
        if store.kind == "parquet":
            store._publish(name, f"SELECT * EXCLUDE ({cols}) FROM {store._q(name)}")
        else:
            for col in ENGINE_COLS:
                store.con.execute(f'ALTER TABLE {store._q(name)} DROP COLUMN "{col}"')
        store._now_view(ref)


def retype_provenance(store: Store, ref: str, col: str, to: str = "VARCHAR") -> None:
    """A column by the right name carrying the wrong thing."""
    name = phys(ref)
    others = ", ".join(f'"{c}"' for c in ENGINE_COLS if c != col)
    with store._lock:
        if store.kind == "parquet":
            store._publish(name, (
                f'SELECT * EXCLUDE ({others}, "{col}"), '
                f'CAST("{col}" AS {to}) AS "{col}" FROM {store._q(name)}'))
        else:
            store.con.execute(f'ALTER TABLE {store._q(name)} DROP COLUMN "{others[1:-1]}"')
            store.con.execute(
                f'ALTER TABLE {store._q(name)} ALTER COLUMN "{col}" TYPE {to}')
        store._now_view(ref)


def drop_data_column(store: Store, ref: str, col: str) -> None:
    """A data column the current writer lands and the held table has lost."""
    name = phys(ref)
    with store._lock:
        if store.kind == "parquet":
            store._publish(name, f'SELECT * EXCLUDE ("{col}") FROM {store._q(name)}')
        else:
            store.con.execute(f'ALTER TABLE {store._q(name)} DROP COLUMN "{col}"')
        store._now_view(ref)


def digest(store: Store, ref: str) -> list[tuple]:
    """Every row's data values, ordered, so 'untouched' can be asserted."""
    name = phys(ref)
    cols = [c for c in store.column_types(ref) if c not in ENGINE_COLS]
    same = ", ".join(f'"{c}"' for c in cols)
    with store._lock:
        return sorted(store.con.execute(
            f"SELECT {same} FROM {store._q(name)}").fetchall(), key=repr)


@pytest.fixture
def ready(tmp_path: Path):
    """A demo project whose `raw.daily_prices` has landed, store still open."""
    write_project(tmp_path, "widener")
    project, root = load(tmp_path)
    store = Store(project.store_url(root))
    assert run_definition(store, project, root, "daily_prices").ok
    yield store, project, root
    store.close()


@pytest.fixture
def frozen(ready):
    """The same project with the provenance columns taken back off the table."""
    store, project, root = ready
    strip_provenance(store, "raw.daily_prices")
    return store, project, root


@pytest.fixture
def session(tmp_path: Path):
    """The frozen project behind an MCP session, which is the only door."""
    write_project(tmp_path, "widener")
    project, root = load(tmp_path)
    store = Store(project.store_url(root))
    assert run_definition(store, project, root, "daily_prices").ok
    strip_provenance(store, "raw.daily_prices")
    store.close()

    s = mcp.Session(str(tmp_path))
    try:
        yield s
    finally:
        s.close()


def call(s: mcp.Session, name: str, args: dict | None = None):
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


# ---- the surface ---------------------------------------------------------------
def test_widening_is_offered_at_the_scope_that_runs_the_pass():
    """**The remedy has to be reachable from where the refusal is read.**

    The append refuses inside an ingest and inside a pass, and both are `full`.
    A `widen_table` a rung higher would leave the asymmetry this issue was filed
    for: a refusal naming a tool its reader cannot see.
    """
    assert entry("widen_table")["scope"] == entry("run_project")["scope"] == "full"
    assert entry("widen_table")["scope"] == entry("ingest_filings")["scope"]
    assert "widen_table" in {t["name"] for t in mcp.tools_for(mcp.DEFAULT_SCOPE)}
    assert entry("widen_table")["writes"] is True
    said = entry("widen_table")["description"].lower()
    assert "confirm" in said, "a widening with no show-then-act step"
    assert "null" in said and "backfill" in said
    assert "drop_table" in said, "the other remedy is not named"


def test_the_append_refusal_names_the_tool_that_widens_the_table(frozen):
    """The sentence a person reads has to name the verb that unblocks them.

    This is the issue in one assertion: the refusal was right and said nothing
    about the way forward, so the project was frozen by a correct error.
    """
    rows = pd.DataFrame({"ts": ["2026-01-05"], "symbol": ["AAPL"], "open": [1.0],
                         "high": [1.0], "low": [1.0], "close": [1.0], "volume": [1]})
    store, _, _ = frozen
    with pytest.raises(ValueError) as exc:
        store.write("raw.daily_prices", rows, mode="append", key=["symbol", "ts"])

    said = str(exc.value)
    assert "widen_table" in said
    assert "_qanat_execution" in said and "_qanat_written" in said
    assert "drop_table" not in said, "the wrong remedy for a provenance difference"


def test_a_data_column_difference_still_names_the_rebuild(ready):
    """The other half, unchanged: a new **data** column is still a rebuild.

    If every mismatch started naming `widen_table` the fix would have widened
    the refusal rather than the table.
    """
    store, _, _ = ready
    rows = pd.DataFrame({"ts": ["2026-01-05"], "symbol": ["AAPL"], "open": [1.0],
                         "high": [1.0], "low": [1.0], "close": [1.0], "volume": [1],
                         "adjusted": [1.0]})
    with pytest.raises(ValueError) as exc:
        store.write("raw.daily_prices", rows, mode="append", key=["symbol", "ts"])

    said = str(exc.value)
    assert "drop_table" in said and "rebuilt" in said
    assert "widen_table" not in said


# ---- show, then act ------------------------------------------------------------
def test_without_confirm_it_adds_nothing_and_says_what_it_would_add(session):
    before = session.store.column_types("raw.daily_prices")
    assert not [c for c in ENGINE_COLS if c in before]

    out = call(session, "widen_table", {"table": "raw.daily_prices"})

    assert out["widened"] is False
    assert out["project"] == "widener"
    assert out["add"] == list(ENGINE_COLS)
    assert out["rows"] and out["writers"] == ["daily_prices"]
    assert "null" in out["cost"].lower(), "a widening with no stated cost"
    assert session.store.column_types("raw.daily_prices") == before, "it widened anyway"


def test_with_confirm_the_columns_go_on_and_no_row_moves(session):
    """The promise the ruling made: widened in place, not a row touched."""
    store = session.store
    rows_before = store.table_info("raw.daily_prices").rows
    values_before = digest(store, "raw.daily_prices")

    out = call(session, "widen_table",
               {"table": "raw.daily_prices", "confirm": True})

    assert out["widened"] is True
    assert out["added"] == list(ENGINE_COLS)
    assert out["job"] and out["execution"], "a widening that is not in the run log"

    held = store.column_types("raw.daily_prices")
    assert all(c in held for c in ENGINE_COLS)
    assert store.table_info("raw.daily_prices").rows == rows_before, "rows moved"
    assert digest(store, "raw.daily_prices") == values_before, "a value changed"


def test_the_rows_that_predate_the_columns_read_null_and_not_an_invention(session):
    """**Null is the honest answer and a backfill would be a lie.**

    No execution was recorded when these rows landed, so there is no value to
    put here. An invented id would claim the row came from a pass that never
    wrote it, which is worse than a hole that reports itself as unknown.
    """
    store = session.store
    call(session, "widen_table", {"table": "raw.daily_prices", "confirm": True})

    name = phys("raw.daily_prices")
    total = store.table_info("raw.daily_prices").rows
    for col in ENGINE_COLS:
        nulls = int(store.rcon.execute(
            f'SELECT count(*) FROM {store._q(name)} WHERE "{col}" IS NULL').fetchone()[0])
        assert nulls == total, f"{col}: {total - nulls} row(s) were given a value"


def test_running_it_twice_changes_nothing_the_second_time_and_says_so(session):
    """Idempotent, and it answers rather than refusing: a second call is what a
    retry looks like, and a retry that errors cannot be told from a failure."""
    first = call(session, "widen_table",
                 {"table": "raw.daily_prices", "confirm": True})
    assert first["added"] == list(ENGINE_COLS)
    values = digest(session.store, "raw.daily_prices")

    second = call(session, "widen_table",
                  {"table": "raw.daily_prices", "confirm": True})

    assert second["added"] == []
    assert second["widened"] is False
    assert second["already"] is True
    assert "nothing to add" in second["cost"]
    assert digest(session.store, "raw.daily_prices") == values


def test_the_whole_sequence_the_frozen_project_needs(session):
    """The issue's own reproduction, answered end to end.

    The pass is refused, the table is widened, the same pass runs again and is
    `ok`, and the rows it lands carry the real provenance while the older ones
    keep their null.
    """
    failed = call(session, "run_project", {"definition": "daily_prices"})
    assert not failed["ok"], failed
    assert "widen_table" in json.dumps(failed)

    call(session, "widen_table", {"table": "raw.daily_prices", "confirm": True})

    again = call(session, "run_project", {"definition": "daily_prices"})
    assert again["ok"], again

    # And a row landing now gets a real execution, beside the nulls.
    store = session.store
    store.write("raw.daily_prices",
                pd.DataFrame({"ts": ["2026-02-02"], "symbol": ["AAPL"],
                              "open": [9.0], "high": [9.0], "low": [9.0],
                              "close": [9.0], "volume": [7]}),
                mode="append", key=["symbol", "ts"])
    name = phys("raw.daily_prices")
    filled = int(store.rcon.execute(
        f'SELECT count(*) FROM {store._q(name)} '
        f'WHERE "{ENGINE_COLS[1]}" IS NOT NULL').fetchone()[0])
    assert filled == 1, "the new row did not carry its own write time"


def test_a_row_written_after_the_widening_wins_over_one_written_before(session):
    """**The `now` view picks by write order, and a pre-widening row has none.**

    `_qanat_written` is what orders two versions of one key, and every row that
    predates the widening carries null there. A correction landing afterwards
    has to win: if null sorted first under `DESC` the older row would stay the
    current one forever, and the project would read as though the correction
    never arrived. That is the one behaviour a null provenance column could
    quietly get wrong, so it is asserted rather than assumed.
    """
    store = session.store
    call(session, "widen_table", {"table": "raw.daily_prices", "confirm": True})

    was = store.read("raw.daily_prices", limit=1)
    symbol, ts = was["symbol"].iloc[0], was["ts"].iloc[0]

    store.write("raw.daily_prices",
                pd.DataFrame({"ts": [ts], "symbol": [symbol], "open": [1.0],
                              "high": [1.0], "low": [1.0], "close": [12345.0],
                              "volume": [1]}),
                mode="append", key=["symbol", "ts"])

    now = store.read("raw.daily_prices")
    mine = now[(now["symbol"] == symbol) & (now["ts"] == ts)]
    assert len(mine) == 1, "the now view returned both versions of one key"
    assert float(mine["close"].iloc[0]) == 12345.0, (
        "the pre-widening row, whose write time is null, was picked as current")


# ---- what it refuses -----------------------------------------------------------
def test_it_needs_a_table(session):
    assert "is required" in refusal(session, "widen_table", {})


def test_it_refuses_a_table_this_project_does_not_declare(session):
    said = refusal(session, "widen_table", {"table": "raw.nope", "confirm": True})
    assert "raw.nope" in said
    assert "raw.daily_prices" in said, "a refusal that does not say what is there"
    assert "orphan" in said


def test_it_refuses_a_table_the_store_does_not_hold(session):
    said = refusal(session, "widen_table", {"table": "metrics.vol", "confirm": True})
    assert "nothing to widen" in said
    assert "vol" in said, "the refusal does not name the definition that writes it"


def test_a_changed_type_is_not_a_migration_and_is_refused_in_words(ready):
    """A column by the right name carrying something else was not written by
    this engine, so widening into it would be a guess about what it means."""
    store, project, _ = ready
    retype_provenance(store, "raw.daily_prices", "_qanat_execution")

    with pytest.raises(WidenError) as exc:
        preview(store, project, "raw.daily_prices")

    said = str(exc.value)
    assert "changed type is not a widening" in said
    assert "_qanat_execution" in said and "VARCHAR" in said
    assert "drop_table" in said, "refused without naming what to do instead"


def test_a_data_column_that_disappeared_is_refused_in_words(ready):
    """**A table missing a column the writer lands is not a widening.**

    `symbol` is in this definition's key, so the project itself says the table
    carries it. Adding two provenance columns to a table that has lost it would
    report success and leave the append refused for a different reason.
    """
    store, project, _ = ready
    strip_provenance(store, "raw.daily_prices")
    drop_data_column(store, "raw.daily_prices", "symbol")

    with pytest.raises(WidenError) as exc:
        preview(store, project, "raw.daily_prices")

    said = str(exc.value)
    assert "symbol" in said
    assert "data rather than as provenance" in said
    assert "rebuilt" in said or "drop_table" in said


def test_a_table_that_already_matches_is_answered_rather_than_widened(ready):
    store, project, _ = ready
    out = preview(store, project, "raw.daily_prices")
    assert out["already"] is True
    assert out["add"] == []


# ---- the classifier itself -----------------------------------------------------
def test_a_rename_is_two_differences_and_neither_is_a_widening():
    gap = shape_gap({"a": "BIGINT", "old": "VARCHAR"},
                    {"a": "BIGINT", "new": "VARCHAR"})
    assert gap.added == ("new",) and gap.gone == ("old",)
    assert not gap.is_widening
    assert "disappeared" in gap.why_not()


def test_only_the_engines_own_columns_make_a_widening():
    have = {"a": "BIGINT"}
    both = shape_gap(have, {"a": "BIGINT", **{c: "BIGINT" for c in ENGINE_COLS}})
    assert both.is_widening and both.added == tuple(sorted(ENGINE_COLS))

    one = shape_gap(have, {"a": "BIGINT", ENGINE_COLS[0]: "BIGINT"})
    assert one.is_widening, "half-widened is still a widening"

    data = shape_gap(have, {"a": "BIGINT", "extra": "DOUBLE",
                            **{c: "BIGINT" for c in ENGINE_COLS}})
    assert not data.is_widening
    assert "extra" in data.why_not()


def test_a_type_that_is_not_known_on_one_side_is_not_compared():
    """A caller that knows a column's name and not its type is asking about
    presence, and inventing a type would answer a question it did not ask."""
    assert shape_gap({"a": "BIGINT"}, {"a": ""}).matched
    assert shape_gap({"a": ""}, {"a": "BIGINT"}).matched
    assert shape_gap({"a": "BIGINT"}, {"a": "VARCHAR"}).retyped


def test_the_gap_a_frozen_table_shows_is_exactly_the_two_columns(frozen):
    store, project, _ = frozen
    gap, have = gap_for(store, project, "raw.daily_prices")
    assert gap.added == tuple(sorted(ENGINE_COLS))
    assert not gap.gone and not gap.retyped
    assert gap.is_widening
    assert "symbol" in have and "close" in have


# ---- the run log ---------------------------------------------------------------
def test_a_widening_is_a_job_and_reports_no_rows_written(frozen):
    """Zero rows, and that is the point: the rows were not rewritten.

    A widening reporting the table's row count would read in the log as a pass
    that rewrote every row, which is the thing it exists not to do.
    """
    store, project, _ = frozen
    out = widen(store, project, "raw.daily_prices")

    rows = store.query(
        f"SELECT kind, status, rows_out FROM {store.executions_ref()} "
        f"WHERE execution_id = ?", [out["execution"]])
    assert len(rows) == 1
    assert rows.iloc[0]["kind"] == "migration"
    assert rows.iloc[0]["status"] == "ok"
    assert int(rows.iloc[0]["rows_out"]) == 0
