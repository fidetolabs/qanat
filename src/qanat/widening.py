"""Widening one held table to match the code that now writes it.

**This module exists because a correct refusal had no way past it.** An append
whose incoming columns do not match the table it lands in is refused, and that
refusal is the fix from `an-append-writes-a-new-column-into-a-void`: before it,
the column was dropped and the pass reported `ok`. But a project whose
`raw.documents` was written before the engine's two provenance columns existed
then has **every** future ingest refused -- the incoming rows carry
`_qanat_execution` and `_qanat_written`, the table does not, and nothing on the
surface could close that difference. Reads were perfect and writes were frozen,
and the only shape that obviously cleared it -- dropping `raw.documents` --
takes the corpus with it. See
`internal issue: a-project-ingested-before-the-provenance-columns-can-never-ingest-again.md`.

**What this adds is the forward path, and it is narrow by design.**

*It is explicit.* Never automatic, never inside an ingest. An ingest that
widened the table it was about to write would be a schema change arriving as a
side effect of a scheduled poll, which is the shape
`data-once-served-is-never-replaced-automatically` refuses -- the word doing the
work there is *automatically*. So this is a verb, with the same show-then-act
shape as `drop_table` and `remove_filing`: called without `confirm` it reports
exactly which columns it would add and changes nothing.

*It adds provenance and only provenance.* The engine's own columns are the only
ones whose value for an older row is honestly nothing: null in
`_qanat_execution` means **this project recorded no execution when that row
landed**, which is true, and `_engine_cols` already reads a table that lacks
them that way. A data column is the opposite case -- a null there reads as *the
filing said nothing* when the filing said plenty -- so a difference that
includes one is refused and sent to `drop_table`, which rebuilds. A column that
disappeared, a column whose type moved and a rename are refused for the same
reason: none of them can be closed by adding anything.

*Nothing is backfilled.* Not an execution id, not a timestamp. A fabricated
provenance value is a false claim about where a number came from, and
this project's fidelity rule holds that a hole which reports itself as unknown
beats a guess that does not.

*It is idempotent.* Run twice and the second call adds nothing and says so,
because the second call finds the columns already there.

A widening is a job in the run log, for the same reason a drop and a removal
are: it is a thing that happened to the data, and `jobs.yaml` never learns
about it.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from qanat.models import Project
from qanat.store import ENGINE_COL_TYPE, ENGINE_COLS, Gap, Store, shape_gap


class WidenError(ValueError):
    """A widening that cannot be done, said in a sentence a person can act on."""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _declared(project: Project, ref: str) -> list[str]:
    """The columns this project says the table must carry, by name.

    Its key -- the columns that identify one row -- and its clock. Both are
    written down in the project rather than inferred, and both are columns the
    current writer lands, so a table missing one of them is not a table a
    widening can make writable. That is the *disappeared column* case, and it is
    the one this function exists to let the preview see.
    """
    want: list[str] = []
    for d in project.definitions:
        if ref in d.writes:
            want.extend(k for k in (d.key or []) if k)
    clock = (project.time_columns or {}).get(ref)
    if clock:
        want.append(str(clock))
    return list(dict.fromkeys(want))


def _checked(store: Store, project: Project, ref: str) -> list[str]:
    """The definitions that write `ref`, or the refusal that stops the widening."""
    writers = project.writers()
    if ref not in writers:
        known = ", ".join(sorted(writers)) or "(none)"
        raise WidenError(
            f"this project declares no table '{ref}'. It declares: {known}. "
            f"A table in the store that no definition writes is an orphan, and "
            f"widening one would make a shape nothing is going to write to: "
            f"preview_changes with prune lists those and drops them.")

    if not store.exists(ref):
        raise WidenError(
            f"this project declares '{ref}' and the store holds no such table, "
            f"so there is nothing to widen. A table written from here carries "
            f"the provenance columns already: run the definition that writes it "
            f"({', '.join(writers[ref])}).")

    return list(writers[ref])


def gap_for(store: Store, project: Project, ref: str) -> tuple[Gap, dict[str, str]]:
    """The difference between the held table and what the engine now writes to it.

    The arriving shape is the table's **own** data columns, kept at the types it
    holds them at, plus the engine's two columns at the one type they are, plus
    every column the project declares for this table. That last part is what
    makes a real refusal possible: a held table missing its own declared key or
    clock column is missing a *data* column, so the difference is not a
    widening, and saying so is more use than adding two provenance columns to a
    table that still cannot be appended to.
    """
    have = store.column_types(ref)
    arriving = {c: t for c, t in have.items() if c not in ENGINE_COLS}
    for col in ENGINE_COLS:
        arriving[col] = ENGINE_COL_TYPE
    for col in _declared(project, ref):
        # Presence, not type: the project says the column's name and the rows
        # say its type, so comparing a type here would be comparing an invention.
        arriving.setdefault(col, "")
    return shape_gap(have, arriving), have


def preview(store: Store, project: Project, ref: str) -> dict[str, Any]:
    """What widening this table would add, and what it would not touch. **Adds nothing.**

    The same show-then-act shape `drop_table` and `remove_filing` use: the thing
    shown is read by the call that would act on it. Refuses here rather than at
    the act, so a caller finds out before asking a user to confirm.
    """
    writers = _checked(store, project, ref)
    gap, have = gap_for(store, project, ref)
    info = store.table_info(ref)
    rows = int(info.rows) if info else 0

    if gap.matched:
        return {
            "table": ref, "rows": rows, "columns": list(have),
            "writers": writers, "add": [], "widened": False,
            "already": True,
            "cost": "nothing to add: this table already carries "
                    f"{' and '.join(ENGINE_COLS)}, so the current writer can "
                    f"append to it as it stands.",
            "next": "nothing to do. If an append is still refused, the "
                    "difference is not this one -- read the refusal again",
        }

    if not gap.is_widening:
        raise WidenError(
            f"'{ref}' cannot be widened: {gap.why_not()}. Widening adds "
            f"provenance columns to the rows that are there, and that is the "
            f"only difference it can close honestly. A table whose data columns "
            f"have moved has to be rebuilt instead: drop_table, then "
            f"run_project with definition='{writers[0]}'."
        )

    return {
        "table": ref,
        "rows": rows,
        "columns": list(have),
        "writers": writers,
        "add": list(gap.added),
        "widened": False,
        "cost": (
            f"The {rows:,} row(s) already in this table keep every value they "
            f"have, and read null in {' and '.join(gap.added)}. Null there is "
            f"the honest answer -- this project recorded no execution when "
            f"those rows landed -- and nothing is backfilled: an invented "
            f"execution id or write time would be a false claim about where a "
            f"row came from. Rows written after this carry the real values."
        ),
        "next": "call again with confirm to add them, then the ingest or the "
                "pass that was refused goes through unchanged",
    }


def widen(store: Store, project: Project, ref: str) -> dict[str, Any]:
    """Add the provenance columns this table is missing, inside one job in the run log.

    The columns that go on are the columns `preview` named, read once and acted
    on once, so what a person was shown is what happened. **A second call adds
    nothing** and comes back saying the table already carries them, which is the
    whole of what idempotent means here.
    """
    plan = preview(store, project, ref)
    if plan.get("already"):
        return {**plan, "added": [], "widened": False}

    job_id = store.open_job(ref, "migration", _now(), None)
    execution_id = store.start_execution(job_id, ref, "migration", [ref], None)
    try:
        added = store.add_provenance_columns(ref)
    except Exception as exc:
        store.end_execution(execution_id, "failed", 0, f"{type(exc).__name__}: {exc}")
        raise

    # Zero rows written, and that is the point: the rows were not rewritten.
    store.end_execution(execution_id, "ok", 0)
    store.event("warn", ref, (
        f"widened {ref}: added {', '.join(added)} -- the "
        f"{int(plan['rows']):,} row(s) already there read null in them, because "
        f"this project recorded no provenance when they landed"))

    return {**plan, "added": added, "widened": bool(added),
            "columns": list(store.column_types(ref)),
            "job": job_id, "execution": execution_id,
            "next": f"{ref} now matches what the engine writes; the ingest or "
                    f"the pass that was refused goes through unchanged"}
