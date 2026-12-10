"""What a project holds: its tables and the definitions that fill them.

**Moved out of `mcp.py`** so the answer lives once, below the tools. The
handlers behind `list_tables`, `describe_table`, `sample_table`, `trace_table`
and `list_definitions` worked these out inline -- the freshness check in
particular, which is the one thing that says a metric is a week behind -- and
anything else needing the same answer would have had to copy it. Two copies
drift, so the logic lives here and every tool calls it.
"""

from __future__ import annotations

import contextlib
import json
from typing import Any

from qanat.models import Project
from qanat.store import Store


class CatalogError(Exception):
    pass


def known(project: Project, ref: str) -> str:
    if ref in project.tables():
        return ref
    raise CatalogError(
        f"no table '{ref}' in this project. Known tables: "
        f"{', '.join(project.tables()) or '(none)'}"
    )


def tables(store: Store, project: Project) -> dict[str, Any]:
    out = []
    writers = project.writers()
    for ref in project.tables():
        info = store.table_info(ref)
        stage = project.stage(ref.split(".")[0])
        out.append({
            "ref": ref,
            "stage": ref.split(".")[0],
            "stage_kind": stage.kind if stage else None,
            # A list: several definitions may write one table, and a single
            # `producer` string could only name one of them.
            "written_by": writers.get(ref, []),
            "rows": info.rows if info else 0,
            "written": info is not None,
        })
    return {"project": project.name, "tables": out}


def describe(store: Store, project: Project, ref: str) -> dict[str, Any]:
    ref = known(project, ref)
    info = store.table_info(ref)
    if info is None:
        raise CatalogError(
            f"'{ref}' is declared but has not been written yet. Run `run` first.")
    return {
        "ref": ref,
        "rows": info.rows,
        "updated_at": info.updated_at,
        "time_column": store.time_column(ref, project.time_columns.get(ref)),
        "newest": store.max_time(ref, project.time_columns.get(ref)),
        "columns": [{"name": c, "type": t} for c, t in info.columns],
    }


def sample(store: Store, project: Project, ref: str, limit: int = 20,
           as_of: str | None = None) -> dict[str, Any]:
    ref = known(project, ref)
    df = store.read(ref, limit=limit, as_of=as_of or None,
                    time_column=project.time_columns.get(ref))
    return {"ref": ref, "as_of": as_of, "rows": len(df),
            "sample": json.loads(df.to_json(orient="records", date_format="iso"))}


def profile(store: Store, project: Project, ref: str) -> dict[str, Any]:
    ref = known(project, ref)
    prof = store.profile(ref)
    if prof is None:
        raise CatalogError(f"{ref} has not been written yet, so there is nothing to "
                           "profile. Run the job that writes it first.")
    return prof


def trace(project: Project, ref: str) -> dict[str, Any]:
    from qanat.project import edges

    ref = known(project, ref)
    es = edges(project)
    upstream = [{"from": a, "definition": d} for a, b, d in es if b == ref]
    downstream = [{"to": b, "definition": d} for a, b, d in es if a == ref]

    reach, seen = [], {ref}
    frontier = [ref]
    while frontier:
        cur = frontier.pop()
        for a, b, _st in es:
            if a == cur and b not in seen:
                seen.add(b)
                reach.append(b)
                frontier.append(b)
    return {"ref": ref, "upstream": upstream, "downstream": downstream,
            "reaches": reach}


def last_date(store: Store, project: Project, ref: str) -> str | None:
    """The newest day a table holds, by its clock, or None if it has none."""
    span = store.time_range(ref, project.time_columns.get(ref))
    return None if span is None else span[1][:10]


