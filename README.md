# Outage Oracle

**Search real engineering outages by symptom.** Describe what's breaking (*"DB connections spiking after a deploy"*) and get back similar incidents from public postmortems, each with its root cause, how it was fixed, and how it was prevented, plus an LLM summary of likely causes with citations.

🔗 **Live:** [outage-oracle.com](https://outage-oracle.com)

<!-- Demo GIF: record a search (e.g. with ScreenToGif), save as docs/demo.gif, then uncomment:
![Outage Oracle demo](docs/demo.gif)
-->

---

## Why

When something breaks in production, the fastest debugging hint is often *"someone has seen this before."* Hundreds of companies publish postmortems, but they are long, unstructured, and searchable only by keyword. Outage Oracle makes them searchable by **what you observe** (errors, metrics, user impact), which is how engineers actually describe an incident at 3am.

## How it works

```mermaid
flowchart LR
    subgraph Offline["Offline: build the index"]
        A["danluu/post-mortems<br/>240 links"] --> B["scrape.py<br/>requests + trafilatura"]
        B --> C["202 pages"]
        C --> D["extract.py<br/>LLM extracts symptoms, root cause,<br/>fix, prevention, category, trigger"]
        D --> E["index.py<br/>chunk full text + embed (MiniLM)"]
        E --> F[("Chroma<br/>196 incidents<br/>3,760 chunks")]
    end
    subgraph Online["Query time"]
        Q["User describes symptom"] --> R["Embed query, search chunks"]
        F --> R
        R --> S["Collapse chunks to parent incidents<br/>top 3"]
        S --> G{"Best similarity ≥ 0.42?"}
        G -- no --> N["'No closely matching incidents'"]
        G -- yes --> L["Groq gpt-oss-20b<br/>likely causes with [1][2] citations"]
        L --> UI["React UI: causes + incident cards"]
    end
```

1. **Collect:** parse Dan Luu's curated list of postmortems and scrape each page's main text (dead links and pages under 500 characters are skipped).
2. **Extract:** an LLM turns each postmortem into structured fields. `symptoms` is written generically, the way a user would describe the problem, with no company names and no root cause. Six links now redirect to unrelated pages; the LLM returns empty fields for them and they are filtered out, leaving **196 postmortems**.
3. **Index:** two Chroma collections. One holds each incident's `symptoms` summary; the other holds the full postmortem text in 800-character chunks, each linked back to its incident.
4. **Retrieve:** search the chunks, keep each incident's best-matching chunk ("parent document" retrieval), return the top incidents.
5. **Generate:** if the best match is strong enough, the LLM writes 1–3 likely causes, citing which incident supports each. Otherwise it returns "no match" without calling the LLM.

## Retrieval experiments

Every technique was measured on a hand-written eval set: **30 symptom descriptions** written from the postmortems in my own words (no company names, no root causes), each paired with the incident it should find. Script: [`evals/run_evals.py`](evals/run_evals.py).

| Method | recall@5 | MRR | Verdict |
|---|---|---|---|
| Baseline: embed query, search `symptoms` summaries | 0.70 | 0.48 | Starting point |
| HyDE: LLM writes hypothetical symptoms, search with those | 0.53 | 0.46 | ❌ Worse |
| RAG Fusion: original query + 4 LLM rewrites, merged with RRF | 0.70 | 0.45 | ➖ No gain |
| **Chunks: search full postmortem text, collapse to parent incident** | **0.87** | **0.65** | ✅ **Shipped** |
| Hybrid: RRF of baseline + chunks | 0.77 | 0.60 | ❌ Worse than chunks alone |

*recall@5: how often the correct incident is in the top 5. MRR (mean reciprocal rank): rewards ranking it near the top (rank 1 = 1.0, rank 2 = 0.5, …).*

**What the experiments showed:**

- **HyDE hurt because the index was already query-shaped.** HyDE closes the gap between short queries and long documents. Here, the extraction step already embedded LLM-written, query-like symptom summaries, so the gap didn't exist; rewriting the query only removed the specific details (*"midnight new year's, kernel stack trace"*) that identified the right incident.
- **RAG Fusion missed exactly the same 9 queries as the baseline.** Inspecting them showed the details users mentioned (*"one expensive endpoint getting hammered"*, *"disk full from a log file"*) existed in the full postmortems but not in the 2–4 sentence summaries. Rewording a query can't find words the index doesn't contain. **The bottleneck was what was indexed, not how it was queried.**
- **Indexing the full text fixed 8 of those 9 misses**, the biggest single gain.
- **Fusion with RRF backfired.** The symptom index found 3 incidents the chunk index missed, but plain RRF let its mid-ranked noise outvote the chunk index's correct hits. Down-weighting it only converged back to chunks alone, so fusion was dropped.
- **Also tested, not shipped:** reranking chunk + summary candidates with a cross-encoder (`ms-marco-MiniLM-L-6-v2`) reached **0.97 recall@5 / 0.88 MRR**, but added ~1.8 s per query on CPU. It was kept out of v1 to keep the system simple and fast.

**Caveat:** the eval set is small (each query is ~3 points) and the queries were written after reading the postmortems, so they share vocabulary with the source text. Real users won't, so treat absolute numbers as optimistic; the *relative* comparison between methods is the useful part.

### "No match" threshold

The confidence guard (`score_threshold = 0.42`) was chosen from data, not guessed: across the 30 real queries the lowest best-match similarity was **0.475**, while off-topic queries (*"my cake didn't rise"*, *"best pizza near me"*) peaked at **0.389**. Below the threshold, the API returns no incidents and skips the LLM call entirely.

## Agent mode (experimental)

A tool-calling agent ([`agent/`](agent/)) wraps the same retriever. Instead of one fixed search, the LLM decides **whether** to search, **what** to search for, and whether to **search again** with a rephrased query when the first results look off-target. Greetings and off-topic questions are answered without searching.

- **Hand-written loop, no framework:** call the model with a `search_postmortems` tool → run any tool calls it requests → send the results back → repeat until it answers (capped at 3 steps, then a final no-tools call so it always answers from what it found).
- **Same output as the search endpoint:** incident cards are built from the retrieved data (not written by the LLM), the 3 best across all searches; the LLM only writes the "likely causes" text, and its incident-ID citations are rewritten to `[1]`–`[3]` card links.
- **Powers the live site:** `POST /search` calls the agent. Greetings get a one-line intro, and off-topic questions are politely declined rather than answered, so the site can't be used as a general chatbot.

Evaluated on the same 30 queries (script: [`evals/run_agent_evals.py`](evals/run_agent_evals.py), `temperature=0`). The agent returns at most 3 incidents, so the retrievers are re-scored at k=3 for a fair comparison:

| Method (k = 3) | recall@3 | MRR@3 | Avg. LLM calls | Avg. latency |
|---|---|---|---|---|
| Baseline (symptom summaries) | 0.60 | 0.46 | 0 | <0.1 s |
| Chunks (shipped retriever) | 0.80 | 0.63 | 0 | <0.1 s |
| **Agent (chunks as a tool)** | **0.87** | **0.74** | 2.77 | 1.7 s |

The expected incident was both shown and **cited** in the answer for 24 of 30 queries (0.80).

**What the agent changed:**

- **Searching again helps.** It rescued 4 queries a single search missed (including one no other shipped method found), and every rescue took 3 searches. It also moved 7 correct incidents up to rank 1, which is where the MRR gain comes from.
- **Rephrasing can also drift.** It lost 2 queries that single-search chunks had at rank 1: a rephrased second search pushed the original correct match out of the top 3. Cards are ranked by the best similarity across *different* queries, and those scores aren't strictly comparable.
- **Cost:** ~2.8 LLM calls per question instead of 0–1, and 10 of 30 questions used 3 searches even though the prompt asks for at most 2. Those extra searches are also where the rescues came from, so capping them is a real recall-vs-cost tradeoff.
- With only 30 queries, 26 vs. 24 hits is a small difference; the MRR gain (0.63 → 0.74) is the more convincing result.

## Tech stack

| Layer | Choice |
|---|---|
| Scraping | `requests`, `trafilatura` |
| Structured extraction + generation | Groq `openai/gpt-oss-20b` via `langchain-groq` (JSON mode for extraction) |
| Embeddings | `sentence-transformers/all-MiniLM-L6-v2` (local, CPU) |
| Vector store | ChromaDB (persistent, cosine) |
| Retrieval / RAG logic | Hand-written in Python (no LangChain chains), so each step is visible and testable |
| Agent | Hand-written tool-calling loop (`ChatGroq.bind_tools`), no agent framework |
| API | FastAPI |
| Frontend | React 19 + TypeScript + Vite, plain CSS, `react-markdown` |
| Deployment | Docker Compose on AWS EC2 (t3.small), Caddy for HTTPS + reverse proxy |
| Tooling | `uv` (Python 3.14), npm |

## Deployment

```
Browser ──HTTPS──▶ Caddy (ports 80/443, automatic Let's Encrypt certificates)
                     ├─ /        → React build (static files)
                     └─ /api/*   → FastAPI container (internal only)
                                     ├─ Chroma index + MiniLM model, baked into the image
                                     └─ Groq API
```

- The backend image installs **CPU-only PyTorch** (the default Linux wheel bundles ~2.5 GB of unused CUDA libraries) and downloads the embedding model at build time, so the container needs no Hugging Face access at runtime.
- The backend uses ~0.5 GB of RAM in production.

Full step-by-step guide: **[DEPLOY.md](DEPLOY.md)**.

## Project structure

```
ingest/
  scrape.py            # Dan Luu README → data/raw/*.json
  extract.py           # LLM → structured fields → data/structured/*.json
  index.py             # embed symptoms + full-text chunks → Chroma
  check_categories.py  # sanity checks on the extraction output
retrieval/
  baseline.py          # symptom-summary search
  hyde.py              # HyDE experiment
  rag_fusion.py        # multi-query + Reciprocal Rank Fusion experiment
  chunks.py            # full-text chunk search → parent incidents  (production retriever)
  hybrid.py            # RRF of baseline + chunks experiment
  generate.py          # confidence guard + LLM "likely causes" + incident cards
agent/
  tools.py             # search_postmortems tool + its schema
  agent.py             # tool-calling loop → same output as generate()
evals/
  eval_set.json        # 30 hand-written queries → expected incident
  run_evals.py         # recall@5, MRR, per-category recall, misses
  run_agent_evals.py   # agent: recall@3, MRR@3, citation rate, searches, latency
  results/             # saved results per method
backend/app.py         # FastAPI: POST /search, GET /health
frontend/              # React app
deploy/Caddyfile       # HTTPS + reverse proxy
Dockerfile, docker-compose.yml, DEPLOY.md
```

## Running locally

Requires [uv](https://docs.astral.sh/uv/), Node.js 20+, and a [Groq API key](https://console.groq.com).

```bash
# 1. Python deps + API key
uv sync
echo "GROQ_API_KEY=your-key" > .env

# 2. Build the dataset and index (scraping + extraction take a while; extraction calls the LLM ~200 times)
uv run ingest/scrape.py
uv run ingest/extract.py
uv run ingest/index.py

# 3. Run the API (terminal 1)
uv run uvicorn backend.app:app --reload

# 4. Run the frontend (terminal 2); Vite proxies /api to the backend
cd frontend && npm install && npm run dev
```

Open http://localhost:5173.

**Run the evals** for any retriever in `retrieval/`:
```bash
uv run python -m evals.run_evals chunks      # or: baseline, hyde, rag_fusion, hybrid
```

**Try the agent** and evaluate it (each eval run makes ~85 LLM calls):
```bash
uv run python -m agent.agent                 # three sample questions
uv run python -m evals.run_agent_evals
```

## Limitations and next steps

- **Small dataset:** 196 incidents. Many real symptoms won't have a close match yet. Adding the [Kubernetes failure stories](https://github.com/hjacobs/kubernetes-failure-stories) and cloud providers' post-event summaries is the obvious next step.
- **Multi-incident pages:** some sources (e.g. monthly availability reports) cover several incidents on one page; extraction summarizes only one of them.
- **LLM extraction isn't perfect:** a 20B model occasionally adds plausible details not in the source. Root cause / fix / prevention come from the extraction, so each card links to the original postmortem.
- **Eval set:** 30 queries written by the author; a larger set written *without* reading the source text would give more realistic numbers.
- **Agent:** merging results by similarity across rephrased searches can push out the original correct match; the search limit is only enforced by the prompt; each question costs ~2–3 LLM calls.
- **Planned:** API rate limiting, multi-turn follow-up questions, optional cross-encoder reranking, and a second evaluation for the generated summaries (do the cited incidents actually support each cause?).

## Acknowledgements

Postmortems are collected in Dan Luu's [danluu/post-mortems](https://github.com/danluu/post-mortems). All incident content belongs to the companies that published it; Outage Oracle shows short extracted summaries and always links to the original postmortem.
