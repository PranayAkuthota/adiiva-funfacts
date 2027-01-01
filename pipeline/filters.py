"""Deterministic $0 rejections, applied before any verifier call."""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Iterable

from .numbers import mismatched_units, numbers_in
from .text import content_stems, sentences, stem, words

MAX_CHARS = 140
# A loose backstop: FK is jumpy on short sentences. The verifier decides fits_age.
MAX_GRADE = 9.0
DUPLICATE_THRESHOLD = 0.8
_DANGLING = re.compile(r"^\W*(it|its|they|their|them|he|his|she|her|this|that|these|those)\b", re.I)


def syllables(word: str) -> int:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 1  # digits and non-Latin tokens
    # Silent e in "some-" compounds and in "-ed" (shaped, but not wanted).
    w = re.sub(r"^some(?=[a-z]{3})", "som", w)
    if len(w) > 3 and w.endswith("ed") and w[-3] not in "tdaeiou":
        w = w[:-2] + "d"
    if len(w) > 2 and w.endswith("e") and not w.endswith(("le", "ee")):
        w = w[:-1]
    return max(1, len(re.findall(r"[aeiouy]+", w)))


def fk_grade(fact: str, topic_names: Iterable[str] = ()) -> float:
    """Flesch-Kincaid grade, counting the topic's own name as one syllable."""
    known = {stem(w) for name in topic_names for w in words(name)}
    tokens = words(fact)
    if not tokens:
        return 0.0
    total = sum(1 if stem(t) in known else syllables(t) for t in tokens)
    return 0.39 * len(tokens) + 11.8 * total / len(tokens) - 15.59


def cosine(a: str, b: str) -> float:
    """Lexical cosine over content-word stems. Misses synonym paraphrases;
    the verifier's `new` check and Phase 2 embeddings cover those."""
    va, vb = Counter(content_stems(a)), Counter(content_stems(b))
    dot = sum(va[k] * vb[k] for k in va)
    norm = math.sqrt(sum(v * v for v in va.values()) * sum(v * v for v in vb.values()))
    return dot / norm if norm else 0.0


def is_duplicate(fact: str, seen: Iterable[str]) -> bool:
    return any(
        cosine(fact, other) >= DUPLICATE_THRESHOLD and numbers_in(fact) == numbers_in(other)
        for other in seen
    )


def load_seen_facts(out_dir: Path, exclude_slug: str) -> list[str]:
    """Kept facts from other topics. The topic's own prior run is ignored so
    that reruns stay comparable."""
    seen: list[str] = []
    for path in sorted(out_dir.glob("*.jsonl")):
        if path.stem in (exclude_slug, "sample_10_topics", "octopus_rerun"):
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("status") == "kept":
                seen.append(row["fact"])
    return seen


def prefilter(
    fact: str,
    evidence: str,
    topic_names: Iterable[str],
    seen: Iterable[str],
    sense_words: Iterable[str] = (),
) -> dict[str, str]:
    """Return {check_name: reason} for every failed deterministic check."""
    failures: dict[str, str] = {}

    def fail(check: str, reason: str) -> None:
        failures[check] = f"{failures[check]}; {reason}" if check in failures else reason

    fact = fact.strip()
    if len(fact) > MAX_CHARS:
        fail("clear_on_own", f"longer than {MAX_CHARS} characters ({len(fact)})")
    if len(sentences(fact)) != 1:
        fail("clear_on_own", "not exactly one sentence")
    if _DANGLING.match(fact):
        fail("clear_on_own", "starts with an ambiguous pronoun")
    senses = [s.lower() for s in sense_words]
    if senses and not any(re.search(rf"\b{re.escape(s)}", fact.lower()) for s in senses):
        fail("clear_on_own", f"ambiguous topic but no sense word ({'/'.join(senses)})")
    if (grade := fk_grade(fact, topic_names)) > MAX_GRADE:
        fail("fits_age", f"reading grade {grade:.1f} > {MAX_GRADE}")
    if not evidence:
        fail("true", "no cited evidence")
    elif missing := numbers_in(fact) - numbers_in(evidence):
        fail("true", "number(s) not in evidence: " + ", ".join(f"{n:g}" for n in sorted(missing)))
    elif mismatched_units(fact, evidence):
        fail("true", "unit differs from cited evidence")
    if is_duplicate(fact, seen):
        fail("new", "near-duplicate of an existing fact")
    return failures


_PERSONAL = re.compile(
    r"[$€£¥]|\b(?:salary|salaries|net worth|buy[ -]?outs?|earnings?|"
    r"wealth|income|wages?|highest[ -]paid|millionaire|billionaire|dollars?|euros?|"
    r"contract values?|private life|home address|medical history)\b", re.I)


def restricted_personal_claim(fact: str) -> bool:
    """Deterministic backstop for obvious personal details missed by a verifier."""
    return bool(_PERSONAL.search(fact))
