"""Curated, read-only SQL examples. The text below is the ONLY SQL the public endpoint will run:
visitors pick a name, they never send SQL. Each runs in a READ ONLY transaction with a statement
timeout, scoped by RLS to the curated organization, with parameters bound (never interpolated)."""

QUERIES = {
    "trend_cte_window": {
        "title": "Longitudinal trend: CTE + window function",
        "explains": "Per-session mean of each metric for one athlete, with the change from the previous session computed by lag() over a partition. Only coach-approved assessments count.",
        "params": ["athlete_id"],
        "sql": """WITH sessions AS (
  SELECT s.id AS submission_id, s.recorded_at, m.metric, m.phase, min(m.source) AS source,
         avg(m.value) AS mean_value, min(m.confidence) AS min_confidence
  FROM submissions s
  JOIN assessments a ON a.org_id = s.org_id AND a.submission_id = s.id
  JOIN metrics m     ON m.org_id = a.org_id  AND m.assessment_id = a.id
  WHERE s.athlete_id = %(athlete_id)s AND a.status = 'approved'
  GROUP BY s.id, s.recorded_at, m.metric, m.phase
)
SELECT submission_id, recorded_at::date AS day, metric, phase, source, round(mean_value::numeric, 1) AS mean_value,
       round((mean_value - lag(mean_value) OVER w)::numeric, 1) AS change_from_previous,
       round(min_confidence::numeric, 2) AS min_confidence
FROM sessions
WINDOW w AS (PARTITION BY metric, phase ORDER BY recorded_at, submission_id)
ORDER BY metric, recorded_at
LIMIT 60""",
    },
    "review_funnel": {
        "title": "Review funnel: FILTER aggregates and a join",
        "explains": "How many submissions are drafted, approved, rejected or abstained, per rubric, using aggregate FILTER clauses.",
        "params": [],
        "sql": """SELECT r.domain, r.version,
       count(*)                                       AS submissions,
       count(a.id)                                    AS with_assessment,
       count(*) FILTER (WHERE a.status = 'approved')  AS approved,
       count(*) FILTER (WHERE a.status = 'rejected')  AS rejected,
       count(*) FILTER (WHERE a.abstained)            AS abstained
FROM submissions s
JOIN rubrics r ON r.id = s.rubric_id
LEFT JOIN assessments a ON a.org_id = s.org_id AND a.submission_id = s.id
GROUP BY r.domain, r.version
ORDER BY r.domain, r.version""",
    },
    "vector_retrieval": {
        "title": "pgvector retrieval scoped to rubric version",
        "explains": "Nearest criteria to a text query by cosine distance (<=>) within one rubric version. The query vector is computed in Python and bound as a parameter. RLS additionally restricts rows to shared curated or the caller's own tenant.",
        "params": ["rubric_id", "query"],
        "sql": """SELECT source_id, source_title, round((1 - (embedding <=> %(qvec)s::vector))::numeric, 3) AS similarity, left(content, 110) AS excerpt
FROM knowledge
WHERE rubric_id = %(rubric_id)s
ORDER BY embedding <=> %(qvec)s::vector
LIMIT 5""",
    },
    "vector_retrieval_neural": {
        "title": "pgvector retrieval with neural embeddings (live)",
        "explains": "The same nearest-criteria query on the 384-dimension MiniLM vectors. The query text is embedded on the server by the local ONNX model (a live neural inference, a few milliseconds), then bound as a parameter. Compare the ranking with the lexical query above.",
        "params": ["rubric_id", "query"],
        "embedder": "neural",
        "sql": """SELECT source_id, source_title, round((1 - (embedding_neural <=> %(qvec)s::vector))::numeric, 3) AS similarity, left(content, 110) AS excerpt
FROM knowledge
WHERE rubric_id = %(rubric_id)s AND embedding_neural IS NOT NULL
ORDER BY embedding_neural <=> %(qvec)s::vector
LIMIT 5""",
    },
    "retrieval_quality": {
        "title": "Retrieval quality, measured in SQL: lexical vs neural",
        "explains": "60 author-written queries (keyword, paraphrase, indirect). For each, every criterion in the expected criterion's rubric is ranked by cosine distance under each embedding with rank() over a window, and the rank of the expected criterion becomes recall@1, recall@3 and mean reciprocal rank. Small set, same author as the criteria: treat it as a measurement of this prototype, not a benchmark.",
        "params": [],
        "sql": """WITH cand AS (
  SELECT q.id AS qid, q.kind, k.source_id = q.expected_source_id AS is_target,
         rank() OVER (PARTITION BY q.id ORDER BY k.embedding        <=> q.embedding)        AS r_lexical,
         rank() OVER (PARTITION BY q.id ORDER BY k.embedding_neural <=> q.embedding_neural) AS r_neural,
         count(*)  OVER (PARTITION BY q.id)                                                 AS candidates
  FROM eval_queries q
  JOIN knowledge e ON e.source_id = q.expected_source_id AND e.org_id IS NULL
  JOIN knowledge k ON k.rubric_id = e.rubric_id          AND k.org_id IS NULL
)
SELECT coalesce(kind, 'all queries') AS kind, count(*) AS queries,
       round(avg((r_lexical = 1)::int)::numeric, 3) AS lexical_recall_at_1, round(avg((r_neural = 1)::int)::numeric, 3) AS neural_recall_at_1,
       round(avg((r_lexical <= 3)::int)::numeric, 3) AS lexical_recall_at_3, round(avg((r_neural <= 3)::int)::numeric, 3) AS neural_recall_at_3,
       round(avg(1.0 / r_lexical)::numeric, 3) AS lexical_mrr, round(avg(1.0 / r_neural)::numeric, 3) AS neural_mrr,
       round(avg(1.0 / candidates)::numeric, 3) AS chance_recall_at_1
FROM cand WHERE is_target
GROUP BY ROLLUP (kind)
ORDER BY kind NULLS LAST""",
    },
    "ai_vs_coach": {
        "title": "AI draft vs coach final",
        "explains": "Original machine draft preserved next to the coach's decision, using jsonb operators. The draft column is immutable (trigger-enforced).",
        "params": [],
        "sql": """SELECT a.id AS assessment_id, a.status, a.abstained,
       jsonb_array_length(a.ai_draft->'observations') AS draft_observations,
       CASE WHEN a.final IS NULL THEN NULL ELSE jsonb_array_length(a.final->'observations') END AS final_observations,
       a.ai_draft IS DISTINCT FROM a.final AS coach_changed_draft,
       r.decision, r.notes
FROM assessments a LEFT JOIN reviews r ON r.org_id = a.org_id AND r.assessment_id = a.id
ORDER BY a.id LIMIT 20""",
    },
}

