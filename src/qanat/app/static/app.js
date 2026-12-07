// qanat's pages. Plain JS with nothing to compile: every view asks /api and draws the answer.
// No logic lives here beyond drawing -- the service layer decides everything.
"use strict";

const $ = (sel, el = document) => el.querySelector(sel);
const h = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
let HEALTH = { can: {} };

// ---- the API -----------------------------------------------------------------
async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json" };
  const token = sessionStorage.getItem("qanat_token");
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(path, { ...opts, headers });
  if (res.status === 401) {
    const t = prompt("This server needs its token.");
    if (t) { sessionStorage.setItem("qanat_token", t); return api(path, opts); }
  }
  const body = await res.json().catch(() => ({}));
  // No project selected and none to select: every page but Settings is empty,
  // so go there and say why.
  if (res.status === 409 && body.no_project) {
    if (!location.hash.startsWith("#/settings")) location.hash = "#/settings/empty";
    throw new Error(body.detail);
  }
  if (!res.ok) throw new Error(body.detail || `${res.status}`);
  return body;
}
const post = (p, b) => api(p, { method: "POST", body: JSON.stringify(b) });
const put = (p, b) => api(p, { method: "PUT", body: JSON.stringify(b) });
const del = (p) => api(p, { method: "DELETE" });

function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg; t.className = bad ? "toast bad" : "toast"; t.hidden = false;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => (t.hidden = true), 4000);
}
const fail = (e) => toast(e.message, true);
const num = (v, d = 4) => (v === null || v === undefined ? "—" : Number(v).toLocaleString(undefined, { maximumFractionDigits: d }));
const mark = (on, label) => `<span class="mark ${on ? "yes" : "no"}">${h(label)}</span>`;
const lock = (what) => (HEALTH.can[what] ? "" : `disabled title="needs a wider --scope"`);

// **A pass over what is missing, not over the corpus.** `{pending: true}` is the
// whole-project control: the server works out which filings are missing facts,
// sections or metrics and runs only those. `{kind, documents}` is one row's -- the
// page says *this filing's facts*, and which transform that is stays the
// project's business.
//
// A bare `{}` still means every transform over every filing, which is the
// deliberate re-parse the stored bytes exist for. Nothing on these pages asks for
// it, because nothing on these pages is that decision.
const SPIN = `<span class="spin" aria-label="running"></span>`;

//: What the last pass did, kept across the redraw that follows it. **The page is
//: redrawn from the server when a pass ends** -- a count the page worked out
//: itself is a count that can be wrong -- and that redraw would otherwise wipe
//: the only account of what just happened.
let LAST_PASS = null;

async function runTransforms(btn, body = { pending: true }) {
  const was = btn.innerHTML;
  btn.disabled = true; btn.innerHTML = SPIN;
  try {
    const r = await post("/api/run", body);
    LAST_PASS = r;
    toast(summarise(r), !r.ok);
    return r;
  } catch (e) { LAST_PASS = { results: [], skipped: [], note: e.message }; fail(e); }
  finally { btn.disabled = false; btn.innerHTML = was; }
}

// One line for the corner of the screen. A failure names the first thing that
// failed, because "some transforms failed" sends the reader looking.
function summarise(r) {
  const bad = r.results.find((x) => x.status !== "ok");
  if (bad) return `${bad.definition}: ${bad.error || bad.status}`;
  if (!r.results.length) return r.note || "Nothing to transform";
  const rows = r.results.reduce((n, x) => n + (x.rows || 0), 0);
  return `${r.results.length} transform(s) ran · ${rows.toLocaleString()} rows`;
}

// What a pass did, per definition, and what it did not do and why. A pass that
// ran nothing says so rather than leaving an empty space to interpret.
function report(r) {
  if (!r) return "";
  const ran = r.results.map((x) => `<div class="${x.status === "ok" ? "yes" : "no"}">${h(x.definition)}: ${h(x.status)} · ${num(x.rows, 0)} rows${x.scoped_to ? ` · ${x.scoped_to.length} filing(s)` : ""}${x.error ? ` · ${h(x.error)}` : ""}</div>`).join("");
  const left = (r.skipped || []).map((s) => `<div class="muted">${h(s.definition)}: ${h(s.why)}</div>`).join("");
  return `<div class="ran">${ran || `<div class="muted">${h(r.note || "nothing ran")}</div>`}${left}</div>`;
}

// ---- the pipeline ---------------------------------------------------------------
//
// **What is running, what is meant to run, and what happened.** Every other page
// answers what came out. A definition and a schedule are two objects and stay two
// here -- the page puts them side by side, which is a display and not a model.
async function pipeline(view) {
  const [defs, scheds, execs] = await Promise.all([
    api("/api/definitions"), api("/api/schedules"), api("/api/executions?limit=40"),
  ]);
  // Each definition already carries the cadences pointing at it. `/api/schedules`
  // is read for one thing the project cannot know: whether a clock is attached in
  // *this* process. A schedule is declared in the project; a clock is a property
  // of the program that is running.
  const rows = [
    ...(defs.ingestion || []).map((d) => ({ ...d, kind: "ingestion" })),
    ...(defs.transforms || []).map((d) => ({ ...d, kind: "transform" })),
  ];
  const cadence = (d) => (d.schedules || []).length
    ? d.schedules.map((s) => `<span class="mono">${h(s.cron)}</span>${s.enabled === false ? ` <span class="muted">(off)</span>` : ""}`).join("<br>")
    : `<span class="muted">no schedule</span>`;
  // **`behind` is the one worth reading.** A stored table only knows the days
  // its last run covered, and a read past that quietly returns an older value --
  // so a definition whose inputs have moved past its output says so here.
  const filled = (d) => {
    if (!d.filled_to) return `<span class="muted">—</span>`;
    const to = `<span class="mono">${h(d.filled_to)}</span>`;
    return d.behind ? `${to} <span class="no">behind ${h(d.inputs_to)}</span>` : to;
  };
  view.innerHTML = `
    <h1>The pipeline</h1>
    <p class="lede">Every definition, the schedules pointing at it, and what has actually run.</p>
    <p class="${scheds.clock_attached ? "yes" : "muted"}">${h(scheds.note)}</p>
    <div class="card">
      <table><tr><th>Definition</th><th>Kind</th><th>Reads</th><th>Writes</th><th>Schedules</th><th>Filled</th></tr>
      ${rows.length ? rows.map((d) => `<tr>
        <td class="mono">${h(d.id)}</td><td>${h(d.kind)}</td>
        <td class="mono muted">${h((d.from || []).join(", ") || (d.connector ? `${d.connector} feed` : "—"))}</td>
        <td class="mono">${h((d.to || []).join(", "))}</td>
        <td>${cadence(d)}</td>
        <td>${filled(d)}</td></tr>`).join("")
        : `<tr><td colspan="6"><span class="empty">No definitions.</span></td></tr>`}
      </table>
    </div>
    <h2>What has run</h2>
    <div class="card">
      <table><tr><th>Kind</th><th>Definition</th><th>Attempt</th><th>Status</th><th>Rows</th><th>Ended</th></tr>
      ${(execs.executions || []).length ? execs.executions.map((e) => `<tr>
        <td>${h(e.kind || "")}</td><td class="mono">${h(e.definition_id || "")}</td>
        <td class="mono">${h(String(e.attempt ?? ""))}</td>
        <td class="${e.status === "ok" ? "yes" : "no"}">${h(e.status || "")}</td>
        <td class="mono">${num(e.rows_out, 0)}</td>
        <td class="mono muted">${h(e.ended_at || "")}</td></tr>
        ${e.error ? `<tr><td></td><td colspan="5"><details><summary class="no">${h(String(e.error).split("\n")[0].slice(0, 160))}</summary><pre class="trace">${h(e.error)}</pre></details></td></tr>` : ""}`).join("")
        : `<tr><td colspan="6"><span class="empty">Nothing has run yet.</span></td></tr>`}
      </table>
    </div>`;
}


