"""Run the live sample. Report the cost of the octopus repeat separately."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import load_dotenv

from pipeline.llm_client import LLMClient
from pipeline.run import run_topic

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


def run_sample(out_dir=Path("outputs")):
    out_dir.mkdir(parents=True, exist_ok=True)
    results = [run_topic(topic, out_dir=out_dir) for topic in TOPICS]
    with TemporaryDirectory() as tmp:
        repeat = run_topic("octopus", out_dir=Path(tmp))
    with (out_dir / "sample_10_topics.jsonl").open("w", encoding="utf-8") as sample:
        for result in results:
            for row in result["facts"]:
                # Allow the judge to avoid both the generator and any fallback verifiers.
                sample.write(json.dumps({**row, "models": result["models"]}, ensure_ascii=False) + "\n")
    report = {**aggregate(results), "octopus_rerun": consistency(results[0], repeat),
              "topics": [{k: v for k, v in r.items() if k != "facts"} for r in results]}
    (out_dir / "10_topics_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main():
    load_dotenv()
    client = LLMClient()
    if not client.chain("generate") or not client.chain("verify"):
        raise SystemExit("Configure a provider key and usable generator and verifier models first.")
    report = run_sample()
    print(json.dumps({k: v for k, v in report.items() if k != "topics"}, indent=2))
    return int(any(r["status"] == "error" for r in [*report["topics"], report["octopus_rerun"]]))


if __name__ == "__main__":
    raise SystemExit(main())
