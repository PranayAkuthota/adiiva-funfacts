import os

from fastapi.testclient import TestClient

os.environ["DB_PATH"] = ":memory:"

from api.main import create_app          # noqa: E402
from catalogue.store import Catalogue    # noqa: E402

from .test_catalogue import fact         # noqa: E402


def test_cold_topic_then_audit_and_pull(monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    cat, calls = Catalogue(":memory:"), []
    cat.ingest(fact("octopus", "An octopus has three hearts."))

    def runner(topic):
        calls.append(topic)
        return {"facts": [fact(topic, "A narwhal has a long tusk.")]}

    client = TestClient(create_app(cat, runner, seed_dir=None))
    cold = client.get("/fetch", params={"topic": "narwhal", "reader_id": "a"})
    assert cold.json()["status"] == "generating" and not cold.json()["facts"] and calls == ["narwhal"]
    assert "X-Server-Latency-Ms" in cold.headers
    warm = client.get("/fetch", params={"topic": "narwhals", "reader_id": "a"}).json()["facts"][0]
    assert client.get(f"/facts/{warm['fact_id']}/audit").status_code == 200
    assert client.post(f"/facts/{warm['fact_id']}/pull", json={"reason": "test"}).status_code == 200
    assert client.get("/metrics").json()["pulled"] == 1


def test_pull_validates_and_persists_trimmed_reason(monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    cat = Catalogue(":memory:")
    fid = cat.ingest(fact("octopus", "An octopus has three hearts."))["fact_id"]
    with TestClient(create_app(cat, seed_dir=None)) as client:
        path = f"/facts/{fid}"
        for invalid in ("   ", "  ab  ", "a" * 501):
            assert client.post(path + "/pull", json={"reason": invalid}).status_code == 422
        assert client.get(path + "/audit").json()["status"] == "live"
        assert client.post(path + "/pull", json={"reason": "  inaccurate  "}).status_code == 200
        audit = client.get(path + "/audit").json()
        assert audit["pulled_reason"] == "inaccurate"
        assert [item["reason"] for item in audit["takedown_history"]] == ["inaccurate"]


def test_blank_topics_do_not_spend_quota_or_start_background_work(monkeypatch):
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("MAX_GENERATE_PER_MINUTE", "1")
    monkeypatch.setenv("MAX_GENERATE_PER_DAY", "1")
    calls = []

    def runner(topic):
        calls.append(topic)
        return {"facts": [fact(topic, "An octopus has three hearts.")]}

    with TestClient(create_app(Catalogue(":memory:"), runner, seed_dir=None)) as client:
        assert client.post("/generate", json={"topic": "   "}).status_code == 422
        assert client.get("/fetch", params={"topic": "   ", "reader_id": "a"}).status_code == 422
        assert calls == []
        assert client.post("/generate", json={"topic": "  octopus  "}).status_code == 200
        assert calls == ["octopus"]
        assert client.post("/generate", json={"topic": "wombat"}).status_code == 429
        response = client.get("/fetch", params={"topic": " " * 200 + "octopus", "reader_id": "a"})
        assert response.json()["status"] == "ok"