QUERIES.update({
    "domain_measurements": {
        "title": "Measurements by domain and session (view over four tables)",
        "explains": "v_domain_measurements joins metrics, assessments, submissions and rubrics, so one query answers: for each domain and session, which measures exist, how many samples, their range, and the lowest confidence. The view is security_invoker, so row-level security still applies through it.",
        "params": [],
        "sql": """SELECT domain, session_id, metric, unit, count(*) AS samples,
       round(min(value)::numeric, 1) AS min_value, round(max(value)::numeric, 1) AS max_value,
       round(min(confidence)::numeric, 2) AS min_confidence, min(source) AS source
FROM v_domain_measurements
WHERE starts_with(media_ref, 'clip:')
GROUP BY domain, session_id, metric, unit
ORDER BY domain, session_id, metric
LIMIT 60""",
    },
    "evidence_timeline": {
        "title": "Timestamped evidence for one domain",
        "explains": "Evidence events (machine observations and reviewer annotations) in time order for every session in a domain, with the gap since the previous event from lag() over a partition by session. Machine rows carry the method's confidence; reviewer rows do not, and a CHECK constraint enforces that.",
        "params": ["domain"],
        "sql": """SELECT s.id AS session_id, e.timestamp_ms, e.kind, e.source, round(e.confidence::numeric, 2) AS confidence,
       e.timestamp_ms - lag(e.timestamp_ms) OVER (PARTITION BY s.id ORDER BY e.timestamp_ms, e.id) AS ms_since_previous,
       left(e.detail, 90) AS detail
FROM evidence_events e
JOIN assessments a ON a.org_id = e.org_id AND a.id = e.assessment_id
JOIN submissions s ON s.org_id = a.org_id AND s.id = a.submission_id
JOIN rubrics r ON r.id = s.rubric_id
WHERE r.domain = %(domain)s
ORDER BY s.id, e.timestamp_ms, e.id
LIMIT 40""",
    },
    "review_outcomes_by_domain": {
        "title": "Review outcomes by domain",
        "explains": "How many sessions in each domain are drafted, approved, rejected or abstained, with the share of machine observations that a human changed before approving. Uses FILTER aggregates and jsonb array lengths.",
        "params": [],
        "sql": """SELECT r.domain,
       count(*)                                          AS sessions,
       count(*) FILTER (WHERE a.status = 'draft')        AS awaiting_review,
       count(*) FILTER (WHERE a.status = 'approved')     AS approved,
       count(*) FILTER (WHERE a.status = 'rejected')     AS rejected,
       count(*) FILTER (WHERE a.abstained)               AS abstained,
       count(*) FILTER (WHERE a.final IS NOT NULL AND a.final IS DISTINCT FROM a.ai_draft) AS human_edited
FROM submissions s
JOIN rubrics r ON r.id = s.rubric_id
JOIN assessments a ON a.org_id = s.org_id AND a.submission_id = s.id
GROUP BY r.domain
ORDER BY r.domain""",
    },
    "comparable_observations": {
        "title": "Comparable observations: same domain, same metric, same unit",
        "explains": "Only metrics measured in two or more sessions of the same domain and in the same unit are comparable. HAVING keeps just those, so a domain with a single clip returns no row rather than an invented comparison.",
        "params": [],
        "sql": """SELECT domain, metric, unit, count(DISTINCT session_id) AS sessions,
       round(min(value)::numeric, 1) AS lowest, round(max(value)::numeric, 1) AS highest,
       round(avg(confidence)::numeric, 2) AS mean_confidence
FROM v_domain_measurements
WHERE starts_with(media_ref, 'clip:')
GROUP BY domain, metric, unit
HAVING count(DISTINCT session_id) >= 2
ORDER BY domain, metric
LIMIT 40""",
    },
    "domain_retrieval": {
        "title": "Retrieval scoped to a domain's latest rubric version",
        "explains": "Nearest criteria to a text query by cosine distance, restricted to one domain and its newest rubric version through a join and a correlated subquery. The criteria of other domains cannot appear, which is the point of scoping.",
        "params": ["domain", "query"],
        "sql": """SELECT r.domain, r.version, k.source_id, round((1 - (k.embedding <=> %(qvec)s::vector))::numeric, 3) AS similarity, left(k.content, 100) AS excerpt
FROM knowledge k
JOIN rubrics r ON r.id = k.rubric_id
WHERE r.domain = %(domain)s
  AND r.version = (SELECT max(r2.version) FROM rubrics r2 WHERE r2.domain = r.domain AND r2.org_id IS NOT DISTINCT FROM r.org_id)
ORDER BY k.embedding <=> %(qvec)s::vector
LIMIT 5""",
    },
})
