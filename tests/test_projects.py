"""Projects in one home folder, over the one door there is (T-16).

The tools call `projects.py` and nothing else for any of it, so a project made
by a tool is the project the home folder has; an MCP session works in the one
project it selected; and nobody deletes a project somebody is working in.

**This was written against two doors.** The pages had their own half of every
answer here, and it is gone -- what is left asks the tools, or asks the library
directly where the behaviour has no tool behind it.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from qanat.mcp_http import create_app
from qanat.projects import (
    SERVER,
    ProjectsError,
    Workspace,
    contact_refusal,
    project_env,
    save_user_agent,
)

pytestmark = pytest.mark.xdist_group("projects")

HOST = {"host": "127.0.0.1"}


def client(home: Path, scope: str = "authoring", start_in: str | None = None) -> TestClient:
    ws = Workspace(home, doors=("mcp",))
    app = create_app(None, scope, doors=("mcp",), workspace=ws, start_in=start_in)
    return TestClient(app, base_url="http://127.0.0.1", headers=HOST)


def stamp(root: Path, when: str) -> None:
    """Set when a project was last used, exactly -- `projects.stamp` only moves it on."""
    (root / ".qanat" / "state.yaml").write_text(
        f"created_at: '2026-01-01T00:00:00Z'\nlast_updated: '{when}'\n")


def close(c: TestClient) -> None:
    c.app.state.qanat_workspace.close_all()


def session(c: TestClient) -> str:
    r = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize",
                             "params": {"protocolVersion": "2024-11-05"}})
    return r.headers["mcp-session-id"]


def call(c: TestClient, sid: str, tool: str, **args) -> tuple[bool, object]:
    r = c.post("/mcp", headers={"mcp-session-id": sid},
               json={"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                     "params": {"name": tool, "arguments": args}}).json()["result"]
    text = r["content"][0]["text"]
    try:
        return r["isError"], json.loads(text)
    except json.JSONDecodeError:
        return r["isError"], text


# ---- starting with nothing ------------------------------------------------------
def test_a_server_over_an_empty_home_says_it_holds_nothing(tmp_path: Path):
    """`/health` is the server answering for itself, not a door: it holds no
    project of its own until it is started inside one."""
    c = client(tmp_path / "home")
    try:
        h = c.get("/health").json()
        assert h["project"] is None and h["home"] == str(tmp_path / "home")
        err, said = call(c, session(c), "list_tables")
        assert err and "whether to create a new one" in said
    finally:
        close(c)


# ---- one service, one door --------------------------------------------------------
def test_a_project_made_by_a_tool_is_the_one_the_home_holds(tmp_path: Path):
    c = client(tmp_path / "home")
    try:
        sid = session(c)
        err, out = call(c, sid, "create_project", name="from-tool")
        assert not err, out
        err, listed = call(c, sid, "list_projects")
        assert {p["name"] for p in listed["projects"]} == {"from-tool"}
        held = c.app.state.qanat_workspace.names()
        assert held == ["from-tool"], "the tool's answer and the folder disagree"
    finally:
        close(c)


def test_the_order_is_last_updated_and_opening_or_closing_never_moves_it(tmp_path: Path):
    """It reordered on every open and close, which made the list impossible to scan."""
    home = tmp_path / "home"
    ws = Workspace(home)
    for n in ("a", "b", "c"):
        ws.create(n)
    stamp(home / "a", "2026-01-01T00:00:00Z")
    stamp(home / "b", "2026-02-01T00:00:00Z")
    stamp(home / "c", "2026-03-01T00:00:00Z")
    c = client(home)
    try:
        sid = session(c)

        def order() -> list[str]:
            _, listed = call(c, sid, "list_projects")
            return [p["name"] for p in listed["projects"]]
        assert order() == ["c", "b", "a"]
        call(c, sid, "select_project", name="a")
        call(c, sid, "close_project")
        call(c, sid, "select_project", name="b")
        call(c, sid, "close_project")
        assert order() == ["c", "b", "a"]
        # a change does move it: a contact saved on `a`, through the tool
        call(c, sid, "select_project", name="a")
        err, out = call(c, sid, "set_sec_contact", contact="A a@example.com")
        assert not err, out
        call(c, sid, "close_project")
        assert order()[0] == "a"
    finally:
        close(c)


def test_every_project_carries_when_it_was_created(tmp_path: Path):
    home = tmp_path / "home"
    ws = Workspace(home)
    made = ws.create("new")
    assert made["created_at"] and made["last_updated"] is None   # nothing done in it yet
    # an older project with no stamp still answers, from its file
    (home / "new" / ".qanat" / "state.yaml").write_text("last_used: '2026-05-01T00:00:00Z'\n")
    got = ws.describe("new")
    assert got["created_at"] and got["last_updated"] == "2026-05-01T00:00:00Z"


# ---- a session works in one project -------------------------------------------------
def test_before_a_project_is_selected_a_project_tool_refuses_and_names_them(tmp_path: Path):
    home = tmp_path / "home"
    Workspace(home).create("semis")
    c = client(home)
    try:
        sid = session(c)
        err, said = call(c, sid, "list_tables")
        assert err and "Ask the user which project" in said and "semis" in said
    finally:
        close(c)


def test_two_sessions_work_in_two_projects(tmp_path: Path):
    home = tmp_path / "home"
    ws = Workspace(home)
    ws.create("one")
    ws.create("two")
    c = client(home)
    try:
        a, b = session(c), session(c)
        call(c, a, "select_project", name="one")
        call(c, b, "select_project", name="two")
        _, ta = call(c, a, "list_tables")
        _, tb = call(c, b, "list_tables")
        assert ta["project"] == "one" and tb["project"] == "two"
        # switching mid-session: close first, as in the app
        err, said = call(c, a, "select_project", name="two")
        assert err and "Close 'one' first" in said
        _, still = call(c, a, "list_tables")
        assert still["project"] == "one"
        err, out = call(c, a, "close_project")
        assert not err and out["closed"] == "one"
        call(c, a, "select_project", name="two")
        _, again = call(c, a, "list_tables")
        assert again["project"] == "two"
    finally:
        close(c)


def test_started_inside_a_project_a_session_begins_there(tmp_path: Path):
    home = tmp_path / "home"
    Workspace(home).create("here")
    c = client(home, start_in="here")
    try:
        _, out = call(c, session(c), "list_tables")
        assert out["project"] == "here"
    finally:
        close(c)


# ---- delete -------------------------------------------------------------------------
def test_delete_without_confirm_deletes_nothing_and_says_what_would_go(tmp_path: Path):
    home = tmp_path / "home"
    Workspace(home).create("old")
    c = client(home)
    try:
        err, out = call(c, session(c), "delete_project", name="old")
        assert not err and out["deleted"] is False
        assert out["would_delete"]["files"] > 0
        assert (home / "old" / "qanat.yaml").is_file()
    finally:
        close(c)


def test_delete_with_confirm_removes_the_folder(tmp_path: Path):
    home = tmp_path / "home"
    Workspace(home).create("old")
    c = client(home)
    try:
        err, out = call(c, session(c), "delete_project", name="old", confirm=True)
        assert not err and out["deleted"] is True
        assert not (home / "old").exists()
    finally:
        close(c)


def test_delete_refuses_the_sessions_own_project(tmp_path: Path):
    home = tmp_path / "home"
    ws = Workspace(home)
    ws.create("mine")
    ws.create("other")
    c = client(home)
    try:
        sid = session(c)
        call(c, sid, "select_project", name="mine")
        err, said = call(c, sid, "delete_project", name="mine", confirm=True)
        assert err and "the one this session is working in" in said
        assert (home / "mine").is_dir()
    finally:
        close(c)


def test_delete_refuses_a_project_another_holder_is_working_in(tmp_path: Path):
    """The server itself is a holder -- it keeps the project it was started
    inside open and locked -- and it used to be named *the app*."""
    home = tmp_path / "home"
    ws = Workspace(home)
    ws.create("busy")
    ws.create("free")
    c = client(home, start_in="busy")
    try:
        assert c.app.state.qanat_workspace.selected(SERVER) == "busy"
        sid = session(c)                                 # starts in 'busy' too
        call(c, sid, "close_project")
        call(c, sid, "select_project", name="free")      # not the one being deleted
        err, said = call(c, sid, "delete_project", name="busy", confirm=True)
        assert err and "in use by this server" in said
        assert (home / "busy").is_dir()
    finally:
        close(c)


def test_delete_refuses_a_project_with_a_job_running(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    ws = Workspace(home)
    ws.create("working")
    c = client(home)
    try:
        sid = session(c)
        call(c, sid, "select_project", name="working")
        monkeypatch.setattr(Workspace, "_running",
                            staticmethod(lambda o: [{"job": "filings", "kind": "ingestion",
                                                     "since": "now"}]))
        _, listed = call(c, sid, "list_projects")
        row = next(p for p in listed["projects"] if p["name"] == "working")
        assert row["status"] == "running" and row["running"][0]["job"] == "filings"
        ws2 = c.app.state.qanat_workspace
        ws2.release(sid)
        with pytest.raises(ProjectsError, match="has a job running"):
            ws2.delete("working", "someone-else", confirm=True)
    finally:
        close(c)


def test_delete_refuses_a_project_another_program_holds(tmp_path: Path):
    home = tmp_path / "home"
    ws = Workspace(home)
    ws.create("held")
    # The parent process is alive, so a note naming it reads as a live holder.
    (home / "held" / "data").mkdir(exist_ok=True)
    (home / "held" / "data" / ".qanat-lock").write_text(json.dumps(
        {"pid": os.getppid(), "serving": "http://127.0.0.1:9999", "doors": ["mcp"]}))
    c = client(home)
    try:
        sid = session(c)
        _, listed = call(c, sid, "list_projects")
        row = next(p for p in listed["projects"] if p["name"] == "held")
        assert row["status"] == "in use" and row["held_by"]["serving"].endswith(":9999")
        err, said = call(c, sid, "delete_project", name="held", confirm=True)
        assert err and "held by another program" in said
    finally:
        close(c)


def test_a_closed_session_stops_holding_its_project(tmp_path: Path):
    home = tmp_path / "home"
    ws = Workspace(home)
    ws.create("gone")
    ws.create("stay")
    c = client(home)
    try:
        sid = session(c)
        call(c, sid, "select_project", name="gone")
        c.request("DELETE", "/mcp", headers={"mcp-session-id": sid})
        err, out = call(c, session(c), "delete_project", name="gone", confirm=True)
        assert not err and out["deleted"] is True
    finally:
        close(c)


# ---- the scopes -----------------------------------------------------------------------
def test_each_project_tool_sits_at_its_scope(tmp_path: Path):
    from qanat import mcp

    at = {t["name"]: t["scope"] for t in mcp.TOOLS if t.get("home")}
    assert at == {"list_projects": "data", "select_project": "data", "close_project": "data",
                  "create_project": "full", "delete_project": "authoring"}
    offered = {t["name"] for t in mcp.tools_for("research")}
    assert "create_project" not in offered and "delete_project" not in offered
    assert "list_projects" in offered


def test_stdio_offers_no_project_tools_and_says_why(tmp_path: Path):
    from conftest import write_demo_project

    from qanat import mcp

    src = Path(mcp.__file__).read_text()
    assert 'tools = [t for t in offered if not t.get("home")]' in src
    write_demo_project(tmp_path, "demo")
    s = mcp.Session(str(tmp_path))
    try:
        stdio = [t for t in mcp.tools_for("authoring") if not t.get("home")]
        out = mcp._dispatch(s, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                "params": {"name": "list_projects", "arguments": {}}}, stdio)
        said = out["result"]["content"][0]["text"]
        assert "over stdio the folder" in said and "--scope" not in said
    finally:
        s.close()


# ---- the SEC contact and the theme ---------------------------------------------------
def test_a_projects_contact_is_what_the_sec_connector_sends(tmp_path: Path, monkeypatch):
    from qanat.connectors.sec import user_agent
    from qanat.models import IngestionJobDefinition

    home = tmp_path / "home"
    ws = Workspace(home)
    ws.create("a")
    ws.create("b")
    monkeypatch.setenv("SEC_USER_AGENT", "Shell shell@example.com")
    save_user_agent(home / "a", "Alpha alpha@example.com")
    job = IngestionJobDefinition(id="filings", to=["raw.documents"], connector="sec",
                                 options={"user_agent": "${SEC_USER_AGENT}"})
    assert user_agent(job, home / "a") == "Alpha alpha@example.com"
    assert user_agent(job, home / "b") == "Shell shell@example.com"
    literal = IngestionJobDefinition(id="filings", to=["raw.documents"], connector="sec",
                                     options={"user_agent": "Lit lit@example.com"})
    assert user_agent(literal, home / "a") == "Lit lit@example.com"
    assert project_env(home / "b") == {}


def test_a_contact_without_an_email_is_refused(tmp_path: Path):
    home = tmp_path / "home"
    Workspace(home).create("a")
    with pytest.raises(ProjectsError, match="no email"):
        save_user_agent(home / "a", "just a name")


def test_the_projects_own_contact_wins_and_the_shell_is_the_fallback(tmp_path: Path, monkeypatch):
    """**A4, said once so the next reader does not have to work it out.**

    Three places can name a contact and this is the order, unchanged by the tool:

      1. the definition's own literal `options.user_agent` in `jobs.yaml`
      2. the project's `.qanat/settings.yaml`, which `set_sec_contact` writes
      3. `SEC_USER_AGENT` in the shell

    **The project wins over the environment, including through `${SEC_USER_AGENT}`**
    -- the scaffold writes that spelling into `jobs.yaml`, and `project_env`
    answers it before the shell does, because the point of a per-project contact
    is that two projects can send two. The shell is the fallback for a project
    with none, which is what a freshly scaffolded project is.
    """
    from qanat.connectors.sec import user_agent
    from qanat.models import IngestionJobDefinition

    home = tmp_path / "home"
    ws = Workspace(home)
    ws.create("mine")
    ws.create("bare")
    monkeypatch.setenv("SEC_USER_AGENT", "Shell shell@example.com")
    save_user_agent(home / "mine", "Example Research dev@example.com")

    scaffolded = IngestionJobDefinition(id="filings", to=["raw.documents"], connector="sec",
                                        options={"user_agent": "${SEC_USER_AGENT}"})
    assert user_agent(scaffolded, home / "mine") == "Example Research dev@example.com", \
        "the project's own contact wins over the shell's"
    assert user_agent(scaffolded, home / "bare") == "Shell shell@example.com", \
        "and the shell is what a project with none falls back to"

    no_option = IngestionJobDefinition(id="filings", to=["raw.documents"], connector="sec",
                                       options={})
    assert user_agent(no_option, home / "mine") == "Example Research dev@example.com"
    assert user_agent(no_option, home / "bare") == "Shell shell@example.com"

    literal = IngestionJobDefinition(id="filings", to=["raw.documents"], connector="sec",
                                     options={"user_agent": "Lit lit@example.com"})
    assert user_agent(literal, home / "mine") == "Lit lit@example.com", \
        "a literal in the definition is above both"


def test_a_contact_that_cannot_work_is_refused_when_it_is_set(tmp_path: Path):
    """**The refusal costs one call; the request costs the address.** EDGAR
    answers a placeholder the same way it answers nobody, and it is the IP that
    pays. Each refusal shows what a usable contact looks like, because an agent
    that is only told 'no' sends the next guess."""
    home = tmp_path / "home"
    Workspace(home).create("a")
    root = home / "a"
    for bad, says in (("", "no contact there to set"),
                      ("Example Research", "carries no email address"),
                      ("your name you@example.com", "is a placeholder")):
        with pytest.raises(ProjectsError, match=says) as raised:
            save_user_agent(root, bad)
        assert "jane@example.com" in str(raised.value), f"{bad!r}: no usable contact shown"
    assert not (root / ".qanat" / "settings.yaml").exists(), "a refused contact wrote nothing"


def test_a_tool_sets_the_contact_and_writes_only_its_own_small_file(tmp_path: Path):
    """**What the old test's name was actually holding.**

    `test_setting_a_contact_never_touches_the_project_files` passed because
    nothing called the function at all, and read as *nothing on disk is touched*
    it is wrong the moment a tool exists -- a contact has to land where a hand
    edit would go, or the author cannot correct it. What it was holding is the
    sentence in `save_user_agent`: the **tool-owned** files are not rewritten,
    because a save through them re-dumps every one and has dropped a field
    before, and the store is not opened at all -- a contact is configuration,
    not a fact. That is kept here, said about the tool that now does it. The
    caller assertion is turned round: there is exactly one caller, and naming it
    is what keeps this test honest -- `save_user_agent(` does not contain
    `set_user_agent(`, so the old assertion would have gone on passing while the
    note above it had become false.
    """
    from qanat import mcp

    home = tmp_path / "home"
    Workspace(home).create("a")
    root = home / "a"
    before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}

    session = mcp.Session(str(root))
    try:
        out = mcp._dispatch(
            session, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                      "params": {"name": "set_sec_contact",
                                 "arguments": {"contact": "Example Research dev@example.com"}}},
            mcp.tools_for("full"))
        said = json.loads(out["result"]["content"][0]["text"])
    finally:
        session.close()

    settings_file = root / ".qanat" / "settings.yaml"
    assert said["sec_contact"] == "Example Research dev@example.com"
    # It reports the path it wrote, and that path is plain text somebody can read.
    assert said["wrote"] == str(settings_file)
    assert settings_file.read_text() == "user_agent: Example Research dev@example.com\n"

    after = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
    assert set(after) - set(before) == {Path(".qanat") / "settings.yaml"}, \
        "the contact lands in one small file and opens no store"
    moved = {p for p in before if before[p] != after[p]}
    assert moved == {Path(".qanat") / "state.yaml"}, "only the stamp moved"
    assert before[Path("qanat.yaml")] == after[Path("qanat.yaml")]
    assert before[Path("jobs.yaml")] == after[Path("jobs.yaml")]

    src = (Path(__file__).parent.parent / "src" / "qanat").rglob("*.py")
    callers = sorted(p.name for p in src
                     if p.name != "projects.py" and "save_user_agent(" in p.read_text())
    assert callers == ["mcp.py"], f"{callers} write a contact now -- one tool does"


def test_setting_a_contact_is_a_write_and_a_reader_cannot_make_it(tmp_path: Path):
    """**Who Qanat claims to be is not a reader's to change.** A server handed
    out at `data` or `research` reads this corpus; it does not get to put a
    different name on the requests the next pass sends."""
    from qanat import mcp

    entry = next(t for t in mcp.TOOLS if t["name"] == "set_sec_contact")
    assert entry["scope"] == "full" and entry["writes"]
    assert not entry["home"], "over stdio there is no home folder and one project"
    for low in ("data", "research"):
        assert "set_sec_contact" not in {t["name"] for t in mcp.tools_for(low)}
    assert "set_sec_contact" in {t["name"] for t in mcp.tools_for("full")}

    home = tmp_path / "home"
    Workspace(home).create("a")
    root = home / "a"
    session = mcp.Session(str(root))
    try:
        out = mcp._dispatch(
            session, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                      "params": {"name": "set_sec_contact",
                                 "arguments": {"contact": "Example Research dev@example.com"}}},
            mcp.tools_for("research"))
    finally:
        session.close()
    told = out["result"]["content"][0]["text"]
    assert out["result"]["isError"] and "'full'" in told
    assert not (root / ".qanat" / "settings.yaml").exists(), "and it wrote nothing"


def test_a_project_with_no_contact_says_so_before_the_request_fails(tmp_path: Path, monkeypatch):
    """**A3: the absence is met on the way in, at the tools an agent calls first.**

    It used to be met at `check_project` alone, which is a `full` tool -- so an
    agent connected at `data` or `research` never saw it and found out when
    EDGAR refused the first request. The asking rides on every project tool's
    answer now, the read-only ones included, and it reads as a question a person
    can be asked rather than a stack of advice: no environment variable and no
    file path before the question itself.
    """
    from qanat import mcp
    from qanat.projects import ASKING, missing_contact

    home = tmp_path / "home"
    Workspace(home).create("a")
    root = home / "a"

    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    said = missing_contact(root)
    assert said and said.startswith(ASKING), "the asking leads, the fallback follows"
    assert said.startswith("Who is pulling these filings?"), "it reads as a question"
    assert "set_sec_contact" in said, "and it names what records the answer"
    lead = said[:len(ASKING)]
    for fallback in ("SEC_USER_AGENT", ".qanat/settings.yaml"):
        assert fallback not in lead, f"{fallback} is the fallback, and the fallback is not the lead"
        assert fallback in said, f"{fallback} is still said, after the question"

    session = mcp.Session(str(root))
    try:
        # The read-only tools an agent reaches for first, at the narrowest scope
        # there is -- `check_project` is not among them and never was.
        for scope, name, args in (("data", "list_tables", {}),
                                  ("data", "list_metrics", {}),
                                  ("data", "list_pending_work", {}),
                                  ("research", "list_definitions", {}),
                                  ("research", "check_coverage", {}),
                                  ("full", "check_project", {})):
            out = mcp._dispatch(
                session, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": name, "arguments": args}},
                mcp.tools_for(scope))
            body = json.loads(out["result"]["content"][0]["text"])
            assert body.get("sec_contact_needed") == said, \
                f"{name} at --scope {scope} did not ask"
        warned = json.loads(mcp._dispatch(
            session, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                      "params": {"name": "check_project", "arguments": {}}},
            mcp.tools_for("full"))["result"]["content"][0]["text"])["warnings"]
        assert any("set_sec_contact" in w for w in warned)
    finally:
        session.close()


def test_a_project_that_loses_its_contact_asks_again(tmp_path: Path, monkeypatch):
    """**A4: delete the line and the next call asks again, with nothing to clear.**

    Nothing is stored about having asked: the asking is derived from the contact
    being absent, so a hand-edited settings file -- the thing the contact is
    deliberately written in plain text for -- cannot leave a stale flag behind.
    """
    from qanat import mcp

    home = tmp_path / "home"
    Workspace(home).create("a")
    root = home / "a"
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    save_user_agent(root, "Example Research sec@example.com")

    def asked() -> str | None:
        session = mcp.Session(str(root))
        try:
            out = mcp._dispatch(
                session, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": "list_tables", "arguments": {}}},
                mcp.tools_for("data"))
        finally:
            session.close()
        return json.loads(out["result"]["content"][0]["text"]).get("sec_contact_needed")

    assert asked() is None, "a project with a contact is silent"
    settings_file = root / ".qanat" / "settings.yaml"
    assert "user_agent" in settings_file.read_text()
    settings_file.write_text("{}\n")                 # the line, deleted by hand
    assert asked() is not None, "the contact is gone and nothing asked for it again"

    # And the door that reaches EDGAR asks the same question rather than failing
    # on something an agent cannot read.
    from qanat.connectors.sec import user_agent
    from qanat.models import IngestionJobDefinition

    job = IngestionJobDefinition(id="filings", to=["raw.documents"], connector="sec",
                                 options={"companies": ["AAPL"],
                                          "user_agent": "${SEC_USER_AGENT}"})
    with pytest.raises(ValueError, match="Who is pulling these filings"):
        user_agent(job, root)


def test_a_project_with_a_working_contact_never_asks(tmp_path: Path, monkeypatch):
    """**A5: asking does not become nagging.**

    A warning on every call is noise an agent learns to ignore, so a project
    that can reach EDGAR says nothing about contacts at all -- through every
    scope, and whether the contact is the project's own or the shell's.
    """
    from qanat import mcp

    home = tmp_path / "home"
    Workspace(home).create("a")
    root = home / "a"
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    save_user_agent(root, "Example Research sec@example.com")

    session = mcp.Session(str(root))
    try:
        for scope, name in (("data", "list_tables"), ("data", "list_metrics"),
                            ("data", "list_pending_work"),
                            ("research", "list_definitions"),
                            ("research", "check_coverage"), ("full", "check_project")):
            out = mcp._dispatch(
                session, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                          "params": {"name": name, "arguments": {}}},
                mcp.tools_for(scope))
            told = out["result"]["content"][0]["text"]
            assert "sec_contact_needed" not in told, f"{name} nagged a project that is set up"
            assert "set_sec_contact" not in told, f"{name} nagged a project that is set up"
        # The shell's contact is a contact too: a project falling back to it is
        # not asked either.
        (root / ".qanat" / "settings.yaml").write_text("{}\n")
        monkeypatch.setenv("SEC_USER_AGENT", "Example Research sec@example.com")
        out = mcp._dispatch(
            session, {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                      "params": {"name": "list_tables", "arguments": {}}},
            mcp.tools_for("data"))
        assert "sec_contact_needed" not in out["result"]["content"][0]["text"]
    finally:
        session.close()


def test_a_new_project_asks_for_a_contact_in_its_own_output(tmp_path: Path, monkeypatch, capsys):
    """**A3 at the other door: `qanat init` asks before anything needs it.**

    `init` runs before a project exists, so it is the first thing a new user
    meets -- and with `--demo` the ingest that needs a contact is seconds away.
    """
    from types import SimpleNamespace

    from qanat.cli import cmd_init
    from qanat.projects import ASKING

    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    target = tmp_path / "fresh"
    assert cmd_init(SimpleNamespace(directory=str(target), name=None, force=False,
                                   store=None, demo=False)) == 0
    said = capsys.readouterr().out
    assert "asks" in said, "the asking is labelled as one"
    # Wrapped across the terminal, so it is read back the way it is printed.
    assert " ".join(said.split()).count(" ".join(ASKING.split())) == 1

    # And a project that has one is not asked again on the way in.
    save_user_agent(target, "Example Research sec@example.com")
    assert cmd_init(SimpleNamespace(directory=str(target), name=None, force=True,
                                   store=None, demo=False)) == 0
    assert "Who is pulling" not in capsys.readouterr().out


def test_the_refusal_an_agent_meets_names_the_tool_that_fixes_it(tmp_path: Path, monkeypatch):
    """It named the environment variable and a file path, which is advice an
    agent cannot take: it cannot export a variable into its own parent."""
    from qanat.connectors.sec import user_agent
    from qanat.models import IngestionJobDefinition

    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    home = tmp_path / "home"
    Workspace(home).create("a")
    job = IngestionJobDefinition(id="filings", to=["raw.documents"], connector="sec",
                                 options={"companies": ["AAPL"]})
    with pytest.raises(ValueError, match="set_sec_contact") as raised:
        user_agent(job, home / "a")
    assert "settings page" not in str(raised.value), "the page that said this is deleted"


def test_one_function_checks_the_contact_whichever_door_it_came_through(tmp_path: Path,
                                                                       monkeypatch):
    """**A1: both doors call `contact_refusal`, and there is no second copy.**

    `save_user_agent` is where a tool writes a contact; `connectors.sec.user_agent`
    is what builds the header, and it asked only for an `@` -- so the three
    strings the tool refuses were refused at one door and sent at the other.
    Each is now refused in the same words through either, and the connector's
    own copy of the check is gone.
    """
    from qanat.connectors.sec import user_agent
    from qanat.models import IngestionJobDefinition

    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    home = tmp_path / "home"
    Workspace(home).create("a")
    root = home / "a"

    for bad in ("your name you@example.com", "just a name", "   "):
        with pytest.raises(ProjectsError) as at_the_writer:
            save_user_agent(root, bad)
        job = IngestionJobDefinition(id="filings", to=["raw.documents"], connector="sec",
                                     options={"companies": ["AAPL"], "user_agent": bad})
        if bad.strip():                 # an empty option is an absent one: that is T-02's asking
            with pytest.raises(ValueError) as at_the_connector:
                user_agent(job, root)
            assert str(at_the_writer.value) in str(at_the_connector.value), \
                f"{bad!r} is refused in two different sentences"
        assert contact_refusal(bad) == str(at_the_writer.value)

    source = (Path(__file__).resolve().parent.parent
              / "src" / "qanat" / "connectors" / "sec.py").read_text()
    assert '"@" not in ua' not in source, \
        "the connector kept a second check, which is how the two came to disagree"


def test_nothing_tells_a_reader_to_export_a_contact_qanat_refuses(tmp_path: Path):
    """**A2: what the documents hand out is what works.**

    `README.md` told a reader to export `your name you@example.com`, which is
    the exact string `set_sec_contact` refuses, and the scaffolded project's own
    README said it too -- so the person pasting it was the one who found out.
    Every literal `SEC_USER_AGENT=` in the repository's prose and in a freshly
    scaffolded project is held against the one check here, including the one the
    scaffold writes, so a document cannot drift back into offering a placeholder.
    """
    from qanat.scaffold import write_project

    assert contact_refusal("your name you@example.com") is not None, \
        "if this string were accepted the scan below would prove nothing"

    repo = Path(__file__).resolve().parent.parent
    fresh = tmp_path / "fresh"
    write_project(fresh, "fresh")
    looked = [repo / "README.md", *(repo / "docs").glob("*.md"),
              *(repo / "examples").rglob("*.md"), *(repo / "src").rglob("*.py"),
              *fresh.rglob("*")]
    assigned = re.compile(r"""SEC_USER_AGENT=["']([^"'$]+)["']""")

    offered: list[tuple[str, str]] = []
    for p in looked:
        if not p.is_file():
            continue
        offered += [(p.name, value)
                    for value in assigned.findall(p.read_text(errors="ignore"))]
    assert offered, "nothing was scanned, so nothing was shown"
    refused = [(where, value) for where, value in offered
               if contact_refusal(value) is not None]
    assert refused == [], f"these tell a reader to export a contact Qanat refuses: {refused}"


# ---- the command line -----------------------------------------------------------------
def test_the_home_is_always_the_named_one_or_qanat(tmp_path: Path, monkeypatch, capsys):
    """Never the folder that happens to hold a project: Qanat writes into its home."""
    from types import SimpleNamespace

    from qanat.cli import _home_and_start

    home = tmp_path / "home"
    Workspace(home).create("inside")
    elsewhere = tmp_path / "mixed"
    Workspace(elsewhere).create("stray")
    (elsewhere / "notes.txt").write_text("not qanat's")
    monkeypatch.delenv("QANAT_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path / "user"))
    args = SimpleNamespace(home=None, project=None)

    monkeypatch.chdir(tmp_path)
    assert _home_and_start(args) == ((tmp_path / "user" / "qanat").resolve(), None)

    # inside a project outside the home: the home does not move, and it says so
    monkeypatch.chdir(elsewhere / "stray")
    got, start = _home_and_start(args)
    assert got == (tmp_path / "user" / "qanat").resolve() and start is None
    assert "is not in the home folder" in capsys.readouterr().out

    # inside a project in the home: that project opens
    monkeypatch.setenv("QANAT_HOME", str(home))
    monkeypatch.chdir(home / "inside")
    assert _home_and_start(args) == (home.resolve(), "inside")
    assert _home_and_start(SimpleNamespace(home=str(elsewhere), project=None)) == (
        elsewhere.resolve(), None)


# ---- one open at a time ---------------------------------------------------------------
def test_close_lets_the_project_go_and_its_lock_with_it(tmp_path: Path):
    from qanat.project import load
    from qanat.store import Store

    home = tmp_path / "home"
    Workspace(home).create("mine")
    c = client(home)
    try:
        sid = session(c)
        call(c, sid, "select_project", name="mine")
        err, out = call(c, sid, "close_project")
        assert not err and out == {"closed": "mine", "released": True}
        # nobody holds it now: another program takes the writer lock
        project, root = load(home / "mine")
        other = Store(project.store_url(root))
        try:
            other.take_writer_lock(serving="test")
        finally:
            other.close()
        # and the session does not jump back into it, or into anything else
        err, said = call(c, sid, "list_tables")
        assert err and "Ask the user which project" in said
    finally:
        close(c)


def test_close_keeps_the_project_open_for_a_session_still_in_it(tmp_path: Path):
    home = tmp_path / "home"
    Workspace(home).create("shared")
    c = client(home)
    try:
        a, b = session(c), session(c)
        call(c, a, "select_project", name="shared")
        call(c, b, "select_project", name="shared")
        _, out = call(c, a, "close_project")
        assert out == {"closed": "shared", "released": False}
        _, still = call(c, b, "list_tables")
        assert still["project"] == "shared"
    finally:
        close(c)


def test_close_is_refused_while_a_job_runs(tmp_path: Path, monkeypatch):
    home = tmp_path / "home"
    Workspace(home).create("busy")
    c = client(home)
    try:
        sid = session(c)
        call(c, sid, "select_project", name="busy")
        monkeypatch.setattr(Workspace, "_running",
                            staticmethod(lambda o: [{"job": "parse_facts"}]))
        err, said = call(c, sid, "close_project")
        assert err and "parse_facts" in said
        _, still = call(c, sid, "list_tables")
        assert still["project"] == "busy"
    finally:
        close(c)


def test_each_project_lists_its_own_sec_contact(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("SEC_USER_AGENT", "Shell shell@example.com")
    home = tmp_path / "home"
    ws = Workspace(home)
    ws.create("set")
    ws.create("unset")
    save_user_agent(home / "set", "Jane jane@example.com")
    c = client(home)
    try:
        _, listed = call(c, session(c), "list_projects")
        assert {p["name"]: p["sec_contact"] for p in listed["projects"]} == {
            "set": "Jane jane@example.com", "unset": None}
        assert listed["shell_sec_contact"] == "Shell shell@example.com"
    finally:
        close(c)


def test_a_stamp_older_than_the_old_word_does_not_win(tmp_path: Path):
    """A state file from before `last_updated` kept `last_used`; the first stamp
    after the rename must not replace a newer time with an older job's."""
    from qanat.projects import last_updated
    from qanat.projects import stamp as real_stamp

    home = tmp_path / "home"
    Workspace(home).create("old")
    (home / "old" / ".qanat" / "state.yaml").write_text("last_used: '2026-11-09T07:00:00Z'\n")
    real_stamp(home / "old", "2026-11-09T02:00:00Z")
    assert last_updated(home / "old") == "2026-11-09T07:00:00Z"


def test_a_project_made_by_init_has_a_created_date_and_no_update(tmp_path: Path):
    """`qanat init` in a shell stamps nothing; the list still knows when it was made."""
    from qanat.scaffold import write_project

    home = tmp_path / "home"
    (home / "by-hand").mkdir(parents=True)
    write_project(home / "by-hand", "by_hand")
    got = Workspace(home).describe("by-hand")
    assert got["created_at"] and got["last_updated"] is None


def test_a_project_never_updated_sorts_by_when_it_was_made(tmp_path: Path):
    home = tmp_path / "home"
    ws = Workspace(home)
    ws.create("old")
    stamp(home / "old", "2020-01-01T00:00:00Z")     # updated long ago
    ws.create("fresh")                               # created now, never updated
    assert [p["name"] for p in ws.list()["projects"]] == ["fresh", "old"]
    assert ws.describe("fresh")["last_updated"] is None
