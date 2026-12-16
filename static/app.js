"use strict";
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const j = async (url, opt) => {
  const r = await fetch(url, opt);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(body.detail ? JSON.stringify(body.detail) : r.statusText), { status: r.status });
  return body;
};
const badge = { yes: '<span class="badge live">yes</span>', no: '<span class="badge no">no</span>', partial: '<span class="badge syn">partial</span>' };
let sandbox = null; // { token, athlete_ids, rubric_ids } - kept in memory only

// ---------- status bar ----------
j("/api/public/status").then((s) => {
  $("statusbar").innerHTML = `Database: PostgreSQL ${esc(s.postgres)} · pgvector ${esc(s.pgvector)} · schema revision ${esc(s.migration_revision)} · ${s.live_sandboxes}/${s.sandbox_cap} sandboxes in use · embedding model <code>${esc(s.embedding_model)}</code>`;
  $("sample").innerHTML = Object.entries(s.samples).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join("");
}).catch(() => { $("statusbar").textContent = "The database didn't answer. The free tier may be waking up; reload in a minute."; });

// ---------- status matrix + competency map + evidence ----------
j("/api/public/evidence").then((ev) => {
  const sm = ev.files["status_matrix.json"];
  if (sm) {
    $("matrix").innerHTML = `<table><thead><tr><th>Capability</th><th>Priority</th><th>Implemented</th><th>Tested</th><th>Deployed</th><th>Notes and limits</th></tr></thead><tbody>` +
      sm.rows.map((r) => `<tr><td>${esc(r.capability)}</td><td>${esc(r.priority)}</td><td>${badge[r.implemented]}</td><td>${badge[r.tested]}</td><td>${badge[r.deployed]}</td><td>${esc(r.notes)}</td></tr>`).join("") + `</tbody></table><p class="small muted">${esc(sm.generated_note)}</p>`;
  }
  const runs = ev.database_runs.filter((r) => r.kind === "benchmark");
  const bm = (runs[0] && runs[0].result) || null;
  const tr = ev.files["test_results.json"];
  let h = "";
  if (tr) {
    h += `<h3>Test results</h3><dl class="kv"><dt>Total</dt><dd>${tr.passed} passed, ${tr.failed} failed (${esc(tr.run_at)})</dd><dt>Database</dt><dd>${esc(tr.environment.postgres)} with pgvector ${esc(tr.environment.pgvector)}, tests run as the non-owner role <code>praxis_app</code></dd><dt>Suites</dt><dd>${tr.suites.map((s) => `${esc(s.name)}: ${s.passed}`).join(" · ")}</dd><dt>Repeat runs</dt><dd>${esc(tr.stability)}</dd></dl>`;
    h += `<h3>Mutation check</h3><p class="small">Break the code on purpose and confirm the tests notice.</p><table><tr><th>Change</th><th>Result</th></tr>${tr.mutations.map((m) => `<tr><td>${esc(m.change)}</td><td>${esc(m.result)}</td></tr>`).join("")}</table>`;
  } else h += "<p>No test results file is published yet.</p>";
  if (bm) {
    const r = bm.relational, v = bm.vector, e = bm.environment;
    const plan = (x) => (x.plan.find((l) => /Scan/.test(l)) || "").trim().replace(/\s*\(cost.*$/, "");
    h += `<h3>Index before and after <span class="badge syn">Synthetic data</span></h3><p class="small">${r.rows.toLocaleString()} rows, ${r.rows_matching_predicate} match the predicate, ${bm.runs_per_measurement} timed runs each (median). Table ${esc(r.table_size)}, index ${esc(r.index_size)}.</p>
<table><tr><th>Query</th><th>Before index</th><th>After index</th><th>Change</th></tr>
<tr><td>Latest 30 for one athlete and metric</td><td>${r.before_index.recent_30.median_ms} ms<br><span class="small muted">${esc(plan(r.before_index.recent_30))}</span></td><td>${r.after_index.recent_30.median_ms} ms<br><span class="small muted">${esc(plan(r.after_index.recent_30))}</span></td><td>${r.speedup_recent_30}× faster</td></tr>
<tr><td>Monthly average with window function</td><td>${r.before_index.monthly_window.median_ms} ms</td><td>${r.after_index.monthly_window.median_ms} ms</td><td>${r.speedup_monthly_window}× faster</td></tr></table>
<h3>pgvector: exact scan vs HNSW <span class="badge syn">Synthetic data</span></h3><p class="small">${v.vectors.toLocaleString()} random ${v.dimensions}-dimension vectors. ${esc(v.data)}.</p>
<table><tr><th>Exact scan</th><th>HNSW</th><th>Recall@5 vs exact, by <code>ef_search</code></th><th>Build</th></tr><tr><td>${v.exact_scan.median_ms} ms</td><td>${v.hnsw.median_ms} ms (${v.speedup}× faster)</td><td>${Object.entries(v.recall_at_5_vs_exact_over_20_queries_by_ef_search).map(([k, x]) => `${k}: ${x}`).join(" · ")}</td><td>${v.hnsw_build_s} s</td></tr></table>
<p class="small muted">Environment: PostgreSQL ${esc(e.postgres)}, pgvector ${esc(e.pgvector)}, ${e.cpu_count} CPUs, shared_buffers ${esc(e.shared_buffers)}. ${esc(e.note)} Recall is low because random vectors are the hardest case for approximate search.</p>
<p class="small">Full plans: <a href="/source/docs/evidence/benchmark.json">benchmark.json</a>.</p>`;
  } else h += "<p>No benchmark has been recorded in this database yet.</p>";
  $("benchout").innerHTML = h;
}).catch((e) => { $("matrix").textContent = "Couldn't load evidence: " + e.message; });

fetch("/source/docs/evidence/competency_map.json").then((r) => r.json()).then((m) => {
  const link = (x) => `<a href="/source/${esc(x.path)}">${esc(x.label)}</a>`;
  $("competency").innerHTML = `<table><thead><tr><th>Skill</th><th>Code</th><th>Tests and measured results</th><th>Limits</th></tr></thead><tbody>` +
    m.skills.map((s) => `<tr><td><b>${esc(s.skill)}</b></td><td>${s.code.map(link).join("<br>")}</td><td>${s.evidence.map(link).join("<br>")}</td><td class="small">${esc(s.limits)}</td></tr>`).join("") + "</tbody></table>";
}).catch(() => { $("competency").textContent = "Couldn't load the competency map."; });

// ---------- SQL lab ----------
let catalog = [];
j("/api/public/sql").then((c) => {
  catalog = c;
  $("sqlname").innerHTML = c.map((q) => `<option value="${esc(q.name)}">${esc(q.title)}</option>`).join("");
  pickQuery();
});
function pickQuery() {
  const q = catalog.find((x) => x.name === $("sqlname").value); if (!q) return;
  $("sqlexplain").textContent = q.explains; $("sqltext").textContent = q.sql;
  const inputs = { athlete_id: '<label>athlete_id <select id="p_athlete_id"><option value="2">2 (golf, 6 sessions)</option><option value="1">1 (culinary)</option></select></label>',
    rubric_id: '<label>rubric_id <select id="p_rubric_id"><option value="1">1 culinary v1</option><option value="2">2 golf v1</option></select></label>',
    query: '<label>query <input id="p_query" maxlength="300" value="golden brown crust evenness"></label>' };
  $("sqlparams").innerHTML = q.params.map((p) => inputs[p]).join(" ");
}
$("sqlname").addEventListener("change", pickQuery);
$("sqlrun").addEventListener("click", async () => {
  const q = catalog.find((x) => x.name === $("sqlname").value); const p = new URLSearchParams();
  q.params.forEach((n) => p.set(n, $("p_" + n).value)); if ($("sqlplan").checked) p.set("plan", "true");
  $("sqlrun").disabled = true;
  try {
    const r = await j(`/api/public/sql/${q.name}?${p}`);
    const cols = r.rows[0] ? Object.keys(r.rows[0]) : [];
    $("sqlrows").innerHTML = r.rows.length ? `<table><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>${r.rows.map((row) => `<tr>${cols.map((c) => `<td>${esc(row[c] === null ? "null" : typeof row[c] === "object" ? JSON.stringify(row[c]) : row[c])}</td>`).join("")}</tr>`).join("")}</table><p class="small muted">${r.rows.length} rows in ${r.elapsed_ms} ms. ${esc(r.scope)}.</p>` : "No rows.";
    $("sqlplanout").textContent = r.plan ? r.plan.join("\n") : "Plan not requested.";
  } catch (e) { $("sqlrows").textContent = "Error: " + e.message; } finally { $("sqlrun").disabled = false; }
});

// ---------- sandbox + culinary ----------
const H = () => ({ "X-Demo-Session": sandbox.token, "Content-Type": "application/json" });
const rk = () => "web-" + crypto.randomUUID();
$("startsb").addEventListener("click", async () => {
  $("startsb").disabled = true;
  try {
    const s = await j("/api/public/demo-session", { method: "POST" });
    sandbox = s;
    $("sbinfo").textContent = `Sandbox ready. ${s.actions_allowed} actions, expires in ${s.expires_in_minutes} minutes. Token held in this tab's memory only.`;
    ["sample", "runsample", "idem", "isol"].forEach((i) => ($(i).disabled = false));
  } catch (e) { $("sbinfo").textContent = "Couldn't start a sandbox: " + e.message; $("startsb").disabled = false; }
});
let lastKey = null, lastBody = null;
$("runsample").addEventListener("click", async () => {
  $("runsample").disabled = true; $("draftout").innerHTML = "Submitting…";
  try {
    lastKey = rk(); lastBody = { rubric_id: sandbox.rubric_ids.culinary, athlete_id: sandbox.athlete_ids[0], request_key: lastKey, sample: $("sample").value };
    const sub = await j("/v1/submissions", { method: "POST", headers: H(), body: JSON.stringify(lastBody) });
    let job; for (let i = 0; i < 60; i++) { job = await j(`/v1/jobs/${sub.job.id}`, { headers: H() }); if (["done", "failed"].includes(job.status)) break; await new Promise((r) => setTimeout(r, 500)); }
    if (job.status !== "done") throw new Error("Job " + job.status + ": " + (job.error || "timed out"));
    renderAssessment(job.result.assessment_id);
  } catch (e) { $("draftout").innerHTML = `<div class="note">${esc(e.message)}</div>`; } finally { $("runsample").disabled = false; }
});
async function renderAssessment(id) {
  const a = await j(`/v1/assessments/${id}`, { headers: H() }); const d = a.ai_draft;
  let h = `<div class="card"><b>Machine draft</b> <span class="badge ${a.status === "draft" ? "syn" : "live"}">${esc(a.status)}</span> ${a.abstained ? '<span class="badge no">abstained</span>' : ""}<p class="small muted">${esc(d.notice)} Observer: ${esc(d.observer.name)} (${esc(d.observer.kind)}). Input: synthetic image <code>${esc(d.input.sample)}</code>.</p>`;
  h += a.abstained ? `<p><b>Abstained:</b> ${esc(d.abstain_reason)}</p>` : `<table><tr><th>Criterion</th><th>Finding</th><th>Evidence</th><th>Note</th></tr>${d.observations.map((o) => `<tr><td><code>${esc(o.criterion_source_id)}</code></td><td>${esc(o.finding)}</td><td>${o.evidence.map((e) => `${esc(e.name)}=${e.value}`).join(", ")}</td><td>${esc(o.note)}</td></tr>`).join("")}</table>`;
  h += `<p class="small">Retrieved criteria (pgvector, rubric v1): ${d.retrieved_source_ids.map((x) => `<code>${esc(x)}</code>`).join(", ")}</p><details><summary>Raw measurements</summary><pre>${esc(JSON.stringify(d.measurements, null, 2))}</pre></details>`;
  if (a.status === "draft") h += `<div class="row"><input id="notes" maxlength="300" placeholder="Coach notes" value="Reviewed in sandbox."><button id="approve">Approve as coach</button><button class="alt" id="reject">Reject</button></div>`;
  else h += `<p><b>Coach decision:</b> ${esc(a.decision)}. ${esc(a.notes)} <span class="small muted">The original draft is stored unchanged next to the final version.</span></p>`;
  $("draftout").innerHTML = h + "</div>";
  ["approve", "reject"].forEach((b) => $(b) && $(b).addEventListener("click", async () => {
    try { await j(`/v1/assessments/${id}/review`, { method: "POST", headers: H(), body: JSON.stringify({ decision: b === "approve" ? "approved" : "rejected", notes: $("notes").value || "ok" }) }); renderAssessment(id); }
    catch (e) { $("draftout").insertAdjacentHTML("beforeend", `<div class="note">${esc(e.message)}</div>`); }
  }));
}
$("idem").addEventListener("click", async () => {
  if (!lastBody) { $("flowout").textContent = "Submit a test image first (Culinary section)."; return; }
  const a = await j("/v1/submissions", { method: "POST", headers: H(), body: JSON.stringify(lastBody) });
  let c; try { c = await j("/v1/submissions", { method: "POST", headers: H(), body: JSON.stringify({ ...lastBody, sample: lastBody.sample === "pale" ? "patchy" : "pale" }) }); } catch (e) { c = { status: e.status, detail: e.message }; }
  $("flowout").textContent = `Same key, same body:  created=${a.created}, submission id=${a.submission.id} (the original row)\nSame key, different body: HTTP ${c.status} ${c.detail}`;
});
$("isol").addEventListener("click", async () => {
  const other = await j("/api/public/demo-session", { method: "POST" }).catch((e) => null);
  if (!other) { $("flowout").textContent = "Couldn't create a second sandbox (rate limit or capacity)."; return; }
  const mine = await j("/v1/athletes", { headers: H() });
  const r = await fetch("/v1/athletes", { headers: { "X-Demo-Session": other.token } }); const theirs = await r.json();
  const sneaky = await fetch("/v1/submissions", { method: "POST", headers: { "X-Demo-Session": other.token, "Content-Type": "application/json" }, body: JSON.stringify({ rubric_id: 1, athlete_id: mine[0].id, request_key: rk() }) });
  $("flowout").textContent = `Your athlete ids:        ${mine.map((x) => x.id).join(", ")}\nSecond sandbox sees:     ${theirs.map((x) => x.id).join(", ")}   (different organization)\nSecond sandbox submits for your athlete id ${mine[0].id}: HTTP ${sneaky.status} (row-level security hides it)`;
});

// ---------- motion chart ----------
fetch("/static/media/synthetic_metrics.json").then((r) => r.json()).then((m) => {
  const pts = m.records.filter((r) => r.metric === "left_elbow"); const W = 860, Ht = 200, mx = Math.max(...m.records.map((r) => r.timestamp_ms));
  const x = (t) => 40 + (t / mx) * (W - 60), y = (v) => Ht - 28 - ((v - 40) / 120) * (Ht - 50);
  let segs = [], cur = [];
  pts.forEach((p, i) => { if (i && p.timestamp_ms - pts[i - 1].timestamp_ms > 60) { segs.push(cur); cur = []; } cur.push(p); }); segs.push(cur);
  const paths = segs.map((s) => `<polyline fill="none" stroke="#0f766e" stroke-width="2" points="${s.map((p) => `${x(p.timestamp_ms).toFixed(1)},${y(p.value).toFixed(1)}`).join(" ")}"/>`).join("");
  $("chart").innerHTML = `<svg viewBox="0 0 ${W} ${Ht}" style="width:100%;background:#fff;border:1px solid #dde5e2;border-radius:10px" role="img" aria-label="Left elbow angle in degrees over time, with a gap where the wrist is occluded">${[60, 100, 140].map((v) => `<line x1="40" x2="${W - 20}" y1="${y(v)}" y2="${y(v)}" stroke="#e5ece9"/><text x="4" y="${y(v) + 4}" font-size="11" fill="#5a6f6c">${v}°</text>`).join("")}${paths}<text x="${W / 2}" y="${Ht - 6}" font-size="11" text-anchor="middle" fill="#5a6f6c">time (ms) — the break in the line is scripted occlusion, not interpolated</text></svg><p class="small muted">${pts.length} measurements of ${m.video.frames} frames. Coverage: ${Object.entries(m.coverage).map(([k, v]) => `${k} ${(v * 100).toFixed(0)}%`).join(", ")}. Source: <code>${esc(m.provenance.kind)}</code>.</p>`;
});

// ---------- tiny, safe markdown renderer for the docs ----------
function md(src) {
  const inline = (t) => esc(t).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>").replace(/\[([^\]]+)\]\((\/[^)\s]+|https:\/\/[^)\s]+)\)/g, '<a href="$2">$1</a>');
  const out = []; let list = false, tbl = [];
  const flushT = () => { if (tbl.length) { const rows = tbl.filter((r) => !/^\|\s*-/.test(r)).map((r) => r.replace(/^\||\|$/g, "").split("|").map((c) => c.trim())); out.push(`<div class="scroll"><table><tr>${rows[0].map((c) => `<th>${inline(c)}</th>`).join("")}</tr>${rows.slice(1).map((r) => `<tr>${r.map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`).join("")}</table></div>`); tbl = []; } };
  for (const line of src.split("\n")) {
    if (line.startsWith("|")) { tbl.push(line); continue; } flushT();
    if (/^- /.test(line)) { if (!list) { out.push("<ul>"); list = true; } out.push(`<li>${inline(line.slice(2))}</li>`); continue; }
    if (list) { out.push("</ul>"); list = false; }
    const h = line.match(/^(#{1,3}) (.*)/); if (h) out.push(`<h${h[1].length + 1}>${inline(h[2])}</h${h[1].length + 1}>`); else if (line.trim()) out.push(`<p>${inline(line)}</p>`);
  }
  flushT(); if (list) out.push("</ul>"); return out.join("\n");
}
[["md-one", "ONE_PAGER.md"], ["md-walk", "WALKTHROUGH.md"]].forEach(([id, f]) => fetch(`/source/docs/${f}`).then((r) => r.text()).then((t) => ($(id).innerHTML = md(t))).catch(() => ($(id).textContent = "Couldn't load " + f)));
