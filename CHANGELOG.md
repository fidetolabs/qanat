# Changelog

## 0.13.1

### A project ingested before the provenance columns can ingest again

`widen_table` is the forward path from a refusal that was right and had no way
past it. A project whose `raw.documents` was written before `_qanat_execution`
and `_qanat_written` existed had **every** ingest refused — the incoming rows
carry them, the table does not, and an append that cannot carry an incoming
column is refused rather than dropping it silently, which is the fix from
`issues/an-append-writes-a-new-column-into-a-void.md` doing its job. Nothing on
the surface closed that difference, and the one shape that obviously cleared it
— dropping `raw.documents` — takes the corpus with it. Measured on the author's
own `check` project: 22 documents, 330 sections, 17,716 facts, six metric
tables, all readable, and not one filing ingestable since.

The widening is **in place and explicit**. Without `confirm` it adds nothing and
names the columns it would add, the rows already there and what they will read;
with it the columns go on inside one `job_execution` of kind `migration`, which
reports **zero rows written** because no row was rewritten. Existing values are
untouched and **nothing is backfilled**: a row that landed before the columns
existed reads null in them, and null there honestly means *this project recorded
no provenance then* — an invented execution id would be a false claim about
where a row came from. A second call adds nothing and says so.

It is refused when the difference is anything other than provenance. A column
that disappeared, a type that moved, a rename, or a new data column cannot be
closed by adding a null — a null in a data column reads as *the filing said
nothing* when the filing said plenty — and those are a rebuild, which is
`drop_table`. The append refusal now names whichever of the two remedies
applies, through one shared classifier (`store.shape_gap`), so the sentence that
stops a write also says how to get past it.

20 new tests over both store kinds, including the frozen project's own sequence
end to end: the pass refused, the table widened, the same pass `ok`, the older
rows still null. Sensitivity: drop the whole guard — accept a dropped column, a
changed type and a new data column alike — and exactly 5 of them fail; drop only
the changed-type clause and exactly 1 does. Suite 772 → 792 passed on duckdb and
on parquet; ruff clean.

### Install Qanat from GitHub

Qanat now installs from a GitHub tag. The distribution metadata is named
qanat-mcp and the command remains qanat. The automatic PyPI upload workflow
has been removed; existing releases remain available for past installs.

### A screened run through the library door reads the past, like one through the CLI

`runner.run` opened the as-of views and `runner.run_definition` did not, so `as_of=D`
meant two different things depending on which door a caller took — half of
`issues/a-screened-run-leaves-the-future-row-its-refusal-caught.md`. Called directly,
a cross-sectional transform read the whole table, ran a `known` bound later than `D`,
stamped rows with it, landed them, and only then failed the look-ahead check. Measured
on the rank fixture at `as_of=2026-01-15`: before, `status=failed` with 3 rows in
`metrics.pe_rank`, one stamped `2026-01-21`; after, `ok` with 1 row stamped
`2026-01-10`. `as_of` now opens the views wherever it is passed, and it nests — a caller
that opened them already (which `runner.run` does) keeps ownership of closing them, so
`store.as_of` is the flag rather than a counter.

No shipped caller took that door (the `run_project` tool and the CLI both go through
`runner.run`), so this was a trap for the next caller, not a live symptom, and no
figure in any project moves. Four tests; sensitivity: revert the guard and exactly one
fails, with the look-ahead message the issue recorded. Suite 772 passed; ruff clean.

**The other half of that issue stays open and is the author's to rule:** a transform
that builds its own future timestamp is still refused *after* its rows have landed, and
nothing takes them back.

### A pinned read is explained by the cross-section that produced it, or by none

**A rank of 2 for a figure of 30.0 was handed back beside a cross-section whose only
peer was 50.0**, which is `issues/a-pinned-metric-read-gets-a-cross-section-that-did-not-produce-it.md`.
`Store.record_cross_section` replaces the peer log per `(metric, date, bound)`, so a
reparse of the same filings under an edited formula recomputes the same pairs and takes
the earlier pass's anchors with it — and `Store.cross_section` read them back with no
execution filter, even though every anchor row already carries the execution that wrote
it. A value pinned to the earlier digest therefore came back correct and explained by
figures that cannot have produced it, which is the one thing storing the anchors instead
of re-deriving them exists to prevent.

The fix is read-side and one argument wide. `metric_rows` carries the resolved row's
execution — visible in the pinned branch, which already reads the physical table rather
than the `now` view — and `trace_value` passes it down, so a pass whose anchors a later
one overwrote answers *nothing is recorded* in the sentence `cross_section.sentence`
already wrote for that case, rather than answering with somebody else's peers. An
unpinned read passes no execution and keeps the newest anchors, which are the ones that
explain the newest row.

Four tests, measured before and after: pinned v1 value 2.0 with peers `{A: 30.0, B:
50.0}` before, and `[]` with the unrecorded-cross-section note after. Sensitivity: drop
the `execution=` argument alone and exactly the two defect tests fail. Suite 768 passed;
ruff clean.

One further defect was measured on the way and filed rather than folded in: a correction
to a cross-sectional input never reaches the row it should move, so after a restatement
two subjects out of two both read rank 2
(`a-corrected-cross-section-never-reaches-the-row-it-should-move`).

Closes internal issue a-pinned-metric-read-gets-a-cross-section-that-did-not-produce-it

### A cross-sectional pass under a screen is measured, not reasoned about

**The screened path of a bounded cross-section had no test**, which is
`issues/a-cross-sectional-pass-under-a-screen-has-no-test.md`: the only screened
coverage in the suite was the look-ahead battery over per-subject metrics, so the
property that matters most — a screen at `D` cannot cause a row dated after `D` to be
written — was held by a docstring. Five tests now drive it through `runner.run`, the
door the `run_project` tool and the CLI both use: screened between the two publication
days of the fixture the bound was built for, one row lands and it carries the earlier
day; screened before either, nothing lands and the pass reports 0; screened after both,
both bounds run; and the screened row survives the full pass that follows it.

**And the property turns out to have two guards, not the one the code names.** Delete
`Store.known_bounds`'s `as_of` clamp alone and all five still pass, because the later
bound then reads inputs the as-of views have emptied and produces a row whose signature
matches the earlier bound's, which the cross-sectional deduplication drops. Remove both
and 3 of the 5 fail. No production code changed. Suite 764 passed; ruff clean.

Two defects were measured on the way and filed rather than folded in: a look-ahead
refusal leaves the future row it caught in the table
(`a-screened-run-leaves-the-future-row-its-refusal-caught`), and a pinned read of a
cross-sectional metric can be explained by a cross-section that did not produce it
(`a-pinned-metric-read-gets-a-cross-section-that-did-not-produce-it`).

Closes internal issue a-cross-sectional-pass-under-a-screen-has-no-test

### A keyed SQL metric pass no longer counts a row it cannot read back

**`Store.sql_append` is the path every SQL metric takes, and it deduped by key not at all**, so the
refusal that landed for `two-filings-on-one-day-collide-on-a-subject-date-key` — which lives in
`Store.write` — did not cover it. Two rows arriving under one key with different figures both
landed, the pass reported both, and the `now` view answered one of them. Measured over both store
kinds on a fixture of one filer, one date, two filings: `reported=2 read=1 physical_table=2`, so a
figure was counted in the run log and unreachable through the table's own name. That also settles
the question the issue left open: the second row is stored and hidden, not lost on the way in.

Now refused, naming the colliding key values and the key, with nothing landed — on the create path
as well as the append path, and a pass whose rows lack a key column says so instead of reaching a
binder error. **The bound is the same as `write`'s**: a collision *inside one pass* is a key that
does not identify a row, while the same key arriving in a *later* pass with a different figure is a
correction, which is what `sql_append` exists for and still appends beside the old row. Remove the
check and exactly 6 tests fail, 3 per store kind. Suite 759 passed (was 747 + 12 new); ruff clean.

Closes internal issue a-keyed-sql-metric-pass-reports-rows-it-cannot-read-back

### A rank is bounded by its peers' filings, and it says who they were

**A rank's value is a position in a whole date's cross-section, so it depends on every peer's
figure as much as on its own — and a metric row carries one `document` and one `known`, computed
from the ranked subject's own input.** So the bound that makes an as-of read honest was computed
from one input of many, and a rank read as of a date could embed a peer figure that was not public
then with nothing on the row saying so. That is
`issues/a-rank-as-of-a-date-can-embed-a-peer-value-that-was-not-public-then.md`.

The issue offered three ways out — delay every rank to its slowest peer, let a row name several
filings, refuse an as-of read of a cross-sectional metric — and the ruling is a fourth: **the
cross-section at a bound is built from each peer's latest value with `known <= bound`, and a peer
with nothing public by then is simply absent from it.** Nothing is delayed, nothing is refused, and
the metric contract stays five columns wide.

A transform definition says so with `options: {cross_sectional: true}` — `define_metric` takes it
and `list_metrics` reports it — and only the author can: `rank() OVER (PARTITION BY date)` looks
sideways and `price / eps` does not, and no reading of the SQL can be trusted to tell them apart.
Such a definition is run once per distinct `known` in the tables it reads, each pass against TEMP
VIEWS shadowing those tables under their own physical names, so **the formula is never rewritten**.
A bound whose rows match the previous bound's is dropped, so a rank no filing moved is one row and
one a later peer filing moved is two — and a screen at D picking the latest row with `known <= D`
gets the position that was true on D.

`METRIC_KEY` gains `known` for that second row: the key is what the `now` view picks one row by, so
without it the later-bound row read as a correction and hid the earlier one — the same leak through
the back door. For a per-subject metric `known` is determined by `document`, so nothing there moves.

**And the peers are named.** The bound fixes the number; it does not let anyone check it, since the
row still names only the ranked subject's own filing. Every peer that entered a cross-section is
recorded — the peer, the figure used, the filing it came from, and `anchor`, the day that filing
became public — and `trace_metric_value` hands them back beside the value with `bound` and one
sentence an agent can repeat. They live in the engine's own log, not in the project's metrics stage:
that stage *is* the metric registry here, so a companion table there would list as a metric nobody
defined. Stored rather than re-derived, because the inputs are rebuildable and a recomputed trace
would eventually explain a value with a cross-section that is not the one that produced it.

Rebuilt on `qanat-check`: `metrics__pe_rank` and `metrics__pe_rank_in_industry` come back as the
same 1,553 rows with the same values, over 521 bounds — which is the value-preserving check and not
the proof, because measured, no row in that store has a `known` later than its `date` or a same-date
peer with a later `known`. The proof is a constructed fixture with a real leak: two subjects on one
date, the second public eleven days later. Make the cross-sectional path fall back to the single
pass and exactly 7 tests fail; delete the cross-section assembly from `trace_metric_value` and
exactly 2 fail, both of them calls through the dispatcher rather than library reads. Suite 747
passed; ruff clean.

Closes internal issue a-rank-as-of-a-date-can-embed-a-peer-value-that-was-not-public-then

### A key that cannot tell two rows apart says so

**A keyed write ended in `drop_duplicates(subset=key, keep="last")`, so two rows arriving under
one key with different figures left one of them nowhere and the write still reported ok.** That is
`issues/two-filings-on-one-day-collide-on-a-subject-date-key.md`: `filing_tone` and `risk_tone` in
a real project are keyed `[subject, date]` and hold one row per filing, so a filer that publishes
twice on one day — an 8-K beside a 10-Q — lost a filing's figure silently. Harmless on that corpus
only by luck: measured, no `subject`+`date` pair held more than one document.

Whether the key should be wider is the project's call and not the store's. What the store owes is
the refusal, and it now names the colliding key values and the key, and says to widen it. Nothing
lands: the table is as it was before the call.

**The bound is the disagreement, not the repetition.** Two rows that are wholly identical still
collapse — a feed echoing the same row twice in one batch loses nothing by having it stored once.
Held by one check shared by `Store.write` and `Store._write_parquet`; remove it and exactly two
tests fail, one per store kind.

### A rebuild of one metric table has a door

**`drop_table`, at the `full` scope, beside the pass that tells you to use it.** The append refusal
above says a table has to be rebuilt to carry a new column, and nothing could rebuild one:
`Store.drop` was reachable only through `preview_changes` with `prune`, which drops **orphans** —
tables no definition writes — so the one table a live transform writes was exactly what prune left
alone. The error named a remedy its reader could not perform.

Show-then-act, like `remove_filing` and `delete_project`: without `confirm` it drops nothing and
returns the row count, the columns, the definitions that write it, the call that rebuilds it and
what the drop costs. With `confirm` the table goes, inside a job in the run log, and the answer
names the `run_project` call that writes it again. `jobs.yaml` is never touched.

**What it refuses is the design.** A corpus table — the documents, their facts, their sections — is
refused outright and points at `remove_filing`: those rows are not a function of anything the
project holds, and a re-fetch gets what EDGAR answers today rather than the rows that went. A table
the project does not declare is refused and points at prune. A table the store does not hold is
refused rather than logged, because an execution row reporting zero rows cannot be told apart from
a drop of an empty table. A table fed by an ingestion is allowed, and the cost sentence says the
rebuild is a poll rather than a restore.

**The other option was rejected.** A keyed append could have rebuilt the table itself whenever the
incoming columns are a strict superset of the stored ones. That is a replacement of a table
somebody has already been answered from, which
`data-once-served-is-never-replaced-automatically` refuses — the word doing the work there is
*automatically*, and an explicit, confirmed, logged drop is a decision while a quiet one inside a
scheduled pass is not.

Held by `tests/test_dropping.py` over both store kinds, including the issue's own reproduction end
to end: edit the starter transform to select a new column, watch the pass fail naming `drop_table`,
drop the table, run the definition again, and the column is there with every row back.
Closes `internal issue: a-rebuild-of-one-metric-table-has-no-door.md`.

### An append that cannot carry a column says so

**`sql_append` — the path every SQL metric takes — silently dropped a column the transform had
just started selecting.** It read the column list off the TABLE, selected only those names out of
the incoming query, and then compared the narrowed rows against the stored ones with `EXCEPT`: so a
transform edited to carry `document` and `known` found nothing new, wrote nothing, and the pass
reported `ok` with the table unchanged. That made the remedy the source-column refusal names —
"rebuild the table from a transform that carries the column" — fail silently unless the old table
was dropped first.

`Store.write` already refused both directions on its own two append paths. This third one now
raises the same way, naming the new column(s), the missing one(s), what the table holds, and that
an append cannot widen a table. Held by `tests/test_append_cannot_drop_a_column.py` over both store
kinds, and by the end-to-end reproduction from the issue: thin `metrics.net_margin` to
`subject · date · value`, run the starter transform, and the pass now fails instead of answering
`ok` with `rows=0`. Removing the check fails exactly those two tests.

Closes `internal issue: an-append-writes-a-new-column-into-a-void.md`. The issue's second half — a
person told to rebuild one metric table has no CLI or MCP verb that drops it, since `store.drop` is
reachable only through `plan(prune=true)` — is **not** fixed here and is filed separately.

## 0.13.0 — 2026-12-08

### Qanat asks for a name and an address, and asks again when it is gone

**A tool that can set a contact is not the same as being asked for one.** `set_sec_contact` closed
the hole the deleted pages left, and it still only answered an agent that already knew to call it.
A project with no contact said so from `check_project` — a `full` tool, so an agent connected at
`data` or `research` never saw it and met the absence as a refused ingest, which is the one place
the author's instruction says it must not be met.

**The asking is one sentence, in one place, and it is a question.** `projects.ASKING` is it:
*"Who is pulling these filings? EDGAR refuses an anonymous request and keeps the contact of whoever
it answers, so ask the person you are working for to give a name and an email address, like 'Jane
Doe jane@example.com', then call set_sec_contact to record it in this project."* Qanat cannot talk
to a person and the agent can, so it is phrased to be repeated as it stands, and it leads with what
is needed and why rather than with `SEC_USER_AGENT` and a path — those follow, because a variable an
agent cannot export into its own parent is the fallback and the fallback is not the lead. Three
callers say it and none of them has its own wording: `qanat init`, every tool call, and the SEC
connector when the contact it needed is not there.

**It arrives on the way in.** `qanat init` prints it under the files it wrote, before the `--demo`
ingest that is about to want one. Every tool call on a contactless project carries it back as
`sec_contact_needed` beside the answer — the read-only `data` reads included, which is the half
`check_project` could not reach.

**Nothing is stored about having asked.** The asking is derived from the contact being absent, on
every call, so deleting the line out of `.qanat/settings.yaml` — the plain-text file the contact is
written in so that a person can — brings the question straight back with no flag to go stale and no
cache to clear. A project that has a contact is silent, at every scope and whether the contact is
its own or the shell's, and a test says so: a warning on every call is noise an agent learns to
ignore, and that would cost more than the question is worth.

### One check on the contact, wherever it arrives from

**A placeholder could still reach EDGAR, through the shell.** `set_sec_contact` refused
`your name you@example.com` and `connectors/sec.user_agent` — the function that actually builds the
`User-Agent` header — accepted anything with an `@` in it, so the string the tool turned down went
out to the SEC when it was exported instead of set. Worse, that string was the one `README.md` told
a reader to export, and the scaffolded project's README said it too: the person pasting the
documented line was the one who found out it was refused, and only at the door that bothered to
look.

**`projects.contact_refusal` is the one check now, and both doors call it.** It says what is wrong
with a contact as a sentence rather than raising, because the two doors raise different classes and
the connector names the job it is refusing — so an empty value, a name with no address and a
placeholder come back in the same words whether they arrived in `jobs.yaml`, in the project's own
settings, or out of the shell. The connector's weaker copy is deleted rather than kept beside it;
two checks that can disagree is what produced this hole and `projects.py` exists to prevent it. The
refusal stays before the request, where it costs one call instead of a blocked address.

**Nothing offers a string Qanat refuses any more.** The repository README, the scaffolded project's
README and the `sec-10k` example each say to put your own name and address in the line, and say why:
EDGAR refuses an anonymous request and keeps the contact of whoever it answers. Which line is
offered is no longer a matter of somebody remembering —
`test_nothing_tells_a_reader_to_export_a_contact_qanat_refuses` reads every literal
`SEC_USER_AGENT=` in the prose, in `src`, and in a project scaffolded on the spot, and holds each
one against the same check a tool call goes through.

**The suite's own contact was one of them.** The tests sent `qanat tests nobody@example.com`, and
`nobody` is a placeholder local — refused the moment the connector started using the one check. It
reads `qanat tests qa@example.com`, which is the point of having one check rather than a document's
promise.

### A tool sets the project's SEC contact, and a project with none says so first

**EDGAR answers nobody anonymous, and until now nothing on the surface could answer it.**
`PUT /api/projects/{name}/settings` was the only caller of `Workspace.set_user_agent` and it went
with the pages, which left an agent handed a fresh project unable to make it ingest: the ways in
were `SEC_USER_AGENT` in the shell or a line typed by hand into `.qanat/settings.yaml`, and an agent
can do neither. `list_projects` reported a contact that nothing wrote.

**`set_sec_contact` is that tool, at `full`.** One verb and its object: it takes a name and an email
address, writes them into the project's own `.qanat/settings.yaml` in plain text — the same line a
hand edit would go in, no new table, because a contact is configuration and not a fact — and
reports the path it wrote so the author can open and correct it. It is a project write, not a home
one: over stdio there is no home folder and the one project is the one the session is already in,
which is also why the two `Workspace` methods that took a project by name are deleted rather than
given a caller. A second entry onto the same write is the drift `projects.py` exists to prevent.
`full` is the rung ingesting lives on, and a server handed out at `data` or `research` reads this
corpus without getting to change whose name the next request carries.

**A contact that cannot work is refused when it is set.** An empty string, a name with no address
and an obvious placeholder are each refused with a sentence showing a usable one. The refusal costs
one call; the same string sent costs the address a block, and EDGAR treats `your name
you@example.com` exactly as it treats nobody. The placeholder check reads the part before the `@`
and not the domain — every example in this repository writes `jane@example.com`, and a real person
at a real domain is the whole point.

**Nothing about precedence moved.** A definition's own literal `options.user_agent` is above the
project's setting, which is above `SEC_USER_AGENT` in the shell — including through the
`${SEC_USER_AGENT}` the scaffold writes, which `project_env` answers before the environment does, so
two projects can send two contacts. That order was true before this and is now said in a test named
after it rather than left to be worked out from `expand`.

**The absence is visible from a tool an agent already calls, and the refusal names the tool.**
`check_project` is the call before a run, and a project with no contact anywhere is warned about
there instead of discovered when EDGAR refuses the first request. The connector's refusals used to
name the settings page — on a deleted surface — and then an environment variable and a file path,
which is advice an agent cannot take, because it cannot export a variable into its own parent. They
name `set_sec_contact` now.

**`test_setting_a_contact_never_touches_the_project_files` is replaced, not kept.** It passed because
nothing called the function, and read as *nothing on disk is touched* it is wrong the moment a tool
exists — the contact has to land where a hand edit would go. What it was holding is narrower and
still true: the tool-owned files are not rewritten and the store is never opened, which
`test_a_tool_sets_the_contact_and_writes_only_its_own_small_file` now says about the tool that does
it. Its caller assertion would also have gone on passing while its own note had become false, since
`save_user_agent(` does not contain `set_user_agent(`; the new one names the single caller instead of
asserting there is none. The surface is 21/28/40/48 tools across the four scopes.

### The pages, their JSON API and the `--app` door are deleted

**1,735 lines of application and 861 of its tests.** `src/qanat/app/api.py` (588), `static/app.js`
(896), `app.css` (195), the shell and the two svgs, `__init__.py`, and the 59 tests in
`tests/test_app.py`. `qanat serve --app`, the `--app` half of `serve` and every route outside `/mcp`
went with them. Nothing imports `qanat.app`, because there is no `qanat.app`.

**The flag is unrecognised, not inverted.** There is no `--no-app` and no `qanat app` — the CLI's own
rule is that a flag only ever adds a door, so a door that is gone is gone rather than defaulted off.
`qanat serve --app` exits 2 with argparse's `unrecognized arguments: --app`, and because that
sentence alone leaves somebody typing it out of habit guessing, the refusal names what is left: *the
doors on `qanat serve` are `--mcp` and `--schedule`*. `qanat serve` with no door is still refused;
`--mcp` and `--schedule` are what remain.

