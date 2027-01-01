"""Gemini and Groq behind one JSON interface, with fallback and a cost ledger."""
from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import asdict, dataclass
from typing import Callable
from email.utils import parsedate_to_datetime

import httpx

log = logging.getLogger(__name__)

# USD per 1M tokens (input, output). Re-check provider pricing before billing claims.
# Cached-input discounts are ignored, so costs err on the high side.
PRICES = {
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "openai/gpt-oss-20b": (0.17, 0.36),
    "openai/gpt-oss-120b": (0.33, 0.71),
}
DEFAULT_GENERATORS = ["gemini-2.5-flash-lite", "openai/gpt-oss-20b",
                      "gemini-3.1-flash-lite", "openai/gpt-oss-120b"]
DEFAULT_VERIFIERS = ["openai/gpt-oss-20b", "gemini-2.5-flash-lite",
                     "openai/gpt-oss-120b", "gemini-3.1-flash-lite"]
MAX_OUTPUT_TOKENS = 4000
ATTEMPTS_PER_MODEL = 3


def retry_delay(response: httpx.Response, attempt: int) -> float:
    header = response.headers.get("Retry-After", "").strip()
    if header.isdigit():
        return float(header)
    if header:
        try:
            return max(0.0, parsedate_to_datetime(header).timestamp() - time.time())
        except (ValueError, TypeError, OverflowError):
            pass
    return 6.0 * 2**attempt


def provider_of(model: str) -> str:
    return "gemini" if model.startswith("gemini") else "groq"


def cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    price_in, price_out = PRICES[model]
    return (prompt_tokens * price_in + completion_tokens * price_out) / 1_000_000


@dataclass
class CallRecord:
    stage: str
    provider: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0.0
    cost_usd: float = 0.0
    ok: bool = False
    error: str | None = None
    usage_known: bool = False
    http_status: int | None = None
    json_parsed: bool = False
    schema_valid: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


class LLMError(RuntimeError):
    pass


def matches_schema(data, schema: dict) -> bool:
    """Validate the small JSON schema subset in prompts, including JSON-only providers."""
    kind = schema["type"]
    if kind == "object":
        return (isinstance(data, dict) and data.keys() == schema["properties"].keys()
                and all(matches_schema(data[k], spec) for k, spec in schema["properties"].items()))
    if kind == "array":
        return isinstance(data, list) and all(matches_schema(item, schema["items"]) for item in data)
    expected = {"integer": int, "boolean": bool, "string": str}[kind]
    return type(data) is expected and ("enum" not in schema or data in schema["enum"])


class LLMClient:
    def __init__(self, keys: dict[str, str] | None = None, http: httpx.Client | None = None,
                 sleep: Callable[[float], None] = time.sleep):
        self.keys = keys if keys is not None else {
            "gemini": os.getenv("GEMINI_API_KEY", ""), "groq": os.getenv("GROQ_API_KEY", "")}
        self.http = http or httpx.Client(timeout=40)
        self.sleep = sleep
        self.inter_call_seconds = 0.0
        self.calls: list[CallRecord] = []   # every attempt, including failures

    def chain(self, role: str, avoid: str | None = None) -> list[str]:
        """Usable models for a role. With `avoid`, other providers come first and
        the generator's own model is the last resort."""
        default = DEFAULT_GENERATORS if role == "generate" else DEFAULT_VERIFIERS
        env = os.getenv("GENERATOR_MODELS" if role == "generate" else "VERIFIER_MODELS", "")
        models = [m.strip() for m in env.split(",") if m.strip()] or default
        models = [m for m in models if m in PRICES and self.keys.get(provider_of(m))]
        if avoid:
            models.sort(key=lambda m: (m == avoid, provider_of(m) == provider_of(avoid)))
        return models

    def complete_json(self, stage: str, system: str, user: str, schema: dict,
                      models: list[str], temperature: float) -> tuple[dict, str]:
        errors = []
        for model in models:
            for attempt in range(ATTEMPTS_PER_MODEL):
                if attempt == 0 and self.calls and self.inter_call_seconds > 0:
                    self.sleep(self.inter_call_seconds)
                record = CallRecord(stage, provider_of(model), model)
                self.calls.append(record)
                started = time.perf_counter()
                try:
                    text = self._send(record, system, user, schema, temperature)
                    data = json.loads(text)
                    record.json_parsed = True
                    if not matches_schema(data, schema):
                        raise ValueError("response does not match schema")
                    record.schema_valid = True
                    record.ok = True
                    return data, model
                except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
                    status = getattr(getattr(exc, "response", None), "status_code", None)
                    record.error = f"HTTP {status}" if status else type(exc).__name__
                    errors.append(f"{model}: {record.error}")
                    log.warning("%s call failed: %s", stage, errors[-1])
                    if status and status != 429 and status < 500:
                        break               # e.g. 401/404: retrying won't help
                    if status in (429, 503):
                        delay = retry_delay(exc.response, attempt)
                    elif attempt == 0:
                        delay = 1.5
                    else:
                        break
                finally:
                    record.latency_ms = round((time.perf_counter() - started) * 1000, 1)
                if attempt + 1 < ATTEMPTS_PER_MODEL:
                    self.sleep(delay)
        raise LLMError("; ".join(errors) or "no API key configured")

    def _send(self, record: CallRecord, system: str, user: str, schema: dict,
              temperature: float) -> str:
        send = self._gemini if record.provider == "gemini" else self._groq
        return send(record, system, user, schema, temperature)

    def _bill(self, record: CallRecord, prompt: int, completion: int) -> None:
        record.prompt_tokens, record.completion_tokens = prompt, completion
        record.cost_usd = cost_usd(record.model, prompt, completion)
        record.usage_known = True

    def _gemini(self, record, system, user, schema, temperature) -> str:
        gemini3 = record.model.startswith("gemini-3.")
        thinking = {"thinkingLevel": "minimal"} if gemini3 else {"thinkingBudget": 0}
        # Gemini 3 can still spend part of the response budget on thoughts at minimal.
        output_limit = 8192 if gemini3 and record.stage == "generate" else MAX_OUTPUT_TOKENS
        response = self.http.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{record.model}:generateContent",
            headers={"x-goog-api-key": self.keys["gemini"]},
            json={
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": {
                    "temperature": temperature, "seed": 7, "maxOutputTokens": output_limit,
                    "responseMimeType": "application/json", "responseJsonSchema": schema,
                    "thinkingConfig": thinking,
                },
            })
        record.http_status = response.status_code
        response.raise_for_status()
        body = response.json()
        usage = body["usageMetadata"]
        # Thinking tokens are billed as output.
        self._bill(record, usage["promptTokenCount"],
                   usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0))
        return body["candidates"][0]["content"]["parts"][0]["text"]

    def _groq(self, record, system, user, schema, temperature) -> str:
        if "gpt-oss" in record.model:
            options = {
                "reasoning_effort": "low",
                "response_format": {"type": "json_schema", "json_schema": {
                    "name": "result", "strict": True, "schema": schema}},
            }
        else:
            options = {"response_format": {"type": "json_object"}}
            system += "\nReturn only a JSON object matching this schema: " + json.dumps(schema)
        response = self.http.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.keys['groq']}"},
            json={
                "model": record.model, "temperature": temperature, "seed": 7,
                **options, "max_completion_tokens": MAX_OUTPUT_TOKENS,
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": user}],
            })
        record.http_status = response.status_code
        response.raise_for_status()
        body = response.json()
        usage = body["usage"]
        self._bill(record, usage["prompt_tokens"], usage["completion_tokens"])
        return body["choices"][0]["message"]["content"]
