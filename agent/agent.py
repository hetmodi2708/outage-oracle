import re
import json
from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langchain_core.messages import HumanMessage, ToolMessage
from agent.tools import tool_schemas, TOOLS
from retrieval.generate import build_card

load_dotenv()
llm = ChatGroq(model="openai/gpt-oss-20b", temperature=0.2)
llm_with_tools = llm.bind_tools(tool_schemas)

MAX_CARDS = 3   # same as generate(): the 3 best incidents become cards

SYSTEM_PROMPT = """You help engineers diagnose outages using real incident postmortems.
- For any question about a failure, symptom, or incident, call search_postmortems before answering.
- If the first results are off-target, search again with a rephrased query. At most 2 searches per question.
- Search only returns reasonably close matches. If it says no matching postmortems were found, say so instead of guessing.
- Base your answer only on retrieved postmortems.
- Write 1-3 likely causes as a short bulleted list, never a table. For each one: one sentence on the cause,
  what to check first to confirm it, and the supporting incident ID in square brackets, e.g. [193_mailgun].
- Don't repeat the full root cause, fix and prevention; the user sees those details separately.
- If the symptom is too vague to narrow down, give the most likely causes you found and ask one clarifying question.
- For greetings, reply in one sentence and say you help diagnose outages from real postmortems. Don't search.
- For questions unrelated to software, infrastructure or production incidents, don't search and don't answer them:
  reply in one sentence that you only help diagnose outages, and ask them to describe a symptom."""


### Step 1: Turn what the agent found into the same output shape as generate()

def cite_by_number(text: str, cards: list) -> str:
    """Replace incident-ID citations with card numbers, e.g. [193_mailgun] -> [1],
    so the frontend's citation links jump to the matching card."""
    for n, card in enumerate(cards, start=1):
        # matches 193_mailgun, [193_mailgun] or (193_mailgun)
        text = re.sub(rf"[\[(]?{re.escape(card['id'])}[\])]?", f"[{n}]", text)
    return text


def build_result(user_input: str, answer: str, found: dict) -> dict:
    """Pick the 3 best incidents found across all searches and build the response."""
    best = sorted(found.values(), key=lambda doc: doc["similarity_score"], reverse=True)[:MAX_CARDS]
    cards = [build_card(doc) for doc in best]
    return {
        "query": user_input,
        "likely_causes": cite_by_number(answer, cards),
        "confidence": cards[0]["similarity"] if cards else 0.0,
        "incidents": cards,
    }


### Step 2: The agent loop

def run_agent(user_input: str, max_steps: int = 3) -> dict:
    """Run the tool-calling loop. Returns {query, likely_causes, confidence, incidents}, like generate()."""
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_input},
    ]
    found = {}   # incident id -> best retrieval result seen across all searches

    for step in range(max_steps):
        response = llm_with_tools.invoke(messages)

        if not response.tool_calls:          # no tool requested, so this is the final answer
            return build_result(user_input, response.content, found)

        messages.append(response)            # record the assistant's tool request
        for call in response.tool_calls:     # run every tool the LLM asked for
            try:
                out = TOOLS[call["name"]](**call["args"])
            except Exception as e:           # tell the model about errors instead of crashing
                out = {"text": f"Error: {e}", "incidents": []}
            print(f"[step {step}] {call['name']}({call['args']}) -> {out['text'][:200]}")

            # Remember every incident found; keep the higher score if one shows up twice
            for doc in out["incidents"]:
                if doc["id"] not in found or doc["similarity_score"] > found[doc["id"]]["similarity_score"]:
                    found[doc["id"]] = doc

            # Send the text result back to the LLM as a "tool" message
            messages.append(ToolMessage(content=out["text"], tool_call_id=call["id"]))

    # Step limit reached: one last call WITHOUT tools, so the model answers from what it already found
    messages.append(HumanMessage(content="You've reached the search limit. Answer now using only the results above."))
    final = llm.invoke(messages)
    return build_result(user_input, final.content, found)


if __name__ == "__main__":
    for q in ["database connections maxed out right after a deploy",
              "things are slow",
              "hi"]:
        print("\nQ:", q)
        print(json.dumps(run_agent(q), indent=2, ensure_ascii=False))
