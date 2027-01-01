"""HTTP surface: generate, fetch, audit, takedown."""
import asyncio
import logging
import os
import threading
import time
from collections import deque
from concurrent.futures import Future
from pathlib import Path
from typing import Annotated, Literal

from dotenv import load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, StringConstraints
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders

from catalogue.seed import seed
from catalogue.store import Catalogue
from pipeline.input_gate import check_topic
from pipeline.run import run_topic, slugify

load_dotenv()
log = logging.getLogger("api")
UI = Path(__file__).parent.parent / "ui" / "index.html"
Topic = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class GenerateRequest(BaseModel):
    topic: Topic


class PullRequest(BaseModel):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


def admin(x_admin_token: str = Header("")) -> None:
    token = os.getenv("ADMIN_TOKEN")
    if token and x_admin_token != token:
        raise HTTPException(401, "admin token required")


class FetchTiming:
    """Measure ASGI entry through response start, including worker queueing."""
    def __init__(self, app, samples):
        self.app = app
        self.samples = samples

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] != "/fetch":
            return await self.app(scope, receive, send)
        start = time.perf_counter()

        async def timed(message):
            if message["type"] == "http.response.start":
                total = round((time.perf_counter() - start) * 1000, 3)
                headers = MutableHeaders(scope=message)
                headers["X-Server-Total-Ms"] = str(total)
                headers["Cache-Control"] = "no-store"
                if "X-Server-Latency-Ms" in headers:
                    self.samples.append(total)
            await send(message)

        await self.app(scope, receive, timed)


def create_app(cat: Catalogue | None = None, runner=None, *, seed_dir=Path("outputs")) -> FastAPI:
    cat = cat or Catalogue(os.getenv("DB_PATH", "catalogue.db"))
    if seed_dir is not None:
        seed(cat, seed_dir)
    runtime = Path(os.getenv("RUNTIME_OUT_DIR", "/tmp/adiiva_runtime")).resolve()
    for path in (Path("outputs"), seed_dir, UI.parents[1] / "outputs"):
        if path and runtime.is_relative_to(path.resolve()):
            raise ValueError("RUNTIME_OUT_DIR must be separate from seed files")

    app = FastAPI(title="ADIIVA fun facts")
    latencies: deque = deque(maxlen=1000)
    app.add_middleware(FetchTiming, samples=latencies)
    state = {"last_cost_per_1000_kept_usd": None}
    # Admission is shared by direct and cold requests, scoped to the single worker.
    guard = threading.Lock()
    flights: dict[str, Future] = {}
    clients = deque()
    daily = deque()
    cold_topics = {}
    per_minute = int(os.getenv("MAX_GENERATE_PER_MINUTE", "5"))
    daily_limit = int(os.getenv("MAX_GENERATE_PER_DAY", "100"))
    concurrency = int(os.getenv("MAX_CONCURRENT_GENERATIONS", "2"))
    cold_limit = int(os.getenv("MAX_COLD_PER_HOUR", "20"))

    def reserve(topic, client=None):
        key = slugify(topic)
        now = time.monotonic()
        with guard:
            while clients and now - clients[0][0] >= 60:
                clients.popleft()
            while daily and now - daily[0] >= 86400:
                daily.popleft()
            if client is not None:
                if sum(host == client for _, host in clients) >= per_minute:
                    raise HTTPException(429, "Client generation limit reached")
                clients.append((now, client))
            if key in flights:
                return flights[key], False
            if len(daily) >= daily_limit or len(flights) >= concurrency:
                raise HTTPException(429, "Generation capacity reached")
            if client is None:
                for expired in [k for k, t in cold_topics.items() if now - t >= 3600]:
                    del cold_topics[expired]
                if key in cold_topics or len(cold_topics) >= cold_limit:
                    raise HTTPException(429, "Cold topic cooldown")
                cold_topics[key] = now
            daily.append(now)
            flights[key] = Future()
            return flights[key], True

    def generate_and_ingest(topic, future):
        try:
            result = runner(topic) if runner else run_topic(topic, out_dir=runtime)
            if result.get("status") != "error":
                result["ingest"] = [cat.ingest(r) for r in result["facts"] if r["status"] == "kept"]
                state["last_cost_per_1000_kept_usd"] = result.get("cost_per_1000_kept_usd")
            future.set_result(result)
        except Exception:
            log.exception("generation failed")
            future.set_result({"status": "error", "reason": "Generation failed"})
        finally:
            with guard:
                flights.pop(slugify(topic), None)

    @app.get("/")
    def home():
        return FileResponse(UI)

    @app.post("/generate", dependencies=[Depends(admin)])
    async def generate(request: GenerateRequest, http: Request) -> dict:
        future, owner = reserve(request.topic, http.client.host if http.client else "unknown")
        if owner:
            await run_in_threadpool(generate_and_ingest, request.topic, future)
        result = await asyncio.shield(asyncio.wrap_future(future))
        if result.get("status") == "error":
            raise HTTPException(502, result.get("reason") or "Generation failed")
        return result

    @app.get("/fetch")
    def fetch(response: Response, tasks: BackgroundTasks,
              topic: Topic,
              reader_id: str = Query(min_length=1, max_length=200),
              age_band: Literal["6-8", "9-12", "all"] = "all",
              safety_tier: Literal["strict", "standard"] = "strict",
              limit: int = Query(3, ge=1, le=10), sense: str | None = None) -> dict:
        begin = time.perf_counter()
        if not check_topic(topic).allowed:
            result = {"status": "blocked", "senses": [], "facts": []}
        else:
            result = cat.fetch(topic, reader_id, age_band, safety_tier, limit, sense)
            if result["status"] == "generating":
                try:
                    future, owner = reserve(topic)
                except HTTPException:
                    result.update(status="unavailable", note="Generation is on cooldown. Try again later.")
                else:
                    if owner:
                        tasks.add_task(generate_and_ingest, topic, future)
        ms = round((time.perf_counter() - begin) * 1000, 3)
        response.headers["X-Server-Latency-Ms"] = str(ms)
        return {**result, "server_latency_ms": ms}

    @app.get("/facts/{fact_id}/audit")
    def audit(fact_id: str) -> dict:
        found = cat.audit(fact_id)
        if not found:
            raise HTTPException(404, "unknown fact")
        return found

    @app.post("/facts/{fact_id}/pull", dependencies=[Depends(admin)])
    def pull(fact_id: str, request: PullRequest) -> dict:
        removed = cat.pull_fact(fact_id, request.reason)
        if removed is None:
            raise HTTPException(404, "unknown fact")
        return {"pulled": fact_id, "already_pulled": not removed}

    @app.get("/health")
    def health() -> dict:
        return {"ok": True}

    @app.get("/metrics")
    def metrics() -> dict:
        ordered = sorted(latencies)
        pct = {f"p{p}_ms": ordered[max(0, -(-len(ordered) * p // 100) - 1)] if ordered else None
               for p in (50, 95, 99)}
        return {**cat.stats(), **pct, **state}

    return app


app = create_app(seed_dir=Path(os.getenv("SEED_DIR", "outputs")))
