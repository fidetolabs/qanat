<p align="center">
  <img src="assets/hero.jpg" alt="A qanat cut open: shaft mouths and fields on the surface, the tunnel running beneath them, and a man walking it" width="560">
</p>

<h1 align="center">Qanat</h1>

<p align="center">
  <i>Metrics from SEC filings, and every number names the filing it came from.</i>
</p>

<p align="center">
  <a href="https://github.com/fidetolabs/qanat/blob/main/LICENSE"><img alt="License" src="https://img.shields.io/badge/license-MIT-a2e65d?style=flat-square"></a>
  <a href="https://github.com/fidetolabs/qanat/blob/main/pyproject.toml"><img alt="Python" src="https://img.shields.io/badge/python-3.10%2B-a2e65d?style=flat-square"></a>
  <a href="#limits"><img alt="Status" src="https://img.shields.io/badge/status-beta-e8c069?style=flat-square"></a>
  <a href="https://discord.gg/JUmwATScS8"><img alt="Discord members" src="https://img.shields.io/badge/dynamic/json?logo=discord&logoColor=white&label=Discord&query=%24.approximate_member_count&url=https%3A%2F%2Fdiscord.com%2Fapi%2Fv10%2Finvites%2FJUmwATScS8%3Fwith_counts%3Dtrue&color=5865F2&style=flat-square"></a>
</p>

## What it is

Qanat is an **MCP server**. It pulls company filings from SEC EDGAR, computes the
metrics *you* define, and hands them to your agent — with the receipt attached.

Three things make it different from a spreadsheet of numbers:

- **Every value names its filing.** Not a footnote: the row itself carries the
  document id and the day that document became public. A value that cannot name
  its filing is refused rather than returned.
- **It answers as of a past date.** A company reports weeks or months after the
  period it covers, so ask about March 2022 and you get what was public in March
  2022 — never what we know now.
- **A restatement does not overwrite history.** When two filings say different
  things about the same year, both rows stand, and the tool tells you which
  dates they disagree about.

**You write the logic; Qanat runs the calculator.** The formula, the threshold
and the list of companies are yours. It reports what came out and never says
what to do about it.

## Install

Install directly from GitHub using [uv](https://docs.astral.sh/uv/getting-started/installation/).
The tag pins the version the MCP client will run.

```bash
uv tool install "git+https://github.com/fidetolabs/qanat.git@v0.13.1"
qanat init my-research && cd my-research
claude mcp add qanat -- qanat mcp --scope research
```

The project starts empty. Before fetching filings, give your agent a name and
an email for SEC EDGAR. The agent records the contact with
`set_sec_contact`. Then ask it to find and ingest filings.

Any MCP client works: the command is `qanat mcp`, run with the project folder as
its working directory.

## Using it

Talk to your agent. There is no interface to open and no URL to visit.

> *"What's in this project, and where did it come from?"*
>
> *"Pull Apple and Microsoft's last five annual reports."*
>
> *"Define net margin, then show me who passed it in 2022 — and what they did next."*
>
> *"Where does Apple's 2025 EPS actually come from?"*

That last question returns the chain, not just the figure:

```
7.46  ·  document 0000320193-25-000079  ·  10-K filed 2025-10-31  ·  FY ending 2025-09-27
        net income 112,010,000,000  ·  basic EPS 7.49  (the filing's own tagged facts)
```

Ask the same thing as of 2025-10-15 and you get **6.08** from the 2024 10-K,
because on that day the newer filing did not exist yet.

### Scopes

`--scope` decides how much the agent can do. Four levels, each including the one
before — pick the smallest that does the job:

- **`data`** — read what is already in the project
- **`research`** — adds finding filings and screening
- **`full`** — adds ingesting and running the pipeline *(default)*
- **`authoring`** — adds defining metrics and rewiring the pipeline

`authoring` sits above the default so an agent screening filings cannot rewire
the pipeline by accident.

## Limits

**It is beta.** It works for my own use and few other people have run it. If
something breaks, open an [issue](https://github.com/fidetolabs/qanat/issues) or
say so on [Discord](https://discord.gg/JUmwATScS8).

**It cannot place an order,** and no agent it serves ever will.

**Nothing is added up.** No average across years, no equity curve — that needs a
decision about how much of each company to hold, and that decision is yours.

**The dates protect a transform, not you.** A transform cannot see past its date;
you and your agent can, while you are deciding what to try.

**Two sources:** SEC EDGAR for filings, Yahoo Finance for prices. Only 10-K and
10-Q are parsed; other forms are found and labelled, not read.

**For general pipelines, use something else.** Airflow, Dagster and Prefect run
any DAG across many machines. Qanat runs one shape.

**Not investment advice.** What you do with the number is your decision and your
risk.

## Docs

[dataflow.md](https://github.com/fidetolabs/qanat/blob/main/docs/dataflow.md) —
a filing becomes a number, end to end ·
[agents.md](https://github.com/fidetolabs/qanat/blob/main/docs/agents.md) — the
tool surface ·
[flows.md](https://github.com/fidetolabs/qanat/blob/main/docs/flows.md) — why
each tool exists ·
[contract.md](https://github.com/fidetolabs/qanat/blob/main/docs/contract.md) —
the pipeline rules ·
[words.md](https://github.com/fidetolabs/qanat/blob/main/docs/words.md) — the
vocabulary ·
[examples/sec-10k](https://github.com/fidetolabs/qanat/tree/main/examples/sec-10k)
— a corpus of real filings to try it on

Release notes are in
[CHANGELOG.md](https://github.com/fidetolabs/qanat/blob/main/CHANGELOG.md).
Pull requests welcome —
[CONTRIBUTING.md](https://github.com/fidetolabs/qanat/blob/main/CONTRIBUTING.md).
Licensed under the [MIT License](LICENSE).

## Star History

<a href="https://www.star-history.com/?repos=fidetolabs%2Fqanat&type=date&legend=top-left">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=fidetolabs/qanat&type=date&theme=dark&legend=top-left" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/chart?repos=fidetolabs/qanat&type=date&legend=top-left" />
   <img alt="Star History Chart" src="https://api.star-history.com/chart?repos=fidetolabs/qanat&type=date&legend=top-left" />
 </picture>
</a>
