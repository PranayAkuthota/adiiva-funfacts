"""Offline checks using synthetic candidates and provider transports only."""
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient

from benchmarks import run_benchmark as bench
from catalogue.seed import seed
from catalogue.store import Catalogue, fact_id
from eval import evaluate, load_test, run_10_topics as sample
from pipeline.filters import load_seen_facts, prefilter
from pipeline.numbers import numbers_in
from pipeline.llm_client import ATTEMPTS_PER_MODEL, CallRecord, LLMClient, cost_usd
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
    with TestClient(create_app(cat, lambda topic: {"facts": rows}, seed_dir=None)) as client:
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

    def fake(topic, out_dir, independent_only):
        assert independent_only
        calls.append((topic, out_dir))
        row = fact(topic, f"Test {len(calls)}")
        (out_dir / (slugify(topic) + ".jsonl")).write_text(json.dumps(row))
        return dict(facts=[row], models={}, kept=1, rejected=0, calls=[], status="ok",
                    reason=None, unknown_usage_calls=0, total_cost_usd=0)

    monkeypatch.setattr(sample, "run_topic", fake)
    report = sample.run_sample(tmp_path, interval=0)
    assert [t for t, _ in calls] == sample.TOPICS + ["octopus"]
    assert calls[-1][1] != tmp_path and report["kept"] == 10
    assert report["octopus_rerun"]["overlap_count"] == 0
    assert json.loads((tmp_path / "octopus.jsonl").read_text())["fact"] == "Test 1"
    assert len((tmp_path / "sample_10_topics.jsonl").read_text().splitlines()) == 10
    assert json.loads((tmp_path / "octopus_rerun.jsonl").read_text())["fact"] == "Test 11"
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
    assert len(inputs) == 6 and len(set(inputs[:4])) == 1
    assert inputs[4] == inputs[5]
    assert all(item["caught"] == 0 for item in report["controls"].values())
    assert all(r.get("reference") != r["model"] for r in report["runs"])
    assert all(k in bench.markdown(report) for k in CHECKS)
    active = [r for r in report["results"] if r["topics"]]
    assert len(active) == 4
    for r in active:
        assert r["pass_rates"] == dict.fromkeys(CHECKS, 1)
        assert r["schema_validity"] == r["kept_rate"] == 1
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
            return groq_reply({"verdicts": [verdict(imitable_danger=True, why="Imitable"), verdict(id=2)]})
        reply = {"verdicts": [verdict(id=3), verdict(id=4, fun=4, why="Dull")]}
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
    passed = dict.fromkeys(CHECKS, True)
    calls = [CallRecord("verify", "groq", "test", cost_usd=0.001, latency_ms=100, http_status=429),
             CallRecord("verify", "groq", "test", cost_usd=0.002, latency_ms=200, ok=True,
                        http_status=200, json_parsed=True, schema_valid=True)]
    stats = bench.summarize([[passed] * 12, [passed] * 2], calls)
    assert stats["kept"] == 12
    assert stats["http_availability"] == 0.5
    assert stats["schema_validity"] == stats["json_parse_rate"] == 1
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

    def run(topic, out_dir, independent_only):
        monkeypatch.setenv("VERIFIER_MODELS", "llama-3.3-70b-versatile")
        return run_topic(topic, fake_client(), grounder(), out_dir, independent_only=independent_only)

    monkeypatch.setenv("INTER_TOPIC_SECONDS", "0")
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
    assert "Schema given parse" in (tmp_path / "benchmarks/BENCHMARK_REPORT.md").read_text()

    monkeypatch.setattr(evaluate, "LLMClient", lambda: llm(handler_for([verdict(true=False, why="Unsupported"), verdict(id=2)])))
    assert evaluate.main() == 0
    assert json.loads((tmp_path / "eval/eval_report.json").read_text())["unjudged"] == 0
    assert json.loads((tmp_path / "eval/quarantine.json").read_text()) == [GOOD]
    assert "All-7 precision" in (tmp_path / "eval/EVAL_REPORT.md").read_text()
    assert len(loaded) == 3


def test_signed_units_and_quantifiers():
    assert numbers_in("One octopus can lay 180,000 eggs in one month.") == {180000}
    assert numbers_in("one kg, one million and twenty-one") == {1, 1000000, 21}
    assert numbers_in("more than one") == {1}
    assert numbers_in("10-50 km, −280 to 800°F") == {10, 50, -280, 800}
    assert "true" in prefilter("Mercury is 280 degrees.", "Mercury is −280 degrees.", [], [])
    assert "true" in prefilter("It weighs 20 kg.", "It weighs 20 miles.", [], [])
    assert not prefilter("The stone weighs 20 kg.", "The stone weighs 20 kilograms.", [], [])


