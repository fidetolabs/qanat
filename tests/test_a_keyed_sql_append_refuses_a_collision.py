"""A keyed SQL metric pass may not report rows it cannot read back.

`internal issue: a-keyed-sql-metric-pass-reports-rows-it-cannot-read-back.md`.
`Store.sql_append` is the path every SQL metric takes (`runner.py:202`), and the
refusal that landed for `two-filings-on-one-day-collide-on-a-subject-date-key`
covers `Store.write` only. Two rows arriving under one key with different figures
both landed, the pass reported 2, and a read of the table returned 1 -- the second
figure is in the physical table and unreachable through the table's own name,
because the `now` view answers one row per key.

Measured on 2026-12-10, before this test, over both store kinds:

    reported=2 read=1 physical_table=2 values_read=[0.3]

So 0.41 was counted in the run log and readable nowhere. That settles the question
the issue left open: the row is stored and hidden, not lost on the way in.

The bound is the same as `write`'s. A key collision **inside one pass** is a key
that does not identify a row, and is refused. The same key arriving in a **later**
pass with a different figure is a correction, which is what `sql_append` exists
for, and still appends.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from qanat.store import Store, phys

STORE_KINDS = (("parquet", "corpus"), ("duckdb", "qanat.duckdb"))

#: One filer, one day, two filings -- an 8-K beside a 10-Q, disagreeing.
COLLIDING = pd.DataFrame({
    "subject": ["0000320193", "0000320193"],
    "date": pd.to_datetime(["2026-01-02", "2026-01-02"]),
    "value": [0.30, 0.41],
})

ONE = pd.DataFrame({
    "subject": ["0000320193"],
    "date": pd.to_datetime(["2026-01-01"]),
    "value": [0.25],
})

SELECT = "SELECT subject, date, value FROM raw__tone"
KEY = ["subject", "date"]


def _physical(store: Store, ref: str) -> int:
    """Rows in the table itself, under the `now` view that hides a collision."""
    return int(store.con.execute(
        f'SELECT count(*) FROM "{store.home}"."{phys(ref)}"').fetchone()[0])


@pytest.mark.parametrize(("kind", "leaf"), STORE_KINDS, ids=[k for k, _ in STORE_KINDS])
def test_a_colliding_pass_is_refused_when_the_table_is_created(
        tmp_path: Path, kind: str, leaf: str):
    """The create path. The first pass of a metric is this one."""
    store = Store(str(tmp_path / leaf))
    try:
        store.write("raw.tone", COLLIDING.copy(), mode="replace")

        with pytest.raises(ValueError) as refused:
            store.sql_append("metrics.tone", SELECT, KEY)

        said = str(refused.value)
        assert "metrics.tone" in said, said
        assert "0000320193" in said, said
        assert "2026-01-02" in said, said
        assert "subject, date" in said, said
        # Nothing landed: the point is that no figure is counted and unreadable.
        assert not store.table_info("metrics.tone"), "the table was created anyway"
    finally:
        store.close()


@pytest.mark.parametrize(("kind", "leaf"), STORE_KINDS, ids=[k for k, _ in STORE_KINDS])
def test_a_colliding_pass_is_refused_on_an_existing_table(
        tmp_path: Path, kind: str, leaf: str):
    """The append path, and the one the run log lied about."""
    store = Store(str(tmp_path / leaf))
    try:
        store.write("raw.tone", ONE.copy(), mode="replace")
        assert store.sql_append("metrics.tone", SELECT, KEY) == 1

        store.write("raw.tone", COLLIDING.copy(), mode="replace")
        with pytest.raises(ValueError) as refused:
            store.sql_append("metrics.tone", SELECT, KEY)

        assert "metrics.tone" in str(refused.value)
        # The earlier row is untouched and neither colliding row landed.
        assert len(store.read("metrics.tone")) == 1
        assert _physical(store, "metrics.tone") == 1
    finally:
        store.close()


@pytest.mark.parametrize(("kind", "leaf"), STORE_KINDS, ids=[k for k, _ in STORE_KINDS])
def test_a_later_correction_under_the_same_key_still_appends(
        tmp_path: Path, kind: str, leaf: str):
    """The bound, and the whole reason `sql_append` never replaces: a figure
    somebody was already shown stays readable beside the corrected one."""
    store = Store(str(tmp_path / leaf))
    try:
        store.write("raw.tone", ONE.copy(), mode="replace")
        assert store.sql_append("metrics.tone", SELECT, KEY) == 1

        corrected = ONE.copy()
        corrected["value"] = [0.31]
        store.write("raw.tone", corrected, mode="replace")
        assert store.sql_append("metrics.tone", SELECT, KEY) == 1

        now = store.read("metrics.tone")
        assert len(now) == 1, now
        assert now["value"].tolist() == [0.31], now
        assert _physical(store, "metrics.tone") == 2
    finally:
        store.close()


@pytest.mark.parametrize(("kind", "leaf"), STORE_KINDS, ids=[k for k, _ in STORE_KINDS])
def test_distinct_keys_in_one_pass_still_land(tmp_path: Path, kind: str, leaf: str):
    """A bound and not a blanket: every SQL metric in the product is this call."""
    store = Store(str(tmp_path / leaf))
    try:
        apart = COLLIDING.copy()
        apart["date"] = pd.to_datetime(["2026-01-02", "2026-01-03"])
        store.write("raw.tone", apart, mode="replace")
        assert store.sql_append("metrics.tone", SELECT, KEY) == 2
        assert len(store.read("metrics.tone")) == 2
    finally:
        store.close()


@pytest.mark.parametrize(("kind", "leaf"), STORE_KINDS, ids=[k for k, _ in STORE_KINDS])
def test_a_pass_whose_rows_lack_the_key_says_so(tmp_path: Path, kind: str, leaf: str):
    """`write` already refuses this; the SQL path reached a binder error instead."""
    store = Store(str(tmp_path / leaf))
    try:
        store.write("raw.tone", ONE.copy(), mode="replace")
        with pytest.raises(ValueError) as refused:
            store.sql_append("metrics.tone", "SELECT subject, value FROM raw__tone",
                             KEY)
        assert "date" in str(refused.value), refused.value
    finally:
        store.close()


@pytest.mark.parametrize(("kind", "leaf"), STORE_KINDS, ids=[k for k, _ in STORE_KINDS])
def test_an_unkeyed_pass_is_untouched(tmp_path: Path, kind: str, leaf: str):
    """No key means nobody said what identifies a row, so there is no collision to
    find and nothing to refuse."""
    store = Store(str(tmp_path / leaf))
    try:
        store.write("raw.tone", COLLIDING.copy(), mode="replace")
        assert store.sql_append("metrics.tone", SELECT, []) == 2
    finally:
        store.close()
