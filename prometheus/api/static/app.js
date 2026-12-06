// PROMETHEUS Mission Control - vanilla JS, no build step.
"use strict";
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const badge = (s) => `<span class="badge s-${esc(s)}">${esc(s)}</span>`;
const state = { view: "command", selected: null, findings: null };

async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json" };
  const token = localStorage.getItem("prometheus.token");
  if (token) headers["X-Operator-Token"] = token;
  const res = await fetch(path, { ...opts, headers });
  const text = await res.text();
  let data; try { data = text ? JSON.parse(text) : null; } catch { data = text; }
  if (!res.ok) {
    const msg = (data && data.detail) || text || res.statusText;
    if (res.status === 401) alert("Operator token required: set it under System Settings.");
    else alert(`Error ${res.status}: ${typeof msg === "string" ? msg : JSON.stringify(msg)}`);
    throw new Error(msg);
  }
  return data;
}
const post = (path, body) => api(path, { method: "POST", body: JSON.stringify(body ?? {}) });

// ------------------------------------------------------------------ navigation
document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll("nav button").forEach((x) => x.classList.toggle("active", x === b));
  state.view = b.dataset.view;
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("hidden", v.id !== `view-${state.view}`));
  refresh();
}));

// ---------------------------------------------------------------------- status
async function loadStatus() {
  const s = await api("/api/status");
  const pills = [];
  pills.push(`<span class="pill ${s.sandbox.backend ? (s.sandbox.backend === "subprocess" ? "warn" : "ok") : "bad"}" title="${esc(s.sandbox.isolation)}">sandbox: ${esc(s.sandbox.backend || "none")}</span>`);
  pills.push(`<span class="pill ${s.model.provider === "mock" ? "warn" : "ok"}" title="${s.model.provider === "mock" ? "Deterministic mock: scripted competence only" : ""}">model: ${esc(s.model.provider)}:${esc(s.model.model)}</span>`);
  pills.push(`<span class="pill ${s.integrity.ok_at_startup ? "ok" : "bad"}">integrity: ${s.integrity.ok_at_startup ? "sealed" : "FAILED"}</span>`);
  pills.push(`<span class="pill ${s.worker_alive ? "ok" : "bad"}">worker: ${s.worker_alive ? "running" : "stopped"}</span>`);
  if (s.pending_approvals) pills.push(`<span class="pill warn">${s.pending_approvals} pending approval(s)</span>`);
  $("#pills").innerHTML = pills.join("");
  const banner = $("#banner");
  banner.classList.toggle("hidden", !s.emergency_stop);
  banner.textContent = s.emergency_stop ? `EMERGENCY STOP ENGAGED — ${s.emergency_stop}` : "";
}
$("#estop").addEventListener("click", async () => {
  const reason = prompt("Reason for emergency stop:", "operator emergency stop");
  if (reason === null) return;
  await post("/api/emergency-stop", { reason });
  refresh();
});

// -------------------------------------------------------------- command center
$("#objForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = ev.target;
  const lines = (v) => v.split("\n").map((s) => s.trim()).filter(Boolean);
  const inputs = {};
  for (const file of f.inputs.files) inputs[file.name] = await file.text();
  const budget = {};
  if (f.max_tool_calls.value) budget.max_tool_calls = +f.max_tool_calls.value;
  if (f.max_model_calls.value) budget.max_model_calls = +f.max_model_calls.value;
  const r = await post("/api/objectives", {
    description: f.description.value, success_criteria: lines(f.criteria.value),
    constraints: lines(f.constraints.value), priority: +f.priority.value || 5, budget, inputs,
  });
  f.reset();
  state.selected = r.id;
  refresh();
});

async function objAction(id, action) {
  let body = {};
  if (action === "resume") {
    const g = prompt("Optional guidance for the system (leave empty to just resume):", "");
    if (g === null) return;
    if (g) body.guidance = g;
  }
  if (action === "cancel" && !confirm("Cancel this objective?")) return;
  await post(`/api/objectives/${id}/${action}`, body);
  refresh();
}
window.objAction = objAction;
window.selectObj = (id) => { state.selected = id; refresh(); };

