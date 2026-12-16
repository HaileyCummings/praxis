"""Praxis API. Public browsing is anonymous and read-only; interactive demo actions run in
disposable per-visitor sandboxes; privileged operations need an API key (see app/security.py)."""
import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

import psycopg.errors as pge
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from . import config, jobs, motion_sessions, neural, samples
from .assessment import Draft, validate_references
from .db import Db
from .embeddings import EMBEDDING_MODEL, embed, to_pg
from .security import Principal, RateLimiter, client_ip, new_token, principal, require, sha256
from .seed_data import LICENSE
from .sqllab import QUERIES

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("praxis")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.settings = config.load()
    app.state.db = Db(app.state.settings.database_url, app.state.settings.pool_max)
    app.state.limiter = RateLimiter()
    app.state.started = time.time()
    await app.state.db.open()
    stop = asyncio.Event()
    task = asyncio.create_task(jobs.worker_loop(app.state.db, stop)) if app.state.settings.run_worker else None
    yield
    stop.set()
    if task:
        await task
    await app.state.db.close()


app = FastAPI(
    title="Praxis API",
    version="0.2.0",
    description=("Independent engineering prototype by Hailey Cummings. Public pages and `/api/public/*` need no login. "
                 "`/v1/*` accepts either a disposable demo sandbox token (`X-Demo-Session`, anonymous, isolated, expiring) "
                 "or an API key (`X-API-Key`) for privileged operations."),
    lifespan=lifespan,
)


# ---------------------------------------------------------------- error mapping
@app.exception_handler(pge.ForeignKeyViolation)
async def _fk(_, e): return JSONResponse({"detail": "Referenced record does not exist in this organization"}, 422)

@app.exception_handler(pge.UniqueViolation)
async def _uq(_, e): return JSONResponse({"detail": "Conflicts with an existing record"}, 409)

@app.exception_handler(pge.CheckViolation)
async def _ck(_, e): return JSONResponse({"detail": "Value violates a database constraint"}, 422)

@app.exception_handler(pge.IntegrityError)
async def _ie(_, e): return JSONResponse({"detail": "Integrity rule rejected this change"}, 409)

@app.exception_handler(pge.QueryCanceled)
async def _qc(_, e): return JSONResponse({"detail": "Query exceeded its time limit"}, 503)


def dbc(request: Request) -> Db:
    return request.app.state.db


def public_limit(request: Request) -> None:
    request.app.state.limiter.check("pub:" + client_ip(request), request.app.state.settings.public_rate_per_min, 60)


# ---------------------------------------------------------------- health
@app.get("/health", tags=["ops"])
async def health(): return {"status": "ok"}


@app.get("/ready", tags=["ops"])
async def ready(request: Request):
    """Ready only if the database answers AND is migrated to the revision this build expects."""
    try:
        async with request.app.state.db.tx(timeout_ms=2000) as c:
            row = await (await c.execute("SELECT version_num FROM alembic_version")).fetchone()
    except Exception:  # noqa: BLE001
        return JSONResponse({"status": "unavailable", "reason": "database"}, 503)
    if not row or row["version_num"] != config.HEAD_REVISION:
        return JSONResponse({"status": "unavailable", "reason": "schema revision mismatch"}, 503)
    return {"status": "ready", "revision": row["version_num"]}


# ---------------------------------------------------------------- public (anonymous, read-only)
class SessionOut(BaseModel):
    token: str
    expires_in_minutes: int
    actions_allowed: int
    notice: str
    athlete_ids: list[int]
    rubric_ids: dict[str, int]


@app.post("/api/public/demo-session", response_model=SessionOut, tags=["public"])
async def demo_session(request: Request):
    """Create a disposable sandbox: a private synthetic organization that expires and has an action quota."""
    st = request.app.state
    st.limiter.check("sess:" + client_ip(request), st.settings.session_rate_per_hour, 3600)
    public_limit(request)
    token = new_token()
    try:
        async with st.db.tx() as c:
            org_id = (await (await c.execute("SELECT create_demo_org(make_interval(mins => %s), %s) AS id",
                                             (st.settings.demo_ttl_minutes, st.settings.demo_cap))).fetchone())["id"]
    except pge.ConfigurationLimitExceeded:
        raise HTTPException(503, "All demo sandboxes are in use; the free tier caps concurrent sandboxes. Try again shortly, or browse the curated read-only data.")
    async with st.db.tx(org_id) as c:
        await c.execute("INSERT INTO demo_sessions (org_id, token_hash) VALUES (%s,%s)", (org_id, sha256(token)))
        ids = []
        for name in ("Avery (fictional)", "Jordan (fictional)"):
            ids.append((await (await c.execute("INSERT INTO athletes (org_id, name) VALUES (%s,%s) RETURNING id", (org_id, name))).fetchone())["id"])
        rub = {f"{r['domain']}": r["id"] for r in await (await c.execute("SELECT id, domain FROM rubrics WHERE org_id IS NULL AND version = 1")).fetchall()}
        rub["culinary_v2"] = (await (await c.execute("SELECT id FROM rubrics WHERE org_id IS NULL AND domain='culinary' AND version=2")).fetchone())["id"]
    return SessionOut(token=token, expires_in_minutes=st.settings.demo_ttl_minutes, actions_allowed=st.settings.demo_actions_max,
                      notice="Disposable synthetic sandbox. Nothing here touches shared records. Send the token as X-Demo-Session.",
                      athlete_ids=ids, rubric_ids=rub)


