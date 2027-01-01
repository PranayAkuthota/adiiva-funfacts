"""Offline checks using synthetic candidates and provider transports only."""
import json
import os

import httpx
import pytest
from fastapi.testclient import TestClient

from benchmarks import run_benchmark as bench
from catalogue.store import Catalogue
from eval import evaluate, load_test, run_10_topics as sample
from pipeline.filters import load_seen_facts
from pipeline.llm_client import LLMClient, cost_usd
from pipeline.prompts import GENERATE_SCHEMA
from pipeline.run import CHECKS, run_topic, slugify

from .fakes import groq_reply, grounder, llm
from .test_catalogue import fact
from .test_pipeline import GOOD, handler_for, verdict


def test_best_first_and_reviewer_access(monkeypatch):
    monkeypatch.setenv("DB_PATH", ":memory:")
    from api.main import create_app

    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    cat = Catalogue(":memory:")
    rows = [fact("octopus", f"Synthetic octopus {i}.", fun_score=i) for i in (6, 8, 7)]
    cat.ingest(rows[0])  # keep this catalogue independent of the committed sample
    with TestClient(create_app(cat, lambda topic: {"facts": rows})) as client:
        assert client.post("/generate", json={"topic": "octopus"}).status_code == 200
        batch = client.get("/fetch", params={"topic": "octupus", "reader_id": "child"}).json()["facts"]
        assert [r["fun_score"] for r in batch] == [8, 7, 6]
        url = "/facts/" + batch[0]["fact_id"]
        assert client.get(url + "/audit").status_code == 200
        assert client.post(url + "/pull", json={"reason": "demo"}).status_code == 200
        monkeypatch.setenv("ADMIN_TOKEN", "private")
        assert client.post("/generate", json={"topic": "octopus"}).status_code == 401


@pytest.mark.parametrize("fun,kept", [(4, 0), (5, 1)])
def test_isolated_model_chain_and_threshold(tmp_path, fun, kept):
    assert not {"GENERATOR_MODELS", "VERIFIER_MODELS"}.intersection(os.environ)
    result = run_topic("octopus", llm(handler_for([verdict(fun=fun)])), grounder(), tmp_path)
    assert result["models"]["independent_verifier"]
    assert result["kept"] == kept


def test_groq_json_only_and_strict_options():
    bodies = []

    def reply(request):
        bodies.append(json.loads(request.content))
        return groq_reply({"facts": [{}] if len(bodies) == 1 else []})

    client = llm(reply)
    for model in ("llama-3.3-70b-versatile", "openai/gpt-oss-20b"):
        client.complete_json("generate", "system", "user", GENERATE_SCHEMA, [model], 0)
    assert not client.calls[0].ok and client.calls[0].usage_known
    assert bodies[0]["response_format"] == {"type": "json_object"}
    assert "reasoning_effort" not in bodies[0]
    assert json.dumps(GENERATE_SCHEMA) in bodies[0]["messages"][0]["content"]
    assert bodies[-1]["reasoning_effort"] == "low"
    assert bodies[-1]["response_format"]["json_schema"]["strict"]
    assert cost_usd("llama-3.3-70b-versatile", 1000, 1000) == pytest.approx(0.00138)
    assert cost_usd("gemini-3.5-flash-lite", 1000, 1000) == pytest.approx(0.0028)


def test_cost_includes_failed_topics_and_fallback():
    def result(n, stage, cost):
        return dict(kept=n, rejected=1, calls=[dict(stage=stage, cost_usd=cost)],
                    unknown_usage_calls=0, total_cost_usd=cost)

    runs = [result(0, "generate", 0.001), result(4, "verify", 0.0002),
            result(0, "verify_fallback", 0.0008)]
    report = sample.aggregate(runs)
    assert report["cost_per_1000_kept_usd"] == pytest.approx(0.5)
    assert report["under_cost_ceiling"] is False
    assert report["cost_per_1000_kept_by_stage_usd"] == pytest.approx(
        {"generate": 0.25, "verify": 0.05, "verify_fallback": 0.2})
    assert sample.aggregate(runs[:1])["cost_per_1000_kept_usd"] is None
    runs[0]["unknown_usage_calls"] = 1
    assert sample.aggregate(runs)["under_cost_ceiling"] is None


