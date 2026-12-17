"""An append may not drop a column the caller just asked for.

`internal issue: an-append-writes-a-new-column-into-a-void.md`: change a transform to
select a new column, run it, and the pass reported `ok` while the column went nowhere.
`runner` writes `mode="append"` whenever a transform is keyed — and a metric is keyed by
definition — so every metric rebuild is an append, and the append path lined the incoming
rows up against the columns the table already had. The remedy the source-column refusal
names ("rebuild the table from a transform that carries the column") therefore failed
**silently** unless the old table was dropped first.

**The one direction that passed quietly.** `store.write` already refused when the table
held a column the rows did not. Dropping a column the rows DID have was the asymmetry.

Both store kinds are exercised, because the issue was measured on both. The bound is held
by one check in each of `Store.write` and `Store._write_parquet`; delete either and the
corresponding case here fails.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from qanat.project import load
from qanat.runner import run_definition
from qanat.scaffold import write_project
from qanat.store import Store

STORE_KINDS = (("parquet", "corpus"), ("duckdb", "qanat.duckdb"))

THIN = pd.DataFrame({
    "subject": ["0000320193"],
    "date": pd.to_datetime(["2026-01-01"]),
    "value": [0.25],
})
#: The same rows a starter transform emits: the figure, and the two columns that say
#: which filing it came out of and when it became public.
WIDE = pd.DataFrame({
    "subject": ["0000320193"],
    "date": pd.to_datetime(["2026-01-02"]),
    "value": [0.30],
    "document": ["A26"],
    "known": pd.to_datetime(["2026-01-02"]),
})


@pytest.mark.parametrize(("kind", "leaf"), STORE_KINDS, ids=[k for k, _ in STORE_KINDS])
def test_an_append_carrying_a_new_column_is_refused(tmp_path: Path, kind: str, leaf: str):
    """The defect, at the layer that caused it. The write reported a row count and the
    column was not in the table afterwards."""
    store = Store(str(tmp_path / leaf))
    try:
        store.write("metrics.net_margin", THIN.copy(), mode="append", key=["subject", "date"])

        with pytest.raises(ValueError) as refused:
            store.write("metrics.net_margin", WIDE.copy(), mode="append",
                        key=["subject", "date"])

        said = str(refused.value)
        assert "document" in said and "known" in said, said
        assert "metrics.net_margin" in said, said
        # And the table is untouched: a refusal that had already written half the rows
        # would be worse than the silence it replaces.
        held = store.read("metrics.net_margin")
        assert "document" not in held.columns
        assert len(held) == 1
    finally:
        store.close()


@pytest.mark.parametrize(("kind", "leaf"), STORE_KINDS, ids=[k for k, _ in STORE_KINDS])
def test_an_append_of_the_columns_the_table_has_still_lands(tmp_path: Path, kind: str,
                                                            leaf: str):
    """The other half, so the refusal above is a bound and not a blanket. Every hourly
    ingestion in the product is this call."""
    store = Store(str(tmp_path / leaf))
    try:
        store.write("metrics.net_margin", THIN.copy(), mode="append", key=["subject", "date"])
        later = THIN.copy()
        later["date"] = pd.to_datetime(["2026-01-03"])
        later["value"] = [0.40]
        assert store.write("metrics.net_margin", later, mode="append",
                           key=["subject", "date"]) == 1
        assert len(store.read("metrics.net_margin")) == 2
    finally:
        store.close()


def test_the_reproduction_from_the_issue_fails_the_pass(tmp_path: Path):
    """The symptom as filed: thin `metrics.net_margin` down to `subject · date · value`,
    then run the real starter transform, which selects `document` and `known` as well.

    `run_definition(...).ok` was `True` with the table unchanged. It now reports the
    failure and names the two columns that could not land.
    """
    write_project(tmp_path, "starter")
    project, root = load(tmp_path)
    store = Store(project.store_url(root))
    try:
        store.write("raw.documents", _documents(), mode="replace")
        store.write("normalized.facts", _facts(), mode="replace")
        assert run_definition(store, project, root, "net_margin").ok

        full = store.read("metrics.net_margin")
        assert {"document", "known"} <= set(full.columns)
        store.write("metrics.net_margin", full[["subject", "date", "value"]].copy(),
                    mode="replace")

        again = run_definition(store, project, root, "net_margin")

        assert not again.ok, "the pass reported ok and the column went nowhere"
        assert "document" in (again.error or ""), again.error
        assert "known" in (again.error or ""), again.error
    finally:
        store.close()


# ------------------------------------------------------------------ the fixture
# Two filings for one filer, which is all the starter formula needs to produce rows
# carrying `document` and `known`. Synthetic, like `test_starter_metric.py`'s.
CIK = "0000320193"
FILINGS = [
    ("A25", "2025-10-31", "2024-09-29", "2025-09-27", 100.0, 400.0),
    ("A26", "2026-11-03", "2025-09-28", "2026-09-26", 120.0, 400.0),
]


def _facts() -> pd.DataFrame:
    rows = []
    for doc, pub, start, end, ni, rev in FILINGS:
        for concept, value in (("us-gaap:NetIncomeLoss", ni), ("us-gaap:Revenues", rev)):
            rows.append({
                "document": doc, "subject": CIK, "concept": concept,
                "dims": "{}", "period_start": pd.Timestamp(start),
                "period_end": pd.Timestamp(end), "is_instant": False,
                "value": value, "unit": "iso4217:USD", "decimals": "-6",
                "taxonomy": "us-gaap", "source": "sec", "fact_id": f"{doc}-{concept}-{end}",
                "as_of": pd.Timestamp(pub),
            })
    return pd.DataFrame(rows)


def _documents() -> pd.DataFrame:
    return pd.DataFrame({
        "id": [doc for doc, *_ in FILINGS],
        "entity": [CIK] * len(FILINGS),
        "doc_type": ["10-K"] * len(FILINGS),
        "published_at": pd.to_datetime([pub for _d, pub, *_ in FILINGS]),
        "period_end": pd.to_datetime([end for *_r, end, _ni, _rev in FILINGS]),
        "source_keys": ['{"ticker": "AAPL", "cik": "0000320193"}'] * len(FILINGS),
    })