def freshness(store: Store, project: Project, definition: Any) -> dict[str, Any]:
    """How far this definition's output has been filled, against its inputs.

    **A stored table only knows the days its last run covered**, and a read
    past that quietly returns an older value: the newest row at or before
    the date asked is still the rule, so a metric that is a week behind
    answers last week's number without saying so. That was the one real
    advantage the computed-on-the-call kind had, and this is the answer to
    it -- saying so rather than computing.

    Only tables with a clock can be compared. One without is not behind or
    current; there is nothing to measure.
    """
    mine = [d for d in (last_date(store, project, w) for w in definition.writes) if d]
    theirs = [d for d in (last_date(store, project, r) for r in definition.reads) if d]
    out: dict[str, Any] = {
        "filled_to": max(mine) if mine else None,
        "inputs_to": max(theirs) if theirs else None,
    }
    if out["filled_to"] and out["inputs_to"]:
        out["behind"] = out["filled_to"] < out["inputs_to"]
    return out


def definitions(store: Store, project: Project, stage: str = "") -> dict[str, Any]:
    """Every definition in dependency order, each with its cadences and, for a
    transform, how far its output is filled against its inputs."""
    from qanat.runner import order

    def cadences(did: str) -> list[dict[str, Any]]:
        # A list, because a definition may carry several. The cadence is not a
        # field on the definition any more, so this is a join rather than a read.
        return [{"id": x.id, "cron": x.cron, "enabled": x.enabled}
                for x in project.schedules_for(did)]

    stage = (stage or "").strip()
    chosen = [x for x in order(project)
              if not stage or any(w.startswith(f"{stage}.") for w in x.writes)]
    rows = [{"id": x.id, "from": x.reads, "to": x.writes, "script": x.script,
             "schedules": cadences(x.id), "options": x.options,
             **freshness(store, project, x)}
            for x in chosen]
    return {
        "ingestion": [] if stage else [
            {"id": x.id, "to": x.writes, "connector": x.connector,
             "schedules": cadences(x.id), "options": x.options}
            for x in project.ingestion_job_definitions],
        "transforms": rows,
    }



def progress(store: Store, project: Project, filer: str,
             limit: int = 20) -> dict[str, Any]:
    """One filer's filings, and how far each has got: raw, facts, spans, metrics.

    **`list_filing_progress` is the tool over this**, and it is the only caller:
    `read_company` gives the counts, and this puts the three marks -- facts,
    sections, metrics -- on one row per filing so an agent can say how far each
    one has got. Built on `read_company` so the two cannot disagree about what
    is held.

    A filing has *reached* a metric when that metric holds a value for the filer
    dated on or after the day it was filed -- the value a read as of that day
    would see. One aggregate per metric table, never a whole table.
    """
    from qanat.reading import read_company

    held = read_company(store, project, filer, limit=limit, concepts=0)
    who = held["filer"]
    # **The metric rule lives in one place**, because `pending` asks the same
    # question of the whole project and the two must not be able to disagree
    # about whether a filing has reached a metric.
    reached_by = _metric_documents(store, project)

    rows = []
    for f in held["filings"]:
        facts = int((f.get("facts") or {}).get("total") or 0)
        sections = f.get("sections")
        reached = _metrics_reached(reached_by, str(f["document"]))
        rows.append({
            "document": f["document"], "form": f["form"], "filed": f["filed"],
            "period_end": f["period_end"],
            "raw": True,
            "facts": facts,
            "sections": None if sections is None else len(sections),
            "metrics": reached,
        })
    return {"filer": who, "metrics": sorted(reached_by), "filings": rows}


def _corpus_ref(project: Project, which: str) -> str:
    """Which table holds the project's documents, facts or spans.

    **Named by the project, never guessed** -- the same rule `reading.py` and
    `removal.py` follow, and the refusal names the line to add rather than the
    table that is missing.
    """
    corpus = project.corpus
    ref = getattr(corpus, which, "") if corpus else ""
    if not ref:
        raise CatalogError(
            f"this project does not say which table holds its {which}. "
            f"Add `corpus: {{{which}: <stage.table>}}` to qanat.yaml.")
    return ref


def _column(store: Store, ref: str, column: str) -> bool:
    info = store.table_info(ref)
    return bool(info) and column in {c for c, _ in info.columns}