**One door, so one surface.** The page shell used to pass the token check without a token, because a
browser cannot attach a bearer header to a page load; that exemption is gone with the shell, and
every path now needs the token when one is set. `/health` is still the server answering for itself
and is still not a door.

**What else was only ever page furniture.** The home folder's theme (`THEMES`, `set_theme`,
`.qanat-home.yaml`) was a colour scheme for a browser and has no tool and no reason for one.
`Workspace.latest()` answered *which project does the app open on*, and nothing opens on a project
now — an MCP session selects one. Both are deleted. The holder key the HTTP server registers itself
under was called `APP` and said *in use by the app* when a delete was refused; it is `SERVER` and
says *in use by this server*, which is what it always meant.

#### Every one of the 59 deleted tests, accounted for

**Twenty asserted page markup or client-side rendering, and are dropped.** They read `app.js`,
`app.css`, `index.html` or `api.py` as text and asserted on substrings in them, so there is nothing
left for them to be about: `test_the_page_and_its_files_are_served`,
`test_the_page_shell_passes_without_the_token_and_the_api_does_not`,
`test_the_ingest_page_no_longer_offers_a_transform_button`,
`test_the_top_button_asks_only_for_what_is_pending`,
`test_the_page_reads_whether_there_is_anything_to_do`,
`test_a_metric_control_appears_only_where_running_it_would_change_something`,
`test_the_button_counts_two_kinds_of_work`,
`test_a_blocked_control_is_drawn_disabled_with_its_reason`,
`test_a_row_control_posts_a_kind_and_one_filing`,
`test_the_nav_resumes_a_page_instead_of_resetting_it`,
`test_the_route_takes_the_query_off_before_the_path`,
`test_the_search_is_part_of_the_route_and_its_answer_is_kept`,
`test_the_ticks_are_kept_and_a_landed_filing_stops_being_tickable`,
`test_the_page_does_not_scroll_sideways_on_a_narrow_window`,
`test_the_chart_is_inline_svg_with_no_library`,
`test_the_page_does_not_work_out_which_dates_disagree`,
`test_the_chart_does_not_shadow_the_html_escaper`,
`test_the_company_is_in_the_route_so_a_link_lands_on_the_same_chart`,
`test_the_formula_box_asks_for_all_five_columns` and `test_the_app_layer_holds_no_sql`, which read
`api.py` to hold that no route carried SQL of its own.

**Fourteen were library tests all along, and are moved to `tests/test_catalog.py` unchanged in
substance.** Each called `catalog`, `metrics` or `removal` directly and used the app only to get a
project with rows in it: `test_nothing_is_pending_when_every_filing_has_been_transformed`,
`test_a_freshly_ingested_filing_is_the_only_thing_pending`,
`test_a_form_with_no_section_vocabulary_is_never_pending_sections`,
`test_pending_and_the_holdings_page_cannot_disagree` (now
`test_pending_and_progress_cannot_disagree`), `test_pending_narrows_to_one_filer_by_ticker`,
`test_pending_says_which_corpus_line_is_missing`,
`test_a_project_with_no_spans_table_says_so_rather_than_false`,
`test_pending_reads_no_whole_table`, `test_the_timeline_reads_no_whole_table`,
`test_rows_as_of_use_the_clock_the_project_declares`,
`test_the_metrics_list_still_answers_when_one_table_is_noteless`,
`test_a_removal_is_a_job_with_its_own_kind`, `test_removing_a_filing_leaves_the_others_alone` and
`test_a_removal_does_not_touch_the_project_files`. **This group is why the deletion needed an
accounting at all.** The two bounded-read tests are the only thing standing between `pending` or a
timeline and a full-table scan, and the two removal ones hold that a removal writes an execution row
of its own kind and leaves `jobs.yaml` byte-identical. None of that has a tool test, and all four
would have gone out with the pages unnoticed.

**One asserted a tool's own schema and is moved to `tests/test_filings.py`**:
`test_the_find_tool_and_the_find_route_take_the_same_forms` is now
`test_the_find_tool_takes_one_form_or_several`, which is the half of it that still has two sides —
the schema an agent reads, and `filings.find` under it.

**Fifteen asserted a behaviour that already has a test elsewhere, named here beside each.**
`test_the_timeline_route_needs_a_company` and `test_the_timeline_route_returns_every_vintage` →
`test_the_six_tools.py::test_each_of_the_six_says_what_it_needs_when_called_with_nothing` and
`::test_the_timeline_tool_returns_a_row_per_filing_per_date`.
`test_what_i_hold_shows_each_filing_and_its_stages` →
`::test_the_progress_tool_says_which_metrics_each_filing_reached`.
`test_a_value_traces_back_to_the_filing_under_it` →
`::test_the_trace_tool_names_the_filing_the_row_came_from`.
`test_the_pending_route_answers_what_the_service_answers` →
`::test_the_pending_tool_says_what_is_left_to_do`.
`test_a_removal_preview_removes_nothing` →
`::test_a_removal_preview_reports_a_count_and_removes_nothing`.
`test_a_removal_takes_exactly_what_the_preview_named` → the tool test of the same name.
`test_removing_what_this_project_does_not_hold_is_refused_by_name` →
`::test_a_removal_of_a_filing_this_project_does_not_hold_is_refused`.
`test_the_timeline_route_refuses_a_noteless_table_with_a_reason` and
`test_the_trace_route_refuses_a_noteless_table_with_a_reason` →
`::test_the_timeline_tool_refuses_a_table_that_cannot_name_its_filing` and
`::test_the_trace_tool_carries_the_same_refusal`.
`test_the_screen_route_refuses_a_noteless_table_with_a_reason` and
`test_a_metric_with_both_columns_is_unaffected_on_every_route` →
`test_starter_metric.py::test_a_screen_refuses_a_table_that_cannot_name_its_filing` and the five
`cannot name the filing` cases beside it.
`test_the_schedules_route_says_whether_a_clock_is_attached_here` →
`test_filings.py::test_no_clock_is_attached_on_a_stdio_server`, which holds the sentence the route
was quoting. `test_the_run_route_takes_a_kind_and_a_list_of_documents` →
`test_scoped_pass.py::test_an_unknown_kind_is_refused_by_name`; the other half of it checked that a
JSON body's `documents` was a list, which was the route parsing its own body and is now the tool
schema's job. `test_a_pass_over_nothing_pending_is_reported_as_such_over_http` →
`test_scoped_pass.py::test_a_pass_with_nothing_pending_runs_nothing_at_all`, which asserts the same
`note: nothing was pending`.

**Nine were two-door equivalence tests, and there is one door.** They existed to hold `/api` and
`/mcp` to the same answer, which is not a property a single surface can have.
`test_without_the_app_flag_there_are_no_pages` and `test_an_unknown_route_is_a_404_not_the_page` are
replaced by `test_mcp_http.py::test_nothing_outside_mcp_answers`, which is stronger than either: it
asks for the shell, two assets and five `/api` paths plus a POST and a DELETE, and wants 404 on all
of them. `test_health_says_what_this_scope_can_do` and
`test_a_write_below_its_tools_scope_is_refused` were `/api/health`'s `can` map and its 403 mirror of
a tool's scope; the scope itself is pinned at startup and held by
`test_mcp_http.py::test_the_scope_is_the_servers_and_not_the_callers` and
`test_the_surface.py::test_the_scopes_nest_and_none_of_them_is_empty`.
`test_the_find_route_takes_several_forms_comma_separated` was the route splitting one query string
into a list, which a tool argument does not need.
`test_a_filter_saved_on_the_page_is_the_one_mcp_lists` → `test_filters.py` and
`test_the_surface.py::test_a_screen_takes_clauses_or_a_filter_and_never_both`.
`test_metrics_list_define_read_back_and_remove` → `test_metrics.py`.
`test_the_table_reader_honours_as_of` → `test_mcp.py::test_sample_table_honours_as_of`; the one part
with no other home, a table whose clock the project declares in `time_columns`, moved to
`test_catalog.py`. `test_coverage_definitions_and_executions_answer` was three route smoke
assertions over `screen.coverage`, `catalog.definitions` and the execution log, each covered where
that function lives.

**20 dropped as markup, 14 moved to the library, 1 moved to the tool schema, 15 replaced by a named
test elsewhere, 9 dropped as the second door's half of an equivalence. 59.**

#### One behaviour had no tool behind it

**Nothing on the MCP surface sets a project's SEC contact.** `PUT /api/projects/{name}/settings` was
the only caller of `Workspace.set_user_agent`, and the six tools T-01 added do not include it —
`list_projects` *reports* a contact and nothing writes one. So with the pages gone the ways to set
it are `SEC_USER_AGENT` in the environment, or a line written by hand into the project's own
`.qanat/settings.yaml`. The function is kept with no caller rather than deleted, and
`test_projects.py::test_setting_a_contact_never_touches_the_project_files` holds the behaviour and
fails the moment something in `src/` starts calling it, so the note cannot go stale. **This is a
gap, not a decision**: an agent asked to ingest for a new project cannot give EDGAR a contact
address through any tool.

### Six capabilities that lived only behind the pages are tools

**`app/api.py` said the quiet part — *"a removal has no tool yet"* — and it was true of five more.**
The metric timeline, a trace of one value, how far a company's filings have got, what is left to do
across the project, and a removal with its preview: all six grew behind `/api` because the pages
needed them and the tool surface did not. An agent could not ask for any of them, so deleting the
pages would have taken real capability away rather than simplifying anything — including the
timeline and the trace built this week. They are tools now: `read_metric_timeline`,
`trace_metric_value`, `list_filing_progress`, `list_pending_work`, `preview_filing_removal` and
`remove_filing`. Four reads at `data`, the removal pair at `full`, which is the scope that put the
filing there — taking it back out is not a wider act than putting it in. Each one calls `catalog`
and `removal` directly and none of them goes near `/api`: two layers that can disagree is what the
Morae audit spent five High findings on.

**What a page did that a tool does not is draw, and that was the one real trade.** A timeline of two
filings disagreeing about one fiscal year is a picture, and an agent reads rows. So the timeline
tool names the disagreement instead: `disagreements` carries each date two filings speak about
differently, both values, the filing each came from and the day that filing became public, plus
`says` — the sentence to repeat. On a 10-K and the 10-K/A restating it: *about 2025-09-27, A25
(known 2025-10-31) says 0.25, and A25A (known 2026-11-20) says 0.275*. Nothing is computed that the
rows did not already carry; the crossing a chart drew is now read.

**The preview is its own call, not a flag.** A removal is the only irreversible thing on this
surface and the count is what makes it safe, so asking what a removal would take must not be a way
of asking for one. `preview_filing_removal` removes nothing — held by a row count across every
table it touches, before and after — and `remove_filing` says *destructive and irreversible* in its
own description. Measured over stdio on a project of 16 filings: the preview reported 698 rows
across five tables and the store was unchanged at 22,787; the removal took exactly those 698.

**The source-column refusal arrives through the tools whole.** A metric table that cannot name its
filing is refused by the timeline and the trace with the table, the missing columns and the
transform that rebuilds it named — the same sentence the screen gives, as a tool error with the
reason on it rather than a traceback or an empty list of points. Twenty tests cover the six, under
duckdb and under parquet, and each one calls through the dispatcher an stdio client talks to rather
than importing the service function, because the thing being added is the door.

**The pages and `/api` are still here.** This release adds; the deletion is the next one, and that
order is the whole point — a deletion that precedes its replacement is a capability loss.

### A metric table that cannot name its filing is refused, not narrowed

**`check` has refused a transform that does not declare `document` and `known` since the columns
existed. The read path did not.** `metric_rows` guarded with `if "known" in held:` and, when the
column was absent, quietly fell back to filtering on `date` alone — so a metric table written
before those columns existed, or by a transform that side-stepped `check`, answered a screen as if
every value had always been public. Measured: a table holding `subject · date · value` with
net margin 0.25 for FY2025 answered a read as of 2025-10-01 with 0.25, from a 10-K filed on the
31st. That is the one failure the as-of read exists to prevent, and it was reachable through the
screen, the trace and the MCP surface alike.

The read refuses now, and the refusal names the metric table, the column that is missing, and what
rebuilds it: a transform carrying `document` and `CAST(as_of AS DATE) AS known` out with the value,
the pattern the scaffolded starter metric already uses. **No fallback and no *source unknown*
label** — a row that cannot name its filing cannot be checked, so there is nothing to show with a
caveat on it. The same sentence comes back from every door, because a caller who has fixed one read
has fixed all of them. The Metrics page timeline refuses for the same reason rather than drawing a
chart whose every filing is blank, and the HTTP and MCP surfaces carry the refusal as an error with
the reason on it rather than a 500 or an empty list of points.

**The cost is a breaking read, and it was measured before the choice was made**: on one project, six
metric tables and 4,719 rows, not one carrying either column. Those tables become unreadable until
they are rebuilt. Re-ingesting the filings does not do it — the tables are computed by that
project's own SQL, which selects only `subject, date, value`, so the SQL has to carry both columns
out. **And the old table has to go before the pass runs**: a keyed metric transform writes
`append`, and an append into a three-column table drops the two new columns on the way in, leaving
the table narrow and still refused. The refusal says so rather than leaving it to be discovered.

**What was deliberately left narrow.** `progress` and `pending` report a metric with no `document`
as reached by no filing, so every filing shows as still owing it. That answers *what is left to
do*, not *what is a value worth*, and it is true: the table has to be rebuilt before it can be read
at all. `removal` still falls back to `(subject, date)` for a table with no `document` and
over-reports what it would take, which is the safe direction and is on the record separately.

### A trace names the filing its row came from, not the nearest one

**`trace_value` picked the last filing at or before the date**, which was the best rule available
while nothing recorded where a value came from. A row names its filing now, so the answer is read —
and the old rule was not merely approximate: on a corpus with a 10-Q between two 10-Ks, a value
computed from the 10-K was traced to the 10-Q, which reports no full year and contributed nothing.
The tagged facts shown under a value are that filing's too, so the chain a person checks a number
by no longer changes filing halfway down.

The read behind it is `metric_rows` — the same bounded read `metric_values` makes, carrying the
row's `date`, `document` and `known` — so a screen and a trace cannot disagree about which vintage
a date resolves to. A trace reports those two days beside the value, and the page says *the filing
it came from*. `GET /api/metrics/{id}/trace` takes an optional `version`, so a pinned read can be
traced on both axes: the formula that answered and the day it was asked about.

**A pinned version is still a read as of a date.** Pinning names the digest that produced a row and
says nothing about which filing was public; the `known` bound applies either way, and a pinned
screen at a date before the filing existed returns nothing rather than a number.

**A screen as of a past date, measured.** On a project where a 10-K/A restates FY2025 from 0.25 to
0.275 on 2026-11-20: a screen at 2026-01-01 answers 0.25 and at 2026-12-01 answers 0.275, the same
two answers whichever order the passes ran in, and the trace names `A25` then `A25A`. Ten tests
fail if the `known` bound is removed and the write-order one fails if the tie inside a date stops
breaking on `known`.

### The Metrics page draws a company's history, one line per filing

**A metric is a series and the page could not show one.** It could define a formula and trace a
single value; there was no sense of a history on it at all.

`GET /api/metrics/{id}/timeline?filer=` returns every vintage and picks none — which is the point,
because this is the page that exists to show that two filings said different things. Beside the
points it returns **which dates each filing covers**, read off the rows naming it, and **which dates
they disagree about**. Covering is a list of dates and not a span: nothing is inferred about the
gaps, because two filings may cover one date and neither supersedes the other.

The chart is inline SVG — the page is plain JS with nothing to compile and that does not change for
a chart. One line per filing, so a restatement is two lines crossing a date, with that date marked;
under it, a row per filing with the dates it covers and the disagreements picked out. The company
is in the route, so a reload and a shared link land on the same chart.

### `date` is the year a number is about, and `known` is the filing date

**Two columns were both holding filing dates.** `known` was right — the day the filing became
public. `date` was also a filing day, so there was no column for the period a number covers, and a
fiscal year with no filing day after it had nowhere to sit.

**A 10-K reports three years, not one.** Apple's 2025 10-K carries FY2023, FY2024 and FY2025; the
2026 one carries FY2024, FY2025 and FY2026. That is six values the product could compute, and it
stored two of them: the formula decided *which year a day belongs to* at write time, so only the
newest year each filing reported could ever reach a row. **FY2023 and FY2024 were computed and
thrown away.**

`date` now holds the fiscal year end. The starter metric writes one row per filing per year it
reports — six rows for those two 10-Ks, with FY2024 and FY2025 each carrying two, one per filing.
Nothing is discarded, and which year a day belongs to became a **read**: a screen as of D takes the
newest `date` whose `known` is on or before D.

**And that opened a leak, so this closes it too.** With `date` holding a filing day, filtering a
screen on `date` was an accidental guard — `date` and `known` were the same day for a row's first
reporting. With `date` holding a period end, FY2025 reads as true from 2025-09-27 while the filing
carrying it was not public until 2025-10-31, and a screen at 2025-10-01 returned a figure nobody
could see. `metric_values` filters on both columns now, and the scaffold's `time_columns` points the
as-of views at `known`. Three tests fail if the `known` bound is removed.

**A filing reaches a metric when a row names it**, which is exact where it used to be a rule about
nearby dates. On a corpus of two 10-Ks and two 10-Qs the 10-Ks read as having reached `net_margin`
and the 10-Qs read as having reached nothing — which is true, and what the old guess hid: a 10-Q
reports no full year and contributes no value.

### The starter metric keeps the years a filing restates

**The contract could hold every vintage and the shipped formula still wrote one row per date.**
`net_margin` dropped the restatement twice before the key ever saw it: `row_number() … rn = 1` kept
only the newest year each filing reported, and the ASOF join then picked one filing per date.

**A 10-K reports the year before it as a comparative**, and that is where a restatement lives. The
formula now keeps every full year a filing reports, decides *which year applies on a day* only from
what was public by then, and emits a row for **every** filing that reported that year — so a fiscal
year normally appears twice, once from its own 10-K and once from the next one.

On a project holding two Apple 10-Ks and two 10-Qs between them, `metrics.net_margin` goes from 4
rows to 7: every date before the 2026 10-K now carries both what was said at the time and what the
2026 filing says about it, each with its own `document` and `known`. The two agree here — Apple did
not restate that figure — and **both rows exist anyway**, because nothing can know in advance which
restatement changes a number.

A project holding one 10-K is unchanged: one row per date, one filing behind it.

### A metric row names the filing it came from

**A metric value was keyed by `(subject, date)`, so the second filing to speak about a day replaced
the first.** A filer restates a year as a matter of routine, and the number somebody had already
been shown was gone — which is what *data once served is never replaced automatically* refuses,
reached through the key rather than through a job. The scaffold's own comment beside that key
claimed the opposite was happening.

A metric table now carries two more columns and a wider key:

| | |
| --- | --- |
| `document` | the filing the value came from — the word facts and spans already use, deliberately not `source`, which on both of them means the connector that fetched the row |
| `known` | the day that filing became public |
| key | `(subject, date, document)`, so each filing's vintage is a key of its own and the store's `now` view keeps all of them |

**`date` and `known` are two different days.** A value is *about* one and *known* from another. For
a series dated by filing day they are the same column twice, which is why one was enough until a row
could be restated.

`define_metric` requires both columns and names both when a formula omits them. `transform_sql` —
the wrapper every defined metric runs through — used to select exactly three columns and so dropped
them however carefully a formula named them; it selects five now. The scaffolded `net_margin` carries
the filing its annual figures came from, which is the one the ASOF join picked, not the one whose
date the row sits on.

`removal` takes a filing's metric rows by `document` instead of by `(subject, date)`, so removing a
filing that was later restated no longer takes the restatement with it. A metric table with no
`document` column falls back to the old join, which over-reports — and over-reporting what a
removal takes is the safe direction, because the count is shown before it acts.

**Not here:** the shipped `net_margin` still writes one row per date. It keeps only the newest year
each filing reports and then picks one filing per date, so a restatement is not yet visible on the
metric the product ships. That is its own task.

## 0.12.3 — 2026-11-14

**Running the transforms used to mean running all of them over everything.** Ingest one 10-Q and
Qanat re-parsed every filing held, and rebuilt `normalized.facts` and `normalized.spans` from
scratch. The work grew with the corpus and not with what arrived, and a whole-table rebuild writes
over rows that have already been answered with — which is what
*data once served is never replaced automatically* refuses. Found while driving the pages by hand.

### A pass can be the size of what is missing

`catalog.pending` says which held filings have no facts, no sections, or no value for a metric. It
is `progress`'s three rules asked of the whole project rather than one filer, and the metric rule
now lives in one place so the two cannot disagree. Served at `GET /api/pending`, and not as an MCP
tool: an agent asks `read_company` and reads the counts, which is exactly where `progress` already
sits.

`run` takes a scope. `{"pending": true}` works it out — each parser gets the filings missing its
output, a metric runs when some filing has no value, and **a transform with nothing to do is not run
at all**, so it leaves no execution behind. `{"kind": "facts", "documents": [...]}` is one filing's
worth of one job; the caller names the kind and the project says which definition that is.

**The scope is applied in `ctx.read`, so a project's existing transform scripts need no edit.** The
scaffolded parsers loop over `ctx.read("raw.documents")` and build a frame from what they are
handed. Hand them three documents and they are a three-document pass.

**And the write no longer rebuilds the table.** `Store.replace_rows_for` drops the scoped documents'
rows and appends the new ones under one lock, so every other filing's rows are not touched at all.
That is the half that is about served rows rather than about speed.

What it refuses, by name rather than by silence: a screen cannot be narrowed (it reads the whole
graph as it stood on a day); an ingestion job takes no scope; a transform whose output carries no
`document` column cannot say which of its rows a scoped pass owns; and `ctx.sql` naming the
documents table during a scoped pass is refused the same way it is refused during a screen — it
would read around the scope. **`{"documents": []}` does nothing** rather than falling through to a
full re-parse.