def test_sample_files_and_separate_repeat(tmp_path, monkeypatch):
    calls = []

    def fake(topic, out_dir):
        calls.append((topic, out_dir))
        row = fact(topic, f"Test {len(calls)}")
        (out_dir / (slugify(topic) + ".jsonl")).write_text(json.dumps(row))
        return dict(facts=[row], models={}, kept=1, rejected=0, calls=[], status="ok",
                    reason=None, unknown_usage_calls=0, total_cost_usd=0)

    monkeypatch.setattr(sample, "run_topic", fake)
    report = sample.run_sample(tmp_path)
    assert [t for t, _ in calls] == sample.TOPICS + ["octopus"]
    assert calls[-1][1] != tmp_path and report["kept"] == 10
    assert report["octopus_rerun"]["overlap_count"] == 0
    assert json.loads((tmp_path / "octopus.jsonl").read_text())["fact"] == "Test 1"
    assert len((tmp_path / "sample_10_topics.jsonl").read_text().splitlines()) == 10
    assert len(load_seen_facts(tmp_path, "octopus")) == 9


def test_benchmark_fixed_pool_and_skips(monkeypatch):
    monkeypatch.setattr(bench, "TOPICS", ["octopus"])
    inputs = []

    def handler(request):
        body = json.loads(request.content)
        if body["model"].startswith("llama"):
            return httpx.Response(403)
        if "You write" in body["messages"][0]["content"]:
            return groq_reply({"facts": [{"fact": GOOD, "evidence_id": "e1_1"}]})
        inputs.append(body["messages"][1]["content"])
        return groq_reply({"verdicts": [verdict()]})

    report = bench.benchmark(llm(handler), grounder())
    assert "403" in report["skipped"]["llama-3.3-70b-versatile"]
    assert report["skipped"]["gemini-2.5-flash-lite"] == "missing key"
    assert len(inputs) == 4 and len(set(inputs)) == 1
    assert all(r.get("reference") != r["model"] for r in report["runs"])
    assert all(k in bench.markdown(report) for k in CHECKS)
    active = [r for r in report["results"] if r["topics"]]
    assert len(active) == 4
    for r in active:
        assert r["pass_rates"] == dict.fromkeys(CHECKS, 1)
        assert r["schema_reliability"] == r["kept_rate"] == 1
        assert r["cost_per_1000_kept_usd"] == pytest.approx(1000 * r["cost_usd"])
    assert bench.summarize([], [])["cost_per_1000_kept_usd"] is None


def test_judge_blind_partial_fallback_and_reports():
    rows = [fact("octopus", text, sense="Octopus", fiction=False, evidence_snippet="Wikipedia data",
                 status=status, rejection_reasons=["fun: low"] if status == "rejected" else [])
            for text, status in zip("ABCD", ["kept", "kept", "rejected", "rejected"])]
    seen = []

    def handler(request):
        body = json.loads(request.content)
        groq = request.url.host == "api.groq.com"
        data = body["messages"][1]["content"] if groq else body["contents"][0]["parts"][0]["text"]
        candidates = json.loads(data)["candidates"]
        assert "rejection_reasons" not in data and "status" not in data
        assert all(c["evidence"] == "Wikipedia data" for c in candidates)
        seen.append([c["id"] for c in candidates])
        if groq:
            return groq_reply({"verdicts": [verdict(imitable_danger=True), verdict(id=2)]})
        reply = {"verdicts": [verdict(id=3), verdict(id=4, fun=4)]}
        return httpx.Response(200, json={"usageMetadata": {"promptTokenCount": 10},
                              "candidates": [{"content": {"parts": [{"text": json.dumps(reply)}]}}]})

    client = LLMClient(keys={"groq": "test", "gemini": "test"},
                       http=httpx.Client(transport=httpx.MockTransport(handler)))
    judgments = evaluate.judge(rows, client)
    assert seen == [[1, 2, 3, 4], [3, 4]]
    report = evaluate.summarize(judgments)
    assert report["precision_pct"] == report["recall_pct"] == 50
    assert report["false_positives"][0]["fact"] == "A"
    assert report["false_negatives"][0]["fact"] == "C"
    assert "fun: low" in evaluate.markdown(report)
    rows[0]["models"] = {"generator": evaluate.JUDGES[0], "verifier": evaluate.JUDGES[1]}
    missing = evaluate.summarize(evaluate.judge(rows, client))
    assert missing["unjudged"] == 4
    assert missing["precision_pct"] is missing["recall_pct"] is None


