"""SQLite system of record with an in-memory serving cache. Run ONE process per database."""
from __future__ import annotations

import hashlib, hmac, json, math, os, re, sqlite3, threading
from collections import Counter
from datetime import datetime, timezone

from rapidfuzz import fuzz, process

from pipeline.numbers import numbers_in
from pipeline.text import content_stems, stem

ALIASES = {"cow": "cattle", "space rock": "meteor", "shooting star": "meteor", "bunny": "rabbit",
           "puppy": "dog", "doggy": "dog", "kitty": "cat", "kitten": "cat", "dino": "dinosaur",
           "plane": "airplane", "aeroplane": "airplane", "hippo": "hippopotamus",
           "rhino": "rhinoceros", "croc": "crocodile"}
SYNONYMS = {"large": "big", "huge": "big", "tiny": "small", "little": "small", "color": "colour",
            "possess": "have", "has": "have", "one": "1", "two": "2", "three": "3", "four": "4",
            "five": "5", "change": "shift", "swap": "shift"}
DUPLICATE_AT = 0.75
SCHEMA = """
CREATE TABLE IF NOT EXISTS facts(id TEXT PRIMARY KEY, data TEXT, status TEXT DEFAULT 'live',
  pulled_reason TEXT, pulled_at TEXT);
CREATE TABLE IF NOT EXISTS seen(reader TEXT, fact_id TEXT, PRIMARY KEY(reader, fact_id));
CREATE TABLE IF NOT EXISTS takedowns(fact_id TEXT, reason TEXT, at TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(fact, topic, id UNINDEXED, tokenize='porter');
"""


def _clean(text: str) -> str:
    text = re.sub(r"\(.*?\)", " ", text.lower())
    return " ".join(re.findall(r"[a-z0-9]+", text))


def fact_id(text: str) -> str:
    return hashlib.sha256(_clean(text).encode()).hexdigest()[:16]


def _quarantine_key(entry: str) -> str:
    entry = entry.strip()
    if re.fullmatch(r"[0-9a-fA-F]{16}|[0-9a-fA-F]{64}", entry):
        return entry.lower()
    return fact_id(entry)


def forms(text: str) -> set[str]:
    """Every plausible singular/plural/alias spelling of a topic."""
    t = _clean(text)
    out = {t, " ".join(stem(w) for w in t.split()), t.removesuffix("s")}
    out |= {ALIASES[f] for f in out if f in ALIASES}
    return out - {""}


def phonetic(word: str) -> str:
    w = word.replace(" ", "").replace("ph", "f").replace("ck", "k").translate(str.maketrans("cqz", "kks"))
    return re.sub(r"(.)\1+", r"\1", w[:1] + re.sub(r"[aeiouyhw]", "", w[1:]))


def _vector(fact: str) -> Counter:
    stems = [SYNONYMS.get(s, s) for s in content_stems(fact)]
    return Counter(SYNONYMS.get(s, s) for s in stems if s != "have")


def _similarity(a: Counter, b: Counter) -> float:
    norm = math.sqrt(sum(v * v for v in a.values()) * sum(v * v for v in b.values()))
    return sum(v * b[k] for k, v in a.items()) / norm if norm else 0.0


