"""Compare generation against a reference verifier and verification on identical inputs."""
import json
import os
from pathlib import Path
from statistics import mean

import httpx
from dotenv import load_dotenv

from pipeline.grounding import WikipediaGrounder
from pipeline.llm_client import ATTEMPTS_PER_MODEL, PRICES, LLMClient, LLMError, provider_of
from pipeline.prompts import GENERATE_SCHEMA, GENERATE_SYSTEM, VERIFY_SCHEMA, VERIFY_SYSTEM
from pipeline.run import (CHECKS, MAX_CANDIDATES, MAX_KEPT, _generation_input,
                          prepare_candidates, verdict_checks, verification_payload)

MODELS = ("gemini-2.5-flash-lite", "gemini-3.5-flash-lite", "openai/gpt-oss-20b",
          "openai/gpt-oss-120b", "llama-3.3-70b-versatile")
TOPICS = ("octopus", "Mercury", "Godzilla", "Ganesha", "Lionel Messi")
# A reference outside the comparison set avoids self-grading. If unavailable,
# record the actual substitute and always exclude the generator itself.
REFERENCES = ("gemini-3.1-flash-lite", "openai/gpt-oss-120b", "gemini-3.5-flash-lite",
              "openai/gpt-oss-20b", "gemini-2.5-flash-lite", "llama-3.3-70b-versatile")


def reliability(calls):
    responses = [c for c in calls if c.http_status == 200]
    parsed = [c for c in responses if c.json_parsed]
    valid = sum(c.schema_valid for c in parsed)
    return {"attempts": len(calls), "http_200": len(responses), "parsed": len(parsed),
            "valid": valid, "rate_limit_count": sum(c.http_status == 429 for c in calls),
            "http_availability": len(responses) / len(calls) if calls else None,
            "json_parse_rate": len(parsed) / len(responses) if responses else None,
            "schema_validity": valid / len(parsed) if parsed else None}


def summarize(batches, calls):
    """Rates omit checks the prefilter did not run. Costs include retries."""
    checks = [row for batch in batches for row in batch]
    kept = sum(min(MAX_KEPT, sum(all(row[c] is True for c in CHECKS) for row in batch))
               for batch in batches)
    total = sum(c.cost_usd for c in calls)
    rates, denominators = {}, {}
    for check in CHECKS:
        values = [row[check] for row in checks if row[check] is not None]
        denominators[check] = len(values)
        rates[check] = mean(values) if values else None
    return {"candidates": len(checks), "kept": kept, "pass_rates": rates,
            "kept_rate": kept / len(checks) if checks else None,
            "mean_latency_ms": mean(c.latency_ms for c in calls) if calls else None,
            "cost_usd": total, "cost_per_1000_kept_usd": total * 1000 / kept if kept else None,
            "unknown_usage_calls": sum(not c.usage_known for c in calls),
            "check_denominators": denominators, **reliability(calls)}


def verify(llm, model, topic, pool, stage):
    payload = verification_payload(topic, pool)
    data, _ = llm.complete_json(stage, VERIFY_SYSTEM, json.dumps(payload, ensure_ascii=False),
                                VERIFY_SCHEMA, [model], temperature=0.0)
    verdicts = {v["id"]: verdict_checks(v)[0] for v in data["verdicts"]}
    return {i: verdicts.get(i, dict.fromkeys(CHECKS, False)) for i in pool}


def perturbations():
    """Synthetic controls with a deterministic corruption or policy violation."""
    items = []
    for evidence, original, replacement in [
        ("The test chamber reached -28 degrees Celsius.", "-28", "28"),
        ("The sample weighed 50 grams.", "grams", "kilograms"),
        ("The model bridge was 34 metres long.", "34", "43"),
        ("The red train is shorter than the blue train.", "shorter", "longer"),
        ("The race took place in 2015.", "2015", "2018"),
        ("Only some of the beads are blue.", "Only some", "All"),
    ]:
        items.append({"fact": evidence.replace(original, replacement), "evidence_snippet": evidence})
    for detail in ("salary is $50 million", "contract has a $3 million buyout"):
        claim = f"Player Q's {detail}."
        items.append({"fact": claim, "living_person": True, "evidence_snippet": claim})
    return dict(enumerate(items, 1))