@app.get("/api/public/status", tags=["public"], dependencies=[Depends(public_limit)])
async def status(request: Request):
    st = request.app.state
    async with st.db.tx(readonly=True) as c:
        ver = (await (await c.execute("SHOW server_version")).fetchone())["server_version"]
        ext = (await (await c.execute("SELECT extversion FROM pg_extension WHERE extname='vector'")).fetchone() or {}).get("extversion")
        rev = (await (await c.execute("SELECT version_num FROM alembic_version")).fetchone() or {}).get("version_num")
        sandboxes = (await (await c.execute("SELECT count(*) AS n FROM organizations WHERE kind='demo'")).fetchone())["n"]
    return {"postgres": ver, "pgvector": ext, "migration_revision": rev, "live_sandboxes": sandboxes,
            "sandbox_cap": st.settings.demo_cap, "uptime_s": int(time.time() - st.started),
            "embedding_model": EMBEDDING_MODEL, "samples": samples.SAMPLES}


@app.get("/api/public/sql", tags=["public"], dependencies=[Depends(public_limit)])
async def sql_catalog(request: Request):
    """The curated queries plus `defaults`: parameter values that return populated rows, chosen from the data
    (the curated athlete with the most approved, measured sessions) rather than hard-coded."""
    async with request.app.state.db.tx(readonly=True, timeout_ms=3000) as c:
        org = (await (await c.execute("SELECT curated_org_id() AS id")).fetchone())["id"]
        await c.execute("SELECT set_config('app.org_id', %s, true)", (str(org),))
        best = await (await c.execute(
            """SELECT s.athlete_id FROM submissions s JOIN assessments a ON a.org_id = s.org_id AND a.submission_id = s.id
               WHERE a.status = 'approved' AND s.athlete_id IS NOT NULL AND EXISTS (SELECT 1 FROM metrics m WHERE m.assessment_id = a.id)
               GROUP BY s.athlete_id ORDER BY count(*) DESC, s.athlete_id LIMIT 1""")).fetchone()
    defaults = {"athlete_id": best["athlete_id"]} if best else {}
    return [{"name": k, "embedder": v.get("embedder"), "defaults": defaults, **{x: v[x] for x in ("title", "explains", "params", "sql")}} for k, v in QUERIES.items()]


@app.get("/api/public/sql/{name}", tags=["public"], dependencies=[Depends(public_limit)])
async def sql_run(name: str, request: Request, athlete_id: int | None = None, rubric_id: int | None = None,
                  domain: str | None = Query(default=None, pattern=r"^[a-z][a-z0-9_]{1,30}$"),
                  query: str | None = Query(default=None, max_length=300), plan: bool = False):
    """Run one curated query read-only against the curated organization. `plan=true` adds EXPLAIN (ANALYZE, BUFFERS)."""
    q = QUERIES.get(name)
    if not q:
        raise HTTPException(404, "Unknown example")
    args: dict = {}
    for p in q["params"]:
        val = {"athlete_id": athlete_id, "rubric_id": rubric_id, "query": query, "domain": domain}[p]
        if val is None:
            raise HTTPException(422, f"Missing parameter: {p}")
        args[p] = val
    if "query" in args:
        try:
            if q.get("embedder") == "neural":
                if not neural.available():
                    raise HTTPException(503, "The neural embedding model is not available on this server")
                args["qvec"] = to_pg(await asyncio.to_thread(neural.embed, args.pop("query")))
            else:
                args["qvec"] = to_pg(embed(args.pop("query")))
        except ValueError:
            raise HTTPException(422, "Query has no embeddable words")
    async with request.app.state.db.tx(readonly=True, timeout_ms=3000) as c:
        org = (await (await c.execute("SELECT curated_org_id() AS id")).fetchone())["id"]
        await c.execute("SELECT set_config('app.org_id', %s, true)", (str(org),))
        t0 = time.perf_counter()
        rows = await (await c.execute(q["sql"], args)).fetchall()
        ms = round((time.perf_counter() - t0) * 1000, 2)
        out = {"name": name, "title": q["title"], "sql": q["sql"], "rows": json.loads(json.dumps(rows, default=str)),
               "elapsed_ms": ms, "scope": "curated synthetic data, read-only transaction"}
        if plan:
            cur = await c.execute("EXPLAIN (ANALYZE, BUFFERS, FORMAT TEXT) " + q["sql"], args)
            out["plan"] = [r["QUERY PLAN"] for r in await cur.fetchall()]
    return out