// ---- settings (T-16) --------------------------------------------------------------
//
// **Projects live in one home folder, and the app works in one of them.** The
// list is the folders; the status is read live -- running and which job, idle,
// in use by another program, or closed. Delete asks for the name typed back.
// A missing date is unknown, not "never": the server did not say.
const when = (iso) => (iso ? new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "—");
const statusMark = (p) => {
  const cls = p.status.replace(" ", "-");
  const jobs = (p.running || []).map((r) => r.job).join(", ");
  const who = p.held_by ? ` · pid ${h(p.held_by.pid)}${p.held_by.serving ? ` · ${h(p.held_by.serving)}` : ""}` : "";
  return `<span class="status ${cls}">${h(p.status)}</span>${jobs ? ` <span class="mono">${h(jobs)}</span>` : ""}<span class="muted mono">${who}</span>`;
};

// The project table alone, so the live refresh can redraw it without touching a
// form somebody is typing in. The SEC contact is a column: it belongs to each
// project, and a missing one is what makes a find fail.
function contactCell(p, shell) {
  if (p.sec_contact) return `<span class="yes">✓</span> <span class="mono">${h(p.sec_contact)}</span>`;
  if (shell) return `<span class="muted">from shell · <span class="mono">${h(shell)}</span></span>`;
  return `<span class="no">⚠ not set</span>`;
}

function projectRows(list, sel, manages, editing) {
  const projects = list.projects;
  return `<table class="projects"><colgroup><col class="c-name"><col class="c-status"><col class="c-contact"><col class="c-date"><col class="c-date"><col class="c-acts"></colgroup><tr><th>Project</th><th>Status</th><th>SEC contact</th><th>Created</th><th>Last updated</th><th></th></tr>
      ${projects.map((p) => `<tr class="${p.name === sel ? "sel" : ""}${p.name === editing ? " editing" : ""}" data-row="${h(p.name)}">
        <td class="mono">${h(p.name)}${p.name === sel ? ` <span class="muted">· working here</span>` : ""}</td>
        <td>${statusMark(p)}</td>
        <td>${contactCell(p, list.shell_sec_contact)}</td>
        <td class="mono muted">${h(when(p.created_at))}</td>
        <td class="mono muted">${h(when(p.last_updated))}</td>
        <td class="acts">
          <button class="ghost" data-edit="${h(p.name)}" ${lock("user_agent")}>Edit</button>
          ${p.name === sel
            ? (manages ? `<button class="ghost" data-close>Close</button>` : "")
            : `<button class="ghost" data-open="${h(p.name)}" ${sel ? `disabled title="close ${h(sel)} first"` : p.status === "in use" ? `disabled title="another program holds it"` : ""}>Open</button>`}
          ${manages && p.name !== sel ? `<button class="danger" data-del="${h(p.name)}" ${lock("delete_project")}>Delete</button>` : ""}
        </td></tr>`).join("") || `<tr><td colspan="6"><span class="empty">No projects yet.</span></td></tr>`}
      </table>`;
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme || "fidetolabs-white";
}