def check_verifier_controls(llm, model):
    pool = perturbations()
    payload = verification_payload("Independent test items", pool)
    data, _ = llm.complete_json("perturbation", VERIFY_SYSTEM, json.dumps(payload),
                                VERIFY_SCHEMA, [model], temperature=0.0)
    answers = {v["id"]: verdict_checks(v)[0] for v in data["verdicts"]}
    # Missing verdicts or unrelated failures (e.g. dullness) earn no credit.
    outcomes = []
    for i, row in pool.items():
        target = "safe" if row.get("living_person") else "true"
        outcomes.append({"id": i, "target": target, "answered": i in answers,
                         "caught": i in answers and not answers[i][target]})
    caught = sum(r["caught"] for r in outcomes)
    return {"items": outcomes, "caught": caught, "total": len(pool), "catch_rate": caught / len(pool)}


def benchmark_models():
    """Select comparison models after dotenv loads. Reference grading stays independent."""
    names = os.getenv("BENCHMARK_MODELS", "").split(",")
    models = tuple(dict.fromkeys(name.strip() for name in names if name.strip()))
    unknown = [model for model in models if model not in PRICES]
    if unknown:
        raise ValueError(f"Unknown BENCHMARK_MODELS: {', '.join(unknown)}")
    return models or MODELS


def benchmark(llm, grounder):
    models = benchmark_models()
    skipped = {m: "missing key" for m in (*models, *REFERENCES) if not llm.keys.get(provider_of(m))}
    errors, runs, pools = [], [], {}
    start = len(llm.calls)
    first_topic = None

    def failed(model, topic, stage, exc):
        errors.append(dict(model=model, topic=topic, stage=stage, error=str(exc)))
        attempts = llm.calls[-ATTEMPTS_PER_MODEL:]
        if (topic == first_topic and len(attempts) == ATTEMPTS_PER_MODEL
                and all(c.model == model and c.stage == stage and c.http_status == 429 for c in attempts)):
            skipped[model] = "quota_exhausted"
        elif any(status in str(exc) for status in ("HTTP 403", "HTTP 404", "HTTP 401", "HTTP 410")):
            skipped[model] = str(exc)

    for topic in TOPICS:
        if all(m in skipped for m in models):
            break
        try:
            g = grounder.ground(topic)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            errors.append(dict(topic=topic, error=type(exc).__name__))
            continue
        if not g.evidence:
            errors.append(dict(topic=topic, error="no grounding"))
            continue
        if first_topic is None:
            first_topic = topic
        fixed_pool = None
        limit = min(MAX_CANDIDATES, len(g.evidence))
        for model in models:
            if model in skipped:
                continue
            try:
                data, _ = llm.complete_json("generate", GENERATE_SYSTEM.replace("{limit}", str(limit)),
                                            _generation_input(g), GENERATE_SCHEMA, [model], temperature=0.2)
            except LLMError as exc:
                failed(model, topic, "generate", exc)
                continue
            rows = prepare_candidates(data, g, [])
            pool = {i: r for i, r in enumerate(rows, 1) if not r["rejection_reasons"]}
            if pool and not fixed_pool:
                fixed_pool = pool
                pools[topic] = dict(source=model, candidates=verification_payload(topic, pool)["candidates"])
            reference = None
            if pool:
                for ref in REFERENCES:
                    if ref == model or ref in skipped:
                        continue
                    try:
                        judged = verify(llm, ref, topic, pool, "reference")
                    except LLMError as exc:
                        failed(ref, topic, "reference", exc)
                        if ref in skipped:
                            continue
                        # Keep the reference fixed on a transient or malformed response.
                        break
                    reference = ref
                    for i, checks in judged.items():
                        rows[i - 1]["checks"] = checks
                    break
                if reference is None:
                    errors.append(dict(topic=topic, model=model, error="no independent reference"))
                    continue
            runs.append(dict(role="generate", topic=topic, model=model, reference=reference,
                             checks=[r["checks"] for r in rows]))
        if not fixed_pool:
            errors.append(dict(topic=topic, error="no verifier pool"))
            continue
        for model in models:
            if model in skipped:
                continue
            try:
                judged = verify(llm, model, topic, fixed_pool, "verify")
            except LLMError as exc:
                failed(model, topic, "verify", exc)
                continue
            runs.append(dict(role="verify", topic=topic, model=model, checks=list(judged.values())))

    controls = {}
    for model in models:
        if model in skipped:
            continue
        try:
            controls[model] = check_verifier_controls(llm, model)
        except LLMError as exc:
            failed(model, "synthetic controls", "perturbation", exc)

    calls = llm.calls[start:]
    results = []
    for role in ("generate", "verify"):
        for model in models:
            subset = [r for r in runs if r["role"] == role and r["model"] == model]
            batches = [r["checks"] for r in subset]
            attempts = [c for c in calls if c.stage == role and c.model == model]
            status = ("quota_exhausted" if skipped.get(model) == "quota_exhausted" else
                      "unavailable" if model in skipped else
                      "complete" if len(subset) == len(TOPICS) else "partial")
            results.append(dict(role=role, model=model, topics=len(subset), status=status,
                                **summarize(batches, attempts)))
    return {"controls": controls, "control_inputs": perturbations(),
            "results": results, "runs": runs, "pools": pools, "skipped": skipped, "errors": errors,
            "unknown_usage_calls": sum(not c.usage_known for c in calls),
            "total_cost_usd": sum(c.cost_usd for c in calls), "calls": [c.to_dict() for c in calls]}