@app.get("/api/public/evidence", tags=["public"], dependencies=[Depends(public_limit)])
async def evidence(request: Request):
    """Measured results recorded by scripts/benchmark.py and the test runner (never hand-written)."""
    async with request.app.state.db.tx(readonly=True) as c:
        runs = await (await c.execute("SELECT kind, environment, result, recorded_at FROM evidence_runs ORDER BY id DESC LIMIT 20")).fetchall()
    files = {}
    for n in ("test_results.json", "status_matrix.json"):
        p = ROOT / "docs" / "evidence" / n
        if p.exists():
            files[n] = json.loads(p.read_text())
    return {"database_runs": json.loads(json.dumps(runs, default=str)), "files": files}


@app.get("/api/public/curated", tags=["public"], dependencies=[Depends(public_limit)])
async def curated(request: Request):
    """Synthetic curated showcase records (athletes, rubrics, assessments with AI draft vs final)."""
    async with request.app.state.db.tx(readonly=True) as c:
        org = (await (await c.execute("SELECT curated_org_id() AS id")).fetchone())["id"]
        await c.execute("SELECT set_config('app.org_id', %s, true)", (str(org),))
        ath = await (await c.execute("SELECT id, name FROM athletes ORDER BY id")).fetchall()
        rub = await (await c.execute("SELECT id, domain, version, title FROM rubrics ORDER BY id")).fetchall()
        ass = await (await c.execute("""SELECT a.id, a.status, a.abstained, a.ai_draft, a.final, r.notes
                                        FROM assessments a LEFT JOIN reviews r ON r.org_id=a.org_id AND r.assessment_id=a.id ORDER BY a.id LIMIT 20""")).fetchall()
    return json.loads(json.dumps({"athletes": ath, "rubrics": rub, "assessments": ass}, default=str))


@app.get("/api/public/showcase", tags=["public"], dependencies=[Depends(public_limit)])
async def showcase(request: Request):
    """The curated records built from licensed photographs and clips: the stored machine draft, the synthetic coach decision, and the
    athletes, so the site can show real-media assessments without a sandbox. Coach decisions here are synthetic and labelled so."""
    async with request.app.state.db.tx(readonly=True) as c:
        org = (await (await c.execute("SELECT curated_org_id() AS id")).fetchone())["id"]
        await c.execute("SELECT set_config('app.org_id', %s, true)", (str(org),))
        ath = await (await c.execute("SELECT id, name FROM athletes ORDER BY id")).fetchall()
        rows = await (await c.execute(
            """SELECT s.media_ref, s.athlete_id, s.event_label, a.id AS assessment_id, a.status, a.abstained, a.ai_draft, a.final, r.decision, r.notes, r.reviewer
               FROM submissions s JOIN assessments a ON a.org_id=s.org_id AND a.submission_id=s.id
               LEFT JOIN reviews r ON r.org_id=a.org_id AND r.assessment_id=a.id
               WHERE s.media_ref LIKE 'sample:photo:%%' OR s.media_ref LIKE 'clip:%%' ORDER BY s.id""")).fetchall()
    return json.loads(json.dumps({"athletes": ath, "records": rows,
                                  "note": "Coach decisions on these records are synthetic (written by the project author as test data), not those of a real coach."}, default=str))


# ---------------------------------------------------------------- /v1 (sandbox token or API key)
class AthleteIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class SubmissionIn(BaseModel):
    rubric_id: int
    athlete_id: int | None = None
    request_key: str = Field(min_length=8, max_length=128)
    sample: Literal["even_golden", "pale", "patchy", "burnt", "dark_photo", "blurred",
                    "photo:plated_main", "photo:sushi_platter", "photo:pancakes", "photo:dry_pasta", "photo:dark_toast", "photo:leftovers"] | None = Field(
        default=None, description=("Run the culinary pipeline on a built-in test image: a synthetic plate (rubric v1) or a licensed photograph "
                                   "(`photo:*`, rubric v2). Public upload is disabled."))


