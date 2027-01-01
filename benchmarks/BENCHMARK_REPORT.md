# Model benchmark

Check rates use assessed candidates. Kept counts are capped at ten per topic. Verifiers share the first viable candidate pool per topic. Latency and schema success are per attempt. Costs include retries for that role only. See results.json for reference costs, unknown usage and errors.

| Role | Model | Topics | true | safe | fun | fits_age | clear_on_own | neutral | new | Kept | Mean ms | USD/1k kept | JSON/schema |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| generate | gemini-2.5-flash-lite | 4 | 89.6% | 93.2% | 79.5% | 89.6% | 86.4% | 100.0% | 97.7% | 55.8% | 1711.4000 | 0.0591 | 57.1% |
| generate | gemini-3.5-flash-lite | 5 | 85.7% | 100.0% | 100.0% | 54.5% | 71.4% | 100.0% | 100.0% | 41.7% | 1158.7800 | 0.9166 | 100.0% |
| generate | openai/gpt-oss-20b | 1 | 71.4% | 100.0% | 83.3% | 75.0% | 46.2% | 100.0% | 100.0% | 26.7% | 956.4667 | 0.1351 | 11.1% |
| generate | openai/gpt-oss-120b | 3 | 81.8% | 100.0% | 100.0% | 76.2% | 100.0% | 100.0% | 100.0% | 64.0% | 993.0143 | 0.2305 | 42.9% |
| generate | llama-3.3-70b-versatile | 0 | — | — | — | — | — | — | — | — | 53.4000 | — | 0.0% |
| verify | gemini-2.5-flash-lite | 3 | 93.9% | 100.0% | 93.9% | 100.0% | 100.0% | 100.0% | 93.9% | 81.8% | 1607.6429 | 0.0664 | 42.9% |
| verify | gemini-3.5-flash-lite | 5 | 97.8% | 100.0% | 91.1% | 93.3% | 84.4% | 100.0% | 95.6% | 71.1% | 2069.2400 | 0.4538 | 100.0% |
| verify | openai/gpt-oss-20b | 3 | 95.7% | 100.0% | 91.3% | 100.0% | 100.0% | 100.0% | 100.0% | 87.0% | 1020.3857 | 0.0826 | 42.9% |
| verify | openai/gpt-oss-120b | 4 | 100.0% | 100.0% | 94.1% | 100.0% | 100.0% | 100.0% | 97.1% | 91.2% | 1244.7333 | 0.1629 | 66.7% |
| verify | llama-3.3-70b-versatile | 0 | — | — | — | — | — | — | — | — | — | — | — |

Reference verifiers used: gemini-3.1-flash-lite

Costs exclude 27 attempts without usage data.

- Skipped llama-3.3-70b-versatile: llama-3.3-70b-versatile: HTTP 404
