"""Running one job -- an ingestion poll, or a transform.

**A job is one definition for one exact datetime, and an execution is one attempt
at it.** Every execution writes a row before it starts and after it ends, so
anything asking what happened is reading history rather than being told a story.
Three attempts at the 07:00 poll are one job and three executions, which is what
makes *"did the 07:00 poll succeed?"* a question with an object to ask.

An ad-hoc call opens a job too, with no schedule behind it. That is the honest
record of a hand-triggered pass, and it is first-class rather than an exception.
"""

from __future__ import annotations

import contextlib
import importlib.util
import json
import random
import re
import traceback
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from qanat import connectors, cross_section
from qanat.context import Context
from qanat.models import (
    Definition,
    IngestionJobDefinition,
    Project,
    TransformJobDefinition,
)
from qanat.store import Store, phys

_VAR = re.compile(r"\$\{([a-zA-Z0-9_]+)\}")


def _record_applied(store: Store, root: Path, definition: Definition) -> None:
    """What this definition looked like the last time it worked -- the basis
    `qanat plan` compares against, and the version a row's lineage resolves to.
    Written only on success, so a failed execution never becomes the thing a
    later change is measured from."""
    from qanat.plan import definition_spec, digest

    spec = definition_spec(definition, root)
    store.set_state(definition.id, digest(spec), json.dumps(spec, sort_keys=True))


def _open(store: Store, definition: Definition, kind: str, targets: list[str],
          root: Path, scheduled_for: Any = None,
          schedule_id: str | None = None,
          only_documents: Sequence[str] | None = None) -> tuple[int, int]:
    """The job for this instant, and a fresh execution of it.

    `scheduled_for` unset means now, which is the ad-hoc path: each call is its
    own job. The scheduler passes the cron instant instead, so firing the same
    instant twice adds an attempt to the job that is already there.

    **The digest is taken here, before anything runs**, and handed to the
    attempt. `_record_applied` writes the version table on success only -- which
    is right for "what is the basis of the next comparison" and wrong for "what
    wrote this row", because a failed attempt still wrote the rows it got to.
    """
    from qanat.plan import definition_spec, digest

    when = scheduled_for if scheduled_for is not None else datetime.now(timezone.utc).replace(tzinfo=None)
    job_id = store.open_job(definition.id, kind, when, schedule_id)
    version = digest(definition_spec(definition, root))
    execution = store.start_execution(job_id, definition.id, kind, targets, version)
    if only_documents is not None:
        # **What this execution covered.** A pass used to cover everything, so the
        # question did not arise; now "when were this filing's facts parsed?" is
        # answerable only if the narrower passes say what they were for.
        store.event("info", definition.id,
                    f"scoped to {len(only_documents)} filing(s): "
                    f"{', '.join(str(d) for d in list(only_documents)[:20])}"
                    f"{' …' if len(only_documents) > 20 else ''}")
    return job_id, execution


@dataclass
class RunResult:
    definition_id: str
    status: str
    rows: int = 0
    error: str | None = None
    targets: tuple[str, ...] = ()
    #: Which job this was an execution of, and which execution. Carried out so a
    #: caller can hand a row's provenance back to `lineage` without a second read.
    job_id: int | None = None
    execution_id: int | None = None
    #: The filings this execution covered, or None for every filing held. Carried
    #: per result because a `pending` pass gives each transform its own scope, so
    #: one number on the whole pass could only be wrong about some of them.
    only_documents: tuple[str, ...] | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"