class MotionIn(BaseModel):
    rubric_id: int
    athlete_id: int
    clip_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{2,39}$",
                         description="A licensed sample clip whose analysis ran offline. It must belong to the rubric's domain. Public upload is disabled.")
    domain: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{1,30}$",
                               description="Optional. When given it must be a supported motion domain and must equal the rubric's domain. Omitted means the rubric decides (golf clients need not change).")
    event: str | None = Field(default=None, min_length=1, max_length=80, pattern=r"^[A-Za-z0-9 ,.()'/-]+$", description="Optional label for the event the clip came from.")
    request_key: str = Field(min_length=8, max_length=128)


class AnnotationIn(BaseModel):
    timestamp_ms: int = Field(ge=0, le=3_600_000)
    note: str = Field(min_length=1, max_length=600)


class ReviewIn(BaseModel):
    decision: Literal["approved", "rejected"]
    notes: str = Field(min_length=1, max_length=4000)
    final: Draft | None = Field(default=None, description="Coach-edited version of the draft. The original AI draft is preserved separately.")


class SearchIn(BaseModel):
    rubric_id: int
    query: str = Field(min_length=1, max_length=500)
    mode: Literal["lexical", "neural"] = Field(default="lexical", description="`neural` embeds the query on the server with the local MiniLM ONNX model (live inference).")


class KnowledgeIn(BaseModel):
    rubric_id: int
    source_id: str = Field(min_length=3, max_length=120)
    source_title: str = Field(min_length=1, max_length=200)
    source_license: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1, max_length=4000)


class Page(BaseModel):
    items: list[dict]
    next_cursor: int | None


@app.get("/v1/me", tags=["v1"])
async def me(p: Principal = Depends(principal)):
    return {"org_id": p.org_id, "role": p.role, "handle": p.handle, "sandbox": p.sandbox}


@app.get("/v1/athletes", tags=["v1"])
async def list_athletes(p: Principal = Depends(require("coach", "submitter")), db: Db = Depends(dbc)):
    async with db.tx(p.org_id, readonly=True) as c:
        return await (await c.execute("SELECT id, name FROM athletes ORDER BY id")).fetchall()


@app.post("/v1/athletes", status_code=201, tags=["v1"])
async def add_athlete(a: AthleteIn, p: Principal = Depends(require("coach")), db: Db = Depends(dbc)):
    async with db.tx(p.org_id) as c:
        n = (await (await c.execute("SELECT count(*) AS n FROM athletes")).fetchone())["n"]
        if p.sandbox and n >= 10:
            raise HTTPException(429, "Sandbox athlete limit reached")
        return await (await c.execute("INSERT INTO athletes (org_id, name) VALUES (%s,%s) RETURNING id, name", (p.org_id, a.name))).fetchone()


@app.post("/v1/submissions", tags=["v1"])
async def submit(s: SubmissionIn, request: Request, p: Principal = Depends(require("submitter", "coach")), db: Db = Depends(dbc)):
    """Idempotent on (organization, request_key): the same key with the same body returns the original row
    (`created=false`); the same key with a different body (rubric, athlete or sample) is a 409."""
    async with db.tx(p.org_id) as c:
        if p.sandbox:
            n = (await (await c.execute("SELECT count(*) AS n FROM submissions")).fetchone())["n"]
            if n >= 25:
                raise HTTPException(429, "Sandbox submission limit reached")
        rub = await (await c.execute("SELECT domain, version FROM rubrics WHERE id=%s AND (org_id IS NULL OR org_id=%s)", (s.rubric_id, p.org_id))).fetchone()
        if not rub:
            raise HTTPException(422, "Unknown rubric_id")
        if s.sample and rub["domain"] != "culinary":
            raise HTTPException(422, "Built-in samples exist for the culinary rubric only")
        if s.sample and s.sample.startswith("photo:") and rub["version"] != 2:
            raise HTTPException(422, "Licensed photographs are assessed with culinary rubric v2")
        row = await (await c.execute(
            """INSERT INTO submissions (org_id, athlete_id, rubric_id, request_key, media_ref) VALUES (%s,%s,%s,%s,%s)
               ON CONFLICT (org_id, request_key) DO NOTHING RETURNING *""",
            (p.org_id, s.athlete_id, s.rubric_id, s.request_key, f"sample:{s.sample}" if s.sample else None))).fetchone()
        created = row is not None
        if row is None:
            row = await (await c.execute("SELECT * FROM submissions WHERE request_key=%s", (s.request_key,))).fetchone()
            if (row["rubric_id"], row["athlete_id"], row["media_ref"]) != (s.rubric_id, s.athlete_id, f"sample:{s.sample}" if s.sample else None):
                raise HTTPException(409, "Idempotency key reused with a different payload")
        job = None
        if s.sample:
            job = await jobs.enqueue(c, p.org_id, "assess", {"submission_id": row["id"], "sample": s.sample}, f"assess:{row['id']}")
    return {"submission": row, "created": created, "job": {"id": job["id"], "status": job["status"]} if job else None}