def _documents_with_a_row(store: Store, ref: str,
                          only: list[str] | None = None) -> set[str]:
    """Which documents this table holds anything for.

    **One row per document, never the rows themselves.** The corpus is the big
    thing here, and `list_pending_work` asking *what is left to do* must not
    pull it to count it.
    """
    if not store.exists(ref) or not _column(store, ref, "document"):
        return set()
    sql = f"SELECT DISTINCT CAST(document AS VARCHAR) AS d FROM {store.readable(ref)}"
    params: list[Any] = []
    if only is not None:
        if not only:
            return set()
        sql += f" WHERE CAST(document AS VARCHAR) IN ({', '.join('?' for _ in only)})"
        params = list(only)
    got = store.query(sql, params) if params else store.query(sql)
    return {str(x) for x in got["d"]}


def _metric_documents(store: Store, project: Project) -> dict[str, set[str]]:
    """Per metric, every filing that wrote a row for it.

    **Exact, where this used to be a guess.** A metric row carries the
    `document` it came from, so *has this filing reached this metric* is a
    lookup rather than a rule about nearby dates. It was *does the filer have a
    value dated at or after this filing* -- which marked every older filing done
    the moment a newer one landed -- and then *is there a row at this filing's
    own date*, which stopped being answerable at all once `date` became the year
    a number is about rather than the day something was filed.

    One aggregate per metric table, never a whole table.

    **A table with no `document` reports nothing reached, and that is left as
    it is.** This answers *what is left to do*, not *what is a value worth*: a
    table that cannot name a filing has reached none of them as far as anybody
    can check, so every filing shows as still owing this metric -- which is
    true, because the table has to be rebuilt before it can be read at all.
    Refusing here would take `list_filing_progress` down over a work list.
    """
    out: dict[str, set[str]] = {}
    for mid in project.metric_ids():
        ref = project.metric_ref(mid)
        docs: set[str] = set()
        if ref and store.table_info(ref) is not None:
            info = store.table_info(ref)
            if "document" in {c for c, _ in (info.columns if info else [])}:
                got = store.query(
                    f"SELECT DISTINCT CAST(document AS VARCHAR) AS d "
                    f"FROM {store.readable(ref)}")
                docs = {str(x) for x in got["d"] if x is not None}
        out[mid] = docs
    return out


def _metrics_reached(by_metric: dict[str, set[str]], document: str) -> list[str]:
    """Which metrics this filing wrote a row for. One rule, read by `progress`
    and by `pending`, so the two cannot disagree."""
    return sorted(mid for mid, docs in by_metric.items() if document in docs)


def stale(store: Store, project: Project) -> list[str]:
    """Which transforms have been overtaken by something they read.

    **Asked of the run log, not of the rows.** `table_info().updated_at` is
    `max(ended_at)` over the successful executions that wrote a table, so this is
    *has anything I read been written since I last ran* -- which is the question,
    and which catches a filing backfilled into the middle of a range.

    `freshness` is the other one and stays: it compares the newest **day** each
    side holds, which answers *is the tail current* and is blind to a backfill,
    because adding an older filing moves neither maximum.
    """
    def wrote(ref: str) -> str | None:
        info = store.table_info(ref)
        return info.updated_at if info else None

    out = []
    for s in project.transform_job_definitions:
        mine = [d for d in (wrote(w) for w in s.writes) if d]
        theirs = [d for d in (wrote(r) for r in s.reads) if d]
        # Never written at all, with an input that has been: it has work.
        if theirs and (not mine or max(mine) < max(theirs)):
            out.append(s.id)
    return out


def _metrics_wait_on(project: Project) -> list[str]:
    """Which of the corpus kinds the metric transforms read.

    **A metric reads facts, and that is the project's graph rather than a fact
    about metrics.** Read off the transforms' own `reads` against the tables the
    project names as its corpus, so a project whose metrics read something else
    is not told it is waiting on facts.
    """
    from qanat.runner import _what_it_is

    corpus = project.corpus
    named = {(getattr(corpus, which, "") or ""): kind
             for which, kind in (("facts", "facts"), ("spans", "sections"))} if corpus else {}
    out: list[str] = []
    for s in project.transform_job_definitions:
        if _what_it_is(project, s)[0] != "metric":
            continue
        for ref in s.reads:
            kind = named.get(ref)
            if kind and kind not in out:
                out.append(kind)
    return out