**A SQL transform cannot be narrowed, and that is not an error.** It names its own inputs, so
`{"pending": true}` runs it whole and says so. Only an explicitly named definition *and* scope is
refused — there the caller asked for something that cannot be honoured.

**A whole pass is still what `POST /api/run {}` and the clock do.** Re-reading every document is how
a parser change is applied, the stored bytes exist for it, and nothing here takes it away.

### A metric is stale, not unreached

**A filing used to read as having reached a metric when the filer merely had a newer value.** A
metric row is keyed by subject and date and names no filing, so the page had to guess — and the
guess it made was *does this company have any value dated at or after this filing's date*. One
newer filing therefore marked every older one done, including filings nothing had parsed.

**And the same guess decided whether the metric transform had work.** An older filing's facts could
land while the metric was skipped, so the row it should have written was missing for good. Nothing
re-runs a transform that reported `ok`. Before the scoped pass, `Run the transforms` re-ran
everything and this could not happen — the skip is what introduced it.

Three questions now, each asked of the thing it is about:

| Question | Rule |
| --- | --- |
| has *this filing* reached a metric? | the metric holds a row at `(subject, that filing's date)` — the join `removal.py` already makes |
| does *this transform* have work? | a table it reads was written after the tables it writes, read off `updated_at`, which is `max(ended_at)` over the successful executions that wrote it |
| should a *control* be offered? | the filing has no row **and** the metric is behind something |

**Staleness comes off the run log and not off row dates**, because `freshness` compares the newest
*day* each side holds and a backfilled filing moves neither maximum. The third rule is what stops
the strict first one from making the button permanent: a filing a formula legitimately yields
nothing for shows `0 of 1`, offers no control, and does not hold the button open.

`counts.metrics` is gone from `/api/pending` and `counts.stale` and `stale` take its place. It
summed a per-filing answer to a question that is not per-filing, and that sum is what did the
damage.

### A metric reads facts, so it cannot be asked for a filing that has none

The row control for metrics was drawn whenever a filing had no metric value,
including when that filing's facts had never been parsed — and then it could not work. With no
facts table at all it failed with `upstream table(s) not there yet`; with a facts table that simply
did not hold this filing, **it reported `ok`, wrote 0 rows, left the mark where it was and said
nothing.** A green answer and no change is the worse of the two.

`pending` now says what a filing is waiting on, read off the metric transforms' own `reads` against
the tables the project names as its corpus — so a project whose metrics read something else is not
told it waits on facts. The control is drawn disabled with the reason, and
`{"kind": "metrics", "documents": [...]}` for filings with no facts is refused by name instead of
succeeding emptily. `{"pending": true}` was never affected: it parses the facts and then runs the
metric, in that order.

### The pages ask for what is missing, and say when they are working

The transform button on Find & ingest is gone. It was the same action as the one on What I hold and
the worse place for it: that page chooses filings and cannot say what else in the project is still
missing something, so it could only ever offer a pass over everything. The sentence after a landing
names where to go instead.

On What I hold the button is enabled only when something is pending and says how much, disabled with
*nothing to transform* when it is not. Each filing row carries a control per kind — facts, sections,
metrics — shown only where that kind is missing, and never on a form with no section vocabulary,
because n/a is not work to do. A running control becomes a spinner, the row's other controls go
quiet, and when it ends the page is redrawn **from the server**: a count the page worked out itself
is a count that can be wrong.

### The pages remember where you were

**Leaving a page and coming back through the nav used to throw away everything you had done on it.**
Search a ticker on Find & ingest, look at What I hold, come back: an empty form. Pick a company,
visit Metrics, come back: nothing picked.

Four of the pages already kept their state in the URL — `#/holdings/0000320193`, `#/metrics/pe`,
`#/filters/cheap`, `#/tables/normalized.facts` — and the browser's own Back button always restored
them, which is what says the router was never the problem. **The nav was.** Its links are written
once and bare in `index.html`, so clicking one meant *go to that page's empty state*. They are now
rewritten on every route to point at where that page last was. Settings is left alone, because it
sends itself to `#/settings/empty` when there is no project.

**And Find & ingest kept nothing at all**, so there was nothing to come back to even with a correct
link. The search is part of the route now — `#/filings?companies=AAPL&form=10-K,10-Q` — which gives
it a Back button, a reload and a shareable link like every other page. Its answer and **the filings
ticked for ingest** are held in the page's memory keyed by that query, so returning draws what EDGAR
already said and asks nothing: the SEC is rate-limited and going back and forth is the point of the
page. Pressing Find always asks again. A reload clears the memory and keeps the hash, so the search
re-runs — a reload is the one gesture that means *get this again*.

### One search, several form types

`find_filings` and `GET /api/filings/find` take one form or several, so a filer's 10-K and 10-Q
history comes back as one list instead of two searches whose results cannot be read together. The
page's dropdown is a row of checkboxes; ticking none still means every form. `limit` keeps its
meaning — the newest N per company across the forms asked for, not N of each, because a per-form cap
cuts the history at a different date for each form.

Finding stays unrestricted and ingesting stays narrow: an 8-K in the results is still marked
`not today`.

## 0.12.2 — 2026-11-10

**The documents had drifted off the code, and three of them agreed with each other.** Found by
reading the README against 0.12.1 rather than against the other docs.

### The README says what 0.12.1 does

It still described the pipeline the way it worked before the job model, and contradicted itself
inside one file: line 155 called a metric "one metric, one table, in the metrics stage" and line 246
said "there is no metrics layer ... a metric is a query over the facts". The second is the old
position. It also claimed SEC EDGAR was "one connector among five" eight lines above the paragraph
saying there are two, offered `screen` and `universe` for a tool and argument now called
`screen_companies` and `companies`, and said a filter "is not stored here" when `save_filter`,
`list_filters` and `filters.yaml` had shipped.

**The missing line was the one with legal weight.** A public repo and a PyPI package said nothing
about the output not being advice. There is one near the top now.

The file is three sections -- what Qanat is, how to use it, why Qanat -- and 275 lines against 403.
The project-file samples, the stage contract and the transform snippet moved to `docs/words.md` and
`docs/contract.md`, which already held them.

### A count a document publishes is now held by a test

**The README, `docs/agents.md` and `docs/dataflow.md` all published 14/20/28/33 tools for a surface
that had grown to 17/24/33/41.** `docs/dataflow.md` also listed `list_pipeline`, `screen`, `plan`,
`run`, `list_history` and `lineage`, none of which are tools.

The ceiling that used to catch this, `test_the_count_at_each_scope_has_not_grown`, was deleted on
purpose in favour of `test_the_scopes_nest_and_none_of_them_is_empty` -- a fixed number was a
measurement read as a rule, and once every scope sat on its number it only blocked the next honest
addition. **But `CLAUDE.md` kept naming the dead test**, so the table claimed a rule that nothing
held, against its own line that a rule with no test does not belong there.

`test_the_published_scope_counts_are_the_real_ones` reads every markdown file in the repo, takes any
line naming a scope in backticks and carrying a bare integer, and compares it against `tools_for`.
It asserts it checked at least four such lines, so deleting the tables is not a way to pass.

### Smaller

- **The `sql` extra is gone.** It held `sqlalchemy` for the SQL connector that 0.12.0 deleted, and
  nothing in the package has imported it since. The former SQL extra no longer resolves.
- `CONTRIBUTING.md` listed a `migrate` verb the CLI does not have -- a 0.10.x project is refused at
  load with the keys it got wrong named -- and listed `metrics.yaml` as a live job file. It now
  names `filters.yaml` and `universes/<id>.csv` instead.
- `docs/words.md` listed a `universes.yaml` that does not exist. A universe is a csv under
  `./universes/`, and `filters.yaml` was missing from the table.

## 0.12.1 — 2026-11-09

**Six issues, closed the day 0.12.0 shipped.** Four were found on 2026-11-03 and survived the
release; two of those were about 0.12.0's own change, which is how they were found — checking the
open issues against the version actually being published.

### The docs stop teaching what 0.12.0 deleted

`qanat init` wrote `connector: sec  # swap for rest, sql or csv when you have a feed`, and 0.12.0 is
the release that deleted all three. **`Connector` is `str`, not a `Literal` of the roster**, so a
dead name passes load, passes `check`, and fails when the job runs — the user follows the comment in
the file they were handed and finds out late.

Both connector docstrings showed `mode: replace` in the example block, which `_no_replace` refuses at
load. An example nobody can run, printed where people learn the shape.

**The guards are the part that lasts.** `test_the_config_qanat_init_writes_names_only_a_live_connector`
parses `JOBS_YAML` and checks every declared connector *and every comment* against `ADAPTERS`.
`test_a_connectors_own_example_is_a_config_that_loads` parses each docstring's block and runs it
through `IngestionJobDefinition`.

**There is no src-wide grep for the retired names, on purpose.** `csv` is also the English word for a
file format and `sql` is a file extension, so `a csv a connector can point at` and `net_margin.sql`
both match any pattern loose enough to catch the real defect — eight false positives on the first
run. The tests check the artifacts a user copies instead.

### A save loses nothing the file already said

Three things, and the guard was the interesting one:

```python
if yaml.safe_load(text) != data:      # `data` is what the checklist just built
```

**A field missing from a dump checklist is missing from both sides, so they agree.** The guard could
never catch the one thing it was for, and `mode` was absent from `_dump_ingestion` for exactly that
reason. It now compares against the file on disk and refuses a write that drops a key, naming it:
`refusing to write jobs.yaml: it would drop ingestion_job_definitions[filings].timeout`.

Scoped to **fields lost from an entry that still exists** — removing a metric removes its whole
definition, and the last one removes `transform_job_definitions:` with it. Those are real edits, and
16 tests said so when the first version refused them.

- **An unchanged part is no longer written.** Saving a filter rewrote `jobs.yaml` every time; churn
  that hid the one rewrite that meant something.
- **The round-trip test is walked off the models**, so a field added later is covered without
  anybody remembering to come back.

### A blocked clock says what is exclusive, not what is adjacent

With no scheduler attached, `list_subscriptions` offered `qanat schedule` and
`qanat serve --mcp --schedule` as if either would do. **The first cannot work from where the caller is
standing**: that caller is the stdio server, it holds the store's only writer, and a standalone
recorder exits naming its pid. The message now states the exclusion before the command it rules out,
and the test asserts that ordering.

`next_due` is unchanged, which is the second of the two options the issue offered. A due time is a
fact about the cron line; whether a process reads it is answered once, by `clock.attached`.

## 0.12.0 — 2026-11-09

**Coming from 0.10.2, this lands two releases at once.** 0.11.0 was written up and
dated below and **never published** -- there is no `v0.11.0` tag and PyPI went
straight from 0.10.2 to this. **So read the 0.11.0 section as part of this
upgrade**, and in particular: a job is four objects, `sources:` and `steps:` are
gone, a metric is a transform writing its own table, and **a 0.10.x project is
refused at load rather than converted.**


### `qanat serve` starts without a project, and holds a home folder of them

**The app could only start inside a project.** `qanat serve --app` anywhere else
stopped with *"no qanat.yaml found here or in any parent directory"*, so a person
had to `qanat init` in a shell and `cd` before the pages existed at all.

Projects now live in one **home folder** -- `--home`, then `QANAT_HOME`, then
`~/qanat`, wherever it is started. Started inside a project in the home, that
project opens; inside one elsewhere, it does not, and a line says so -- Qanat
writes into its home, so the home is never a folder that just happens to hold a
project. The folders with a `qanat.yaml` are the list; nothing else records it.

- **The app opens on the project changed last.** Each project keeps `created_at`
  and `last_updated` in `.qanat/state.yaml`. Only a change stamps `last_updated`
  -- an ingest, a run, a saved metric, filter or contact, a job ending -- so
  opening and closing never reorder the list.
  With no project at all, every page goes to **Settings** with *"There is no
  project to open."* and the cursor in the new project's name.
- **Settings** lists the projects with their status -- `running` and which job,
  `idle`, `in use` by another program (from its `.qanat-lock`), or `closed` --
  creates one by name, opens one, and deletes one after the name is typed back.
- **The SEC contact is set per project**, in `.qanat/settings.yaml`. It feeds the
  `${SEC_USER_AGENT}` the scaffold already writes, so two projects can send two
  contacts, and it wins over the shell's. `.qanat/` ignores itself in git.
- **Two themes**, white (as before) and dark, kept in
  `.qanat-home.yaml` beside the projects.

**Over MCP a session works in one project.** Five tools work on the home folder:
`list_projects`, `select_project` and `close_project` at `data`, `create_project` at `full`,
`delete_project` at `authoring`. Until a session selects a project every other
tool refuses and says to ask the user which one; after that no tool takes a
project name, and every answer starts with the project it came from. Two
sessions can work in two projects at once, each with its own store and lock.
Over stdio the folder is the project and none of the four is offered.

**`delete_project` deletes nothing without `confirm`**, and says what would go.
It is refused for the session's own project, one another session or the app is
working in, one with a job running, and one another program holds.

**The app opens one project at a time.** The project being worked in has a
**Close** button, and every other project's **Open** is disabled until it is
closed; the server refuses a second open too. **MCP follows the same rule:**
`close_project` (at `data`) lets the session's project go, and `select_project`
on another project is refused until then. Closing lets the project go -- its
writer lock with it, so the CLI can use it -- unless an MCP session is still in
it, and is refused while a job runs. After a close the app stays closed rather
than jumping into another project.

**Settings shows each project's SEC contact as a column** (set, from the shell,
or not set), edited per project in a panel under the table that says which
project it saved for. Theme and home folder sit apart, under **App**. The table
does not move when a project opens or closes, and lists **Created** and **Last
updated** -- the second is "—" until something is done in the project.

**A browser can no longer run an old page against a new server.** The page
files are read once when the server starts and loaded by addresses stamped with
their content, so neither a stale cache nor a server started before a change
can mix two versions. That mix is what showed "never" for dates the old server
did not send.

**The bar reads Qanat, with a mark:** a Q drawn as a water drop with the well
inside, in the accent colour, and the same mark as the tab icon.

**One process now holds several projects.** `create_app` still serves a single
project when handed one, which is what every test and `state` caller does.

### `.qanat-lock` names the holder, so a refusal says where to go

**`StoreBusy` only knew that a file was locked.** The operating system's lock
carries no pid, no port and no idea which doors the holder serves, so the
refusal could offer general advice and nothing specific -- *"stop whatever is
serving this project"*, with no way to say what that was.

A serving program now writes a note beside the store naming itself: pid,
`started_at`, the address it serves on (or `stdio`, or `no port` for the clock),
its doors, and the project. A program that is refused reads it:

```
qanat serve: .../data/meta.duckdb is held by another process.
  ...
  Held by pid 43164 on http://127.0.0.1:8481 (mcp).
  One program holds the store at a time. Either stop it, or give it
  the door you wanted: a second door costs nothing, a second program is refused.
```

**That last line is the one worth having.** Somebody starting a second program
almost always wanted one program with two doors, and nothing said so.

**The note is advisory and the DuckDB lock stays the authority.** A `kill -9`
leaves it behind, and a stale one is harmless precisely because nothing trusts
it: if the lock can be taken, the holder is gone, so the note is overwritten with
no prompt, no warning and no flag. A note naming a dead pid says *"no longer
running"* rather than sending somebody after a process that is not there.
Failing to write it is never a refusal either -- a read-only store directory
still serves.

A parquet store keeps it at `data/.qanat-lock`. A DuckDB store names it after
the file, `corpus.duckdb.qanat-lock`, because two projects may sit in one
directory and one shared note could not say which was held.

**And `serve_http` never closed its store.** `serve_stdio` closes its session in
a `finally` and the clock path closes in one too; here the return followed
`uvicorn.run` and nothing let go. It surfaced as a note outliving a Ctrl-C, and
the fix is the `finally` the other two paths already had.

### The key registry leaves `meta.duckdb`, so a reader can pick the current row

**A program that never opened the metadata file returned every version of a
corrected row, and nothing said so.**

A correction is a new row beside the old one, on purpose. Picking the newest per
key needs to know which columns identify a row, and that registry lived in
`meta.duckdb`. `_load_keys` returns an empty map when the metadata file is shut
-- rightly, because opening it is taking the writer lock, which is the one thing
a parquet store exists to let a reader skip. `_current` then found no key and
**skipped the `row_number()` pick entirely**. The `now` view was still built,
because the engine columns were there, so the absence reported itself nowhere.

Measured on a store with one key and two versions of one row under it:

| reader | keys | rows back |
| --- | --- | --- |
| before, metadata file shut | `[]` | **2** |
| after | `["sym"]` | 1, the newer |

The registry is a tiny map of table name to key columns, so it is a plain file
beside the store now -- `.qanat-keys.json`, named after the file at a DuckDB
store -- written through a temp-and-rename like every other file here, and read
with no lock at `__init__`. `_qanat_table_key` is out of `META` and is no longer
created.

**A store written before the move migrates itself.** Its keys are lifted out of
the old table the first time something opens the metadata file for its own
reasons. A parquet store whose file is absent *and* whose metadata is shut keeps
the old behaviour and says so -- the alternative is a reader taking the writer
lock, which is the thing being fixed.

What stays in `meta.duckdb`: the job, execution, event and definition-version
tables. Those are row-at-a-time, appended, and have exactly one owner.

### A serving program takes the writer lock while it starts

**`meta.duckdb` is the writer lock, and it was taken too late.** A parquet store
is `tables/` plus `meta.duckdb`; DuckDB holds an exclusive lock on the second,
and **a read-only attach does not escape it** -- measured on duckdb 1.5.6, a
second process is refused in both modes while the first holds the file.

Every real write path already reaches it before touching a file, because
`filings.ingest` and the runner both call `open_job` and `open_job` calls
`_meta()`. **So the lock already was the writer lock. Only the moment was
wrong.** `__init__` leaves it closed and the attach is lazy, which is right for a
reader and wrong for a program about to serve:

| after | `meta.duckdb` open |
| --- | --- |
| opening the Store | no |
| writing a table | no |
| `remember_key`, or any job | **yes** |

What that cost: **two servers on one project with different ports both started**,
both answered reads, and the second failed on its first write -- an hour later,
as a 500 on a page, with nothing naming the process that held it. `serve_http`
carried the comment *"open now, so a busy database is reported at startup"*, and
on a parquet store that comment was false.

`Store.take_writer_lock()` is now called while `qanat serve`, `qanat mcp` and
`qanat schedule` are starting, **before any port is bound.** A reader must not
call it -- skipping the lock is the whole point of a parquet store, and
`test_opening_a_store_does_not_take_the_writer_lock` holds that a plain open, a
data write and a read all leave it shut.

**Over stdio too, and that is deliberate.** A server already holding the store
used to make an agent's tools fail on the first ingest; now `qanat mcp` exits
non-zero with the reason on stderr, which looks worse and is better.

`qanat check` is untouched and still answers against a held project: it reads the
project files and never opens a store.

### The pipeline page, and taking a filing back out

**Every page answered what came out. None answered what is running, or how to
remove something.** Asked for on 2026-11-09 while reviewing the pages.

**`#/pipeline`** lists every definition with the schedules pointing at it and
what has actually run. Two of its three routes already existed with no page;
only `GET /api/schedules` is new, and it exists for the one thing the project
cannot know -- **whether a clock is attached in this process.** A schedule is
declared in the project; a clock is a property of the program that is running,
so a server with no `--schedule` says *"nothing in this process reads a cron
line"* rather than "updating daily". A definition and a schedule stay two
objects: the page puts them side by side, which is a display and not a model.
`behind` is the column worth reading -- a stored table only knows the days its
last run covered, so a read past that quietly returns an older value.

**A filing can be removed, and the removal says what it takes first.**
`GET /api/filings/{accession}/removal` names the rows and removes nothing;
`DELETE` takes exactly those. On a real 10-K: 1 filing, 880 facts, 23 sections
and 2 metric values, 906 rows, and the removal took 906. **The metrics cascade
is the one that surprises** -- a metric row is keyed by subject and date, not by
document, so nothing in it says which filing it came from. The preview resolves
that join rather than saying "and some metrics".

**A removal is a job, not a job definition.** A definition lives in `jobs.yaml`,
has a script or a connector, and **a cadence can point at it so it runs again.** A
removal has no script, writes nothing, and must never run twice -- a standing
`delete-this-filing` definition that a cron line could fire walks straight into
*the clock deletes nothing*. So **`jobs.yaml` never changes and no third
definition type exists.** `_qanat_job.kind`, until now only ever `ingestion` or
`transform`, takes `removal`; `schedule_id` is null, which is the ad-hoc path the
store already calls first-class. **`definition_id` carries the accession**,
because a removal has no definition -- which stretches the column's name, and
`definition_version` does not resolve for a removal row. The alternative was a
column on `_qanat_job` used by one kind of three.

**An as-of read changes retroactively, and the confirmation says so.** Qanat
answers as of any past date; a removal means an answer somebody was already given
stops being reproducible. That is the real cost of the feature and `preview`
returns it as a sentence so a caller has something to show.

`Store.delete_where` is the second thing here that removes rows, after retention.
It is narrow on purpose: no definition reaches it and no cadence can point at
one. Its predicate carries its own literals and takes no parameters, because the
parquet path hands the select to `COPY`, which takes none -- one shape for both
store kinds beats a signature that quietly ignores its arguments on one of them.

### `qanat serve` is the HTTP server, and the doors are flags on it

**`qanat mcp --http` had stopped describing its own program.** Over stdio the
process is the client's child -- no port, no HTTP, and a clock cannot live in it.
With `--http` it was an HTTP server that happened to carry MCP on one endpoint.
Those are two programs rather than two settings, and **`--http` was the tell: a
flag that changes what the program is belongs in the verb.**