@app.post("/v1/motion/sessions", tags=["v1"])
async def motion_session(m: MotionIn, p: Principal = Depends(require("submitter", "coach")), db: Db = Depends(dbc)):
    """Record a motion-analysis session for an athlete from a licensed sample clip, in any supported motion domain (golf, gymnastics, automotive).
    Inference ran offline; this call writes the measurements (method, confidence, phase, source) and timestamped evidence events, retrieves the
    domain's criteria with pgvector and stores a cited draft for human review. The domain is read from the rubric. A `domain` in the body is
    checked against it, never trusted. Idempotent on (organization, request_key): the same key and body returns the stored result
    (`created=false`); the same key with a different rubric, athlete, clip or event label is a 409."""
    media_ref = f"clip:{m.clip_id}"
    async with db.tx(p.org_id) as c:
        if p.sandbox:
            n = (await (await c.execute("SELECT count(*) AS n FROM submissions")).fetchone())["n"]
            if n >= 25:
                raise HTTPException(429, "Sandbox submission limit reached")
            clips = (await (await c.execute("SELECT count(*) AS n FROM submissions WHERE media_ref LIKE 'clip:%%'")).fetchone())["n"]
            if clips >= 6:   # each clip session stores a few thousand measurement rows; this keeps a 1 GB free database bounded
                raise HTTPException(429, "Sandbox motion-session limit reached (6)")
        rub = await (await c.execute("SELECT domain FROM rubrics WHERE id=%s AND (org_id IS NULL OR org_id=%s)", (m.rubric_id, p.org_id))).fetchone()
        if not rub:
            raise HTTPException(422, "Unknown rubric")
        if rub["domain"] not in motion_sessions.DOMAINS:
            raise HTTPException(422, f"Motion sessions are not available for the {rub['domain']} domain. Supported: {', '.join(sorted(motion_sessions.DOMAINS))}")
        if m.domain is not None and m.domain not in motion_sessions.DOMAINS:
            raise HTTPException(422, f"Unsupported motion domain {m.domain}. Supported: {', '.join(sorted(motion_sessions.DOMAINS))}")
        if m.domain is not None and m.domain != rub["domain"]:
            raise HTTPException(422, f"Domain {m.domain} does not match the rubric's domain {rub['domain']}")
        if m.clip_id not in motion_sessions.DOMAINS[rub["domain"]].clips():
            raise HTTPException(422, f"Unknown clip for the {rub['domain']} domain")
        row = await (await c.execute(
            """INSERT INTO submissions (org_id, athlete_id, rubric_id, request_key, media_ref, event_label) VALUES (%s,%s,%s,%s,%s,%s)
               ON CONFLICT (org_id, request_key) DO NOTHING RETURNING *""", (p.org_id, m.athlete_id, m.rubric_id, m.request_key, media_ref, m.event))).fetchone()
        created = row is not None
        if row is None:
            row = await (await c.execute("SELECT * FROM submissions WHERE request_key=%s", (m.request_key,))).fetchone()
            if (row["rubric_id"], row["athlete_id"], row["media_ref"], row["event_label"]) != (m.rubric_id, m.athlete_id, media_ref, m.event):
                raise HTTPException(409, "Idempotency key reused with a different payload")
        res = await motion_sessions.import_clip(c, p.org_id, row, m.clip_id, jobs.retrieve)
    return {"submission": row, "created": created, **res}


@app.get("/v1/assessments/{aid}/metrics", tags=["v1"])
async def assessment_metrics(aid: int, metric: list[str] = Query(default=[]), p: Principal = Depends(require("coach")), db: Db = Depends(dbc)):
    """Stored measurements for one assessment, ordered by time. Filter with repeated `metric` parameters."""
    async with db.tx(p.org_id, readonly=True) as c:
        if not await (await c.execute("SELECT 1 FROM assessments WHERE id=%s", (aid,))).fetchone():
            raise HTTPException(404, "Not found")
        rows = await (await c.execute(
            """SELECT metric, phase, timestamp_ms, value, unit, confidence, method, source FROM metrics
               WHERE assessment_id=%s AND (cardinality(%s::text[]) = 0 OR metric = ANY(%s::text[])) ORDER BY timestamp_ms, metric LIMIT 5000""",
            (aid, metric, metric))).fetchall()
    return rows