def pending(store: Store, project: Project,
            filer: str | None = None) -> dict[str, Any]:
    """Which held filings are missing facts, sections or metrics.

    **Nothing else in Qanat could say what is left to do.** `progress` answers it
    one filer at a time, behind `list_filing_progress`; this answers it for the
    whole project, behind `list_pending_work`, which is what an agent deciding
    whether a pass is worth running needs, and what a scoped pass needs in
    order to have a scope.

    **The three rules are `progress`'s rules**, so the two cannot disagree about
    whether a filing has got somewhere:

    - **facts** -- pending when the facts table holds no row for the document.
    - **sections** -- pending when the spans table holds none *and* the form has
      a section vocabulary. A form without one is **n/a, not pending**: an 8-K
      has no sections to find, and counting it as work would mean the button
      never goes quiet.
    - **metrics** -- pending, per metric, when no value exists for the filer
      dated on or after the day the filing was filed.
    """
    from qanat.reading import resolve_filer
    from qanat.sections import vocabulary

    docs = _corpus_ref(project, "documents")
    mids = project.metric_ids()
    empty = {"counts": {"facts": 0, "sections": 0, "metrics": 0, "filings": 0},
             "metrics": mids, "filings": []}
    if not store.exists(docs):
        return empty

    ids_for: dict[str, set[str]] = {}
    where, params = "", []
    if filer:
        who = resolve_filer(store, project, filer)
        where = "WHERE CAST(entity AS VARCHAR) = ?"
        params = [who["cik"]]
        ids_for[str(who["cik"])] = {str(x) for x in (who.get("cik"), who.get("ticker")) if x}

    # The same guards `reading.py` uses: a corpus is free not to carry a form or a
    # ticker, and a column that is not there is null rather than a crash.
    form_col = ("CAST(doc_type AS VARCHAR)" if _column(store, docs, "doc_type")
                else "CAST(NULL AS VARCHAR)")
    ticker_col = ("json_extract_string(source_keys, '$.ticker')"
                  if _column(store, docs, "source_keys") else "CAST(NULL AS VARCHAR)")
    held = store.query(
        f"""SELECT CAST(id AS VARCHAR) AS document,
                   CAST(entity AS VARCHAR) AS filer,
                   {form_col} AS form,
                   CAST(published_at AS VARCHAR) AS filed,
                   {ticker_col} AS ticker
            FROM {store.readable(docs)} {where}
            ORDER BY published_at DESC""",
        params)
    if not len(held):
        return empty

    only = [str(x) for x in held["document"]] if filer else None
    has_facts = _documents_with_a_row(store, _corpus_ref(project, "facts"), only)

    # A project that declares no spans table cannot be asked about sections. Said
    # as a missing key and a reason, never as `false` -- which is the distinction
    # `read_company` was fixed to make in 0.12.0.
    spans_note: str | None = None
    has_spans: set[str] = set()
    try:
        has_spans = _documents_with_a_row(store, _corpus_ref(project, "spans"), only)
    except CatalogError as exc:
        spans_note = str(exc)

    reached_by = _metric_documents(store, project)
    waits_on = _metrics_wait_on(project)
    # **What has work to do, asked per transform.** A metric is not per-filing:
    # its rows are keyed by subject and date, and whether it should run again is
    # a question about the run log, not about any one filing.
    behind = stale(store, project)

    rows, counts = [], {"facts": 0, "sections": 0, "filings": 0,
                        "stale": len(behind)}
    for r in held.itertuples():
        doc, filed = str(r.document), str(r.filed)[:10]
        row: dict[str, Any] = {"document": doc, "filer": str(r.filer),
                               "ticker": None if not r.ticker else str(r.ticker),
                               "form": None if not r.form else str(r.form),
                               "filed": filed}

        row["facts"] = doc not in has_facts
        # n/a is a form with no vocabulary, and it gets no key at all.
        if spans_note is None and vocabulary(row["form"]):
            row["sections"] = doc not in has_spans
        reached = set(_metrics_reached(reached_by, doc))
        row["metrics"] = [mid for mid in mids if mid not in reached]

        # **What this filing cannot be asked for yet, and why.** A metric reads
        # facts, so asking for one filing's metrics before its facts are parsed
        # runs a formula over rows that are not there -- which reports `ok` and
        # no rows, and leaves the mark where it was. Pending stays true, because
        # the value genuinely does not exist and a whole pass still has to do it.
        blocked = {}
        if row["metrics"]:
            waiting = [k for k in waits_on if row.get(k) is True]
            if waiting:
                # Both kind names are already plural, so the verb never varies.
                blocked["metrics"] = (
                    f"this filing's {' and '.join(waiting)} are not parsed yet")
        if blocked:
            row["blocked"] = blocked

        counts["facts"] += int(row["facts"])
        counts["sections"] += int(row.get("sections", False))
        # **A filing is listed for what it is missing of its own.** Its metrics
        # are reported either way, because the mark is per filing -- but a
        # metric that has already run and found nothing here is not work, or
        # the answer would never come back empty.
        if row["facts"] or row.get("sections") or (row["metrics"] and behind):
            counts["filings"] += 1
            rows.append(row)

    out: dict[str, Any] = {"counts": counts, "metrics": mids, "stale": behind,
                           "filings": rows}
    if spans_note:
        out["sections_unavailable"] = spans_note
    return out