It was wrong a second way once the pages arrived. An HTTP server carrying only
pages was still called `mcp`, and `/mcp` was on the port whether the person
wanted it or not -- `create_app` always mounted it and there was no flag to take
it off. One engineer wanting a browser does not want a tool endpoint exposed
beside it.

    qanat mcp                      stdio. The agent's child process
    qanat serve --mcp              /mcp only
    qanat serve --app              the pages only, nothing at /mcp
    qanat serve --mcp --app        both, one program
    qanat serve --app --schedule   the pages and the clock
    qanat schedule                 the clock alone, no port

**The verb names the program and a flag only ever adds a door.** Never
subtracts: there is no `--no-mcp` and no `qanat app`, so each arrangement has
exactly one spelling and no two spellings can disagree. `qanat serve` with no
door is refused -- serving nothing is not a default. `qanat mcp --http` and
`qanat mcp --schedule` exit 2 and name where they went, rather than dying in
argparse as an unrecognised argument.

**`serve` came back and it is not what it was.** It went in 0.10.0 because it
forced the clock on, with `--no-schedule` to turn it off and no way to run the
clock alone. Splitting out `qanat schedule` fixed that, and the clock stays an
optional flag here. **Five verbs:** `init`, `check`, `mcp`, `serve`, `schedule`.

**Doors are free and programs are not.** Two doors in one process share one
store and one lock, so they can never be two writers; two `qanat serve` on one
project is the thing that breaks, because the store takes one writer.

### An app door, for the one engineer running this Qanat

`qanat serve --app` serves pages and a JSON API at `/`, and `--mcp --app` puts
them beside `/mcp` in the same process, behind the same Host and token guard.

Everything an agent could do over MCP and a person could not see: which filings
exist and can be ingested, which are held and how far each has got -- raw,
facts, sections, metrics -- which metrics exist and what one value rests on,
the saved filters, and any table's rows as of a date.

- **Two doors over one service layer, and neither calls the other.** The app
  API covers what a page needs and an agent does not; MCP keeps tools no page
  calls. A route reads its arguments and calls one function.
- **`catalog.py`** holds what `mcp.py` used to work out inside five handlers --
  the table listing, describing, sampling, tracing, and the freshness check
  behind `list_definitions` -- so the page and the tool cannot drift. Plus two
  answers a page needs and no tool gives: a filing's progress and a value's trace.
- **A write follows the scope.** A route is allowed when the tool doing the same
  write is offered at the server's `--scope`. Only the page shell (`/`,
  `/static/*`) passes without the token; the page asks for it.
- **`remove_metric`'s refusal names the saved filters that use the metric.** It
  said nothing here could check, which stopped being true with `filters.yaml`.
  Still refused without `force`, because a caller's own filter cannot be seen.
- **`metrics.formula`** reads a metric's formula back out of its generated script.
- **The page runs the transforms.** Ingesting lands raw documents only; facts,
  sections and metrics come from the transforms, and a person running Qanat by
  hand had no way to start them. `runner.run` is what `run_project` called
  inline, and the page calls it with `ingest` off so it does not re-poll a feed.
- **`find_filings` says `ingested_pile`** as a value, beside the sentence that
  already said it, so a caller choosing what to ingest reads it rather than
  parsing prose -- and the page stopped guessing.

### Fixed

- **`sample_table` with `as_of` refused any table whose clock the project
  declares.** `store.read` asked only the default column names and never
  `time_columns`, so `raw.documents: published_at` -- in every scaffolded project
  -- was "a table with no time column". Found by running the app door's table
  reader against a live project; both doors share the fix.

### The operator's filters, saved in `filters.yaml` and run by name

**This reverses "nothing here stores a filter".** That rule was right while it
held: the named-filter wrapper inside `clauses` was echoed back unread, so it was
removed. What changed is who a Qanat is for -- one engineer running their own,
with no login and no roles -- so a filter they save is the operator's, the same
way the metric set is, and a scope still is not an identity.

- **`filters.yaml`**, a tool-written file beside `jobs.yaml`. Not in `jobs.yaml`,
  because that file means what runs and **a filter does not: it writes no table and
  runs on no clock.** A screen compares clauses against metric tables that are
  already stored, so a stored result would buy nothing and go stale.
- **`list_filters`** (`research`), **`save_filter`** and **`remove_filter`**
  (`authoring`). Saving checks each clause the way a screen would, including that
  the metric exists, so a filter that cannot run is refused when it is written.
- **`screen_companies` takes `filter` or `clauses`, never both**, and the answer's
  `filter` names the saved id it ran, or null. `clauses` is no longer `required` in
  the schema; calling with neither is still refused, by the handler.
- A filter carries **no version number**. The answer's `applied` is the record.

### Two connectors, because the product is one pipeline and not a way to build any

`rest`, `sql` and `csv` are gone. **No shipped project declared one** — the examples use `sec` and
`yfinance`, and the only thing left reaching for `csv` was the test suite, which now registers its
own `seed` adapter and keeps its fixture off the network. A project that can declare an arbitrary
HTTP feed is a general ETL tool; being a fixed pipeline instead is what keeps the surface small
enough to drive by asking for things.

`Connector` was a `Literal` of five and is now `str`, with **the registry as the roster**: `check`
refuses a name nothing implements and lists the ones there are. An unknown connector used to reach
the first poll and die on a `KeyError` inside the adapter lookup, naming no file. So registering an
adapter is something a developer extending the package does, and not something a config can do by
spelling a word.

`${VAR}` expansion moved from `rest.py` to `connectors/env.py`. It was never about HTTP — `sec`
reads the contact address through it, and that is the caller left.

### A definition carries one schedule

**This reverses the relaxation that made a cadence a row.** That change bought two things and only
one of them was worth having. *Two selections on two cadences* is the request the job model exists
for — Microsoft daily, Apple weekly — and it is two definitions with one schedule each, so it still
holds. *Two cadences over one selection* was the other half: over a single selection the finer cron
already does everything the coarser one would, so the coarser one is the same fetch again on a
subset of its ticks. `check` refuses it now, and names which schedules to drop.

Asking `subscribe_filings` for a selection it already polls at a different hour **moves** that
subscription's cadence rather than writing a second one beside it.

### Two clocks may not poll one company

A definition may overlap another freely: it records what somebody decided to follow, and by the
time a project follows a dozen companies nearly every pair of definitions shares one. **Overlap
only costs something once both are on a clock** — then the same row is fetched twice from a host
that rate-limits, and the second fetch cannot land a row the first did not, because the `key:` sees
to that. So `check` refuses two *scheduled* definitions that poll one company into one table, and
names the company and, where there is one, the form.

**One rule, both connectors.** `sec` and `yfinance` both name their selection `companies:`. What
`sec` adds is a form, and one filer across two different forms is two piles of documents rather than
one pile twice — so the forms have to meet as well. **A definition naming no `form:` means every
form** and overlaps anything, which covers an unrestricted `sec` definition and every `yfinance` one
with no branch of its own. Two definitions on one table with *different* connectors are left alone,
because they fetch different things.

It compares selections as written, so a ticker and the CIK behind it read as two companies, and two
different `from_universe` baskets sharing a symbol are not caught. Both are misses rather than
false alarms. **Resolving a ticker and a CIK to one company wants a company index** — `sec` does it
today by asking EDGAR, which is a network call and so closed to a validator that runs on every
edit.

### A subscription is one edit

`subscribe_filings` wrote its definition and then its schedule, as two edits. **A schedule the
contract refused left the definition behind it in the file** — no cadence on it, and nothing to say
it was half of a call that failed. It is one draft and one validation now, so a refusal touches
nothing.

### `qanat init` ships the spans producer, and an empty list stops meaning two things

**0.11.0 shipped both ends of a join and nothing that makes it.** `sections.py` splits a filing
into its Items, `reading.py` has three tools that read a `spans` table, `models.py` declares
`Corpus.spans`, and `ingest_filings` closes every successful landing by telling the user to run the
transforms "to get facts and spans". **The scaffold wrote `parse_facts.py` and no producer for
`spans`**, and named `facts` under `corpus:` and not `spans`.

So on any scaffolded project `list_sections`, `read_section` and `search_documents` could not run at
all, and `read_company` returned its sections half as `[]`. Generality was not the reason for the
asymmetry: `parse_facts.py` imports `qanat.xbrl` and is exactly as connector-shaped as a section
splitter is.

#### The empty list was the dangerous half

`read_company` collapsed three different situations into `sections: []` — no `corpus.spans` at all,
a table named but never built, and a filing whose form has no Item vocabulary. **Only the third is
an answer.** A caller cannot tell them apart and reads all three as the third, which is how an
agent reported that Apple's filings in a project carry no readable prose, numbers only, while the
prose sat in the store the whole time.

`list_sections` got this right in the same release — it raises with the fix in the message — and
`_spans_for` caught that same error and returned `{}`. The rule the product already states
elsewhere, in `check_coverage`'s own description: a screen before the oldest row *"returns a list of
nobody — which is not the same answer as nobody passing."*

Now the `sections` key is **absent** when it cannot be answered, and `sections_unavailable` carries
the reason and names the fix. The honest empty list is unchanged.

#### A tag becomes a space

`examples/sec-10k/transforms/split_sections.py` built its text as
`"".join(parse(raw).itertext())`, which closes one table cell against the next: `<td>12</td><td>34</td>`
reads as 1,234, and a CIK beside a year came back as `00003201932025`. Section detection was
unharmed — the same 11 spans on a 10-Q either way — but `read_section` returns that text, so an
agent read glued numbers out of a table. Both the example and the scaffolded producer now strip
tags to a space and unescape afterwards.

#### An existing project needs three edits, and nothing makes them for you

`qanat.yaml` is hand-authored and nothing rewrites it, so fixing the scaffold leaves every project
made before this release still inert. The three edits — the producer, two `qanat.yaml` lines, one
`jobs.yaml` definition — are in [docs/agents.md](docs/agents.md). **No re-fetch:** `parse_spans`
reads `raw.documents` and nothing else.

Verified on a project holding five real filings: 78 spans across all five, Apple's 2026 Q3 10-Q
splitting into 11 sections every one found by the `ordered` rule, and `search_documents` returning
14 hits for "tariffs" in that 10-Q's MD&A. **The splitter and the readers needed no change** — only
the join between them was absent.

## 0.11.0 — 2026-11-01 (never published)

**Written, dated, and never tagged.** The work is real and shipped inside 0.12.0;
the version number is the thing that was skipped, which is why PyPI has no 0.11.0.
Kept as its own section because it is a different set of changes and squashing it
into 0.12.0 would hide a breaking one.


### A job is four objects, and the architecture file stops being machine-written

**Breaking at every scope, and there is no converter.** A project written for
0.10.x does not load. It is refused with the keys it got wrong named and what to
write instead; rewriting it is yours to do, because a converter is a second
reader of a vocabulary this version does not have.

#### The asymmetry this started from

Somebody asked to subscribe one company to a daily poll, and it could not be
answered without rewriting the selection of four. `sources:` was two objects
wearing one name — the fetch recipe, and the declaration that a table has an
owner — with `schedule:` welded on as a third. So the three edits a person thinks
of as separate (*what to fetch*, *how often*, *which table*) were one edit, and
the answer to "Microsoft daily, Apple weekly" was that it cannot.

Four objects now, the same four for both kinds of job:

| Object | Holds | Does not hold |
| --- | --- | --- |
| `ingestion_job_definition` | connector, selection, target table | any cadence |
| `transform_job_definition` | from-tables, to-table, script | any cadence |
| `job_schedule` | one definition id, one cron, enabled | any selection |
| `job` | one definition, one exact datetime, where it came from | anything reusable |
| `job_execution` | one attempt: started, ended, status, rows, error, attempt | the datetime it was for |

A definition carrying a cadence is refused at load; so is a schedule carrying a
selection. Several schedules may point at one definition, and a definition with
none is ordinary — it runs when something asks.

Two of the four already existed under other names: `_qanat_runs` was the
execution layer and `_qanat_state` was definition versioning. **A 0.10.x store
is not carried across**, for the same reason a 0.10.x project is not: nobody has
one. A rename-on-open was written, shipped broken on the store kind this product
actually uses, and was taken out along with the project migration -- a store you
can throw away is not worth a code path that has to stay correct forever.

**The 0.6 one-file-per-table upgrade went with it.** `0.8.0` said *"an existing
project migrates itself"* and that is no longer true of any version: a table
written as `facts.parquet` rather than `facts/0000.parquet` is not moved on open
any more. It ran on every parquet store open to serve a layout three releases
old, and it meant a stray `.parquet` at the table root silently became a table.

**The job layer is the one that did not exist, and it is there for retries rather
than backfills.** Three attempts at the 07:00 poll were three unrelated rows, so
*"did the 07:00 poll succeed?"* had no object to ask. They are one `_qanat_job`
and three `_qanat_job_execution` rows now, and the job reports succeeded if any
attempt did.

#### `source` and `step` are retired, and refused rather than aliased

`source` meant four things: a declaration in the file, a module in the package,
the `connector:` value, and a string on every row. Only the last was ever
unambiguous and it is the only one that keeps the word. `step` named a position
in a sequence and said nothing about a table going in and a table coming out,
which is the only thing one does.

An alias would leave both vocabularies in the record, which is the state this
ends. Nothing reads the old spellings -- they survive only in the refusal that
names them.

- `src/qanat/sources/` is `src/qanat/connectors/`; a project's `steps/` directory
  becomes `transforms/`
- `Source` and `Step` are `IngestionJobDefinition` and `TransformJobDefinition`
- the CLI stays at four verbs. A migration would have been a fifth, running on a
  file that cannot be loaded yet — it is not here, and the refusal is

#### Every row names the execution that wrote it

`check` refused two jobs writing one table, and its reason was that otherwise
nothing can say which run made the rows in it. **Measured, that was already the
situation**: a `raw.documents` row carried `source: "sec-edgar"` and a JSON blob
of the SEC's keys, and no run id anywhere. Attribution was job-to-table, never
row-to-execution — and `ingest_filings` wrote that same table without opening a
job at all, so the corpus already held rows no execution could claim.

One engine-owned column, resolving up the chain to the job, the definition and
that definition's version. A job cannot write it: provenance a script can set is
provenance a script can get wrong. A default read does not carry it, which is
load-bearing rather than tidy — a `.sql` transform names a table bare, so without
the `qanat_now` view it inherited its input's execution id and the engine stamped
a second one beside it.

`lineage` takes a `where` now and answers where those particular rows came from.
Rows written before any of this come back counted under `unknown_rows`, which is
not the same as none, and nothing is backfilled.

With that in place the one-writer rule goes, because the reason it existed is
answered. Two `subscribe_filings` calls with different selections leave two
definitions feeding one table. What replaces the rule is weaker and is about the
reader: two writers have to agree on what identifies a row.

#### No job replaces provided rows

**`qanat init` scaffolded `mode: replace` on its filings source.** With `replace`
a run rewrites the table to only what the selection returned, so every filing
ingested outside that list was deleted — silently, as the normal outcome of a job
that reported ok. **A fresh project was one `run` away from losing filings nobody
asked it to lose**, and the honest advice became to avoid the platform's main
verb.

- `mode: replace` is refused on an ingestion job, at load, with the fix in the
  message
- a key-matched append no longer replaces: a row identical to one already stored
  is not stored twice, and one that differs is appended beside it
- the `qanat_now` view returns the newest write per key, so a plain read returns
  one row; the as-of views filter by the clock **first** and then pick, so a
  value corrected last week does not vanish at a date before the correction
- **the scheduler deletes nothing.** It applied every `retention:` policy once a
  minute, which made removal a side effect of the clock running. The policy is
  still real and `plan`'s `prune` flag applies it, after listing the rows

#### `qanat.yaml` is yours, and nothing writes it

`define_metric` loaded it, mutated the model and re-dumped the whole file.
Measured on one project, that cost the note explaining why a row needs a
publication date, the note naming which tables the reading tools open, the
section spacing, the hand-wrapped SQL — and the project's own header. All of it
survived only in `qanat.yaml.bak`.

A project is four files:

```
qanat.yaml       project, store, stages, time_columns, corpus, returns, retention
jobs.yaml        definitions and cadences
metrics.yaml     the formulas
universes.yaml   the baskets
```

No authoring verb has a write path to `qanat.yaml`, and a test holds that by
reading the code — the failure mode is a verb that writes the file correctly on
the path everybody tests and ruinously on one nobody does. The round-tripper
stays but was never the answer: a key a tool *removed* has nowhere left to keep
the note that sat above it.

#### A metric is a transform definition writing its own table

`define_metric` writes a `transform_job_definition` filling `metrics.<id>`, and
runs it straight away so the metric answers. The table is keyed on
`(subject, date)`, so a corrected input adds a row rather than replacing the
value somebody was shown. A screen resolves a clause against the stored value,
taking the newest date at or before the one asked about — one rule, whether the
metric lands on filing dates or on trading days.

**One table per metric, because metrics derive from each other.** A rank reads
the metric it ranks. With one shared `metrics` table that is a transform reading
the table it writes: `check` refuses it, and the run order resolves a dependency
per *table*, so a shared table counts as produced the moment any metric writes
it and a chain cannot be sequenced at all. Measured — declared deepest-first, a
three-deep chain scheduled the dependent at step 6 and its input at step 7, and
the dependent silently read nothing.

Size does not decide it. At 25M values (5,000 companies × 250 days × 20 metrics)
one long table is 190 MB, twenty separate ones are 190 MB, and one wide table is
188 MB; a five-metric screen is 5.5 ms against 7.1 ms. What decides it is that
the `from:`/`to:` edge is the **only** record of what a value was computed from —
there is no row-level input lineage — so a shared table makes every derived
metric report "I read all metrics", and makes that table reach itself.

**The metrics stage is the registry.** A stage declaring `kind: metrics` holds
them, and "what metrics exist" is "every table in it". So `metrics.yaml`, the
`Metric` model, `corpus.metrics` and `list_metrics`' own list are all gone —
`list_metrics` reads the pipeline, which means it cannot disagree with it.

**A metric carries no `version` column, and the version is still kept.** It is
the definition's digest, recorded on the execution that ran. A literal in
generated SQL could not be relied on to move when the formula did, and measured,
it did not: halving a formula and re-running appended 1,553 new values **all
still under `version: 1`**, leaving 1,553 keys holding two different numbers
under one version. The digest moved correctly; nothing connected them. A screen
reports `metric_version_used` — hand it back as a clause's `metric_version` to
read the same answer again.

**A formula naming `:as_of` is refused.** That kind took the date as a parameter
and stored nothing, and it could not be read safely: `metric_values` fell back
to running the formula when the table returned nothing, and a dated series has
no `:as_of` to bind — so the fallback ran over *every* row and the screen took
whichever came first. Measured on the `check` project: a screen at 2024-06-15
returned 0.239713, a figure that was not public for five more months. The
fallback is gone and a subject with no row at or before the date is simply not
evaluated.

The deeper reason is provenance. A value computed on the call leaves no row, so
there is nothing to stamp with the execution that made it — a metric that leaves
no row has no lineage at all. The look-ahead was the symptom.

The two shipped formulas are rewritten as filing-dated series. **Verified on the
40-filing example: 566 values over 39 filing dates, nothing missing, largest
difference 0.000000000000.** This is a shape change, not a numbers change.

`transform_job_definition` gained a `key:`. Without one a transform rewrites its
table, which is right — the output is a function of what is upstream. With one it
appends and never replaces.

#### Four stages, split by authorship rather than by derivation

`init` scaffolds `raw`, `normalized`, `features` and `metrics`. The line between
them is the same line as fact-versus-metric, applied to tables: *a fact is what
they said, a metric is what you chose.*

| Stage | The test |
| --- | --- |
| `raw` | as fetched, never edited |
| `normalized` | unpacking what the source gave you, with **no choice of your own** |
| `features` | **your judgement**, but not one number per subject per date |
| `metrics` | **your judgement**, one number per subject per date — screenable |

So a SIC code extracted from submission metadata and split on the standard's own
digit boundaries is `normalized` — no choice of ours is in it. A hedging-language
score per document section is `features`: the word list is ours, it is not one
number per subject per date, and two metrics read it. A peer-group rank is
`metrics`.

**`check` no longer requires `kind: features` to chain inside a stage.** The rule
made a stage honestly declared `kind: metrics` refuse a metric computed from
another metric, so projects declared `id: metrics, kind: features` as a
workaround. Its real purpose is keeping `raw` unedited, which the rule above it
already does: any non-raw stage may chain.

#### The execution records which version ran, and the lookahead guard asks it

`*_job_execution` gained `definition_version`, stamped when the attempt opens.
`lineage` reads it from there instead of looking the digest up, **because the
lookup answered the wrong question**: the version table holds one row per
definition, holding what is applied *now*, so after any edit every older row
reported the new version — a confident wrong answer. An attempt from before the
column exists is labelled `(current, not recorded)` rather than passed off as
the one that ran.

That column also fixes the lookahead guard, which asked `max_time` of the whole
table. A keyed table is never rewritten, so one filled by an ordinary run keeps
those rows forever — and every later as-of run was then accused of having
written them. Measured on the leak battery: a metric table filled normally
failed every screened run after it. It asks about the rows this execution wrote.

#### `list_pipeline` says how far each table is filled

Each transform reports `filled_to`, `inputs_to` and `behind`. A stored table only
knows the days its last run covered, and a read past that quietly returns an
older value — the newest row at or before the date asked is still the rule, so a
metric a week behind answers last week's number. That was the one real advantage
the computed-on-the-call kind had, and this is the answer to it: saying so rather
than computing.

#### The surface did not follow the model

The model went from two objects to eight. A mirror of it would be about
thirty-two tools, generated from the schema rather than from anything a caller
needs. The count at each scope is unchanged: **14 at `data`, 20 at `research`, 28
at `full`, 33 at `authoring`**.

[docs/flows.md](docs/flows.md) traces every tool to something a caller does, and
names the candidates that did not ship with the flow each was missing. **An
entity is not a reason for a tool.**

Six tools carried a retired word and are renamed from the flow, not from the
object. **`research` is a published contract, so two of these are announced
breaks.** Nothing answers to both names; the old one is refused and says the new
one.