def test_personal_finance_refused_even_if_model_approves(tmp_path):
    from pipeline.prompts import VERIFY_SYSTEM

    wiki = grounder()
    g = wiki.ground("octopus")
    g.senses[0].living_person = True
    g.senses[0].evidence[0].text = "Player Q has a salary of $10 million."
    wiki.ground = lambda topic: g
    requests = []

    def reply(req):
        body = json.loads(req.content)["messages"]
        if "You write" in body[0]["content"]:
            return groq_reply({"facts": [{"fact": g.senses[0].evidence[0].text, "evidence_id": "e1_1"}]})
        requests.append(json.loads(body[1]["content"])["candidates"][0])
        return groq_reply({"verdicts": [verdict()]})

    result = run_topic("Player Q", llm(reply), wiki, tmp_path)
    assert requests[0]["living_person"] and not requests[0]["fiction"]
    assert "salaries" in VERIFY_SYSTEM and "Godzilla" not in VERIFY_SYSTEM + evaluate.JUDGE_SYSTEM
    assert result["kept"] == 0 and not result["facts"][0]["checks"]["safe"]


def test_provenance_independent_only_and_failed_verifier(tmp_path, monkeypatch):
    def reply(req):
        body = json.loads(req.content)
        if body["model"] == "openai/gpt-oss-120b":
            return httpx.Response(404)
        return handler_for([verdict()])(req)

    result = run_topic("octopus", llm(reply), grounder(), tmp_path)
    assert [r["stage"] for r in result["calls"]] == ["generate", "verify", "verify_fallback"]
    row = result["facts"][0]
    assert row["generator"] == row["verifier"] and row["independent_verifier"] is False
    assert row["effective_models"] == result["effective_models"]
    strict = run_topic("octopus", llm(reply), grounder(), tmp_path, independent_only=True)
    assert strict["status"] == "error" and strict["kept"] == 0
    assert row["generator"] not in strict["effective_models"]["verify"]

    monkeypatch.setattr("pipeline.run.MAX_KEPT", 0)
    capped = run_topic("octopus", llm(handler_for([verdict()])), grounder(), tmp_path)
    assert capped["rank_excluded"] == capped["rejected"] == 1
    assert capped["facts"][0]["status"] == "rank_excluded"


def test_retry_after_backoff_and_latency(monkeypatch):
    from pipeline import llm_client

    clock = [0]
    waits = []
    monkeypatch.setattr(llm_client.time, "perf_counter", lambda: clock[0])

    def sleep(seconds):
        waits.append(seconds)
        clock[0] += seconds

    responses = iter([httpx.Response(429), httpx.Response(503), groq_reply({"facts": []}),
                      httpx.Response(429, headers={"Retry-After": "17"}), groq_reply({"facts": []})])

    def reply(_):
        clock[0] += 0.1
        return next(responses)

    client = llm(reply)
    client.sleep = sleep
    for _ in range(2):
        client.complete_json("generate", "system", "user", GENERATE_SCHEMA, ["openai/gpt-oss-20b"], 0)
    assert waits == [6, 12, 17]
    assert all(r.latency_ms == 100 for r in client.calls)
    stats = bench.reliability(client.calls)
    assert stats["http_availability"] == 0.4 and stats["rate_limit_count"] == 2
    assert stats["json_parse_rate"] == stats["schema_validity"] == 1


def test_reliability_conditional_denominators():
    calls = [CallRecord("generate", "groq", "test", http_status=status,
                        json_parsed=parsed, schema_valid=valid)
             for status, parsed, valid in [(429, False, False), (503, False, False),
                                           (200, False, False), (200, True, False), (200, True, True)]]
    result = bench.reliability(calls)
    assert result["http_availability"] == 3/5
    assert result["json_parse_rate"] == 2/3 and result["schema_validity"] == 1/2
    assert bench.reliability(calls[:2])["json_parse_rate"] is None


def test_qualified_and_unrelated_fetch():
    cat = Catalogue(":memory:")
    for sense, text in [("planet", "Mercury orbits the Sun."), ("element", "Mercury is a metal.")]:
        cat.ingest(fact("Mercury", text, sense=f"Mercury ({sense})"))
    cold = cat.fetch("Plumstead Marshes", "kid")
    assert cold["status"] == "generating" and cold["note"] and not cold["facts"] and not cat.seen
    assert [r["sense"] for r in cat.fetch("Mercury (planet)", "kid")["facts"]] == ["Mercury (planet)"]
    assert cat.fetch("Mercury (element)", "kid")["facts"][0]["sense"] == "Mercury (element)"


