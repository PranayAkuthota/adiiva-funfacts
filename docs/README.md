# Engineering guide

[Design note](DESIGN_NOTE.md) · [Live demo](https://adiiva-funfacts.onrender.com) · [Setup and API examples](../README.md)

The four sections cover the prototype boundary, verification and cost, serving and scale, and the automated error analysis. The capacity estimates are projections. Follow the measurements back to their inputs here.

| Question | Evidence |
|---|---|
| What did the pipeline produce and spend? | [Topic ledger](../outputs/10_topics_report.json), [sample](../outputs/sample_10_topics.jsonl), [repeat](../outputs/octopus_rerun.jsonl) |
| How did model roles compare? | [Benchmark](../benchmarks/BENCHMARK_REPORT.md), [attempts and controls](../benchmarks/results.json) |
| Which decisions did the judge dispute? | [Audit](../eval/EVAL_REPORT.md), [judgments](../eval/eval_report.json), [quarantine](../eval/quarantine.json) |
| What was tested under load? | [Local results](../eval/load_test_report.json), [workload and timers](../eval/load_test.py) |