| Was | Is | The flow |
| --- | --- | --- |
| `list_steps` | `list_pipeline` | what will run, in what order, and when |
| `read_step` | `read_script` | show me the code one piece runs |
| `list_runs` | `list_history` | what has been happening here |
| `save_step` | `define_transform` | compute this table from those |
| `save_source` | `define_ingestion` | fetch this from outside |
| `save_universe` | `define_universe` | here is the basket |

`define` rather than `save` for the reason `metrics.py` already gave: *save* says
keep this for me, and there is no *me* here — a scope is a capability boundary
and not an identity one.

**And `screen`'s `execution` block is `inputs`.** The job model took `execution`
for *one attempt at one job*, and `screen` was already using it for *the inputs
behind one answer* — a digest of the definition versions, the dates and the
corpus range. Two meanings for one word is the state `source` was in and the
reason it was retired, so the newer claim yielded: `result["execution"]` is
`result["inputs"]`, and `execution.id` is `inputs.id`.

#### A comment between two keys stays with the key it introduces

Found by using the project this plan was checked against. ruamel stores a block
of comment on the **tail of the previous value**, wherever that tail happens to
end -- so a list that grows strands it inside itself, above whatever was
appended. One `define_metric` put the paragraph explaining `job_schedules:`
above a generated transform, where it introduced the wrong thing.

It is stored against the key it introduces now, which is where it belonged all
along and somewhere a growing value cannot reach. The split between a node's own
inline note and the block that follows it is the first newline, not the first
blank line: a block preceding a sequence item arrives with no blank line in
front of it, and a test that looked for one missed exactly the case that broke.

A block at the end of a file still has nowhere to go and is dropped. There is no
slot after a sequence that ruamel renders -- the one that looks like it is a
*pre*-item comment and lands above the entry instead -- so the choice is between
losing it and leaving it stranded, and a note that moved says something false
rather than nothing. That is the edge "attempted, not promised" is about.

#### Two legacy things on the surface, removed

Found by auditing every tool against a flow rather than by reading the diff.

**The `universes:` registry is gone, and the csv stayed.** Two different things
were both called a universe. The live one is a csv of symbols under
`./universes/<id>.csv`, named by a connector's `from_universe` — how a basket of
two hundred companies is named once rather than pasted into every definition
that polls them. The legacy one was a `universes:` key in the project plus
`universe:` on a transform, read only by `ctx.universe()` inside a transform
script: a basket held by one stage of the pipeline, which is the shape `weights`
and `pnl` had, and **they left the platform in 0.5.0.** No shipped project
declared one, and `screen` refuses a named universe in as many words — *"which
companies you care about is yours to keep, not this project's."*

`models.Universe` and `screen.Universe` were also two classes under one name,
which is the `source` problem again. There is one now.

`define_universe` stays, narrowed to what it actually does: write the csv.
It is a tool because **an agent over MCP cannot write a file**, which is the
thing the old error told it to go and do.

Gone with it: `Project.universes`, the `Universe` model, `universes.yaml`,
`TransformJobDefinition.universe`, `ctx.universe()`, the three `check` rules
that policed the registry, and the `universe` plumbing through the runner.

**`subscribe_filings` stopped answering to `form`.** It read `forms` or `form`,
and only `forms` was in the schema — so a caller using the singular worked while
every document said otherwise. A quiet alias is what `source` and `step` were
retired for.

A scan now holds both: no tool declares an argument its handler does not read,
and none reads one it did not declare.

#### `screen` takes clauses, because the filter around them did nothing

`screen(filters=...)` accepted either a bare list of clauses or a list of named
filters, `[{filter, version, clauses}]`. **Measured, the wrapper did nothing at
all.** Two named filters and one concatenated list return the same verdicts, the
same values and the same `inputs.id` — because every clause from every filter is
AND-ed into one `passed` series before anything is judged, and `failed_on`
carries no filter attribution. The name and the version were written from the
request, echoed into `applied`, and read nowhere: a `version: 7` meaning nothing
rode through and was recorded as if it meant something.

So the argument is `clauses`, a flat list, and the nested shape is **refused**
rather than flattened quietly — flattening it would keep the belief that this
end knows about filters. It does not: *nothing on this surface stores a filter*,
and a filter is the caller's named rule. `words.md` already said a clause has no
name and no version of its own; the code just did not agree.

`applied` still reports `metric_version_used`, the definition version each clause
actually read. **Echo what the caller could not have known; do not echo what they
told you.** A filter name is the second kind — they sent it, so they have it.

`Filter` is gone and `parse_filters` is `parse_clauses`. A break at `research`.

#### Coming from 0.10.x

**Start the project again.** There is no migration command. `load` refuses an
old file and names the keys it got wrong and what to write instead, and that is
where it stops.

A converter was written and then taken out. It was a second reader of a
vocabulary this version does not have — it had to translate `sources:`, split
each `schedule:` into its own row, turn `mode: replace` into `mode: append`,
rename `steps/`, and read a `metrics.yaml` that the new model has no list for.
Every one of those is a rule that has to stay correct against every later
change, to serve a project shape that is being left behind on purpose. The
refusal carries what a person needs; the translation did not earn its keep.

A 0.10.x store is not carried across either. Start the store again with the
project.

### Every tool reads `{verb}_{noun}`

Eight names could not be guessed from the others. Six were a bare noun or verb
that did not say what they act on, and two were abstract enough that neither one
told you what the call returns:

| Was | Is | Why |
| --- | --- | --- |
| `lineage` | `trace_table` | joins `describe_table`, `profile_table`, `sample_table` |
| `screen` | `screen_companies` | the verb was right, it had no object |
| `coverage` | `check_coverage` | reads correctly in "call `check_coverage` first" |
| `check` | `check_project` | not to be misread as `check_number` |
| `run` | `run_project` | the graph by default, one definition by argument |
| `plan` | `preview_changes` | names what you get, not what it is |
| `list_pipeline` | `list_definitions` | `pipeline` does not say what the rows are |
| `list_history` | `list_executions` | an attempt, not the job it was an attempt at |

Each old name is refused with the reason **its own** rename had. They were
sharing one message that said `source` and `step` are retired, which is true of
last release's renames and false of these — a refusal that explains the wrong
thing sends the caller after the wrong fix.

The CLI is untouched: `qanat check` still answers what it answered, and the four
verbs are still `init check mcp schedule`. Only the tool became
`check_project`.

**This narrowed a rule rather than breaking it.** The surface criterion banned
`job`, `definition`, `schedule` and `execution` from every tool name. It was
drawn wider than its own reason — the rule exists so the surface does not grow
one tool per entity, and a `list_` tool does not grow it: it is one tool over a
whole set, and the exact word is the only one a caller can guess. A tool that
*acts* on an entity still may not name one, and a test holds that half.

The tool count did not move: 14 / 20 / 28 / 33.

**And the fixed count per scope stops being a rule.** Those numbers were measured
on `0.10.2` and then read as a ceiling. They were a proxy for the thing worth
holding — that a tool exists for a flow rather than for an object — which the
flow test and the entity-name test already hold directly. Once every scope sat
exactly on its number the ceiling could not tell a bloating surface from one
answering a real question: it blocked both, and a budget already spent gives no
signal. The test asserts the *shape* instead: each scope contains the one before
it, so the nesting is checked rather than four hand-kept lists.

### A screened row names the company, not only its filer id

`screen_companies` handed back `0000320193` and nothing else, so every answer had
to be joined back onto `list_companies` to find out who passed. Each row now
carries `ticker` and `name` beside `subject`. It cost no extra query — the index
that places the names a caller passes was already reading the documents table and
was throwing the reverse away. Both are `null`, not `""`, when the corpus has no
`source_keys` to read a name out of: absent and unknown are different answers.

**Fixed: `screen_companies` described a field its answer does not carry.** The
return key became `inputs` when `execution` came to mean a job attempt, and the
tool's own description still told callers to read `execution` and `execution.id`.
An agent reads that description out of `tools/list`, so it was being sent after a
field that is not there. Two tests now hold it: one on the row shape, one
comparing the description against the answer.

### Two lists, two names: `companies` is yours, `from_universe` is this project's

One word was doing both jobs. `screen`'s `universe` argument meant *the caller's
list, passed inline and never stored*, while a universe written by
`define_universe` meant *a csv this deployment holds and an ingestion job reads*.
They are unrelated, and sharing a name made the pair unreadable.

- **`companies`** — the screen argument, renamed. Tickers or CIKs you pass with
  the call, or `{symbol, from, to}` rows for point-in-time membership. Never
  stored, because which companies you care about is yours to keep.
- **`from_universe`** — new on `screen_companies` and `subscribe_filings`. Names
  a csv under `./universes/`. One or the other, never both: two lists in one call
  has no obvious answer, and a union would bound the screen by something the
  caller did not write.

The earlier prohibition stands for what it was really about. A *caller's* list
pulled out of the project file is still refused — that was the same mistake as
storing a filter. What changed is that a list this deployment already owns for
fetching may also bound a screen: it is written at `full` scope and read by an
ingestion job, which makes it config of the same standing as a metric formula,
not one caller's state. A threshold is still never stored.

`subscribe_filings` no longer requires `companies`; it writes an
`ingestion_job_definition`, and that object already understood `from_universe`.
The definition stores the **name**, so adding a symbol to the csv changes what is
fetched without editing the subscription. `from_universe` joined the selection
fields, or a named subscription and an inline one with the same form and years
would have read as the same selection.

A screen and an ingestion job now resolve a universe through one function, so a
screen cannot find a different file than the fetch job would. The internal
`Universe` class is `Membership`, which is what it holds: placed subjects with
join and leave dates.

**Fixed: two refusals named `save_universe`**, retired two renames ago. They now
say `define_universe`.

## 0.10.2 — 2026-10-31

### The store stops leaving DuckDB results open, and cleanup stops lying

0.10.1 capped `duckdb` so a fresh install could write again. This is the defect
under that cap: **the store took scalar reads with a one-row fetch, which never
reaches end-of-stream and leaves the connection holding an unfinished result.**
DuckDB 1.x let that pass. 2.0 refuses `register()` on such a connection while
still tolerating `execute()`, so a read taken anywhere broke the next write and
nothing in between complained. Seventeen such reads across `store.py` and
`scheduler.py`; four of them sat inside a register window.

Every one now goes through `Store._scalar` or `Store._one`, which drain. The
code was relying on undefined cleanup even on 1.x — 2.0's stricter lifecycle is
defensible, and this half was always qanat's to fix.

**`_publish` no longer counts the table.** It returned a `count(*)` that
`_write_parquet` assigned and then deleted unread, so every write paid for a
scan of the whole table to throw the answer away — and that discarded query was
what poisoned the connection *after* the rows had landed. The two callers that
want a total ask for it outside the register window.

**Cleanup can no longer turn a landed write into a reported failure.** The
`unregister` in each `finally` runs after the parquet file is on disk and the
view is rebuilt; an exception from there told the caller a successful write had
failed, which is a wrong answer rather than an error. It is now suppressed and
logged. A frame left registered is a name waiting to be reused; a write reported
wrong is the failure shape this product exists to avoid.

`tests/test_duckdb_result_lifecycle.py` holds the guards, and the one that
matters is version-independent: **a write that reached disk never raises.** It
fails against the old code on 1.5.5 as well as on 2.0.0, so it keeps holding
after whatever DuckDB tightens next.

**And the CI gap, which is the real cause.** Every job ran `uv sync --frozen`,
so a `>=`-only dependency could not fail CI — it could only fail users. A new
`unpinned` job resolves the way a visitor does, runs the suite on what it gets,
then installs the next major and runs the suite again. It is
`continue-on-error`: a dependency shipping a breaking major is not this push
being wrong, and a job that reddens unrelated pull requests gets deleted. It is
there to be looked at.

**And it is what widened the bound.** `duckdb` is `>=1.0,<3` here, not `<2`: the
job is green on a real runner for a fresh resolve (1.5.6), for the parquet
backend, and for the next major (2.0.0) — 428 tests each. **So 2.x is supported
rather than excluded**, and the 0.10.1 cap was the hotfix it was meant to be
rather than a position. What stays is the bound itself. A `>=`-only floor is how
an untested major reached users, and the job is what earns the next widening.

## 0.10.1 — 2026-10-31

### A fresh install could not write, because the floor moved

Installing from the package index with `uv tool install` resolves dependencies fresh and ignores `uv.lock`.
`duckdb>=1.0` had no upper bound, so an installed user got **duckdb 2.0.0** while
the lockfile pinned 1.5.5 and all three CI jobs ran `uv sync --frozen`. **The code
that shipped was never run against the DuckDB it shipped on.**

DuckDB 2.0 tightened the result lifecycle: a connection whose result was not
drained refuses `register()` and `unregister()`. `fetchone()` on a one-row result
never reaches end-of-stream, so it leaves a result open. Reads kept working — a
read is nothing but `execute`. **Writes are the only thing that registers a
frame, so every `store.write()` failed, on both store kinds, for every caller.**

```
ResourceInUseException: Resource In Use Error: connection has an unfinished
result from execute(); call complete() or abort(), or fetch until a fetch
returns no rows, before other work on this connection
```

**The worse half is not that writes failed.** On a parquet store the file was
written, the view was rebuilt, and *then* the exception came out of the cleanup
in a `finally` block — so the write landed and the caller was told it failed.
`qanat run` reported `0 rows, failed`; `qanat ls` reported the rows. Two commands
contradicted each other about one table, and re-running never cleared it.

`duckdb` is now capped at `>=1.0,<2`, which is the whole of this release: no code
changed, so anyone already stuck could upgrade the installed tool and write
again. The undrained reads are a real defect in `store.py` and are fixed next,
along with the CI gap that made a major bump invisible — `--frozen` everywhere
cannot fail on a dependency it never resolves.

## 0.10.0 — 2026-10-31

### Six tools that take you from picking filings to a screened list

The surface was shaped for a different job than the product has. Walked end to
end on 0.9.0: it would let an agent rewire the pipeline and would not let it
define a metric — the one object the product is named after. The purpose is one
sentence, processing filings into metrics, and the pipeline that serves it is
the same in every project. So the pipeline stops being something a caller
assembles, and the surface becomes the two things somebody actually does:
**choose the filings, and define what to measure.**

#### Choosing the filings

`find_filings` asks EDGAR's submissions index what exists. **Any of the 106
forms**, because the index is uniform across all of them; no fetch and no store
write, because "what could I look at" is the question anybody opens with and it
should not cost a download. `ingest_filings` spends the fetch on the ones you
pick. `subscribe_filings` points the same selection forwards, on an interval and
at an hour you set, and `list_subscriptions` reports **whether anything is
actually running it** — which over stdio is nothing, because this server is your
client's child and a thread it started would die with the conversation. That is
a fact about process lifetime, and the docs said it was a rule about authority.

**What is not uniform is whether anything can be parsed out of a filing, and
EDGAR's own flag does not say.** `isInlineXBRL` is true for 29.8% of filings in
a 48,807-filing sample and means financial statements in 1.2% of those: for a
10-K or a 10-Q it is the same sentence, and nowhere else. An 8-K is 99.9%
flagged and carries 23 to 58 cover-page text tags and no numbers. `isXBRLNumeric`
is worse — it reads 4.3% on 10-Ks, which cannot be true. **Neither flag is read
anywhere in this release.** The question is answered twice instead, by two tests
that cost different amounts: a form allowlist in `find_filings`, and the
taxonomy of the facts actually parsed in `ingest_filings`. A filing holds
statements if it yields `us-gaap`, `ifrs-full`, `us-gaap-ebp` or `oef` facts;
`dei` and `ecd` alone are the cover page. That rule was correct on all 84 real
primary documents sampled across 26 forms.

**Only the 10-K and the 10-Q are ingested, and the boundary ships with them.**
The 106 forms sort into four piles by what they would need, and a product that
ingests one pile and crashes or silently empties on the rest is not scoped, it
is broken. So any form can be found and labelled, and a form outside the pile is
refused **with its pile named** — a 20-F is fetched, reports `ifrs-full`, and is
not ingested. A 6-K, S-1, FWP, SD or SC 13G used to raise `ET.ParseError` out of
`xbrl.parse`: inline XBRL is what forces a filing to be XHTML, so an untagged
form is loose HTML and strict parsing dies on it. Those now land zero rows and
say why.

**The 10-K/A is the case that bites.** It carries the form name of a 10-K and
the flag of a 10-K; three opened held two to four `dei` facts, a public float
and a share count. No allowlist can tell an amendment apart without opening it,
so `find_filings` labels one `unknown` rather than guessing in either direction.

#### Defining what to measure

`define_metric` and `remove_metric`. **Nothing wrote a metric before** — the
word `metric` appeared twice in `cli.py`, once in a help blurb and once inside
an example — so the product's one verb failed on a new project with
`no metric called pe. This project has: (none defined)`.

The verb is `define`, not `save`. `save` says *keep this for me*, and there is
no *me*: a scope is a capability boundary and not an identity one. **A formula
is run before it is stored**, against your project, through the same code path a
screen uses, so a syntax error or an unknown column comes back as the database's
own message instead of as a definition that fails on somebody else's call. The
one thing that is not a refusal is a table the project declares and has not
written yet, because defining a metric before the first run is the normal order
on a new project.

**Bumping the version is yours to decide, and it is refused rather than
guessed.** Redefining an id without naming a version used to be impossible and
is now an error: replacing version N changes what a kept answer meant, and
writing N+1 claims the meaning moved. Version N+1 is written beside N and both
still resolve.

A definition reports whether it was **shipped** with the product or **defined**
here. The example's `pe` and `net_margin` are labelled `origin: shipped` — a
starter set, enough to screen with on the day you install, and deliberately not
a metric library.

#### A filter is a named object, and it is yours

`screen` reported `"filter": null, "version": null` — two fields waiting for an
object that could not be created. It takes a named filter now:
`[{filter, version, clauses}]`, and the name comes back in `applied`, so
whatever keeps your filters can record which rule produced which list. **A
clause may pin `metric_version`**, and then somebody bumping a formula cannot
change what your rule computes.

**And a screen now returns enough to keep a record of it.** The rows carry
`values` — the numbers the verdict was reached on, for the companies that failed
as well as the ones that passed — and a new `execution` block names the
definition versions it actually read, the dates, and the corpus range it ran
over. A clause records `metric_version_used` alongside whatever it pinned, so an
unpinned clause can still say which definition computed it.

`execution.id` is a **digest of those inputs, not a random handle.** Two runs of
the same filter over the same definitions and the same corpus share an id; a
different id means an input moved. That matters because an as-of date protects a
replay from a filer restating their numbers and does **not** protect it from a
parser being fixed and the corpus reloaded — so a record that cannot tell those
apart is not a record. There is no wall-clock timestamp in it on purpose: the
same screen twice is the same answer, which is a claim this product makes and a
test holds, and when a caller asked is the caller's own fact to record.

#### A company index, and a screen can be bounded to one

`list_companies` is new, and **nothing answered the question before.**
`read_company` takes a filer and tells you about it; the only listing anywhere
was buried in the error you got for naming one it did not have. So a caller
building a list of companies to screen had no way to find out which names would
land — and a name that does not land is a company quietly missing from an answer.
It reports the filer, the ticker, the name, how many filings, which forms and the
dates they span, and `query` matches a ticker or a company name.

`screen` takes `universe`: **a list of tickers or CIKs, passed with the call.** A
ticker is placed against its filer out of that index, because the facts carry a
CIK and the thing a person writes in a list is a ticker.

**It is a list and not the name of a stored one.** An earlier cut of this also
accepted the name of a universe declared in the project file, and that was the
same mistake as storing a filter — it made this end look up a list belonging to
the caller. Which companies somebody cares about sits on the client's side of the
line next to their filters and their history, so it arrives with the call and
nothing here keeps it.

**It widens the answer as well as narrowing it, and that is the point.** Without
a universe the subjects are whoever the metrics returned, so there is no way to
know who is missing — and *"nobody else qualified"* is not the same answer as
*"I could not judge nine of them."* With one, a member that has no value for a
metric the filter names comes back as a row that could not be evaluated, and
`counts.dropped` says how many.

A name the project does not hold is **reported, never dropped**: a list of fifty
where ten are not held is a screen that quietly answered for forty. And the check
is against the company index rather than skipped — the first cut took any string
as a subject whenever the corpus carried no tickers, so a typo became a
"could not be judged" row indistinguishable from a real company with no data.

**Where there is no index, the answer says the names were not checked.** A
subject is not required to be a filer — the SEC corpus is the first dataset here,
not the subject — so a project that declares no documents table takes its names
as written, and `universe.checked` is `false`. **A name that was never checked is
not a name that passed a check**, and an empty index is not evidence that a name
is wrong.

`universe.matched` is **null** in that case rather than a count. It reported
`placed: 2` for a while, which reads as *"I found both of them"* when the truth
was *"I looked for neither"* — and `unknown: []` beside it looks exactly like a
clean result. A number that only means something under a condition has to be
absent when the condition fails, or the condition is the thing nobody reads.

Membership is **point-in-time** when entries carry `from` and `to`, reusing the
same rule a step's universe already followed. A list without them is reported as
such, because then it is today's membership applied to every date screened and
every number built on it is flattered by the names that survived.

The universe is part of `execution.id`: the same filter over a different list is
a different answer.

**Filters are not stored here, and that is the line this release draws.** This
is shared data infrastructure: it owns the filings, the facts, the metric
definitions and the screening execution. A filter is one caller's research
criteria rather than a financial dataset, and a server that cannot tell two
callers apart has nowhere to keep one correctly — stored here, one person's
threshold would be everybody's. Holding them would also mean taking on the
research workspace of every application that ever connects: portfolio screening,
factor research, thesis tracking. Your own agent or your own application keeps
them, and hands them back with the call.

**The obligation that falls on this end is the execution interface**, and it is
what makes the split workable rather than merely tidy: filters in, companies and
their metric values out, with enough metadata that the caller can store a run it
can read back later without asking again.

#### A screen refuses a window it cannot answer for

