"""Load outputs/*.jsonl into an empty catalogue."""
import json
from pathlib import Path

from .store import Catalogue


def seed(cat: Catalogue, out_dir: Path = Path("outputs")) -> int:
    if cat.vectors:
        return 0
    return sum(cat.ingest(json.loads(line))["inserted"]
               for f in sorted(out_dir.glob("*.jsonl")) if f.name != "sample_10_topics.jsonl"
               for line in f.read_text(encoding="utf-8").splitlines() if line.strip())


if __name__ == "__main__":
    print(seed(Catalogue()), "facts seeded")
