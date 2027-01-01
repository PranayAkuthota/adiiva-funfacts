# ADIIVA · Verified fun facts at scale

[Live demo](https://adiiva-funfacts.onrender.com) · [Run it locally](../README.md) · [Evidence and reports](README.md)

## 1. Requirements and architecture

A reader aged 6–12 should get a short, surprising fact they can understand on its own. A reviewer should be able to trace each claim to the sentence that supports it and remove it immediately. Generation can wait on providers. A fetch must work from the catalogue even when providers are down.

| Requirement | Evidence from this prototype |
|---|---|
| Below $0.50 per 1,000 kept facts | $0.3186 in known model usage. Four attempts lack usage, so compliance is unresolved. |
| Server p99 below 50 ms | 13.149 ms locally at 280.41 successful fetches/s. The target load of 2,000/s remains untested. |
| Automated evaluation only | Independent models judged all 75 candidates against Wikipedia excerpts. No hand labels. |

```text
OFFLINE GENERATION
Topic -> safety gate -> Wikipedia senses + excerpts -> batched generation
    -> deterministic filters -> seven checks -> rank up to ten kept facts
    -> per-topic JSONL + cost ledger ---+--> combined sample -> blind judge
                                        |                         |
                                        v                         v
                               startup reconciliation <--- quarantine
                                        |
ONLINE SERVING                          v
Browser / curl -> FastAPI ------> SQLite WAL + in-process catalogue
                  GET /fetch  -> topic + sense -> filter -> reserve unseen IDs
                       |                                     -> ranked cards
                       +-- miss -> related rows or [] -> bounded background job
                  POST /generate ---------------------> same pipeline -> ingest

MODERATION
GET audit -> stored evidence, checks, models, cost and takedown history
POST pull -> lock -> persist tombstone + reason -> evict from live indexes
```

The sample is audited before seeding. Live generation reuses the pipeline and checks the existing quarantine on ingest. It does **not** run the offline judge on every new fact. The Generate panel exposes rejected candidates for reviewers. Only the reader route serves catalogue selections.

| Decision | Deployed prototype | Production replacement |
|---|---|---|
| Execution | Single FastAPI process. Docker pins `--workers 1`, equivalent to `WEB_CONCURRENCY=1`. | Stateless replicas and separate queue workers |
| Storage | SQLite WAL, one lock, Render free-tier `/tmp/catalogue.db` | Durable PostgreSQL, replicated reads and a transactional outbox |
| Retrieval | Memory index, aliases, RapidFuzz, phonetic key and FTS5 | Indexed topic search and Redis ranked lists |
| Deduplication | Stem counts, synonyms, cosine and number sets | Topic-sharded trigram or approximate nearest-neighbour search plus exact checks |
| Interface | Plain HTML/JS reviewer simulator, public writes | Separate child-facing reader and authenticated moderation UI |

One process keeps the cache, reader reservations and removals consistent. Adding Uvicorn workers today would give each a different view of live facts and limits. A fresh Render disk restores committed seeds but loses local additions, pulls and reader history.

---

## 2. Evidence, verification and unit economics

[Grounding](../pipeline/grounding.py) checks the topic and resolved titles/descriptions against a safety gate. The English Wikipedia Action API supplies spelling suggestions, disambiguation links ranked by pageviews and up to 36 sentences across three senses. Mercury yielded planet, element and mythology. Below 300 evidence characters, generation stops. [Plumstead Marshes](../outputs/plumstead-marshes.summary.json) returned `no_grounding` with zero model spend.

The [generator](../pipeline/prompts.py) targets 10–15 distinct claims across senses, one excerpt per claim. [Filters](../pipeline/filters.py) check sentence count, length (≤140 characters), sense cues, grade and novelty. [Numeric checks](../pipeline/numbers.py) cover signed digits, number words, some quantifiers and unit mismatches. A matching number alone cannot justify “over”.

The [verifier](../pipeline/run.py) requires **truth, safety, fun ≥5/10, age fit, standalone clarity, neutrality and novelty** plus valid age and safety tags. Imitable danger fails safety. Both prompts restrict living people to public achievements, backed by a personal/financial keyword filter. Fun anchors use cats, honeybees, the Eiffel Tower and Venus, outside the test topics. Fallback retries missing IDs. Unresolved verdicts block API publication.

### Model selection

[Five-topic benchmark](../benchmarks/BENCHMARK_REPORT.md) · [Ledger](../benchmarks/results.json). Cells show **generate / verify**. Check percentages use assessed candidates only. Verifiers shared 37 candidates. Acceptance alone cannot establish accuracy.

| Measure | gemini-3.1-flash-lite | gemini-3.5-flash-lite | openai/gpt-oss-20b | openai/gpt-oss-120b |
|---|---:|---:|---:|---:|
| Topics completed | 5 / 5 | 5 / 5 | 3 / 5 | 4 / 5 |
| True | 89.5 / 94.6 | 100 / 94.6 | 57.7 / 89.2 | 91.2 / 91.9 |
| Safe | 97.3 / 91.9 | 95.7 / 91.9 | 73.7 / 94.6 | 90.6 / 94.6 |
| Fun | 75.7 / 97.3 | 87.0 / 100 | 73.7 / 89.2 | 93.8 / 78.4 |
| Fits age | 100 / 94.6 | 92.0 / 97.3 | 72.0 / 94.6 | 69.8 / 100 |
| Clear alone | 97.4 / 86.5 | 100 / 89.2 | 72.0 / 94.6 | 100 / 100 |
| Neutral | 100 / 100 | 100 / 100 | 100 / 94.6 | 100 / 100 |
| New | 97.3 / 97.3 | 100 / 100 | 100 / 91.9 | 100 / 97.3 |
| Kept % | 66.7 / 70.3 | 76.0 / 81.1 | 19.4 / 83.8 | 59.1 / 73.0 |
| HTTP 200 % | 100 / 83.3 | 100 / 100 | 60 / 100 | 80 / 100 |
| Role USD/1k kept | 0.2013 / 0.3066 | 0.3027 / 0.4140 | 0.2634 / 0.1077 | 0.1892 / 0.2452 |
| Verifier controls caught | 8/8 | 8/8 | 6/8 | 8/8 |

37 completed runs required 63 attempts including controls and grading. All 58 HTTP 200 responses parsed and passed schema validation. Three 400s, one 503 and a 404 for unavailable `llama-3.3-70b-versatile` lacked usage. Zero 429s. Gemini 3.1 graded other generators and 120b graded 3.1. References and coverage differ.

Gemini 3.1 kept more than 3.5 (26 vs 19) at lower unit cost. Groq 20b was cheapest to verify but missed both financial safety controls, reinforcing the need for the keyword filter. The sample paired 3.1 with 20b across providers, falling back to 120b after three Messi 429s, with 3.5 next. All 9/9 grounded topics used a distinct verifier. The live API permits self-verification as a last resort.

### What the sample cost

The [ledger](../outputs/10_topics_report.json) records **52 kept, 23 rejected** and `$0.01656907` known spend. Per 1,000 kept, generation cost `$0.1887`, verification `$0.0979` and fallback `$0.0321`. The unrounded total gives **$0.3186**. Four 429s lacked usage (`unknown_usage_calls=4`, `under_cost_ceiling=null`). Billing is unknown. The separate [octopus rerun](../outputs/octopus_rerun.jsonl) matched 5/5 kept texts after trimming and case folding, delta 0, Jaccard 1.0.

The judge added `$0.0188397` plus eight unknown attempts. Auditing every batch at this yield would cost **$0.6809/1k kept** including generation and verification. Keep the seven checks universal and sample by risk, age and topic for independent audits.

---

## 3. Serving, moderation and capacity

[Catalogue lookup](../catalogue/store.py) tries exact, stemmed and alias keys, then RapidFuzz ratio ≥84, then a shared phonetic key with ratio ≥65. A parenthesized qualifier survives normalization. The sole kept planet claim is quarantined, so `Mercury (planet)` cannot borrow mythology or element facts. Unqualified misses may return labelled FTS5 matches while generation starts. On a fresh seed, Plumstead Marshes returns `facts: []` and writes nothing to `seen`.

The catalogue filters by sense, age, safety and reader history, sorts by descending fun then fact ID, and reserves selected IDs under the lock before returning. Reader keys use HMAC-SHA256 with `READER_SALT`. A failed delivery can still consume a reservation. [Seeding](../catalogue/seed.py) skips the combined and rerun files, respects tombstones and excludes [nine quarantined claims](../eval/quarantine.json). **52 − 9 = 43 live** on a fresh database. A second seed adds zero.

A pull removes the ID from subsequent selections immediately and retains its deduplication vector. Audit returns the original excerpt, URL, checks, model routing, allocated cost, reason and UTC history. Already delivered cards cannot be recalled. The [demo](../api/main.py) coalesces concurrent requests by topic slug. Defaults allow five direct requests/client/minute, two in-flight jobs, 100 jobs per rolling day shared with cold generation and 20 distinct cold topics/hour with a one-hour cooldown. These process-local caps reset on restart and cannot guarantee a dollar budget.

### Where the time goes

[Local load test](../eval/load_test_report.json) · 10,000 synthetic facts, 500 topics, 1,000 readers, concurrency 50. All **2,000/2,000** responses passed topic, filter and repeat checks at **280.41 requests/s**. The mix included warm hits, typos, aliases and age/safety filters.

| Milliseconds | p50 | p95 | p99 |
|---|---:|---:|---:|
| Handler | 0.116 | 0.416 | 6.998 |
| ASGI entry to response start | 0.573 | 1.404 | 13.149 |
| HTTPX client | 92.076 | 655.991 | 1,196.574 |

The ASGI timer includes worker dispatch. The client also waits for connections, scheduling before ASGI entry and response completion. At 50 concurrent requests, one lock serializes selection and SQLite history writes even in WAL mode. That creates backpressure, but the report cannot attribute the whole client tail to the lock. Profile those waits separately before extrapolating to Render.

### Migration estimates at the assignment targets

* **100K kept/day.** 52/10 = 5.2 kept per requested topic. At that yield, 100,000/5.2 ≈ 19,231 runs/day and 100 × `$0.3186` ≈ `$31.86/day` known spend against a $50 boundary. This excludes audit, unknown usage and quarantine losses. Use a durable queue, idempotent jobs, bounded workers, provider budgets and a Wikipedia cache keyed by page and revision.
* **50M facts.** The 43 live seed rows occupy 43,123 bytes as SQLite JSON. At that mean, raw payload alone projects to ~50 GB before decoded Python objects, indexes, `vectors` and history. Scanning 50M entries for each of 100K ingests means ~5 × 10¹² comparisons/day. Move records and tombstones to PostgreSQL. Use indexed topic lookup and topic-sharded trigram/ANN candidate retrieval before exact number and similarity checks.
* **2,000 fetches/s.** 2,000/280.41 ≈ 7.1× measured throughput. At three facts per full response, 2,000 × 3 × 86,400 = 518.4M deliveries/day. Scale stateless replicas over Redis ranked topic caches. Atomically reserve unseen IDs per reader. Bound hot history by a retention window and consult durable history for lifetime exclusion. Commit each pull with an outbox event, synchronously fence the ID against a current tombstone before serving, and replay invalidations until caches converge. Test p99 at target load including skew, misses and pulls.

---

## 4. Evaluation, disagreements and priorities

[Automated evaluation](../eval/EVAL_REPORT.md) · [Per-candidate judgments](../eval/eval_report.json) · [Original sample](../outputs/sample_10_topics.jsonl)

The [judge](../eval/evaluate.py) sees each candidate's Wikipedia excerpt, topic context and earlier claims, with pipeline decisions, scores and model names hidden. It sorts by text, batches up to four and excludes models used on that topic. GPT-OSS 120b judged 65 candidates and Gemini 3.5 judged 10. **75/75 judged**, zero rank exclusions and zero manual labels. A positive means the judge passed all seven checks.

| Pipeline decision | Judge positive | Judge negative | Total |
|---|---:|---:|---:|
| Kept | TP 43 | FP 9 | 52 |
| Rejected | FN 18 | TN 5 | 23 |
| Total | 61 | 14 | 75 |

| Measure | Calculation | Result |
|---|---|---:|
| Truth + safety precision | 43/52 | 82.69% |
| All-7 precision | 43/52 | 82.69% |
| Conventional candidate recall | 43/(43 + 18) | 70.49% |
| All-7 F1 | 86/(86 + 9 + 18) | 76.11% |
| Assignment rejected-good rate | 18/23 | 78.26% |

The two precision values coincide because every disputed keep failed truth or safety. The rejected-good rate estimates the share of rejects worth recovering. Recall asks how many judge-positive candidates survived. Neither measures facts the generator never proposed.

### Why decisions differed

**Nine quarantined keeps.** Six failed support. “Instantly”, “over” and “wobbly” strengthened the excerpt. One claim added films to comic evidence, another attributed commissioning a gold replica to Messi, and a planned Tokyo park became a completed one. Three failed safety. The judge flagged imitation risk for an octopus squeezing through a gap and a wombat biting boots, plus a health reference in the Messi vaccine claim. These are policy judgments. Quarantine is conservative.

**Eighteen disputed rejections.** The recorded rejection reasons partition as follows.

| Count | Trigger | What to test |
|---:|---|---|
| 8 | Numeric prefilter | “minus 247” vs −247, 10.629 km vs “over 10”, 14 days vs two weeks, and incidental “one day” |
| 5 | Fun alone | All scored 4, one point below the threshold |
| 2 | Reading grade | Short volcano sentences scored 9.3 and 12.6 against the 9.0 cap |
| 2 | Truth and fun | Godzilla and wombat support disagreements need stronger entailment tests |
| 1 | Novelty | Messi award claim depends on which earlier claims the verifier saw |

The judge is a proxy. For example, it accepted a lifelong tooth-growth claim paired with a dental formula. Shared evidence, related model families and different novelty contexts can bias agreement. Only nine topics supplied candidates, so 75 observations are clustered. A row-level confidence interval would overstate precision. Quarantining these errors does not establish perfect accuracy on future facts.

### Next steps in order

1. **Protect publication.** Persist pulls, quarantine, audit and history in PostgreSQL. Require authenticated moderation and distinct verification. Pin Wikipedia revision IDs and store prompt versions for replay.
2. **Improve support checks.** Normalize signs, units, ranges and rounding with explicit bounds. Test tense, agency and quantifier changes using automated paired controls before relaxing filters.
3. **Balance age coverage.** Only 5 of 43 seeded facts target ages 6–8. Generate separate age-targeted batches and measure precision, fun and yield by age. Recalibrate reading grade and fun on held-out topics.
4. **Validate the limits.** Reconcile provider usage, repeat across more topic clusters and report topic-level uncertainty. Re-run sustained load tests with durable history and concurrent takedowns.
