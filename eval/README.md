# Automated evaluation and load testing

Run from the repository root. Use a disposable checkout because the runners replace tracked artifacts. See [setup and recorded model overrides](../README.md#reproduce-the-experiments).

| Command | Inputs and outputs |
|---|---|
| `python -m eval.run_10_topics` | Live Wikipedia and model calls. Writes per-topic files, the [combined sample](../outputs/sample_10_topics.jsonl), [cost ledger](../outputs/10_topics_report.json) and [separate octopus rerun](../outputs/octopus_rerun.jsonl). |
| `python -m eval.evaluate` | Live blind judging of the sample. Writes the [audit](EVAL_REPORT.md), [judgments](eval_report.json) and [quarantine](quarantine.json). |
| `python -m eval.load_test --concurrency 50 --requests 2000` | Temporary local SQLite database and Uvicorn server. Writes [latency and throughput](load_test_report.json). |

The judge excludes models already used for the topic and uses the candidate's supplied Wikipedia excerpt. No manual labels enter the matrix. Conventional recall divides accepted positives by all judge positives. The assignment's rejected-good rate divides missed positives by all pipeline rejections. Rank exclusions are separate. Missing judgments invalidate affected rates and preserve prior quarantine entries.

The load test checks topic, age, safety and repeat IDs on nonempty successful responses. `X-Server-Total-Ms` covers ASGI entry to response start. `X-Server-Latency-Ms` covers the handler. Client timing includes the whole HTTP request. Reserve `--url` for a similarly seeded test server because misses can trigger paid generation.
