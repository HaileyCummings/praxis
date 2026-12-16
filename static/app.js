"use strict";
/* Praxis front end: hash-routed rooms (Learn, Motion, Field, Coach, Engineering Lab). No framework, no build step; the pages make no third-party requests (the separate /docs page loads Swagger UI from the jsDelivr CDN).
   Everything shown comes from the public API, the sandbox API, or files published by the offline scripts. */
/* Route lifecycle. Each navigation bumps `epoch` and aborts the previous page's in-flight GETs. Anything that was started on a
   page you have left (a fetch, a sleep, a cached request) stays pending forever instead of resolving, so its continuation can't write
   into the next page. `$` also never returns null: a lookup for an element that isn't on the page returns a detached <div>, so a
   late write is a harmless no-op rather than a TypeError. */
let epoch = 0, routeCtl = new AbortController();
const stale = () => new Promise(() => {});
const gfetch = (...a) => guard(fetch(...a));
const guard = (p) => { const ep = epoch; return p.then((v) => (ep === epoch ? v : stale()), (e) => (ep === epoch ? Promise.reject(e) : stale())); };
const $ = (id) => document.getElementById(id) || document.createElement("div");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = (v, d = 3) => (typeof v === "number" ? (Number.isInteger(v) ? String(v) : v.toFixed(d).replace(/0+$/, "").replace(/\.$/, "")) : esc(v));
const B = { live: ["live", "Live"], pre: ["pre", "Preprocessed"], syn: ["syn", "Synthetic"], road: ["road", "Roadmap"], rule: ["rule", "Rule-based"], hyp: ["hyp", "Hypothetical"], no: ["no", "No"] };
const badge = (k, t) => `<span class="badge ${B[k][0]}">${esc(t || B[k][1])}</span>`;
const legend = `<div class="legend" aria-label="Label key"><span class="i">${badge("live")} runs now against the database behind this page</span><span class="i">${badge("pre")} a real local run, saved and replayed</span><span class="i">${badge("rule")} fixed rules, not a learned model</span><span class="i">${badge("syn")} invented data, never a real person</span><span class="i">${badge("road")} not built</span></div>`;

// ---------- API access with a visible call log ----------
const callLog = [];
let sandbox = null; // { token, athlete_ids, rubric_ids }, held in this tab's memory only
const cache = {};
const onceRaw = (url) => (cache[url] ||= fetch(url).then((r) => { if (!r.ok) { delete cache[url]; throw new Error(url + " " + r.status); } return r.json(); }, (e) => { delete cache[url]; throw e; }));
const once = (url) => guard(onceRaw(url));
async function api(method, path, body, opt = {}) {
  const headers = { "Content-Type": "application/json" };
  if (opt.sandbox && sandbox) headers["X-Demo-Session"] = sandbox.token;
  const t0 = performance.now(), ep = epoch;
  const abortable = method === "GET" && !opt.keep;   // writes and sandbox creation finish even if you leave; only reads are canceled
  let r, data;
  try {
    r = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined, signal: abortable ? routeCtl.signal : undefined });
    data = await r.json().catch(() => ({}));
  } catch (e) { if (e.name === "AbortError" || ep !== epoch) return stale(); callLog.push({ method, path, status: "network error", ms: Math.round(performance.now() - t0) }); renderLog(); throw e; }
  callLog.push({ method, path, status: r.status, ms: Math.round(performance.now() - t0) });
  renderLog();
  if (ep !== epoch) return stale();
  if (!r.ok) throw Object.assign(new Error(data.detail ? (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail)) : r.statusText), { status: r.status });
  return data;
}
const sb = (m, p, b) => api(m, p, b, { sandbox: true });
function renderLog() {
  document.querySelectorAll(".calllog").forEach((el) => {
    el.innerHTML = callLog.slice(-14).map((c) => `<div><span class="m">${esc(c.method)}</span> ${esc(c.path)} <span class="${c.status < 300 ? "ok" : "er"}">${esc(c.status)}</span> ${c.ms} ms</div>`).join("") || "No calls yet.";
    el.scrollTop = el.scrollHeight;
  });
}
const logBox = () => `<h4>API calls from this page</h4><div class="calllog" role="log" aria-label="API calls made by this page">No calls yet.</div>`;
async function ensureSandbox(infoEl) {
  if (sandbox) return sandbox;
  if (infoEl) infoEl.textContent = "Creating a private sandbox…";
  const ep = epoch;
  sandbox = await api("POST", "/api/public/demo-session", undefined, { keep: true });
  if (ep !== epoch) return stale();   // keep the sandbox for the next page, but don't run the old page's continuation
  if (infoEl) infoEl.textContent = `Sandbox ready: ${sandbox.actions_allowed} actions, expires in ${sandbox.expires_in_minutes} minutes. The token stays in this tab's memory.`;
  return sandbox;
}
const sleep = (ms) => guard(new Promise((r) => setTimeout(r, ms)));
const rk = () => "web-" + crypto.randomUUID();