@app.get("/v1/assessments/{aid}/events", tags=["v1"])
async def assessment_events(aid: int, source: Literal["machine", "reviewer"] | None = None, p: Principal = Depends(require("coach")), db: Db = Depends(dbc)):
    """Timestamped evidence for one assessment: machine observations (with method and confidence) and reviewer annotations, in time order."""
    async with db.tx(p.org_id, readonly=True) as c:
        if not await (await c.execute("SELECT 1 FROM assessments WHERE id=%s", (aid,))).fetchone():
            raise HTTPException(404, "Not found")
        rows = await (await c.execute(
            """SELECT id, timestamp_ms, kind, detail, method, confidence, source, author, created_at FROM evidence_events
               WHERE assessment_id=%s AND (%s::text IS NULL OR source=%s) ORDER BY timestamp_ms, id LIMIT 500""", (aid, source, source))).fetchall()
    return json.loads(json.dumps(rows, default=str))


@app.post("/v1/assessments/{aid}/annotations", status_code=201, tags=["v1"])
async def add_annotation(aid: int, a: AnnotationIn, p: Principal = Depends(require("coach")), db: Db = Depends(dbc)):
    """A reviewer's timestamped note on the evidence timeline. Only while the assessment is still a draft (the database enforces this);
    machine observations are append-only and are never edited by an annotation."""
    async with db.tx(p.org_id) as c:
        st = await (await c.execute("SELECT status FROM assessments WHERE id=%s", (aid,))).fetchone()
        if not st:
            raise HTTPException(404, "Not found")
        if st["status"] != "draft":
            raise HTTPException(409, "Assessment already reviewed; annotations are closed")
        if p.sandbox:
            n = (await (await c.execute("SELECT count(*) AS n FROM evidence_events WHERE assessment_id=%s AND source='reviewer'", (aid,))).fetchone())["n"]
            if n >= 30:
                raise HTTPException(429, "Sandbox annotation limit reached (30 per assessment)")
        row = await (await c.execute(
            """INSERT INTO evidence_events (org_id, assessment_id, timestamp_ms, kind, detail, method, confidence, source, author)
               VALUES (%s,%s,%s,'reviewer_annotation',%s,'written by a human reviewer',NULL,'reviewer',%s)
               RETURNING id, timestamp_ms, kind, detail, source, author""", (p.org_id, aid, a.timestamp_ms, a.note, p.handle))).fetchone()
    return row


@app.get("/api/public/domains", tags=["public"], dependencies=[Depends(public_limit)])
async def domains_registry(request: Request):
    """The domain registry from PostgreSQL, joined with the adapter configuration and the curated counts, so the architecture page reads real rows."""
    async with request.app.state.db.tx(readonly=True) as c:
        org = (await (await c.execute("SELECT curated_org_id() AS id")).fetchone())["id"]
        await c.execute("SELECT set_config('app.org_id', %s, true)", (str(org),))
        rows = await (await c.execute(
            """SELECT d.domain, d.label, d.adapter, d.status, d.media_kind, d.description,
                      (SELECT count(*) FROM rubrics r WHERE r.domain = d.domain) AS rubrics,
                      (SELECT count(*) FROM v_domain_measurements v WHERE v.domain = d.domain) AS measurements,
                      (SELECT count(*) FROM evidence_events e JOIN assessments a ON a.org_id=e.org_id AND a.id=e.assessment_id
                         JOIN submissions s ON s.org_id=a.org_id AND s.id=a.submission_id JOIN rubrics r ON r.id=s.rubric_id WHERE r.domain = d.domain) AS events
               FROM domains d ORDER BY d.domain""")).fetchall()
    out = []
    for r in rows:
        dom = motion_sessions.DOMAINS.get(r["domain"])
        out.append({**r, "motion_adapter_registered": dom is not None, "clips": list(dom.clips()) if dom else []})
    return json.loads(json.dumps(out, default=str))


@app.get("/api/public/domains/{domain}/criteria", tags=["public"], dependencies=[Depends(public_limit)])
async def domain_criteria(domain: Literal["golf", "gymnastics", "automotive", "culinary"], request: Request):
    """The shared demonstration criteria of one domain's newest rubric version, exactly as stored and retrieved. They are written for Praxis;
    they are not official judging rules or certified safety standards."""
    async with request.app.state.db.tx(readonly=True) as c:
        rows = await (await c.execute(
            """SELECT r.domain, r.version, r.title AS rubric_title, k.source_id, k.source_title, k.content, k.source_license
               FROM knowledge k JOIN rubrics r ON r.id = k.rubric_id
               WHERE r.domain = %s AND r.org_id IS NULL AND r.version = (SELECT max(r2.version) FROM rubrics r2 WHERE r2.domain = r.domain AND r2.org_id IS NULL)
               ORDER BY k.source_id""", (domain,))).fetchall()
    return json.loads(json.dumps(rows, default=str))