async function settings(view, rest = []) {
  const [list, conf] = await Promise.all([api("/api/projects"), api("/api/settings")]);
  const manages = HEALTH.manages_projects !== false;
  const empty = !list.projects.length;
  const sel = list.selected;
  let editing = null;
  view.innerHTML = `
    <h1>Settings</h1>

    <h2>Projects</h2>
    <p class="lede">${manages ? `In <code>${h(list.home)}</code>, the one changed last first. Each project keeps its own SEC contact.` : "This server serves one project and has no home folder."}</p>
    <div class="notice now">${empty ? `<b>There is no project to open.</b> Create a new project to start.`
      : !sel ? `<b>No project is open.</b> Open one below, or create a new project.`
      : `Working in <b class="mono">${h(sel)}</b>. Close it to open another.`}</div>
    <div class="card">
      <div id="plist">${projectRows(list, sel, manages, editing)}</div>
      <div id="pedit"></div>
      ${manages ? `<form class="row" id="new" style="margin-top:12px">
        <input name="name" placeholder="new-project-name" pattern="[a-z0-9][a-z0-9_\-]*" required size="28">
        <button ${lock("create_project")}>Create a new project</button>
        <span class="muted">lowercase letters, digits, - and _</span></form>` : ""}
      <div id="del"></div>
    </div>

    <h2>App</h2>
    <p class="lede">Applies to every project.</p>
    <div class="card app-settings">
      <div class="setting"><span class="label">Home folder</span><code>${h(list.home || "none — one project served")}</code></div>
      <div class="setting"><span class="label">Theme</span>
        <div class="themes">
        ${conf.themes.map((t) => `<label class="${t === conf.theme ? "on" : ""}"><input type="radio" name="theme" value="${h(t)}" ${t === conf.theme ? "checked" : ""}>
          <span class="swatch" style="background:${t.endsWith("dark") ? "#0a0a0a" : "#fbfbfa"}"></span>
          ${t === "fidetolabs-dark" ? "FidetoLabs dark" : "FidetoLabs white"}</label>`).join("")}
        </div></div>
    </div>`;

  const nameIn = $("#new input[name=name]");
  if (nameIn && (empty || rest[0] === "empty")) nameIn.focus();
  const again = () => settings(view, []);
  let latest = list;
  const redraw = () => { $("#plist").innerHTML = projectRows(latest, latest.selected, manages, editing); wire(); };

  // One project's SEC contact, edited in a panel under the table so the live
  // refresh never redraws a half-typed value.
  const edit = (name, saved) => {
    editing = name;
    const p = latest.projects.find((x) => x.name === name) || {};
    $("#pedit").innerHTML = `<form class="edit-panel" id="ua">
      <div class="row"><b class="mono">${h(name)}</b><span class="muted">· SEC contact, sent with every SEC request from this project</span></div>
      <div class="row" style="margin-top:8px">
        <input name="user_agent" size="42" placeholder="Jane Doe jane@example.com" value="${h(p.sec_contact || "")}">
        <button ${lock("user_agent")}>Save</button><button type="button" class="ghost" id="ua-cancel">Done</button>
      </div>
      <div class="row" id="ua-said" style="margin-top:8px">${saved !== undefined
        ? (saved ? `<span class="yes">✓ Saved for <b>${h(name)}</b>: <span class="mono">${h(saved)}</span></span>` : `<span class="muted">Cleared for <b>${h(name)}</b>.</span>`)
        : p.sec_contact ? `<span class="muted">Saved now: <span class="mono">${h(p.sec_contact)}</span></span>`
        : latest.shell_sec_contact ? `<span class="muted">Not set · the shell's <span class="mono">${h(latest.shell_sec_contact)}</span> is used</span>`
        : `<span class="no">Not set · the SEC refuses requests without one</span>`}</div>
    </form>`;
    redraw();
    $("#ua-cancel").onclick = () => { editing = null; $("#pedit").innerHTML = ""; redraw(); };
    $("#ua").onsubmit = async (ev) => {
      ev.preventDefault();
      try {
        const r = await put(`/api/projects/${encodeURIComponent(name)}/settings`, { user_agent: ev.target.user_agent.value });
        latest = await api("/api/projects");
        edit(name, r.user_agent || "");
        const row = $(`[data-row="${CSS.escape(name)}"]`);
        if (row) { row.classList.add("flash"); setTimeout(() => row.classList.remove("flash"), 1500); }
      } catch (e) { $("#ua-said").innerHTML = `<span class="err">${h(e.message)}</span>`; }
    };
    const box = $("#ua input[name=user_agent]"); if (box) box.focus();
  };

  const wire = () => {
  view.querySelectorAll("[data-edit]").forEach((b) => (b.onclick = () => edit(b.dataset.edit)));
  view.querySelectorAll("[data-close]").forEach((b) => (b.onclick = async () => {
    try { const r = await post("/api/projects/close", {}); await refreshHeader(); toast(`Closed ${r.closed}`); again(); } catch (e) { fail(e); }
  }));
  view.querySelectorAll("[data-open]").forEach((b) => (b.onclick = async () => {
    try { await post(`/api/projects/${encodeURIComponent(b.dataset.open)}/select`, {}); await refreshHeader(); toast(`Working in ${b.dataset.open}`); again(); } catch (e) { fail(e); }
  }));
  view.querySelectorAll("[data-del]").forEach((b) => (b.onclick = async () => {
    const name = b.dataset.del;
    const out = $("#del");
    try {
      const w = (await api(`/api/projects/${encodeURIComponent(name)}/deletion`)).would_delete;
      out.innerHTML = `<div class="notice" style="margin-top:12px">
        <p><b>Delete ${h(name)}?</b> This cannot be undone. It takes ${num(w.files, 0)} files (${num(w.bytes / 1e6, 1)} MB)${w.filters ? `, ${num(w.filters, 0)} saved filters` : ""}${w.tables.length ? `, and these tables: ${w.tables.map((t) => `<code>${h(t.table)}</code> ${num(t.rows, 0)} rows`).join(", ")}` : ""}.</p>
        <form class="row" id="sure"><input name="typed" placeholder="type ${h(name)}" size="24"><button class="danger">Delete for good</button><button type="button" class="ghost" id="nope">Cancel</button></form></div>`;
      $("#nope").onclick = () => (out.innerHTML = "");
      $("#sure").onsubmit = async (ev) => {
        ev.preventDefault();
        if (ev.target.typed.value !== name) return toast(`Type ${name} to delete it`, true);
        try { await del(`/api/projects/${encodeURIComponent(name)}?confirm=${encodeURIComponent(name)}`); toast(`Deleted ${name}`); again(); } catch (e) { fail(e); }
      };
    } catch (e) { fail(e); }
  }));
  };
  wire();
  const nf = $("#new");
  if (nf) nf.onsubmit = async (ev) => {
    ev.preventDefault();
    const name = ev.target.name.value.trim();
    try {
      await post("/api/projects", { name });
      // One open at a time: with a project open, the new one waits to be opened.
      if (sel) { toast(`Created ${name}. Close ${sel} to open it.`); }
      else { await post(`/api/projects/${encodeURIComponent(name)}/select`, {}); await refreshHeader(); toast(`Created ${name}`); }
      again();
    } catch (e) { fail(e); }
  };
  view.querySelectorAll("input[name=theme]").forEach((r) => (r.onchange = async () => {
    try {
      applyTheme((await put("/api/settings/theme", { theme: r.value })).theme);
      view.querySelectorAll(".themes label").forEach((l) => l.classList.toggle("on", l.contains(r)));
    } catch (e) { fail(e); }
  }));

  // The status is live: a job started elsewhere shows up without a reload. Only
  // the table is redrawn -- redrawing the page wiped whatever was being typed.
  clearInterval(settings.timer);
  settings.timer = setInterval(async () => {
    if (!location.hash.startsWith("#/settings") || !$("#plist")) return clearInterval(settings.timer);
    try { latest = await api("/api/projects"); redraw(); } catch (e) { /* the next tick tries again */ }
  }, 5000);
}

async function refreshHeader() {
  HEALTH = await api("/api/health");
  $("#scope").textContent = `scope ${HEALTH.scope}`;
  applyTheme(HEALTH.theme);
}

// ---- routing -------------------------------------------------------------------
const VIEWS = { "": home, filings, holdings, metrics, filters, tables, pipeline, settings };

//: Where each page last was, for as long as this page is open. **Not storage:**
//: where you were five minutes ago is state, and where you were last Tuesday is a
//: preference nobody asked for. A reload starts clean, which is what a reload means.
const WHERE = {};

// **A route is `#/<page>/<rest…>` and may carry a query**, which is how Find &
// ingest keeps a search. The `?` is split off before the `/`, so a value holding
// a slash -- `10-K/A` -- cannot be read as another path part.
async function route() {
  const [path, query] = location.hash.replace(/^#\/?/, "").split("?");
  const [name, ...rest] = path.split("/");
  // **The nav resumes a page rather than resetting it.** Its links are written
  // bare in index.html, which is right before a page has been visited and wrong
  // after: clicking one used to mean "go to that page's empty state". Settings is
  // left alone -- it sends itself to #/settings/empty when there is no project,
  // and remembering that would misdirect a person who has since made one.
  if (name && name !== "settings") WHERE[name] = location.hash;
  document.querySelectorAll("nav a").forEach((a) => {
    a.classList.toggle("on", a.dataset.view === name);
    if (WHERE[a.dataset.view]) a.href = WHERE[a.dataset.view];
  });
  const view = $("#view");
  view.innerHTML = `<p class="muted">Loading…</p>`;
  try {
    await (VIEWS[name] || home)(view, rest.map(decodeURIComponent),
                                new URLSearchParams(query || ""));
  } catch (e) { view.innerHTML = `<p class="err">${h(e.message)}</p>`; }
}

// ---- home ----------------------------------------------------------------------
async function home(view) {
  const [t, m, f, c] = await Promise.all([
    api("/api/tables"), api("/api/metrics").catch(() => ({ metrics: [] })),
    api("/api/filters").catch(() => ({ filters: [] })), api("/api/companies?limit=1").catch(() => ({ total: 0 })),
  ]);
  const rows = t.tables.reduce((n, x) => n + (x.rows || 0), 0);
  view.innerHTML = `
    <h1>${h(t.project)}</h1>
    <p class="lede">What this Qanat holds, what it processes, and what comes out.</p>
    <div class="grid">
      <a class="card stat" href="#/holdings"><b>${num(c.total, 0)}</b>companies held</a>
      <a class="card stat" href="#/tables"><b>${num(t.tables.length, 0)}</b>tables · ${num(rows, 0)} rows</a>
      <a class="card stat" href="#/metrics"><b>${num(m.metrics.length, 0)}</b>metrics</a>
      <a class="card stat" href="#/filters"><b>${num(f.filters.length, 0)}</b>saved filters</a>
    </div>
    <h2>The pipeline</h2>
    <div class="card"><table><tr><th>Stage</th><th>Table</th><th>Written by</th><th class="num">Rows</th></tr>
      ${t.tables.map((x) => `<tr><td>${h(x.stage)} <span class="muted">${h(x.stage_kind || "")}</span></td>
        <td class="mono"><a href="#/tables/${encodeURIComponent(x.ref)}">${h(x.ref)}</a></td>
        <td class="mono">${h(x.written_by.join(", "))}</td><td class="num">${x.written ? num(x.rows, 0) : "not yet"}</td></tr>`).join("")}
    </table></div>`;
}

// ---- find & ingest (T-02) --------------------------------------------------------
//
// **The form picker takes several at once.** A filer's history is the 10-K and the
// 10-Q together, and a dropdown taking one meant two searches and two tables that
// could not be read as one history. Ticked none means every form -- "I selected
// nothing" is "do not filter", never "return nothing".
const FORMS = ["10-K", "10-Q", "8-K", "10-K/A"];

//: Searches this page has already made, and which filings were ticked in each.
//: **Keyed by the query, which is also what the address bar says**, so coming
//: back to a search draws what EDGAR already answered instead of asking again --
//: it is rate-limited, and going back and forth is the whole point of the page.
//: A reload clears this and the hash survives, so the search runs again: a reload
//: is the one gesture that means *get this again*.
const SEARCHES = new Map();

// **The search is part of the route.** It was the one page keeping nothing, so
// leaving it lost the search, the rows EDGAR answered with, and the ticks -- and
// the Back button could not bring them back either, because there was nothing in
// the history to come back to.
async function filings(view, _rest, q) {
  const key = q.toString();
  const forms = (q.get("form") || "").split(",").filter(Boolean);
  view.innerHTML = `
    <h1>Find &amp; ingest</h1>
    <p class="lede">See what EDGAR holds, then take the filings you pick. Every form is found; only 10-K and 10-Q can be ingested.</p>
    <form class="row card" id="f">
      <input name="companies" placeholder="AAPL, MSFT or a CIK" size="28" required value="${h(q.get("companies") || "")}">
      <span class="forms" title="tick none for every form">${FORMS.map((f) => `<label><input type="checkbox" name="form" value="${h(f)}" ${forms.includes(f) ? "checked" : ""}>${h(f)}</label>`).join("")}</span>
      <input name="from" type="date" title="from" value="${h(q.get("from") || "")}">
      <input name="to" type="date" title="to" value="${h(q.get("to") || "")}">
      <button ${lock("find")}>Find</button>
    </form>
    <div id="out"></div>`;
  $("#f").onsubmit = (ev) => {
    ev.preventDefault();
    // `form` arrives once per ticked box. The endpoint reads it comma-separated,
    // the same spelling `companies` beside it uses, so the two are joined here.
    const fd = new FormData(ev.target);
    const picked = fd.getAll("form").filter(Boolean);
    fd.delete("form");
    const p = new URLSearchParams([...fd].filter(([, v]) => v));
    if (picked.length) p.set("form", picked.join(","));
    // **Find always asks again**, and only coming back to the page reuses an
    // answer. Pressing the button is a request for the current state of EDGAR.
    SEARCHES.delete(p.toString());
    const next = `#/filings${p.toString() ? `?${p}` : ""}`;
    if (location.hash === next) route(); else location.hash = next;
  };
  if (!q.get("companies")) return;

  const out = $("#out");
  const held = SEARCHES.get(key);
  if (held) return drawFound(out, held.r, key);
  out.innerHTML = `<p class="muted">Asking EDGAR…</p>`;
  try {
    const r = await api(`/api/filings/find?${key}`);
    SEARCHES.set(key, { r, picked: new Set() });
    drawFound(out, r, key);
  } catch (e) { out.innerHTML = `<p class="err">${h(e.message)}</p>`; }
}

// **The ticks are kept beside the answer.** On a long result list they are the
// only part the person did by hand, and a re-search cannot restore them.
function drawFound(out, r, key) {
  if (!r.filings.length) { out.innerHTML = `<p class="empty">Nothing filed for that in that period.</p>`; return; }
  const mem = SEARCHES.get(key) || { picked: new Set() };
  out.innerHTML = `
    <div class="card">
      <div class="row"><b>${r.found} found</b><span class="muted">${h(r.ingestable_note || "")}</span></div>
      <table><tr><th></th><th>Company</th><th>Form</th><th>Filed</th><th>Period</th><th>Ingestable</th><th>Held</th></tr>
      ${r.filings.map((f, i) => {
        const can = f.pile === r.ingested_pile;
        const held = f.ingested_here;
        return `<tr><td>${can && !held ? `<input type="checkbox" data-i="${i}" data-acc="${h(f.accession)}" ${mem.picked.has(f.accession) ? "checked" : ""}>` : ""}</td>
          <td>${h(f.company)} <span class="muted">${h(f.company_name || "")}</span></td><td>${h(f.form)}</td>
          <td class="mono">${h(f.filed)}</td><td class="mono">${h(f.period_end || "—")}</td>
          <td>${mark(can, can ? "yes" : "not today")} <span class="muted">${h(f.ingestable)}</span></td><td>${mark(held, held ? "held" : "—")}</td></tr>`;
      }).join("")}</table>
      <div class="row" style="margin-top:12px"><button id="go" ${lock("ingest")}>Ingest selected</button><span id="res" class="muted"></span></div>
    </div>`;
  out.querySelectorAll("input[type=checkbox]").forEach((c) => {
    c.onchange = () => (c.checked ? mem.picked.add(c.dataset.acc) : mem.picked.delete(c.dataset.acc));
  });
  $("#go").onclick = async () => {
    const picked = [...out.querySelectorAll("input[type=checkbox]:checked")].map((c) => r.filings[c.dataset.i]);
    if (!picked.length) return toast("Pick at least one filing.", true);
    $("#go").disabled = true; $("#res").textContent = `Ingesting ${picked.length}…`;
    try {
      const done = await post("/api/filings/ingest", { filings: picked.map((f) => ({ company: f.company, accession: f.accession })) });
      // **The kept answer is corrected rather than thrown away.** A filing that
      // landed is held now, and its checkbox is gone, so coming back to this
      // search must not show it tickable again -- and must not re-ask EDGAR to
      // find that out.
      const landed = new Set(done.filings.filter((x) => x.ingested).map((x) => x.accession));
      r.filings.forEach((f) => { if (landed.has(f.accession)) f.ingested_here = true; });
      landed.forEach((acc) => mem.picked.delete(acc));
      $("#res").innerHTML = `${done.landed} landed, ${done.refused} refused` +
        done.filings.filter((x) => !x.ingested).map((x) => `<div class="err">${h(x.accession)}: ${h(x.reason)}</div>`).join("");
      toast(`${done.landed} filing(s) landed`);
      if (done.landed) {
        // **This page chooses filings and does not transform them.** The button
        // that used to sit here was the same action as the one on What I hold,
        // and the worse place for it: this page cannot say what else in the
        // project is still missing facts, sections or metrics, so it could only
        // ever offer a pass over everything.
        $("#res").insertAdjacentHTML("beforeend", `<div class="row" style="margin-top:8px"><span>Landed as raw documents. Facts, sections and metrics come from the transforms:
          run them on <a href="#/holdings">What I hold</a>.</span></div>`);
      }
    } catch (e) { fail(e); } finally { $("#go").disabled = false; }
  };
}

// ---- what I hold (T-03) ------------------------------------------------------------
//
// **The page draws and decides nothing.** Whether there is anything to transform
// is `/api/pending`'s answer, not arithmetic here: both halves of this screen -- the
// button at the top and the three controls on each row -- read the same one, so
// neither can be offering work the other says is done.
const KINDS = [
  { key: "facts", label: "Parse" },
  { key: "sections", label: "Parse" },
  { key: "metrics", label: "Compute" },
];

async function holdings(view, [filer]) {
  const [c, left] = await Promise.all([
    api("/api/companies?limit=200"),
    api("/api/pending").catch((e) => ({ counts: {}, filings: [], unavailable: e.message })),
  ]);
  // **Two kinds of work, and they are not the same question.** A filing can be
  // missing its own facts or sections. A transform can have been overtaken by
  // something it reads -- which is per transform, not per filing, because a
  // metric row is keyed by subject and date and names no filing at all.
  const n = left.counts?.filings || 0;
  const behind = (left.stale || []).length;
  const parts = [];
  if (n) parts.push(`${n} filing${n > 1 ? "s" : ""} missing facts or sections`);
  if (behind) parts.push(`${behind} transform${behind > 1 ? "s" : ""} behind what it reads`);
  const why = left.unavailable ? left.unavailable
    : parts.length ? parts.join(" · ") : "nothing to transform";
  const work = n || behind;
  // The account of the pass that just ran, put back after the redraw it caused.
  const last = report(LAST_PASS); LAST_PASS = null;
  view.innerHTML = `
    <h1>What I hold</h1>
    <p class="lede">Every company with filings here, and how far each filing has got: raw → facts → sections → metrics.</p>
    <div class="row" style="margin-bottom:4px">
      <button id="run" class="ghost" ${work && !left.unavailable ? lock("run") : `disabled title="${h(why)}"`}>Run the transforms</button>
      <span class="muted">${h(why)}</span></div>
    <div style="margin-bottom:12px">${last}</div>
    <div class="split">
      <div class="card list">${c.companies.length ? c.companies.map((x) => `<a href="#/holdings/${encodeURIComponent(x.cik)}" class="${x.cik === filer ? "on" : ""}">${h(x.ticker || x.cik)} <span class="muted">${x.filings}</span></a>`).join("") : `<p class="empty">Nothing held yet. <a href="#/filings">Find some filings</a>.</p>`}</div>
      <div id="one">${filer ? "" : `<p class="muted">Pick a company.</p>`}</div>
    </div>`;
  // Only what is pending, every kind, every filing. Never a whole re-parse.
  $("#run").onclick = async () => { await runTransforms($("#run")); route(); };
  if (!filer) return;

  const [p, mine] = await Promise.all([
    api(`/api/companies/${encodeURIComponent(filer)}/filings`),
    api(`/api/pending?filer=${encodeURIComponent(filer)}`).catch(() => ({ filings: [], stale: [] })),
  ]);
  // Which of this filer's filings are missing what, keyed by document, from the
  // server. A cell with no entry has reached its kind and gets no control.
  const todo = Object.fromEntries((mine.filings || []).map((r) => [r.document, r]));

  // **A control is drawn only where it can do something, and disabled where it
  // cannot yet.** A metric reads facts, so asking for one filing's metrics before
  // its facts are parsed runs a formula over rows that are not there -- `ok`, no
  // rows, and the mark exactly where it was. The server says what a filing is
  // waiting on; the page shows the reason and the Facts control is the next cell along.
  const stale = new Set(mine.stale || []);
  const cell = (f, kind, drawn) => {
    const row = todo[f.document] || {};
    // **A metric control appears only where running it would change something.**
    // The filing has no row of its own *and* the metric is behind what it reads.
    // Without the second half, a filing a formula legitimately yields nothing
    // for would show a control on every pass and the button would never rest.
    const due = kind === "metrics"
      ? (row.metrics || []).some((m) => stale.has(m))
      : row[kind] === true;
    if (!due) return drawn;
    const { label } = KINDS.find((k) => k.key === kind);
    const waiting = (row.blocked || {})[kind];
    const state = waiting ? `disabled title="${h(waiting)}"` : lock("run");
    return `${drawn} <button type="button" class="ghost tiny go" data-kind="${kind}" data-acc="${h(f.document)}" ${state}>${label}</button>`;
  };

  $("#one").innerHTML = `
    <div class="card">
      <h2 style="margin-top:0">${h(p.filer.name || p.filer.ticker || p.filer.cik)} <span class="muted mono">${h(p.filer.cik)}</span></h2>
      <table><tr><th>Filed</th><th>Form</th><th>Period</th><th>Raw</th><th>Facts</th><th>Sections</th><th>Metrics</th><th></th></tr>
      ${p.filings.map((f) => `<tr data-acc="${h(f.document)}"><td class="mono">${h(f.filed)}</td><td>${h(f.form)}</td><td class="mono">${h(f.period_end || "—")}</td>
        <td>${mark(f.raw, "raw")}</td>
        <td>${cell(f, "facts", mark(f.facts > 0, `${num(f.facts, 0)} facts`))}</td>
        <td>${f.sections === null ? `<span class="muted">n/a</span>` : cell(f, "sections", mark(f.sections > 0, `${f.sections} sections`))}</td>
        <td>${cell(f, "metrics", mark(f.metrics.length > 0, `${f.metrics.length} of ${p.metrics.length}`))}
          <div class="muted mono">${h(f.metrics.join(", "))}</div></td>
        <td><button type="button" class="ghost rm" data-acc="${h(f.document || f.accession || "")}" ${lock("removal")}>Remove</button></td></tr>`).join("")}
      </table>
    </div>`;

  // One kind, one filing. The row's other controls go quiet while it runs, so a
  // filing cannot be asked for twice at once.
  view.querySelectorAll("button.go").forEach((b) => {
    b.onclick = async () => {
      const row = b.closest("tr");
      const others = [...row.querySelectorAll("button")].filter((x) => x !== b);
      others.forEach((x) => (x.disabled = true));
      await runTransforms(b, { kind: b.dataset.kind, documents: [b.dataset.acc] });
      others.forEach((x) => (x.disabled = false));
      // Redrawn from the server. A count the page worked out itself is a count
      // that can be wrong, and the marks here are the answer to "is this done".
      route();
    };
  });
  view.querySelectorAll("button.rm").forEach((b) => { b.onclick = () => removeFiling(b.dataset.acc, filer); });
}

// ---- taking a filing back out ---------------------------------------------------
//
// **Ask first, and show what goes.** The preview removes nothing; the confirmation
// names the four counts and the sentence about past answers, because a removal
// changes answers already given and a bare "are you sure?" does not say that.
async function removeFiling(accession, filer) {
  if (!accession) return;
  try {
    const p = await api(`/api/filings/${encodeURIComponent(accession)}/removal`);
    const lines = p.goes.map((g) => `  ${g.rows} ${g.what} (${g.table})`).join("\n");
    if (!confirm(`Remove filing ${accession}?\n\nThis removes ${p.rows} rows:\n${lines}\n\n${p.cost}`)) return;
    const d = await del(`/api/filings/${encodeURIComponent(accession)}`);
    toast(`Removed ${d.rows} rows for ${accession}`);
    route();
  } catch (e) { fail(e); }
}

// ---- metrics (T-04) ------------------------------------------------------------------
// **The timeline: one line per filing, and the dates they disagree on marked.**
// Inline SVG, drawn from the numbers the server sent. Which dates disagree is
// the server's answer, not arithmetic here -- it is the one thing this page is
// for, and a page working it out itself is logic above the service layer.
//
// A metric row says which year it is about and which filing said so, so a
// restatement is two lines crossing one date rather than a number that changed
// behind somebody's back.
const PLOT = { w: 680, h: 220, l: 54, r: 14, t: 14, b: 28 };

function timelineSvg(out) {
  const pts = out.points.filter((p) => p.value !== null);
  if (!pts.length) return `<p class="empty">No values for this company yet.</p>`;
  const dates = [...new Set(pts.map((p) => p.date))].sort();
  const vals = pts.map((p) => p.value);
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const pad = (hi - lo) || Math.abs(hi) || 1;
  const y0 = lo - pad * 0.15, y1 = hi + pad * 0.15;
  // Not destructured as `h`: that is the escaper, and shadowing it here made
  // every call in this function a type error.
  const { w, l, r, t: top, b } = PLOT, H = PLOT.h;
  // One date is one tick. The x axis is the order of the years held, not real
  // time: a corpus with a gap in it would otherwise draw a line across nothing.
  const x = (d) => l + (dates.length < 2 ? (w - l - r) / 2
    : (dates.indexOf(d) * (w - l - r)) / (dates.length - 1));
  const y = (v) => top + (H - top - b) * (1 - (v - y0) / (y1 - y0));

  const byDoc = {};
  pts.forEach((p) => (byDoc[p.document] ?? (byDoc[p.document] = [])).push(p));
  const order = out.filings.map((f) => f.document).filter((d) => byDoc[d]);
  const lines = order.map((doc, i) => {
    const mine = byDoc[doc].slice().sort((a, b2) => a.date < b2.date ? -1 : 1);
    const d = mine.map((p, j) => `${j ? "L" : "M"}${x(p.date).toFixed(1)},${y(p.value).toFixed(1)}`).join(" ");
    const dots = mine.map((p) => `<circle cx="${x(p.date).toFixed(1)}" cy="${y(p.value).toFixed(1)}" r="3.5"><title>${h(p.date)} · ${num(p.value)} · ${h(byForm(out, doc))}, known ${h(p.known || "?")}</title></circle>`).join("");
    return `<g class="series s${i % 4}"><path d="${d}" fill="none"/>${dots}</g>`;
  }).join("");

  const marks = out.disagree.map((d) =>
    `<line class="split" x1="${x(d).toFixed(1)}" y1="${top}" x2="${x(d).toFixed(1)}" y2="${H - b}"><title>${h(d)}: the filings disagree</title></line>`).join("");
  // The first and last ticks sit on the edges, so centring them runs their text
  // off the viewBox -- which clipped the newest year's label to "2026-0".
  const ticks = dates.map((d, i) => {
    const at = i === 0 ? "start" : i === dates.length - 1 ? "end" : "middle";
    return `<text class="tick" x="${x(d).toFixed(1)}" y="${H - 8}" text-anchor="${at}">${h(d.slice(0, 7))}</text>`;
  }).join("");
  const grid = [y1, (y0 + y1) / 2, y0].map((v) =>
    `<line class="grid" x1="${l}" y1="${y(v).toFixed(1)}" x2="${w - r}" y2="${y(v).toFixed(1)}"/>
     <text class="tick" x="${l - 8}" y="${(y(v) + 4).toFixed(1)}" text-anchor="end">${num(v, 3)}</text>`).join("");

  return `<svg class="timeline" viewBox="0 0 ${w} ${H}" role="img"
    aria-label="${h(out.metric)} for ${h(out.filer.ticker || out.filer.cik)}">
    ${grid}${marks}${lines}${ticks}</svg>`;
}

// Under the chart: which dates each filing covers, read off the rows naming it.
// Nothing is said about the gaps between them -- a span would be a guess, and
// two filings may cover one date without either superseding the other.
function coveredBy(out) {
  if (!out.filings.length) return "";
  const bad = new Set(out.disagree);
  return `<table style="margin-top:10px"><tr><th>Filing</th><th>Filed</th><th>Covers</th></tr>
    ${out.filings.map((f) => `<tr><td>${h(f.form || "—")} <span class="muted mono">${h(f.document)}</span></td>
      <td class="mono">${h(f.filed || "—")}</td>
      <td class="mono">${f.covers.map((d) => bad.has(d) ? `<span class="no">${h(d)}</span>` : h(d)).join(" · ")}</td></tr>`).join("")}
    </table>${out.disagree.length ? `<p class="muted">Marked dates carry more than one value: two filings said different things, and both are kept.</p>` : ""}`;
}

const byForm = (out, doc) => {
  const f = out.filings.find((x) => x.document === doc);
  return f ? `${f.form || "filing"} filed ${f.filed || "?"}` : doc;
};

async function metrics(view, [picked], q) {
  const m = await api("/api/metrics");
  const one = m.metrics.find((x) => x.id === picked);
  if (one) one.sql = (await api(`/api/metrics/${encodeURIComponent(one.id)}/formula`).catch(() => ({}))).sql || "";
  // The company whose history is drawn. In the route, so a reload and a link
  // land on the same chart -- the same rule every other page follows.
  const who = (q && q.get("filer")) || "";
  const [seen, line] = one && who
    ? await Promise.all([
        api("/api/companies?limit=200").catch(() => ({ companies: [] })),
        api(`/api/metrics/${encodeURIComponent(one.id)}/timeline?filer=${encodeURIComponent(who)}`)
          .catch((e) => ({ unavailable: e.message })),
      ])
    : [await api("/api/companies?limit=200").catch(() => ({ companies: [] })), null];
  view.innerHTML = `
    <h1>Metrics</h1>
    <p class="lede">Each metric is a table filled by its formula. Define one, and trace any value back to the facts under it.</p>
    <div class="split">
      <div class="card list">${m.metrics.map((x) => `<a href="#/metrics/${encodeURIComponent(x.id)}" class="${x.id === picked ? "on" : ""}">${h(x.id)}</a>`).join("") || `<p class="empty">None defined.</p>`}
        <a href="#/metrics" class="${picked ? "" : "on"}">+ new metric</a></div>
      <div>
        <form class="card" id="def">
          <div class="row"><input name="id" placeholder="id, e.g. pe" value="${h(one?.id || "")}" required ${one ? "readonly" : ""}>
            <input name="unit" placeholder="unit" value="${h(one?.unit || "")}" size="10">
            <input name="description" placeholder="what the number means" value="${h(one?.description || "")}" style="flex:1"></div>
          <p class="muted">SQL selecting <code>subject</code>, <code>date</code>, <code>value</code>, <code>document</code> and <code>known</code> &mdash;
            <code>date</code> is the day the value became true, <code>known</code> the day the filing carrying it became public.
            Name tables as <code>normalized__facts</code>.</p>
          <textarea name="sql" placeholder="SELECT subject, date, value, document, known FROM …" required>${h(one?.sql || "")}</textarea>
          <div class="row"><button ${lock("define_metric")}>${one ? "Replace formula" : "Define"}</button>
            ${one ? `<button type="button" class="danger" id="rm" ${lock("remove_metric")}>Remove</button>` : ""}</div>
        </form>
        ${one ? `<div class="card">
          <div class="row"><b>History</b>
            <form class="row" id="tl"><select name="filer">
              <option value="">pick a company</option>
              ${seen.companies.map((c) => `<option value="${h(c.cik)}" ${c.cik === who ? "selected" : ""}>${h(c.ticker || c.cik)}</option>`).join("")}
            </select></form></div>
          ${line ? (line.unavailable
            ? `<p class="err">${h(line.unavailable)}</p>`
            : timelineSvg(line) + coveredBy(line)) : `<p class="muted">Pick a company to see this metric's history, and which filings cover which dates.</p>`}
        </div>
        <div class="card"><div class="row"><b>${h(one.table)}</b><span class="muted">reads ${h(one.reads.join(", ") || "—")}</span></div>
          <form class="row" id="tr" style="margin-top:8px"><input name="company" placeholder="ticker or CIK" required><input name="as_of" type="date" required><button class="ghost">Trace a value</button></form>
          <div id="chain" class="chain"></div></div>` : ""}
      </div>
    </div>`;
  if ($("#tl")) $("#tl").onchange = (ev) => {
    const f = ev.target.value;
    location.hash = `#/metrics/${encodeURIComponent(one.id)}${f ? `?filer=${encodeURIComponent(f)}` : ""}`;
  };
  $("#def").onsubmit = async (ev) => {
    ev.preventDefault();
    const b = Object.fromEntries(new FormData(ev.target));
    try { await post("/api/metrics", b); toast(`Metric ${b.id} saved and run`); location.hash = `#/metrics/${b.id}`; route(); } catch (e) { fail(e); }
  };
  if ($("#rm")) $("#rm").onclick = async () => {
    const used = (await api("/api/filters")).filters.filter((f) => f.clauses.some((c) => c.metric === one.id)).map((f) => f.id);
    const warn = used.length ? `\nThe saved filter(s) ${used.join(", ")} name it and will stop running.` : "";
    if (!confirm(`Remove ${one.id}? Its values stay readable.${warn}`)) return;
    try { await del(`/api/metrics/${encodeURIComponent(one.id)}?force=true`); toast(`Removed ${one.id}`); location.hash = "#/metrics"; } catch (e) { fail(e); }
  };
  if ($("#tr")) $("#tr").onsubmit = async (ev) => {
    ev.preventDefault();
    const p = new URLSearchParams(new FormData(ev.target));
    try {
      const t = await api(`/api/metrics/${encodeURIComponent(one.id)}/trace?${p}`);
      $("#chain").innerHTML = `
        <div><b>${num(t.value)}</b> <span class="muted">${h(t.metric)} for ${h(t.filer.ticker || t.filer.cik)} as of ${h(t.as_of)}</span></div>
        <div>computed from ${t.computed_from.map((u) => `<code>${h(u.from)}</code>`).join(", ") || "—"}</div>
        <div>${t.filing ? `the filing it came from: ${h(t.filing.form)} filed ${h(t.filing.filed)} <span class="muted mono">${h(t.filing.document)}</span>${t.date ? ` <span class="muted">— about ${h(t.date)}, known ${h(t.known)}</span>` : ""}` : (t.value === null ? "no value on or before that date, so no filing" : "the row names no filing this corpus holds")}</div>
        ${(t.facts.facts || []).length ? `<div class="muted">The filing's tagged facts, first 20 of ${num(t.facts.total ?? t.facts.facts.length, 0)}. The metric reads <code>${h(t.computed_from.map((u) => u.from).join(", "))}</code>; which rows its formula picked is in the formula.</div>
          <table><tr><th>Concept</th><th class="num">Value</th><th>Unit</th><th>Period</th></tr>
          ${t.facts.facts.slice(0, 20).map((f) => `<tr><td class="mono">${h(f.concept)}</td><td class="num">${num(f.value)}</td><td>${h(f.unit || "")}</td><td class="mono">${h(String(f.period_end || f.period || "").slice(0, 10))}</td></tr>`).join("")}</table>` : ""}`;
    } catch (e) { fail(e); }
  };
}

// ---- filters (T-06) -------------------------------------------------------------------
async function filters(view, [picked]) {
  const [f, m, cov] = await Promise.all([api("/api/filters"), api("/api/metrics"), api("/api/coverage").catch(() => ({}))]);
  const one = f.filters.find((x) => x.id === picked);
  const ids = m.metrics.map((x) => x.id);
  const ops = [">=", ">", "<=", "<", "==", "!="];
  const clauseRow = (c = {}) => `<div class="clause">
      <select name="metric">${ids.map((i) => `<option ${i === c.metric ? "selected" : ""}>${h(i)}</option>`).join("")}</select>
      <select name="op">${ops.map((o) => `<option ${o === c.op ? "selected" : ""}>${h(o)}</option>`).join("")}</select>
      <input name="value" inputmode="decimal" pattern="-?[0-9]*[.]?[0-9]+([eE]-?[0-9]+)?" value="${h(c.value ?? "")}" required size="8">
      <button type="button" class="ghost" data-x>×</button></div>`;
  view.innerHTML = `
    <h1>Filters</h1>
    <p class="lede">Saved clauses in <code>filters.yaml</code>, run against the stored metric values. Run before you save to see the list.</p>
    <div class="split">
      <div class="card list">${f.filters.map((x) => `<a href="#/filters/${encodeURIComponent(x.id)}" class="${x.id === picked ? "on" : ""}">${h(x.id)}</a>`).join("") || `<p class="empty">None saved.</p>`}
        <a href="#/filters" class="${picked ? "" : "on"}">+ new filter</a></div>
      <div>
        <form class="card" id="ff">
          <div class="row"><input name="id" placeholder="id, e.g. quality_compounders" value="${h(one?.id || "")}" required ${one ? "readonly" : ""}>
            <input name="description" placeholder="what it is for" value="${h(one?.description || "")}" style="flex:1"></div>
          <h2>Clauses <span class="muted">— every one has to pass</span></h2>
          <div id="clauses">${(one?.clauses || [{}]).map(clauseRow).join("")}</div>
          <button type="button" class="ghost" id="add" ${ids.length ? "" : "disabled"}>+ clause</button>
          <h2>As of</h2>
          <div class="row"><input name="as_of" type="date" required min="${h(cov.from || "")}" max="${h(cov.to || "")}" value="${h(cov.to || "")}">
            <span class="muted">${cov.from ? `the corpus answers ${h(cov.from)} to ${h(cov.to)}` : ""}</span></div>
          <div class="row" style="margin-top:12px">
            <button type="button" class="ghost" id="try" ${lock("screen")}>Run before save</button>
            <button id="save" ${lock("save_filter")}>Save</button>
            ${one ? `<button type="button" id="runsaved" class="ghost" ${lock("screen")}>Run saved</button>
                     <button type="button" class="danger" id="rm" ${lock("remove_filter")}>Remove</button>` : ""}
          </div>
        </form>
        <div id="result"></div>
      </div>
    </div>`;
  if (!ids.length) $("#clauses").innerHTML = `<p class="empty">Define a metric first — a clause compares one.</p>`;
  const form = $("#ff");
  $("#add").onclick = () => $("#clauses").insertAdjacentHTML("beforeend", clauseRow());
  $("#clauses").onclick = (ev) => { if (ev.target.dataset.x !== undefined) ev.target.closest(".clause").remove(); };
  const clauses = () => [...form.querySelectorAll(".clause")].map((c) => ({
    metric: $("[name=metric]", c).value, op: $("[name=op]", c).value, value: Number($("[name=value]", c).value) }));
  const show = (r) => drawScreen($("#result"), r);
  $("#try").onclick = async () => {
    try { show(await post("/api/screen", { clauses: clauses(), as_of: form.as_of.value })); } catch (e) { fail(e); }
  };
  if ($("#runsaved")) $("#runsaved").onclick = async () => {
    try { show(await post("/api/screen", { filter: one.id, as_of: form.as_of.value })); } catch (e) { fail(e); }
  };
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    try {
      const out = await put(`/api/filters/${encodeURIComponent(form.id.value)}`, { clauses: clauses(), description: form.description.value });
      toast(`${out.replaced ? "Replaced" : "Saved"} ${out.filter.id} in filters.yaml`);
      location.hash = `#/filters/${out.filter.id}`;
    } catch (e) { fail(e); }
  };
  if ($("#rm")) $("#rm").onclick = async () => {
    if (!confirm(`Remove ${one.id} from filters.yaml?`)) return;
    try { await del(`/api/filters/${encodeURIComponent(one.id)}`); toast(`Removed ${one.id}`); location.hash = "#/filters"; } catch (e) { fail(e); }
  };
}

function drawScreen(el, r) {
  const count = r.counts[0] || {};
  const cols = r.applied.map((a) => a.metric + (a.metric_version ? `@${a.metric_version}` : ""));
  const rows = r.rows.filter((x) => x.passed);
  el.innerHTML = `<div class="card">
    <div class="row"><b>${count.passed ?? 0} passed</b>
      <span class="muted">of ${count.evaluated ?? 0} evaluated · ${count.dropped ?? 0} could not be judged · ${r.filter ? `filter ${h(r.filter)}` : "unsaved clauses"} · as of ${h(count.as_of || "")}</span></div>
    ${rows.length ? `<table><tr><th>Ticker</th><th>Name</th>${cols.map((c) => `<th class="num">${h(c)}</th>`).join("")}</tr>
      ${rows.map((x) => `<tr><td class="mono">${h(x.ticker || x.subject)}</td><td>${h(x.name || "")}</td>${cols.map((c) => `<td class="num">${num(x.values[c])}</td>`).join("")}</tr>`).join("")}
    </table>` : `<p class="empty">${count.nothing_evaluable ? "Nothing could be judged on that date." : "Nobody passed."}</p>`}
  </div>`;
}

// ---- tables (T-07) --------------------------------------------------------------------
async function tables(view, [ref]) {
  const t = await api("/api/tables");
  const byStage = {};
  t.tables.forEach((x) => (byStage[x.stage] = byStage[x.stage] || []).push(x));
  view.innerHTML = `
    <h1>Tables</h1>
    <p class="lede">Every table by stage. Pick one to see its columns and its rows, as they stood on a date if you give one.</p>
    <div class="split">
      <div class="card list">${Object.entries(byStage).map(([s, xs]) => `<div class="muted" style="margin-top:6px">${h(s)}</div>` +
        xs.map((x) => `<a href="#/tables/${encodeURIComponent(x.ref)}" class="${x.ref === ref ? "on" : ""}">${h(x.ref.split(".")[1])} <span class="muted">${x.written ? num(x.rows, 0) : "—"}</span></a>`).join("")).join("")}</div>
      <div id="one">${ref ? `<p class="muted">Loading…</p>` : `<p class="muted">Pick a table.</p>`}</div>
    </div>`;
  if (!ref) return;
  const draw = async (asOf) => {
    const one = $("#one");
    try {
      const d = await api(`/api/tables/${encodeURIComponent(ref)}?limit=50${asOf ? `&as_of=${asOf}` : ""}`);
      const rows = d.sample.sample;
      const cols = rows.length ? Object.keys(rows[0]) : d.table.columns.map((c) => c.name);
      one.innerHTML = `<div class="card">
        <div class="row"><b class="mono">${h(ref)}</b><span class="muted">${num(d.table.rows, 0)} rows · clock <code>${h(d.table.time_column || "none")}</code> · newest ${h(d.table.newest || "—")}</span></div>
        <form class="row" id="asof" style="margin:8px 0"><input name="as_of" type="date" value="${h(asOf || "")}"><button class="ghost">Rows as of</button>
          <a href="#/tables/${encodeURIComponent(ref)}">clear</a></form>
        <div style="overflow:auto"><table><tr>${cols.map((c) => `<th>${h(c)}</th>`).join("")}</tr>
          ${rows.map((r) => `<tr>${cols.map((c) => `<td class="mono">${h(typeof r[c] === "object" && r[c] !== null ? JSON.stringify(r[c]) : r[c])}</td>`).join("")}</tr>`).join("") || `<tr><td class="empty">No rows${asOf ? " existed then" : ""}.</td></tr>`}
        </table></div>
        <details style="margin-top:8px"><summary>Columns</summary>
          <table>${d.table.columns.map((c) => `<tr><td class="mono">${h(c.name)}</td><td class="muted">${h(c.type)}</td></tr>`).join("")}</table></details>
      </div>`;
      $("#asof").onsubmit = (ev) => { ev.preventDefault(); draw(ev.target.as_of.value); };
    } catch (e) { one.innerHTML = `<p class="err">${h(e.message)}</p>`; }
  };
  draw("");
}

// ---- start ------------------------------------------------------------------------
(async () => {
  try {
    await refreshHeader();
    // Nothing to open: Settings, with the reason, rather than an empty page.
    if (!HEALTH.project && !location.hash.startsWith("#/settings")) location.hash = "#/settings/empty";
  } catch (e) { fail(e); }
  window.addEventListener("hashchange", route);
  route();
})();
