"""Run the live sample. Report the cost of the octopus repeat separately."""
import json
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import load_dotenv

from pipeline.llm_client import LLMClient
from pipeline.run import atomic_write, run_topic

TOPICS = ["octopus", "volcanoes", "the moon", "Mercury", "Godzilla", "Lionel Messi",
          "Tokyo", "wombat", "Ganesha", "Plumstead Marshes"]
STAGES = ("generate", "verify", "verify_fallback")


def aggregate(results):
    kept = sum(r["kept"] for r in results)
    costs = {stage: sum(c["cost_usd"] for r in results for c in r["calls"] if c["stage"] == stage)
             for stage in STAGES}
    total = sum(r["total_cost_usd"] for r in results)
    unknown = sum(r["unknown_usage_calls"] for r in results)
    per_1k = total * 1000 / kept if kept else None
    return {
        "rank_excluded": sum(r.get("rank_excluded", 0) for r in results),
        "kept": kept, "rejected": sum(r["rejected"] for r in results),
        "total_cost_usd": total, "unknown_usage_calls": unknown,
        "cost_by_stage_usd": costs, "cost_per_1000_kept_usd": per_1k,
        "cost_per_1000_kept_by_stage_usd": {
            stage: cost * 1000 / kept if kept else None for stage, cost in costs.items()},
        "under_cost_ceiling": per_1k < 0.50 if kept and not unknown else None,
    }


def consistency(first, repeat):
    def facts(result):
        return {r["fact"].casefold().strip() for r in result["facts"] if r["status"] == "kept"}

    a, b = facts(first), facts(repeat)
    return {"first_kept": first["kept"], "rerun_kept": repeat["kept"],
            "kept_delta": repeat["kept"] - first["kept"], "overlap_count": len(a & b),
            "jaccard": len(a & b) / len(a | b) if a or b else None,
            "status": repeat["status"], "reason": repeat["reason"],
            "extra_cost_usd": repeat["total_cost_usd"],
            "unknown_usage_calls": repeat["unknown_usage_calls"]}


def run_sample(out_dir=Path("outputs"), *, independent_only=True, interval=4.0):
    results = []
    # Start both octopus runs with the same empty history. Never read stale samples.
    with TemporaryDirectory() as tmp:
        stage = Path(tmp)
        for topic in TOPICS:
            if results:
                time.sleep(interval)
            results.append(run_topic(topic, out_dir=stage, independent_only=independent_only))
        time.sleep(interval)
        (stage / "repeat").mkdir()
        repeat = run_topic("octopus", out_dir=stage / "repeat", independent_only=independent_only)
        for path in stage.glob("*.json*"):
            atomic_write(out_dir / path.name, path.read_text(encoding="utf-8"))
        atomic_write(out_dir / "octopus_rerun.jsonl",
                     (stage / "repeat/octopus.jsonl").read_text(encoding="utf-8"))

    sample = "".join(json.dumps({**row, "models": result["models"]}, ensure_ascii=False) + "\n"
                     for result in results for row in result["facts"])
    atomic_write(out_dir / "sample_10_topics.jsonl", sample)
    report = {**aggregate(results), "octopus_rerun": consistency(results[0], repeat),
              "independent_only": independent_only, "inter_topic_seconds": interval,
              "topics": [{k: v for k, v in r.items() if k != "facts"} for r in results]}
    atomic_write(out_dir / "10_topics_report.json", json.dumps(report, indent=2) + "\n")
    return report


def main():
    load_dotenv()
    client = LLMClient()
    if not client.chain("generate") or not client.chain("verify"):
        raise SystemExit("Configure a provider key and usable generator and verifier models first.")
    if not any(g != v for g in client.chain("generate") for v in client.chain("verify")):
        raise SystemExit("Configure distinct generator and verifier models for this sample.")
    report = run_sample(interval=max(0, float(os.getenv("INTER_TOPIC_SECONDS", "4"))))
    print(json.dumps({k: v for k, v in report.items() if k != "topics"}, indent=2))
    return int(any(r["status"] == "error" for r in [*report["topics"], report["octopus_rerun"]]))


if __name__ == "__main__":
    raise SystemExit(main())