# ------------------------------------------------------------------- ingestion
def run_ingestion(store: Store, project: Project, root: Path,
                  src: IngestionJobDefinition, scheduled_for: Any = None,
                  schedule_id: str | None = None) -> RunResult:
    job_id, execution = _open(store, src, "ingestion", [src.ref], root,
                              scheduled_for, schedule_id)
    try:
        # What is the newest row this table already holds? An adapter that can
        # fetch incrementally uses it to ask only for what came after.
        since = None
        if store.exists(src.ref):
            with contextlib.suppress(Exception):
                since = store.max_time(src.ref, project.time_columns.get(src.ref))
        df = connectors.fetch(
            src, root, on_warn=lambda m: store.event("warn", src.id, m), since=since
        )
        if df is None or df.empty:
            # An empty answer leaves the table alone. It used to clear it in replace
            # mode, which was correct for that mode and is the reason the mode is
            # gone: the rows an ingestion job landed are the ones nothing else can rebuild,
            # so a poll that returns nothing says "nothing new", never "there was
            # nothing".
            _record_applied(store, root, src)
            store.event("warn", src.id, "the connector returned no rows")
            store.end_execution(execution, "ok", 0)
            return RunResult(src.id, "ok", 0, targets=(src.ref,),
                             job_id=job_id, execution_id=execution)
        rows = store.write(src.ref, df, mode=src.mode, key=src.key)
        _record_applied(store, root, src)
        store.event("ok", src.id, f"landed {rows:,} rows in {src.ref}")
        store.end_execution(execution, "ok", rows)
        return RunResult(src.id, "ok", rows, targets=(src.ref,),
                         job_id=job_id, execution_id=execution)
    except Exception as exc:  # noqa: BLE001 -- one failing job must not stop the loop
        msg = f"{type(exc).__name__}: {exc}"
        store.event("error", src.id, msg)
        store.end_execution(execution, "failed", 0, msg)
        return RunResult(src.id, "failed", 0, msg, (src.ref,),
                         job_id=job_id, execution_id=execution)
    except BaseException as exc:
        # `sys.exit()` or Ctrl-C. Not an Exception, so it used to skip the close and
        # leave the row saying `running` for ever. Record it, then let it through.
        store.event("error", src.id, f"interrupted -- {type(exc).__name__}"[:400])
        store.end_execution(execution, "interrupted", 0, str(exc)[:2000])
        raise


