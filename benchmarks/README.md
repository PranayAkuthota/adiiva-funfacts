# Model benchmark

[Comparison tables](BENCHMARK_REPORT.md) · [Raw attempts, controls and pools](results.json) · [Model selection rationale](../docs/DESIGN_NOTE.md)

From the repository root, configure both provider keys and the [recorded model overrides](../README.md#reproduce-the-experiments), then run `python -m benchmarks.run_benchmark`. This uses live APIs and replaces both reports. The optional comma-separated `BENCHMARK_MODELS` selects competitors. The independent reference list is separate. `BENCHMARK_INTERVAL_SECONDS` controls pacing.

- **Generation** uses five topics. The first available reference other than the generator grades candidates that pass deterministic filters.
- **Verification** reuses the first viable candidate pool on each topic for every available model. The eight synthetic controls separately test six truth changes and two living-person safety violations.
- **Reliability** counts all HTTP attempts. Parse rates condition on HTTP 200 and schema validity conditions on parsing. Persistent 429s across first-topic retries mark a model `quota_exhausted`.
- **Cost** uses each role's known spend including retries, divided by its own kept count. Reference grading and controls appear in the full ledger. Use the [sample ledger](../outputs/10_topics_report.json) for end-to-end economics.

Check rates exclude unassessed checks. A high acceptance rate can also reflect a permissive verifier. Compare coverage, control catches and [automated audit results](../eval/EVAL_REPORT.md) together.