async function loadCommand() {
  const list = await api("/api/objectives");
  const actions = (o) => {
    const a = [];
    if (o.status === "pending") a.push("start");
    if (o.status === "active") a.push("pause");
    if (o.status === "paused" || o.status === "needs_human") a.push("resume");
    if (!["completed", "failed", "cancelled"].includes(o.status)) a.push("cancel");
    return a.map((x) => `<button class="small" onclick="objAction('${o.id}','${x}')">${x}</button>`).join(" ");
  };
  $("#objTable tbody").innerHTML = list.map((o) => `
    <tr class="${o.id === state.selected ? "sel" : ""}">
      <td><a onclick="selectObj('${o.id}')">${esc(o.title)}</a><div class="muted">${esc(o.id)}${o.status_reason ? " · " + esc(o.status_reason) : ""}</div></td>
      <td>${badge(o.status)}</td><td>${esc(o.phase)}</td>
      <td class="muted">${o.counters.tool_calls} tools · ${o.counters.model_calls} model</td>
      <td>${actions(o)}</td></tr>`).join("") || `<tr><td colspan="5" class="muted">No objectives yet.</td></tr>`;
  if (!state.selected && list.length) state.selected = list[0].id;
  if (state.selected) {
    const o = await api(`/api/objectives/${state.selected}`);
    $("#outputsFor").textContent = `— ${o.title}`;
    const ev = o.evaluation ? `<p>Verification: <b>${o.evaluation.passed}/${o.evaluation.total}</b> checks passed</p>
      <ul>${o.evaluation.results.map((r) => `<li class="${r.ok ? "s-completed" : "s-failed"}">${r.ok ? "✔" : "✘"} ${esc(r.description || r.kind)} <span class="muted">${esc(r.detail)}</span></li>`).join("")}</ul>` : "";
    const lessons = o.lessons ? `<p class="muted">Lessons: ${o.lessons.lessons.map(esc).join(" · ") || "none"}</p>` : "";
    $("#artifactList").innerHTML = ev + lessons + (o.artifacts.length ? `<table class="table">${o.artifacts.map((a) =>
      `<tr><td><a onclick="viewArtifact('${o.id}','${esc(a.path)}')">${esc(a.path)}</a></td><td class="muted">${a.size} B</td><td class="muted">${a.sha256.slice(0, 10)}</td></tr>`).join("")}</table>` : `<p class="muted">No artifacts.</p>`);
  }
}
window.viewArtifact = async (id, path) => {
  const res = await fetch(`/api/objectives/${id}/artifacts/${encodeURIComponent(path).replace(/%2F/g, "/")}`);
  $("#artifactView").textContent = await res.text();
  $("#artifactView").classList.remove("muted");
};

