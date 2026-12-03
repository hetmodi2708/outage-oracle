from dotenv import load_dotenv
from langchain_groq import ChatGroq
from langchain_core.messages import ToolMessage
from agent.tools import tool_schemas, TOOLS

load_dotenv()
llm = ChatGroq(model="openai/gpt-oss-20b", temperature=0.2)
llm_with_tools = llm.bind_tools(tool_schemas)

SYSTEM_PROMPT = """You help engineers diagnose outages using real incident postmortems.
- For any question about a failure, symptom, or incident, call search_postmortems before answering.
- If the first results are off-target, search again with a rephrased query.
- Base your answer only on retrieved postmortems and cite the incident ID and company.
- If nothing relevant is found, say so instead of guessing.
- Always use bulleted list, not a table.
- For greetings or off-topic questions, answer directly without searching.
- At most 2 search steps per question. If you reach the limit, say so and stop.
- Each search result includes a confidence score. If the score is below 0.42, treat it as "no match found" and do not use it to answer the question."""

def run_agent(user_input: str, max_steps: int = 3) -> str:
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_input},
    ]
    for step in range(max_steps):
        response = llm_with_tools.invoke(messages)

        if not response.tool_calls:          # no tool requested, so this is the final answer
            return response.content

        # Record the assistant's tool request (once)
        messages.append(response)
        for call in response.tool_calls:     # run every tool the LLM asked for
                
            args = call["args"]
            try:
                result = TOOLS[call["name"]](**args)
            except Exception as e:      # tell the model about errors instead of crashing
                result = f"Error: {e}"
            print(f"[step {step}] {call['name']}({args}) -> {result[:200]}")

            # Send the result back to the LLM as a "tool" message
            messages.append(ToolMessage(content=result, tool_call_id=call["id"]))
    return "Stopped: hit max steps"

if __name__ == "__main__":
    for q in ["database connections maxed out right after a deploy",
              "things are slow",
              "hi"]:
        print("\nQ:", q)
        print("A:", run_agent(q))