def timeline(store: Store, project: Project, mid: str,
             filer: str) -> dict[str, Any]:
    """One company's whole series for one metric, every filing's opinion of it.

    **The read behind `read_metric_timeline`, and the answer to *which dates does
    this filing cover*.** A metric row carries the filing it came from, so covering is
    read rather than inferred: a filing covers the dates of the rows that name
    it, and nothing is assumed about the gaps between them. Two filings may
    cover one date and disagree, and neither supersedes the other -- which date
    a reader is given depends on when they are reading from, and that is
    `metric_values`' job, not this one's.

    **Every vintage, unfiltered.** This exists to show that two filings said
    different things, so it must not quietly pick one.

    **A metric table that names no filing is refused.** There is no timeline in
    rows that cannot say which filing they came from, and answering anyway --
    which is what selecting `NULL` for `document` and `known` did -- leaves the
    one thing it is for blank.
    """
    from qanat.metrics import cannot_name_its_filing, unnamed_source
    from qanat.reading import resolve_filer

    if mid not in project.metric_ids():
        raise CatalogError(f"no metric called '{mid}'. This project has: "
                           f"{', '.join(project.metric_ids()) or '(none defined)'}")
    ref = project.metric_ref(mid)
    who = resolve_filer(store, project, filer)
    ids = [str(x) for x in (who.get("cik"), who.get("ticker")) if x]
    out: dict[str, Any] = {"metric": mid, "filer": who, "points": [],
                           "filings": [], "disagree": []}
    if not ref or store.table_info(ref) is None or not ids:
        return out

    # **A row per filing needs the filing named, so a table that cannot name
    # one is refused rather than answered with nulls.** It used to select `NULL
    # AS doc` and `NULL AS k`, which returned rows whose whole subject -- which
    # filing said what, and where two of them disagree -- was blank, and left a
    # reader to read the blanks as *one filing said all of this*.
    columns = [c for c, _ in (store.table_info(ref).columns or [])]
    unnamed = unnamed_source(columns)
    if unnamed:
        raise CatalogError(cannot_name_its_filing(ref, mid, unnamed, columns))

    marks = ", ".join("?" for _ in ids)
    got = store.query(
        f"SELECT CAST(date AS VARCHAR) AS d, value, "
        f"CAST(document AS VARCHAR) AS doc, CAST(known AS VARCHAR) AS k "
        f"FROM {store.readable(ref)} "
        f"WHERE CAST(subject AS VARCHAR) IN ({marks}) ORDER BY 1, 4", ids)

    points = [{"date": str(r.d)[:10],
               "value": None if r.value is None else float(r.value),
               "document": None if r.doc is None else str(r.doc),
               "known": None if r.k is None else str(r.k)[:10]}
              for r in got.itertuples()]
    out["points"] = points

    # **Which dates each filing covers**, read off the rows that name it. A date
    # between two of them is not covered: a span would be the same guess in a
    # new shape, and nothing here supersedes anything.
    covers: dict[str, list[str]] = {}
    for p in points:
        if p["document"]:
            covers.setdefault(p["document"], []).append(p["date"])

    known_docs = _filing_rows(store, project, sorted(covers))
    out["filings"] = [
        {"document": doc,
         "form": known_docs.get(doc, {}).get("form"),
         "filed": known_docs.get(doc, {}).get("filed"),
         "covers": sorted(set(dates))}
        for doc, dates in sorted(covers.items(),
                                 key=lambda kv: known_docs.get(kv[0], {}).get("filed") or "")
    ]

    # **Where two filings gave different numbers for one date.** Computed here
    # and not left to the caller: an agent working it out from the rows is logic
    # above the library, and this is the one thing the timeline is for.
    by_date: dict[str, set[float]] = {}
    for p in points:
        if p["value"] is not None:
            by_date.setdefault(p["date"], set()).add(round(p["value"], 10))
    out["disagree"] = sorted(d for d, vs in by_date.items() if len(vs) > 1)
    return out


