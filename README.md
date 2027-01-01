# ADIIVA · Verified fun facts for ages 6–12

**[Open the live Render demo](https://adiiva-funfacts.onrender.com)** · [API explorer](https://adiiva-funfacts.onrender.com/docs) · [Design note and scaling math](docs/DESIGN_NOTE.md) · [Measured reports](#measured-results)

In **Reader simulator**, fetch `octupus` twice with the same reader. The typo resolves to Octopus and each fetch reserves the returned IDs. Open **Audit** on a card to compare the claim with its Wikipedia excerpt. **New reader** starts a separate history.

Allow **~50 seconds or more** for the first request after Render free-tier spin-down. The demo uses ephemeral `/tmp/catalogue.db`. A fresh disk restores the committed seeds and loses runtime additions, reader history and takedowns. The public demo allows generation and pulls without a token. A pull affects **all readers** on that instance.

## Measured results

| Question | Committed result | Interpretation |
|---|---|---|
| How many facts? | 10 topics, 9 grounded, 52 kept, 23 rejected | 9 quarantined, **43 live** on a fresh seed. Plumstead Marshes made no model calls. |
| Below $0.50/1k kept? | **$0.3186** known token cost per 1,000 kept | Four 429s had unknown usage. `under_cost_ceiling` is `null`. Excludes rerun, benchmark and judge. |
| Consistent and independent? | Octopus overlap 5/5, Jaccard 1.0. Distinct verifier on 9/9 grounded topics. | One rerun. The live API can fall back to the generator itself. |
| What did the judge accept? | Truth + safety and all-seven precision 82.69%, candidate recall 70.49%, F1 76.11% | 75/75 automatically judged before quarantine. 18/23 rejects passed the judge (78.26%). |
| How reliable were providers? | 37 completed benchmark runs, zero 429s, 58/58 HTTP 200 responses schema-valid | 63 attempts including controls and reference grading. Five failures lacked usage. |
| Below 50 ms server p99? | **13.149 ms** ASGI p99, 2,000/2,000 successful at 280.41 requests/s | Local synthetic workload, concurrency 50. Client p99 was 1,196.574 ms. |

**Source artifacts**

- [Ten-topic cost and routing ledger](outputs/10_topics_report.json) · [75 candidates with evidence](outputs/sample_10_topics.jsonl) · [Octopus rerun](outputs/octopus_rerun.jsonl) · [Per-topic files](outputs/)
- [Model benchmark](benchmarks/BENCHMARK_REPORT.md) · [Calls, pools and controls](benchmarks/results.json)
- [Automated audit](eval/EVAL_REPORT.md) · [Judgments and costs](eval/eval_report.json) · [Quarantine manifest](eval/quarantine.json)
- [Local load-test report](eval/load_test_report.json)

## How it works

1. **Generate.** The [pipeline](pipeline/run.py) screens the topic, resolves English Wikipedia senses and collects numbered excerpts. A model proposes short claims. Python checks readability, numbers, units and duplicates before verification.
2. **Verify.** Each keep needs support, safety, fun, age fit, standalone clarity, neutrality and novelty. Missing verdicts go to a fallback. An incomplete batch cannot be published through the API.
3. **Serve.** [Startup](catalogue/seed.py) reconciles per-topic files and quarantine. [FastAPI](api/main.py) serves a [plain HTML/JS UI](ui/) and a [SQLite WAL catalogue](catalogue/store.py). Fetch uses cached topic keys, aliases, fuzzy and phonetic matching, then filters and reserves unseen facts in fun-score order.
4. **Moderate.** Audit retains the excerpt, URL, checks, models and allocated cost. A pull removes the fact from future selections and records its reason and timestamp.

## Run locally

Use Python 3.11 (the Docker version) and SQLite with FTS5. From the repository root, install once in a virtual environment.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Start the seeded UI and API with one command. Keep **one worker** because the catalogue cache and locks are process-local.

```bash
python -m uvicorn api.main:app --workers 1
```

Open [localhost:8000](http://127.0.0.1:8000) or [interactive API docs](http://127.0.0.1:8000/docs). Seeded reads, audit, pull and tests need no provider keys. For generation, copy [`.env.example`](.env.example) to `.env` if absent, set `GEMINI_API_KEY`, `GROQ_API_KEY` and a descriptive `WIKI_USER_AGENT`, then restart. Set a private stable `READER_SALT` outside local development. Keep secrets out of Git.

## Try the API

Run in a second Bash terminal with Python available. Use a fresh reader and capture a real ID from the response. Set `BASE=http://127.0.0.1:8000` to use your local server instead.

```bash
BASE=https://adiiva-funfacts.onrender.com
curl -fsS "$BASE/health"
curl -fsS "$BASE/metrics"

READER=$(python -c 'import uuid; print(uuid.uuid4())')
BATCH=$(curl -fsSG "$BASE/fetch" --data-urlencode 'topic=octupus' \
  --data-urlencode "reader_id=$READER" --data-urlencode 'age_band=all' \
  --data-urlencode 'safety_tier=strict' --data-urlencode 'limit=3')
printf '%s\n' "$BATCH"
ID=$(printf '%s' "$BATCH" | python -c 'import json,sys; print(json.load(sys.stdin)["facts"][0]["fact_id"])')
curl -fsS "$BASE/facts/$ID/audit"
```

`GET /fetch` requires `topic` and `reader_id`. Optional filters are `age_band=all|6-8|9-12`, `safety_tier=strict|standard`, `sense` and `limit=1..10` (default 3). Try `topic=Mercury` with `sense=element`. A reader with no eligible rows gets `exhausted`. A cold miss can schedule paid background work and return `generating` with related rows or an empty list. Other statuses include `blocked` and `unavailable`.

**Generation uses provider quota.** The response includes kept and rejected rows. Check `ingest` for actual insertions. Capacity limits can return HTTP 429 and provider failures can return 502.

```bash
curl -fsS -X POST "$BASE/generate" -H 'Content-Type: application/json' \
  -d '{"topic":"octopus"}'
```

**Takedown changes shared state.** Run this optional example on a disposable local instance. It fetches a fact from that local instance with a fresh reader ID. The reason must contain 3–500 characters. Repeating a pull returns `already_pulled: true`.

```bash
LOCAL=http://127.0.0.1:8000
READER=$(python -c 'import uuid; print(uuid.uuid4())')
if BATCH=$(curl -fsSG "$LOCAL/fetch" --data-urlencode 'topic=octopus' \
  --data-urlencode "reader_id=$READER" --data-urlencode 'limit=1'); then
  ID=$(python -c '
import json, sys
facts = json.load(sys.stdin)["facts"]
print(facts[0]["fact_id"] if facts else "")
' <<< "$BATCH")
  if [ -n "$ID" ]; then
    curl -fsS -X POST "$LOCAL/facts/$ID/pull" -H 'Content-Type: application/json' \
      -d '{"reason":"Local reviewer takedown test"}'
    curl -fsS "$LOCAL/facts/$ID/audit"
  else
    echo 'No local Octopus facts available. Skipping takedown.'
  fi
fi
```

If you set `ADMIN_TOKEN` on your deployment, send `X-Admin-Token` for both POST routes or use **Optional admin access** in the UI. The [Render blueprint](render.yaml) leaves it unset for reviewers.

## Reproduce the experiments

Run the offline tests from the root with the virtual environment active.

```bash
python -m pytest -q
```

The following commands **replace tracked reports**. Use a clean disposable checkout. The first three experiments make live requests and can incur charges. Each runner loads `.env`. These overrides match the recorded comparison set and sample routing. The built-in lists in [the client](pipeline/llm_client.py) and [benchmark](benchmarks/run_benchmark.py) differ.

```bash
export GENERATOR_MODELS='gemini-3.1-flash-lite,openai/gpt-oss-120b,gemini-3.5-flash-lite'
export VERIFIER_MODELS='openai/gpt-oss-20b,openai/gpt-oss-120b,gemini-3.5-flash-lite,gemini-3.1-flash-lite'
export BENCHMARK_MODELS='gemini-3.1-flash-lite,gemini-3.5-flash-lite,openai/gpt-oss-20b,openai/gpt-oss-120b,llama-3.3-70b-versatile'

python -m eval.run_10_topics
python -m eval.evaluate
python -m benchmarks.run_benchmark
python -m eval.load_test --concurrency 50 --requests 2000
```

The judge reads the combined sample and writes the quarantine manifest. Start a fresh catalogue after changing seeds to inspect the resulting publication set. The load test starts an isolated local server with 10,000 synthetic facts, 500 topics and 1,000 simulated readers. It needs no keys. See the [evaluation guide](eval/) and [benchmark guide](benchmarks/) for interpretation.

## Known limits

- A verdict measures support from the supplied Wikipedia excerpt. Revisions and model versions can change. Preserve Wikipedia attribution and the source URL with each fact (CC BY-SA).
- English keyword safety rules, lexical deduplication and model judgments can miss hazards or paraphrases. Only five seeded facts target ages 6–8. Generate is a reviewer view that includes rejected content.
- Cold generation and direct generation share process-local limits. Public writes and ephemeral takedowns are demo choices. Use authenticated moderation and durable storage before serving children.
- The 100K kept/day, 50M catalogue and 2,000 fetches/s figures are [design targets](docs/DESIGN_NOTE.md), beyond this single-worker test. `/metrics` shows rolling ASGI percentiles and the latest generation cost, not the experiment ledger.

## AI Assistance

Claude (Anthropic) assisted with Phase 1–2 scaffolding, the generation and verification pipeline, catalogue, UI and tests. ChatGPT/Codex (OpenAI) assisted with Phase 3 experiment harnesses, the independent engineering audit, hardening fixes, regression tests and documentation. Evaluation labels came from automated model judgments against the supplied Wikipedia evidence.