// -------------------------------------------------------------------- monitor
async function loadMonitor() {
  const list = await api("/api/objectives");
  const sel = $("#monSelect");
  const cur = state.selected || (list[0] && list[0].id);
  sel.innerHTML = list.map((o) => `<option value="${o.id}" ${o.id === cur ? "selected" : ""}>${esc(o.title)} (${o.status})</option>`).join("");
  if (!cur) return;
  const o = await api(`/api/objectives/${cur}`);
  $("#monStatus").innerHTML = `${badge(o.status)} phase <b>${esc(o.phase)}</b> ${o.status_reason ? `<span class="s-needs_human">— ${esc(o.status_reason)}</span>` : ""}`;
  const plan = o.plan && o.plan.plan;
  const version = o.plan ? o.plan.version : null;
  const tasks = o.tasks.filter((t) => t.plan_version === version);
  $("#monPlan").innerHTML = plan ? `<p>${esc(plan.rationale)}</p>
    ${plan.reuses_skills.length ? `<p>Reuses skills: <b>${plan.reuses_skills.map(esc).join(", ")}</b></p>` : ""}
    <table class="table"><tr><th>#</th><th>Task</th><th>Tool</th><th>Status</th><th>Attempts</th></tr>
    ${tasks.map((t) => `<tr><td>${esc(t.key)}</td><td>${esc(t.description)}${t.error ? `<div class="s-failed">${esc(t.error.slice(0, 200))}</div>` : ""}</td>
      <td><code>${esc(t.tool)}</code></td><td>${badge(t.status)}</td><td>${t.attempts}</td></tr>`).join("")}</table>
    <p class="muted">Plan version ${version}${o.tasks.length > tasks.length ? ` · ${o.tasks.length - tasks.length} superseded task(s) from earlier plans` : ""}</p>`
    : `<p class="muted">No plan yet.</p>`;
  const c = o.counters, l = o.limits;
  const bar = (label, used, max) => { const pct = Math.min(100, Math.round(100 * used / max));
    return `<div>${label}: <b>${used}</b> / ${max}</div><div class="bar ${pct > 75 ? "hot" : ""}"><div style="width:${pct}%"></div></div>`; };
  $("#monUsage").innerHTML = bar("Tool calls", c.tool_calls - c.tool_calls_base, l.max_tool_calls) +
    bar("Model calls", c.model_calls - c.model_calls_base, l.max_model_calls) +
    bar("Iterations", c.iterations - c.iterations_base, l.max_iterations) +
    bar("Active seconds", Math.round(c.active_seconds - c.seconds_base), l.max_wall_seconds) +
    `<div class="kv"><div>Tokens</div><div>${c.prompt_tokens} in / ${c.completion_tokens} out</div>
     <div>Errors / retries / replans</div><div>${c.errors} / ${c.retries} / ${c.replans}</div>
     <div>Human interventions</div><div>${c.human_interventions}</div></div>`;
  $("#monTimeline").innerHTML = o.timeline.map((e) => `<div class="ev"><span class="t">${esc(e.ts.slice(11, 23))}</span>
    <span class="e">${esc(e.event)}</span> <span class="muted">[${esc(e.actor)}]</span><div>${esc(e.summary)}</div></div>`).join("");
  $("#monTools").innerHTML = `<table class="table"><tr><th>Tool</th><th>Attempt</th><th>Result</th><th>ms</th></tr>${o.tool_executions.slice().reverse().map((x) =>
    `<tr><td><code>${esc(x.tool)}</code></td><td>${x.attempt}</td><td>${x.status !== "completed" ? badge(x.status) : x.ok ? badge("succeeded") : badge("failed") + `<div class="s-failed">${esc((x.error || "").slice(0, 160))}</div>`}</td><td>${x.duration_ms ?? ""}</td></tr>`).join("")}</table>`;
}
$("#monSelect").addEventListener("change", (e) => { state.selected = e.target.value; refresh(); });

// --------------------------------------------------------------------- memory
async function loadMemory() {
  const skills = await api("/api/skills");
  $("#skills").innerHTML = skills.length ? `<table class="table"><tr><th>Skill</th><th>Status</th><th>Capabilities</th><th>Limitations</th><th>Evidence</th><th>Use</th><th></th></tr>
    ${skills.map((s) => `<tr><td><b>${esc(s.name)}</b> v${s.version}<div class="muted">${esc(s.description)}</div><code>${esc(s.usage)}</code></td>
      <td>${badge(s.status)}</td><td>${s.capabilities.map(esc).join(", ")}</td><td>${s.limitations.map(esc).join(", ")}</td>
      <td class="muted">${esc((s.evidence.stdout || "").trim().slice(-80))}<br>${esc(s.evidence.backend || "")}</td>
      <td>${s.success_count}/${s.usage_count}</td>
      <td>${s.status === "proposed" ? `<button class="small primary" onclick="skillDecide('${s.id}','approve')">approve</button> <button class="small" onclick="skillDecide('${s.id}','reject')">reject</button>` : ""}</td></tr>`).join("")}</table>`
    : `<p class="muted">No skills yet.</p>`;
  const kind = $("#memKind").value, q = $("#memQ").value.trim();
  const params = new URLSearchParams(); if (kind) params.set("kind", kind); if (q) params.set("q", q);
  const mems = await api(`/api/memory?${params}`);
  $("#memories").innerHTML = mems.length ? `<table class="table"><tr><th>Kind</th><th>Title / content</th><th>Source</th><th>Trust</th><th>Validation</th><th>Created</th><th></th></tr>
    ${mems.map((m) => `<tr><td>${esc(m.kind)}</td><td><b>${esc(m.title)}</b><div class="muted">${esc(m.content.slice(0, 300))}</div></td>
      <td class="muted">${esc(m.source)}${m.objective_id ? `<br>${esc(m.objective_id)}` : ""}</td><td>${badge(m.trust)}${m.confidence != null ? ` <span class="muted">${m.confidence}</span>` : ""}</td>
      <td>${badge(m.validation_status)}</td><td class="muted">${esc(m.created_at.slice(0, 19))}</td>
      <td>${m.validation_status === "unvalidated" ? `<button class="small" onclick="memValidate('${m.id}','validated')">validate</button> <button class="small" onclick="memValidate('${m.id}','rejected')">reject</button>` : ""}</td></tr>`).join("")}</table>`
    : `<p class="muted">No memories match.</p>`;
}
window.skillDecide = async (id, d) => { await post(`/api/skills/${id}/${d}`, {}); refresh(); };
window.memValidate = async (id, s) => { await post(`/api/memory/${id}/validation`, { status: s }); refresh(); };
$("#memGo").addEventListener("click", () => refresh());
$("#prefAdd").addEventListener("click", async () => {
  const v = $("#prefText").value.trim(); if (!v) return;
  await post("/api/memory/preferences", { content: v }); $("#prefText").value = ""; refresh();
});