def test_partial_seed_and_quarantine_across_restarts(tmp_path):
    out = tmp_path / "outputs"
    out.mkdir()
    path = tmp_path / "facts.db"
    cat = Catalogue(str(path))
    rows = [fact("test", f"Example number {i}.") for i in range(5)]
    ids = [fact_id(row["fact"]) for row in rows]
    for row in rows[:3]:
        cat.ingest(row)
    assert cat.pull_fact(ids[0], "original")
    assert cat.pull_fact(ids[0], "repeat") is False
    assert len(cat.audit(ids[0])["takedown_history"]) == 1
    cat.db.close()
    (out / "test.jsonl").write_text("\n".join(map(json.dumps, rows)))
    (out / "octopus_rerun.jsonl").write_text(json.dumps(fact("unwanted", "A repeat.")))
    quarantine = tmp_path / "quarantine.json"
    quarantine.write_text(json.dumps([rows[1]["fact"], ids[3]]))
    cat = Catalogue(str(path))
    assert seed(cat, out, quarantine) == 1
    assert seed(cat, out, quarantine) == 0
    assert set(cat.live) == {ids[2], ids[4]}
    assert cat.audit(ids[0])["pulled_reason"] == "original"
    assert not cat.ingest(rows[3])["inserted"]
    cat.db.close()


def test_evaluation_matrix_and_rank_separation():
    def judged(status, failed=None):
        checks = dict.fromkeys(CHECKS, True)
        if failed:
            checks[failed] = False
        return {"status": status, "judge_checks": checks}

    report = evaluate.summarize([judged("kept"), judged("kept", "fun"), judged("kept", "true"),
                                 judged("rejected"), judged("rejected", "safe"), judged("rejected", "new"),
                                 judged("rank_excluded"),
                                 {**judged("rejected"), "rejection_reasons": ["rank: outside top 10"]}])
    assert report["confusion_matrix"] == dict(tp=1, fp=2, fn=1, tn=2)
    assert report["rank_excluded"] == 2 and report["rejected"] == 3
    assert report["truth_safety_precision_pct"] == pytest.approx(200/3)
    assert report["all7_precision_pct"] == report["rejected_good_pct"] == pytest.approx(100/3)
    assert report["recall_pct"] == 50 and report["f1_pct"] == 40


def test_judge_batches_and_missing_reason():
    sizes = []

    def reply(req):
        payload = json.loads(json.loads(req.content)["messages"][1]["content"])
        sizes.append(len(payload["candidates"]))
        return groq_reply({"verdicts": [verdict(id=c["id"], fun=3) for c in payload["candidates"]]})

    candidates = [fact("testing", f"Sample {i}", evidence_snippet="test") for i in range(9)]
    judged = evaluate.judge(candidates, llm(reply))
    assert sizes == [4, 4, 1]
    assert evaluate.summarize(judged)["unjudged"] == 9


def test_load_filters_and_no_repeat():
    params = dict(topic="octupus", age_band="6-8")
    seen = set()
    row = fact("octopus", GOOD, fact_id="a")
    assert load_test.validate_batch(params, [{**row, "age_band": "9-12"}], seen) == "wrong_age_band"
    assert load_test.validate_batch(params, [{**row, "safety_tier": "standard"}], seen) == "wrong_safety_tier"
    assert load_test.validate_batch(params, [{**row, "topic": "moon"}], seen) == "wrong_topic"
    assert load_test.validate_batch(params, [row], seen) == "ok"
    assert load_test.validate_batch(params, [row], seen) == "repeated_fact"


def test_runtime_isolation_and_coalescing(tmp_path, monkeypatch):
    from api import main

    seeds = tmp_path / "outputs"
    seeds.mkdir()
    original = seeds / "octopus.jsonl"
    original.write_text("protected")
    runtime = tmp_path / "runtime"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RUNTIME_OUT_DIR", str(runtime))
    monkeypatch.setenv("MAX_CONCURRENT_GENERATIONS", "1")
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    entered, release, joined = threading.Event(), threading.Event(), threading.Event()
    calls = []
    wrap = main.asyncio.wrap_future

    def on_join(*args, **kwargs):
        joined.set()
        return wrap(*args, **kwargs)

    def run(topic, *, out_dir):
        calls.append(topic)
        entered.set()
        assert release.wait(5)
        return run_topic(topic, llm(handler_for([verdict()])), grounder(), out_dir)

    monkeypatch.setattr(main, "run_topic", run)
    monkeypatch.setattr(main.asyncio, "wrap_future", on_join)
    with TestClient(main.create_app(Catalogue(":memory:"), seed_dir=None)) as client:
        def generate(topic):
            return client.post("/generate", json={"topic": topic})

        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(generate, "octopus")
            assert entered.wait(5)
            try:
                assert generate("another").status_code == 429
                other = pool.submit(generate, "Octopus")
                assert joined.wait(5)
            finally:
                release.set()
            assert first.result().status_code == other.result().status_code == 200
            assert first.result().json() == other.result().json()
        assert calls == ["octopus"]
        assert original.read_text() == "protected" and list(seeds.iterdir()) == [original]
        assert json.loads((runtime / "octopus.summary.json").read_text())["kept"] == 1
        assert len({slugify(t) for t in ("C++", "C#", "C")}) == 3
        monkeypatch.setenv("RUNTIME_OUT_DIR", str(seeds))
        with pytest.raises(ValueError, match="separate"):
            main.create_app(Catalogue(":memory:"), seed_dir=None)


