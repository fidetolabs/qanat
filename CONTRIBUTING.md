# Contributing to Qanat

Qanat is MIT-licensed and open to pull requests. This guide covers local setup and where to
change things.

**The rules a change must not break are in [CLAUDE.md](CLAUDE.md)**, each one naming the test that
holds it. Read that before changing behaviour; read this for where things live.

## Local development

```bash
git clone https://github.com/fidetolabs/qanat.git && cd qanat
uv sync --extra dev

qanat init demo && cd demo
uv run qanat check                      # hold it against the stage contract
uv run qanat mcp                        # serve it to an agent over stdio
uv run qanat schedule --run-now         # the clock, serving nothing
uv run qanat serve --mcp --schedule     # both, at http://127.0.0.1:8421/mcp
uv run qanat serve --mcp --scope authoring   # the tool endpoint, able to author
```

`--app` is not a flag: that second door and the JSON endpoints under it are
gone, and `/mcp` is the only thing `qanat serve` answers on. Everything it held
is a tool — `read_metric_timeline`, `trace_metric_value`, `list_filing_progress`,
`list_pending_work`, `preview_filing_removal` and `remove_filing`.

There is no `qanat run`: running the graph is the `run_project` tool, which is
what an agent calls. `qanat schedule --run-now` fires every definition once at
startup, which is
the equivalent from a shell.

Or with pip: `pip install -e ".[dev]"`.

Run tests:

```bash
uv run pytest                        # about nine seconds
uv run ruff check src tests audit
```

Across cores it is about three seconds:

```bash
uv run pytest -q -n auto
```

CI passes `--dist loadgroup` as well, and keeps it on purpose. Nothing needs it today — no test
file has carried an `xdist_group` mark since the Postgres store went — but a file that shares one
resource has to stay on one worker, and the flag costs nothing while no file does.

The batteries under `audit/` are opt-in — slower, and one of them calls a live public API:

```bash
uv run pytest audit/batteries -m audit
```

### Testing against both stores

A table is either a directory of parquet files or a single DuckDB file, and the suite runs against
either one. The default is the DuckDB file. Run the whole thing against parquet with:

```bash
QANAT_TEST_STORE=parquet uv run pytest -q -n auto
```

**The point is equivalence**: the same tests, the same assertions, a different storage kind
underneath. The same count passes both ways. Worth doing for anything touching `store.py` or
`reading.py`.

## Architecture

**[docs/flows.md](docs/flows.md) says why each tool exists** — every one traced to something a caller does, with the candidates that did not ship and the flow each was missing. Read it before adding a tool.

**[docs/dataflow.md](docs/dataflow.md) walks the whole path first** — EDGAR to a tool call, six
stations, with every count read out of `examples/sec-10k` rather than estimated. Read it before the
table below if you want to know why the pieces are arranged this way rather than only where they are.

| Layer | Path | Role |
| --- | --- | --- |
| Project file | `qanat.yaml` | Stages, the clock, the corpus, retention, store URL. **Nothing writes it** |
| Job file | `jobs.yaml` | What a tool writes: definitions, cadences, formulas. A metric is a transform definition, so **there is no `metrics.yaml`** -- one written before 0.12.0 is read on load and refused on write |
| Filters file | `filters.yaml` | The operator's saved filters. Tool-written; **not a definition**, it runs nothing |
| Universes | `universes/<id>.csv` | A named list of symbols from `define_universe`. A file, because nothing in the project refers to one by name |
| Contract | `src/qanat/project.py` | Validates the stage rules |
| Runner | `src/qanat/runner.py` | Opens a job, records each execution, runs the definition |
| Scheduler | `src/qanat/scheduler.py` | Cron + retention cleanup |
| Store | `src/qanat/store.py` | DuckDB engine over a directory of parquet files, or one DuckDB file |
| Reading | `src/qanat/reading.py` | The reading tools. Every one of them filters in SQL |
| Filings — XBRL | `src/qanat/xbrl.py` | Inline XBRL: contexts, units, scale, signs |
| Filings — sections | `src/qanat/sections.py` | Section boundaries, and the span each one records |
| Screen | `src/qanat/screen.py` | Which companies passed, on a date or over a window. `screen_companies` takes a saved filter or clauses |
| Filters | `src/qanat/filters.py` | The operator's saved filters: list, save, remove, and their clauses |
| Catalog | `src/qanat/catalog.py` | What a project holds: tables, definitions and their freshness, a filing's progress, a value's trace |
| MCP (stdio) | `src/qanat/mcp.py` | The tool surface, and the four scopes |
| MCP (HTTP) | `src/qanat/mcp_http.py` | The same tools on `/mcp`, with Host and token checks |
| CLI | `src/qanat/cli.py` | `init`, `check`, `mcp`, `serve`, `schedule`. Nothing else, and **there is no `migrate`** -- a 0.10.x project is refused at load with the keys it got wrong named |
| Filings | `src/qanat/filings.py` | Which filings exist, which parse, and landing the chosen ones |
| Metrics | `src/qanat/metrics.py` | Defining a metric, and refusing a formula that will not run |
| Editor logic | `src/qanat/editor.py` | Mutations, each validated, writing the part files |
| Graph | `src/qanat/graph.py` | The read model, and the terminal drawing of it |
| Connectors | `src/qanat/connectors/` | Plugin surface: one `fetch()` per connector |

## Adding a connector

1. Implement `fetch(job, root) -> DataFrame` in `src/qanat/connectors/your_connector.py`
2. Register it in `src/qanat/connectors/__init__.py`
3. Add the name to `Connector` in `src/qanat/models.py`
4. Document options in README and add a test if feasible

## Pull requests

- Keep diffs focused — one feature or fix per PR when possible
- Run `uv run pytest` and `uv run ruff check src tests audit` before opening
- Update README if you add user-visible behavior
- The stage contract in `docs/contract.md` is intentional — changes need discussion

## Community

- [Discord](https://discord.gg/JUmwATScS8) for questions
- GitHub Issues for bugs and feature requests
