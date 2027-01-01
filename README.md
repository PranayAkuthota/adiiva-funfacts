# ADIIVA: verified fun facts at scale

Part 1 (generate and verify) is implemented. Catalogue, benchmarks, eval and UI come next.

## Run
    python -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env          # add GEMINI_API_KEY and/or GROQ_API_KEY
    python -m pipeline.run --topic "octopus"
    pytest -q                     # offline, no keys needed
    uvicorn api.main:app          # POST /generate {"topic": "octopus"}

## Flow
input gate ($0) → Wikipedia grounding ($0) → 1 generate call → Python filters ($0)
→ 1 verify call (different model when possible) → `outputs/<topic>.jsonl` + `.summary.json`

## Services named
Wikipedia MediaWiki Action API; Google Gemini (`gemini-2.5-flash-lite`, `gemini-3.1-flash-lite`);
Groq (`openai/gpt-oss-20b`, `openai/gpt-oss-120b`). Prices live in `pipeline/llm_client.py`.
Content from Wikipedia is CC BY-SA; keep the source URL with each fact.

## Known limits
- `true` means supported by the cited Wikipedia sentence, not independently confirmed.
- Duplicate detection is lexical; synonym paraphrases rely on the verifier until embeddings land.
- Ambiguity is only detected when Wikipedia's title is a disambiguation page ("Jaguar" means the animal).
- The input gate is English-only keywords, and blocks some harmless topics.
- Gemini 2.5 Flash-Lite needs prior Gemini 2.5 usage on the account; otherwise the client falls back.
- Failed calls with no usage data are counted in `unknown_usage_calls`, not priced.
- Not yet run against the live Wikipedia, Gemini or Groq APIs.

## AI assistance
Scaffold, pipeline and tests were drafted with Claude (Anthropic).