def test_load_workload_and_nearest_rank():
    queries = [load_test.query(i) for i in range(2000)]
    assert len({q["reader_id"] for q in queries}) == 1000
    assert len(set(load_test.TOPICS)) == 500
    assert load_test.percentiles(range(1, 101)) == {"p50": 50, "p95": 95, "p99": 99}


def test_benchmark_cap_is_per_topic_and_retry_cost_is_counted():
    from pipeline.llm_client import CallRecord

    passed = dict.fromkeys(CHECKS, True)
    calls = [CallRecord("verify", "groq", "test", cost_usd=0.001, latency_ms=100),
             CallRecord("verify", "groq", "test", cost_usd=0.002, latency_ms=200, ok=True)]
    stats = bench.summarize([[passed] * 12, [passed] * 2], calls)
    assert stats["kept"] == 12
    assert stats["schema_reliability"] == 0.5
    assert stats["mean_latency_ms"] == 150
    assert stats["cost_per_1000_kept_usd"] == pytest.approx(0.25)


def test_runners_write_reports_without_live_services(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for directory in ("benchmarks", "eval"):
        (tmp_path / directory).mkdir()
    loaded = []
    for module in (sample, bench, evaluate):
        monkeypatch.setattr(module, "load_dotenv", lambda: loaded.append(True))

    def fake_client():
        return llm(handler_for([verdict()]))

    def run(topic, out_dir):
        # Single fake model for the pipeline leaves the stronger judge independent.
        monkeypatch.setenv("VERIFIER_MODELS", "openai/gpt-oss-20b")
        return run_topic(topic, fake_client(), grounder(), out_dir)

    monkeypatch.setattr(sample, "TOPICS", ["octopus"])
    monkeypatch.setattr(sample, "LLMClient", fake_client)
    monkeypatch.setattr(sample, "run_topic", run)
    assert sample.main() == 0
    assert json.loads((tmp_path / "outputs/10_topics_report.json").read_text())["kept"] == 1
    assert (tmp_path / "outputs/octopus.summary.json").exists()

    monkeypatch.setattr(bench, "TOPICS", ["octopus"])
    monkeypatch.setattr(bench, "LLMClient", fake_client)
    monkeypatch.setattr(bench, "WikipediaGrounder", grounder)
    assert bench.main() == 0
    assert json.loads((tmp_path / "benchmarks/results.json").read_text())["runs"]
    assert "JSON/schema" in (tmp_path / "benchmarks/BENCHMARK_REPORT.md").read_text()

    monkeypatch.setattr(evaluate, "LLMClient", lambda: llm(handler_for([verdict(), verdict(id=2)])))
    assert evaluate.main() == 0
    assert json.loads((tmp_path / "eval/eval_report.json").read_text())["unjudged"] == 0
    assert "Precision" in (tmp_path / "eval/EVAL_REPORT.md").read_text()
    assert len(loaded) == 3