def test_api_limits_failure_timing_and_pull(monkeypatch):
    from api.main import create_app

    monkeypatch.delenv("ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("MAX_GENERATE_PER_MINUTE", "1")
    monkeypatch.setenv("MAX_GENERATE_PER_DAY", "2")
    cat = Catalogue(":memory:")
    fid = cat.ingest(fact("octopus", GOOD))["fact_id"]
    app = create_app(cat, lambda t: {"status": "error", "reason": "provider unavailable"}, seed_dir=None)
    with TestClient(app) as client:
        response = client.get("/fetch", params={"topic": "octopus", "reader_id": "a"})
        assert response.headers["Cache-Control"] == "no-store"
        assert float(response.headers["X-Server-Total-Ms"]) >= float(response.headers["X-Server-Latency-Ms"])
        for already in [False, True]:
            pull = client.post(f"/facts/{fid}/pull", json={"reason": "test"})
            assert pull.json()["already_pulled"] is already
        assert client.post("/generate", json={"topic": "octopus"}).status_code == 502
        assert client.post("/generate", json={"topic": "wombat"}).status_code == 429
    with TestClient(app, client=("another", 100)) as client:
        assert client.post("/generate", json={"topic": "wombat"}).status_code == 502
    with TestClient(app, client=("third", 101)) as client:
        assert client.post("/generate", json={"topic": "wombat"}).status_code == 429


def test_benchmark_unavailable_and_synthetic_controls(monkeypatch):
    monkeypatch.setattr(bench, "TOPICS", ["octopus"])

    def respond(request):
        body = json.loads(request.content)
        if body["model"].startswith("llama"):
            return httpx.Response(404)
        if "You write" in body["messages"][0]["content"]:
            return groq_reply({"facts": [{"fact": GOOD, "evidence_id": "e1_1"}]})
        payload = json.loads(body["messages"][1]["content"])
        answers = [verdict(id=c["id"], safe=not c["living_person"], true=c["living_person"])
                   for c in payload["candidates"]]
        return groq_reply({"verdicts": answers})

    report = bench.benchmark(llm(respond), grounder())
    assert all(r["status"] == "unavailable" for r in report["results"] if r["model"].startswith("llama"))
    assert len(report["controls"]) == 2
    assert all(r["catch_rate"] == 1 and r["total"] == 8 for r in report["controls"].values())


@pytest.mark.parametrize("model", ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite"])
def test_gemini3_generation_budget(model):
    def respond(request):
        config = json.loads(request.content)["generationConfig"]
        assert config["thinkingConfig"] == {"thinkingLevel": "minimal"}
        assert config["maxOutputTokens"] == 8192
        return httpx.Response(200, json={
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5, "thoughtsTokenCount": 2},
            "candidates": [{"content": {"parts": [{"text": '{"facts": []}'}]}}]})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        client = LLMClient(keys={"gemini": "test"}, http=http)
        client.complete_json("generate", "system", "input", GENERATE_SCHEMA, [model], temperature=0.2)
    assert client.calls[0].completion_tokens == 7


def test_benchmark_override_and_first_topic_quota(monkeypatch):
    blocked, active = "openai/gpt-oss-120b", "openai/gpt-oss-20b"
    monkeypatch.setenv("BENCHMARK_MODELS", f" {blocked}, , {active}, {blocked}")
    monkeypatch.setattr(bench, "TOPICS", ["octopus", "Godzilla"])
    attempts = []

    def respond(request):
        body = json.loads(request.content)
        model = body["model"]
        attempts.append(model)
        if model == blocked or attempts.count(active) == 1:
            return httpx.Response(429)
        if "You write" in body["messages"][0]["content"]:
            return groq_reply({"facts": [{"fact": GOOD, "evidence_id": "e1_1"}]})
        return groq_reply({"verdicts": [verdict()]})

    report = bench.benchmark(llm(respond), grounder())
    assert [r["model"] for r in report["results"]] == [blocked, active] * 2
    assert attempts.count(blocked) == ATTEMPTS_PER_MODEL
    assert report["skipped"][blocked] == "quota_exhausted"
    assert all(r["status"] == "quota_exhausted" for r in report["results"] if r["model"] == blocked)
    assert set(report["controls"]) == {active}
    assert [c["http_status"] for c in report["calls"]
            if c["model"] == active and c["stage"] == "generate"] == [429, 200, 200]
