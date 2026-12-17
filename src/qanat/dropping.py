"""Dropping one declared table, so a rebuild has a door.

**This module exists because of a sentence.** `Store.sql_append` refuses a pass
whose columns do not match the table it would append to -- a transform edited to
select a new column used to have that column silently dropped and the run
reported `ok` with nothing written -- and the refusal says the table has to be
rebuilt. Nothing could rebuild one. `Store.drop` was reachable only through
`plan`'s `prune` flag, which drops **orphans**: tables no definition writes. A
table a live transform writes is precisely what prune leaves alone, so the
remedy named in the error was unreachable from either door. See
`internal issue: a-rebuild-of-one-metric-table-has-no-door.md`.

**It is a verb and not an automatic rebuild**, which was the other option:
letting a keyed append rewrite the table whenever the incoming columns are a
strict superset of the stored ones. That is a replacement of a table somebody
has already been answered from, and
`data-once-served-is-never-replaced-automatically` refuses it. The word doing
the work in that commitment is *automatically*: an explicit, confirmed,
logged drop is a decision, and a quiet one during a scheduled pass is not.

**What it refuses is the design.** A corpus table -- the documents, their facts,
their sections -- is not a function of anything this project holds, so dropping
it loses rows no run can recompute; `remove_filing` is the door for those, and
it takes one filing with everything derived from it. An undeclared table is
prune's business, and a table the store does not hold is said rather than
logged, because an execution row reporting zero rows cannot be told apart from
a drop of an empty table.

A drop is a job in the run log, for the same reason a removal is one: it is a
thing that happened to the data and `jobs.yaml` never learns about it.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from qanat.models import Project
from qanat.store import Store


class DropError(ValueError):
    """A drop that cannot be done, said in a sentence a person can act on."""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _corpus_role(project: Project, ref: str) -> str | None:
    """Which corpus slot this table fills, if it fills one."""
    c = project.corpus
    if c is None:
        return None
    for role, named in (("documents", c.documents), ("facts", c.facts),
                        ("sections", c.spans)):
        if named and named == ref:
            return role
    return None


def _checked(store: Store, project: Project, ref: str) -> list[str]:
    """The definitions that write `ref`, or the refusal that stops the drop."""
    writers = project.writers()
    if ref not in writers:
        known = ", ".join(sorted(writers)) or "(none)"
        raise DropError(
            f"this project declares no table '{ref}'. It declares: {known}. "
            f"A table in the store that no definition writes is an orphan: "
            f"preview_changes with prune lists those and drops them.")

    role = _corpus_role(project, ref)
    if role:
        raise DropError(
            f"'{ref}' is this project's {role} table, so dropping it would lose "
            f"filings that no run can recompute -- a re-fetch gets what EDGAR "
            f"answers today, not the rows that went. Use remove_filing, which "
            f"takes one filing out with its facts, its sections and the metric "
            f"values naming it.")

    if not store.exists(ref):
        raise DropError(
            f"this project declares '{ref}' and the store holds no such table, "
            f"so there is nothing to drop. preview_changes lists it as a table "
            f"to create; run the definition that writes it ({', '.join(writers[ref])}).")

    return list(writers[ref])


def _rebuild(writers: list[str]) -> str:
    """The call that puts the table back, named rather than described."""
    if len(writers) == 1:
        return f"run_project with definition='{writers[0]}'"
    return ("run_project with definition set to each of: "
            + ", ".join(f"'{w}'" for w in writers))


def _polls(project: Project, writers: list[str]) -> list[str]:
    """Which of the writers reach outside the project for their rows.

    A transform is a function of rows this project already holds, so running it
    again recomputes what went. An ingestion is a poll: it returns what the feed
    says today, and a vendor's figure for an old day is today's opinion about
    that day. The distinction belongs in the sentence shown before the drop.
    """
    ids = {d.id for d in project.ingestion_job_definitions}
    return [w for w in writers if w in ids]


def preview(store: Store, project: Project, ref: str) -> dict[str, Any]:
    """What dropping this table would take, and what puts it back. **Drops nothing.**

    The same show-then-act shape `delete_project` and `plan`'s `prune` flag use:
    the thing shown is read by the call that would act on it.
    """
    writers = _checked(store, project, ref)
    info = store.table_info(ref)
    polls = _polls(project, writers)

    cost = ("Dropping the table loses the rows in it. Answers already given from "
            "them stop being reproducible until the table is rebuilt, and a read "
            "as of a past date will not return what it returned before.")
    if polls:
        cost += (" The rows come back only as the feed answers today, because "
                 f"{', '.join(polls)} polls outside this project: a re-fetch is a "
                 "new answer about an old day, not a restore.")
    else:
        cost += (" Every row is recomputed from the rows underneath it, which this "
                 "drop does not touch.")

    return {
        "table": ref,
        "rows": int(info.rows) if info else 0,
        "columns": [c for c, _ in (info.columns if info else [])],
        "writers": writers,
        "rebuild": _rebuild(writers),
        "cost": cost,
        "dropped": False,
        "next": "call again with confirm to drop it, then rebuild it",
    }


def drop(store: Store, project: Project, ref: str) -> dict[str, Any]:
    """Drop one declared table, inside one job in the run log.

    The rows that go are the rows `preview` counted, read once and acted on
    once, so the number a person was shown is the number that went.
    """
    plan = preview(store, project, ref)

    job_id = store.open_job(ref, "removal", _now(), None)
    execution_id = store.start_execution(job_id, ref, "removal", [ref], None)
    try:
        rows = store.drop(ref)
    except Exception as exc:
        store.end_execution(execution_id, "failed", 0, f"{type(exc).__name__}: {exc}")
        raise

    store.end_execution(execution_id, "ok", int(rows))
    store.event("warn", ref, f"dropped table {ref} ({int(rows):,} rows)")

    return {**plan, "rows": int(rows), "dropped": True,
            "job": job_id, "execution": execution_id,
            "next": f"the table is gone; {plan['rebuild']} writes it again"}
