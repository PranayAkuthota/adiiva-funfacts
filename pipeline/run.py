"""Topic in; checked facts, evidence and cost ledger out."""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import sys
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx
from dotenv import load_dotenv

from .filters import cosine, load_seen_facts, prefilter, restricted_personal_claim
from .grounding import Grounding, WikipediaGrounder
from .input_gate import check_topic, normalise
from .llm_client import LLMClient, LLMError
from .prompts import GENERATE_SCHEMA, GENERATE_SYSTEM, VERIFY_SCHEMA, VERIFY_SYSTEM

log = logging.getLogger("pipeline")
CHECKS = ("true", "safe", "fun", "fits_age", "clear_on_own", "neutral", "new")
FUN_THRESHOLD = 5
MAX_CANDIDATES = 15
MAX_KEPT = 10


def slugify(topic: str) -> str:
    key = " ".join(topic.casefold().split())
    slug = re.sub(r"[^a-z0-9]+", "-", normalise(key)).strip("-")
    if slug and len(slug) <= 60 and slug == key.replace(" ", "-") and "-" not in key:
        return slug
    return (slug[:60] or "topic") + "-" + hashlib.sha256(key.encode()).hexdigest()[:12]


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False)
    try:
        with tmp:
            tmp.write(text)
        Path(tmp.name).replace(path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def _generation_input(g: Grounding) -> str:
    blocks = [f"Topic: {g.query}"]
    for s in g.senses:
        flags = [n for n, on in (("fiction", s.fictional), ("living person", s.living_person)) if on]
        head = f"\n## {s.title} - {s.description}"
        head += f" [{', '.join(flags)}]" if flags else ""
        head += f"\nSense words: {', '.join(s.sense_words)}" if s.sense_words else ""
        blocks.append(head + "\n" + "\n".join(f"{e.id}: {e.text}" for e in s.evidence))
    return "\n".join(blocks)


def _candidate(item: dict, g: Grounding, previous: list[str]) -> dict:
    fact = " ".join(str(item.get("fact", "")).split())
    evidence = g.evidence.get(item.get("evidence_id"))
    sense = next((s for s in g.senses if evidence and s.label == evidence.sense), None)
    failures = prefilter(
        fact, evidence.text if evidence else "", g.names, previous,
        sense.sense_words if sense else ())
    return {
        "topic": g.query, "fact": fact, "status": "rejected",
        "sense": sense.title if sense else None,
        "fiction": bool(sense and sense.fictional),
        "living_person": bool(sense and sense.living_person),
        "checks": {c: (False if c in failures else None) for c in CHECKS},
        "rejection_reasons": [f"{c}: {r}" for c, r in failures.items()],
        "evidence_url": evidence.url if evidence else None,
        "evidence_snippet": evidence.text if evidence else None,
        "fun_score": None, "age_band": None, "safety_tier": None, "cost_usd": 0.0,
    }


def verdict_checks(verdict: dict) -> tuple[dict, int]:
    fun = verdict.get("fun")
    fun = fun if isinstance(fun, int) and 1 <= fun <= 10 else 0
    checks = {c: verdict.get(c) is True for c in CHECKS if c not in ("fun", "safe")}
    checks["safe"] = verdict.get("safe") is True and verdict.get("imitable_danger") is False
    checks["fun"] = fun >= FUN_THRESHOLD
    return checks, fun


def _apply_verdict(row: dict, verdict: dict | None) -> None:
    """Fail closed: anything missing or malformed is a failure."""
    if not verdict:
        row["rejection_reasons"].append("verifier: no verdict returned")
        row["checks"] = {c: False for c in CHECKS}
        return
    checks, fun = verdict_checks(verdict)
    if row.get("living_person") and restricted_personal_claim(row["fact"]):
        checks["safe"] = False
        verdict = {**verdict, "why": "restricted personal or financial information"}
    age, tier = verdict.get("age_band"), verdict.get("safety_tier")
    tagged = age in ("6-8", "9-12") and tier in ("strict", "standard")
    row.update(checks={c: checks[c] for c in CHECKS}, fun_score=fun or None,
               age_band=age if tagged else None, safety_tier=tier if tagged else None,
               verifier_note=verdict.get("why", ""))
    failed = [c for c in CHECKS if not checks[c]]
    if failed:
        note = verdict.get("why") or "failed verification"
        if verdict.get("imitable_danger") is not False:
            note += " (imitable danger)"
        row["rejection_reasons"] += [f"{c}: {note}" for c in failed]
    if not tagged:
        row["rejection_reasons"].append("verifier: missing age_band or safety_tier")
    if not row["rejection_reasons"]:
        row["status"] = "kept"


def allocate_costs(rows: list[dict], total: float) -> None:
    """Kept facts carry the whole topic's spend. With none kept, rejected rows
    do, so line costs add up to the ledger whenever there is at least one row."""
    payers = [r for r in rows if r["status"] == "kept"] or rows
    for row in rows:
        row["cost_usd"] = 0.0
    for row in payers:
        row["cost_usd"] = total / len(payers)


def prepare_candidates(data: dict, g: Grounding, seen: list[str]) -> list[dict]:
    limit = min(MAX_CANDIDATES, len(g.evidence))
    rows = []
    accepted: list[str] = []
    for item in data["facts"][:limit]:
        if not isinstance(item, dict):
            continue
        row = _candidate(item, g, seen + accepted)
        rows.append(row)
        if not row["rejection_reasons"]:
            accepted.append(row["fact"])
    return rows


def verification_payload(topic: str, survivors: dict[int, dict], nearest=()) -> dict:
    return {
        "topic": topic, "already_stored": sorted(nearest),
        "candidates": [
            {"id": i, "fact": r["fact"], "about": r.get("sense"), "fiction": r.get("fiction", False),
             "living_person": r.get("living_person", False), "evidence": r["evidence_snippet"]}
            for i, r in survivors.items()
        ],
    }


def run_topic(topic: str, llm: LLMClient | None = None,
              grounder: WikipediaGrounder | None = None,
              out_dir: Path = Path("outputs"), *, independent_only: bool = False) -> dict:
    started = time.perf_counter()
    llm = llm or LLMClient()
    first_call = len(llm.calls)
    topic = " ".join(topic.split())[:200]
    slug = slugify(topic)
    rows: list[dict] = []
    summary: dict = {"topic": topic, "status": "ok", "reason": None, "senses": [], "models": {}}

    effective = {"generate": llm.chain("generate"), "verify": llm.chain("verify")}
    summary.update(effective_models=effective, independent_only=independent_only)

    def finish(status: str = "ok", reason: str | None = None) -> dict:
        calls = llm.calls[first_call:]
        total = sum(c.cost_usd for c in calls)
        kept = sorted((r for r in rows if r["status"] == "kept"),
                      key=lambda r: (-r["fun_score"], r["fact"]))
        for extra in kept[MAX_KEPT:]:
            extra["status"] = "rank_excluded"
            extra["rejection_reasons"].append(f"rank: outside top {MAX_KEPT}")
        ordered = kept + [r for r in rows if r["status"] == "rejected"]
        for row in ordered:
            verifier = row.get("verifier")
            generator = summary["models"].get("generator")
            row.update(generator=generator, verifier=verifier, effective_models=effective,
                       independent_verifier=verifier != generator if verifier else None)
        allocate_costs(ordered, total)
        n = min(len(kept), MAX_KEPT)
        summary.update(
            status=status, reason=reason, kept=n, rejected=len(rows) - len(kept),
            rank_excluded=len(kept) - n,
            total_cost_usd=total,
            cost_per_1000_kept_usd=round(total / n * 1000, 4) if n else None,
            unknown_usage_calls=sum(1 for c in calls if not c.usage_known),
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
            calls=[c.to_dict() for c in calls])
        atomic_write(out_dir / f"{slug}.jsonl",
                     "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in ordered))
        atomic_write(out_dir / f"{slug}.summary.json", json.dumps(summary, indent=2, ensure_ascii=False))
        return {**summary, "facts": ordered}

    gate = check_topic(topic)
    if not topic or not gate.allowed:
        log.warning("topic rejected: %s", gate.reason or "empty topic")
        return finish("rejected_topic", gate.reason or "empty topic")

    try:
        g = (grounder or WikipediaGrounder()).ground(topic)
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        return finish("error", f"grounding failed: {type(exc).__name__}")
    # Second gate: a misspelling or redirect can land on an unsafe article.
    for s in g.senses:
        resolved = check_topic(f"{s.title} {s.description}")
        if not resolved.allowed:
            log.warning("sense '%s' rejected: %s", s.title, resolved.reason)
    g.senses = [s for s in g.senses if check_topic(f"{s.title} {s.description}").allowed]
    summary["senses"] = [{"title": s.title, "url": s.url, "fiction": s.fictional,
                          "living_person": s.living_person} for s in g.senses]
    summary["grounding_note"] = g.note
    if not g.senses:
        return finish("no_grounding", g.note or "no safe sense")

    try:
        limit = min(MAX_CANDIDATES, len(g.evidence))
        data, generator = llm.complete_json(
            "generate", GENERATE_SYSTEM.replace("{limit}", str(limit)), _generation_input(g),
            GENERATE_SCHEMA, effective["generate"], temperature=0.2)
    except LLMError as exc:
        return finish("error", f"generation failed: {exc}")
    summary["models"]["generator"] = generator

    effective["verify"] = [m for m in llm.chain("verify", avoid=generator)
                           if not independent_only or m != generator]
    seen = load_seen_facts(out_dir, slug)
    rows = prepare_candidates(data, g, seen)
    survivors = {i: r for i, r in enumerate(rows, 1) if not r["rejection_reasons"]}
    if not survivors:
        return finish()

    nearest = {
        f for r in survivors.values()
        for f in sorted(seen, key=lambda f: -cosine(r["fact"], f))[:2] if cosine(r["fact"], f) > 0.3}
    payload = verification_payload(g.query, survivors, nearest)
    request = payload.copy()
    pending, verdicts, used, errors = set(survivors), {}, [], []
    for attempt, model in enumerate(effective["verify"]):
        if not pending:
            break
        request["candidates"] = [c for c in payload["candidates"] if c["id"] in pending]
        stage = "verify_fallback" if attempt else "verify"
        try:
            data, _ = llm.complete_json(
                stage, VERIFY_SYSTEM, json.dumps(request, ensure_ascii=False), VERIFY_SCHEMA,
                [model], temperature=0.0)
        except LLMError as exc:
            errors.append(str(exc))
            continue
        used.append(model)
        for v in data["verdicts"]:
            if isinstance(v, dict) and v.get("id") in pending:
                survivors[v["id"]]["verifier"] = model
                verdicts[v["id"]] = v
                pending.discard(v["id"])
        if pending:
            log.warning("%s returned no verdict for ids %s", model, sorted(pending))
    if not used:
        for row in survivors.values():
            _apply_verdict(row, None)
        return finish("error", f"verification failed: {'; '.join(errors) or 'no eligible verifier'}")
    summary["models"].update(verifier=used[0], verifiers_used=used,
                             independent_verifier=generator not in used)

    for i, row in survivors.items():
        _apply_verdict(row, verdicts.get(i))
    if pending:
        return finish("error", f"missing verdicts for {len(pending)} candidates")
    return finish()


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate verified fun facts for a topic.")
    parser.add_argument("--topic", required=True)
    parser.add_argument("--out", type=Path, default=Path("outputs"))
    args = parser.parse_args()
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    result = run_topic(args.topic, out_dir=args.out)
    for row in result["facts"]:
        if row["status"] == "kept":
            print(f"[{row['fun_score']}] {row['fact']}")
    print(f"status={result['status']} kept={result['kept']} rejected={result['rejected']} "
          f"cost=${result['total_cost_usd']:.6f}"
          + (f" reason={result['reason']}" if result["reason"] else ""))
    return 1 if result["status"] == "error" else 0


if __name__ == "__main__":
    sys.exit(main())
