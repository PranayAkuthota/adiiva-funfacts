"""Reconcile the per-topic seed files with a new or partially populated catalogue."""
import json
from pathlib import Path

from pipeline.filters import restricted_personal_claim

from .store import Catalogue


def quarantine_entries(path: Path) -> set[str]:
    """Preserve source entries for evaluation. The store normalizes them during reconciliation."""
    if path.exists():
        entries = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(entries, list) or not all(isinstance(x, str) for x in entries):
            raise ValueError("Quarantine must be a list of texts or hashes")
        return set(entries)
    # Older automated evaluations predate the standalone quarantine manifest.
    report = path.with_name("eval_report.json")
    if report.exists():
        audit = json.loads(report.read_text(encoding="utf-8"))
        return {r["fact"] for r in audit["false_positives"]}
    return set()


def seed(cat: Catalogue, out_dir: Path = Path("outputs"),
         quarantine_path: Path | None = None) -> int:
    blocked = quarantine_entries(quarantine_path or out_dir.parent / "eval/quarantine.json")
    all_rows = []
    for path in sorted(out_dir.glob("*.jsonl")):
        if path.stem in {"sample_10_topics", "octopus_rerun"}:
            continue
        summary_file = path.with_suffix(".summary.json")
        summary = json.loads(summary_file.read_text(encoding="utf-8")) if summary_file.exists() else {}
        senses = {s["title"]: s for s in summary.get("senses", [])}
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            if row["status"] != "kept":
                continue
            # Legacy seed rows have flags and routing information only in the summary.
            row.setdefault("living_person", senses.get(row.get("sense"), {}).get("living_person", False))
            for key in ("generator", "verifier", "independent_verifier"):
                row.setdefault(key, summary.get("models", {}).get(key))
            if row["living_person"] and restricted_personal_claim(row["fact"]):
                blocked.add(row["fact"])
            all_rows.append(row)

    return cat.reconcile_seeds(all_rows, blocked)


if __name__ == "__main__":
    print(seed(Catalogue()), "facts seeded")
