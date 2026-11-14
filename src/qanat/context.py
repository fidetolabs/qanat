"""What a transform script is handed when it runs."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from qanat.models import Project, TransformJobDefinition
from qanat.store import Store, tables_named

#: A schema-qualified reference in a transform's SQL. `main.` and `qanat.` are the two
#: names the store itself uses, and `qanat_pit.` names the as-of views directly.
#: Any of them reaches around the clock a screen puts in front of a transform.
_SCHEMA_QUALIFIED = re.compile(
    r"\b(?:main|qanat|qanat_pit|information_schema|pg_catalog)\s*\.\s*\w+", re.IGNORECASE
)

#: what a universe file may call the day a symbol joined and the day it left
JOINED = ("from", "from_date", "start", "start_date", "added", "since")
LEFT = ("to", "to_date", "end", "end_date", "removed", "until")


def _col(df: pd.DataFrame, names: tuple[str, ...]) -> str | None:
    lower = {c.lower(): c for c in df.columns}
    return next((lower[n] for n in names if n in lower), None)


def is_point_in_time(df: pd.DataFrame) -> bool:
    """Does this universe file know when its members joined and left?"""
    return _col(df, JOINED) is not None or _col(df, LEFT) is not None


def members(df: pd.DataFrame, as_of: str | None) -> pd.DataFrame:
    """The universe on one day.

    A file with no dates is the same list on every day -- which is the survivorship
    bias, stated plainly: it is today's list, applied to the past.
    """
    joined, left = _col(df, JOINED), _col(df, LEFT)
    if as_of is None or (joined is None and left is None):
        return df
    day = pd.Timestamp(as_of)
    keep = pd.Series(True, index=df.index)
    if joined is not None:
        since = pd.to_datetime(df[joined], errors="coerce")
        keep &= since.isna() | (since <= day)
    if left is not None:
        until = pd.to_datetime(df[left], errors="coerce")
        keep &= until.isna() | (until > day)
    return df[keep].reset_index(drop=True)


class Context:
    """The one argument every Python transform receives.

        def run(ctx):
            bars = ctx.read("normalized.prices_1d")
            return {"mom_20": ...}
    """

    def __init__(
        self,
        store: Store,
        project: Project,
        root: Path,
        transform: TransformJobDefinition,
        as_of: str | None = None,
        only_documents: Sequence[str] | None = None,
    ):
        self.store = store
        self.project = project
        self.root = root
        self.transform = transform
        self.options: dict[str, Any] = dict(transform.options)
        #: Set when this transform is being screened. `ctx.read` will not return a row
        #: newer than this, and `ctx.now` is this instant rather than the wall clock,
        #: so the same screen twice gives the same numbers.
        self.as_of: str | None = as_of
        #: The filings this pass is for, or None for every filing held.
        #:
        #: **Applied in `ctx.read`, so a transform script needs no edit.** The
        #: scaffolded parsers loop over `ctx.read("raw.documents")` and build a
        #: frame from what they are handed, so handing them three documents makes
        #: them a three-document pass -- which is what stops ingesting one filing
        #: from re-parsing every filing held.
        self.only_documents: tuple[str, ...] | None = (
            None if only_documents is None else tuple(str(d) for d in only_documents)
        )
        self.now: datetime = (
            pd.Timestamp(as_of).to_pydatetime() if as_of else datetime.now(timezone.utc)
        )

    @property
    def _documents_ref(self) -> str | None:
        """The table this project says holds its filings, if it says."""
        corpus = self.project.corpus
        return (getattr(corpus, "documents", "") or None) if corpus else None

    def read(self, ref: str, limit: int | None = None) -> pd.DataFrame:
        """Read a table this transform declared in `reads`, as of the screen date if there is one.

        **Narrowed to `ctx.only_documents` when the table is the corpus's
        documents**, and never otherwise: a transform's other inputs are not
        per-document, and filtering one of those by a document id would silently
        return nothing.
        """
        if ref not in self.transform.reads:
            raise KeyError(
                f"transform '{self.transform.id}' did not declare '{ref}' in reads -- "
                "add it so the lineage stays true"
            )
        if self.only_documents is not None and ref == self._documents_ref:
            if not self.only_documents:
                return self.store.read(ref, 0, as_of=self.as_of)
            marks = ", ".join("?" for _ in self.only_documents)
            cap = f" LIMIT {int(limit)}" if limit else ""
            # `readable` is where a read that respects the clock comes from, so a
            # scoped read is filtered by the as-of views as an unscoped one is.
            return self.store.query(
                f"SELECT * FROM {self.store.readable(ref)} "
                f"WHERE CAST(id AS VARCHAR) IN ({marks}){cap}",
                list(self.only_documents))
        return self.store.read(ref, limit, as_of=self.as_of)

    def sql(self, query: str) -> pd.DataFrame:
        """Run SQL over the store. Tables are named `stage__table`.

        A bare name resolves through the as-of views while a screen is open, so this
        reads the past like everything else. Naming a schema reached around them --
        `main.raw__bars` reached the whole history, and since a screen never
        re-polls an ingestion job, the raw tables are the one place that history
        survives. The transform that did it earned 1292% against an honest 3.40%, and reported no
        failure, warning or note.
        """
        if self.as_of is not None:
            bad = _SCHEMA_QUALIFIED.search(query)
            if bad:
                raise ValueError(
                    f"transform '{self.transform.id}': this query names the schema "
                    f"('{bad.group(0).strip()}'), which reads around the as-of views and "
                    f"would see data from after {self.as_of}. Write the table name on its "
                    "own -- during a screen it resolves to the rows that existed then."
                )
        if self.only_documents is not None and self._documents_ref in tables_named(query):
            raise ValueError(
                f"transform '{self.transform.id}': this query names "
                f"'{self._documents_ref}' directly, which reads around the "
                f"{len(self.only_documents)} filing(s) this pass is for and would "
                "parse every filing held. Read it with `ctx.read` -- during a "
                "scoped pass that returns the filings the pass is for"
            )
        undeclared = sorted(
            ref for ref in tables_named(query)
            if ref in self.project.writers()
            and ref not in self.transform.reads and ref not in self.transform.writes
        )
        if undeclared:
            raise KeyError(
                f"transform '{self.transform.id}' did not declare {', '.join(undeclared)} in reads -- "
                "add it so the lineage stays true. `ctx.read` has always said this; naming "
                "the table in SQL went around it, and the graph then drew the wrong arrow"
            )
        return self.store.query(query)

    def log(self, message: str, level: str = "info") -> None:
        self.store.event(level, self.transform.id, str(message))