// ------------------------------------------------------------------ evolution
function renderFindings() {
  const f = state.findings;
  if (!f) return;
  const b = f.baseline.aggregate;
  $("#evoFindings").classList.remove("muted");
  $("#evoFindings").innerHTML = `<p>Baseline (protected suite): success ${b.success_rate * 100}% · ${b.checks_passed}/${b.checks_total} checks ·
    ${b.model_calls} model calls · ${b.tool_calls} tool calls · ${b.tokens} tokens · ${b.duration_s}s</p>` +
    (f.findings.length ? f.findings.map((x) => `<div class="ev"><b>${esc(x.title)}</b><div class="muted">${esc(x.evidence)}</div>
      <div>Suggested: <code>${esc(x.suggested_change.target_file)}</code> ← <code>${esc(JSON.stringify(x.suggested_change.change))}</code></div></div>`).join("")
      : `<p class="muted">No improvement opportunities found in the evidence.</p>`);
}
$("#evoAnalyze").addEventListener("click", async () => {
  $("#evoFindings").textContent = "Running baseline benchmark…";
  state.findings = await post("/api/evolution/analyze"); renderFindings();
});
$("#evoRun").addEventListener("click", async () => { await post("/api/evolution/experiments"); alert("Experiment started; results appear below when evaluation finishes."); refresh(); });
window.expDecide = async (id, d) => {
  if (d !== "reject" && !confirm(`${d} experiment ${id}? This changes the live system via git.`)) return;
  await post(`/api/evolution/experiments/${id}/${d}`, {}); refresh();
};
async function loadEvolution() {
  renderFindings();
  const appr = await api("/api/approvals?status=pending");
  $("#approvals").innerHTML = appr.length ? `<table class="table">${appr.map((a) => `<tr><td>${esc(a.kind)}</td><td>${esc(a.summary)}</td><td class="muted">${esc(a.requested_by)} · ${esc(a.requested_at.slice(0, 19))}</td></tr>`).join("")}</table>
    <p class="muted">Decide skills in Memory Library and experiments below.</p>` : `<p class="muted">Nothing awaiting approval.</p>`;
  const exps = await api("/api/evolution/experiments");
  $("#experiments").innerHTML = exps.length ? exps.map((e) => {
    const cmp = e.comparison;
    const deltas = cmp ? `<table class="table"><tr><th>Metric</th><th>Baseline</th><th>Candidate</th><th>Δ%</th></tr>${Object.entries(cmp.deltas).map(([k, v]) =>
      `<tr><td>${esc(k)}</td><td>${v.baseline}</td><td>${v.candidate}</td><td class="${v.change_pct < 0 ? "s-completed" : v.change_pct > 0 ? "s-needs_human" : ""}">${v.change_pct}</td></tr>`).join("")}</table>` : "";
    const btns = e.status === "awaiting_approval" ? `<button class="primary small" onclick="expDecide('${e.id}','approve')">approve &amp; promote</button> <button class="small" onclick="expDecide('${e.id}','reject')">reject</button>`
      : e.status === "promoted" ? `<button class="small" onclick="expDecide('${e.id}','rollback')">rollback</button>` : "";
    return `<div class="card"><div class="row"><b>${esc(e.title)}</b> ${badge(e.status)} <span class="muted">${esc(e.id)}</span><span class="spacer"></span>${btns}</div>
      <p class="muted">${esc(e.proposal.rationale)}</p>
      <p>Change: <code>${esc(e.proposal.target_file)}</code> ← <code>${esc(JSON.stringify(e.proposal.change))}</code></p>
      ${cmp ? `<p>Recommendation: <b>${esc(cmp.recommendation)}</b> — ${esc(cmp.reason)}</p>${deltas}<details><summary>diff</summary><pre class="pre">${esc(cmp.diff)}</pre></details>` : ""}
      ${cmp && cmp.limitation ? `<p class="s-needs_human">⚠ ${esc(cmp.limitation)}</p>` : ""}
      ${e.error ? `<p class="s-failed">${esc(e.error)}</p>` : ""}${e.merge_commit ? `<p class="muted">merge commit ${esc(e.merge_commit)}</p>` : ""}</div>`;
  }).join("") : `<p class="muted">No experiments yet.</p>`;
}

