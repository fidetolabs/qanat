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
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from qanat.mcp_http import create_app
from qanat.projects import (
    SERVER,
    ProjectsError,
    Workspace,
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
        # a change does move it: a contact saved on `a`
        c.app.state.qanat_workspace.set_user_agent("a", "A a@example.com")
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


def test_setting_a_contact_never_touches_the_project_files(tmp_path: Path):
    """**Nothing on the MCP surface calls this.** The settings panel was the only
    caller of `set_user_agent`; `list_projects` reports a contact and no tool
    writes one, so until there is a tool the ways in are `SEC_USER_AGENT` or a
    line written by hand. The behaviour is held here rather than dropped with
    the page that reached it."""
    home = tmp_path / "home"
    ws = Workspace(home)
    ws.create("a")
    before = {p: (home / "a" / p).read_bytes() for p in ("qanat.yaml", "jobs.yaml")}

    out = ws.set_user_agent("a", "Jane jane@example.com")
    assert out["user_agent"] == "Jane jane@example.com"
    assert ws.user_agent("a")["user_agent"] == "Jane jane@example.com"

    after = {p: (home / "a" / p).read_bytes() for p in ("qanat.yaml", "jobs.yaml")}
    assert before == after
    assert (home / "a" / ".qanat" / ".gitignore").read_text() == "*\n"

    src = (Path(__file__).parent.parent / "src" / "qanat").rglob("*.py")
    callers = [p.name for p in src
               if p.name != "projects.py" and "set_user_agent(" in p.read_text()]
    assert callers == [], f"{callers} calls it now -- give it a test there and drop this note."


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