class Catalogue:
    def __init__(self, path: str = "catalogue.db"):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;" + SCHEMA)
        self.salt = os.getenv("READER_SALT", "local-dev-salt").encode()
        self.live: dict[str, dict] = {}
        self.index: dict[str, set[str]] = {}
        self.vectors: dict[str, tuple] = {}     # includes pulled facts, so they cannot return
        self.quarantine: set[str] = set()
        self.seen: dict[str, set[str]] = {}
        for fid, data, status in self.db.execute("SELECT id, data, status FROM facts"):
            self._cache(fid, json.loads(data), status == "live")
        for reader, fid in self.db.execute("SELECT reader, fact_id FROM seen"):
            self.seen.setdefault(reader, set()).add(fid)

    def _cache(self, fid: str, row: dict, live: bool) -> None:
        self.vectors[fid] = (_vector(row["fact"]), numbers_in(row["fact"]))
        if live:
            self.live[fid] = row
            for key in forms(row["topic"]) | forms(row.get("sense") or ""):
                self.index.setdefault(key, set()).add(fid)

    def blocked(self, text: str) -> bool:
        if not self.quarantine:
            return False
        raw = hashlib.sha256(text.encode()).hexdigest()
        canonical = hashlib.sha256(_clean(text).encode()).hexdigest()
        return not self.quarantine.isdisjoint((text, raw, raw[:16], canonical, canonical[:16]))

    def reconcile_seeds(self, rows: list[dict], blocked: set[str]) -> int:
        """Refresh matching seed data without resetting reader history or tombstones."""
        with self.lock:
            self.quarantine = {_quarantine_key(entry) for entry in blocked}
            for fid, row in list(self.live.items()):
                if self.blocked(row["fact"]):
                    self.pull_fact(fid, "Automated audit quarantine")
            inserted = 0
            for row in rows:
                fid = fact_id(row["fact"])
                old = self.live.get(fid)
                if not old or old["fact"] != row["fact"]:
                    inserted += self.ingest(row)["inserted"]
                elif old != row:
                    with self.db:
                        self.db.execute("UPDATE facts SET data=? WHERE id=?", (json.dumps(row), fid))
                        self.db.execute("UPDATE fts SET topic=? WHERE id=?", (row["topic"], fid))
                    for key in forms(old["topic"]) | forms(old.get("sense") or ""):
                        self.index[key].discard(fid)
                    self._cache(fid, row, True)
            return inserted

    def ingest(self, row: dict) -> dict:
        if row.get("status") != "kept":
            return {"inserted": False, "reason": "not a kept fact"}
        fid = fact_id(row["fact"])
        with self.lock:
            if self.blocked(row["fact"]):
                return {"inserted": False, "reason": "audit quarantine", "fact_id": fid}
            if fid in self.vectors:
                return {"inserted": False, "fact_id": fid, "reason": "repeats a stored fact"}
            vec, nums = _vector(row["fact"]), numbers_in(row["fact"])
            for other, (v, n) in self.vectors.items():
                if n == nums and _similarity(vec, v) >= DUPLICATE_AT:
                    return {"inserted": False, "fact_id": other, "reason": "repeats a stored fact"}
            with self.db:
                self.db.execute("INSERT INTO facts(id, data) VALUES(?, ?)", (fid, json.dumps(row)))
                self.db.execute("INSERT INTO fts VALUES(?, ?, ?)", (row["fact"], row["topic"], fid))
            self._cache(fid, row, True)
        return {"inserted": True, "fact_id": fid}

    def match(self, topic: str) -> set[str]:
        qualifier = re.search(r"\(([^()]+)\)\s*$", topic)
        ids = self._match_base(topic)
        if not qualifier:
            return ids
        requested = qualifier[1].strip().casefold()
        return {i for i in ids if requested in
                {part.strip().casefold() for part in re.findall(r"\(([^()]+)\)", self.live[i].get("sense") or "")}
                or requested == (self.live[i].get("sense") or "").casefold()}

    def _match_base(self, topic: str) -> set[str]:
        for key in [_clean(topic), *sorted(forms(topic))]:
            if self.index.get(key):
                return set(self.index[key])
        q = _clean(topic)
        if len(q) < 4:
            return set()
        keys = [k for k, ids in self.index.items() if ids and len(k) >= 4]
        best = process.extractOne(q, keys, scorer=fuzz.ratio, score_cutoff=84)
        if best:
            return set(self.index[best[0]])
        for key in keys:
            if phonetic(key) == phonetic(q) and fuzz.ratio(q, key) >= 65:
                return set(self.index[key])
        return set()

    def related(self, topic: str) -> list[str]:
        words = _clean(topic).split()
        if not words:
            return []
        query = " AND ".join(f'"{w}"' for w in words)
        hits = [r[0] for r in self.db.execute("SELECT id FROM fts WHERE fts MATCH ? LIMIT 20", (query,))]
        return [i for i in hits if i in self.live]

    def fetch(self, topic: str, reader_id: str, age_band: str = "all", safety_tier: str = "strict",
              limit: int = 3, sense: str | None = None) -> dict:
        reader = hmac.new(self.salt, reader_id.encode(), hashlib.sha256).hexdigest()
        with self.lock:
            ids = self.match(topic)
            cold = not ids
            if cold:
                ids = [] if sense or re.search(r"\([^()]+\)\s*$", topic) else self.related(topic)
                if not ids:
                    return {"status": "generating", "facts": [], "senses": [],
                            "note": "No related facts are available yet."}
            senses = [] if cold else sorted({self.live[i]["sense"] for i in ids if self.live[i].get("sense")})
            if sense and not cold:
                ids = {i for i in ids if sense.lower() in (self.live[i].get("sense") or "").lower()}
            history = self.seen.get(reader, set())
            picked = sorted(
                (i for i in ids if i not in history
                 and age_band in ("all", self.live[i]["age_band"])
                 and (safety_tier == "standard" or self.live[i]["safety_tier"] == "strict")),
                key=lambda i: (-self.live[i]["fun_score"], i))[:limit]
            if picked:
                with self.db:
                    self.db.executemany("INSERT OR IGNORE INTO seen VALUES(?, ?)",
                                        [(reader, i) for i in picked])
                self.seen.setdefault(reader, history).update(picked)
            keys = ("topic", "sense", "fact", "fun_score", "age_band", "safety_tier", "fiction")
            return {**({"note": "Related search results while this topic is pending."} if cold else {}),
                    "status": "generating" if cold else "ok" if picked else "exhausted",
                    "senses": senses if len(senses) > 1 else [],
                    "facts": [{"fact_id": i, **{k: self.live[i].get(k) for k in keys}} for i in picked]}

    def pull_fact(self, fact_id: str, reason: str) -> bool | None:
        """True on first removal, False if already pulled, None for unknown IDs."""
        reason = reason.strip()
        if not 3 <= len(reason) <= 500:
            raise ValueError("Takedown reason must contain 3–500 characters")
        with self.lock, self.db:
            if fact_id not in self.live:
                return False if fact_id in self.vectors else None
            at = datetime.now(timezone.utc).isoformat()
            done = self.db.execute(
                "UPDATE facts SET status='pulled', pulled_reason=?, pulled_at=? WHERE id=?",
                (reason, at, fact_id)).rowcount
            if done:
                self.db.execute("INSERT INTO takedowns VALUES(?, ?, ?)", (fact_id, reason, at))
                row = self.live.pop(fact_id)
                for key in forms(row["topic"]) | forms(row.get("sense") or ""):
                    self.index[key].discard(fact_id)
            return bool(done)

    def audit(self, fact_id: str) -> dict | None:
        with self.lock:
            found = self.db.execute("SELECT data, status, pulled_reason, pulled_at FROM facts WHERE id=?",
                                    (fact_id,)).fetchone()
            if not found:
                return None
            history = self.db.execute("SELECT reason, at FROM takedowns WHERE fact_id=?", (fact_id,))
            return {**json.loads(found[0]), "fact_id": fact_id, "status": found[1],
                    "pulled_reason": found[2], "pulled_at": found[3],
                    "takedown_history": [{"reason": r, "at": a} for r, a in history]}

    def stats(self) -> dict:
        with self.lock:
            return {"live": len(self.live), "pulled": len(self.vectors) - len(self.live)}