def _filing_rows(store: Store, project: Project,
                 documents: list[str]) -> dict[str, dict[str, Any]]:
    """Form, filing day and period for each document named, from the corpus."""
    if not documents:
        return {}
    try:
        docs = _corpus_ref(project, "documents")
    except CatalogError:
        return {}
    if not store.exists(docs):
        return {}
    form = ("CAST(doc_type AS VARCHAR)" if _column(store, docs, "doc_type")
            else "CAST(NULL AS VARCHAR)")
    period = ("CAST(period_end AS VARCHAR)" if _column(store, docs, "period_end")
              else "CAST(NULL AS VARCHAR)")
    marks = ", ".join("?" for _ in documents)
    got = store.query(
        f"SELECT CAST(id AS VARCHAR) AS id, {form} AS form, "
        f"CAST(published_at AS VARCHAR) AS filed, {period} AS period_end "
        f"FROM {store.readable(docs)} "
        f"WHERE CAST(id AS VARCHAR) IN ({marks})", documents)
    return {str(r.id): {"form": None if not r.form else str(r.form),
                        "filed": None if not r.filed else str(r.filed)[:10],
                        "period_end": (None if not r.period_end
                                       else str(r.period_end)[:10])}
            for r in got.itertuples()}


def executions(store: Store, limit: int = 30) -> dict[str, Any]:
    """The most recent executions, newest first."""
    return {"executions": store.recent_executions(int(limit))}


