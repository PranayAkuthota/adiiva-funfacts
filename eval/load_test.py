"""Exercise a temporary API, or use --url with an equivalently seeded test server."""
import argparse
import asyncio
import json
import math
import os
import socket
import subprocess
import sys
import time
from collections import Counter
from contextlib import contextmanager, nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from dotenv import load_dotenv

from catalogue.store import ALIASES, Catalogue

TOPICS = ["octopus", *sorted(set(ALIASES.values()))]
TOPICS.extend(f"exhibit {i}" for i in range(len(TOPICS), 500))
READERS = 1000
FACTS_PER_TOPIC = 20


def seed_synthetic(path):
    cat = Catalogue(str(path))
    try:
        for i, topic in enumerate(TOPICS):
            for j in range(FACTS_PER_TOPIC):
                n = i * FACTS_PER_TOPIC + j
                result = cat.ingest({
                    "topic": topic, "fact": f"Synthetic {topic} sample {n}.", "status": "kept",
                    "fun_score": 10 - j % 6, "sense": topic, "fiction": False,
                    "age_band": "6-8" if j % 2 else "9-12",
                    "safety_tier": "standard" if j % 4 == 0 else "strict",
                })
                if not result["inserted"]:
                    raise RuntimeError(f"Failed to seed synthetic row {n}")
    finally:
        cat.db.close()


@contextmanager
def local_server():
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "load.db"
        seed_synthetic(path)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        env = {**os.environ, "DB_PATH": str(path), "MAX_COLD_PER_HOUR": "0", "SEED_DIR": str(Path(tmp) / "empty")}
        process = subprocess.Popen([sys.executable, "-m", "uvicorn", "api.main:app",
                                    "--host", "127.0.0.1", "--port", str(port),
                                    "--no-access-log", "--log-level", "warning"], env=env)
        try:
            with httpx.Client(base_url=url, timeout=1, trust_env=False) as client:
                for _ in range(150):
                    if process.poll() is not None:
                        raise RuntimeError("Local API exited during startup")
                    try:
                        if client.get("/metrics").json()["live"] == len(TOPICS) * FACTS_PER_TOPIC:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.1)
                else:
                    raise RuntimeError("Seeded API did not become ready")
            yield url
        finally:
            process.terminate()
            process.wait(timeout=10)


def query(i):
    # Rotate through all topics, with recurring hot queries for typos and aliases.
    topic = TOPICS[(i // 5 + (i % 5) * 101) % len(TOPICS)]
    params = {"topic": topic, "reader_id": f"load-{i % READERS}"}
    if i % 5 == 1:
        params["topic"] = "octupus"
    elif i % 5 == 2:
        params["topic"] = list(ALIASES)[(i // 5) % len(ALIASES)]
    elif i % 5 == 3:
        params["age_band"] = "6-8" if i % 2 else "9-12"
    elif i % 5 == 4:
        params["safety_tier"] = "standard"
    return params


def percentiles(samples):
    ordered = sorted(samples)
    return {f"p{p}": round(ordered[math.ceil(len(ordered) * p / 100) - 1], 3) if ordered else None
            for p in (50, 95, 99)}


def validate_batch(params, facts, seen):
    expected = ALIASES.get(params["topic"], params["topic"])
    if expected == "octupus":
        expected = "octopus"
    ids = set()
    for fact in facts:
        if fact["topic"].casefold() != expected.casefold():
            return "wrong_topic"
        if params.get("age_band", "all") != "all" and fact["age_band"] != params["age_band"]:
            return "wrong_age_band"
        if fact["safety_tier"] not in ("strict", "standard") or (
                params.get("safety_tier", "strict") == "strict" and fact["safety_tier"] != "strict"):
            return "wrong_safety_tier"
        if fact["fact_id"] in seen or fact["fact_id"] in ids:
            return "repeated_fact"
        ids.add(fact["fact_id"])
    seen.update(ids)
    return "ok"


async def measure(url, concurrency, requests):
    work = iter(range(requests))
    server, handler, client_ms, outcomes = [], [], [], Counter()
    seen = {}
    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    async with httpx.AsyncClient(base_url=url, limits=limits, timeout=15) as client:
        async def worker():
            for i in work:
                params = query(i)
                begin = time.perf_counter()
                try:
                    response = await client.get("/fetch", params=params)
                    latency = (time.perf_counter() - begin) * 1000
                    response.raise_for_status()
                    body = response.json()
                    status = body["status"]
                    if status != "ok" or not body["facts"]:
                        outcomes[status if status != "ok" else "empty"] += 1
                        continue
                    status = validate_batch(params, body["facts"], seen.setdefault(params["reader_id"], set()))
                    if status != "ok":
                        outcomes[status] += 1
                        continue
                    total = float(response.headers["X-Server-Total-Ms"])
                    handler.append(float(response.headers["X-Server-Latency-Ms"]))
                    server.append(total)
                    client_ms.append(latency)
                    outcomes["ok"] += 1
                except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
                    outcomes[type(exc).__name__] += 1

        start = time.perf_counter()
        await asyncio.gather(*(worker() for _ in range(concurrency)))
        elapsed = time.perf_counter() - start
    latency = percentiles(server)
    return {"requests": requests, "concurrency": concurrency, "elapsed_s": elapsed,
            "outcomes": dict(outcomes), "successful": len(server),
            "throughput_rps": len(server) / elapsed, "attempted_rps": requests / elapsed,
            "server_total_ms": latency, "handler_ms": percentiles(handler), "client_ms": percentiles(client_ms),
            "server_p99_under_50ms": len(server) == requests and latency["p99"] < 50}


def main():
    load_dotenv()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", help="Existing test API. Cold queries may trigger paid generation.")
    parser.add_argument("--requests", default=2000, type=int)
    parser.add_argument("--concurrency", default=50, type=int)
    args = parser.parse_args()
    if min(args.requests, args.concurrency) < 1:
        parser.error("requests and concurrency must be positive")
    with nullcontext(args.url) if args.url else local_server() as url:
        report = asyncio.run(measure(url, args.concurrency, args.requests))
    report.update(target="remote" if args.url else "local", readers=min(args.requests, READERS))
    if not args.url:
        report.update(facts=len(TOPICS) * FACTS_PER_TOPIC, topics=len(TOPICS))
    output = json.dumps(report, indent=2)
    Path("eval/load_test_report.json").write_text(output + "\n", encoding="utf-8")
    print(output)
    return int(report["successful"] != args.requests)


if __name__ == "__main__":
    raise SystemExit(main())
