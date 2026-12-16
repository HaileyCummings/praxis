"""Curated, read-only SQL examples. The text below is the ONLY SQL the public endpoint will run:
visitors pick a name, they never send SQL. Each runs in a READ ONLY transaction with a statement
timeout, scoped by RLS to the curated organization, with parameters bound (never interpolated)."""

QUERIES = {
    "trend_cte_window": {
        "title": "Longitudinal trend: CTE + window function",
        "explains": "Per-session mean of each metric for one athlete, with the change from the previous session computed by lag() over a partition. Only coach-approved assessments count.",
        "params": ["athlete_id"],
        "sql": """WITH sessions AS (
  SELECT s.id AS submission_id, s.recorded_at, m.metric, m.phase,
         avg(m.value) AS mean_value, min(m.confidence) AS min_confidence
  FROM submissions s
  JOIN assessments a ON a.org_id = s.org_id AND a.submission_id = s.id
  JOIN metrics m     ON m.org_id = a.org_id  AND m.assessment_id = a.id
  WHERE s.athlete_id = %(athlete_id)s AND a.status = 'approved'
  GROUP BY s.id, s.recorded_at, m.metric, m.phase
)
SELECT submission_id, recorded_at::date AS day, metric, phase, round(mean_value::numeric, 1) AS mean_value,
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
