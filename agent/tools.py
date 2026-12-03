from retrieval.chunks import retrieve
from retrieval.generate import incidents

MIN_CONFIDENCE = 0.42   # same threshold as generate()


def search_postmortems(query: str, k: int = 4) -> dict:
    """Search postmortems.

    Returns a dict:
      text      - formatted results for the LLM to read
      incidents - the raw retrieval results (above the threshold), so the agent
                  can build the same incident cards as generate()
    """
    inc_docs = retrieve(query, top_k=k)
    strong = [inc for inc in inc_docs if inc["similarity_score"] >= MIN_CONFIDENCE]

    if not strong:
        best = max((inc["similarity_score"] for inc in inc_docs), default=0.0)
        return {
            "text": f"No matching postmortems found (best confidence {best:.2f}).",
            "incidents": [],
        }

    results = []
    for inc in strong:
        record = incidents[inc["id"]]
        results.append(
            f"- [{inc['id']}] {record['company']} (confidence {inc['similarity_score']:.2f})\n"
            f"  Root Cause: {record['root_cause']}\n"
            f"  Fix: {record['fix']}\n"
            f"  Prevention: {record['prevention']}\n"
            f"  Matched text: {inc['content'][:300]}"
        )
    return {"text": "\n\n".join(results), "incidents": strong}


TOOLS = {"search_postmortems": search_postmortems}


tool_schemas = [{
    "type": "function",
    "function": {
        "name": "search_postmortems",
        "description": (
            "Search a database of public incident postmortems. "
            "Use for questions about outages, failure symptoms, root causes, "
            "or how companies fixed incidents. Phrase the query as a symptom "
            "or failure mode, e.g. 'DNS resolution failures after config push'."
        ),
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string",
                                     "description": "Symptom or failure to search for"}},
            "required": ["query"],
        },
    },
}]
