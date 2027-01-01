"""HTTP surface: generate, fetch, audit, takedown."""
import logging, os, threading, time
from collections import deque
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from catalogue.seed import seed
from catalogue.store import Catalogue, forms
from pipeline.input_gate import check_topic
from pipeline.run import run_topic

load_dotenv()
log = logging.getLogger("api")
UI = Path(__file__).parent.parent / "ui" / "index.html"


class GenerateRequest(BaseModel):
    topic: str = Field(min_length=1, max_length=200)


class PullRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


def admin(x_admin_token: str = Header("")) -> None:
    token = os.getenv("ADMIN_TOKEN")
    if token and x_admin_token != token:
        raise HTTPException(401, "admin token required")


def create_app(cat: Catalogue | None = None, runner=run_topic) -> FastAPI:
    cat = cat or Catalogue(os.getenv("DB_PATH", "catalogue.db"))
    seed(cat)
    app = FastAPI(title="ADIIVA fun facts")
    latencies: deque = deque(maxlen=1000)
    started: deque = deque()          # cold-topic generations in the last hour
    tried: dict[str, float] = {}
    guard = threading.Lock()
    state = {"last_cost_per_1000_kept_usd": None}

    def generate_and_ingest(topic: str) -> dict:
        result = runner(topic)
        result["ingest"] = [cat.ingest(r) for r in result["facts"] if r["status"] == "kept"]
        state["last_cost_per_1000_kept_usd"] = result.get("cost_per_1000_kept_usd")
        return result

    def background(topic: str) -> None:
        try:
            generate_and_ingest(topic)
        except Exception:
            log.exception("background generation failed")

    def may_generate(topic: str) -> bool:
        """Anonymous fetches spend money: one try per topic per hour, capped overall."""
        key, now = min(forms(topic), default=""), time.time()
        with guard:
            while started and now - started[0] > 3600:
                started.popleft()
            if now - tried.get(key, 0) < 3600 or len(started) >= int(os.getenv("MAX_COLD_PER_HOUR", "20")):
                return False
            tried[key] = now
            started.append(now)
            return True

    @app.get("/")
    def home():
        return FileResponse(UI)

    @app.post("/generate", dependencies=[Depends(admin)])
    def generate(request: GenerateRequest) -> dict:
        return generate_and_ingest(request.topic)

    @app.get("/fetch")
    def fetch(response: Response, tasks: BackgroundTasks,
              topic: str = Query(min_length=1, max_length=200),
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
                if may_generate(topic):
                    tasks.add_task(background, topic)
                else:
                    result["status"] = "unavailable"
        ms = round((time.perf_counter() - begin) * 1000, 3)
        latencies.append(ms)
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
        if not cat.pull_fact(fact_id, request.reason):
            raise HTTPException(404, "unknown fact")
        return {"pulled": fact_id}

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


app = create_app()
