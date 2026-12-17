"""Two rows arriving with one key, carrying different figures, may not land silently.

`internal issue: two-filings-on-one-day-collide-on-a-subject-date-key.md`: `filing_tone`
and `risk_tone` in `qanat-check` are keyed `[subject, date]` and hold one row per filing,
so a filer that publishes twice on one day writes two rows under one key. The store's
keyed write then did `drop_duplicates(subset=key, keep="last")` and **a filing's figure
disappeared with no error**.

Harmless on that corpus only by luck -- measured, no `subject`+`date` pair had more than
one document -- and an 8-K beside a 10-Q on the same day ends it.

The key's shape is the project's call and not this layer's. What this layer owes is the
refusal: a key that does not identify a row says so instead of picking one. Two rows that
are wholly identical still collapse, because the key still means one row there and nothing
is lost -- that is the bound, not a blanket.

Both store kinds are exercised. The check lives once in each of `Store.write` and
`Store._write_parquet`; delete either and the matching case here fails.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from qanat.store import Store

STORE_KINDS = (("parquet", "corpus"), ("duckdb", "qanat.duckdb"))

ONE = pd.DataFrame({
    "subject": ["0000320193"],
    "date": pd.to_datetime(["2026-01-01"]),
    "value": [0.25],
    "document": ["A25"],
})

#: One filer, one day, two filings -- an 8-K beside a 10-Q. The figures differ, so
#: whichever row the old code kept, the other one's figure was gone.
COLLIDING = pd.DataFrame({
    "subject": ["0000320193", "0000320193"],
    "date": pd.to_datetime(["2026-01-02", "2026-01-02"]),
    "value": [0.30, 0.41],
    "document": ["A26", "B26"],
})


@pytest.mark.parametrize(("kind", "leaf"), STORE_KINDS, ids=[k for k, _ in STORE_KINDS])
def test_two_rows_with_one_key_and_different_figures_are_refused(
        tmp_path: Path, kind: str, leaf: str):
    """The defect at the layer that caused it: the write reported 1 row for 2 rows in,
    and the dropped filing's figure was nowhere."""
    store = Store(str(tmp_path / leaf))
    try:
        store.write("metrics.filing_tone", ONE.copy(), mode="append",
                    key=["subject", "date"])

        with pytest.raises(ValueError) as refused:
            store.write("metrics.filing_tone", COLLIDING.copy(), mode="append",
                        key=["subject", "date"])

        said = str(refused.value)
        assert "metrics.filing_tone" in said, said
        # The colliding key has to be readable, or the refusal cannot be acted on.
        assert "0000320193" in said, said
        assert "2026-01-02" in said, said
        assert "subject, date" in said, said
        # And nothing landed: a refusal that wrote one of the two rows first would be
        # worse than the silence it replaces.
        held = store.read("metrics.filing_tone")
        assert len(held) == 1, held
        assert set(held["document"]) == {"A25"}
    finally:
        store.close()


@pytest.mark.parametrize(("kind", "leaf"), STORE_KINDS, ids=[k for k, _ in STORE_KINDS])
def test_two_identical_rows_with_one_key_still_collapse(tmp_path: Path, kind: str,
                                                        leaf: str):
    """The bound. A feed that echoes the same row twice in one batch loses nothing by
    having it stored once, so that case keeps working."""
    store = Store(str(tmp_path / leaf))
    try:
        echoed = pd.concat([ONE, ONE], ignore_index=True)
        assert store.write("metrics.filing_tone", echoed, mode="append",
                           key=["subject", "date"]) == 1
        assert len(store.read("metrics.filing_tone")) == 1
    finally:
        store.close()


@pytest.mark.parametrize(("kind", "leaf"), STORE_KINDS, ids=[k for k, _ in STORE_KINDS])
def test_a_batch_of_distinct_keys_still_lands(tmp_path: Path, kind: str, leaf: str):
    """The other half, so the refusal is a bound and not a blanket: every keyed
    ingestion in the product is this call."""
    store = Store(str(tmp_path / leaf))
    try:
        later = COLLIDING.copy()
        later["date"] = pd.to_datetime(["2026-01-02", "2026-01-03"])
        assert store.write("metrics.filing_tone", later, mode="append",
                           key=["subject", "date"]) == 2
        assert len(store.read("metrics.filing_tone")) == 2
    finally:
        store.close()
