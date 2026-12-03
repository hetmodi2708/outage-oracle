from retrieval.chunks import retrieve
from retrieval.generate import incidents

def search_postmortems(query: str, k: int = 4) -> str:
    inc_docs = retrieve(query, top_k=k)
    if not inc_docs:
        return "No matching postmortems found."
    results = []
    for i, inc in enumerate(inc_docs, 1):
        src = incidents[inc["id"]]["url"]
        confidence = inc["similarity_score"]
        if confidence < 0.42:
            continue  # skip low-confidence matches
        else:
            results.append(f"- {incidents[inc['id']]['company']} ({inc['id']}) Source: {src}\n  Root Cause: {incidents[inc['id']]['root_cause']}\n  Fix: {incidents[inc['id']]['fix']}\n  Prevention: {incidents[inc['id']]['prevention']}\n  Match: {inc['content'][:300]} \n  Confidence: {confidence:.2f}")
    return "\n\n".join(results)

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