// ---------- router ----------
let cleanup = () => {}, shown = null;
const routes = { "": landing, learn, motion, field, coach, officiate, automotive, lab };
async function route() {
  const h = location.hash.replace(/^#\/?/, "").split(/[/?]/)[0];
  const name = h in routes ? h : "";
  if (name === "lab" && shown === "lab" && document.querySelector(".room.lab")) {   // moving between Lab sections: open and scroll, keep the page and its results
    openSection(location.hash.split("/")[2] || "sql"); return;
  }
  const my = ++epoch; routeCtl.abort(); routeCtl = new AbortController();
  cleanup(); cleanup = () => {};
  document.querySelectorAll(".top nav a").forEach((a) => (a.dataset.r === name ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current")));
  const app = $("app"); app.innerHTML = `<div class="wrap loading" role="status"><p id="loadmsg">Loading…</p></div>`;
  const t0 = Date.now();
  const tick = setInterval(() => {   // cold-start feedback: say what is happening once it is slower than a normal page
    const sec = Math.round((Date.now() - t0) / 1000), m = document.getElementById("loadmsg"); if (!m || my !== epoch) return clearInterval(tick);
    if (sec >= 3) m.innerHTML = `Still loading (${sec} s). This site runs on a free hosting tier that sleeps when idle, so the first visit after a break can take up to a minute. Nothing is wrong, and the page loads itself when the server answers.`;
  }, 1000);
  try { await routes[name](app); } catch (e) {
    if (my !== epoch) return clearInterval(tick);
    app.innerHTML = `<div class="wrap"><div class="note warn"><b>This page couldn't load.</b> ${esc(e.message)}. The free hosting tier may still be waking up.</div><p><button type="button" id="retryload">Try again</button></p></div>`;
    $("retryload").onclick = route;
  }
  clearInterval(tick);
  if (my !== epoch) return;
  renderLog();
  if (!location.hash.includes("#", 1) && !/^#\/lab\/.+/.test(location.hash)) window.scrollTo(0, 0);
  const sec = location.hash.split("/")[2]; shown = name;
}
addEventListener("hashchange", route);
/* Keep the heading outline sensible for screen readers: a heading never jumps more than one level below the one before it.
   The tag (and so the look) stays as authored; only aria-level changes. */
function fixOutline() {
  let prev = 0;
  document.querySelectorAll("#app h1,#app h2,#app h3,#app h4,#app h5").forEach((h) => {
    if (!h.getClientRects().length) return;   // hidden headings don't take part in the visible outline
    const want = +h.tagName[1], lvl = prev === 0 ? want : Math.min(want, prev + 1);
    if (lvl !== want) h.setAttribute("aria-level", lvl); else h.removeAttribute("aria-level");
    prev = lvl;
  });
}
/* On narrow screens CSS shows each table row as a labeled record. This copies the column titles onto the cells it needs them on. */
function stackTables() {
  document.querySelectorAll("#app table:not(.nostack)").forEach((t) => {
    const hr = [...t.rows].find((r) => r.querySelector("th")); if (!hr || t.classList.contains("stack")) return;
    const heads = [...hr.cells].map((c) => c.textContent.trim());
    [...t.rows].forEach((r) => { if (r !== hr) [...r.cells].forEach((c, i) => { if (c.tagName === "TD") c.dataset.label = heads[i] || ""; }); });
    t.classList.add("stack");
  });
}
let outlineTimer = 0;
const scheduleFix = () => { if (outlineTimer) return; outlineTimer = setTimeout(() => { outlineTimer = 0; fixOutline(); stackTables(); }, 250); };   // throttled, not debounced: the Motion page updates text every frame
new MutationObserver(scheduleFix).observe(document.getElementById("app"), { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden"] });
document.addEventListener("toggle", scheduleFix, true);   // opening a details element can reveal headings
const setTopH = () => document.documentElement.style.setProperty("--topH", (document.querySelector(".top") || { offsetHeight: 56 }).offsetHeight + "px");
addEventListener("resize", setTopH); setTopH();

// legacy anchors from the earlier single-page version
const legacy = { "#status": "#/lab/status", "#map": "#/lab/map", "#sql": "#/lab/sql", "#bench": "#/lab/bench", "#culinary": "#/learn", "#motion": "#/motion", "#flow": "#/field", "#api": "#/lab/api", "#arch": "#/lab/arch", "#onepager": "#/lab/docs", "#walkthrough": "#/lab/docs", "#roadmap": "#/" };
if (legacy[location.hash]) location.hash = legacy[location.hash];

onceRaw("/api/public/status").then((s) => {
  $("statusbar").innerHTML = `PostgreSQL ${esc(String(s.postgres).split(" ")[0])} · pgvector ${esc(s.pgvector)} · schema ${esc(s.migration_revision)}`;
}).catch(() => { $("statusbar").textContent = "Database not answering yet"; });
setTimeout(() => { if ($("statusbar").textContent.startsWith("Checking")) $("statusbar").textContent = "Waking the free database host…"; }, 5000);

// ---------- shared renderers ----------
function credit(p) {
  return `<span class="credit">Photo by <a href="${esc(p.creator_url)}">${esc(p.creator_handle)}</a> on <a href="${esc(p.source_url)}">Pexels</a> · <a href="${esc(p.license_url || "https://www.pexels.com/license/")}">${esc(p.license)}</a></span>`;
}
function draftHtml(d, a) {
  if (!d) return "";
  const titles = Object.fromEntries((d.retrieved || []).map((r) => [r.source_id, r.title]));
  let h = `<p class="small muted">${esc(d.notice)} Observer: <code>${esc(d.observer.name)}</code> (${esc(d.observer.kind)}).</p>`;
  h += d.abstain ? `<div class="note warn"><b>The system abstained.</b> ${esc(d.abstain_reason)}</div>` :
    d.observations.map((o) => `<div class="finding"><div><span class="fd ${esc(o.finding)}">${esc(String(o.finding).replace("_", " "))}</span> <b>${esc(titles[o.criterion_source_id] || o.criterion_source_id)}</b> <code>${esc(o.criterion_source_id)}</code></div><div class="small">${esc(o.note)}</div><div class="mono small muted">${(o.evidence || []).map((e) => `${esc(e.name)} = ${fmt(e.value)}`).join(" · ")}</div></div>`).join("");
  h += `<h4>Criteria retrieved from PostgreSQL (pgvector)</h4><table><tr><th>Criterion</th><th>Similarity</th></tr>${(d.retrieved || []).map((r) => `<tr><td>${esc(r.title)} <code>${esc(r.source_id)}</code></td><td class="mono">${fmt(r.similarity)}</td></tr>`).join("")}</table>`;
  if (a && a.status) h += a.status === "draft" ? "" : `<p><b>Coach decision:</b> ${esc(a.decision)}. ${esc(a.notes)} <span class="small muted">${esc(a.reviewer || "")}. The original draft is stored unchanged next to the final version.</span></p>`;
  return h;
}
function meters(m, spec) {
  return spec.filter(([k]) => typeof m[k] === "number").map(([k, label, max]) => `<div class="meter"><span>${esc(label)}</span><span class="bar" role="img" aria-label="${esc(label)} ${fmt(m[k])}"><i style="width:${Math.max(1, Math.min(100, (m[k] / max) * 100))}%"></i></span><b>${fmt(m[k], 3)}</b></div>`).join("");
}
const PHOTO_SPEC = [["sharpest_region", "Sharpest region", 600], ["mean_brightness", "Mean brightness", 255], ["dark_pixel_ratio", "Dark pixels", 1], ["burnt_ratio", "Very dark color share", 1], ["colour_variety", "Color variety", 1], ["edge_density", "Edge density", 0.2], ["centre_weight", "Center weight", 1], ["pale_surface_ratio", "Pale surface", 1], ["garnish_green_ratio", "Green garnish", 0.2]];

async function retrievalCompare(host, rubrics, defaultRubric, defaultQuery) {
  host.innerHTML = `<div class="row"><label>Rubric <select id="rc-r">${rubrics.map((r) => `<option value="${r.id}" ${r.id === defaultRubric ? "selected" : ""}>${esc(r.title)} (${esc(r.domain)} v${r.version})</option>`).join("")}</select></label>
<label style="flex:1;min-width:220px">Query <input id="rc-q" maxlength="200" style="flex:1" value="${esc(defaultQuery)}"></label><button id="rc-go" class="sm">Compare</button></div><div id="rc-out" class="vs"></div>`;
  const go = async () => {
    const rid = $("rc-r").value, q = $("rc-q").value; $("rc-out").innerHTML = "<span class='muted'>Running two queries…</span>";
    try {
      const [lx, nn] = await Promise.all([api("GET", `/api/public/sql/vector_retrieval?rubric_id=${rid}&query=${encodeURIComponent(q)}`), api("GET", `/api/public/sql/vector_retrieval_neural?rubric_id=${rid}&query=${encodeURIComponent(q)}`)]);
      const col = (t, b, r) => `<div class="card"><b>${t}</b> ${b}<p class="small muted">${r.elapsed_ms} ms in PostgreSQL</p><table>${r.rows.map((x, i) => `<tr><td>${i + 1}</td><td>${esc(x.source_title)}<br><code>${esc(x.source_id)}</code></td><td class="mono">${fmt(Number(x.similarity))}</td></tr>`).join("")}</table></div>`;
      $("rc-out").innerHTML = col("Lexical", badge("rule", "Hashed n-grams, 256-d"), lx) + col("Neural", badge("live", "MiniLM, 384-d, live"), nn);
    } catch (e) { $("rc-out").innerHTML = `<div class="note warn">${esc(e.message)}</div>`; }
  };
  $("rc-go").onclick = go; go();
}

// ================================================================ landing
async function landing(app) {
  const [gym, auto] = await Promise.all([once("/api/public/motion/gymnastics/clips").catch(() => null), once("/api/public/motion/automotive/clips").catch(() => null)]);
  const [clips, photos, rq, tr, show, one] = await Promise.all([once("/api/public/motion/clips"), once("/api/public/food/photos"), once("/source/docs/evidence/retrieval_eval.json").catch(() => null), once("/source/docs/evidence/test_results.json").catch(() => null), once("/api/public/showcase"), once("/api/public/curated").catch(() => null)]);
  const frames = clips.clips.reduce((s, c) => s + c.frames, 0);
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const photo = (k) => photos.photos.find((p) => p.key === k);
  const rec = show.records.find((r) => r.media_ref === "sample:photo:plated_main") || show.records.find((r) => r.media_ref.startsWith("sample:photo:"));
  const obs = rec && rec.ai_draft && rec.ai_draft.observations ? rec.ai_draft.observations.slice(0, 3) : [];
  const titles = rec ? Object.fromEntries((rec.ai_draft.retrieved || []).map((r) => [r.source_id, r.title])) : {};
  const vid = (c, src, extra = "") => `<video muted loop playsinline ${calm ? "controls" : "autoplay"} preload="metadata" src="${c.dir}/${src}" ${extra}></video>`;
  app.innerHTML = `
<section class="hero"><div class="wrap"><div>
<h1 class="wordmark">praxis<span>.</span></h1>
<p class="thesis">Every performance is an opportunity to learn. Not every performance has an expert watching.</p>
<p class="lede">Praxis transforms everyday photos and videos into measurable evidence, actionable feedback and better-informed human decisions.</p>
<p class="tag">Intelligence that turns performance into progress.</p>
<p class="ety">From Greek <b>πρᾶξις</b> (<i>praxis</i>): action or practice, knowledge put to use through experience and reflection.</p>
<div class="cta"><a class="btn big primary" href="#/field">Try a demonstration</a><a class="btn big alt" href="#/lab/sql" style="color:var(--ink)">Inspect the engineering</a></div>
<p class="small muted">An independent prototype by Hailey Cummings. Open to everyone: no sign-in, no email collection, no uploads.</p>
</div>
<figure class="heroreel" style="margin:0"><video muted loop playsinline ${calm ? "controls" : "autoplay"} preload="metadata" aria-label="Golf swing with a skeleton drawn from MediaPipe pose landmarks" src="${clips.clips[0].dir}/annotated.mp4"></video>
<figcaption>Real footage and real pose landmarks from MediaPipe, computed locally ${badge("pre")}. Clip by <a href="${esc(clips.license.creator_url)}" style="color:#fcd34d">${esc(clips.license.creator)}</a> on Pexels.</figcaption></figure></div></section>
<div class="wrap">
<section class="pfs" aria-label="The four product areas">
<a class="pf" href="#/learn"><div class="pfvis lrn"><img src="${photo("plated_main").file}" alt="" loading="lazy"><ul class="chips" aria-hidden="true">${obs.map((o) => `<li><span class="fd ${esc(o.finding)}">${esc(String(o.finding).replace("_", " "))}</span> ${esc(titles[o.criterion_source_id] || o.criterion_source_id)}</li>`).join("")}</ul></div>
<div class="pftx"><div class="kicker">Learn</div><h2>Feedback on a plated dish</h2><p>Add a photo. Praxis measures what the image can show, checks it against criteria it retrieves from PostgreSQL, and writes feedback that cites its evidence. It says so when a photo can't support a judgment.</p><span class="more">See an assessment</span></div></a>
<a class="pf rev" href="#/motion"><div class="pfvis dark">${vid(clips.clips[0], "annotated.mp4", 'aria-hidden="true"')}</div>
<div class="pftx"><div class="kicker">Motion</div><h2>Observed motion, calculated</h2><p>Watch a swing three ways at once: the original, the pose overlay, and a skeleton rebuilt from saved landmarks. Joint angles are plotted against time, and every point is a timestamped measurement.</p><span class="more">Open the analysis</span></div></a>
<a class="pf" href="#/field"><div class="pfvis dark">${vid(clips.clips[1], "source.mp4", 'aria-hidden="true"')}<ol class="pipemini" aria-hidden="true"><li>Submit</li><li>Analyse</li><li>Coach review</li></ol></div>
<div class="pftx"><div class="kicker">Field</div><h2>Submit a clip, get an assessment</h2><p>Choose an athlete, an event and a licensed clip. A real API call stores the measurements in PostgreSQL and drafts an assessment for a coach. Send it twice and it is stored once.</p><span class="more">Submit a clip</span></div></a>
<a class="pf rev" href="#/coach"><div class="pfvis coachvis"><div class="mini"><div class="mini-h"><b>Assessment draft</b> <span class="badge syn">awaiting review</span></div>${obs.slice(0, 2).map((o) => `<p><span class="fd ${esc(o.finding)}">${esc(String(o.finding).replace("_", " "))}</span> ${esc(titles[o.criterion_source_id] || o.criterion_source_id)}</p>`).join("")}<div class="mini-b"><span class="btn sm">Approve</span><span class="btn alt sm">Reject</span></div></div></div>
<div class="pftx"><div class="kicker">Coach</div><h2>The human decides</h2><p>Drafts wait in a review inbox with their evidence. A coach approves or rejects. The original draft is kept unchanged beside the decision, and athlete history builds from approved sessions only.</p><span class="more">Review as the coach</span></div></a>
${gym && gym.clips.length ? `<a class="pf" href="#/officiate"><div class="pfvis gym">${vid(gym.clips[0], "annotated.mp4", 'aria-hidden="true"')}</div>
<div class="pftx"><div class="kicker">Officiate</div><h2>Evidence for the official's eye</h2><p>Real gymnastics footage, measured. Joint angles, body line and a timestamped evidence timeline appear beside the video. A qualified official decides.</p><span class="more">Open Officiate</span></div></a>` : ""}
${auto && auto.clips.length ? `<a class="pf rev" href="#/automotive"><div class="pfvis auto">${vid(auto.clips[0], "annotated.mp4", 'aria-hidden="true"')}</div>
<div class="pftx"><div class="kicker">Automotive</div><h2>Tracked from the footage</h2><p>A controlled barrier test from a fixed camera, with feature points tracked in pixels. No force, speed or safety claim. The engineer reviews and annotates.</p><span class="more">Open Automotive</span></div></a>` : ""}
</section>
<section class="oneengine" aria-label="One engine, many applications"><h2>One engine. Many applications. Human judgment at the center.</h2>
<p style="max-width:70ch">Golf, gymnastics and vehicle tests run through the same API, PostgreSQL schema, retrieval and review transaction. Only the adapter and the criteria change. <a href="#/lab/domains">See how in the Engineering Lab.</a></p>
<ol><li><b>Adapter</b>Pose model or feature tracker</li><li><b>Measurements</b>Timestamped, with confidence</li><li><b>Criteria</b>pgvector, scoped to a domain</li><li><b>Draft</b>Cited, or an abstention</li><li><b>Human review</b>Approve, reject, annotate</li></ol></section>
<section class="band" id="numbers"><h2>Engineering by the numbers</h2>${legend}
<div class="nums">
<div><b>${frames.toLocaleString()}</b><span>video frames analyzed</span><p>MediaPipe Pose on a local CPU across ${clips.clips.length} licensed clips. Every frame had a detected person. Stored, then replayed ${badge("pre")}.</p></div>
<div><b>${rq ? rq.overall.neural.recall_at_1.toFixed(2) + " vs " + rq.overall.lexical.recall_at_1.toFixed(2) : "n/a"}</b><span>recall@1, neural vs lexical</span><p>Measured over ${rq ? rq.queries : "60"} author-written queries, ranked by pgvector in SQL. A small set written by the same author as the criteria, so it measures this prototype, not a benchmark ${badge("live")}.</p></div>
<div><b>${tr ? tr.passed : "n/a"}</b><span>tests passing</span><p>Run against PostgreSQL as a non-owner role, including row-level security, concurrency, idempotency and atomic review.</p></div>
<div><b>${photos.photos.length} photos</b><span>measured with OpenCV</span><p>Classical computer vision on the pixels, plus captions from a small open model that ran offline and is replayed here ${badge("pre")}.</p></div></div>
<p class="small muted">Details, methods and every limit are in the <a href="#/lab/docs">Engineering Lab</a>.</p></section>
<section class="band" id="roadmap"><h2>Coming to Los Angeles 2028?</h2>
<p class="ety">Every movement matters. Every decision deserves evidence. An aspiration, not a product and not a plan with any partner: evidence for officials, who always decide. No Olympic, LA28 or federation affiliation exists or is implied. ${badge("road")} <a href="#/officiate">Read the idea on the Officiate page.</a></p></section>
</div>`;
}

// ================================================================ learn
async function learn(app) {
  const [photos, show, models, cur] = await Promise.all([once("/api/public/food/photos"), once("/api/public/showcase"), once("/static/media/food/model_outputs.json").catch(() => null), once("/api/public/curated")]);
  const rec = {}; show.records.forEach((r) => { if (r.media_ref.startsWith("sample:photo:")) rec[r.media_ref.split(":")[2]] = r; });
  let sel = photos.photos[0].key;
  app.innerHTML = `<div class="room learn"><div class="wrap">
<div class="room-head"><h1>Feedback on a plated dish</h1>
<p style="max-width:68ch">Learn looks at a photograph, measures what an image can show, retrieves the matching criteria from PostgreSQL, and writes a cited draft for a human reviewer. It <b>abstains</b> when the photo can't support a judgment.</p></div>
<p class="small asknote"><b>What it will not do.</b> A photograph can't show internal temperature, food safety or whether something is cooked through, so Praxis never infers them. A dark patch could be char, sauce or shadow; the draft says so and leaves the call to a person.</p>
<div class="row"><b>Choose a photo</b></div><div class="thumbs" id="thumbs" role="group" aria-label="Sample photos">${photos.photos.map((p) => `<button class="thumb plain" data-k="${p.key}" aria-pressed="${p.key === sel}" aria-label="${esc(p.title)}"><img src="${p.file}" alt="" loading="lazy"><span>${esc(p.title)}</span></button>`).join("")}</div>
<div id="detail" style="margin-top:22px"></div>
<section style="margin-top:36px"><h3>Retrieval: lexical vs neural ${badge("live")}</h3><p class="small">Type any query. Both rankings run now in PostgreSQL with pgvector over the same criteria. The neural query is embedded on the server by a local 23 MB ONNX copy of all-MiniLM-L6-v2, a live inference of a few milliseconds. Measured quality is in the <a href="#/lab/retrieval">Engineering Lab</a>.</p><div id="rc"></div></section>
<section style="margin-top:36px"><h3>Run it yourself in a private sandbox ${badge("live")}</h3><p class="small">This submits the selected photo to the real pipeline in a disposable synthetic organization, then you review it as the coach. Nothing is shared and nothing is stored beyond two hours.</p>
<div class="row"><button id="live">Submit the selected photo</button><span class="small muted" id="sbinfo">A sandbox is created the first time you click.</span></div><div id="liveout"></div><details class="tech devcon"><summary>Developer console: API calls from this page</summary>${logBox()}</details></section>
</div></div>`;
  const NEXT = { meets: "No change needed on this point.", unclear: "The photo can't settle this. Retake it with steadier focus or better light, or ask a coach.", needs_attention: "Worth a closer look. Compare the photo with the criterion and talk it over with a coach.", below: "Worth a closer look. Compare the photo with the criterion and talk it over with a coach." };
  const show1 = () => {
    const p = photos.photos.find((x) => x.key === sel), r = rec[sel], d = r && r.ai_draft, mo = models && models.photos[sel], prov = models && models.provenance;
    const titles = d ? Object.fromEntries((d.retrieved || []).map((x) => [x.source_id, x.title])) : {};
    const obs = d && !d.abstain ? d.observations : [];
    const counts = obs.reduce((m, o) => ((m[o.finding] = (m[o.finding] || 0) + 1), m), {});
    const summary = !d ? "No stored draft." : d.abstain ? "Praxis abstained: the photo can't support a judgment." : `${obs.length} points checked: ${Object.entries(counts).map(([k, v]) => `${v} ${k.replace("_", " ")}`).join(", ")}.`;
    $("detail").innerHTML = `<div class="assess"><figure class="aphoto"><img class="photo" src="${p.file}" alt="${esc(p.description_on_page)}"><figcaption>${credit(p)}</figcaption></figure>
<div class="abody"><h2>${esc(p.title)}</h2><p class="lead">${esc(summary)}</p>
${d && d.abstain ? `<div class="note warn"><b>The system abstained.</b> ${esc(d.abstain_reason)}</div>` : ""}
<h3>What the evidence shows</h3>${obs.map((o) => `<div class="finding"><div><span class="fd ${esc(o.finding)}">${esc(String(o.finding).replace("_", " "))}</span> <b>${esc(titles[o.criterion_source_id] || o.criterion_source_id)}</b></div><div class="small">${esc(o.note)}</div><div class="mono small muted">${(o.evidence || []).map((e) => `${esc(e.name)} = ${fmt(e.value)}`).join(" · ")}</div>${o.finding === "meets" ? "" : `<div class="next"><b>Next step</b> ${esc(NEXT[o.finding] || NEXT.unclear)}</div>`}</div>`).join("") || "<p class='muted'>No observations.</p>"}
<p class="small muted">Next steps are fixed wording chosen by the finding ${badge("rule")}; they are not written by a model.</p>
${r && r.status !== "draft" ? `<div class="coachnote"><b>Coach's decision: ${esc(r.decision)}.</b> ${esc(r.notes || "")} <span class="small muted">${badge("syn", "Synthetic coach")} The original draft is stored unchanged beside the decision.</span></div>` : ""}
</div></div>
<details class="tech"><summary>Measurements behind this assessment ${badge("rule", "OpenCV")}</summary>${d ? meters(d.measurements, PHOTO_SPEC) : ""}<p class="small muted">Classical computer vision on the pixels. Thresholds are uncalibrated and haven't been validated against coach judgments. Creator's description on Pexels: ${esc(p.description_on_page)}</p>${d ? `<h4>Criteria retrieved from PostgreSQL (pgvector)</h4><table><tr><th>Criterion</th><th>Similarity</th></tr>${(d.retrieved || []).map((x) => `<tr><td>${esc(x.title)} <code>${esc(x.source_id)}</code></td><td class="mono">${fmt(x.similarity)}</td></tr>`).join("")}</table>` : ""}</details>
<details class="tech" id="reliability"><summary>Model reliability: what the local models produced, and what the validators stopped ${badge("pre")}</summary><div class="modelbox">${modelHtml(mo, prov)}</div></details>`;
  };
  function modelHtml(mo, prov) {
    if (!mo) return "<p>No model output is stored for this photo.</p>";
    const ev = prov.evaluation, g = mo.grounded, u = mo.ungrounded;
    const box = (o, label) => `<div class="${o.validated ? "accepted" : "rejected"}"><b>${label}: ${o.validated ? "passed every check" : "rejected by the validators"}</b>${o.failures.length ? `<ul class="small">${o.failures.map((f) => `<li>${esc(f)}</li>`).join("")}</ul>` : ""}<details><summary>Raw model output</summary><pre>${esc(o.raw_output)}</pre></details></div>`;
    return `<p class="small"><b>Caption</b> from ${esc(prov.models.vision_language.name)} (${esc(prov.models.vision_language.license)}): “${esc(mo.description.text)}”</p><p class="small muted">${esc(mo.description.status)}.</p>
<p class="small"><b>Why this section exists.</b> Small open models often write fluent text that cites the wrong evidence. Every model output is checked against the retrieved criteria and the measurements, and an output that fails any check is <b>never shown to a learner as feedback</b>. The learner feedback above comes from the rule-based observer instead. Failed outputs stay visible here so the failure rate is on record.</p><p class="small"><b>Structured feedback</b> from ${esc(prov.models.instruction.name)} (${esc(prov.models.instruction.license)}), prompted with the retrieved criteria and the measurements above:</p>${box(g, "Grounded")}<div style="height:8px"></div>${box(u, "Without criteria or measurements")}
<p class="small">Across all ${ev.inputs} inputs, ${Math.round(ev.grounded.all_checks_passed * ev.grounded.n)} of ${ev.grounded.n} grounded outputs and ${Math.round(ev.ungrounded.all_checks_passed * ev.ungrounded.n)} of ${ev.ungrounded.n} ungrounded outputs passed. A failed output is never shown as feedback; it is shown here so the failure is visible.</p>
<p class="small muted">Run on ${esc(prov.run_date)}: ${esc(prov.hardware)}, ${esc(prov.decoding)}. Replayed by the web service, never run on it. <a href="/source/scripts/run_local_models.py">Script</a> · <a href="/source/docs/evidence/local_models_eval.json">results</a>.</p>`;
  }
  $("thumbs").onclick = (e) => { const b = e.target.closest(".thumb"); if (!b) return; sel = b.dataset.k; document.querySelectorAll(".thumb").forEach((t) => t.setAttribute("aria-pressed", t === b)); show1(); };
  show1();
  retrievalCompare($("rc"), cur.rubrics.filter((r) => r.domain === "culinary"), (cur.rubrics.find((r) => r.domain === "culinary" && r.version === 2) || {}).id, "a big black patch could be burnt food or dark sauce");
  $("live").onclick = async () => {
    $("live").disabled = true; $("liveout").innerHTML = "Working…";
    try {
      await ensureSandbox($("sbinfo"));
      const body = { rubric_id: sandbox.rubric_ids.culinary_v2, athlete_id: sandbox.athlete_ids[0], request_key: rk(), sample: "photo:" + sel };
      const sub = await sb("POST", "/v1/submissions", body);
      let job; for (let i = 0; i < 80; i++) { job = await sb("GET", `/v1/jobs/${sub.job.id}`); if (["done", "failed"].includes(job.status)) break; await sleep(500); }
      if (job.status !== "done") throw new Error("The job " + job.status + ": " + (job.error || "timed out"));
      showAssessment(job.result.assessment_id, $("liveout"));
    } catch (e) { $("liveout").innerHTML = `<div class="note warn">${esc(e.message)}</div>`; } finally { $("live").disabled = false; }
  };
}
async function showAssessment(id, host, extra = "") {
  const a = await sb("GET", `/v1/assessments/${id}`); const d = a.ai_draft;
  host.innerHTML = `<div class="card"><b>Machine draft</b> <span class="badge ${a.status === "draft" ? "syn" : "live"}">${esc(a.status)}</span> ${a.abstained ? badge("no", "abstained") : ""}${extra}${draftHtml(d, a)}
${a.status === "draft" ? `<div class="row"><input id="notes-${id}" maxlength="300" placeholder="Coach notes" value="Reviewed in sandbox." aria-label="Coach notes"><button data-d="approved">Approve as coach</button><button class="alt" data-d="rejected">Reject</button></div>` : ""}</div>`;
  host.querySelectorAll("button[data-d]").forEach((b) => (b.onclick = async () => {
    try { await sb("POST", `/v1/assessments/${id}/review`, { decision: b.dataset.d, notes: $("notes-" + id).value || "ok" }); showAssessment(id, host, extra); if (host.dataset.after) document.dispatchEvent(new CustomEvent("reviewed", { detail: id })); }
    catch (e) { host.insertAdjacentHTML("beforeend", `<div class="note warn">${esc(e.message)}</div>`); }
  }));
}

// ================================================================ motion
const PHASE_COL = ["#67e8f9", "#a5f3fc", "#fde68a", "#fca5a5", "#c4b5fd", "#bbf7d0"];
const prettyPhase = (p) => String(p).replace(/_/g, " ");
const SIDE = (i) => (i === 0 ? "mid" : i % 2 ? "L" : "R");
function drawSkeleton(ctx, L, fi) {
  const W = ctx.canvas.width, H = ctx.canvas.height; ctx.fillStyle = "#05090c"; ctx.fillRect(0, 0, W, H);
  const f = L.frames[fi];
  if (!f) { ctx.fillStyle = "#9bbac4"; ctx.font = "16px system-ui"; ctx.textAlign = "center"; ctx.fillText("No person detected in this frame", W / 2, H / 2); return; }
  const ok = (i) => f[i] && f[i][2] >= L.min_visibility;
  ctx.lineCap = "round"; ctx.lineWidth = 4;
  for (const [a, b] of L.edges) {
    if (!ok(a) || !ok(b)) continue;
    ctx.strokeStyle = (a % 2 && b % 2) ? "#ff7a66" : (!(a % 2) && !(b % 2) && a && b) ? "#22d3ee" : "#e2e8f0";
    ctx.beginPath(); ctx.moveTo(f[a][0] * W, f[a][1] * H); ctx.lineTo(f[b][0] * W, f[b][1] * H); ctx.stroke();
  }
  const used = new Set(L.edges.flat());
  used.forEach((i) => { if (!ok(i)) return; ctx.fillStyle = "#fff"; ctx.beginPath(); ctx.arc(f[i][0] * W, f[i][1] * H, 4.5, 0, 7); ctx.fill(); });
}
function linePath(pts, x, y, gap) {
  const segs = []; let cur = [];
  pts.forEach((p, i) => { if (i && p.t - pts[i - 1].t > gap) { segs.push(cur); cur = []; } cur.push(p); }); if (cur.length) segs.push(cur);
  return segs.map((s) => (s.length === 1 ? `<circle cx="${x(s[0].t).toFixed(1)}" cy="${y(s[0].v).toFixed(1)}" r="2.5" fill="#22d3ee"/>` : `<polyline fill="none" stroke="#22d3ee" stroke-width="2.2" stroke-linejoin="round" points="${s.map((p) => `${x(p.t).toFixed(1)},${y(p.v).toFixed(1)}`).join(" ")}"/>`)).join("");
}

async function motion(app) {
  const idx = await once("/api/public/motion/clips");
  let clip = idx.clips[0];
  app.innerHTML = `<div class="room motion"><div class="wrap">
<div class="room-head"><h1>Observed motion, calculated</h1>
<p style="max-width:68ch">A pose model finds 33 body landmarks in every frame. Praxis turns them into timestamped joint angles, drops anything it couldn't see, and never fills a gap by guessing. The original, the overlay and the reconstruction play in sync.</p></div>
<p class="small asknote" style="color:#b7c9d1"><b>What this is.</b> MediaPipe Pose ran <b>locally</b> on each clip ${badge("pre")}; the saved landmarks drive this page, including the skeleton drawn live in your browser. Angles are <b>2D estimates in the image plane</b> from one camera view. They aren't calibrated biomechanics and make no claim about speed, force or injury.</p>
<div class="row"><b>Clip</b>${idx.clips.map((c) => `<button class="alt sm clipbtn" data-id="${c.id}" aria-pressed="${c.id === clip.id}">${esc(c.title)}</button>`).join("")}</div>
<div id="stage"><div class="loading">Loading landmarks…</div></div>
<details class="tech" style="margin-top:36px"><summary>Technical: mathematical test fixture ${badge("syn")}</summary>
<p class="small">The drawn stick figure below isn't a person and no pose model ran on it. Its angles are scripted so the angle, occlusion-gap and rendering code can be tested against known answers (recovered within 0.005 degrees, <a href="/source/tests/test_motion.py">test</a>). It isn't athlete footage.</p>
<div class="grid g2" style="max-width:640px"><video controls muted playsinline preload="none" src="/static/media/synthetic_overlay.mp4" style="width:100%;border-radius:10px" aria-label="Synthetic stick figure with scripted angles"></video><video controls muted playsinline preload="none" src="/static/media/synthetic_skeleton.mp4" style="width:100%;border-radius:10px" aria-label="Skeleton of the synthetic fixture"></video></div></details>
</div></div>`;
  let stop = () => {};
  const pick = async (c) => { stop(); clip = c; document.querySelectorAll(".clipbtn").forEach((b) => b.setAttribute("aria-pressed", b.dataset.id === c.id)); stop = await stageFor(c, $("stage")); };
  document.querySelectorAll(".clipbtn").forEach((b) => (b.onclick = () => pick(idx.clips.find((c) => c.id === b.dataset.id))));
  cleanup = () => stop();
  await pick(clip);
}

async function stageFor(c, host) {
  host.innerHTML = `<div class="loading">Loading landmarks and angles…</div>`;
  const [L, A, lic] = await Promise.all([once(`${c.dir}/landmarks.json`), once(`${c.dir}/angles.json`), once("/api/public/motion/clips")]);
  const license = lic.license, durMs = Math.round(c.seconds * 1000), fps = c.fps;
  const metrics = [...new Set(A.records.map((r) => r.metric))].sort();
  let metric = metrics.includes("trunk_lean") ? "trunk_lean" : metrics[0];
  const hasPhases = c.phases.length > 0;
  host.innerHTML = `
<div class="analysis" id="analysis">
<div class="theatre">
 <div class="pane"><span class="lbl">ORIGINAL</span><video id="v1" src="${c.dir}/source.mp4" muted playsinline preload="auto" aria-label="Original golf clip"></video></div>
 <div class="pane"><span class="lbl">ANNOTATED (MediaPipe overlay)</span><video id="v2" src="${c.dir}/annotated.mp4" muted playsinline preload="auto" aria-label="The same clip with landmarks drawn by MediaPipe"></video></div>
 <div class="pane"><span class="lbl">RECONSTRUCTED FROM LANDMARKS</span><canvas id="cv" width="360" height="640" role="img" aria-label="Skeleton reconstructed from the saved landmark coordinates, in sync with the video"></canvas></div>
</div>
<div class="ctrl"><button id="pp" class="sm" aria-label="Play or pause both videos">Play</button><button id="back" class="alt sm" aria-label="Back one frame">◀ frame</button><button id="fwd" class="alt sm" aria-label="Forward one frame">frame ▶</button>
<input id="seek" type="range" min="0" max="${durMs}" value="0" step="${Math.round(1000 / fps)}" aria-label="Time in milliseconds"><span class="mono" id="clock">0 ms · frame 0</span>
<label>Speed <select id="spd"><option value="0.25">0.25×</option><option value="0.5" selected>0.5×</option><option value="1">1×</option></select></label><button id="fs" class="alt sm" type="button" aria-label="Full screen analysis">Full screen</button></div>
<div class="readout"><div><span class="rl" id="rlabel">Selected metric</span><b id="rvalue">–</b></div><div><span class="rl">Phase (approximate)</span><b id="curphase">–</b></div><div><span class="rl">Time</span><b id="rtime">0 ms</b></div></div>
</div>
<h3>Joint angles over time ${badge("pre")}</h3>
<div class="row"><label>Metric <select id="metric">${metrics.map((m) => `<option value="${m}" ${m === metric ? "selected" : ""}>${prettyPhase(m)}</option>`).join("")}</select></label><span class="small muted" id="cov"></span></div>
<div id="angle"></div>
<p class="small muted">Click the chart to jump to that moment. A break in the line means the landmark wasn't visible enough (confidence below ${L.min_visibility}), or the limb was hidden from this camera. Those frames are dropped, never interpolated.</p>
<details><summary>Timestamped values for this metric (first 40 rows)</summary><div class="scroll"><table id="rows"></table></div><p class="small"><a href="${c.dir}/angles.json">angles.json</a> · <a href="${c.dir}/landmarks.json">landmarks.json</a> · <a href="${c.dir}/analysis.json">analysis.json</a></p></details>
<h3 style="margin-top:30px">Movement phases ${badge("rule", "Rule-based, approximate")}</h3><div id="phasebox"></div>
<h3 style="margin-top:30px">Reference comparison ${c.comparison ? badge("hyp") : ""}</h3><div id="refbox"></div>
<details class="tech" style="margin-top:30px"><summary>Provenance, detection coverage and method</summary>
<h3>Detection coverage</h3><div class="scroll"><table><tr><th>Metric</th><th>Frames measured</th></tr>${Object.entries(c.coverage).map(([k, v]) => `<tr><td>${prettyPhase(k)}</td><td>${(v * 100).toFixed(0)}% ${v < 0.5 ? "<span class='badge no'>mostly hidden</span>" : ""}</td></tr>`).join("")}</table></div>
<h3 style="margin-top:20px">Where this footage comes from</h3>
<div class="grid g2"><div class="card"><dl class="kv"><dt>Clip</dt><dd><a href="${esc(c.page)}">${esc(c.title)}</a> (${esc(c.view)})</dd><dt>Creator</dt><dd><a href="${esc(license.creator_url)}">${esc(license.creator)}</a> on Pexels</dd><dt>License</dt><dd><a href="${esc(license.url)}">${esc(license.name)}</a>, checked ${esc(license.checked_on)}. Attribution isn't required; it is given anyway.</dd><dt>Subject</dt><dd>${esc(license.subject_age_note)}</dd><dt>File hash</dt><dd class="mono">${esc(c.source_sha256.slice(0, 16))}…</dd></dl>
<p class="small">The license's limits, as noted: ${license.limits_noted.map(esc).join(" ")} This page respects them: the clips are shown unaltered in meaning, credited, and not offered for download as products.</p></div>
<div class="card"><dl class="kv"><dt>Model</dt><dd>${esc(c.inference.tool)}, complexity ${c.inference.model_complexity} (the smaller bundled model)</dd><dt>Versions</dt><dd>MediaPipe ${esc(c.inference.mediapipe)}, OpenCV ${esc(c.inference.opencv)}</dd><dt>Ran on</dt><dd>${esc(c.inference.ran_on)}</dd><dt>Frames</dt><dd>${c.frames} at ${c.fps} fps, ${c.seconds.toFixed(2)} s, with a detected person in every frame</dd><dt>Script</dt><dd><a href="/source/scripts/analyze_golf_footage.py"><code>scripts/analyze_golf_footage.py</code></a></dd></dl>
<p class="small muted">No facial recognition is used or possible here; the pose model returns body landmark coordinates only.</p></div></div></details>`;

  const v1 = $("v1"), v2 = $("v2"), cv = $("cv"), ctx = cv.getContext("2d");
  let dragging = false, raf = 0, alive = true;
  const byMetric = {}; A.records.forEach((r) => (byMetric[r.metric] ||= []).push(r)); Object.values(byMetric).forEach((a) => a.sort((x, y) => x.t_ms - y.t_ms));
  $("fs").hidden = !document.fullscreenEnabled;
  $("fs").onclick = () => { const el = $("analysis"); if (document.fullscreenElement) document.exitFullscreen(); else el.requestFullscreen().catch(() => {}); };
  v1.playbackRate = v2.playbackRate = 0.5;
  const frameAt = (t) => Math.max(0, Math.min(L.frames.length - 1, Math.round(t * fps)));
  const xScale = (W) => (t) => 46 + (t / durMs) * (W - 62);
  const chartW = 900, chartH = 250;
  function buildAngle() {
    $("rlabel").textContent = prettyPhase(metric);
    const pts = A.records.filter((r) => r.metric === metric).map((r) => ({ t: r.t_ms, v: r.value, c: r.confidence }));
    const cvg = c.coverage[metric];
    $("cov").textContent = `${pts.length} measurements in ${c.frames} frames${cvg != null ? ` (${(cvg * 100).toFixed(0)}% coverage)` : ""}`;
    if (!pts.length) { $("angle").innerHTML = `<div class="note">This metric was never visible enough in this clip to measure.</div>`; $("rows").innerHTML = ""; return; }
    const vs = pts.map((p) => p.v), lo = Math.floor(Math.min(...vs) / 10) * 10 - 5, hi = Math.ceil(Math.max(...vs) / 10) * 10 + 5;
    const x = xScale(chartW), y = (v) => chartH - 30 - ((v - lo) / (hi - lo)) * (chartH - 50);
    const bands = hasPhases ? c.phases.map((p, i) => `<rect x="${x(p.start_ms)}" y="10" width="${Math.max(1, x(p.end_ms) - x(p.start_ms))}" height="${chartH - 40}" fill="${PHASE_COL[i % 6]}" opacity=".13"/>`).join("") : "";
    const ticks = Array.from({ length: 5 }, (_, i) => lo + ((hi - lo) * i) / 4);
    $("angle").innerHTML = `<svg class="chart" id="achart" viewBox="0 0 ${chartW} ${chartH}" role="img" aria-label="${prettyPhase(metric)} in degrees over time, with the current playback position">${bands}${ticks.map((v) => `<line x1="46" x2="${chartW - 16}" y1="${y(v)}" y2="${y(v)}" stroke="#27414d"/><text x="40" y="${y(v) + 4}" text-anchor="end">${Math.round(v)}°</text>`).join("")}
${[0, 0.25, 0.5, 0.75, 1].map((f) => `<text x="${x(f * durMs)}" y="${chartH - 8}" text-anchor="middle">${(f * c.seconds).toFixed(1)} s</text>`).join("")}${linePath(pts, x, y, 90)}<line id="ph" x1="46" x2="46" y1="8" y2="${chartH - 28}" stroke="#fbbf24" stroke-width="2"/></svg>`;
    $("achart").onclick = (e) => { const r = e.currentTarget.getBoundingClientRect(); const px = ((e.clientX - r.left) / r.width) * chartW; seek(Math.max(0, Math.min(durMs, ((px - 46) / (chartW - 62)) * durMs))); };
    $("rows").innerHTML = `<tr><th>t (ms)</th><th>value (°)</th><th>confidence</th></tr>` + pts.slice(0, 40).map((p) => `<tr><td>${p.t}</td><td>${p.v}</td><td>${p.c}</td></tr>`).join("");
  }
  function buildPhases() {
    if (!hasPhases) { const n = c.phase_notes || {}; $("phasebox").innerHTML = `<div class="note warn"><b>Phases withheld.</b> ${esc(n.reason || "The evidence in this clip doesn't support phase boundaries.")} Showing nothing is the intended behavior: guessing would look more precise than the data allows.</div>`; return; }
    const n = c.phase_notes || {};
    $("phasebox").innerHTML = `<div class="phases" role="img" aria-label="Phase timeline">${c.phases.map((p, i) => `<div style="flex:${p.end_ms - p.start_ms};background:${PHASE_COL[i % 6]}" title="${esc(prettyPhase(p.phase))}: ${p.start_ms}–${p.end_ms} ms">${esc(prettyPhase(p.phase))}</div>`).join("")}</div>
<p class="small">${esc(c.phases[0].method)}. ${esc(n.caution || "")} The top of the backswing at ${n.top_ms} ms was checked by eye against the frames; ball contact can't be located exactly from wrist height alone, so it's shown as a window.</p>`;
  }
  function buildRef() {
    if (!c.comparison) { $("refbox").innerHTML = `<div class="note">No comparison is shown for this clip: with phases withheld and the trunk partly hidden from this angle, there's no defensible window to compare.</div>`; return; }
    const m = c.comparison;
    once(`${c.dir}/comparison.json`).then((cmp) => {
      const s = cmp.series, W = 900, H = 200, t0 = s[0].t_ms, t1 = s[s.length - 1].t_ms, vs = s.flatMap((r) => [r.measured, r.reference]), lo = Math.floor(Math.min(...vs)) - 2, hi = Math.ceil(Math.max(...vs)) + 2;
      const x = (t) => 46 + ((t - t0) / (t1 - t0)) * (W - 62), y = (v) => H - 30 - ((v - lo) / (hi - lo)) * (H - 50);
      $("refbox").innerHTML = `<div class="note" style="border-color:#fb7185"><b>This reference is hypothetical.</b> It is defined as "${esc(m.reference.definition)}" (${m.reference.address_value_deg}°). It is <b>not</b> a coach-approved model swing, a pro swing, or a coaching standard. It only demonstrates how a comparison is computed and displayed. Approved by: ${esc(m.reference_approved_by)}.</div>
<svg class="chart" id="rchart" viewBox="0 0 ${W} ${H}" role="img" aria-label="Measured trunk angle compared with a constant hypothetical reference"><polyline fill="none" stroke="#22d3ee" stroke-width="2.4" points="${s.map((r) => `${x(r.t_ms).toFixed(1)},${y(r.measured).toFixed(1)}`).join(" ")}"/><polyline fill="none" stroke="#fb7185" stroke-width="2" stroke-dasharray="6 5" points="${s.map((r) => `${x(r.t_ms).toFixed(1)},${y(r.reference).toFixed(1)}`).join(" ")}"/>
${[lo + 2, (lo + hi) / 2, hi - 2].map((v) => `<text x="40" y="${y(v) + 4}" text-anchor="end">${Math.round(v)}°</text>`).join("")}<text x="${W - 20}" y="22" text-anchor="end" style="fill:#22d3ee">measured</text><text x="${W - 20}" y="40" text-anchor="end" style="fill:#fb7185">hypothetical reference</text><line id="rph" x1="46" x2="46" y1="8" y2="${H - 28}" stroke="#fbbf24" stroke-width="2" opacity="0"/></svg>
<p class="small">Window ${m.window_ms[0]}–${m.window_ms[1]} ms (${m.samples_measured} measured samples). Mean absolute difference ${m.mean_abs_diff_deg}°, maximum ${m.max_abs_diff_deg}°. ${esc(m.notice)}</p>`;
      $("rchart").dataset.t0 = t0; $("rchart").dataset.t1 = t1;
    });
  }
  function seek(ms) { v1.currentTime = ms / 1000; v2.currentTime = ms / 1000; paint(); }
  function paint() {
    const t = v1.currentTime, ms = Math.round(t * 1000), fi = frameAt(t);
    drawSkeleton(ctx, L, fi);
    if (!dragging) $("seek").value = ms;
    $("clock").textContent = `${ms} ms · frame ${fi}`;
    $("rtime").textContent = `${(ms / 1000).toFixed(2)} s`;
    { const arr = byMetric[metric] || []; let best = null, bd = 1e9; for (const r of arr) { const d = Math.abs(r.t_ms - ms); if (d < bd) { bd = d; best = r; } else if (r.t_ms > ms) break; }
      $("rvalue").textContent = best && bd <= 1500 / fps ? `${best.value.toFixed(1)}°` : "not visible"; }
    const ph = $("ph"); if (ph) { const px = 46 + (ms / durMs) * (chartW - 62); ph.setAttribute("x1", px); ph.setAttribute("x2", px); }
    const rp = $("rph"), rc = $("rchart"); if (rp && rc) { const a = +rc.dataset.t0, b = +rc.dataset.t1; if (ms >= a && ms <= b) { const px = 46 + ((ms - a) / (b - a)) * 838; rp.setAttribute("x1", px); rp.setAttribute("x2", px); rp.setAttribute("opacity", 1); } else rp.setAttribute("opacity", 0); }
    const cur = hasPhases ? c.phases.find((p) => ms >= p.start_ms && ms < p.end_ms) : null;
    $("curphase").textContent = hasPhases ? (cur ? prettyPhase(cur.phase) : "–") : "withheld for this clip";
  }
  function tick() {
    if (!alive) return;
    if (!v1.paused && Math.abs(v2.currentTime - v1.currentTime) > 0.12) v2.currentTime = v1.currentTime;
    paint(); raf = requestAnimationFrame(tick);
  }
  const setLabel = () => ($("pp").textContent = v1.paused ? "Play" : "Pause");
  $("pp").onclick = () => { if (v1.paused) { if (v1.ended) seek(0); v2.currentTime = v1.currentTime; v1.play(); v2.play(); } else { v1.pause(); v2.pause(); v2.currentTime = v1.currentTime; } setLabel(); };
  v1.onended = () => { v2.pause(); setLabel(); };
  $("back").onclick = () => { v1.pause(); v2.pause(); seek(Math.max(0, v1.currentTime * 1000 - 1000 / fps)); setLabel(); };
  $("fwd").onclick = () => { v1.pause(); v2.pause(); seek(Math.min(durMs, v1.currentTime * 1000 + 1000 / fps)); setLabel(); };
  $("seek").oninput = (e) => { dragging = true; seek(+e.target.value); }; $("seek").onchange = () => (dragging = false);
  $("spd").onchange = (e) => { v1.playbackRate = v2.playbackRate = +e.target.value; };
  $("metric").onchange = (e) => { metric = e.target.value; buildAngle(); paint(); };
  buildAngle(); buildPhases(); buildRef(); paint(); tick();
  return () => { alive = false; cancelAnimationFrame(raf); v1.pause(); v2.pause(); };
}

// ================================================================ field (parent submits) 
let lastSession = null; // { id, athleteIdx, athleteName, event, clip, clipTitle }
const EVENTS = ["Saturday practice round (fictional)", "Club clinic, warm-up swings (fictional)", "Driving-range lesson (fictional)"];
const ATHLETES = ["Avery (fictional)", "Jordan (fictional)"];
function metricSummary(rows) {
  const by = {}; rows.forEach((r) => { (by[r.metric] ||= []).push(r); });
  return Object.entries(by).map(([m, rs]) => { const v = rs.map((r) => Number(r.value)); return { metric: m, n: rs.length, min: Math.min(...v), max: Math.max(...v), mean: v.reduce((a, b) => a + b, 0) / v.length, conf: Math.min(...rs.map((r) => Number(r.confidence))), method: rs[0].method, source: rs[0].source }; });
}
const summaryTable = (s) => `<div class="scroll"><table><tr><th>Metric</th><th>Samples</th><th>Min</th><th>Mean</th><th>Max</th><th>Lowest confidence</th></tr>${s.map((x) => `<tr><td>${prettyPhase(x.metric)}</td><td>${x.n}</td><td>${x.min.toFixed(1)}°</td><td>${x.mean.toFixed(1)}°</td><td>${x.max.toFixed(1)}°</td><td>${x.conf.toFixed(2)}</td></tr>`).join("")}</table></div><p class="small muted">Source: <code>${esc((s[0] || {}).source)}</code>. ${esc((s[0] || {}).method)}.</p>`;

async function field(app) {
  const idx = await once("/api/public/motion/clips");
  let st = { a: 0, e: 0, clip: idx.clips[0].id };
  app.innerHTML = `<div class="room field"><div class="wrap">
<div class="room-head"><h1>A parent submits a clip</h1>
<p style="max-width:68ch">A fictional parent chooses an athlete, a sport, an event and a licensed sample clip. Each button below sends a real request to the same <code>/v1</code> API a customer would use, inside a private sandbox, and writes real rows to PostgreSQL. There are no uploads and no accounts.</p></div>
<p class="small asknote"><b>Fictional people.</b> The parent, athletes and events are invented; the clips are licensed stock footage of adults. Pose analysis ran offline ${badge("pre")}. The API stores those measurements, retrieves criteria with pgvector ${badge("live")} and drafts cited observations ${badge("rule")}.</p>
<div class="flow">
<div class="flowset">
<h2>1. Who and what</h2>
<div class="fld"><label for="fa">Athlete</label><select id="fa">${ATHLETES.map((a, i) => `<option value="${i}">${a}</option>`).join("")}</select></div>
<div class="fld"><label for="fs">Sport</label><select id="fs"><option>Golf</option><option disabled>Track (roadmap)</option><option disabled>Swimming (roadmap)</option><option disabled>Baseball (roadmap)</option><option disabled>Cheer (roadmap)</option></select><span class="small muted">Only golf has a rubric and licensed footage so far.</span></div>
<div class="fld"><label for="fe">Event</label><select id="fe">${EVENTS.map((a, i) => `<option value="${i}">${a}</option>`).join("")}</select></div>
<h2>2. Choose a clip</h2>
<div class="clipopts" role="group" aria-label="Licensed clips">${idx.clips.map((c) => `<button type="button" class="clipopt" data-id="${c.id}" aria-pressed="${c.id === st.clip}"><video src="${c.dir}/source.mp4#t=1" muted playsinline preload="metadata" aria-hidden="true"></video><span><b>${esc(c.title)}</b><br><span class="small muted">${esc(c.view)}</span></span></button>`).join("")}</div>
<p class="credit">Clips by <a href="${esc(idx.license.creator_url)}">${esc(idx.license.creator)}</a> on Pexels (<a href="${esc(idx.license.url)}">${esc(idx.license.name)}</a>).</p>
</div>
<div class="flowrun">
<h2>3. Submit and follow it through</h2>
<div class="prev"><video id="fpv" src="${idx.clips[0].dir}/source.mp4" muted loop playsinline controls preload="metadata" aria-label="Preview of the selected clip"></video></div>
<div class="row"><button id="send">Submit for analysis</button><span class="small muted" id="sbinfo">A private sandbox is created the first time you click.</span></div>
<ol class="pipe" id="pipe" aria-label="Submission progress"><li data-s="1"><b>Submitted</b><span>Waiting</span></li><li data-s="2"><b>Analysis stored</b><span>Waiting</span></li><li data-s="3"><b>Coach review</b><span>Waiting</span></li></ol>
</div></div>
<div id="fout"></div>
<div id="fnext"></div>
<details class="tech devcon"><summary>Developer console: API calls from this page</summary>${logBox()}</details>
</div></div>`;
  const pipe = (n, state, text) => { const li = document.querySelector(`#pipe li[data-s="${n}"]`); if (li) { li.dataset.state = state; li.lastChild.textContent = text; } };
  $("fa").onchange = (e) => (st.a = +e.target.value); $("fe").onchange = (e) => (st.e = +e.target.value);
  document.querySelectorAll(".clipopt").forEach((b) => (b.onclick = () => { st.clip = b.dataset.id; document.querySelectorAll(".clipopt").forEach((x) => x.setAttribute("aria-pressed", x === b)); const c = idx.clips.find((q) => q.id === st.clip); $("fpv").src = c.dir + "/source.mp4"; }));
  let lastBody = null;
  $("send").onclick = async () => {
    $("send").disabled = true; $("fout").innerHTML = ""; [1, 2, 3].forEach((n) => pipe(n, "", "Waiting")); pipe(1, "active", "Sending to the API…");
    try {
      await ensureSandbox($("sbinfo"));
      const clip = idx.clips.find((c) => c.id === st.clip);
      lastBody = { rubric_id: sandbox.rubric_ids.golf, athlete_id: sandbox.athlete_ids[st.a], clip_id: st.clip, event: EVENTS[st.e], request_key: rk() };
      const r = await sb("POST", "/v1/motion/sessions", lastBody);
      pipe(1, "done", `POST /v1/motion/sessions: ${r.created ? "created" : "found existing"}`); pipe(2, "active", "Reading measurements back…");
      const rows = await sb("GET", `/v1/assessments/${r.assessment_id}/metrics`);
      pipe(2, "done", `${r.metrics_inserted} measurements in PostgreSQL`); pipe(3, "active", `Assessment #${r.assessment_id} is a draft awaiting a coach`);
      lastSession = { id: r.assessment_id, athleteIdx: st.a, athleteId: lastBody.athlete_id, athleteName: ATHLETES[st.a], event: EVENTS[st.e], clip: st.clip, clipTitle: clip.title };
      $("fout").innerHTML = `<div class="card"><h3>Submitted ${badge("live")}</h3><p><b>${esc(ATHLETES[st.a])}</b> · golf · ${esc(EVENTS[st.e])} · ${esc(clip.title)}</p>
<p>The API wrote <b>${r.metrics_inserted}</b> timestamped measurements to the <code>metrics</code> table and created assessment <code>#${r.assessment_id}</code> in status <code>draft</code>${r.abstained ? ", and the draft <b>abstained</b> because the evidence was insufficient" : ""}.</p>
<h4>Measured motion, read back from PostgreSQL ${badge("pre", "Measured offline, stored live")}</h4>${summaryTable(metricSummary(rows))}
<div class="row"><a class="btn" href="#/coach">Review it as the coach</a><button class="alt" id="again">Send the same request again</button></div><pre id="idem" hidden></pre></div>`;
      $("again").onclick = async () => { const a = await sb("POST", "/v1/motion/sessions", lastBody); $("idem").hidden = false; $("idem").textContent = `Same request key, same body → created=${a.created}, assessment ${a.assessment_id} (no duplicate rows).`; };
    } catch (e) { pipe(1, "", "Waiting"); $("fout").innerHTML = `<div class="note warn">${esc(e.message)}</div>`; } finally { $("send").disabled = false; }
  };
}

// ================================================================ coach
async function coach(app) {
  const show = await once("/api/public/showcase");
  app.innerHTML = `<div class="room coach"><div class="wrap">
<div class="room-head"><h1>The human decides</h1>
<p style="max-width:68ch">Machine drafts wait in a review inbox with their evidence. A coach approves or rejects each one. The original draft is never overwritten, and exactly one reviewer can win a race to decide.</p></div>
<div id="cbody"></div></div></div>`;
  const body = $("cbody");
  if (!sandbox) {
    const nA = show.records.filter((r) => r.status === "approved").length, nR = show.records.filter((r) => r.status === "rejected").length;
    body.innerHTML = `<div class="kpis">${kpiHtml(show.records.length, "curated records")}${kpiHtml(nA, "approved")}${kpiHtml(nR, "rejected")}${kpiHtml(show.records.filter((r) => r.ai_draft.abstain).length, "abstained")}</div>
<div class="note"><b>No sandbox yet.</b> Submit a clip in <a href="#/field">Field</a> (or a photo in <a href="#/learn">Learn</a>) and its draft appears here for you to review. Meanwhile, these are the curated records built from licensed media. Their coach decisions are ${badge("syn", "synthetic")}: written by the project author as test data, not by a real coach.</div>
<h2 class="dh">Athlete performance ${badge("syn")}</h2><div id="hist"></div>
<details class="tech"><summary>Detailed data view: curated records and their decisions</summary><div class="scroll"><table><tr><th>Record</th><th>Status</th><th>Decision</th><th>Reviewer</th></tr>${show.records.map((r) => `<tr><td>${esc(r.media_ref.replace("sample:photo:", "photo · ").replace("clip:", "clip · "))}${r.ai_draft.abstain ? " " + badge("no", "abstained") : ""}</td><td>${esc(r.status)}</td><td>${esc(r.notes || "")}</td><td class="small">${esc(r.reviewer || "")}</td></tr>`).join("")}</table></div></details>`;
    historyPanel($("hist"), show);
    return;
  }
  body.innerHTML = `<div class="kpis" id="ckpis">${kpiHtml("–", "pending decisions", "k-pend")}${kpiHtml("–", "approved", "k-appr")}${kpiHtml("–", "rejected", "k-rej")}${kpiHtml("–", "drafts in this sandbox", "k-all")}</div>
<div class="cgrid"><div class="inbox"><h2 class="dh">Review inbox ${badge("live")}</h2><div id="inbox" class="small muted">Loading…</div></div><div id="case"><p class="muted">Choose a draft.</p></div></div>
<h2 class="dh">Athlete performance</h2><div id="hist"></div>
<details class="tech devcon"><summary>Developer console: API calls from this page</summary>${logBox()}</details>`;
  async function loadInbox(openId) {
    const page = await sb("GET", "/v1/assessments?limit=50");
    const cnt = (st) => page.items.filter((i) => i.status === st).length;
    $("k-pend").textContent = cnt("draft"); $("k-appr").textContent = cnt("approved"); $("k-rej").textContent = cnt("rejected"); $("k-all").textContent = page.items.length;
    $("inbox").innerHTML = page.items.length ? page.items.slice().reverse().map((i) => `<button class="item" data-id="${i.id}" aria-pressed="false"><span>Assessment #${i.id}</span><span class="badge ${i.status === "draft" ? "syn" : i.status === "approved" ? "live" : "no"}">${esc(i.status)}</span></button>`).join("") : "No drafts yet. Submit one from Field or Learn.";
    $("inbox").querySelectorAll("button.item").forEach((b) => (b.onclick = () => open(+b.dataset.id)));
    if (openId) open(openId); else if (page.items.length) open(page.items[page.items.length - 1].id);
  }
  async function open(id) {
    $("inbox").querySelectorAll("button.item").forEach((b) => b.setAttribute("aria-pressed", +b.dataset.id === id));
    const a = await sb("GET", `/v1/assessments/${id}`);
    const isClip = (a.media_ref || "").startsWith("clip:");
    const meta = `<p class="small"><b>${isClip ? "Golf motion session" : "Plated dish photo"}</b>${a.event_label ? ` · event: ${esc(a.event_label)}` : ""}${lastSession && lastSession.id === id ? ` · athlete: ${esc(lastSession.athleteName)}` : ""}</p>`;
    const host = $("case"); host.dataset.after = "1";
    await showAssessment(id, host, meta);
    if (isClip) { const rows = await sb("GET", `/v1/assessments/${id}/metrics`); host.insertAdjacentHTML("beforeend", `<div class="card" style="margin-top:12px"><h4>Measured motion ${badge("pre", "Measured offline, stored live")}</h4>${summaryTable(metricSummary(rows))}</div>`); }
    if (a.athlete_id) historyFor(a.athlete_id);
  }
  async function historyFor(athleteId) {
    try {
      const t = await sb("GET", `/v1/athletes/${athleteId}/trends`);
      $("hist").dataset.sb = athleteId; const sbBox = `<div class="card"><h4>Your sandbox athlete, approved sessions only ${badge("live")}</h4>${t.length ? trendCharts(t) + `<details class="tech"><summary>Detailed data view: ${t.length} metric and phase rows</summary><p class="small muted">The first 10 are shown; the rest are in the API response.</p>` + trendTable(t.slice(0, 10)) + "</details>" : "<p class='small muted'>Nothing approved yet. Approve the draft above and this table fills in: the trend query counts only coach-approved assessments.</p>"}</div>`;
      $("hist").innerHTML = sbBox + `<div id="curhist" style="margin-top:14px"></div>`; historyPanel($("curhist"), show);
    } catch (e) { $("hist").innerHTML = `<div class="note warn">${esc(e.message)}</div>`; }
  }
  const onRev = (ev) => loadInbox(ev.detail);
  document.addEventListener("reviewed", onRev);
  cleanup = () => document.removeEventListener("reviewed", onRev);
  await loadInbox(lastSession && lastSession.id);
  if (!$("hist").innerHTML) { $("hist").innerHTML = `<div id="curhist"></div>`; historyPanel($("curhist"), show); }
}
const kpiHtml = (v, l, id = "") => `<div class="kpi1"><b${id ? ` id="${id}"` : ""}>${v}</b><span>${l}</span></div>`;
function trendCharts(rows) {
  const groups = {}; rows.forEach((r) => (groups[r.metric + (r.phase ? " · " + r.phase : "")] ||= []).push(r));
  const cells = Object.entries(groups).map(([k, pts]) => {
    const v = pts.map((p) => +p.mean_value), lo = Math.min(...v), hi = Math.max(...v), W = 240, H = 64, pad = 6;
    const x = (i) => pad + (pts.length === 1 ? (W - 2 * pad) / 2 : (i / (pts.length - 1)) * (W - 2 * pad)), y = (val) => H - pad - (hi === lo ? 0.5 : (val - lo) / (hi - lo)) * (H - 2 * pad);
    const line = pts.length > 1 ? `<polyline fill="none" stroke="#0a7f7b" stroke-width="2" points="${v.map((val, i) => `${x(i).toFixed(1)},${y(val).toFixed(1)}`).join(" ")}"/>` : "";
    const dots = v.map((val, i) => `<circle cx="${x(i).toFixed(1)}" cy="${y(val).toFixed(1)}" r="3" fill="#0a7f7b"/>`).join("");
    const d = pts.length > 1 ? v[v.length - 1] - v[0] : null;
    return `<figure class="tc"><figcaption><b>${esc(prettyPhase(k.split(" · ")[0]))}${pts[0].phase && pts[0].phase !== "unlabeled" ? ` <span class="muted">· ${esc(prettyPhase(pts[0].phase))}</span>` : ""}</b></figcaption><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(k)}: ${v.map((n) => n.toFixed(1)).join(", ")} degrees across ${pts.length} approved sessions">${line}${dots}</svg><div class="small"><b>${v[v.length - 1].toFixed(1)}°</b> latest${d !== null ? `, <span class="${d >= 0 ? "up" : "dn"}">${d >= 0 ? "+" : ""}${d.toFixed(1)}° since the first of ${pts.length} sessions</span>` : `, 1 approved session`}</div></figure>`;
  });
  return cells.length ? `<div class="tcs">${cells.join("")}</div>` : "";
}
const trendTable = (t) => `<div class="scroll"><table><tr><th>Metric</th><th>Phase</th><th>Day</th><th>Mean</th><th>Change vs previous</th><th>Source</th></tr>${t.map((r) => `<tr><td>${prettyPhase(r.metric)}</td><td>${esc(r.phase || "")}</td><td>${esc(r.day)}</td><td>${r.mean_value}</td><td>${r.change_from_previous ?? "—"}</td><td>${esc(r.source)}</td></tr>`).join("")}</table></div>`;
async function historyPanel(host, show) {
  const opts = show.athletes;
  host.innerHTML = `<div class="card"><h4>Curated history ${badge("syn")}</h4><p class="small">Read-only records in the curated organization. Jordan's series is synthetic; Riley's two sessions are measured from real footage but approved by a synthetic coach. Query: <code>trend_cte_window</code> (CTE + window function).</p><div class="row"><label>Athlete <select id="ha">${opts.map((a) => `<option value="${a.id}" ${a.name.startsWith("Jordan") ? "selected" : ""}>${esc(a.name)}</option>`).join("")}</select></label></div><div id="hc" aria-live="polite"></div><details class="tech"><summary>Detailed data view: the SQL result behind these charts</summary><div id="hb"></div></details></div>`;
  const go = async () => { $("hb").innerHTML = "…"; $("hc").innerHTML = ""; try { const r = await api("GET", `/api/public/sql/trend_cte_window?athlete_id=${$("ha").value}`); $("hc").innerHTML = r.rows.length ? trendCharts(r.rows) : "<p class='small muted'>No approved sessions for this athlete.</p>"; $("hb").innerHTML = r.rows.length ? trendTable(r.rows) + `<p class="small muted">${r.rows.length} rows in ${r.elapsed_ms} ms.</p>` : "<p class='small muted'>No approved sessions for this athlete.</p>"; } catch (e) { $("hb").textContent = e.message; } };
  $("ha").onchange = go; go();
}

// ================================================================ engineering lab
function md(src) {
  const inline = (t) => esc(t).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>").replace(/\[([^\]]+)\]\((\/[^)\s]+|https:\/\/[^)\s]+|#[^)\s]*)\)/g, '<a href="$2">$1</a>');
  const out = []; let list = null, tbl = [], code = null;
  const flushT = () => { if (tbl.length) { const rows = tbl.filter((r) => !/^\|\s*:?-/.test(r)).map((r) => r.replace(/^\||\|$/g, "").split("|").map((c) => c.trim())); out.push(`<div class="scroll"><table><tr>${rows[0].map((c) => `<th>${inline(c)}</th>`).join("")}</tr>${rows.slice(1).map((r) => `<tr>${r.map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`).join("")}</table></div>`); tbl = []; } };
  const flushL = () => { if (list) { out.push(`</${list}>`); list = null; } };
  for (const line of src.split("\n")) {
    if (line.startsWith("```")) { if (code === null) { flushT(); flushL(); code = []; } else { out.push(`<pre>${esc(code.join("\n"))}</pre>`); code = null; } continue; }
    if (code !== null) { code.push(line); continue; }
    if (line.startsWith("|")) { flushL(); tbl.push(line); continue; } flushT();
    const ul = line.match(/^- (.*)/), ol = line.match(/^\d+\. (.*)/);
    if (ul || ol) { const k = ul ? "ul" : "ol"; if (list !== k) { flushL(); out.push(`<${k}>`); list = k; } out.push(`<li>${inline((ul || ol)[1])}</li>`); continue; }
    flushL();
    const h = line.match(/^(#{1,4}) (.*)/); if (h) out.push(`<h${Math.min(5, h[1].length + 2)}>${inline(h[2])}</h${Math.min(5, h[1].length + 2)}>`); else if (line.trim()) out.push(`<p>${inline(line)}</p>`);
  }
  flushT(); flushL(); return out.join("\n");
}
const stat = { yes: badge("live", "yes"), no: badge("no", "no"), partial: badge("syn", "partial"), preprocessed: badge("pre", "replayed"), pending: badge("road", "pending") };
const OPEN_BY_DEFAULT = new Set(["domains", "sql", "selfcheck", "api", "retrieval", "bench", "arch", "case", "docs"]);   // heavy reference tables (map, status, models, limits) start collapsed
const section = (id, title, inner) => `<details class="labsec" id="lab-${id}"${OPEN_BY_DEFAULT.has(id) ? " open" : ""}><summary><h2>${title}</h2></summary><div class="secbody">${inner}</div></details>`;
const LAB_ALIAS = { case: "journal", selfcheck: "api", status: "assurance", map: "sql", bench: "assurance", retrieval: "ai", models: "ai", limits: "docs" };
function openSection(id, scroll = true) {
  const direct = document.getElementById("panel-" + id), sec = document.getElementById("lab-" + id);
  const pid = direct ? id : sec ? sec.closest(".labpanel").dataset.p : (LAB_ALIAS[id] || "sql");
  document.querySelectorAll(".labpanel").forEach((p) => (p.hidden = p.dataset.p !== pid));
  document.querySelectorAll(".labnav a").forEach((a) => (a.dataset.s === pid ? a.setAttribute("aria-current", "location") : a.removeAttribute("aria-current")));
  if (sec && sec.tagName === "DETAILS") sec.open = true;
  if (scroll) (sec && !direct ? sec : document.querySelector(".labmain")).scrollIntoView();
  return pid;
}

async function lab(app) {
  const [ev, cur, show] = await Promise.all([once("/api/public/evidence"), once("/api/public/curated"), once("/api/public/showcase")]);
  const [cmap, rq, lm, fid] = await Promise.all(["competency_map", "retrieval_eval", "local_models_eval", "neural_fidelity"].map((n) => once(`/source/docs/evidence/${n}.json`).catch(() => null)));
  const sm = ev.files["status_matrix.json"], tr = ev.files["test_results.json"];
  const [journal, one, walk, lim] = await Promise.all(["ENGINEERING_JOURNAL", "ONE_PAGER", "WALKTHROUGH", "LIMITATIONS"].map((n) => gfetch(`/source/docs/${n}.md`).then((r) => (r.ok ? r.text() : "")).catch(() => "")));
  const domainsHtml = await domainsLab().catch((e) => `<div class="note warn">${esc(e.message)}</div>`);
  const bm = ((ev.database_runs.find((r) => r.kind === "benchmark") || {}).result) || null;
  const nav = [["sql", "PostgreSQL and SQL"], ["api", "Python and FastAPI"], ["ai", "AI and retrieval"], ["assurance", "Engineering assurance"], ["domains", "Domains"], ["arch", "System architecture"], ["journal", "Engineering journal"], ["docs", "Documentation and limits"]];
  const assurance = `<section class="labsec"><h2>Guarantees and how each is tested ${badge("live")}</h2><p>Each row names a property, the test that fails if it breaks, and the live check that runs in your browser. The tests run against a real PostgreSQL 16 as a non-owner role, so row-level security is in force.</p><div class="scroll"><table><thead><tr><th>Property</th><th>Test</th><th>Live evidence</th></tr></thead><tbody>
<tr><td>Idempotent submissions: the same key and body returns the stored result (<code>created=false</code>); the same key with a different payload is 409</td><td><a href="/source/tests/test_api_integration.py">test_idempotent_submission</a>, <a href="/source/tests/test_motion_sessions.py">test_same_key_*</a></td><td>Field: "Send the same request again"</td></tr>
<tr><td>Concurrent duplicates create one row</td><td><a href="/source/tests/test_api_integration.py">test_concurrent_identical_submissions_create_one_row</a></td><td>Unique <code>(org_id, request_key)</code> constraint</td></tr>
<tr><td>Atomic review: exactly one reviewer wins (200, then 409)</td><td><a href="/source/tests/test_api_integration.py">test_concurrent_review_exactly_one_wins</a>, <a href="/source/tests/test_api_integration.py">test_review_rolls_back_atomically</a></td><td>Self-check: "Coach review is atomic"</td></tr>
<tr><td>Row-level security: one sandbox cannot read another's rows</td><td><a href="/source/tests/test_api_integration.py">test_cross_tenant_denial</a>, <a href="/source/tests/test_api_integration.py">test_row_level_security_in_sql_itself</a></td><td>Self-check: HTTP 404 from a second sandbox</td></tr>
<tr><td>The original machine draft can't be rewritten</td><td><a href="/source/tests/test_api_integration.py">test_ai_draft_is_immutable_in_the_database</a></td><td>SQL lab: <code>ai_vs_coach</code></td></tr>
<tr><td>Public SQL is inert: typed and bound parameters, read-only transaction</td><td><a href="/source/tests/test_api_integration.py">test_sql_injection_attempt_is_inert</a></td><td>Documented in <a href="/source/docs/SECURITY.md">SECURITY.md</a></td></tr></tbody></table></div></section>`;
  app.innerHTML = `<div class="room lab"><div class="wrap">
<div class="room-head"><h1>Inspect the engineering</h1><p style="max-width:70ch">PostgreSQL, SQL and FastAPI first: the schema, row-level security, the job queue, migrations, tests and measurements. The AI parts sit behind validators and a human reviewer. Everything here is open and read-only.</p></div>
<div class="kpis">${kpiHtml(tr ? tr.passed : "n/a", "tests passing against PostgreSQL")}${kpiHtml("…", "documented OpenAPI paths (read live)", "kpi-paths")}${kpiHtml(rq ? rq.overall.neural.recall_at_1.toFixed(2) + " vs " + rq.overall.lexical.recall_at_1.toFixed(2) : "n/a", "recall@1, neural vs lexical, 60 queries")}</div>
<div class="labbar" id="lab-index"><nav class="labnav" aria-label="Lab sections"><ul>${nav.map(([k, t]) => `<li><a href="#/lab/${k}" data-s="${k}">${t}</a></li>`).join("")}</ul></nav>
<div class="labctl"><button type="button" class="alt sm" id="expandall">Expand all</button><button type="button" class="alt sm" id="collapseall">Collapse all</button></div></div>
<div class="labmain">
<div class="labpanel" id="panel-sql" data-p="sql" role="region" aria-label="PostgreSQL and SQL">
${section("sql", `SQL lab ${badge("live")}`, `<p>Curated, read-only queries against the curated organization. You pick a query by name and can't send your own SQL. Each runs in a <code>READ ONLY</code> transaction with a statement timeout and bound parameters.</p><div class="row"><label>Query <select id="sqlname"></select></label><span id="sqlparams"></span><label><input type="checkbox" id="sqlplan" checked> Show <code>EXPLAIN (ANALYZE, BUFFERS)</code></label><button id="sqlrun">Run</button></div><p class="muted small" id="sqlexplain"></p><h4>SQL</h4><pre id="sqltext"></pre><h4>Rows</h4><div class="scroll" id="sqlrows"></div><h4>Plan</h4><pre id="sqlplanout">Run a query to see its plan.</pre>`)}
${section("map", "PostgreSQL and FastAPI competency map", `<p>Each skill links to the code, the test, and the measured result behind it. Where a claim is limited, the limit sits next to it.</p><div class="scroll">${cmap ? `<table><thead><tr><th>Skill</th><th>Code</th><th>Tests and measurements</th><th>Limits</th></tr></thead><tbody>${cmap.skills.map((s) => `<tr><td><b>${esc(s.skill)}</b></td><td>${s.code.map((x) => `<a href="/source/${esc(x.path)}">${esc(x.label)}</a>`).join("<br>")}</td><td>${s.evidence.map((x) => `<a href="/source/${esc(x.path)}">${esc(x.label)}</a>`).join("<br>")}</td><td class="small">${esc(s.limits)}</td></tr>`).join("")}</tbody></table>` : "Not available."}</div>`)}
</div>
<div class="labpanel" id="panel-api" data-p="api" role="region" aria-label="Python and FastAPI" hidden>
${section("selfcheck", `Live self-check ${badge("live")}`, `<p>This runs the main path against this deployment from <i>your</i> browser: database readiness, the SQL lab, the API docs, sandbox creation, a motion submission, a coach review, and the trend query. Each line is a real request.</p><div class="row"><button id="runcheck">Run the self-check</button></div><div id="checkout"></div>`)}
${section("api", `API ${badge("live")}`, `<p>The contract is in the <a href="/docs">interactive OpenAPI docs</a> (<a href="/openapi.json">JSON</a>). Public read-only endpoints need no credentials:</p><pre>curl -s HOST/api/public/status
curl -s "HOST/api/public/sql/retrieval_quality"
curl -s "HOST/api/public/sql/vector_retrieval_neural?rubric_id=4&amp;query=dark+patch"
curl -s -X POST HOST/api/public/demo-session        # returns a sandbox token
curl -s HOST/v1/me -H "X-Demo-Session: TOKEN"</pre><p class="small muted">Privileged operations (private tenants, knowledge ingestion) need an API key that never reaches the browser. Sandboxes can't ingest knowledge, can't write to curated data, and are limited by quota and expiry.</p>`)}
</div>
<div class="labpanel" id="panel-ai" data-p="ai" role="region" aria-label="AI and retrieval" hidden>
${section("retrieval", `Retrieval quality: lexical vs neural ${badge("live")}`, retrievalHtml(rq, fid))}
${section("models", `Local model runs ${badge("pre")}`, modelsHtml(lm))}
</div>
<div class="labpanel" id="panel-assurance" data-p="assurance" role="region" aria-label="Engineering assurance" hidden>
${assurance}
${section("status", "Status matrix", `<p>What exists, what has a test, and what is deployed. Generated from <a href="/source/docs/evidence/status_matrix.json">status_matrix.json</a>.</p><div class="scroll">${sm ? `<table><thead><tr><th>Capability</th><th>Implemented</th><th>Tested</th><th>Deployed</th><th>Kind</th><th>Notes and limits</th></tr></thead><tbody>${sm.rows.map((r) => `<tr><td>${esc(r.capability)}</td><td>${stat[r.implemented] || esc(r.implemented)}</td><td>${stat[r.tested] || esc(r.tested)}</td><td>${stat[r.deployed] || esc(r.deployed)}</td><td class="small">${esc(r.kind || "")}</td><td class="small">${esc(r.notes)}</td></tr>`).join("")}</tbody></table><p class="small muted">${esc(sm.generated_note)}</p>` : "Not available."}</div>`)}
${section("bench", `Measured results ${badge("pre")}`, benchHtml(tr, bm))}
</div>
<div class="labpanel" id="panel-domains" data-p="domains" role="region" aria-label="One engine, many domains" hidden>
${section("domains", `One engine, many domains ${badge("live")}`, domainsHtml)}
</div>
<div class="labpanel" id="panel-arch" data-p="arch" role="region" aria-label="System architecture" hidden>
${section("arch", "Architecture", archSvg())}
</div>
<div class="labpanel" id="panel-journal" data-p="journal" role="region" aria-label="Engineering journal" hidden>
${section("case", "Case study: defects, causes, fixes and tests", `<div class="feature md">${journal ? md(journal) : "<p>The case study is not available.</p>"}</div>`)}
</div>
<div class="labpanel" id="panel-docs" data-p="docs" role="region" aria-label="Documentation and limitations" hidden>
${section("docs", "One-pager and narrated walkthrough script", `<div class="grid g2"><div class="card md">${md(one) || "Not available."}</div><div class="card md"><div class="note warn"><b>No recording exists.</b> The script needs Hailey's voice, so nothing here is presented as recorded.</div>${md(walk) || "Not available."}</div></div>`)}
${section("limits", "Limits, stated plainly", `<div class="card md">${md(lim) || "Not available."}</div>`)}
</div>
</div></div></div><button type="button" id="backtosections" class="backtop" hidden>Back to sections</button>`;
  wireSql(cur, show); $("runcheck").onclick = selfCheck; wireLabNav();
}
function wireLabNav() {
  const all = () => [...document.querySelectorAll("details.labsec")];
  $("expandall").onclick = () => all().forEach((d) => (d.open = true));
  $("collapseall").onclick = () => all().forEach((d) => (d.open = false));
  const back = $("backtosections"), idx = $("lab-index");
  back.onclick = () => { scrollTo({ top: 0, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); const f = idx.querySelector("a[aria-current], a"); if (f) f.focus({ preventScroll: true }); };   // the index is sticky, so "back" means back to the top of the Lab
  document.querySelectorAll(".labnav a").forEach((a) => (a.onclick = (e) => {   // switch panel without re-rendering, so results stay
    e.preventDefault(); history.pushState(null, "", a.getAttribute("href")); openSection(a.dataset.s);
  }));
  const onScroll = () => { back.hidden = scrollY < 700; };
  addEventListener("scroll", onScroll, { passive: true }); onScroll();
  const prev = cleanup; cleanup = () => { prev(); removeEventListener("scroll", onScroll); };
  gfetch("/openapi.json").then((r) => r.json()).then((j) => { $("kpi-paths").textContent = Object.keys(j.paths).length; }).catch(() => { $("kpi-paths").textContent = "n/a"; });
  const sec = location.hash.split("/")[2]; openSection(sec || "sql", !!sec);
}
function benchHtml(tr, bm) {
  let h = "";
  if (tr) h += `<h3>Tests</h3><div class="kpi"><div><b>${tr.passed}</b><span>passed</span></div><div><b>${tr.failed}</b><span>failed</span></div><div><b>${tr.suites.length}</b><span>suites</span></div></div><dl class="kv"><dt>Recorded</dt><dd>${esc(tr.run_at)}</dd><dt>Database</dt><dd>${esc(tr.environment.postgres)} with pgvector ${esc(tr.environment.pgvector)}, tests run as the non-owner role <code>praxis_app</code></dd><dt>Suites</dt><dd>${tr.suites.map((s) => `${esc(s.name)}: ${s.passed}`).join(" · ")}</dd><dt>Repeat runs</dt><dd>${esc(tr.stability)}</dd></dl><h4>Mutation check</h4><p class="small">Break the code on purpose and confirm the tests notice.</p><table><tr><th>Change</th><th>Result</th></tr>${tr.mutations.map((m) => `<tr><td>${esc(m.change)}</td><td>${esc(m.result)}</td></tr>`).join("")}</table>`;
  if (bm) {
    const r = bm.relational, v = bm.vector, e = bm.environment, plan = (x) => (x.plan.find((l) => /Scan/.test(l)) || "").trim().replace(/\s*\(cost.*$/, "");
    h += `<h3>Index before and after ${badge("syn", "Synthetic data")}</h3><p class="small">${r.rows.toLocaleString()} rows, ${r.rows_matching_predicate} match, ${bm.runs_per_measurement} timed runs each (median). Table ${esc(r.table_size)}, index ${esc(r.index_size)}.</p><table><tr><th>Query</th><th>Before</th><th>After</th><th>Change</th></tr><tr><td>Latest 30 for one athlete and metric</td><td>${r.before_index.recent_30.median_ms} ms<br><span class="small muted">${esc(plan(r.before_index.recent_30))}</span></td><td>${r.after_index.recent_30.median_ms} ms<br><span class="small muted">${esc(plan(r.after_index.recent_30))}</span></td><td>${r.speedup_recent_30}× faster</td></tr><tr><td>Monthly average with window function</td><td>${r.before_index.monthly_window.median_ms} ms</td><td>${r.after_index.monthly_window.median_ms} ms</td><td>${r.speedup_monthly_window}× faster</td></tr></table>
<h3>pgvector: exact scan vs HNSW ${badge("syn", "Synthetic data")}</h3><p class="small">${v.vectors.toLocaleString()} random ${v.dimensions}-dimension vectors. ${esc(v.data)}.</p><table><tr><th>Exact</th><th>HNSW</th><th>Recall@5 by <code>ef_search</code></th><th>Build</th></tr><tr><td>${v.exact_scan.median_ms} ms</td><td>${v.hnsw.median_ms} ms (${v.speedup}× faster)</td><td>${Object.entries(v.recall_at_5_vs_exact_over_20_queries_by_ef_search).map(([k, x]) => `${k}: ${x}`).join(" · ")}</td><td>${v.hnsw_build_s} s</td></tr></table><p class="small muted">Measured on the build machine, not on this host: PostgreSQL ${esc(e.postgres)}, pgvector ${esc(e.pgvector)}, ${e.cpu_count} CPUs. ${esc(e.note)} Recall is low because random vectors are the hardest case for approximate search. <a href="/source/docs/evidence/benchmark.json">benchmark.json</a></p>`;
  }
  return h || "<p>No results are recorded yet.</p>";
}
function retrievalHtml(rq, fid) {
  if (!rq) return "<p>No evaluation file is published.</p>";
  const row = (n, o) => `<tr><td>${n}</td><td>${o.queries}</td><td>${o.recall_at_1} <span class="small muted">[${o.recall_at_1_ci95.join("–")}]</span></td><td>${o.recall_at_3} <span class="small muted">[${o.recall_at_3_ci95.join("–")}]</span></td><td>${o.mrr} <span class="small muted">[${o.mrr_ci95.join("–")}]</span></td></tr>`;
  const kinds = Object.entries(rq.by_kind).map(([k, v]) => row(`${k}: lexical`, v.lexical) + row(`${k}: neural`, v.neural)).join("");
  return `<p>${esc(rq.what)}. For each of ${rq.queries} queries, every criterion in the target rubric is ranked by cosine distance with <code>rank() OVER (PARTITION BY …)</code>. Chance for recall@1 is ${rq.chance_recall_at_1}. Square brackets are 95% bootstrap intervals over queries.</p>
<div class="scroll"><table><tr><th>Embedding</th><th>Queries</th><th>Recall@1</th><th>Recall@3</th><th>MRR</th></tr>${row("<b>Lexical</b> (hashed n-grams, 256-d)", rq.overall.lexical)}${row("<b>Neural</b> (MiniLM int8 ONNX, 384-d)", rq.overall.neural)}${kinds}</table></div>
<div class="note warn"><b>Read with care.</b> ${esc(rq.caveat)} The neural model still misses ${rq.neural_misses.length} of ${rq.queries} at rank 1; the lexical baseline misses ${rq.lexical_misses_count}. The ranking differences are real for this set, and the set is small. <a href="/source/docs/evidence/retrieval_eval_queries.json">All queries</a> · <a href="/source/scripts/eval_retrieval.py">script</a> · <a href="/source/docs/evidence/retrieval_eval.json">raw result</a>.</div>
${fid ? `<p class="small">Served model fidelity: the 23 MB int8 ONNX file was compared with the full-precision sentence-transformers model on ${fid.n_texts} criterion texts. Cosine similarity between the two outputs: minimum ${fid.cosine_min}, mean ${fid.cosine_mean}. SHA-256 of the served file: <code>${esc(rq.environment.model_sha256.slice(0, 16))}…</code> (Apache-2.0, <a href="/source/models/all-MiniLM-L6-v2/NOTICE.md">notice</a>).</p>` : ""}
<details><summary>Neural misses (${rq.neural_misses.length})</summary><table><tr><th>Query</th><th>Expected</th><th>Neural rank</th><th>Neural top</th></tr>${rq.neural_misses.map((m) => `<tr><td>${esc(m.query)}</td><td><code>${esc(m.expected)}</code></td><td>${m.neural_rank}</td><td><code>${esc(m.neural_top)}</code></td></tr>`).join("")}</table></details>
<div class="row"><button id="rqlive" class="sm">Recompute in PostgreSQL now</button></div><div id="rqout" class="scroll"></div>`;
}
function modelsHtml(lm) {
  if (!lm) return "<p>No model evaluation is published.</p>";
  const e = lm.evaluation, pct = (x) => `${Math.round(x * 100)}%`, row = (n, o) => `<tr><td>${n}</td><td>${o.n}</td><td>${pct(o.json_parsed)}</td><td>${pct(o.all_checks_passed)}</td><td>${pct(o.invented_numbers)}</td><td>${pct(o.uncited_or_unretrieved_criteria)}</td></tr>`;
  return `<p>Two small open models ran locally on a CPU: <b>${esc(lm.models.vision_language.name)}</b> (captions, ${esc(lm.models.vision_language.license)}) and <b>${esc(lm.models.instruction.name)}</b> (structured feedback, ${esc(lm.models.instruction.license)}). The web service replays their saved outputs; it never runs them. Each text passes four validators in <a href="/source/app/generation_checks.py"><code>app/generation_checks.py</code></a>: valid JSON, cited criteria must have been retrieved, every number must trace to a stored measurement, and no doneness, temperature or safety claims.</p>
<div class="scroll"><table><tr><th>Prompt</th><th>Inputs</th><th>Valid JSON</th><th>Passed all checks</th><th>Invented numbers</th><th>Bad criterion ids</th></tr>${row("Grounded in retrieved criteria and measurements", e.grounded)}${row("Ungrounded", e.ungrounded)}</table></div>
<div class="note warn"><b>The honest result.</b> The 0.5-billion-parameter model mostly fails the checks, usually by naming a measurement instead of copying a criterion id. That is why its text is never shown as feedback and the site's feedback comes from the rule-based drafter, with these outputs replayed only as labeled evidence. ${esc(e.note)}</div>
<dl class="kv"><dt>Run date</dt><dd>${esc(lm.run_date)}</dd><dt>Hardware</dt><dd>${esc(lm.hardware)}</dd><dt>Libraries</dt><dd>Python ${esc(lm.python)}, torch ${esc(lm.torch)}, transformers ${esc(lm.transformers)}</dd><dt>Decoding</dt><dd>${esc(lm.decoding)}</dd><dt>Weights SHA-256</dt><dd class="mono small">${esc(lm.models.vision_language.weights_sha256.slice(0, 16))}… · ${esc(lm.models.instruction.weights_sha256.slice(0, 16))}…</dd><dt>Reproduce</dt><dd><code>python -m scripts.run_local_models --db $DATABASE_URL --models ./models</code> (about 2 GB of memory; not for the free web tier)</dd></dl>`;
}
function archSvg() {
  return `<svg viewBox="0 0 940 360" role="img" aria-label="The browser calls FastAPI. Domain adapters (golf and gymnastics pose, vehicle feature tracking) feed the same API and schema. FastAPI uses a connection pool to PostgreSQL with pgvector, row-level security and a jobs queue. An in-process worker claims jobs. A local ONNX model embeds queries. Offline scripts run MediaPipe, OpenCV and the small language models and publish saved results." style="width:100%;background:#ffffff;border:1px solid var(--line);border-radius:12px">
<defs><marker id="ar" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0 0L8 4L0 8z" fill="#0f1923"/></marker></defs>
<g font-family="system-ui" font-size="14" fill="#0f1923" stroke="#0f1923" stroke-width="1.4">
<rect x="16" y="105" width="120" height="60" rx="4" fill="#e8ecef"/><text x="76" y="140" text-anchor="middle" stroke="none">Browser</text>
<rect x="190" y="85" width="190" height="100" rx="4" fill="#ecfdf5"/><text x="285" y="112" text-anchor="middle" stroke="none">FastAPI</text><text x="285" y="134" text-anchor="middle" font-size="12" stroke="none">typed models · rate limits</text><text x="285" y="152" text-anchor="middle" font-size="12" stroke="none">sandbox + API-key auth</text><text x="285" y="170" text-anchor="middle" font-size="12" stroke="none">ONNX MiniLM (live embed)</text>
<rect x="450" y="30" width="230" height="170" rx="4" fill="#eff6ff"/><text x="565" y="58" text-anchor="middle" stroke="none">PostgreSQL 16</text><text x="565" y="82" text-anchor="middle" font-size="12" stroke="none">row-level security (FORCE)</text><text x="565" y="102" text-anchor="middle" font-size="12" stroke="none">pgvector + HNSW (256-d and 384-d)</text><text x="565" y="122" text-anchor="middle" font-size="12" stroke="none">jobs queue (SKIP LOCKED)</text><text x="565" y="142" text-anchor="middle" font-size="12" stroke="none">immutable AI drafts (trigger)</text><text x="565" y="162" text-anchor="middle" font-size="12" stroke="none">Alembic 0001 to 0006 · roles</text><text x="565" y="182" text-anchor="middle" font-size="12" stroke="none">metrics · reviews · evidence tables</text>
<rect x="450" y="225" width="230" height="38" rx="4" fill="#fffbeb"/><text x="565" y="249" text-anchor="middle" stroke="none">Worker (in-process on free tier)</text>
<rect x="745" y="40" width="180" height="150" rx="4" fill="#d6ecea"/><text x="835" y="66" text-anchor="middle" font-size="13" stroke="none">Offline, on a laptop CPU</text><text x="835" y="90" text-anchor="middle" font-size="12" stroke="none">MediaPipe Pose</text><text x="835" y="108" text-anchor="middle" font-size="12" stroke="none">OpenCV measurements</text><text x="835" y="126" text-anchor="middle" font-size="11" stroke="none">SmolVLM-256M · Qwen2.5-0.5B</text><text x="835" y="148" text-anchor="middle" font-size="12" stroke="none">writes JSON + video files,</text><text x="835" y="166" text-anchor="middle" font-size="12" stroke="none">seeded or replayed on the site</text>
<rect x="190" y="290" width="490" height="56" rx="4" fill="#fef3c7"/><text x="435" y="312" text-anchor="middle" stroke="none">Domain adapters: golf and gymnastics (pose), vehicle (feature tracking)</text><text x="435" y="332" text-anchor="middle" font-size="12" stroke="none">same API, schema, retrieval and review; only the adapter and criteria change</text><path d="M285 290V190" fill="none" marker-end="url(#ar)"/><path d="M136 135H190M380 135H450M565 200V225M745 115H680" fill="none" marker-end="url(#ar)"/></g></svg>
<p class="small muted">Pose estimation, image measurement and the two small language models run offline because they exceed the free web tier's 512 MB of memory; their outputs are published as files and database rows with provenance. The 23 MB embedding model does run in the web process. Runtime and migration credentials are separate roles; where the host allows only one, the app runs as the owner under <code>FORCE ROW LEVEL SECURITY</code>.</p>`;
}
function wireSql(cur, show) {
  let catalog = [];
  once("/api/public/sql").then((c) => { catalog = c; $("sqlname").innerHTML = c.map((q) => `<option value="${esc(q.name)}">${esc(q.title)}</option>`).join(""); pick(); autorun(); });
  const pick = () => {
    const q = catalog.find((x) => x.name === $("sqlname").value); if (!q) return;
    $("sqlexplain").textContent = q.explains; $("sqltext").textContent = q.sql;
    const dflt = q.defaults || {};
    const inputs = { athlete_id: `<label>athlete <select id="p_athlete_id">${show.athletes.map((a) => `<option value="${a.id}"${a.id === dflt.athlete_id ? " selected" : ""}>${esc(a.name)}</option>`).join("")}</select></label>`,
      rubric_id: `<label>rubric <select id="p_rubric_id">${cur.rubrics.map((r) => `<option value="${r.id}">${esc(r.domain)} v${r.version}</option>`).join("")}</select></label>`,
      query: '<label>query <input id="p_query" maxlength="300" value="a big black patch could be burnt food or dark sauce"></label>' };
    $("sqlparams").innerHTML = q.params.map((p) => inputs[p]).join(" ");
  };
  $("sqlname").onchange = pick;
  const autorun = () => { if (!$("sqlrows").dataset.ran) { $("sqlrows").dataset.ran = "1"; $("sqlrun").click(); } };   // first-time visitors see populated rows and a plan without clicking
  $("sqlrun").onclick = async () => {
    const q = catalog.find((x) => x.name === $("sqlname").value), p = new URLSearchParams(); q.params.forEach((n) => p.set(n, $("p_" + n).value)); if ($("sqlplan").checked) p.set("plan", "true");
    $("sqlrun").disabled = true;
    try {
      const r = await api("GET", `/api/public/sql/${q.name}?${p}`), cols = r.rows[0] ? Object.keys(r.rows[0]) : [];
      $("sqlrows").innerHTML = r.rows.length ? `<table><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>${r.rows.map((row) => `<tr>${cols.map((c) => `<td>${esc(row[c] === null ? "null" : typeof row[c] === "object" ? JSON.stringify(row[c]) : row[c])}</td>`).join("")}</tr>`).join("")}</table><p class="small muted">${r.rows.length} rows in ${r.elapsed_ms} ms. ${esc(r.scope)}.</p>` : "No rows.";
      $("sqlplanout").textContent = r.plan ? r.plan.join("\n") : "Plan not requested.";
    } catch (e) { $("sqlrows").textContent = "Error: " + e.message; } finally { $("sqlrun").disabled = false; }
  };
  const rb = $("rqlive"); if (rb) rb.onclick = async () => {
    rb.disabled = true;
    try { const r = await api("GET", "/api/public/sql/retrieval_quality"), cols = Object.keys(r.rows[0]); $("rqout").innerHTML = `<table><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>${r.rows.map((x) => `<tr>${cols.map((c) => `<td>${esc(x[c])}</td>`).join("")}</tr>`).join("")}</table><p class="small muted">Computed just now in ${r.elapsed_ms} ms by the <code>retrieval_quality</code> query.</p>`; } catch (e) { $("rqout").textContent = e.message; } finally { rb.disabled = false; }
  };
}
async function selfCheck() {
  const out = $("checkout"), steps = []; $("runcheck").disabled = true;
  const draw = () => (out.innerHTML = `<table><tr><th>Check</th><th>Result</th><th>Detail</th></tr>${steps.map((s) => `<tr><td>${esc(s.name)}</td><td>${s.ok ? badge("live", "pass") : badge("no", "fail")}</td><td class="small">${esc(s.detail)}</td></tr>`).join("")}</table>`);
  const step = async (name, fn) => { const t0 = performance.now(); try { const d = await fn(); steps.push({ name, ok: true, detail: `${d} · ${Math.round(performance.now() - t0)} ms` }); } catch (e) { steps.push({ name, ok: false, detail: e.message }); draw(); throw e; } draw(); };
  try {
    await step("Database ready (/ready)", async () => { const r = await api("GET", "/ready"); return `revision ${r.revision}`; });
    await step("SQL lab query runs read-only", async () => { const r = await api("GET", "/api/public/sql/review_funnel"); return `${r.rows.length} rows`; });
    await step("Live neural query in pgvector", async () => { const r = await api("GET", "/api/public/sql/retrieval_quality"); return `${r.rows.length} rows`; });
    await step("OpenAPI docs published", async () => { const r = await gfetch("/openapi.json"); const j = await r.json(); if (!r.ok) throw new Error(r.status); return `${Object.keys(j.paths).length} paths`; });
    const s = await (async () => { let r; await step(sandbox ? "Sandbox (reusing yours)" : "Sandbox creation", async () => { r = await ensureSandbox(); return `${r.actions_allowed} actions, ${r.expires_in_minutes} min`; }); return r; })();
    const H = { "X-Demo-Session": s.token, "Content-Type": "application/json" };
    let m; await step("Motion submission writes metrics", async () => { const r = await gfetch("/v1/motion/sessions", { method: "POST", headers: H, body: JSON.stringify({ rubric_id: s.rubric_ids.golf, athlete_id: s.athlete_ids[0], clip_id: "6541665", event: "Self-check", request_key: rk() }) }); m = await r.json(); if (!r.ok) throw new Error(JSON.stringify(m.detail)); return `${m.metrics_inserted} metrics`; });
    await step("Coach review is atomic", async () => { const a = await gfetch(`/v1/assessments/${m.assessment_id}/review`, { method: "POST", headers: H, body: JSON.stringify({ decision: "approved", notes: "self-check" }) }); const b = await gfetch(`/v1/assessments/${m.assessment_id}/review`, { method: "POST", headers: H, body: JSON.stringify({ decision: "rejected", notes: "second reviewer" }) }); if (a.status !== 200 || b.status !== 409) throw new Error(`expected 200 then 409, got ${a.status} then ${b.status}`); return "first review 200, second review 409"; });
    await step("Trend query sees the approved session", async () => { const r = await gfetch(`/v1/athletes/${s.athlete_ids[0]}/trends`, { headers: H }); const j = await r.json(); if (!r.ok || !j.length) throw new Error("no rows"); return `${j.length} rows`; });
    await step("Another sandbox can't read it (row-level security)", async () => { const o = await api("POST", "/api/public/demo-session"); const r = await fetch(`/v1/assessments/${m.assessment_id}`, { headers: { "X-Demo-Session": o.token } }); if (r.status !== 404) throw new Error("status " + r.status); return "HTTP 404 from a second sandbox"; });
  } catch (e) { /* the failing step is already shown */ } finally { $("runcheck").disabled = false; }
}
route();
