# Model benchmark

Check rates show assessed denominators. Kept counts are capped at ten per topic. Verifiers share the first viable pool per topic. Costs include role retries only. Mean attempt latency excludes backoff. Partial rows have different topic coverage.

| Role | Model | Status | Topics | true | safe | fun | fits_age | clear_on_own | neutral | new | Kept | Mean ms | USD/1k kept |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| generate | gemini-3.1-flash-lite | complete | 5/5 | 89.5% (n=38) | 97.3% (n=37) | 75.7% (n=37) | 100.0% (n=37) | 97.4% (n=38) | 100.0% (n=37) | 97.3% (n=37) | 66.7% (26/39) | 1622.9800 | 0.2013 |
| generate | gemini-3.5-flash-lite | complete | 5/5 | 100.0% (n=23) | 95.7% (n=23) | 87.0% (n=23) | 92.0% (n=25) | 100.0% (n=23) | 100.0% (n=23) | 100.0% (n=23) | 76.0% (19/25) | 3430.5400 | 0.3027 |
| generate | openai/gpt-oss-20b | partial | 3/5 | 57.7% (n=26) | 73.7% (n=19) | 73.7% (n=19) | 72.0% (n=25) | 72.0% (n=25) | 100.0% (n=19) | 100.0% (n=19) | 19.4% (7/36) | 1114.8600 | 0.2634 |
| generate | openai/gpt-oss-120b | partial | 4/5 | 91.2% (n=34) | 90.6% (n=32) | 93.8% (n=32) | 69.8% (n=43) | 100.0% (n=32) | 100.0% (n=32) | 100.0% (n=32) | 59.1% (26/44) | 1331.7800 | 0.1892 |
| generate | llama-3.3-70b-versatile | unavailable | 0/5 | — (n=0) | — (n=0) | — (n=0) | — (n=0) | — (n=0) | — (n=0) | — (n=0) | — (0/0) | 78.9000 | — |
| verify | gemini-3.1-flash-lite | complete | 5/5 | 94.6% (n=37) | 91.9% (n=37) | 97.3% (n=37) | 94.6% (n=37) | 86.5% (n=37) | 100.0% (n=37) | 97.3% (n=37) | 70.3% (26/37) | 1603.2333 | 0.3066 |
| verify | gemini-3.5-flash-lite | complete | 5/5 | 94.6% (n=37) | 91.9% (n=37) | 100.0% (n=37) | 97.3% (n=37) | 89.2% (n=37) | 100.0% (n=37) | 100.0% (n=37) | 81.1% (30/37) | 2947.1800 | 0.4140 |
| verify | openai/gpt-oss-20b | complete | 5/5 | 89.2% (n=37) | 94.6% (n=37) | 89.2% (n=37) | 94.6% (n=37) | 94.6% (n=37) | 94.6% (n=37) | 91.9% (n=37) | 83.8% (31/37) | 1530.2400 | 0.1077 |
| verify | openai/gpt-oss-120b | complete | 5/5 | 91.9% (n=37) | 94.6% (n=37) | 78.4% (n=37) | 100.0% (n=37) | 100.0% (n=37) | 100.0% (n=37) | 97.3% (n=37) | 73.0% (27/37) | 1583.8800 | 0.2452 |
| verify | llama-3.3-70b-versatile | unavailable | 0/5 | — (n=0) | — (n=0) | — (n=0) | — (n=0) | — (n=0) | — (n=0) | — (n=0) | — (0/0) | — | — |

## Reliability

| Role | Model | HTTP availability | 429 count | JSON given HTTP 200 | Schema given parse |
|---|---|---:|---:|---:|---:|
| generate | gemini-3.1-flash-lite | 100.0% (n=5) | 0 | 100.0% (n=5) | 100.0% (n=5) |
| generate | gemini-3.5-flash-lite | 100.0% (n=5) | 0 | 100.0% (n=5) | 100.0% (n=5) |
| generate | openai/gpt-oss-20b | 60.0% (n=5) | 0 | 100.0% (n=3) | 100.0% (n=3) |
| generate | openai/gpt-oss-120b | 80.0% (n=5) | 0 | 100.0% (n=4) | 100.0% (n=4) |
| generate | llama-3.3-70b-versatile | 0.0% (n=1) | 0 | — (n=0) | — (n=0) |
| verify | gemini-3.1-flash-lite | 83.3% (n=6) | 0 | 100.0% (n=5) | 100.0% (n=5) |
| verify | gemini-3.5-flash-lite | 100.0% (n=5) | 0 | 100.0% (n=5) | 100.0% (n=5) |
| verify | openai/gpt-oss-20b | 100.0% (n=5) | 0 | 100.0% (n=5) | 100.0% (n=5) |
| verify | openai/gpt-oss-120b | 100.0% (n=5) | 0 | 100.0% (n=5) | 100.0% (n=5) |
| verify | llama-3.3-70b-versatile | — (n=0) | 0 | — (n=0) | — (n=0) |

## Verifier catch rate on synthetic evidence perturbations

Credit requires a failure on the targeted truth or safety check. This measures sensitivity to controlled errors only.

- gemini-3.1-flash-lite — 8/8 (100.0%)
- gemini-3.5-flash-lite — 8/8 (100.0%)
- openai/gpt-oss-20b — 6/8 (75.0%)
- openai/gpt-oss-120b — 8/8 (100.0%)

Reference verifiers used: gemini-3.1-flash-lite, openai/gpt-oss-120b

Costs exclude 5 attempts without usage data.

- Skipped llama-3.3-70b-versatile: llama-3.3-70b-versatile: HTTP 404
