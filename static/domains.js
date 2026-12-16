/* Officiate (gymnastics) and Automotive: two applications of the same engine.
   Loaded before app.js. It uses app.js helpers (once, sb, ensureSandbox, draftHtml, badge, esc, fmt, $, cleanup, logBox) only when a page runs. */

// ---------------------------------------------------------------- shared pieces
const DOMAIN_COPY = {
  gymnastics: { label: "Officiate", noun: "official", subject: "athlete" },
  automotive: { label: "Automotive", noun: "engineer", subject: "test article" },
};
const KIND_COL = { machine: "#6ee7de", reviewer: "#fbbf24" };
const kindLabel = (k) => String(k).replace(/_/g, " ");
const msText = (ms) => `${(ms / 1000).toFixed(2)} s`;

/* One clock for several synchronised videos and any number of painters. */
function player({ vids, fps, durMs, paint, ids }) {
  const [v1] = vids; let dragging = false, raf = 0, alive = true;
  const seekEl = $(ids.seek), clock = $(ids.clock), pp = $(ids.pp);
  vids.forEach((v) => (v.playbackRate = 0.5));
  const step = 1000 / fps;
  const seek = (ms) => { vids.forEach((v) => (v.currentTime = Math.max(0, Math.min(durMs, ms)) / 1000)); draw(); };
  const draw = () => {
    const ms = Math.round(v1.currentTime * 1000), fi = Math.round(v1.currentTime * fps);
    if (!dragging) seekEl.value = ms;
    clock.textContent = `${ms} ms · frame ${fi}`;
    paint(ms, fi);
  };
  const label = () => (pp.textContent = v1.paused ? "Play" : "Pause");
  const tick = () => { if (!alive) return; if (!v1.paused) vids.slice(1).forEach((v) => { if (Math.abs(v.currentTime - v1.currentTime) > 0.12) v.currentTime = v1.currentTime; }); draw(); raf = requestAnimationFrame(tick); };
  pp.onclick = () => { if (v1.paused) { if (v1.ended) seek(0); vids.forEach((v) => { v.currentTime = v1.currentTime; v.play(); }); } else { vids.forEach((v) => v.pause()); vids.slice(1).forEach((v) => (v.currentTime = v1.currentTime)); } label(); };
  v1.onended = () => { vids.forEach((v) => v.pause()); label(); };
  $(ids.back).onclick = () => { vids.forEach((v) => v.pause()); seek(v1.currentTime * 1000 - step); label(); };
  $(ids.fwd).onclick = () => { vids.forEach((v) => v.pause()); seek(v1.currentTime * 1000 + step); label(); };
  seekEl.oninput = (e) => { dragging = true; seek(+e.target.value); }; seekEl.onchange = () => (dragging = false);
  $(ids.spd).onchange = (e) => vids.forEach((v) => (v.playbackRate = +e.target.value));
  const fsBtn = $(ids.fs), host = $(ids.stage); fsBtn.hidden = !document.fullscreenEnabled;
  fsBtn.onclick = () => { if (document.fullscreenElement) document.exitFullscreen(); else host.requestFullscreen().catch(() => {}); };
  tick();
  return { seek, now: () => Math.round(v1.currentTime * 1000), stop: () => { alive = false; cancelAnimationFrame(raf); vids.forEach((v) => v.pause()); } };
}
const controlsHtml = (durMs, fps, p = "") => `<div class="ctrl"><button id="${p}pp" class="sm" type="button" aria-label="Play or pause the videos">Play</button><button id="${p}back" class="alt sm" type="button" aria-label="Back one frame">◀ frame</button><button id="${p}fwd" class="alt sm" type="button" aria-label="Forward one frame">frame ▶</button>
<input id="${p}seek" type="range" min="0" max="${durMs}" value="0" step="1" aria-label="Time in milliseconds"><span class="mono" id="${p}clock">0 ms · frame 0</span>
<label>Speed <select id="${p}spd"><option value="0.25">0.25×</option><option value="0.5" selected>0.5×</option><option value="1">1×</option></select></label><button id="${p}fs" class="alt sm" type="button" aria-label="Full screen analysis">Full screen</button></div>`;
const ctrlIds = (p = "") => ({ pp: p + "pp", back: p + "back", fwd: p + "fwd", seek: p + "seek", clock: p + "clock", spd: p + "spd", fs: p + "fs", stage: "stage" });