`coverage` reports the dates a screen can be answered for, per table and
overall. A read as of a date sees the rows published on or before it, so before
the oldest row **there is nothing to read** — and a screen there returns a list
of nobody, which is not the same answer as nobody passing. A window starting
before the corpus is now refused with the range it does hold, instead of coming
back quietly short. A date past the newest row is a note rather than a refusal:
it repeats the newest answer, which is flat and not false.

`counts` gains `nothing_evaluable`, said out loud rather than left to be
inferred from three zeros.

#### A company is somewhere to start

`read_company` takes a ticker or a CIK and returns the way in: which filings
this project holds, each one's sections with their lengths and **the rule that
found each boundary**, and which concepts are tagged. It returns a map and no
bodies, and its answer does not grow with the length of a filing — `read_section`
still pages the text and `read_facts` still returns the numbers.

Every other reading tool starts from a document, and the thing anybody asks
about is the company. The facts carry a CIK — `0000320193`, not `AAPL` — and a
screen returns those, so a screen's output can be handed straight back in.

#### The 10-Q gets its own vocabulary

`sections.py` held `FORM_10K` and applied it to whatever it was handed. The
10-K is fine: 21 to 23 spans on four filers. **The 10-Q was not** — 1 to 3 spans
of about ten Items, finding Item 1A and Item 4 and missing Item 1 and Item 2,
the statements and the MD&A. So a number from a 10-Q could not be traced to the
sentence it came from, which is a thing this product promises.

`FORM_10Q` ships. **A 10-Q numbers its Items inside Parts**, so the same number
is two different sections — Part I Item 1 is the financial statements and Part II
Item 1 is legal proceedings — and the Part is therefore part of the section
name. What makes that cheap is that the titles do not collide, so the title test
that already decides the number also decides the Part.

**`split` is now told which form it is working in, and a form without a
vocabulary returns no spans.** It used to default to the 10-K's, which is how
Microsoft's 8-K came back holding Item 1, Item 7 and Item 8 — those are `7.01`
and `8.01`, read through a pattern for a different form — and how Oracle's
DEF 14A produced an Item 7 from a heading that is not one. **A decimal Item
number is now declined by the regex outright**, rather than left to a title test
to reject. Zero spans is the honest answer and a small number is not: the
reading tools report no sections, which degrades cleanly.

No vocabulary ships for a form that is not ingested. One for a form nothing
reads would be a claim with nothing behind it.

#### The command line is four verbs

`init`, `check`, `mcp`, `schedule`. **`ls`, `graph`, `plan`, `prune`, `run`,
`screen` and `serve` are gone**, and running one prints where it went:

| gone | use instead |
| --- | --- |
| `ls` | `list_tables`, `list_steps`, `describe_table` — it was those three in one dump |
| `graph` | **nothing.** It drew a picture for a person out of a thing whose caller is a program, and its own markers disagreed with its legend: `○ 4 rows` for a table `ls` drew as `●` |
| `plan` | the `plan` tool |
| `prune` | the `plan` tool's `prune` flag |
| `run` | the `run` tool |
| `screen` | the `screen` tool |
| `serve` | `qanat mcp --http --schedule`, or the two halves separately |

Each was a second door onto a question a tool already answers, and a second door
is a second place the behaviour can quietly differ. `prune` was folded into
`plan` rather than kept: it was the one irreversible verb at the top level, and
folding it in means you see the list of orphans from the same call that drops
them.

What stays, stays because there is nothing to ask. `init` runs before a project
exists. `mcp` is the transport. `check` is deliberate — somebody connecting for
the first time has to be able to tell a broken project from a broken server, and
a tool cannot answer that when the tool is what is broken.

**The clock and the server are two commands now.** They were one process with
`--no-schedule` to turn the clock off and no way at all to run the clock alone,
which is backwards for both deployments that exist: a recorder wants a clock and
no open port, and a hosted reader wants a server over a store something else
fills. `qanat schedule` is the clock. `qanat mcp --http` is the server.
`qanat mcp --http --schedule` is one machine doing both, which is what the
container runs.

#### A fourth scope, and the default stops below it

`save_step`, `remove_step` and `save_source` moved to a new `authoring` scope
above the default. They keep working, and the caller they serve is the
professional bringing a feed in through the HTTP, SQL or CSV connector — but the
pipeline from a filing to a metric is the same in every project, so nobody
screening filings needs the tools that rewire it, and carrying them means an
agent can rewire it by accident. `define_metric` and `remove_metric` sit there
too: a formula is the same number for every reader of a given Qanat, so there is
no private definition and the owner of one is whoever runs the deployment.

`lineage` and `stale_tables` stay in `data`, unmoved. Both only mean something
to a caller who may change the pipeline, so both look like they belong above the
default as well — but each scope is a published contract, and taking a tool out
of `data` breaks what somebody has already built against it worse than adding
one would. Moving them is a separate decision, not a cleanup.

### Fixed: an edit deleted the metrics, the returns table and the corpus

`dump_project` did not write `metrics`, `returns` or `corpus` back. The
round-tripper deletes any key the new dict does not carry, so **one
`save_step`, `save_source` or `save_universe` call on a filings project removed
every metric definition, the price table a screen reads, and the three tables
the reading tools read** — and the dump then matched the file it had just
emptied, so the check that is supposed to refuse a bad write passed.

The function already carried a comment saying anything the model holds has to be
written back. Three fields were missing from the dict under it.
`test_every_field_the_model_holds_is_written_back` walks the model rather than a
list, so the next field added to one and not the other fails a test.

### Fixed: a parquet store lost its run log, its event log and its applied state

On every close. Found while taking the measurement for a subscription's last
run, which reported `None` on a pass that had just landed four rows.

A parquet store's own connection is `:memory:` and its search path is
`memory.main` then `meta.main` — data first, because a bare table name means a
data table. So `CREATE TABLE IF NOT EXISTS _qanat_runs` resolved to the front of
that path and built the three metadata tables **in memory**, in a file-backed
store. `meta.duckdb` was created, attached, and left empty.

What it cost, on a parquet store only:

- `list_runs` came back empty after a restart
- a subscription's last run read as never having happened
- the event log was gone, so nothing could say the project had changed underneath
- **`plan` found no applied state, so every job looked like it had never run** and
  every pass reported the whole project as new

The duckdb-file store was always right, which is why nothing caught it: the
tables land in the file there, and the suite writes and reads inside one process
on both store kinds. The equivalence claim — one shape at both doors — did not
hold here, and now a test asserts it directly on each kind.

Reading was never the problem. The bare names in every query fall through the
search path once nothing shadows them in memory; only the creation had to move.
Every metadata query now carries its database with it rather than trusting a
search path, because the reader connection pins its own and is cached per thread.

### Fixed: `list_subscriptions` reported no rows for a pass that landed rows

It read `rows` and the runs table calls the column `rows_out`, so every pass
came back `None` — in the one tool whose whole job is saying honestly what has
and has not happened.

### Fixed: `check` warned that nothing read the facts table

The never-read warning counted only steps as readers. A metric is a query rather
than a step, and the reading tools are readers in their own right — so **the
terminal table of every correct filings pipeline was reported as read by
nothing**, which is the one thing a metric is for. A metric's SQL and the three
tables named in `corpus:` now count. `examples/sec-10k` validates with no
warnings, and the paragraph in its README apologising for the message is gone.

### Removed: the contract rules for two stage kinds that left in 0.5.0

`weights` and `pnl` stopped being things the platform owned in 0.5.0 and their
rules stayed behind: at most one `weights` stage, a `pnl` stage needs one to
price, one table per step, no step reads another's weights, a source may not
write into a weights stage. A stage kind is a name you choose now, so a rule
keyed on one of five fixed words could only ever be enforced against a project
that happened to use them. `docs/contract.md` has said "four properties and no
names" for some time; `project.py` now agrees with it.

That is also what made `check` warn on every correct pipeline: the never-read
warning exempted exactly one stage kind, and it was `weights`.

`lineage`'s own description said *"which weights tables break if it breaks"*.

### Other

- The `sec` connector reads a universe: `from_universe: sp5` instead of an
  inline array, so a list of companies is a named list that outlives the source.
- The `sec` connector takes **several forms** — `form: [10-K, 10-Q]` — because a
  table has exactly one producer, so one form per source would have meant one
  form per corpus. `years` is per form.
- A source may bound the period it accepts: `from:` and `to:`.
- `screen` with no `filters` argument now errors naming the missing field. The
  schema said `required` and the handler did not check, so the call came back
  `subjects: 0, passed: 0, applied: []` — which reads as "nobody passed" rather
  than "you called it wrong".
- The CLI flag is `--filters`, matching the tool argument. One service layer had
  two spellings for one list of one kind of object. (The command itself is gone;
  the flag was renamed on the way out.)
- `store.time_range()` reports a table's oldest and newest timestamps, which is
  what `coverage` is computed from.
- `project.metric(id, version)` resolves a definition at a version, and
  `metric_versions(id)` lists them. Two definitions at one version is a contract
  error.

## 0.9.0 — 2026-10-26

### The reading tools ask for the rows they want

Every tool in the reading surface shared one helper, and the helper had no
filter in it:

```python
def _read(store, ref):
    return store.read(ref)        # SELECT * FROM the table
```

So opening one section of one filing read every section of every filing first,
and `read_facts` pulled all 43,104 facts in the example corpus to return fifty
of them. Each tool then filtered in pandas, after every row had already crossed
into Python.

Measured on the example corpus, counting rows where DuckDB hands them over:

| tool | rows before | rows after | before | after |
| --- | --- | --- | --- | --- |
| `list_sections` | 904 | **22** | 10.4 ms | **0.7 ms** |
| `read_section` | 904 | **1** | 10.5 ms | **6.4 ms** |
| `search_documents` | 944 | **8** | 14.8 ms | 17.1 ms |
| `read_facts` | 43,104 | **939** | 19.2 ms | **2.5 ms** |
| `check_number` | 43,104 | **939** | 19.6 ms | **3.0 ms** |

**The example corpus is forty filings, which is why nobody noticed.** The cost
is linear in the corpus. On the same text replicated to 31,500 filings —
714,160 spans — `search_documents` goes from **23,471 ms to 36 ms** and
`list_sections` from **55,774 ms to 162 ms**.

`search_documents` costs 2.3 ms more at forty filings and 650× less at 31,500.
The pandas loop was fast only because it stopped after the first eight matches,
having already pulled every row's text into memory to do it.

**`read_section` now takes its page with `substr` in the database**, so a 100 KB
Item 1A is not carried into Python to have 4 KB taken off the front of it. And
`list_sections` no longer asks for `text` at all — it reports lengths, and on a
filings corpus `text` is nearly every byte in the table.

**This is not a storage problem, and that is worth saying because it was nearly
answered by changing the store.** One Parquet file holds 6 row groups and ten
files hold 10, each carrying its own min and max per column, and DuckDB skips a
row group exactly as it skips a file — so the file layout moves this by a tenth
of a millisecond. The directory bought the write cost in 0.8.0. The format was
already chunked for the read.

### `store.rows()`, and `query()` binds its parameters

```python
store.rows(ref, where="document = ?", params=[doc],
           columns="section, char_start, rule", order_by="char_start")
```

`read()` is still there and still returns the whole table, which is right when
that is what you want. `rows()` is the one to reach for when you already know
which rows you are after.

`query()` takes `params` now, and both bind rather than interpolate. **A
document id is caller input and the caller is an agent**, so an id carrying a
quote has to stay an id.

`_readable()` is public as `readable()`, for a caller writing its own join that
still has to respect the as-of clock.

### Postgres is no longer a storage backend

`store:` takes a directory for parquet or a path for a DuckDB file. A
`postgresql://` DSN is not a store any more.

The corpus is one writer, append-only, never updated in place, and read in wide
scans, which is what parquet is for — so the server bought nothing the files do
not, and cost a second code path through every write, every as-of view and every
migration. What went with it: the `ATTACH` branch, a cast in `as_instant`, a
service container in two CI workflows, a compose service, 145 lines of tests,
and `_unshadow`, which existed only because Postgres refuses to drop a table a
view depends on.

**The `sql` connector stays.** Reading *from* a Postgres server as a data source
is a different thing from storing in one.

### The backtest ledger is gone

`backtest` and `replay` left the engine in 0.5.0. Three metadata tables did not:
`_qanat_backtests`, `_qanat_bt_weights` and `_qanat_bt_periods` were created on
every store open, with four migrations still being applied to them, and twelve
methods wrote and read them with no caller left. **So a weights table existed in
every store's metadata, which is the one thing this engine claims it has
nowhere.**

Two live callers pointed at that ledger and both were broken:

- **`list_steps(net=true)`** promised an agent what each step had earned across
  every screen it had had. It read the ledger. It had always returned nothing.
- **`save_step` offered `rebalance` and `decay`**, with a comment saying both
  had always been honoured. `Step` carries neither field and forbids extras, so
  an agent using either one wrote a project file that would no longer load.

`progress.py` went too — 128 lines whose own docstring said nothing read it and
that `run_backtest` filled it, and `run_backtest` had already gone.

The session and ask tables went with them. `_qanat_sessions` and `_qanat_asks`
had no callers either, the other half of the chat console removed across 0.4.0
and 0.5.0. **The metadata file is now runs, events and applied state.**

`store.py` is 1,280 lines, from 1,698.

### Breaking

**A `postgresql://` DSN in `store:` no longer opens.** A project on one has to
move its tables to a directory or a `.duckdb` file. There is no migration path
in the tool, because the tool can no longer read the old one — the rows come out
with `pg_dump` or a `COPY` from the server, and go in as parquet.

**`qanat init --postgres` is removed.** `--store` still takes any path.

**`list_steps` no longer accepts `net`**, and `save_step` no longer accepts
`rebalance` or `decay`. All three read or wrote the removed ledger; the two on
`save_step` could not have worked at all.

**`search_documents` now has a defined sort order**, `document` then
`char_start`. It had none before: a pandas left merge keeps the left side's
order, so the answer was whatever order the spans table happened to hold. On the
example corpus 75 of 77 checked responses are byte-identical and two differ in
order only. An agent asking twice should get the same answer twice, and the
accidental order would have moved on its own the first time a compaction merged
a day's files.

**Six store methods are gone**, none of them called from anywhere in the package:
`start_backtest`, `end_backtest`, `save_bt_weights`, `save_bt_period`,
`bt_periods`, `last_live_backtest` — and with them `backtests`, `backtest`,
`bt_weights`, `steps_net`, `session_backtests`, `step_sessions`, `bar_history`,
and the seven session and ask methods.

**An existing store keeps three orphan metadata tables.** Nothing reads them and
nothing breaks. Dropping them would mean adding migration code in order to
remove code.

## 0.8.0 — 2026-10-25

### An append writes what arrived, not the whole table again

A parquet table was one file, so every write rewrote all of it. Landing one
day of filings into a 100-million-row table wrote **892 MB to add 2 MB**. It
worked, and it threw away the thing parquet was chosen for.

A table is now a directory of files. An append writes one file and touches
nothing else:

```
tables/normalized__facts/
    0000.parquet
    0001.parquet      today, written once
```

Measured, appending to a table of each size:

| table | append | rewrite |
| --- | --- | --- |
| 1 M rows | 7 ms | 17 ms |
| 5 M rows | 8 ms | 53 ms |
| 20 M rows | **11 ms** | 199 ms |

The append stays flat while the rewrite grows with the table, which is the
whole point: the cost of landing a day should depend on the day, not on how
much history is behind it.

**A keyed append asks the footers before it decides.** Every parquet file
records the range it holds for each column, so a key that cannot already be
there needs no rewrite — which is every ordinary time-series append, because
the new dates come after the old ones. When a key really could be there, the
table is rewritten and the old row is replaced rather than duplicated.

**An existing project migrates itself.** A table written by 0.6 or 0.7 as one
file is moved into its own directory when the store opens.

### Breaking: the file layout, for anything reading the files directly

```
0.7   tables/raw__prices.parquet
0.8   tables/raw__prices/0000.parquet
```

Qanat migrates its own projects on open, so nothing inside the tool notices.
A script that reads the corpus without Qanat does: `glob('tables/*.parquet')`
now finds nothing.

**This counts as breaking because the files are a published interface, not an
implementation detail.** The tables are meant to be read without this engine —
standard format, documented schema — so the path they sit at is part of what
was promised. A reader wants `tables/<stage>__<table>/*.parquet`, and a table
is now every file in that directory rather than one file.

That is also the reason for the minor bump rather than a patch.

### Prices ask only for the day they are missing

The connector had a fixed `from:` date, so every poll re-downloaded the whole
history for every company. At eight companies that is 11,672 rows a run. At a
few thousand it is tens of millions, and Yahoo would stop answering.

The runner now reads the newest day already stored and hands it to the
connector, which resumes from there. In `examples/sec-10k` a second run
fetches **16 rows instead of 11,672**.

It resumes one day earlier than the newest stored row, not from the row
itself: the last poll may have run before the close and stored a partial bar.
Re-fetching one day costs one row and the key replaces it.

Only adapters that can use it are given it. `csv` has no upstream to ask.

### Fixed

**An append reported the size of the table rather than what it wrote.** An
incremental fetch of 16 rows logged `11,672 rows`, which looked exactly like
the full re-download it had just stopped doing.

**Appending to a table that did not exist yet crashed.** The branch that
creates the table also makes it exist, so a second check of that ran the
append path before any columns had been worked out. It failed on the first
cold build of the example and passed on every run after, which is the worst
way for a bug to behave.

**The column check now runs before the write path is chosen.** It had moved
inside one of the two paths, so a frame with the wrong columns took the cheap
path and landed as a file that `union_by_name` padded with nulls — a wrong
answer and no error, which is the failure the check exists to stop.


## 0.7.0 — 2026-10-24

### A split made every old price wrong, and the PE with it

Yahoo rewrites its price history after a stock split, and `auto_adjust=False`
does not turn that off — it turns off the *dividend* half. So both columns it
returns are split-adjusted, and the one named `close` is not the price that
traded. NVIDIA split 4-for-1 in 2021 and 10-for-1 in 2024, so its 2021 close
came back as **$13.11 against the $524.54 that was really on the screen**.

**A filing is never rewritten.** The SEC still reports NVIDIA's FY2022 diluted
EPS as $3.85. Dividing a restated price by an original EPS mixes two footings,
and the answer is wrong by the split factor with nothing to show for it:

| filed | `pe` before | `pe` now |
| --- | --- | --- |
| NVDA 2022-03-18 | 6.9 | **68.7** |
| NVDA 2023-02-24 | 13.4 | **133.8** |
| GOOGL 2022-02-02 | 1.3 | **26.4** |
| WMT 2022-03-18 | 10.0 | **29.9** |

Six of the forty filings in `examples/sec-10k` were affected. The error points
one way — a split makes an old price smaller, so it makes an old PE smaller —
so a value screen was pulled towards whatever had split. Alphabet read as a
PE of 1.3, which would have ranked it the cheapest company on the list.

### What changed

`raw.prices` keeps two more columns from the same request: `split_ratio`, the
split that took effect that day, and `dividend`. `history()` already carried
both, so this is a column kept rather than a second fetch.

`normalized.filing_prices` now carries three prices, and which to use depends
on the question:

| the question | the column |
| --- | --- |
| was it cheap? `pe`, `pbr` | **`close_as_printed`** — the other half of the ratio was never rewritten |
| what did it return? | **`adjusted_close`** — a split is not a loss |

`pe` moves to version 3 and reads `close_as_printed`. `returns:` moves to
`adjusted_close`, which also means a return now includes dividends.

### `adjusted_close` is stored, not recomputed

The opposite of the rule for splits, and the reason is measured. A split is
exact arithmetic, so the adjustment is recomputed from the event. Rebuilding
`adjusted_close` from the close and the dividends lands about **1.2% away**
from Yahoo's own figure, because vendors differ on the detail. A 1.2% error on
a yearly return is not acceptable, so the vendor's number is kept.

### `fetched_at`

`adjusted_close` keeps moving as later dividends are paid, so a stored value
with no fetch date cannot be audited. Every price row now records when it was
pulled.

### Breaking

`normalized.filing_prices` has new columns and `pe` is version 3, so a saved
answer pinned to `pe` v2 resolves to the old definition and the old number.
That is the versioning working. Re-run the pipeline to pick up the new one.


## 0.6.1 — 2026-10-24

### The size claim in 0.6.0 was wrong

It said the example corpus is 6.7 MB as parquet against **37 MB** in a DuckDB
file. The 37 MB was that file as it sat on disk after the example had been
rebuilt many times: about half of it was space freed by earlier writes that
the file had not given back. Comparing a fresh file to a fresh file, it is
**7 MB against 18 MB**.

Still worth having, and still mostly one table -- `normalized.spans` holds the
filing text and goes 12.6 MB to 5.4 MB, because prose repeats itself and
compresses hard. But two and a half times is the honest figure, not five and a
half, and the README said the wrong one on PyPI.

Documentation only. No code changed between 0.6.0 and 0.6.1.


## 0.6.0 — 2026-10-24

### The store is parquet files read by DuckDB

`store: ./data` — a directory — is the default for a new project. A `.duckdb`
path and a `postgresql://` DSN both still work and are unchanged.

**The reason is the second person.** A DuckDB file takes an exclusive lock, so
while one person is ingesting, a teammate opening the same project is refused
outright. Not slowed — refused. That limit is written down in three places in
this repo as a *hosting* limit, and it is not: it is a limit on the second
person, and a team sharing a corpus meets it on the first day. Open source is
ordinarily used by teams.

With parquet the writer builds a new file and renames it into place. A rename
within one directory is atomic, so a reader globbing for `*.parquet` sees the
old file or the new one and never a half-written one, and a reader already
part-way through a scan keeps the file it opened. Nobody waits.

Measured on `examples/sec-10k`, while a writer was landing 600,000 rows: the
reader answered in 1–3 ms. On a DuckDB file the same reader gets `StoreBusy`.
Both cases are tests.

### It is also smaller, by about two and a half times

The forty filings in `examples/sec-10k` are **7 MB as parquet against 18 MB in
a freshly built DuckDB file**, same rows.

