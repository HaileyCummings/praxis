"""Neural embeddings: the local ONNX model, vectors persisted with pgvector, retrieval quality measured in SQL, live neural search."""
import json
import uuid
from pathlib import Path

import numpy as np
import pytest

from app import neural
from tests.conftest import COACH, new_sandbox

pytestmark = pytest.mark.skipif(not neural.available(), reason="onnxruntime/tokenizers or the model file is missing")
ROOT = Path(__file__).resolve().parent.parent


def test_embeddings_are_unit_length_deterministic_and_semantic():
    a, b, c = (np.array(neural.embed(t)) for t in ("a blurred photo cannot support a judgement", "the picture is fuzzy so we cannot judge it", "elbow angle through the swing"))
    assert a.shape == (384,) and abs(np.linalg.norm(a) - 1) < 1e-4
    assert np.allclose(a, neural.embed("a blurred photo cannot support a judgement"), atol=1e-6)
    assert a @ b > a @ c + 0.2                                  # paraphrase is closer than an unrelated sentence


def test_empty_text_is_rejected():
    with pytest.raises(ValueError):
        neural.embed("   ")


def test_served_int8_model_stays_close_to_the_full_precision_model():
    f = json.loads((ROOT / "docs/evidence/neural_fidelity.json").read_text())
    assert f["cosine_min"] > 0.98 and f["n_texts"] >= 21


def test_model_file_matches_the_recorded_hash():
    assert neural.model_sha256() == "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21"


async def test_every_shared_criterion_has_a_neural_vector_with_provenance(su_sql):
    n, missing, models = su_sql.execute("SELECT count(*), count(*) FILTER (WHERE embedding_neural IS NULL), array_agg(DISTINCT embedding_neural_model) FROM knowledge WHERE org_id IS NULL").fetchone()
    assert n >= 21 and missing == 0 and models == [neural.NEURAL_MODEL]


async def test_retrieval_quality_is_computed_in_sql_and_neural_beats_lexical(client):
    r = await client.get("/api/public/sql/retrieval_quality")
    assert r.status_code == 200
    rows = {x["kind"]: x for x in r.json()["rows"]}
    allq = rows["all queries"]
    assert allq["queries"] == 60 and set(rows) == {"all queries", "keyword", "paraphrase", "indirect"}
    assert float(allq["neural_recall_at_1"]) > float(allq["lexical_recall_at_1"]) + 0.15
    assert float(allq["neural_recall_at_1"]) > 4 * float(allq["chance_recall_at_1"])
    assert float(rows["paraphrase"]["neural_recall_at_1"]) > float(rows["paraphrase"]["lexical_recall_at_1"])


async def test_recorded_evaluation_matches_the_live_sql(client):
    rec = json.loads((ROOT / "docs/evidence/retrieval_eval.json").read_text())
    live = {x["kind"]: x for x in (await client.get("/api/public/sql/retrieval_quality")).json()["rows"]}["all queries"]
    assert rec["overall"]["neural"]["recall_at_1"] == pytest.approx(float(live["neural_recall_at_1"]), abs=0.001)
    assert rec["overall"]["lexical"]["recall_at_1"] == pytest.approx(float(live["lexical_recall_at_1"]), abs=0.001)


async def test_live_neural_search_and_sql_variant(client):
    hdr, info = await new_sandbox(client, "10.0.8.1")
    r = await client.post("/v1/knowledge/search", headers=hdr, json={"rubric_id": info["rubric_ids"]["culinary_v2"], "query": "a big black patch could be burnt food or dark sauce", "mode": "neural"})
    assert r.status_code == 200 and r.json()[0]["source_id"] == "culinary-v2#dark_regions"
    q = f"/api/public/sql/vector_retrieval_neural?rubric_id={info['rubric_ids']['golf']}&query=" + "the far arm is hidden from the camera"
    rows = (await client.get(q)).json()["rows"]
    assert rows[0]["source_id"] in ("golf-v1#view", "golf-v1#occlusion")


async def test_neural_mode_degrades_to_503_when_the_model_is_missing(client, monkeypatch):
    monkeypatch.setattr(neural, "available", lambda: False)
    hdr, info = await new_sandbox(client, "10.0.8.2")
    r = await client.post("/v1/knowledge/search", headers=hdr, json={"rubric_id": info["rubric_ids"]["golf"], "query": "elbow", "mode": "neural"})
    assert r.status_code == 503
    r = await client.post("/v1/knowledge/search", headers=hdr, json={"rubric_id": info["rubric_ids"]["golf"], "query": "elbow"})
    assert r.status_code == 200 and r.json()


async def test_ingest_stores_both_embeddings(client, su_sql):
    org = su_sql.execute("SELECT org_id FROM users WHERE role='coach' LIMIT 1").fetchone()[0]
    rid = su_sql.execute("INSERT INTO rubrics (org_id, domain, version, title) VALUES (%s,'culinary',55,'neural ingest') RETURNING id", (org,)).fetchone()[0]
    r = await client.post("/v1/knowledge", headers=COACH, json={"rubric_id": rid, "source_id": "n#1", "source_title": "House style", "source_license": "mine", "content": "Sauces should be glossy and not split."})
    assert r.status_code == 201
    m, d = su_sql.execute("SELECT embedding_neural_model, vector_dims(embedding_neural) FROM knowledge WHERE source_id='n#1'").fetchone()
    assert m == neural.NEURAL_MODEL and d == 384