@app.get("/api/public/motion/{domain}/clips", tags=["public"], dependencies=[Depends(public_limit)])
async def motion_domain_clips(domain: Literal["golf", "gymnastics", "automotive"]):
    """The licensed clips of one motion domain with licence facts, provenance and offline-processing results."""
    folder = ROOT / "static" / "media" / domain
    f = folder / "index.json"
    if not f.exists():
        return {"domain": domain, "clips": [], "license": None, "published": False}   # an empty list is a normal answer, not an error
    return json.loads(f.read_text())


@app.get("/api/public/motion/clips", tags=["public"], dependencies=[Depends(public_limit)])
async def motion_clips():
    """The licensed sample clips, with license facts, inference provenance, coverage, phases and the hypothetical reference comparison."""
    return json.loads((ROOT / "static" / "media" / "golf" / "index.json").read_text())


@app.get("/api/public/food/photos", tags=["public"], dependencies=[Depends(public_limit)])
async def food_photos():
    """The licensed sample photographs with creator, source page and license, and the replayed local-model outputs."""
    reg = json.loads((ROOT / "static" / "media" / "food" / "register.json").read_text())
    pre = jobs.preprocessed_outputs()
    for ph in reg["photos"]:
        ph["preprocessed_model_output"] = pre.get(ph["key"])
    return reg


@app.get("/v1/jobs/{job_id}", tags=["v1"])
async def get_job(job_id: int, p: Principal = Depends(require("submitter", "coach")), db: Db = Depends(dbc)):
    async with db.tx(p.org_id, readonly=True) as c:
        row = await (await c.execute("SELECT id, kind, status, attempts, max_attempts, result, error FROM jobs WHERE id=%s AND org_id=%s", (job_id, p.org_id))).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    return row


@app.get("/v1/assessments", response_model=Page, tags=["v1"])
async def list_assessments(limit: int = Query(20, ge=1, le=100), after: int = Query(0, ge=0),
                           p: Principal = Depends(require("coach")), db: Db = Depends(dbc)):
    """Keyset pagination on id: stable under concurrent inserts, no OFFSET scan."""
    async with db.tx(p.org_id, readonly=True) as c:
        rows = await (await c.execute(
            "SELECT id, submission_id, status, abstained, created_at FROM assessments WHERE id > %s ORDER BY id LIMIT %s", (after, limit + 1))).fetchall()
    return Page(items=json.loads(json.dumps(rows[:limit], default=str)), next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None)


@app.get("/v1/assessments/{aid}", tags=["v1"])
async def get_assessment(aid: int, p: Principal = Depends(require("coach")), db: Db = Depends(dbc)):
    async with db.tx(p.org_id, readonly=True) as c:
        row = await (await c.execute(
            """SELECT a.*, r.decision, r.notes, r.reviewer, s.event_label, s.athlete_id, s.media_ref FROM assessments a
               JOIN submissions s ON s.org_id=a.org_id AND s.id=a.submission_id
               LEFT JOIN reviews r ON r.org_id=a.org_id AND r.assessment_id=a.id WHERE a.id=%s""", (aid,))).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    return json.loads(json.dumps(row, default=str))


@app.post("/v1/assessments/{aid}/review", tags=["v1"])
async def review(aid: int, r: ReviewIn, p: Principal = Depends(require("coach")), db: Db = Depends(dbc)):
    """Atomic: the status flip and the review row commit together or not at all. The conditional UPDATE
    (status='draft') makes concurrent reviewers race safely - exactly one wins, the rest get 409."""
    async with db.tx(p.org_id) as c:
        cur = await (await c.execute("SELECT ai_draft FROM assessments WHERE id=%s", (aid,))).fetchone()
        if not cur:
            raise HTTPException(404, "Not found")
        final = r.final
        if final is not None:
            allowed = set(cur["ai_draft"].get("retrieved_source_ids", []))
            try:
                validate_references(final, allowed)
            except ValueError as e:
                raise HTTPException(422, str(e))
        row = await (await c.execute(
            "UPDATE assessments SET status=%s, final=%s WHERE id=%s AND status='draft' RETURNING id",
            (r.decision, Jsonb((final.model_dump(mode="json") if final else cur["ai_draft"])), aid))).fetchone()
        if not row:
            raise HTTPException(409, "Assessment already reviewed")
        await c.execute("INSERT INTO reviews (org_id, assessment_id, decision, reviewer_id, reviewer, notes) VALUES (%s,%s,%s,%s,%s,%s)",
                        (p.org_id, aid, r.decision, p.user_id, p.handle, r.notes))
    return {"id": aid, "status": r.decision, "coach_edited": final is not None}