Nearly all of the difference is one table. `normalized.spans` holds the filing
text -- 904 sections of English, some over 100 KB -- and goes 12.6 MB to 5.4 MB.
Prose repeats itself, so it compresses hard. `facts` is 4.7 MB to 1.4 MB and
the small tables barely move, because an empty DuckDB file is half a megabyte
before anything is in it.

The two formats are packed for different jobs. DuckDB keeps its pieces small
enough to reach one row, which is what updating and deleting need. Parquet
keeps them big, which compresses better and suits a table that is written once
and scanned. A filing is never edited, so nothing is given up here.

**The figure first published for this was 37 MB, which was wrong.** That was
the DuckDB file as it actually sat on disk after the example had been rebuilt
many times, and about half of it was space freed by earlier writes that the
file had not given back. The honest comparison is against a fresh file.

### What the tables look like

One file per table, under `<store>/tables/`:

```
data/
  tables/
    raw__documents.parquet
    normalized__facts.parquet
  meta.duckdb          the run log, opened only when something asks for it
```

**The metadata is the half that still wants a database**, because runs, events
and applied state are updated row at a time. It stays DuckDB, in its own file,
and is attached lazily — a caller that only reads data never opens it. That is
what keeps a teammate's query working while an ingest holds the log.

The cost is named: a pure reader gets no last-written timestamp on
`table_info`, because fetching it would mean taking the one lock the design
exists to avoid.

### Equivalence is the claim, so CI runs the suite twice

`QANAT_TEST_STORE=parquet uv run pytest` runs the whole suite against the new
backend. Same tests, same assertions. CI runs both on every push, because a
storage kind that passes its own tests and quietly fails the real ones is worse
than not having one.

### Fixed on the way

**Opening the run log lifted the as-of views.** Attaching the metadata file
reset `search_path`, which took the point-in-time schema off the front of it.
Every step then read the live table and the lookahead guard caught it as a
leak — the right failure for the wrong reason. One method now builds that
string and three callers use it.

**Retention reached into `store.con` with raw SQL.** It is `store.prune_rows()`
now, which a parquet store answers by rewriting the rows that stay.

### Breaking

Nothing. A project with `store: ./data/qanat.duckdb` behaves exactly as it did.
`qanat init` writes `store: ./data` for new projects only.

## 0.5.0 — 2026-10-19

### Real filings, and nothing invented left in the package

Every bundled example was made up, and three of the five did not load at all:
`equity`, `filings-sample` and `scheduled-ingest` still carried `split:`,
`benchmark:`, `bar:` and a double producer, which 0.4.0 made validation errors.
Nothing held them against `qanat check`, so nobody found out.

All five are gone, along with the `synthetic` connector that fed them. In their
place is one example built from documents the SEC published.

**`examples/sec-10k`** — eight companies, five years each, forty 10-K filings
downloaded from EDGAR on the first run. Apple, Microsoft, Alphabet, Meta,
NVIDIA, Walmart, Target and Costco: two groups that are each internally
comparable and not comparable with each other, which is what a relative screen
needs and what an honest one admits. 43,104 tagged numbers and 904 document
sections.

Their fiscal years end in January, February, June, August, September and
December, and the gap between period end and filing runs from 24 to 47 days. A
pipeline that only ever sees 31 December year-ends never has to get the clock
right. This one does.

### Three new pieces

**`sec` connector.** Resolves tickers, follows the paginated submissions pages
that a frequent filer's older 10-Ks hide behind, fetches each primary document
and stores it gzipped. The row it lands uses the platform's names — `id`,
`entity`, `doc_type`, `published_at`, `period_end`, `source` — with the SEC's
own keys in one `source_keys` field, so the core schema never learns what a CIK
is. Needs a contact in the User-Agent, which the SEC requires and which this
refuses to guess.

**`qanat.xbrl`.** Reads inline XBRL: resolves every context into a period and a
dimension set, resolves units including ratios, and applies `scale`, `sign` and
the transform a `format` names. Those three are the ones that matter — get any
wrong and the number is off by an order of magnitude or by its sign, and stays
plausible. Dimensions are kept as sorted JSON, because segment revenue and
total revenue are otherwise the same row. No new dependency: inline XBRL is
XHTML and the standard library parses it.

**`qanat.sections`.** Splits a filing into its Items and records how each
boundary was decided. Most matches for "Item 1A" in a 10-K are the contents
page or a cross-reference, not the heading, so the title is the signal and the
`rule` travels with the span.

### `qanat init` scaffolds against EDGAR

The starter pulled from the fake market and ran offline. It now pulls two
companies and two years of real 10-Ks, which needs a network and
`SEC_USER_AGENT` but no account and no API key. `--demo` runs the pipeline
instead of wiring a basket and pricing it.

The test suite grew a `conftest.py` that writes its own CSV-backed project, so
tests stay offline. A fixture may be invented where an example may not.

### Fixed

The package description 0.4.1 corrected in `pyproject.toml` was still in two
other places: `qanat --help` and `qanat/__init__.py` both announced an MCP
server that "tests each one inside its own industry", which is the claim 0.4.0
removed.

`examples/` is now held against `qanat check` by a test, which is how three
broken examples shipped.

### Screen is the only word, and it takes one date or a window

`qanat backtest` is gone, and so is the engine behind it. What replaces it is
`qanat screen` and a `screen` MCP tool, which answer the question the product
is named after.

```bash
qanat screen --filter '[{"metric":"pe","op":"<","value":30}]' --as-of 2025-12-31
qanat screen --filter '[{"metric":"pe","op":"<","value":30}]' --from 2021-12-31 --to 2025-12-31
```

A window of one is a single date, so the rows come back the same shape either
way and a caller never branches on which form it asked for.

**Three outputs, and nothing else.** The list of who passed. Each company's
own forward return, from its filing to its next one. And the count of how many
could be evaluated at all, because a screen that quietly dropped half the
market has said something false about who passed.

Nothing is added up. No average across years, no comparison against the
companies that failed, no equity curve. The returns run between each company's
own dates, because Costco files in October and Walmart in March and there is
no shared calendar to price them on.

**`replay` is not a word any more, in the engine either.** It meant running
the graph once per as-of date, which is what screening over a window is. One
of the two had to go and the product is named after the other. 124 occurrences
across the package, including the marker written into the store — which is
read under both spellings so a store from 0.4.x still recovers correctly.

### Nothing simulates holding a position

Gone: turnover, fees, slippage, net, the equity curve, the hit rate, decay
blending, basket combining, the `pnl` stage and the `backtest:` block. Pricing
a selection as a portfolio needs a decision about how much of each company to
hold, and that decision is the user's and is made outside this package.

This is the second half of a cut 0.4.0 started. 0.4.0 removed the `weights`
MCP tool; the engine behind it stayed, and the README had to carry a paragraph
apologising for it.

### The layers are yours

`kind` stops being an enum of five. Only `raw` means anything to the platform:
a landed stage, written by sources and never by a step. Everything else is a
name you chose. `weights_stage`, `pnl_stage`, `weights_steps`, `weights_name`
and `weights_step` are gone from the model.

`docs/contract.md` is rewritten around the four properties that survive. The
cost is real and it is stated there: `check` can no longer catch a cleaning
layer placed after something computed, so a pipeline can be valid and still
compute nonsense.

### Metrics, and the line between a formula and a threshold

A `metrics:` block defines formulas with names and versions. A metric is
arithmetic — `pe = price / diluted EPS` — so it is shared and the same for
everybody. A threshold is a judgement, so it arrives with the call and never
lives in the project. A clause pairs the two.

Bump `version` rather than editing a formula in place: a saved answer points
at a version, so an edit silently changes what an old answer meant.

### The reading surface: five tools

`list_sections`, `read_section`, `search_documents`, `read_facts` and
`check_number`. Each has one rule behind it.

`read_section` pages and never returns a whole Item — Item 1A runs past 100 KB
in a large filer, and a tool that hands that over has spent the context the
agent needed to think with. `list_sections` reports each length first, and
which rule decided each boundary. `search_documents` returns locations and
never bodies. `check_number` puts a number you read in prose next to the
tagged numbers near it and **refuses to say which is right**, because a gap
means either the prose was misread or the two are different measures of the
same subject, and the tool can tell neither from the other.

Which tables these read is a `corpus:` block, because the platform does not
name layers.

### Prices, from Yahoo, with the licence recorded

A `yfinance` connector behind the `prices` extra. Both closes are kept and
which is which is a column: the printed close is what was true that day, and
the adjusted one is restated for every later split.

**It is not a source anything may be sold from.** Yahoo's terms do not grant
redistribution, so every row carries `source: yfinance` and that column is
what a later cleanup acts on. A store that mixes these in with licensed rows
and does not record which is which cannot be separated afterwards.

### The MCP surface

23 tools at `full`, 15 at `research`, 12 at `data`. Was 21 / 13 / 6.

Nothing in `research` writes anything at all now. A screen is a query, and
there is nowhere in Qanat a per-user result could correctly live, because the
store cannot tell two callers apart.

### Breaking

`qanat backtest`, `qanat backtests` and `qanat report` are gone; use `qanat screen`.
The `backtest`, `backtest_conditions`, `list_backtests`, `report` and `period` MCP tools go with them.
`backtest:` in a project file is rejected, as are `rebalance:` and `decay:` on a step.
`connector: synthetic` is gone; use `csv` with a file you wrote, or `sec`.
`qanat.sort` and `qanat.backtest` are gone, and so is `qanat init --demo`'s basket wiring.
`scaffold.add_demo_steps`, `DEMO_INDICATOR` and `DEMO_SORT` are gone.
Every bundled example is gone, replaced by `examples/sec-10k`.

### Not in this release

The metric map. `pe` and `net_margin` in the example are a worked example of
the problem, not a solution to it: filers do not agree on a tag, and NVIDIA
uses `Revenues` where Apple uses
`RevenueFromContractWithCustomerExcludingAssessedTax`. Taking one and not the
other produced a 271% net margin before it was caught. Mapping 50 to 100 plain
names onto the tags filers really use is the large piece of work left on the
fundamental side.

A price source anything may be sold from. `yfinance` unblocks the build and is
not that.

## 0.4.1 — 2026-10-18

### The package description said the thing 0.4.0 removed

PyPI and every package index read the one-liner out of `pyproject.toml`, and that line still said
*"an MCP server that turns filings and prices into valuation indicators, and tests each one inside
its own industry."* Testing an indicator inside its industry is exactly what 0.4.0 took out, so the
release shipped with a tagline contradicting it.

It now reads: **a data platform for investment research. It ingests financial data sources and
computes point-in-time financial metrics for valuation and screening. Delivered as an MCP server.**

Keywords follow: `backtesting`, `indicators` and `feature-engineering` out; `investment-research`,
`stock-screener`, `point-in-time`, `financial-data` and `data-platform` in.

Metadata only. No code changed between 0.4.0 and 0.4.1.


## 0.4.0 — 2026-10-18

### Qanat is a data platform for investment research, not a backtesting engine

> A data platform for investment research. It ingests financial data sources and computes
> point-in-time financial metrics for valuation and screening.

A data platform does four things: ingest, save, transform, serve. Plus an orchestrator that runs
those four and checks each one did what it should. This release removes everything in the package
that was not one of them. **2,120 lines out, 104 in.**

### Nothing in it judges a result any more

Gone: the significance bar (`bar:`, `read_bar`, `set_bar`), the trial ledger (`record_trial`,
`list_trials`), the indicator IC block (`--indicator`, `indicators:`, `ic`, `spread`, `autocorr`,
`ic_mean`, `ic_t`, `ic_hit`), run comparison (`qanat compare`, `compare`), `vol`, `sharpe` and the
t-statistic.

The reason is arithmetic rather than taste. An annual rebalance's sample size is the number of
years, not the number of companies, because every company in one year shares that year. At fourteen
annual rebalances, which is every year of XBRL filings there is, a significance test needs an IC of
0.069 and a real value indicator is 0.02 to 0.06. **The test fails on a true effect at any history
length anyone can have**, so printing it was worse than printing nothing.

What replaces it: a replay reports one row per rebalance date, and `periods` sits next to the
number. A figure from four rebalances and a figure from four hundred are not the same claim.

### Nothing in it simulates holding a position

Gone: the `weights` MCP tool, `benchmark:` and `benchmark_returns`, `benchmark_net`, `excess_net`,
and the in-sample / out-of-sample split (`split:`, `segment`).

A benchmark comparison and an excess return are statements about a portfolio, and a portfolio needs
a decision about how much of each company to hold. That decision is the user's and is made outside
this package.

### Live scoring is gone

Gone: `live:`, `live_steps:`, `live_from:`, the frontier that separated live from out-of-sample,
`live_window`, and the scheduler's forward-scoring pass. Live left the scope in 2026-09-04 and the
code had not caught up.

### The unattended pass is gone

Gone: `research.py` and `headless.py`, the `research:` and `agent:` blocks, and the scheduler hooks
that fired them. That was a loop driving an installed agent CLI overnight to try to break a strategy
and record every attempt, which is factor validation with a robot doing it.

**This one is a real loss and worth naming.** It was the only part of the package that worked while
nobody was watching, and the trial counter was the only defence against trying fifty indicators and
reporting the best. Neither is replaced. The product no longer makes the claim they protected.

### What stayed, and why

`scheduler.py` and `retention.py` were both on the cut list and both came back. The scheduler is the
orchestrator: ingestion is scheduled too, not only transformation, and a platform that only moves
when a person asks is not a platform. Row retention is part of saving.

The point-in-time replay stayed and is the most valuable code here. Each date reads only the rows
that were public then.

### The MCP surface is smaller

21 tools at `full`, 13 at `research`, 6 at `data`. Was 27 / 18 / 6. Every tool definition is sent on
every request, so this is a real cost saving per call as well as a shorter list for a model to pick
from.

### Breaking

Any project with `bar:`, `benchmark:`, `split:`, `indicators:`, `groups:`, `live:`, `live_steps:`,
`live_from:`, `research:` or `agent:` in its `qanat.yaml` will fail validation. Delete those keys.
Callers of the removed MCP tools or `qanat compare` will get an unknown-tool error.

### Not in this release

Three decisions are made and not built: user-named layers instead of the five fixed kinds, versioned
metric definitions with their values kept, and screening as one call rather than a step you write.
The README says which parts of it are the direction rather than the present.


## 0.3.2 — 2026-10-12

### An indicator can be scored on its own, not only through a basket

`qanat backtest --indicator features.momentum:momentum`, or `indicators:` in the `backtest:`
block, scores a column alongside the basket. Repeat the flag for several.

| | |
| --- | --- |
| `ic` | rank correlation between the column and the return that followed, per as-of date |
| `spread` | the top group's mean return minus the bottom group's, over `groups:` groups (default 5) |
| `autocorr` | rank correlation with the same column on the previous as-of date |

The summary carries `ic_mean`, `ic_t` and `ic_hit`, the share of dates the correlation was
positive. `qanat backtest` and `qanat report` print the block, the `backtest` MCP tool takes an
`indicators` array, and `report` returns both levels under `indicator_summary` and
`indicator_periods`.

**Nothing existing changes.** Two keys are added to a backtest result and two fields to
`BacktestResult`, named `indicator_periods` and `indicator_summary` the way `periods` and `totals`
already are. `_qanat_bt_periods` keeps its ten columns, `Period` keeps its ten fields, and a run
asked for no indicators returns an empty list for both.

Until now the only way to ask whether an indicator meant anything was to hold the top of it and
look at the money. That answers one cut of the ranking. A column can order the universe and still
lose in a basket of four names, and the reverse happens as often.

Both numbers are measured on the period's own two price days, so the fill rule does not change:
the return starts at the first price strictly after the as-of date. An indicator row only exists
for a period that was priced.

`ic` is `null` rather than `0.0` where fewer than three names could be compared, or where the
column or the returns hold one value. Where fewer than two names land in each end, no spread is
reported and the run says so once, naming the `groups:` value that would fit.

**One sweep is not one trial.** Scoring twenty columns is twenty attempts at finding something.
The engine does not record them for you: `record_trial` is still the caller's call, and
`bar: {rule: count}` is what divides the significance by how many there were.

New table `_qanat_bt_indicators`, one row per indicator per period, created on open like the rest
of the meta tables. Nothing existing changes shape.

### The description, and the page

`qanat --help`, the package summary and the README all said *an MCP server for quant factor
processing and backtesting*. They now say **an MCP server that turns filings and prices into
valuation indicators, and tests each one inside its own industry**. No code behaves differently.

The README was also a release behind: it offered four shelf strategies that 0.3.1 deleted, counted
31 tools where there are 27, and typed the `normalized` stage as `kind: features`, which `qanat
check` now refuses. `docs/agents.md` had the three scope counts wrong for the same reason.


## 0.3.1 — 2026-10-11

**Breaking, despite the patch number.** Four tools are deleted, two CLI flags are renamed,
one `qanat.yaml` field is renamed, and a database column is renamed on open. The upgrade
list is at the end of this section; read it before installing over a project you care about.

There are no deprecation aliases: registering old and new names doubles five tool
definitions, and every definition is sent on every request.

### `alpha` is deleted, and nothing replaced it

`docs/words.md` defined an alpha as *the step that writes a weights table*, which is
`step` plus a destination stage and no information of its own. A second word for one
thing is what the first line of that file forbids.

So the thing has no name, and the stage is what identifies it. `list_steps` gained a
`stage` filter, which is how you find what produces the weights tables now, and a `net`
flag that joins the replay history per step: `runs`, `last_run`, `last_net`, `best_net`,
and which step is wired. A step removed from the file keeps its history, because what it
earned still happened.

| Was | Is |
| --- | --- |
| `alpha_book` | `list_steps(stage: "weights", net: true)` |
| `list_alphas`, `read_alpha`, `use_alpha` | deleted with the shelf |
| `qanat alphas` | deleted |
| `--alpha` on `qanat backtest` | `--step` |
| `alpha` on the `backtest`, `list_trials` tools | `step` |
| `alpha` in the `bar:` block | `significance`, which is what it always meant |
| `live_alphas:` in `qanat.yaml` | `live_steps:` |
| `Project.alphas`, `.alpha()`, `.alpha_name()` | `.weights_steps`, `.weights_step()`, `.weights_name()` |
| the `alpha_` step-id prefix | dropped. The stage says it |

`list_steps` and `read_step` move from `full` to `research`. Reading a definition is not
authoring one, and the pair existed only because the shelf offered a research-scope view
of something else. **27 tools, down from 31.**

### The shelf is gone, and one sort replaced it

It held `momentum`, `reversal`, `low_vol` and `neutral_momentum`. Each computed one
number per symbol per date and then did the same three things: rank the universe, keep
the top few, weight them equally. A number per symbol per date is an **indicator**, and
it belongs in the features stage with every other computed column.

So there is no catalogue. `qanat init --demo` writes one indicator step and one sort over
it, and the variation lives in `options.column` rather than in a different script. That
is also the honest shape for what the engine does: testing whether an indicator meant
anything requires building a paper basket from it on each rebalance date, and the
procedure for doing that never changes.

### `normalized` is a stage kind

The scaffold always listed five stages and the enum had four, so the stage holding
point-in-time facts carried `kind: features` and the contract could not say where it
belonged. It can now: after `raw`, before anything computed, and `qanat check` enforces
both. Existing projects keep working, because a kind is a label — but a project written
before this release should change that one line.

### One database migration, and it is automatic

`_qanat_backtests.alpha` is renamed to `step` on open. Databases written before today are
renamed rather than re-created, so every backtest anyone already ran keeps its row.
Nothing else persisted changes, and no table is renamed.

The rename is **asked for rather than attempted**. A rename that fails because the column
is absent looks exactly like one that fails because the database is unwritable, and
swallowing the second to tolerate the first is how a migration goes quiet. So it reads
`information_schema` first. There is nothing to run: the first open of this version does it.

### Upgrading

| Was | Is |
| --- | --- |
| `alpha_book` | `list_steps(stage: "weights", net: true)` |
| `list_alphas`, `read_alpha`, `use_alpha` | deleted with the shelf |
| `qanat alphas` | deleted |
| `qanat backtest --alpha` | `--step` |
| `alpha` on the `backtest` and `list_trials` tools | `step` |
| `alpha:` in the `bar:` block | `significance:` |
| `live_alphas:` in `qanat.yaml` | `live_steps:` |
| `Project.alphas`, `.alpha()`, `.alpha_name()` | `.weights_steps`, `.weights_step()`, `.weights_name()` |
| the `alpha_` step-id prefix | drop it. The stage says it |
| `kind: features` on your `normalized` stage | `kind: normalized` |

180 tests, 6 skipped, and 13 audit batteries including the leakage one.

## 0.3.0 — 2026-09-30

### Qanat is an MCP server for quant factor processing and backtesting

Point it at any source that carries a timestamp. It processes that into factors, stores
them, replays the whole chain over history one date at a time with no lookahead, prices
what the portfolio held after fees and slippage, and serves all of it to your agent over
MCP.

That is what Qanat has always done. This is the release where the package says it and
says nothing else.

```bash
claude mcp add qanat -- qanat mcp --scope research
```

31 tools. Ask "what feeds the momentum strategy", "test this over 2015 to 2024 and tell
me what survived costs", "why did it lose money in March". Your agent reads the tables,
runs the replay, opens the period, and shows what was held.

### Three scopes, and each one is a promise

`--read-only` split the tools 23 and 10. That describes how the code is written and
promises nothing anybody could build against. It is replaced by three nested scopes:

    qanat mcp --scope data        6 tools   read the tables, including as-of
    qanat mcp --scope research   19 tools   adds replays, results, comparisons
    qanat mcp                    31 tools   adds authoring, ingest, scheduling

`data` is the door an institution connects at. `research` is the door a hosted service
connects at. Each is a published contract, so adding a tool to `data` changes what
somebody has already built against.

`scope` has no default on the tool decorator, so a tool cannot be added without naming
who may see it. And the split does real work: `set_bar` sits in `full` while
`record_trial` sits in `research`, so a caller can write down what it tried and cannot
lower the line those attempts are held to. A tool above your scope names its scope
instead of pretending not to exist.

### It no longer has to be on your machine