// ------------------------------------------------------------------- settings
$("#token").value = localStorage.getItem("prometheus.token") || "";
$("#tokenSave").addEventListener("click", () => { localStorage.setItem("prometheus.token", $("#token").value.trim()); alert("Token saved in this browser."); });
$("#modelSave").addEventListener("click", async () => { await post("/api/settings/model", { provider: $("#provider").value, model: $("#modelName").value || null }); refresh(); });
$("#clearStop").addEventListener("click", async () => { await post("/api/emergency-stop/clear"); refresh(); });
async function loadSettings() {
  const s = await api("/api/settings");
  $("#modelNow").textContent = `Current: ${s.model.provider}:${s.model.model}` + (s.model.provider === "mock" ? " — deterministic mock (scripted competence; not intelligence)" : "");
  $("#governance").textContent = JSON.stringify(s.governance, null, 2);
  $("#tools").innerHTML = `<p class="muted">Sandbox: <b>${esc(s.sandbox.backend || "none")}</b> — ${esc(s.sandbox.isolation)}</p><table class="table"><tr><th>Tool</th><th>Enabled</th><th>Idempotent</th><th>Description</th></tr>${s.tools.map((t) =>
    `<tr><td><code>${esc(t.name)}</code></td><td>${t.enabled ? badge("approved") : badge("rejected")}</td><td>${t.idempotent ? "yes" : "no"}</td><td class="muted">${esc(t.description)}</td></tr>`).join("")}</table>
    <h2>Active workflow</h2><pre class="pre">${esc(JSON.stringify(s.workflow, null, 2))}</pre>`;
  const m = await api("/api/metrics");
  $("#metrics").innerHTML = `<div class="kv"><div>Objectives</div><div>${m.objectives.total} (completion rate ${m.objectives.completion_rate ?? "—"})</div>
    <div>By status</div><div>${Object.entries(m.objectives.by_status).map(([k, v]) => `${badge(k)} ${v}`).join(" ")}</div>
    <div>Avg model calls / completed</div><div>${m.avg_model_calls_per_completed ?? "—"}</div>
    <div>Avg tool calls / completed</div><div>${m.avg_tool_calls_per_completed ?? "—"}</div>
    <div>Errors / retries / replans</div><div>${m.errors} / ${m.retries} / ${m.replans}</div>
    <div>Human interventions</div><div>${m.human_interventions}</div></div>
    <h2 style="margin-top:12px">Tool reliability</h2><table class="table"><tr><th>Tool</th><th>Calls</th><th>Reliability</th><th>Avg ms</th></tr>${m.tools.map((t) => `<tr><td><code>${esc(t.tool)}</code></td><td>${t.calls}</td><td>${t.reliability}</td><td>${t.avg_ms}</td></tr>`).join("")}</table>`;
}

// --------------------------------------------------------------------- loop
let busy = false;
async function refresh() {
  if (busy) return; busy = true;
  try {
    await loadStatus();
    if (state.view === "command") await loadCommand();
    if (state.view === "monitor") await loadMonitor();
    if (state.view === "memory") await loadMemory();
    if (state.view === "evolution") await loadEvolution();
    if (state.view === "settings") await loadSettings();
  } catch (e) { console.error(e); } finally { busy = false; }
}
refresh();
setInterval(() => { if (["command", "monitor"].includes(state.view) || document.hasFocus()) refresh(); }, 2500);
