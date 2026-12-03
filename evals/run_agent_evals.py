"""Evaluate the tool-calling agent on the same 30-query eval set as the retrievers.

The agent returns at most 3 incident cards, so it is scored at k=3 and compared
against the retrievers re-scored at 3 (chunks: recall@3 0.80, MRR@3 0.63).

Extra agent-only metrics:
  cited     - expected incident is a card AND cited as [n] in likely_causes
  searches  - how many times the agent called search_postmortems
  latency   - seconds per answer (Groq calls = searches + 1)

Run from the project root:
    uv run python -m evals.run_agent_evals
"""
import json
import os
import time
from collections import defaultdict

from langchain_groq import ChatGroq

import agent.agent as agent_module
from agent.tools import tool_schemas, TOOLS

EVAL_SET = "evals/eval_set.json"
RESULT_PATH = "evals/results/agent.json"
K = 3


### Step 1: Make runs repeatable and countable (eval only, the live agent is unchanged)

def use_deterministic_model():
    """Swap in a temperature=0 model so two eval runs give the same answers."""
    agent_module.llm = ChatGroq(model="openai/gpt-oss-20b", temperature=0)
    agent_module.llm_with_tools = agent_module.llm.bind_tools(tool_schemas)


search_count = 0
_original_search = TOOLS["search_postmortems"]


def counting_search(*args, **kwargs):
    """Same search tool, but counts how often the agent calls it."""
    global search_count
    search_count += 1
    return _original_search(*args, **kwargs)


TOOLS["search_postmortems"] = counting_search   # agent.agent looks tools up in this same dict


### Step 2: Run every eval query through the agent

def load_eval_set(path=EVAL_SET):
    with open(path, "r", encoding="utf-8") as f:
        items = json.load(f)
    items = [item for item in items if item["query"].strip()]
    print(f"Loaded {len(items)} eval queries")
    return items


def run_agent_evals(items):
    global search_count
    per_query = []

    for item in items:
        search_count = 0
        start = time.perf_counter()
        try:
            result = agent_module.run_agent(item["query"])
            error = None
        except Exception as e:                       # one failed query shouldn't stop the whole eval
            result = {"likely_causes": "", "incidents": []}
            error = str(e)
        latency = time.perf_counter() - start

        ids = [card["id"] for card in result["incidents"]][:K]
        expected = item["expected_id"]
        rank = ids.index(expected) + 1 if expected in ids else None
        cited = rank is not None and f"[{rank}]" in result["likely_causes"]

        per_query.append({
            **item,
            "returned": ids,
            "rank": rank,
            "hit": rank is not None,
            "cited": cited,
            "searches": search_count,
            "latency_s": round(latency, 2),
            "error": error,
        })

        mark = "✓" if rank else "✗"
        rank_text = f"rank {rank}" if rank else "miss  "
        cite_text = "cited" if cited else ("not cited" if rank else "")
        print(f"  {mark} {rank_text}  {expected:22} searches={search_count}  {latency:4.1f}s  {cite_text}"
              + (f"  ERROR: {error[:60]}" if error else ""))

    n = len(per_query)
    return {
        "recall@k": sum(q["hit"] for q in per_query) / n,
        "mrr": sum(1 / q["rank"] for q in per_query if q["rank"]) / n,
        "cited_rate": sum(q["cited"] for q in per_query) / n,
        "avg_searches": sum(q["searches"] for q in per_query) / n,
        "avg_latency_s": sum(q["latency_s"] for q in per_query) / n,
        "hits": sum(q["hit"] for q in per_query),
        "total": n,
        "k": K,
        "per_query": per_query,
    }


### Step 3: Summary, compared with the retrievers scored at the same k

def retriever_at_k(name, k=K):
    """Re-score a saved retriever result (run at k=5) at k=3 for a fair comparison."""
    path = f"evals/results/{name}.json"
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        per_query = json.load(f)["per_query"]
    n = len(per_query)
    hits = [q for q in per_query if q["rank"] and q["rank"] <= k]
    return len(hits) / n, sum(1 / q["rank"] for q in hits) / n


def print_summary(results):
    print(f"\n===== agent (k={K}) =====")
    print(f"recall@{K}:     {results['recall@k']:.2f}  ({results['hits']}/{results['total']})")
    print(f"MRR@{K}:        {results['mrr']:.2f}")
    print(f"cited rate:    {results['cited_rate']:.2f}  (expected incident shown AND cited in the answer)")
    print(f"avg searches:  {results['avg_searches']:.2f}  -> avg Groq calls {results['avg_searches'] + 1:.2f}")
    print(f"avg latency:   {results['avg_latency_s']:.1f}s")

    print(f"\ncompared at k={K}:")
    for name in ["baseline", "chunks"]:
        scores = retriever_at_k(name)
        if scores:
            print(f"  {name:9} recall@{K} {scores[0]:.2f}  MRR@{K} {scores[1]:.2f}")
    print(f"  {'agent':9} recall@{K} {results['recall@k']:.2f}  MRR@{K} {results['mrr']:.2f}")

    by_category = defaultdict(lambda: [0, 0])
    for q in results["per_query"]:
        by_category[q["category"]][0] += q["hit"]
        by_category[q["category"]][1] += 1
    print("\nrecall by category:")
    for category, (h, n) in sorted(by_category.items()):
        print(f"  {category:12} {h}/{n}")

    misses = [q for q in results["per_query"] if not q["hit"]]
    if misses:
        print("\nmisses (expected -> cards returned):")
        for q in misses:
            print(f"  {q['expected_id']:22} -> {', '.join(q['returned']) or '(no cards)'}")


def save_results(results):
    os.makedirs(os.path.dirname(RESULT_PATH), exist_ok=True)
    with open(RESULT_PATH, "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\nSaved to {RESULT_PATH}")


if __name__ == "__main__":
    use_deterministic_model()
    items = load_eval_set()
    results = run_agent_evals(items)
    print_summary(results)
    save_results(results)