```bash
qanat mcp --http --port 8421 --scope research --token "$QANAT_MCP_TOKEN"
qanat serve     --port 8421 --scope research --token "$QANAT_MCP_TOKEN"   # and the scheduler
```

MCP's Streamable HTTP transport on `/mcp`, with sessions. The scope is fixed by the
command that starts the server, so nothing in a request can widen it. It binds to
127.0.0.1 and refuses any other address without a token.

`qanat serve` is that server with a clock: it opens the store, runs the scheduler, and
mounts the same endpoint, so one process holds the store and everything reaches the
project through it.

One process serves one project, because the store takes one writer. Two projects means
two processes, and many tenants means Postgres and a store each.

### What you install is the engine and the server

The console is gone, and so is the terminal app and the HTTP API behind them. Your agent
client is the screen.

That is about 14,000 lines out of the package, and it is the point rather than the cost.
A person who opened this repo used to see a chat window and a dashboard and decide what
Qanat was before reading a word. The answer to "agent? tool? engine?" was the code, not
the README. What installs now is the replay engine, the CLI that operates it, and the MCP
server, and nothing you have to look at.

`agent.py` is `headless.py`, because the filename was making the claim.

### The unattended pass got narrower and better fenced

It tries to break your best strategy overnight and records every attempt, and it used to
do that through a dozen curl endpoints with `--allowedTools Bash`. That is a wide door.
Asked once to reshape some ideas, the agent walked out of the project into Qanat's own
installed source and then into `~/.claude/projects`.

It now reaches the project over MCP at `--scope research`, with the tools that scope
offers and nothing besides. The scope is also what stops it editing the strategy it is
supposed to be attacking. That used to be a sentence in a prompt.

### Negative costs are refused everywhere, not in one place

A negative fee pays you to trade, so turnover becomes profit and the run lands in the
strategy book looking like a discovery: -9999 bps once put +1938% into it with nothing
marking it. That was refused by a `ge=0` on the console's request model, which meant it
held for exactly one caller. It is in the engine now.

### Upgrading

`--read-only` is gone: use `--scope data` to read tables, or `--scope research` to add
replays. `qanat serve` no longer opens a console and no longer serves `/api/*`; it serves
`/mcp`. `qanat tui` is gone. Everything else on the CLI is unchanged.

180 tests, and the release check that used to verify the wheel carried console assets now
verifies it carries none.

## 0.2.0 — 2026-09-21

### The conversation is the console

The Ask box was one line, repeated identically on four pages -- identical because it
had no relationship to any of them. A text field above an interface you drive
yourself is the wrong shape for a console whose agent can already reach every tool
it exposes.

The thread has a side now, and the space beside it stopped being a page and became
a response surface: ask about a table and the table opens, ask for a replay and the
equity curve is what you are looking at when the answer lands. The tab row is gone,
because it named the same four destinations the state spine already names.

Nothing new is reported to make that work. The agent talks to the console's own HTTP
API, so every tool call was already a request arriving at this server; a middleware
notes what was asked and which surface it is about. The page stamps its own fetches
so they stay out of it -- without that the console feeds itself, a repaint landing in
the trace that tells the console to repaint.

The reply streams. Server-sent events carry the text and the tool calls on one
connection, so their order is the order they happened in, and the client walks toward
the text a few characters a frame because a model emits a clause at a time.

### Four surfaces, and one of them was missing

**Data** profiles what you connected: fill, distinct count and the span each column
covers, computed in the database rather than by paging rows. The coverage bar is the
point -- it turns "57 rows" into "this reaches across a seventh of your history".

**Alpha** is the graph, and steps are wired on it by clicking the tables that feed
them. `from:` has always been a list and the scaffold's own `portfolio` alpha reads
three, but every editor offered one.

**Live** had an engine nobody could reach. It has a page: the forward return drawn
against the rate the out-of-sample half implied, the next pass date, and what it is
holding now.

### Fixed

- Live scoring never ran in a project with more than one alpha. The scheduler called
  `run_backtest` with no alpha, the refusal went to the event log, and the pass was
  retried every thirty seconds forever while the console said everything was fine.
  `live_alphas:` names the choice; a project that cannot say gets one error and stops.
- `live_from` was stamped before the run, and it writes once ever -- so a pass that
  then failed left the date defining out-of-sample pointing at a moment nothing was
  ever scored at. It is stamped after the pass lands.
- Periods that held nothing were counted as losses in the hit rate and as zeroes in
  the per-period average. `totals` now carries `held_periods` and `flat_periods`
  alongside both figures recomputed over the periods that held something.
- `POST /api/steps` passed its body straight to `Step`, which forbids extras, so
  `source` died in pydantic -- the console had never once created a step.
- Opening any alpha and pressing save wrote an empty options block over its
  `lookback` and `top_n`, because those fields were only drawn for a shelf rule.
- `save_project` was `yaml.safe_dump`, so the first edit anything made deleted every
  comment in `qanat.yaml`. Values are laid onto the tree parsed from the file now.
- The Ask agent wandered: asked to reshape some ideas it read qanat's own installed
  source and then `~/.claude/projects`. It runs with `Bash` alone and a brief that
  says where the project ends, and it no longer builds when asked not to.
- `use_alpha` refused on a project with no universe and said to edit `qanat.yaml` by
  hand, which an agent over MCP cannot do. `save_universe` is the tool that error
  now names.
- The four MCP write tools returned `{"files": [...]}` that never held files -- it
  was `rep.warnings` the whole time.
- The Results header on the backtest surface spilled over the strategies above it.
  Its rule ended in a comma and no block, so it ran on to the run log's rule and
  took `display:flex;flex:0 0 132px` -- which stacked the header onto three lines
  inside a bar 26px tall and un-hid the drag grip over the book.
- `qanat --version` and the banner `qanat serve` prints both said 0.1.3, because
  `__version__` was a literal that two releases bumped `pyproject.toml` without.
  It is read from the installed metadata now, so it cannot drift again.

### Added

- `profile_table` and `save_universe`, bringing the agent surface to 29 tools.
- `ruamel.yaml`, so an edit keeps the comments somebody wrote.

## 0.1.5 — 2026-09-15

### Ask it in plain English

The console has an input box on both pages, and it holds no key. It runs whichever
agent CLI is already installed and signed in -- Claude Code, Cursor -- headless, in
the project directory. Nothing to paste, nothing to bill, and the credential stays
where the person put it.

A DuckDB file takes one writer and the console is holding it, so the agent cannot
open a second `qanat mcp` in the same project. It is pointed at the console's own
HTTP API instead: the same service layer the MCP tools sit on, reached over the
loopback port already serving. One process, one writer, no lock.

What it did shows underneath as it happens -- the calls it made, then a `diff` of
what actually changed in the project, `weights.momentum · 4 → 5 rows`. The panel
floats rather than pushing the report down the page, folds away while it is still
working (the bar keeps a one-line ticker so nothing is lost), and `ask` becomes
`stop` while it runs. Stopping kills the process; whatever it already did stays done.

### Two pages, not one screen

Strategies answers "did my idea make money": the book as a table across the top,
then the report, equity curve first. Pipeline answers "how was this built": the
graph, the tables, the steps that wrote them. You only need the second when the
first gives you a number worth questioning, and the run log is on both because an
agent can be writing a step while you read a result.

The backtest form asks four questions -- alpha, from, to, rebalance -- with the
other eight under `costs and controls`. Nothing was removed; you are just not asked
about `embargo` before you have asked anything else.

### The console only answers to this machine

`POST /api/steps` writes a step script and `POST /api/jobs/<id>/run` runs it, so a
page that can reach the API can run code on the machine serving it. Binding to
loopback does not prevent that: a site you visit can resolve its own domain to
127.0.0.1 and call the console believing it is same-origin, and CORS never enters
into it. Every request is now checked against the name the browser asked for.
Anything but loopback is refused, and serving under a real hostname is a deliberate
setting: `QANAT_ALLOWED_HOSTS=qanat.example.com`.

### Who did it

Every event carries an actor -- `agent`, `you`, or `schedule` -- and the run log
shows it. A project that changes while you are reading something else should say
who changed it.

### Fixed

- The console's `api()` helper accepted an options argument and ignored it, so every
  caller that thought it was posting was quietly issuing a GET.
- The README led with the mechanism. It now says what the thing does first.

## 0.1.4 — 2026-09-13

### The console itself, in the terminal

`qanat tui` is the console without the browser. Three panes: the DAG on top, a chart
selector, and every alpha this project declares or has ever priced with its last run
beside it. Move with the arrow keys or `j`/`k`, Enter to open a result, `h`/`l` to
change chart between equity, drawdown, per period, turnover and holdings.

Enter on an alpha nobody has priced runs the replay and draws it as it happens. The
DAG fills in from the left once per as-of date, the curve gains a point per closed
rebalance, and the alpha's row counts up -- all off `progress.snapshot()`, the same
in-memory record `qanat serve` polls, read from the process doing the work. Only the
lineage the replay actually walks is drawn, so it is four boxes rather than seventeen.

No new dependency. Raw mode, the alternate screen, a repaint that sends only the rows
that moved, and the character grid `qanat graph` already draws on. Curves are braille,
which makes a 60x8 box a 120x32 plot; `--ascii` gives that up for terminals that need
it.

`q` will not quit out from under a running replay -- `Q` abandons it, and says that
the tables it rewrote need `qanat run`. A terminal that goes away ends the loop rather
than spinning on it.

### The console's picture, in the terminal

`qanat graph` draws the pipeline where you already are: a column per stage, a box per
table, the step that writes it on the arrow, and the four stage colours the console
uses. It reads `build_graph` — the console's own read model — so an arrow here is an
arrow there and a row count is the same `count(*)`.

Columns are layers rather than stages, because a features stage is allowed to chain
and an edge inside one column would have to leave it and come back. A stage owns as
many columns as its longest chain, and the rule across the top says which. An edge
that skips a column is given a row to pass through, and nothing else is placed on
that row — two lines sharing a row in a character grid are one line, and would claim
an edge that is not there.

`--color auto|always|never` (and `NO_COLOR`), `--ascii`, `--no-labels`, `--width`.
Piped, it keeps its full width and drops the colour; on a terminal too narrow for the
step names it says so rather than wrapping.

## 0.1.3 — 2026-09-10

The last nine open findings from the audit, and one regression the audit found in
its own previous fix. Nothing is open now; six findings remain partly fixed, and
[`audit/FINDINGS.md`](audit/FINDINGS.md) says what is left of each.

### The graph is the real graph now

**A `.sql` body could read a table the step never declared.** `ctx.read` has always
refused an undeclared table and said why, but naming it in SQL went straight round
that. The consequences were all quiet: the console drew an arrow that was not where
the data came from, `qanat check` warned that a table two steps read "is never read
by anything", and `plan().stale()` never marked the consumer — so it stayed one
generation behind for ever while reporting `ok`.

Both doors are shut. `qanat check` reads the `.sql` body and errors on a table that
is in the project but not in `from:`; `ctx.sql` does the same at run time. Comments
and string literals are ignored, so a table name inside a comment is still a comment.

### A job that will not finish

**A job had no time limit and no way to stop it**, so it held its worker until the
process ended — and four of those stopped the scheduler dead, with nothing but warn
events to say so.

A job may now set `timeout: 10m`, or a project may set `job_timeout:` for all of
them. When it expires the scheduler frees the worker and closes the run row as
`timeout` instead of leaving it saying `running` for ever. `DELETE /api/jobs/{id}/run`
does the same on demand, and `/api/graph` now reports `workers` and `busy` so
starvation is visible without reading the log.

The limit is stated rather than hidden: nothing in this process can end a running
Python thread. The job finishes on its own and its result is discarded. What is
fixed is the scheduler carrying on, and the console no longer showing the job as
running.

### Smaller things that were left

- **The lookahead guard is honest about its one gap.** It returns early when a table
  has no recognised time column — and such a table is not filtered by the as-of views
  either. The step now says so when it writes one, and the backtest report lists them
  under `no_clock`, instead of leaving the promise wider than the code.
- **A store outside the project directory is called out** by `qanat check`. It is a
  real choice, not an error, but it means copying the project no longer copies the
  work.
- **`payload: true` is documented for the shapes that need it.** The docstring
  offered it for parallel arrays, which land correctly without it, while the two
  shapes that genuinely need it went unmentioned. It now describes the `records:`
  array index and the single-object body as well.

### The console, for anyone not using a mouse

- **A folded panel no longer keeps its buttons in the tab order.** `overflow: hidden`
  clips pixels and removes nothing, so a closed rail kept every button, chip, pager
  and form field focusable — and with no focus ring you were walking through controls
  you could not see.
- **`edit` on an alpha card is a real button.** It was a `<span>` with a click handler
  *inside* the card's own `<button>`, so pressing Enter on the card always picked the
  alpha and never opened it — editing was mouse-only, with no keyboard path at all.
  The card and `edit` are siblings now, and `edit` appears on focus as well as hover.
- **A column header is a control.** Sorting was bound to `<th>`, which cannot take
  focus and carries no state; it is a button now, with `aria-sort` on the header.
- **A rebalance can be opened without a mouse.** Clicking a bar opens one period and
  dragging narrows the report, both on a plain `<div>` — so the drill panel told
  people to "click a bar above" when they had no way to click one. There is now one
  control per rebalance beside the chart.

### A regression this audit caught in its own fix

The 0.1.2 fix for live progress put its two helpers in the wrong one of
`backtests.js`'s two IIFEs. `tick` threw `ReferenceError: backoff is not defined` on
its first call, its `catch` threw the same error again, and nothing rescheduled — the
progress poller was dead from page load, which is exactly what that fix was for.

It was found the same way everything else here was: by opening the console in a
browser and watching what it did. The poller is now checked by counting the requests
it makes, not by reading the code that should make them.

## 0.1.2 — 2026-09-09

A chaos audit of the whole tool, and the fixes it produced. Seventy-three findings
are written up in [`audit/`](audit/) with the scripts that produced them; fifty-eight
are fixed here, and `tests/test_audit_fixes.py` keeps each one from coming back.

Nothing below changes how a project is written. The demo, the examples and every
existing `qanat.yaml` still run — but several of them now report things they used
to swallow, and a few now refuse what they used to accept.

### An alpha could see the future

The as-of views a replay reads through had three ways around them, and a cheating
alpha earned **1292% against an honest 3.40%** with no failure, warning or note.

- **`ctx.store.read()` ignored the clock.** Reads are pinned to the home schema so
  that `search_path` cannot move a *write*; applied to reads it also meant the store
  handed back the whole history mid-replay. Reads now go through the as-of view.
- **A schema-qualified `ctx.sql("… FROM main.raw__bars")` stepped around them.** A
  replay never re-polls a source, so the raw tables are the one place the full
  history survives — and naming the schema reached it. `ctx.sql` now refuses a
  schema-qualified reference during a replay and says why.
- **A timezone offset was thrown away.** `CAST(col AS TIMESTAMP)` kept the wall
  clock, so a `16:00-05:00` row was visible four hours before it happened and a
  `+09:00` row nine hours late. Against the default DuckDB store every as-of
  comparison now goes through TIMESTAMPTZ, and the connection is pinned to UTC.
  Against an attached Postgres the plain cast is kept: the column there already
  carries its own zone, and a richer expression is rewritten when DuckDB pushes the
  view down, which Postgres then refuses.
- **`fetched_at` from the REST connector landed as TIMESTAMPTZ**, so off UTC every
  landed row was hidden from a replay for the length of the offset — right on a UTC
  server, nine hours wrong in Seoul. It is naive UTC now.

A step is arbitrary Python, so it can still read a source file off disk itself and
reach data the views hide. Nothing in-process can prevent that; it is documented as
the boundary rather than papered over.

### Numbers that looked right and were not

- **A holding with no price earned zero and was still counted as held.** The price
  frame is a pivot, so a delisted name stayed in the held set as a column of nulls:
  a quarter of a book became silent cash while the report said it held four names,
  with no note. Prices are intersected on non-null values now.
- **A loop between two steps passed `qanat check`** and multiplied feature values
  ten-fold on every run, every step reporting `ok`. `validate()` detects it.
- **A failed step no longer leaves its consumers running.** They recomputed from
  yesterday, reported `ok`, and stamped themselves up to date.
- **A `${var}` with no option behind it** stayed in the SQL as a literal that matched
  nothing: 0 rows, status `ok`. It is an error at check time.
- **Two steps could write one weights table**, and the book counted one portfolio as
  two alphas with identical net. One table, one producer.
- **`decay` rescaled the book, not just its turnover** — a long/short book that flips
  came out at a third of the size the alpha asked for.
- **The digest ignored the data**, so `compare` said "any difference here is the
  engine" when the numbers in a source file had changed. It now covers row counts and
  the newest row per landed table.
- Weights that do not sum to 1, duplicate symbols, and half-failed runs now reach the
  report and the strategy book instead of only the event log.

### Landing data from the web

Tested against live public APIs — the ECB, Nager.Date, Open-Meteo, USGS, Coinbase,
the World Bank and a CSV on GitHub.

- **`005930` no longer becomes `5930`.** The csv connector ignored `options`
  entirely; it now takes `dtype`, `sep`, `encoding` and the rest, and rejects an
  option it does not know instead of silently dropping it.
- **An epoch clock works.** Epoch seconds, epoch milliseconds and a plain `year`
  column are read by magnitude rather than raising `Unimplemented type for cast`.
- **A reordered feed no longer writes into the wrong columns** — the insert matches
  by name, and a changed column set is an error naming what appeared and what went.
- **A column that is all-null in the first response lands as text**, so the day the
  field carries data the feed does not stop.
- **A float no longer rounds into a column typed from whole numbers** — the column
  widens, and says so.
- **A null in a key no longer defeats dedup** for ever.
- **One bad symbol no longer loses the whole batch**, and the ones that failed are
  named in the log.
- **A single-object body lands**, and `records:` takes an array index for a
  `[metadata, rows]` body.
- **An unset `${VAR}` names itself** instead of becoming an empty string.
- `mode: replace` clears the table when the feed answers with nothing.

### Crashes, concurrency and limits

- **A replay that never finished is noticed and repaired.** It leaves a marker; the
  store clears the stranded state on open, and `qanat run` / `qanat serve` rebuild
  the tables it left truncated.
- **One replay at a time, whoever asks.** The lock lives in `run_backtest`, so the
  scheduler's live pass and a console run can no longer overlap and give each other
  the wrong answer.
- **`qanat.yaml` is written atomically**, under one lock, keeping a `.bak`. Two in
  five concurrent reads used to get a torn file.
- **A rejected edit no longer poisons the console.** Edits are validated on a copy,
  so one bad form field no longer takes the editor down until restart.
- **`sys.exit()` or Ctrl-C in a step** no longer leaves the run row saying `running`
  for ever.
- **A replay is bounded** — `2020..2021` every `1s` is 31.6M passes, and it says so
  instead of building the list.
- **Retention has a one-hour floor** and warns when it is pointed at a raw stage.

### Input that should not be an instruction

- **A table name is validated.** It is interpolated into DDL, and a name carrying a
  quote was a SQL statement that `qanat check` called clean.
- **A step's `script:` must be inside the project**, and the stub is written only
  after the edit is accepted — a rejected request used to leave a file on disk.
- **A negative commission is refused** at the model, at the API and in the form. It
  had produced `+1938%` in the strategy book with nothing marking it.

### The console

- **The pipeline graph can be used from a keyboard.** It is a canvas, so clicking a
  table was mouse-only; there is now a focusable control per table beside it, and the
  page went from 15 tab stops to 51.
- **A visible focus ring**, and `prefers-reduced-motion` is honoured.
- **A hung server is noticed** — every fetch has a timeout, so the console no longer
  reads "connected" while showing stale numbers.
- **The "server is down" banner cannot be hidden** by folding the graph, and a modal
  whose only content is a warning no longer opens blank.
- **Live progress survives a failed request.** Both early returns skipped the only
  reschedule, so one 500 stopped it for the session.
- **Errors are readable and survive the repaint** — `{"detail": …}` is unwrapped, and
  messages go to one area outside the polled panels.
- **Escape closes the form**, not the panel behind it.
- **Delete asks first**, and every form field has a label.
- The backtest-list error handler no longer writes to an element that was removed.

## 0.1.1 — 2026-09-08

Two console fixes, both found by using it.

**The backtest run form could not be scrolled.** `#editor-body` carries the
flex/overflow rules that let the alpha editor scroll; `#runner-body` never got
the matching rule, so the form kept its full content height whatever the window.
The wheel did nothing and `run it` sat below the fold, out of reach on any
display under about 1030px.

**An alpha could be pointed at a table that holds no prices.** Every script on
the shelf reads one table with a symbol, a date and a price, but the console
offered every table in the project and `save_alpha` checked only that the table
existed. Wiring one to something like a market-wide regime series saved cleanly,
passed `check`, then died once per as-of date mid-replay on a bare
`KeyError: 'date'` naming neither the table nor the column. The save now refuses
it and says which column is missing and what the table actually holds.

## 0.1.0 — 2026-09-05

First packaged release. It was published to PyPI under the former distribution name.

### Provenance note

The git history of this repository was rewritten and republished after 0.1.0
was uploaded to PyPI. Two consequences, neither of which affects the published
package:

1. **The attested commit no longer exists.** PyPI's build attestation for 0.1.0
   names commit `f878c9f8f018bfc99e96a02544cb8699f7f8e056`, which was destroyed
   by the rewrite. An automated provenance check against that hash will not
   resolve. The attestation itself is signed and immutable, so it cannot be
   corrected.

2. **The published artifacts were never rebuilt or replaced.** What is on PyPI
   is exactly what was uploaded on 2026-09-05.

The source tree at `v0.1.0` matches the original source distribution.

Original file digests for 0.1.0:

| Artifact | SHA-256 |
| --- | --- |
| Source distribution | `42cbcb9939f5f0486fb665c918a73700ae4b41956119ffabaeff41f9081e2325` |
| Wheel | `da87e5baff12423a13445d9b8b76150e9c0ccceca2a57cf6db3cbe44196c0dfa` |
