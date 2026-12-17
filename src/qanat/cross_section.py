"""A metric computed across subjects, and the day each peer's figure was public.

**A rank is not a figure read out of one filing.** Its value is a position in a
whole date's cross-section, so it depends on every peer's number as much as on
its own -- and those peers file on their own days, some of them later than the
day this row became public. A metric row carries one `document` and one `known`,
which is exactly right for *price / diluted EPS* and cannot describe a
cross-section at all. So the bound that makes an as-of read honest was being
computed from one input of many, and a rank read as of a date could embed a peer
figure nobody could see yet. That is
`internal issue: a-rank-as-of-a-date-can-embed-a-peer-value-that-was-not-public-then.md`.

## The ruling: use the latest each peer had, not the one from the future

Three ways out were offered -- delay every rank to its slowest peer, let a row
name several filings, or refuse an as-of read of a cross-sectional metric -- and
the repository owner ruled a fourth. The cross-section at a bound is built from
**each peer's latest value with `known <= bound`**, and a peer with nothing
public by then is simply absent from it. Nothing is delayed, nothing is refused,
and the metric contract stays five columns wide.

So a cross-sectional formula is not run once over its whole input. It is run
**once per day one of its inputs became public**, each time against a view of
the inputs holding only what was public on that day, and the rows it produces are
stamped with that day as `known`.

## Why there is more than one row, and why that is the exactness

At the bound where a company's own filing lands, its rank is computed from the
peers public *then*. When a later peer files, that company's position may move --
and that is a new fact about an old date, which is a second row carrying the
later `known`, exactly the way a restatement is a second row. A screen at D picks
the latest row with `known <= D`, so it sees the rank that was true on D and not
one assembled from the future.

A rank that no later filing moved produces **one** row: a bound whose value
equals the previous bound's is dropped. Without that, 521 publication days over
one table would write 521 copies of every rank.

## The peers are named, because a position with no cross-section is "trust me"

The bound fixes the number. It does not let a reader check it: the row still
names only the ranked subject's own filing. So every peer that entered the
cross-section is recorded -- the peer, the figure of its that was used, the
filing that figure came from, and **the day that filing became public**, which is
the anchor date -- and `trace_metric_value` hands them back beside the value.

They are kept in the engine's own log and **not** as a table in the project's
metrics stage: that stage is the metric registry in this product, so a companion
table there would show up in `list_metrics` as a metric nobody defined. And they
are kept rather than recomputed, because the inputs can be rebuilt and a trace
that re-derived the cross-section would one day explain a value with a
cross-section that is not the one that produced it.

## What stays exactly as it was

A metric that does not declare itself cross-sectional runs in one pass, over the
whole table, as it always has. The option is on the definition because only its
author knows whether the formula looks sideways -- `rank() OVER (PARTITION BY
date)` does and `price / eps` does not, and no reading of the SQL can be trusted
to tell them apart.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pandas as pd

from qanat.store import phys

if TYPE_CHECKING:  # pragma: no cover -- import cycle at runtime
    from qanat.models import TransformJobDefinition
    from qanat.store import Store

#: The option a transform definition declares itself with.
OPTION = "cross_sectional"

#: What identifies one row of the output across bounds. **Not the key**: the key
#: holds `known` as well, because two bounds that disagree are two rows. This is
#: the thing whose *value* is compared between bounds.
IDENTITY = ("subject", "date", "document")

#: Staging tables, on the connection that runs the pass. Temp, because they are
#: one pass's working notes and nothing outside the pass may read them.
OUT = "_qanat_cross_section_out"
PEERS = "_qanat_cross_section_peers"


def declared(definition: Any) -> bool:
    """Does this definition say it looks sideways?"""
    return bool((getattr(definition, "options", None) or {}).get(OPTION))


def _unbounded() -> str:
    return (
        "it reads no table carrying `known`, so there is no day to bound its "
        "cross-section at. A cross-sectional metric is bounded by when its inputs "
        "became public -- give it an input that carries `document` and `known`, the "
        "way a metric table does, or drop the option and let it run in one pass"
    )


def _signature(columns: list[str]) -> str:
    """One string per row, over everything but `known`.

    Compared between bounds to decide whether a bound actually changed anything.
    Built in SQL over `VARCHAR` casts rather than in Python: the rows never leave
    the database, so the column types the table already has are the types that
    come back out of it.
    """
    parts = [f'coalesce(CAST("{c}" AS VARCHAR), chr(30))'
             for c in columns if c.lower() != "known"]
    return " || chr(31) || ".join(parts) if parts else "''"


def run(store: Store, transform: TransformJobDefinition, body: str) -> int:
    """One cross-sectional pass: the formula once per bound, deduplicated, landed.

    Returns the number of rows actually added, the same number an ordinary keyed
    append reports -- a recompute that finds nothing new still reports 0.
    """
    ref = transform.writes[0]
    inputs = [r for r in transform.reads if store.boundable(r)]
    if not inputs:
        raise ValueError(f"transform '{transform.id}' is cross-sectional, but {_unbounded()}")

    bounds = store.known_bounds(inputs)
    if not bounds:
        # Nothing public anywhere upstream. Not an error: a fresh project runs
        # its metrics before anything has a publication day.
        return 0

    #: Which inputs can also be *named* -- a peer anchor needs the filing as
    #: well as the day. An input that is bounded but has no `document` (a price
    #: series keyed by day) still shapes the cross-section and cannot be cited.
    citable = [r for r in inputs if "document" in _columns_of(store, r)]

    store.execute(f"DROP TABLE IF EXISTS {OUT}")
    store.execute(f"DROP TABLE IF EXISTS {PEERS}")
    try:
        for i, bound in enumerate(bounds):
            with store.bounded(inputs, bound):
                _one_bound(store, body, bound, citable, first=i == 0)
        rows = store.sql_append(ref, _deduplicated(store), transform.key)
        store.record_cross_section(ref, _anchors(store))
        return rows
    finally:
        store.execute(f"DROP TABLE IF EXISTS {OUT}")
        store.execute(f"DROP TABLE IF EXISTS {PEERS}")


def _columns_of(store: Store, ref: str) -> set[str]:
    info = store.table_info(ref)
    return {str(c).lower() for c, _ in (info.columns if info else [])}


def _one_bound(store: Store, body: str, bound: str,
               citable: list[str], first: bool) -> None:
    """Stage the formula's answer at one bound, and who was in the cross-section.

    **`known` is replaced, not kept.** Whatever the formula selected came from
    one of its inputs -- for a rank, from the ranked subject's own filing -- and
    the row is true as of the bound the whole cross-section was taken at. That
    substitution is the fix: it is the day on which this position, computed from
    these peers, became knowable.
    """
    stamped = (f"SELECT * EXCLUDE (known), CAST('{bound}' AS DATE) AS known "
               f"FROM ({body}) AS _xs")
    if first:
        store.execute(f"CREATE TEMP TABLE {OUT} AS ({stamped})")
        # Shaped here rather than from an input, so a pass whose first bound
        # produced nothing still has somewhere to put the next one's peers.
        store.execute(
            f"CREATE TEMP TABLE {PEERS} (input VARCHAR, date DATE, bound DATE, "
            f"subject VARCHAR, value DOUBLE, document VARCHAR, anchor DATE)")
    else:
        store.execute(f"INSERT INTO {OUT} BY NAME ({stamped})")
    for src in citable:
        held = _columns_of(store, src)
        figure = '"value"' if "value" in held else "NULL"
        store.execute(
            f"INSERT INTO {PEERS} SELECT ?, CAST(date AS DATE), "
            f"CAST('{bound}' AS DATE), CAST(subject AS VARCHAR), "
            f"CAST({figure} AS DOUBLE), CAST(document AS VARCHAR), "
            f'CAST(known AS DATE) FROM "{phys(src)}"', [src])


def _deduplicated(store: Store) -> str:
    """The staged rows with every bound that changed nothing dropped.

    A bound is kept when the row it produced differs from the row the previous
    bound produced for the same subject, date and filing -- or when there was no
    previous bound, which is the row's first appearance. `lag` over the bounds in
    order is the whole of it, and it is in SQL because the staged rows are
    already there and 521 bounds over a real table is most of a million rows.
    """
    columns = list(store.query(f"SELECT * FROM {OUT} LIMIT 0").columns)
    sig = _signature(columns)
    ident = ", ".join(f'"{c}"' for c in IDENTITY if c in columns)
    keep = ", ".join(f'"{c}"' for c in columns)
    return (
        f"SELECT {keep} FROM ("
        f"SELECT *, {sig} AS _xs_sig, "
        f"lag({sig}) OVER (PARTITION BY {ident} ORDER BY known) AS _xs_was "
        f"FROM {OUT}) AS _xs "
        f"WHERE _xs_was IS NULL OR _xs_was <> _xs_sig"
    )


def _anchors(store: Store) -> pd.DataFrame:
    """The peers of the cross-sections that actually produced a row.

    Narrowed by joining back to the deduplicated output: a bound that changed
    nothing explains nothing, and keeping its cross-section would multiply the
    log by the number of publication days for no reader's benefit.
    """
    return store.query(
        f"SELECT DISTINCT p.input, CAST(p.date AS VARCHAR) AS date, "
        f"CAST(p.bound AS VARCHAR) AS bound, p.subject, p.value, p.document, "
        f"CAST(p.anchor AS VARCHAR) AS anchor "
        f"FROM {PEERS} p JOIN ({_deduplicated(store)}) AS o "
        f"  ON CAST(o.date AS DATE) = p.date AND CAST(o.known AS DATE) = p.bound"
    )


def sentence(metric: str, bound: Any, peers: list[dict[str, Any]]) -> str:
    """One line an agent can repeat back, so the cross-section is not just a list.

    It says the three things a reader has to be told and cannot infer from the
    number: that the value is a position among others, how many others and as of
    when, and that each of them is named with the day its figure became public.
    """
    if not peers:
        return (
            f"'{metric}' is cross-sectional -- its value is a position among peers -- "
            f"and no cross-section is recorded for this row, so the peers it was "
            f"measured against cannot be named. Re-run its definition to record them"
        )
    anchors = sorted({str(p.get("anchor")) for p in peers if p.get("anchor")})
    span = (f"{anchors[0]}" if len(anchors) == 1
            else f"{anchors[0]} to {anchors[-1]}")
    return (
        f"'{metric}' is cross-sectional: this value is a position among the "
        f"{len(peers)} peer figure(s) below, which are the latest each peer had "
        f"public on {bound} -- their own filings were published {span}. A peer with "
        f"nothing public by {bound} is not in the cross-section and not in this list"
    )


__all__ = ["IDENTITY", "OPTION", "declared", "run", "sentence"]