# ------------------------------------------------------------------ transforms
def _load_module(path: Path):
    spec = importlib.util.spec_from_file_location(f"qanat_transform_{path.stem}", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot import transform script {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _seed(seed: int | None) -> None:
    """Pin every generator a transform might reach for, so a screen repeats."""
    if seed is None:
        return
    random.seed(seed)
    try:
        import numpy as np

        np.random.seed(seed % (2**32))
    except ImportError:  # pragma: no cover -- numpy is a dependency, but do not require it here
        pass


def _run_sql(store: Store, ctx: Context, transform: TransformJobDefinition, script: Path) -> int:
    if ctx.only_documents is not None:
        # The scope is applied in `ctx.read`, and a SQL script does not call it:
        # it names its inputs itself. Narrowing it would mean rewriting somebody
        # else's query, so this is refused rather than silently run whole.
        raise ValueError(
            f"transform '{transform.id}' is a SQL script ({script.name}), so a pass over "
            f"named filings cannot narrow what it reads. Run it unscoped, or write it as a "
            f"Python transform that reads through `ctx.read`")
    sql = script.read_text()
    names: dict[str, Any] = {**transform.options}
    if ctx.as_of:
        names["as_of"] = ctx.as_of
    sql = _VAR.sub(lambda m: str(names.get(m.group(1), m.group(0))), sql)
    try:
        body = sql.strip().rstrip(";")
        if cross_section.declared(transform):
            # **A cross-sectional formula is not run once.** Its value is a
            # position in a whole date's cross-section, so running it over the
            # table as it stands lets a peer figure that was not public yet into
            # a row that claims to have been knowable before it. One pass per
            # day an input became public instead; see `qanat.cross_section`.
            return cross_section.run(store, transform, body)
        if transform.key:
            # A keyed transform adds rows and never replaces one. See
            # `TransformJobDefinition.key`.
            return store.sql_append(transform.writes[0], body, transform.key)
        return store.sql_into(transform.writes[0], body)
    finally:
        pass


def _run_python(store: Store, ctx: Context, transform: TransformJobDefinition, script: Path) -> int:
    mod = _load_module(script)
    if not hasattr(mod, "run"):
        raise AttributeError(f"{script.name} must define run(ctx)")
    out = mod.run(ctx)

    if isinstance(out, pd.DataFrame):
        if len(transform.writes) != 1:
            raise ValueError(
                f"transform '{transform.id}' writes {len(transform.writes)} tables, so run(ctx) must return "
                "a dict of {table: dataframe}"
            )
        out = {transform.writes[0]: out}
    if not isinstance(out, dict):
        raise TypeError(f"transform '{transform.id}': run(ctx) must return a DataFrame or a dict of them")

    total = 0
    declared = {w.partition(".")[2]: w for w in transform.writes}
    # Check the whole set before writing any of it. Validating as we went meant a
    # transform that failed halfway left the tables it had already written, so the graph
    # was half updated while the transform was marked failed.
    unknown = [k for k in out if k not in transform.writes and k not in declared]
    if unknown:
        raise KeyError(
            f"transform '{transform.id}' returned '{unknown[0]}', which it did not declare in writes "
            f"({', '.join(transform.writes)})"
        )
    missing_up_front = set(transform.writes) - {k if k in transform.writes else declared.get(k) for k in out}
    if missing_up_front:
        raise ValueError(
            f"transform '{transform.id}' declared but did not write: {', '.join(sorted(missing_up_front))}"
        )
    for key, df in out.items():
        ref = key if key in transform.writes else declared.get(key)
        if ref is None:
            raise KeyError(
                f"transform '{transform.id}' returned '{key}', which it did not declare in writes "
                f"({', '.join(transform.writes)})"
            )
        if ctx.only_documents is not None and not transform.key:
            # **A scoped pass may not rebuild the table.** `replace` would write
            # it from the rows of the filings in scope, so every other filing's
            # rows would be rewritten -- which is the thing the scope exists to
            # stop. Replace only the scoped documents' rows and leave the rest
            # untouched.
            total += store.replace_rows_for(ref, df, "document", ctx.only_documents)
            continue
        total += store.write(ref, df, mode="append" if transform.key else "replace",
                             key=transform.key)
    return total


def _check_lookahead(store: Store, project: Project, transform: TransformJobDefinition,
                     as_of: str, execution: int | None = None) -> None:
    """A screened transform may not write a row stamped after the moment it ran.

    The as-of views already keep the future out of what a transform reads. This catches
    the other way in -- a transform that built a timestamp itself, or read around the
    views with raw SQL -- and it fails the transform rather than warning, because a
    number computed from the future is worse than no number.

    **Asked of the rows this execution wrote, not of the table.** A keyed table is
    never rewritten, so one filled by an ordinary run keeps those rows forever --
    and asking the table would accuse every later as-of run of having written
    them. Measured on the leak battery: a metric table filled normally failed
    every screened run after it.
    """
    import pandas as pd

    cut = pd.Timestamp(as_of)
    for ref in transform.writes:
        col = store.time_column(ref, project.time_columns.get(ref))
        if col is None:
            # Nothing to check against: this table has no clock, so the as-of views
            # do not filter it either. Silence made the guard look wider than it is.
            store.event("warn", transform.id, (
                f"{ref} has no time column, so it was not checked for lookahead and the "
                f"as-of views do not filter it. Set time_columns['{ref}'] if a column "
                f"there carries the date under another name"
            ))
            continue
        newest = (store.max_time_written_by(ref, execution, project.time_columns.get(ref))
                  if execution is not None
                  else store.max_time(ref, project.time_columns.get(ref)))
        if newest is None:
            continue
        if pd.Timestamp(newest) > cut:
            raise ValueError(
                f"lookahead: '{transform.id}' wrote {ref} with {col} = {newest}, "
                f"which is after the as-of date {as_of}"
            )


def run_transform(
    store: Store,
    project: Project,
    root: Path,
    transform: TransformJobDefinition,
    as_of: str | None = None,
    seed: int | None = None,
    scheduled_for: Any = None,
    schedule_id: str | None = None,
    only_documents: Sequence[str] | None = None,
) -> RunResult:
    """One transform, now, over every filing held or over the ones named.

    **`only_documents` is the ad-hoc path and nothing else reaches it.** A
    schedule fires `run_definition` with no scope, so the clock always runs the
    whole pass -- which is what keeps `replace_rows_for` out of the cadence's
    reach. The scope is recorded on the execution, so *"when were this filing's
    facts parsed?"* has one answer rather than one per pass.
    """
    if only_documents is not None and as_of:
        raise ValueError(
            f"transform '{transform.id}': a screen reads the whole graph as it stood on a "
            "day, so it cannot be narrowed to named filings. Drop one of as_of and "
            "only_documents")
    job_id, execution = _open(store, transform, "transform", list(transform.writes),
                              root, scheduled_for, schedule_id,
                              only_documents=only_documents)
    ctx = Context(store, project, root, transform, as_of=as_of,
                  only_documents=only_documents)
    scoped = ctx.only_documents
    script = root / transform.script
    try:
        missing = [r for r in transform.reads if not store.exists(r)]
        if missing:
            raise LookupError(f"upstream table(s) not there yet: {', '.join(missing)}")

        _seed(seed)
        rows = (
            _run_sql(store, ctx, transform, script)
            if script.suffix == ".sql"
            else _run_python(store, ctx, transform, script)
        )
        if as_of:
            _check_lookahead(store, project, transform, as_of, execution)
        _record_applied(store, root, transform)
        store.event("ok", transform.id, f"wrote {rows:,} rows to {', '.join(transform.writes)}")
        store.end_execution(execution, "ok", rows)
        return RunResult(transform.id, "ok", rows, targets=tuple(transform.writes),
                         job_id=job_id, execution_id=execution,
                         only_documents=scoped)
    except Exception as exc:  # noqa: BLE001
        msg = f"{type(exc).__name__}: {exc}"
        store.event("error", transform.id, msg.splitlines()[0][:400])
        store.end_execution(execution, "failed", 0, traceback.format_exc(limit=3)[:2000])
        return RunResult(transform.id, "failed", 0, msg, tuple(transform.writes),
                         job_id=job_id, execution_id=execution,
                         only_documents=scoped)
    except BaseException as exc:
        # `sys.exit()` in a script, or Ctrl-C. These are not Exceptions, so they used
        # to sail past the close and leave the row saying `running` for ever, and
        # every later reader believed it. Record, then re-raise.
        msg = f"{type(exc).__name__}: {exc}"
        store.event("error", transform.id, f"interrupted -- {msg}"[:400])
        store.end_execution(execution, "interrupted", 0, msg[:2000])
        raise


# ------------------------------------------------------------------- the graph
def order(project: Project) -> list[TransformJobDefinition]:
    """Transforms, sorted so each one runs after everything it reads."""
    remaining = list(project.transform_job_definitions)
    produced = {d.ref for d in project.ingestion_job_definitions}
    out: list[TransformJobDefinition] = []
    while remaining:
        ready = [s for s in remaining if all(r in produced for r in s.reads)]
        if not ready:
            out.extend(remaining)  # a cycle; `qanat check` is what reports it
            break
        for s in ready:
            out.append(s)
            produced.update(s.writes)
            remaining.remove(s)
    return out


def run_definition(
    store: Store,
    project: Project,
    root: Path,
    definition_id: str,
    as_of: str | None = None,
    seed: int | None = None,
    scheduled_for: Any = None,
    schedule_id: str | None = None,
    only_documents: Sequence[str] | None = None,
) -> RunResult:
    """One definition, now. Either kind -- the definition says which it is.

    **`as_of` opens the as-of views here too, and nests.** `runner.run` opened
    them and this did not, so the same argument meant two different things
    depending on which door a caller took: called directly, a cross-sectional
    transform read the whole table, ran a bound later than `as_of`, landed rows
    stamped with it and only then failed the look-ahead check. A caller that
    opened the views already (which `runner.run` does) keeps ownership of
    closing them -- `store.as_of` is the flag, so the inner call leaves them up.
    """
    definition = project.definition(definition_id)
    if definition is None:
        raise KeyError(f"no job definition called '{definition_id}'")
    if isinstance(definition, IngestionJobDefinition):
        if as_of:
            raise ValueError(
                f"'{definition_id}' is an ingestion job. A screen reads what already "
                "landed; it never polls the outside world again"
            )
        if only_documents is not None:
            raise ValueError(
                f"'{definition_id}' is an ingestion job, and a scope of documents is "
                "about what to transform. Name a transform, or drop the scope")
        return run_ingestion(store, project, root, definition,
                             scheduled_for=scheduled_for, schedule_id=schedule_id)
    mine = bool(as_of) and store.as_of is None
    if as_of and mine:
        store.open_pit(as_of, project.time_columns)
    try:
        return run_transform(store, project, root, definition, as_of=as_of, seed=seed,
                             scheduled_for=scheduled_for, schedule_id=schedule_id,
                             only_documents=only_documents)
    finally:
        if mine:
            store.close_pit()


#: What a transform is *for*, worked out from the table it writes. The project
#: names its own corpus tables, so nothing here guesses: `corpus.facts` makes a
#: transform the facts job and `corpus.spans` makes it the sections job.
def _what_it_is(project: Project, transform: TransformJobDefinition) -> tuple[str, str | None]:
    corpus = project.corpus
    writes = set(transform.writes)
    for which, kind in (("facts", "facts"), ("spans", "sections")):
        ref = (getattr(corpus, which, "") or "") if corpus else ""
        if ref and ref in writes:
            return kind, None
    for mid in project.metric_ids():
        if project.metric_ref(mid) in writes:
            return "metric", mid
    return "other", None


def _scopable(root: Path, transform: TransformJobDefinition) -> bool:
    """Can this transform be narrowed to named filings?

    **Only a Python transform can**, because the scope is applied in `ctx.read`
    and a SQL script names its own inputs. Asked here rather than discovered
    halfway through a pass: a person pressing *run what is missing* must not get
    an error because of how somebody wrote a transform.
    """
    return (root / transform.script).suffix != ".sql"


def _plan(store: Store, project: Project, root: Path, documents: Sequence[str] | None,
          pending: bool) -> tuple[dict[str, list[str] | None], dict[str, str], dict[str, Any]]:
    """Which transforms run this pass, over what, and why the rest do not.

    **Three kinds of answer, because a transform is one of three things.** The
    document parsers take a scope. A metric cannot: its rows are keyed by subject
    and date, nothing in one names a filing, and its formula aggregates a filer's
    history -- so narrowing its input would change its answer rather than narrow
    it. It is keyed, so it already adds and replaces by key and leaves every other
    row alone, and running it whole is a SQL aggregate rather than a re-parse.
    Anything else runs when a table it reads moved in this pass.
    """
    scope: dict[str, list[str] | None] = {}
    skip: dict[str, str] = {}
    counts: dict[str, Any] = {}
    if not pending:
        asked = None if documents is None else [str(d) for d in documents]
        for s in project.transform_job_definitions:
            kind, _mid = _what_it_is(project, s)
            scope[s.id] = asked if kind in ("facts", "sections") else None
        return scope, skip, counts
    # **A transform that cannot be narrowed runs whole, and the answer says so.**
    # `pending` is a request to do what is missing, not a request to do it in a
    # particular way, so a SQL parser doing it the only way it can is the right
    # outcome -- unlike an explicitly named scope, which is refused because the
    # caller asked for something that cannot be honoured.
    whole: set[str] = set()

    from qanat.catalog import pending as what_is_left

    left = what_is_left(store, project)
    counts = dict(left["counts"])
    rows = left["filings"]
    want = {
        "facts": [r["document"] for r in rows if r.get("facts")],
        "sections": [r["document"] for r in rows if r.get("sections")],
    }
    # **A metric runs when it is stale, not when some filing has no value.**
    # Asking the per-filing question here is what let an older filing's facts
    # land while the metric was skipped -- and the row it should have written
    # was then missing for good, because nothing re-runs a transform that
    # reported `ok`. Staleness is read off the run log, so it catches a filing
    # backfilled into the middle of a range, which a comparison of row dates
    # cannot. Anything that is neither parser nor metric takes the same rule.
    behind = set(left.get("stale") or [])
    for s in project.transform_job_definitions:
        kind, _mid = _what_it_is(project, s)
        if kind in ("facts", "sections"):
            if not want[kind]:
                skip[s.id] = f"no filing is missing {kind}"
            elif _scopable(root, s):
                scope[s.id] = want[kind]
            else:
                scope[s.id] = None
                whole.add(s.id)
        elif s.id in behind:
            scope[s.id] = None
        else:
            # Not stale now. A transform earlier in this pass may still write
            # something it reads, and the loop revives it if one does.
            scope[s.id] = None
            skip[s.id] = "nothing it reads has moved since it last ran"
    counts["ran_whole"] = sorted(whole)
    return scope, skip, counts


def run_all(
    store: Store,
    project: Project,
    root: Path,
    as_of: str | None = None,
    seed: int | None = None,
    ingest: bool = True,
    only: set[str] | None = None,
    on_job: Any = None,
    documents: Sequence[str] | None = None,
    pending: bool = False,
    on_skip: Any = None,
    on_whole: Any = None,
) -> list[RunResult]:
    """Every ingestion job, then every transform in dependency order. One pass.

    A screen passes `ingest=False`: the raw tables are the record of what arrived,
    and re-polling a live feed during a screen would overwrite the very history
    being measured.

    **`pending=True` makes it a pass over what is missing rather than over
    everything**, and it polls nothing for the same reason a screen does not: the
    question is *transform the filings I have*, not *go and look for more*. A
    transform with nothing missing is not run at all and is reported through
    `on_skip` -- it gets no execution, because an execution that did nothing is
    the noise this exists to remove.
    """
    results: list[RunResult] = []
    scope, skip, counts = _plan(store, project, root, documents, pending)
    for tid in counts.get("ran_whole", []):
        if on_whole:
            on_whole(tid)
    #: Tables something wrote in this pass. **A plan is made before anything
    #: runs**, so a transform it saw nothing for can still be revived by an
    #: earlier transform in the same pass writing one of its inputs. That is why
    #: the skips are reported at the end and not here: a transform that ran must
    #: not also be listed as skipped.
    moved: set[str] = set()
    if ingest:
        for d in project.ingestion_job_definitions:
            results.append(run_ingestion(store, project, root, d))
            moved.update(results[-1].targets)
            if on_job:
                on_job(results[-1])
    # Tables whose writer failed this pass. A transform reading one of them would
    # recompute from the last good version, report `ok`, and stamp itself as applied
    # -- so one vendor failure left a store that looked green everywhere with
    # mixed-vintage data underneath.
    broken: set[str] = {w for r in results if not r.ok for w in r.targets}
    for transform in order(project):
        if only is not None and transform.id not in only:
            continue
        if transform.id in skip:
            # Planned as having nothing to do -- unless a transform earlier in
            # this pass wrote one of its inputs, which the plan could not know
            # in advance. That is how a metric runs in the same press that
            # parses the facts it reads.
            if not (pending and (set(transform.reads) & moved)):
                continue
            skip.pop(transform.id, None)
        stale_inputs = sorted(set(transform.reads) & broken)
        if stale_inputs:
            store.event("warn", transform.id,
                        f"skipped -- {', '.join(stale_inputs)} did not refresh this pass")
            results.append(RunResult(transform.id, "skipped", 0,
                                     f"upstream did not refresh: {', '.join(stale_inputs)}",
                                     tuple(transform.writes)))
            broken.update(transform.writes)
            if on_job:
                on_job(results[-1])
            continue
        results.append(
            run_transform(store, project, root, transform, as_of=as_of, seed=seed,
                          only_documents=scope.get(transform.id))
        )
        if not results[-1].ok:
            broken.update(results[-1].targets)
        else:
            moved.update(results[-1].targets)
        if on_job:
            on_job(results[-1])
    # Whatever the plan passed over and the pass never revived.
    for tid, why in skip.items():
        if on_skip:
            on_skip(tid, why)
    return results


__all__ = ["RunResult", "order", "phys", "run_all", "run_definition", "run_ingestion",
           "run_transform"]


#: What a caller may ask for by name instead of by definition id. A page knows it
#: wants *this filing's facts*; which transform writes the facts table is the
#: project's business and not the page's.
KINDS = {"facts": "facts", "sections": "sections", "metrics": "metric"}


def definitions_for(project: Project, kind: str) -> list[str]:
    """Which transforms are the facts job, the sections job, or the metrics."""
    if kind not in KINDS:
        raise ValueError(
            f"'{kind}' is not a kind of transform. Ask for one of "
            f"{', '.join(sorted(KINDS))}, or name a definition")
    want = KINDS[kind]
    ids = [s.id for s in project.transform_job_definitions
           if _what_it_is(project, s)[0] == want]
    if not ids:
        line = ("add a `metrics` stage and define one" if kind == "metrics" else
                f"add `corpus: {{{'facts' if kind == 'facts' else 'spans'}: "
                f"<stage.table>}}` to qanat.yaml, and a transform writing it")
        raise ValueError(f"this project has no transform writing its {kind}: {line}")
    return ids


def run(store: Store, project: Project, root: Path, *, definition: str | None = None,
        as_of: str | None = None, seed: int | None = None,
        ingest: bool = True, documents: Sequence[str] | None = None,
        pending: bool = False, kind: str | None = None) -> dict[str, Any]:
    """One pass, as both doors report it: the whole graph or one definition.

    With `as_of`, a single point-in-time pass and no ingestion -- re-polling a
    feed during a pass over the past would overwrite the history being read.
    `ingest=False` runs the transforms over what has already landed, which is what
    a person means by *transform the filings I just took*.

    **Three widths, and the widest is still the default.** No scope is every
    transform over every filing held, unchanged, and that is the deliberate
    re-parse the stored bytes exist for. `documents` narrows the parsers to the
    filings named. `pending=True` works the scope out instead: each parser gets
    the filings missing its output, a metric runs when some filing has no value,
    and a transform with nothing missing is not run at all.

    **`pending` polls nothing**, for the same reason a screen does not: the
    question is *transform the filings I have*.
    """
    if pending and documents is not None:
        raise ValueError(
            "pass either `pending` or `documents`, not both: `pending` works out the "
            "scope and `documents` states it")
    if kind and definition:
        raise ValueError(
            "pass either `kind` or `definition`, not both: `kind` is which job, and "
            "the project says which definition that is")
    if kind and pending:
        raise ValueError("pass either `kind` or `pending`, not both")
    if as_of and (documents is not None or pending):
        raise ValueError(
            "a screen reads the whole graph as it stood on a day, so it cannot be "
            "narrowed to named filings. Drop one of as_of and the scope")
    if pending:
        ingest = False
    if documents is not None and not len(documents):
        # An empty scope is not an absent one. Falling through to the whole
        # project here would turn "nothing was pending" into a full re-parse.
        return {"as_of": as_of, "ok": True, "results": [], "skipped": [],
                "scoped_to": [], "note": "no filings were named, so nothing ran"}
    only, note = None, None
    #: Transforms that could not be narrowed and so did the whole corpus. Said,
    #: because the caller asked for a pass over what is missing and got more.
    whole: list[str] = []
    if kind:
        only = set(definitions_for(project, kind))
        ingest = False
        if kind != "metrics" and documents is not None:
            # A page shows this control because something is missing; it must not
            # then hand the person an error about how a transform was written.
            cannot = sorted(s.id for s in project.transform_job_definitions
                            if s.id in only and not _scopable(root, s))
            if cannot:
                whole.extend(cannot)
                documents = None
        if kind == "metrics" and documents is not None:
            # **A metric reads facts, so this call can be impossible.** Asked for
            # a filing whose facts are not parsed, the formula runs over rows
            # that are not there: `ok`, no rows, nothing changed. A green answer
            # and no change is worse than a refusal, so it is a refusal.
            from qanat.catalog import pending as what_is_left

            by_doc = {r["document"]: r for r in what_is_left(store, project)["filings"]}
            named = [str(d) for d in documents]
            stuck = [(d, (by_doc.get(d, {}).get("blocked") or {}).get("metrics"))
                     for d in named]
            stuck = [(d, why) for d, why in stuck if why]
            if len(stuck) == len(named) and named:
                one, why = stuck[0]
                raise ValueError(
                    f"{why} for {one}, so a metric has nothing to read for it. "
                    f"Run the facts transform for it first, or run everything that "
                    f"is pending, which does them in order")
            # **A metric row is keyed by subject and date and names no filing**, and
            # its formula aggregates a filer's history -- so narrowing its input
            # would change its answer rather than narrow it. It is keyed, so it
            # replaces by key and leaves every other row alone. Said, not hidden.
            note = ("a metric is keyed by subject and date, so the metric "
                    "transforms ran whole rather than for the filing named")
            documents = None
    if as_of:
        store.open_pit(as_of, project.time_columns)
    skipped: list[dict[str, str]] = []
    try:
        if definition:
            results = [run_definition(store, project, root, definition,
                                      as_of=as_of, seed=seed,
                                      only_documents=documents)]
        else:
            results = run_all(store, project, root, as_of=as_of, seed=seed,
                              ingest=ingest and not as_of, only=only,
                              documents=documents, pending=pending,
                              on_skip=lambda tid, why: skipped.append(
                                  {"definition": tid, "why": why}),
                              on_whole=whole.append)
    finally:
        if as_of:
            store.close_pit()
    out = {
        "as_of": as_of,
        "ok": all(r.ok for r in results),
        # `job` and `execution` ride out, because a caller that just landed rows
        # and wants to know where they came from should not have to search a log
        # for them.
        "results": [{"definition": r.definition_id, "status": r.status, "rows": r.rows,
                     "wrote": list(r.targets), "job": r.job_id,
                     "execution": r.execution_id, "error": r.error,
                     # What this one covered. None is every filing held.
                     "scoped_to": (None if r.only_documents is None
                                   else list(r.only_documents))} for r in results],
        # What was not run, and why. A pass that did nothing says so here rather
        # than returning an empty list a caller has to interpret.
        "skipped": skipped,
        "scoped_to": None if documents is None else [str(d) for d in documents],
    }
    if whole:
        out["ran_whole"] = whole
        note = (f"{', '.join(whole)} is a SQL transform, so it could not be narrowed "
                f"to the filings that are missing output and ran over every filing held")
    if note:
        out["note"] = note
    if not results:
        out["note"] = ("nothing was pending" if pending
                       else "no transform ran in this pass")
    return out