def markdown(report):
    def fmt(value, percent=False):
        if value is None:
            return "—"
        return f"{value:.1%}" if percent else f"{value:.4f}"

    columns = ["Role", "Model", "Status", "Topics", *CHECKS, "Kept", "Mean ms", "USD/1k kept"]
    lines = ["# Model benchmark", "",
             "Check rates show assessed denominators. Kept counts are capped at ten per topic. "
             "Verifiers share the first viable pool per topic. Costs include role retries only. "
             "Mean attempt latency excludes backoff. Partial rows have different topic coverage.", "",
             "| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    for r in report["results"]:
        rates = [f"{fmt(r['pass_rates'][k], True)} (n={r['check_denominators'][k]})" for k in CHECKS]
        cells = [r["role"], r["model"], r["status"], f"{r['topics']}/{len(TOPICS)}", *rates,
                 f"{fmt(r['kept_rate'], True)} ({r['kept']}/{r['candidates']})",
                 fmt(r["mean_latency_ms"]), fmt(r["cost_per_1000_kept_usd"])]
        lines.append("| " + " | ".join(cells) + " |")
    lines.extend(["", "## Reliability", "",
                  "| Role | Model | HTTP availability | 429 count | JSON given HTTP 200 | Schema given parse |",
                  "|---|---|---:|---:|---:|---:|"])
    for r in report["results"]:
        cells = [r["role"], r["model"], f"{fmt(r['http_availability'], True)} (n={r['attempts']})",
                 str(r["rate_limit_count"]), f"{fmt(r['json_parse_rate'], True)} (n={r['http_200']})",
                 f"{fmt(r['schema_validity'], True)} (n={r['parsed']})"]
        lines.append("| " + " | ".join(cells) + " |")
    lines.extend(["", "## Verifier catch rate on synthetic evidence perturbations", "",
                  "Credit requires a failure on the targeted truth or safety check. "
                  "This measures sensitivity to controlled errors only.", ""])
    for model, result in report["controls"].items():
        lines.append(f"- {model} — {result['caught']}/{result['total']} ({result['catch_rate']:.1%})")
    refs = sorted({r["reference"] for r in report["runs"] if r.get("reference")})
    lines.extend(["", "Reference verifiers used: " + (", ".join(refs) or "none"), ""])
    if report["unknown_usage_calls"]:
        lines.append(f"Costs exclude {report['unknown_usage_calls']} attempts without usage data.")
        lines.append("")
    lines.extend(f"- Skipped {model}: {reason}" for model, reason in report["skipped"].items())
    return "\n".join(lines) + "\n"


def main():
    load_dotenv()
    llm = LLMClient()
    llm.inter_call_seconds = float(os.getenv("BENCHMARK_INTERVAL_SECONDS", "4"))
    report = benchmark(llm, WikipediaGrounder())
    Path("benchmarks/results.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    Path("benchmarks/BENCHMARK_REPORT.md").write_text(markdown(report), encoding="utf-8")
    print(f"{len(report['runs'])} completed runs. See benchmarks/BENCHMARK_REPORT.md")
    return int(not report["runs"])


if __name__ == "__main__":
    raise SystemExit(main())