/* A generic time-series chart. Series with null values break the line; nothing is interpolated. */
function lineChart({ id, label, tmax, series, fmtY = (v) => String(Math.round(v)), lo, hi, h = 230, marks = [] }) {
  const W = 900, x = (t) => 52 + (t / tmax) * (W - 70);
  const all = series.flatMap((s) => s.pts.map((p) => p.v)).filter((v) => v != null);
  if (!all.length) return `<div class="note">Nothing was measured for this series.</div>`;
  lo = lo ?? Math.min(...all); hi = hi ?? Math.max(...all); if (hi === lo) { hi += 1; lo -= 1; }
  const pad = (hi - lo) * 0.06; lo -= pad; hi += pad;
  const y = (v) => h - 30 - ((v - lo) / (hi - lo)) * (h - 48);
  const ticks = Array.from({ length: 5 }, (_, i) => lo + ((hi - lo) * i) / 4);
  const path = (s) => { const segs = []; let cur = []; s.pts.forEach((p) => { if (p.v == null) { if (cur.length) segs.push(cur); cur = []; } else cur.push(p); }); if (cur.length) segs.push(cur);
    return segs.map((g) => (g.length === 1 ? `<circle cx="${x(g[0].t).toFixed(1)}" cy="${y(g[0].v).toFixed(1)}" r="2.4" fill="${s.color}"/>` : `<polyline fill="none" stroke="${s.color}" stroke-width="${s.w || 2.2}" ${s.dash ? `stroke-dasharray="${s.dash}"` : ""} ${s.op ? `opacity="${s.op}"` : ""} stroke-linejoin="round" points="${g.map((p) => `${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ")}"/>`)).join(""); };
  return `<svg class="chart seekable" id="${id}" data-tmax="${tmax}" viewBox="0 0 ${W} ${h}" role="img" aria-label="${esc(label)}. Click to jump to that moment.">
${ticks.map((v) => `<line x1="52" x2="${W - 18}" y1="${y(v)}" y2="${y(v)}" stroke="#27414d"/><text x="46" y="${y(v) + 4}" text-anchor="end">${esc(fmtY(v))}</text>`).join("")}
${[0, 0.25, 0.5, 0.75, 1].map((f) => `<text x="${x(f * tmax)}" y="${h - 8}" text-anchor="middle">${((f * tmax) / 1000).toFixed(1)} s</text>`).join("")}
${marks.map((m) => `<line x1="${x(m.t)}" x2="${x(m.t)}" y1="8" y2="${h - 28}" stroke="${m.color || "#fb7185"}" stroke-dasharray="3 4" opacity=".8"><title>${esc(m.title)}</title></line>`).join("")}
${series.map(path).join("")}<line class="ph" x1="52" x2="52" y1="8" y2="${h - 28}" stroke="#fbbf24" stroke-width="2"/></svg>
<div class="chartkey small">${series.map((s) => `<span><i style="background:${s.color}"></i>${esc(s.name)}</span>`).join("")}</div>`;
}
function wireCharts(root, seek, tmaxOf) {
  root.querySelectorAll("svg.seekable").forEach((svg) => (svg.onclick = (e) => { const r = svg.getBoundingClientRect(), px = ((e.clientX - r.left) / r.width) * 900; seek(Math.max(0, Math.min(+svg.dataset.tmax, ((px - 52) / 830) * +svg.dataset.tmax))); }));
}
function movePlayheads(root, ms) {
  root.querySelectorAll("svg.seekable").forEach((svg) => { const ph = svg.querySelector(".ph"); if (!ph) return; const px = 52 + (Math.min(ms, +svg.dataset.tmax) / +svg.dataset.tmax) * 830; ph.setAttribute("x1", px); ph.setAttribute("x2", px); });
}

/* Evidence timeline: markers along the clip and a list the reviewer can jump from. */
function timelineHtml(events, durMs) {
  const W = 900, x = (t) => 12 + (t / durMs) * (W - 24);
  const rows = events.map((e, i) => `<li><button type="button" class="plain evjump" data-t="${e.timestamp_ms}"><span class="mono">${msText(e.timestamp_ms)}</span> <b>${esc(kindLabel(e.kind))}</b> ${e.source === "reviewer" ? badge("syn", "reviewer note") : ""}</button>
<span class="small">${esc(e.detail)}</span> <span class="small muted">${e.confidence == null ? "A person's note: no score." : `${esc(e.method)}; confidence ${fmt(Number(e.confidence), 2)}.`}</span></li>`).join("");
  return `<svg class="tl seekable" data-tmax="${durMs}" viewBox="0 0 ${W} 46" role="img" aria-label="Evidence timeline with ${events.length} observations. Click to jump."><line x1="12" x2="${W - 12}" y1="26" y2="26" stroke="#3b5d6b" stroke-width="2"/>
${events.map((e) => `<line x1="${x(e.timestamp_ms)}" x2="${x(e.timestamp_ms)}" y1="12" y2="40" stroke="${KIND_COL[e.source || "machine"]}" stroke-width="3"><title>${esc(kindLabel(e.kind))} at ${msText(e.timestamp_ms)}</title></line>`).join("")}
<line class="ph" x1="12" x2="12" y1="4" y2="44" stroke="#fbbf24" stroke-width="2"/></svg>
<ol class="evlist">${rows || "<li>No observation was detected in this clip.</li>"}</ol>`;
}
function wireTimeline(root, seek) {
  root.querySelectorAll(".evjump").forEach((b) => (b.onclick = () => seek(+b.dataset.t)));
  root.querySelectorAll("svg.tl").forEach((svg) => (svg.onclick = (e) => { const r = svg.getBoundingClientRect(), px = ((e.clientX - r.left) / r.width) * 900; seek(Math.max(0, Math.min(+svg.dataset.tmax, ((px - 12) / 876) * +svg.dataset.tmax))); }));
}
const timelinePh = (root, ms) => root.querySelectorAll("svg.tl .ph").forEach((ph) => { const t = +ph.closest("svg").dataset.tmax, px = 12 + (Math.min(ms, t) / t) * 876; ph.setAttribute("x1", px); ph.setAttribute("x2", px); });

/* Human review against the real API, inside a private sandbox. */
function reviewPanel(host, { domain, clipId, clipTitle, subjectName, now, onEvents, durMs }) {
  const c = DOMAIN_COPY[domain];
  host.innerHTML = `<div class="card"><h3>${esc(c.noun[0].toUpperCase() + c.noun.slice(1))} review ${badge("live")}</h3>
<p class="small">Send this clip through the same <code>/v1</code> API a customer would use. It stores the measurements and timeline in PostgreSQL, retrieves ${esc(c.label)} criteria with pgvector, and writes a cited draft. Then you decide: add timestamped notes, approve or reject. The machine's draft is kept unchanged beside your decision.</p>
<div class="row"><button type="button" id="rv-go">Submit for ${esc(c.noun)} review</button><span class="small muted" id="rv-info">A private sandbox is created the first time you click. It holds only synthetic records and expires in two hours.</span></div><div id="rv-out"></div></div>`;
  let aid = null, athlete = null;
  const events = async () => { const ev = await sb("GET", `/v1/assessments/${aid}/events`); onEvents && onEvents(ev); return ev; };
  const render = async () => {
    const a = await sb("GET", `/v1/assessments/${aid}`); const ev = await events();
    const open = a.status === "draft";
    $("rv-out").innerHTML = `<div class="finding"><b>Assessment #${aid}</b> ${badge(open ? "syn" : "live", open ? "draft: awaiting your decision" : a.status)} ${a.abstained ? badge("no", "abstained") : ""}</div>
${draftHtml(a.ai_draft, a)}
<h4>Timeline stored in PostgreSQL <span class="small muted">(${ev.length} rows in <code>evidence_events</code>)</span></h4><p class="small muted">${ev.filter((e) => e.source === "machine").length} machine observations and ${ev.filter((e) => e.source === "reviewer").length} reviewer notes, in time order.</p>
${open ? `<div class="row"><label for="rv-note">Note at the current video time</label><input id="rv-note" maxlength="300" placeholder="What should be looked at here?" value=""><button type="button" class="alt" id="rv-add">Add note at <span id="rv-t">0.00 s</span></button></div>
<div class="row"><input id="rv-dec" maxlength="300" value="Reviewed the evidence timeline in the sandbox." aria-label="Decision notes"><button type="button" id="rv-ok">Approve</button><button type="button" class="alt" id="rv-no">Reject</button></div>` : `<p class="small">Annotations are closed once a decision exists. The database refuses them, not only the page.</p>`}`;
    if (!open) return;
    const tick = setInterval(() => { const el = document.getElementById("rv-t"); if (!el) return clearInterval(tick); el.textContent = msText(now()); }, 250);
    $("rv-add").onclick = async () => { const note = $("rv-note").value.trim(); if (!note) return $("rv-note").focus(); try { await sb("POST", `/v1/assessments/${aid}/annotations`, { timestamp_ms: now(), note }); await render(); } catch (e) { $("rv-out").insertAdjacentHTML("beforeend", `<div class="note warn">${esc(e.message)}</div>`); } };
    const decide = (d) => async () => { try { await sb("POST", `/v1/assessments/${aid}/review`, { decision: d, notes: $("rv-dec").value || "ok" }); await render(); } catch (e) { $("rv-out").insertAdjacentHTML("beforeend", `<div class="note warn">${esc(e.message)}</div>`); } };
    $("rv-ok").onclick = decide("approved"); $("rv-no").onclick = decide("rejected");
  };
  $("rv-go").onclick = async () => {
    $("rv-go").disabled = true;
    try {
      await ensureSandbox($("rv-info"));
      if (domain === "automotive") { athlete = athlete || (await sb("POST", "/v1/athletes", { name: subjectName })).id; } else athlete = sandbox.athlete_ids[0];
      const r = await sb("POST", "/v1/motion/sessions", { rubric_id: sandbox.rubric_ids[domain], athlete_id: athlete, clip_id: clipId, domain, request_key: rk() });
      aid = r.assessment_id; $("rv-info").textContent = `POST /v1/motion/sessions stored ${r.metrics_inserted} measurements and ${r.events_inserted} timeline events.`;
      await render();
    } catch (e) { $("rv-out").innerHTML = `<div class="note warn">${esc(e.message)}</div>`; $("rv-go").disabled = false; }
  };
}

async function criteriaPanel(domain, title) {
  const rows = await once(`/api/public/domains/${domain}/criteria`);
  return `<details class="tech"><summary>${esc(title)}: ${rows.length} demonstration criteria</summary>
<p class="small">These are stored in PostgreSQL and retrieved by pgvector similarity, scoped to this domain and rubric version (${esc(rows[0].rubric_title)}). They are written for Praxis. They are <b>not</b> official judging rules or certified safety standards.</p>
<dl class="kv">${rows.map((r) => `<dt>${esc(r.source_title)}<br><code>${esc(r.source_id)}</code></dt><dd>${esc(r.content)}</dd>`).join("")}</dl></details>`;
}
const engineStrip = (current) => `<div class="engine" aria-label="One engine, many applications"><b>One engine. Many applications. Human judgment at the center.</b>
<span>Same API, same PostgreSQL schema, same review transaction, same retrieval. Only the adapter and the criteria change.</span>
<a href="#/lab/domains">See the shared architecture</a></div>`;

// ---------------------------------------------------------------- Officiate
async function officiate(app) {
  let idx = null;
  try { idx = await once("/api/public/motion/gymnastics/clips"); } catch (e) { idx = null; }
  app.innerHTML = `<div class="room motion dom">
<div class="wrap">
<div class="room-head"><h1>Officiate</h1><p class="sub">Evidence for the official's eye.</p>
<p style="max-width:66ch">Praxis measures what a camera can show: joint angles, body line and timing. It lists each observation with a timestamp and a confidence. A qualified official looks, decides, and keeps final authority.</p></div>
${engineStrip("officiate")}
<div id="ostage">${idx ? `<div class="loading">Loading landmarks…</div>` : `<div class="note warn"><b>The gymnastics clip isn't published yet.</b> Nothing is shown rather than a placeholder.</div>`}</div>
<div id="orev"></div>
<div id="ocrit"></div>
</div>
${laSection()}
<div class="wrap" id="oprov"></div></div>`;
  let stop = () => {}; cleanup = () => stop();
  if (!idx || !idx.clips.length) return;
  const c = idx.clips[0];
  const [L, A, S] = await Promise.all([once(`${c.dir}/landmarks.json`), once(`${c.dir}/angles.json`), once(`${c.dir}/analysis.json`)]);
  const durMs = Math.round(c.seconds * 1000), fps = c.fps, events = (S.observations || []).map((o) => ({ ...o, source: "machine" }));
  const metrics = [...new Set(A.records.map((r) => r.metric))].sort();
  let metric = metrics.find((m) => /knee/.test(m) && (c.coverage[m] || 0) > 0.3) || metrics[0], extra = [];
  $("ostage").innerHTML = `<div class="analysis" id="stage">
<div class="theatre land">
<div class="pane"><span class="lbl">ORIGINAL</span><video id="v1" src="${c.dir}/source.mp4" muted playsinline preload="auto" aria-label="Original gymnastics clip"></video></div>
<div class="pane"><span class="lbl">ANNOTATED (MediaPipe landmarks)</span><video id="v2" src="${c.dir}/annotated.mp4" muted playsinline preload="auto" aria-label="The same clip with landmarks drawn by MediaPipe"></video></div>
<div class="pane span2"><span class="lbl">RECONSTRUCTED FROM LANDMARKS</span><canvas id="cv" width="960" height="540" role="img" aria-label="Skeleton reconstructed from the saved landmark coordinates, in sync with the video"></canvas></div></div>
${controlsHtml(durMs, fps)}
<div class="readout"><div><span class="rl" id="rlabel">Selected metric</span><b id="rvalue">–</b></div><div><span class="rl">Time</span><b id="rtime">0.00 s</b></div><div><span class="rl">Observations</span><b id="rcount">${events.length}</b></div></div></div>
<div class="legend2"><span>${badge("pre")} Landmarks, angles and the timeline were computed offline with MediaPipe Pose and are replayed here. The page never runs a model.</span></div>
<h2>Evidence timeline</h2><div id="otl">${timelineHtml(events, durMs)}</div>
<h2>Measurements</h2>
<div class="row"><label>Metric <select id="metric">${metrics.map((m) => `<option value="${m}" ${m === metric ? "selected" : ""}>${prettyPhase(m)}</option>`).join("")}</select></label><span class="small muted" id="cov"></span></div><div id="ochart"></div>
<p class="small muted">A break in the line means the landmark was hidden or below the confidence floor (${L.min_visibility}). Those frames are dropped, never interpolated. Angles are 2D, from one camera.</p>
<details><summary>Detection coverage by metric</summary><div class="scroll"><table><tr><th>Metric</th><th>Frames measured</th></tr>${Object.entries(c.coverage).map(([k, v]) => `<tr><td>${prettyPhase(k)}</td><td>${(v * 100).toFixed(0)}%</td></tr>`).join("")}</table></div></details>`;
  const v1 = $("v1"), v2 = $("v2"), ctx = $("cv").getContext("2d");
  const byMetric = {}; A.records.forEach((r) => (byMetric[r.metric] ||= []).push(r)); Object.values(byMetric).forEach((a) => a.sort((p, q) => p.t_ms - q.t_ms));
  const build = () => {
    $("rlabel").textContent = prettyPhase(metric);
    const pts = (byMetric[metric] || []).map((r) => ({ t: r.t_ms, v: r.value }));
    const gap = 90, withGaps = []; pts.forEach((p, i) => { if (i && p.t - pts[i - 1].t > gap) withGaps.push({ t: p.t - 1, v: null }); withGaps.push(p); });
    $("cov").textContent = `${pts.length} measurements in ${c.frames} frames (${(((c.coverage[metric] || 0)) * 100).toFixed(0)}% coverage)`;
    $("ochart").innerHTML = pts.length ? lineChart({ id: "oc", label: `${prettyPhase(metric)} in degrees over time`, tmax: durMs, series: [{ name: prettyPhase(metric), color: "#22d3ee", pts: withGaps }], fmtY: (v) => Math.round(v) + "°", marks: events.map((e) => ({ t: e.timestamp_ms, title: kindLabel(e.kind), color: "#fbbf24" })) }) : `<div class="note">This metric was never visible enough in this clip to measure.</div>`;
    wireCharts($("ochart"), P.seek);
  };
  const P = player({ vids: [v1, v2], fps, durMs, ids: ctrlIds(), paint: (ms, fi) => {
    drawSkeleton(ctx, L, Math.max(0, Math.min(L.frames.length - 1, fi)));
    const arr = byMetric[metric] || []; let best = null, bd = 1e9; for (const r of arr) { const d = Math.abs(r.t_ms - ms); if (d < bd) { bd = d; best = r; } else if (r.t_ms > ms) break; }
    $("rvalue").textContent = best && bd <= 1500 / fps ? `${best.value.toFixed(1)}°` : "not visible"; $("rtime").textContent = msText(ms);
    movePlayheads($("ochart"), ms); timelinePh($("otl"), ms);
  } });
  stop = P.stop;
  const showTl = () => { $("otl").innerHTML = timelineHtml([...events, ...extra].sort((a, b) => a.timestamp_ms - b.timestamp_ms), durMs); wireTimeline($("otl"), P.seek); $("rcount").textContent = events.length + extra.length; };
  $("metric").onchange = (e) => { metric = e.target.value; build(); };
  build(); showTl();
  reviewPanel($("orev"), { domain: "gymnastics", clipId: c.id, clipTitle: c.title, now: P.now, durMs, onEvents: (ev) => { extra = ev.filter((e) => e.source === "reviewer"); showTl(); } });
  $("ocrit").innerHTML = await criteriaPanel("gymnastics", "Review criteria");
  const lic = idx.license;
  $("oprov").innerHTML = `<details class="tech"><summary>Provenance, licence, method and limits</summary><div class="grid g2">
<div class="card"><h4>Footage</h4><dl class="kv"><dt>Clip</dt><dd><a href="${esc(c.page)}">${esc(c.title)}</a> (${esc(c.view)})</dd><dt>Creator</dt><dd><a href="${esc(lic.creator_url)}">${esc(lic.creator)}</a> on Pexels</dd><dt>Licence</dt><dd><a href="${esc(lic.url)}">${esc(lic.name)}</a>, checked ${esc(lic.checked_on)}. Attribution isn't required; it is given anyway.</dd><dt>Subject age</dt><dd>${esc(lic.subject_age_note)}</dd><dt>File hash</dt><dd class="mono">${esc(c.source_sha256.slice(0, 16))}…</dd></dl><p class="small">${lic.limits_noted.map(esc).join(" ")}</p></div>
<div class="card"><h4>Method</h4><dl class="kv"><dt>Model</dt><dd>${esc(c.inference.tool)}, complexity ${c.inference.model_complexity}</dd><dt>Versions</dt><dd>MediaPipe ${esc(c.inference.mediapipe)}, OpenCV ${esc(c.inference.opencv)}</dd><dt>Ran on</dt><dd>${esc(c.inference.ran_on)}</dd><dt>Frames</dt><dd>${c.frames} at ${c.fps} fps (${c.seconds.toFixed(2)} s), person detected in ${S.frames_with_pose}</dd><dt>Script</dt><dd><a href="/source/scripts/analyze_gymnastics_footage.py"><code>scripts/analyze_gymnastics_footage.py</code></a></dd></dl>
<p class="small muted">No facial recognition is used or possible. The model returns body landmark coordinates only. There is no 3D, no speed, no force and no injury estimate. Nothing here is a score, a deduction or a ruling.</p></div></div></details>`;
}

function laSection() {
  return `<section class="la28" aria-labelledby="la28h"><div class="wrap"><div class="la-grid">
<div><h2 id="la28h">Coming to Los Angeles 2028?</h2>
<p class="la-line">Every movement matters. Every decision deserves evidence.</p>
<p>An aspiration, not a product, a pilot or a plan with any partner. If gymnastics is judged in Los Angeles in 2028, officials will weigh moments that last a fraction of a second. This is the idea: gather the evidence for them. Timestamped measurements, the frames that matter, and gaps stated plainly, so a qualified official can look faster and decide with more in hand.</p>
<p><b>The official keeps final authority.</b> Software here never scores, deducts or rules.</p></div>
<svg class="la-art" viewBox="0 0 320 220" role="img" aria-label="An evidence timeline: a horizontal line with marked moments, one highlighted"><line x1="14" x2="306" y1="150" y2="150" stroke="#f4fbfd" stroke-width="2"/>
${[30, 62, 95, 118, 150, 176, 205, 238, 270, 296].map((x, i) => `<line x1="${x}" x2="${x}" y1="${i === 4 ? 40 : 128}" y2="172" stroke="${i === 4 ? "#fbbf24" : "#6ee7de"}" stroke-width="${i === 4 ? 4 : 2}"/>`).join("")}
<rect x="118" y="28" width="64" height="26" fill="none" stroke="#fbbf24" stroke-width="2"/><text x="150" y="46" text-anchor="middle" fill="#fbbf24" font-size="13" font-family="Archivo,sans-serif" font-weight="700">look here</text>
<text x="14" y="200" fill="#9bbac4" font-size="11" font-family="Archivo,sans-serif">0 s</text><text x="306" y="200" text-anchor="end" fill="#9bbac4" font-size="11" font-family="Archivo,sans-serif">end of routine</text></svg></div>
<div class="la-cols"><div><h3>What it would show</h3><p>The moments worth a second look, the measurement behind each, the method and its confidence, and what the camera could not see.</p></div>
<div><h3>What it would never do</h3><p>Score, deduct, rule, or claim official accuracy, certified judging or compliance with any federation's rules.</p></div>
<div><h3>Where it stands today</h3><p>${badge("pre")} Real measurements from licensed adult footage, replayed. ${badge("live")} The review workflow runs against PostgreSQL. ${badge("road")} Everything beyond that is an idea.</p></div></div>
<p class="small la-note">Praxis has no affiliation with, and isn't endorsed by, the International Olympic Committee, LA28 or the Fédération Internationale de Gymnastique. It uses no Olympic, LA28 or federation marks. The criteria on this page are demonstrations written for Praxis, not official judging rules.</p></div></section>`;
}

// ---------------------------------------------------------------- Automotive
async function automotive(app) {
  const idx = await once("/api/public/motion/automotive/clips");
  const c = idx.clips[0], lic = idx.license, m = c.published_test_metadata;
  app.innerHTML = `<div class="room motion dom">
<div class="wrap">
<div class="room-head"><h1>Automotive</h1><p class="sub">Tracked from the footage. Judged by the engineer.</p>
<p style="max-width:66ch">Watch a controlled barrier test three ways at once: the original, feature points tracked by OpenCV, and the same points redrawn from the saved tracks. Every number is in image pixels. Praxis states no force, speed or safety conclusion.</p></div>
${engineStrip("automotive")}
<div class="analysis" id="stage"><div class="theatre wide">
<div class="pane"><span class="lbl">ORIGINAL (NHTSA camera 19)</span><video id="v1" src="${c.dir}/source.mp4" muted playsinline preload="auto" aria-label="Original controlled crash-test footage, fixed side camera"></video></div>
<div class="pane tracked"><span class="lbl">TRACKED POINTS (OpenCV)</span><video id="v2" src="${c.dir}/annotated.mp4" muted playsinline preload="auto" aria-label="The same footage with tracked feature points and trails drawn"></video></div>
<div class="pane span2"><span class="lbl">RECONSTRUCTED FROM TRACKS</span><canvas id="cv" width="960" height="540" role="img" aria-label="Tracked points and the mesh between them, redrawn from saved coordinates in sync with the video"></canvas></div></div>
${controlsHtml(Math.round(c.seconds * 1000), c.fps)}
<div class="readout"><div><span class="rl">Time</span><b id="rtime">0.00 s</b></div><div><span class="rl">Tracked points</span><b id="rtp">–</b></div><div><span class="rl">Dominant motion, x</span><b id="rtx">–</b></div><div><span class="rl">Points off the rigid fit</span><b id="rdev">–</b></div></div></div>
<p class="small legend2">${badge("pre")} Tracking ran offline with OpenCV (Shi-Tomasi corners, Lucas-Kanade optical flow, RANSAC). The page replays the saved result. ${badge("rule")} Observations come from fixed rules.</p>
<p class="small muted" style="max-width:76ch">Test ${m.test_no}, ${esc(m.date)}: ${esc(m.vehicle)}, ${esc(m.configuration.toLowerCase())}. These details are copied from NHTSA's record. No people are in the vehicle; the occupants are instrumented crash-test dummies.</p>
<h2>Evidence timeline</h2><div id="otl"></div>
<h2>Measurements</h2><div id="mcharts"><div class="loading">Loading tracks…</div></div>
<div class="grid g2" id="avlimits"></div>
</div>
<div class="wrap"><div id="arev"></div><div id="acrit"></div>
<section class="road" aria-labelledby="roadh"><h2 id="roadh">Simulation comparison ${badge("road")}</h2>
<p>Roadmap, not built. The idea: import validated finite element output (LS-DYNA or Abaqus result files) for the same test, align it in time with the tracked footage, and show the two side by side for an engineer to review. <b>No simulation result is shown anywhere on this site, and Praxis predicts nothing.</b></p>
<ol class="rm"><li><b>Ingest</b><span>Read a result file and its provenance: solver, version, model, who validated it. ${badge("road")}</span></li><li><b>Align</b><span>Match simulation time to video time with a visible offset the engineer can change. ${badge("road")}</span></li><li><b>Compare</b><span>Plot like with like only, after camera calibration gives pixels a physical scale. ${badge("road")}</span></li><li><b>Review</b><span>The engineer approves or rejects, in the same transaction as today. ${badge("live", "exists today")}</span></li></ol>
<p class="small">Comparison views appear only when two comparable clips exist. With one clip, there is nothing to compare, and the page doesn't invent a comparison.</p></section>
<div id="aprov"></div></div></div>`;
  let stop = () => {}; cleanup = () => stop();
  const [T, S, A] = await Promise.all([once(`${c.dir}/tracks.json`), once(`${c.dir}/series.json`), once(`${c.dir}/analysis.json`)]);
  const durMs = Math.round(c.seconds * 1000), fps = c.fps, init = T.init_frame, nF = T.frames;
  const events = A.observations.map((o) => ({ ...o, source: "machine" }));
  const v1 = $("v1"), v2 = $("v2"), cv = $("cv"), ctx = cv.getContext("2d");
  const P0 = T.points.map((p) => [p.x[init], p.y[init]]);
  const d0 = T.edges.map(([a, b]) => Math.hypot((P0[a][0] - P0[b][0]) * 960, (P0[a][1] - P0[b][1]) * 540));
  const paint = (ms, fi) => {
    fi = Math.max(0, Math.min(nF - 1, fi));
    ctx.fillStyle = "#0b141b"; ctx.fillRect(0, 0, 960, 540);
    ctx.strokeStyle = "#1d3340"; ctx.lineWidth = 1; ctx.strokeRect(0.5, 0.5, 959, 539);
    if (fi >= init) {
      ctx.lineWidth = 1.2;
      T.edges.forEach(([a, b], k) => { const pa = T.points[a], pb = T.points[b]; if (pa.x[fi] == null || pb.x[fi] == null) return; const L = Math.hypot((pa.x[fi] - pb.x[fi]) * 960, (pa.y[fi] - pb.y[fi]) * 540), r = d0[k] > 1 ? L / d0[k] : 1;
        ctx.strokeStyle = Math.abs(r - 1) > 0.25 ? "#ff7a66" : Math.abs(r - 1) > 0.08 ? "#7f95a0" : "#2fb9b3"; ctx.beginPath(); ctx.moveTo(pa.x[fi] * 960, pa.y[fi] * 540); ctx.lineTo(pb.x[fi] * 960, pb.y[fi] * 540); ctx.stroke(); });
      T.points.forEach((p) => { if (p.x[fi] == null) return; ctx.fillStyle = p.deviating[fi] ? "#ff7a66" : "#e8f6f7"; ctx.beginPath(); ctx.arc(p.x[fi] * 960, p.y[fi] * 540, 3.2, 0, 7); ctx.fill(); });
    } else { ctx.fillStyle = "#9bbac4"; ctx.font = "16px system-ui"; ctx.textAlign = "center"; ctx.fillText("Tracking starts at " + msText(S.t_ms[init]), 480, 270); }
    $("rtime").textContent = msText(ms); $("rtp").textContent = fi >= init ? `${S.tracked_points[fi]} of ${A.tracking.points_initialised}` : "not started";
    const tx = S.rigid_translation_x_px[fi]; $("rtx").textContent = tx == null ? "–" : `${Math.round(tx)} px`; $("rdev").textContent = fi >= init ? S.deviating_points[fi] : "–";
    movePlayheads($("mcharts"), ms); timelinePh($("otl"), ms);
  };
  const P = player({ vids: [v1, v2], fps, durMs, ids: ctrlIds(), paint }); stop = P.stop;
  let extra = [];
  const showTl = () => { $("otl").innerHTML = timelineHtml([...events, ...extra].sort((a, b) => a.timestamp_ms - b.timestamp_ms), durMs); wireTimeline($("otl"), P.seek); };
  showTl();
  const tms = S.t_ms, ser = (arr) => arr.map((v, i) => ({ t: tms[i], v: i < init ? null : v }));
  const traj = T.points.map((p) => ({ name: "", color: "#2fb9b3", w: 1, op: 0.5, pts: p.x.map((v, i) => ({ t: tms[i], v: v == null ? null : v })) }));
  const marks = events.filter((e) => ["leading_edge_reaches_barrier", "rigid_fit_stops_advancing"].includes(e.kind)).map((e) => ({ t: e.timestamp_ms, title: kindLabel(e.kind) }));
  $("mcharts").innerHTML = `<h3>Dominant rigid motion, in pixels ${badge("pre")}</h3>${lineChart({ id: "c1", label: "Dominant rigid translation in pixels, horizontal and vertical", tmax: durMs, series: [{ name: "horizontal (x)", color: "#22d3ee", pts: ser(S.rigid_translation_x_px) }, { name: "vertical (y)", color: "#fbbf24", pts: ser(S.rigid_translation_y_px) }], fmtY: (v) => Math.round(v) + " px", marks })}
<p class="small muted">Pixels at the source width (1920). Negative x is leftward in the picture, toward the barrier. This is image-plane motion from one camera: not a speed, not metres.</p>
<h3>Tracked points and points off the rigid fit ${badge("pre")}</h3>${lineChart({ id: "c2", label: "Number of tracked points and points off the rigid fit over time", tmax: durMs, series: [{ name: "tracked points", color: "#2fb9b3", pts: ser(S.tracked_points) }, { name: "off the rigid fit for 5 frames", color: "#ff7a66", pts: ser(S.deviating_points) }], fmtY: (v) => String(Math.round(v)), lo: 0, marks })}
<p class="small muted">Points are dropped when their forward-backward error is too large or they leave the frame, and never re-detected. The drop at contact is a limit of this tracker, shown as measured. Points off the rigid fit are candidates for review: wheels, shadow edges and wrong tracks look the same, so this isn't a deformation measurement.</p>
<h3>Point trajectories ${badge("pre")}</h3>${lineChart({ id: "c3", label: "Horizontal position of every tracked point over time, as a fraction of frame width", tmax: durMs, series: traj, fmtY: (v) => v.toFixed(2), lo: 0, hi: 1, h: 260, marks })}
<p class="small muted">Each thin line is one point's horizontal position (fraction of frame width, not camera-compensated). Lines end where the point was dropped. <a href="${c.dir}/tracks.json">tracks.json</a> · <a href="${c.dir}/series.json">series.json</a> · <a href="${c.dir}/analysis.json">analysis.json</a></p>
<details><summary>Camera motion check</summary>${lineChart({ id: "c4", label: "Apparent camera motion in pixels, from static background corners", tmax: durMs, series: [{ name: "camera x", color: "#c4b5fd", pts: S.camera_dx_px.map((v, i) => ({ t: tms[i], v })) }, { name: "camera y", color: "#fbbf24", pts: S.camera_dy_px.map((v, i) => ({ t: tms[i], v })) }], fmtY: (v) => v.toFixed(1) + " px", h: 190 })}<p class="small muted">If the camera were moving, every pixel number above would carry that motion. The largest apparent shift stays within ${Math.max(...S.camera_dx_px.concat(S.camera_dy_px).map(Math.abs)).toFixed(1)} px, so a fixed camera is a reasonable assumption for this clip.</p></details>`;
  wireCharts($("mcharts"), P.seek);
  $("avlimits").innerHTML = `<div class="card"><h4>What this does not say</h4><p class="small">No force, impact speed, crashworthiness, injury risk or structural-safety conclusion. No distance in metres, because there is no calibration. No claim about the manufacturer. NHTSA did not review this analysis.</p></div>
<div class="card"><h4>How reliable is the tracking?</h4><p class="small">${A.tracking.points_initialised} points started; ${A.tracking.points_at_end} remain at the end. Lost by reason: ${Object.entries(A.tracking.lost_by_reason).map(([k, v]) => `${v} ${kindLabel(k)}`).join(", ")}. The dominant rigid fit agreed with about ${Math.round(100 * S.rigid_inlier_ratio.filter((v) => v != null).reduce((a, b, _, r) => a + b / r.length, 0))}% of tracked points on average. Wheels, shadows and the aperture effect on straight edges explain most of the rest.</p></div>`;
  reviewPanel($("arev"), { domain: "automotive", clipId: c.id, subjectName: "2017 Mazda3, NHTSA test 10000 (test article)", now: P.now, durMs, onEvents: (ev) => { extra = ev.filter((e) => e.source === "reviewer"); showTl(); } });
  $("acrit").innerHTML = await criteriaPanel("automotive", "Review criteria");
  $("aprov").innerHTML = `<details class="tech"><summary>Provenance, licence and method</summary><div class="grid g2">
<div class="card"><h4>Footage</h4><dl class="kv"><dt>Source</dt><dd><a href="${esc(c.page)}">NHTSA Vehicle Crash Test Database</a>, test ${m.test_no}, ${esc(c.view)}</dd><dt>Test by</dt><dd>${esc(m.performer)} for NHTSA's New Car Assessment Program</dd><dt>Licence</dt><dd><a href="${esc(lic.url)}">${esc(lic.name)}</a>. ${esc(lic.terms_summary)}</dd><dt>Checked</dt><dd>${esc(lic.checked_on)}. ${esc(lic.asset_check)}</dd><dt>File hash</dt><dd class="mono">${esc(A.video.sha256_of_downloaded_file.slice(0, 16))}…</dd></dl><p class="small">${lic.limits_noted.map(esc).join(" ")}</p></div>
<div class="card"><h4>Method</h4><dl class="kv"><dt>Tool</dt><dd>${esc(A.inference.tool)}</dd><dt>Human pose model</dt><dd>None. Vehicles use classical feature tracking only.</dd><dt>Frames</dt><dd>${A.video.frames} at ${A.video.fps} fps (${A.video.seconds.toFixed(2)} s)</dd><dt>Parameters</dt><dd class="mono small">forward-backward limit ${A.parameters.fb_max_px} px, rigid inlier ${A.parameters.rigid_inlier_px} px, off-fit ${A.parameters.deviation_px} px for ${A.parameters.deviation_min_frames} frames (at 960 px working width)</dd><dt>Script</dt><dd><a href="/source/scripts/analyze_vehicle_footage.py"><code>scripts/analyze_vehicle_footage.py</code></a></dd></dl><p class="small muted">${esc(A.notice)}</p></div></div></details>`;
}

// ---------------------------------------------------------------- Engineering Lab: one engine, many domains
async function domainsLab() {
  const get = (n, q = "") => once(`/api/public/sql/${n}${q}`).catch((e) => ({ error: e.message, rows: [] }));
  const [dom, meas, tl, outc, cmp, ret] = await Promise.all([once("/api/public/domains"), get("domain_measurements"), get("evidence_timeline", "?domain=automotive"), get("review_outcomes_by_domain"), get("comparable_observations"),
    get("domain_retrieval", "?domain=automotive&query=" + encodeURIComponent("camera motion and tracking loss"))]);
  const tbl = (r, cols, n = 8) => r.error ? `<div class="note warn">${esc(r.error)}</div>` : !r.rows.length ? `<div class="note">The query ran and returned no rows. That is the correct answer when no data meets its condition.</div>` :
    `<div class="scroll"><table><thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead><tbody>${r.rows.slice(0, n).map((x) => `<tr>${cols.map((c) => `<td>${esc(x[c] == null ? "" : typeof x[c] === "number" ? fmt(x[c], 2) : String(x[c]).slice(0, 90))}</td>`).join("")}</tr>`).join("")}</tbody></table></div><p class="small muted">${r.rows.length} rows returned${r.rows.length > n ? `; first ${n} shown` : ""}.</p>`;
  const kind = { golf: badge("pre"), gymnastics: badge("pre"), automotive: badge("pre"), culinary: badge("pre"), track: badge("road") };
  return `<p>One API, one schema, one review transaction. A domain adds three things: an <b>adapter</b> that turns media into measurements, <b>criteria</b> stored in PostgreSQL, and a row in the <code>domains</code> registry. Everything below is read from the database behind this page.</p>
<h3>Domain registry ${badge("live")}</h3><div class="scroll"><table><thead><tr><th>Domain</th><th>Adapter</th><th>Status</th><th>Rubrics</th><th>Measurements</th><th>Timeline events</th><th>Clips</th></tr></thead><tbody>${dom.map((d) => `<tr><td>${esc(d.domain)}</td><td><code>${esc(d.adapter)}</code></td><td>${d.status === "planned" ? badge("road", "planned") : badge("live", d.status)}</td><td>${d.rubrics}</td><td>${d.measurements}</td><td>${d.events}</td><td>${(d.clips || []).map(esc).join(", ") || "none"}</td></tr>`).join("")}</tbody></table></div>
<h3>What changed in the schema (migration 0006)</h3><ul><li><code>domains</code>: the registry. <code>rubrics.domain</code> now has a foreign key to it instead of a fixed list, so a new domain is a row, not a schema change.</li><li><code>evidence_events</code>: timestamped observations. Machine rows need a confidence; reviewer rows need an author and have none. Rows are append-only, reviewer notes are accepted only while the assessment is a draft, and row-level security is forced.</li><li><code>v_domain_measurements</code>: a <code>security_invoker</code> view, so tenant isolation still applies through it.</li></ul>
<h3>Routes added</h3><div class="scroll"><table><thead><tr><th>Route</th><th>Purpose</th></tr></thead><tbody><tr><td><code>POST /v1/motion/sessions</code></td><td>Now domain-aware. The rubric decides the domain; an optional <code>domain</code> field must agree with it. Golf requests are unchanged.</td></tr><tr><td><code>GET /v1/assessments/{id}/events</code></td><td>The evidence timeline, optionally filtered by source.</td></tr><tr><td><code>POST /v1/assessments/{id}/annotations</code></td><td>A reviewer's timestamped note. 409 once a decision exists.</td></tr><tr><td><code>GET /api/public/domains</code></td><td>The registry with live counts.</td></tr><tr><td><code>GET /api/public/domains/{domain}/criteria</code></td><td>The demonstration criteria of one domain.</td></tr><tr><td><code>GET /api/public/motion/{domain}/clips</code></td><td>The provenance index of one domain's clips.</td></tr></tbody></table></div>
<h3>Actual SQL results ${badge("live")}</h3>
<h4><code>domain_measurements</code></h4><p class="small">Measurements by domain, session and metric, through the invoker view.</p>${tbl(meas, Object.keys((meas.rows[0]) || {}).slice(0, 7))}
<h4><code>evidence_timeline</code> (domain = automotive)</h4><p class="small">Observations in time order with the gap from the previous one, computed with <code>lag()</code>.</p>${tbl(tl, ["timestamp_ms", "kind", "source", "confidence", "ms_since_previous"])}
<h4><code>review_outcomes_by_domain</code></h4>${tbl(outc, Object.keys((outc.rows[0]) || {}))}
<h4><code>comparable_observations</code></h4><p class="small">Metrics measured in at least two sessions of one domain. A domain with a single clip does not appear, because there is nothing to compare.</p>${tbl(cmp, Object.keys((cmp.rows[0]) || {}))}
<h4><code>domain_retrieval</code> (domain = automotive)</h4><p class="small">pgvector similarity, restricted to one domain's newest rubric version. No other domain's criteria can be returned.</p>${tbl(ret, Object.keys((ret.rows[0]) || {}).filter((k) => k !== "content"))}
<h3>Live, preprocessed and not built</h3><div class="scroll"><table><thead><tr><th>Capability</th><th>State</th></tr></thead><tbody>
<tr><td>Submission, idempotency, tenant isolation, transactional review, annotations, retrieval, SQL above</td><td>${badge("live")} runs against PostgreSQL on each request</td></tr>
<tr><td>Pose landmarks, joint angles, feature tracks, annotated and skeleton video</td><td>${badge("pre")} computed offline, stored, imported by the API</td></tr>
<tr><td>Draft findings</td><td>${badge("rule")} fixed rules, not a learned model</td></tr>
<tr><td>Sandbox reviewers and athletes</td><td>${badge("syn")} invented</td></tr>
<tr><td>Finite element (LS-DYNA, Abaqus) ingestion, camera calibration, a third domain such as track</td><td>${badge("road")} not built</td></tr></tbody></table></div>
<p class="small muted">Nothing in either new domain runs a model in the web process. The deployed app never decodes video for analysis.</p>`;
}
