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