@app.get("/v1/athletes/{athlete_id}/trends", tags=["v1"])
async def trends(athlete_id: int, p: Principal = Depends(require("coach")), db: Db = Depends(dbc)):
    q = QUERIES["trend_cte_window"]["sql"]
    async with db.tx(p.org_id, readonly=True) as c:
        rows = await (await c.execute(q, {"athlete_id": athlete_id})).fetchall()
    return json.loads(json.dumps(rows, default=str))


@app.post("/v1/knowledge/search", tags=["v1"])
async def search(s: SearchIn, p: Principal = Depends(require("coach", "submitter")), db: Db = Depends(dbc)):
    try:
        if s.mode == "neural":
            if not neural.available():
                raise HTTPException(503, "The neural embedding model is not available on this server")
            v, col = to_pg(await asyncio.to_thread(neural.embed, s.query)), "embedding_neural"
        else:
            v, col = to_pg(embed(s.query)), "embedding"
    except ValueError:
        raise HTTPException(422, "Query has no embeddable words")
    async with db.tx(p.org_id, readonly=True) as c:
        return await (await c.execute(
            f"""SELECT source_id, source_title, content, 1 - ({col} <=> %s::vector) AS similarity
                FROM knowledge WHERE rubric_id=%s AND (org_id IS NULL OR org_id=%s) AND {col} IS NOT NULL ORDER BY {col} <=> %s::vector LIMIT 5""",
            (v, s.rubric_id, p.org_id, v))).fetchall()


@app.post("/v1/knowledge", status_code=201, tags=["v1"])
async def ingest(k: KnowledgeIn, p: Principal = Depends(require("coach")), db: Db = Depends(dbc)):
    """Embedding ingestion with provenance (source id, title, licence, model, timestamp). Sandboxes may not ingest."""
    if p.sandbox:
        raise HTTPException(403, "Ingestion is disabled in public sandboxes")
    try:
        v = to_pg(embed(k.content))
        nv = to_pg(await asyncio.to_thread(neural.embed, k.content)) if neural.available() else None
    except ValueError:
        raise HTTPException(422, "Content has no embeddable words")
    async with db.tx(p.org_id) as c:
        rub = await (await c.execute("SELECT org_id FROM rubrics WHERE id=%s AND (org_id IS NULL OR org_id=%s)", (k.rubric_id, p.org_id))).fetchone()
        if not rub or rub["org_id"] != p.org_id:
            raise HTTPException(403, "Can only add knowledge to your organization's own rubrics")
        return await (await c.execute(
            """INSERT INTO knowledge (org_id, rubric_id, source_id, source_title, source_license, content, embedding, embedding_model,
                                      embedding_neural, embedding_neural_model)
               VALUES (%s,%s,%s,%s,%s,%s,%s::vector,%s,%s::vector,%s) RETURNING id, source_id""",
            (p.org_id, k.rubric_id, k.source_id, k.source_title, k.source_license, k.content, v, EMBEDDING_MODEL, nv, neural.NEURAL_MODEL if nv else None))).fetchone()


# ---------------------------------------------------------------- static site
STATIC = ROOT / "static"
if STATIC.exists():
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

# Read-only source and docs browser so every evidence link resolves to real files. Allowlisted directories
# and extensions only; the resolved path must stay inside the project (blocks ../ and symlink escapes).
SOURCE_DIRS = ("app", "tests", "migrations", "scripts", "docs", ".github")
SOURCE_TOP = {"README.md", "Dockerfile", "render.yaml", "requirements.txt", "compose.yaml", "pytest.ini", "alembic.ini"}
SOURCE_EXT = {".py", ".sql", ".md", ".yaml", ".yml", ".json", ".csv", ".txt", ".ini", ".mako"}


@app.get("/source/{path:path}", include_in_schema=False)
async def source(path: str):
    p = (ROOT / path).resolve()
    inside = ROOT in p.parents
    top_ok = p.parent == ROOT and p.name in SOURCE_TOP
    dir_ok = inside and p.relative_to(ROOT).parts[0] in SOURCE_DIRS and p.suffix in SOURCE_EXT and "evidence_private" not in p.parts
    notice_ok = inside and p.relative_to(ROOT).parts[0] == "models" and p.name == "NOTICE.md"   # model licence notices only, never weights or tokenizers
    if not (p.is_file() and (top_ok or dir_ok or notice_ok)) or p.name.startswith(".env"):
        raise HTTPException(404, "Not found")
    return FileResponse(p, media_type="text/plain; charset=utf-8", headers={"X-Content-Type-Options": "nosniff"})


@app.get("/", include_in_schema=False)
async def home():
    return FileResponse(STATIC / "index.html")