def trace_value(store: Store, project: Project, mid: str, filer: str,
                as_of: str, version: str | None = None) -> dict[str, Any]:
    """One metric, one company, one date: the value, what it was computed from,
    and the tagged facts of the filing it came from.

    Read top to bottom it is the chain a person checks a number by: the value a
    screen would see, the tables feeding the metric, and the facts of the filing
    that value rests on. The row is `metric_rows`' -- the same read a screen
    makes -- so this cannot show a number a screen would not.

    **The filing is the one the row names, not the last one before the date.**
    That used to be a guess, and with every vintage kept it was the wrong guess:
    a screen as of a date before a restatement was public answers from the older
    filing, while *the last filing at or before the date* could name a filing
    that had nothing to do with the number. The row carries `document`, so the
    answer is read.

    A row whose `document` is not a filing this corpus holds -- a vendor series
    naming its batch -- has no filing to show, and saying so is better than
    showing one it did not come from.

    **A cross-sectional metric gets its cross-section back as well.** A rank is a
    position among peers, so the filing the row names explains the subject's own
    input and nothing about the figures it was measured against -- the number on
    its own is "trust me". `cross_section` is one entry per peer that was in the
    bound-K cross-section: the peer, the figure of its that was used, the filing
    that figure came from and `anchor`, the day that filing became public.
    `bound` is K, which is this row's own `known`. `cross_section_note` says it
    in one sentence a caller can repeat back.
    """
    from qanat.cross_section import declared, sentence
    from qanat.reading import read_facts, resolve_filer
    from qanat.screen import metric_rows

    if mid not in project.metric_ids():
        raise CatalogError(f"no metric called '{mid}'. This project has: "
                           f"{', '.join(project.metric_ids()) or '(none defined)'}")
    who = resolve_filer(store, project, filer)
    ids = {str(x) for x in (who.get("cik"), who.get("ticker")) if x}
    rows = metric_rows(store, project, mid, as_of, version)
    mine = rows[rows["subject"].astype(str).isin(ids)]
    row = None if mine.empty else mine.iloc[0]
    value = None if row is None else row["value"]
    lineage = trace(project, project.metric_ref(mid))

    document = None if row is None else (row.get("document") or None)
    filing = None
    facts: dict[str, Any] = {"facts": []}
    if document:
        held = _filing_rows(store, project, [document]).get(document)
        if held is not None:
            filing = {"document": document, **held}
        with contextlib.suppress(Exception):
            facts = read_facts(store, project, document, limit=50)
    out = {"metric": mid, "filer": who, "as_of": as_of,
           "value": None if value is None else float(value),
           "computed_from": lineage["upstream"], "filing": filing,
           "facts": facts}
    if row is not None:
        # The two days the row carries, so a reader can see *why* this vintage
        # and not a later one: `date` is what the number is about and `known` is
        # the day it became public, which is never after the as-of date.
        out["date"] = row.get("date")
        out["known"] = row.get("known")
    if declared(project.definition(mid)):
        # **The cross-section, read not re-derived, and read for the pass that
        # produced this row.** The pass that computed the position recorded who
        # was in it; recomputing here would explain the value with whatever the
        # inputs hold today, which after any rebuild is a different
        # cross-section than the one that produced the number. And the log is
        # replaced per (date, bound), so asking without the row's own execution
        # hands a pinned value the *later* pass's peers -- a rank of 2 explained
        # by a cross-section it could not have come from.
        peers = []
        if row is not None and row.get("date") and row.get("known"):
            peers = store.cross_section(project.metric_ref(mid),
                                        str(row.get("date")), str(row.get("known")),
                                        execution=row.get("execution"))
        out["cross_sectional"] = True
        out["bound"] = None if row is None else row.get("known")
        out["cross_section"] = peers
        out["cross_section_note"] = sentence(mid, out["bound"], peers)
    if version:
        out["version"] = version
    return out


def script(project: Project, root: Any, did: str) -> dict[str, Any]:
    """The script one transform runs."""
    known = project.transform_job_definitions
    definition = next((x for x in known if x.id == did), None)
    if definition is None:
        raise CatalogError(
            f"no transform '{did}'. Transforms: {', '.join(x.id for x in known)}")
    path = root / definition.script
    if not path.is_file():
        raise CatalogError(
            f"transform '{did}' points at {definition.script}, which is not on disk")
    return {"id": did, "script": definition.script, "language": path.suffix.lstrip("."),
            "source": path.read_text()}


__all__ = [
    "CatalogError",
    "definitions",
    "describe",
    "executions",
    "freshness",
    "known",
    "last_date",
    "profile",
    "progress",
    "sample",
    "script",
    "tables",
    "trace",
    "trace_value",
]
