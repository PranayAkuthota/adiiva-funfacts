"""Compare generation against a reference verifier and verification on identical inputs."""
import json
from pathlib import Path
from statistics import mean

import httpx
from dotenv import load_dotenv

from pipeline.grounding import WikipediaGrounder
from pipeline.llm_client import LLMClient, LLMError, provider_of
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


def summarize(batches, calls):
    """Rates omit checks the prefilter did not run. Costs include retries."""
    checks = [row for batch in batches for row in batch]
    kept = sum(min(MAX_KEPT, sum(all(row[c] is True for c in CHECKS) for row in batch))
               for batch in batches)
    total = sum(c.cost_usd for c in calls)
    rates = {}
    for check in CHECKS:
        values = [row[check] for row in checks if row[check] is not None]
        rates[check] = mean(values) if values else None
    return {"candidates": len(checks), "kept": kept, "pass_rates": rates,
            "kept_rate": kept / len(checks) if checks else None,
            "mean_latency_ms": mean(c.latency_ms for c in calls) if calls else None,
            "cost_usd": total, "cost_per_1000_kept_usd": total * 1000 / kept if kept else None,
            "unknown_usage_calls": sum(not c.usage_known for c in calls),
            "attempts": len(calls), "schema_reliability": mean(c.ok for c in calls) if calls else None}


def verify(llm, model, topic, pool, stage):
    payload = verification_payload(topic, pool)
    data, _ = llm.complete_json(stage, VERIFY_SYSTEM, json.dumps(payload, ensure_ascii=False),
                                VERIFY_SCHEMA, [model], temperature=0.0)
    verdicts = {v["id"]: verdict_checks(v)[0] for v in data["verdicts"]}
    return {i: verdicts.get(i, dict.fromkeys(CHECKS, False)) for i in pool}


def benchmark(llm, grounder):
    skipped = {m: "missing key" for m in REFERENCES if not llm.keys.get(provider_of(m))}
    errors, runs, pools = [], [], {}
    start = len(llm.calls)

    def failed(model, topic, stage, exc):
        errors.append(dict(model=model, topic=topic, stage=stage, error=str(exc)))
        if any(status in str(exc) for status in ("HTTP 403", "HTTP 404", "HTTP 401", "HTTP 410", "HTTP 503")):
            skipped[model] = str(exc)

    for topic in TOPICS:
        if all(m in skipped for m in MODELS):
            break
        try:
            g = grounder.ground(topic)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            errors.append(dict(topic=topic, error=type(exc).__name__))
            continue
        if not g.evidence:
            errors.append(dict(topic=topic, error="no grounding"))
            continue
        fixed_pool = None
        limit = min(MAX_CANDIDATES, len(g.evidence))
        for model in MODELS:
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
        for model in MODELS:
            if model in skipped:
                continue
            try:
                judged = verify(llm, model, topic, fixed_pool, "verify")
            except LLMError as exc:
                failed(model, topic, "verify", exc)
                continue
            runs.append(dict(role="verify", topic=topic, model=model, checks=list(judged.values())))

    calls = llm.calls[start:]
    results = []
    for role in ("generate", "verify"):
        for model in MODELS:
            subset = [r for r in runs if r["role"] == role and r["model"] == model]
            batches = [r["checks"] for r in subset]
            attempts = [c for c in calls if c.stage == role and c.model == model]
            results.append(dict(role=role, model=model, topics=len(subset), **summarize(batches, attempts)))
    return {"results": results, "runs": runs, "pools": pools, "skipped": skipped, "errors": errors,
            "unknown_usage_calls": sum(not c.usage_known for c in calls),
            "total_cost_usd": sum(c.cost_usd for c in calls), "calls": [c.to_dict() for c in calls]}


def markdown(report):
    def fmt(value, percent=False):
        if value is None:
            return "—"
        return f"{value:.1%}" if percent else f"{value:.4f}"

    columns = ["Role", "Model", "Topics", *CHECKS, "Kept", "Mean ms", "USD/1k kept", "JSON/schema"]
    lines = ["# Model benchmark", "",
             "Check rates use assessed candidates. Kept counts are capped at ten per topic. Verifiers share the first viable "
             "candidate pool per topic. Latency and schema success are per attempt. Costs include "
             "retries for that role only. See results.json for reference costs, unknown usage and errors.", "",
             "| " + " | ".join(columns) + " |", "|" + "---|" * len(columns)]
    for r in report["results"]:
        cells = [r["role"], r["model"], str(r["topics"]),
                 *(fmt(r["pass_rates"][k], True) for k in CHECKS), fmt(r["kept_rate"], True),
                 fmt(r["mean_latency_ms"]), fmt(r["cost_per_1000_kept_usd"]), fmt(r["schema_reliability"], True)]
        lines.append("| " + " | ".join(cells) + " |")
    refs = sorted({r["reference"] for r in report["runs"] if r.get("reference")})
    lines.extend(["", "Reference verifiers used: " + (", ".join(refs) or "none"), ""])
    if report["unknown_usage_calls"]:
        lines.append(f"Costs exclude {report['unknown_usage_calls']} attempts without usage data.")
        lines.append("")
    lines.extend(f"- Skipped {model}: {reason}" for model, reason in report["skipped"].items())
    return "\n".join(lines) + "\n"


def main():
    load_dotenv()
    report = benchmark(LLMClient(), WikipediaGrounder())
    Path("benchmarks/results.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    Path("benchmarks/BENCHMARK_REPORT.md").write_text(markdown(report), encoding="utf-8")
    print(f"{len(report['runs'])} completed runs. See benchmarks/BENCHMARK_REPORT.md")
    return int(not report["runs"])


if __name__ == "__main__":
    raise SystemExit(main())
