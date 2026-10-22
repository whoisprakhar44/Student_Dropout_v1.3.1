import asyncio
import os
import sys
import json
from pathlib import Path

# Handle sqlite3 fallback
try:
    import pysqlite3
    sys.modules["sqlite3"] = pysqlite3
except ImportError:
    pass

from langchain_core.messages import HumanMessage
from my_agent.agent import build_graph

async def test_path(app, question: str, test_name: str):
    print("\n" + "=" * 70)
    print(f"RUNNING: {test_name}")
    print(f"Question: {question}")
    print("=" * 70)

    state = {
        "user_query": question,
        "messages": [HumanMessage(content=question)],
        "retrieved_context": [],
        "llm_calls": 0,
        "rag_calls": 0,
        "verify_calls": 0,
        "verified": False,
    }

    nodes_visited = []
    tools_called = []
    executed_sql = None
    execution_result = None
    final_content = ""

    async for event in app.astream(state, stream_mode="updates"):
        for node_name, update in event.items():
            nodes_visited.append(node_name)
            print(f"  → Node executed: [{node_name}]")
            
            # Track messages and state
            if "messages" in update:
                for msg in update["messages"]:
                    if getattr(msg, "tool_calls", None):
                        for tc in msg.tool_calls:
                            tools_called.append((tc["name"], tc.get("args", {})))
                            print(f"      Tool call: {tc['name']}({tc.get('args', {})})")
                            if tc["name"] == "execute_sql":
                                executed_sql = tc.get("args", {}).get("query")
                    if msg.__class__.__name__ == "ToolMessage" or getattr(msg, "type", None) == "tool":
                        try:
                            payload = json.loads(msg.content)
                            if "status" in payload:
                                execution_result = payload.get("status")
                                print(f"      Tool result: status={payload.get('status')}, rows={payload.get('row_count')}")
                        except Exception:
                            pass
                    if msg.__class__.__name__ == "AIMessage" and not getattr(msg, "tool_calls", None):
                        final_content = msg.content

            if "fast_sql" in update and update["fast_sql"]:
                executed_sql = update["fast_sql"]
                print(f"      [FAST PATH ENGAGED] fast_sql bound: {executed_sql[:100]}...")

    print("\n--- RESULTS ---")
    print(f"Nodes flow: {' -> '.join(nodes_visited)}")
    print(f"Fast Path used: {'eval_fast_path_node' in nodes_visited and any('execute_sql' in str(t) for t in tools_called[:2])}")
    print(f"Executed SQL: {executed_sql}")
    print(f"Execution status: {execution_result}")
    if final_content:
        print(f"Summary Preview: {final_content[:180].strip()}...")

async def main():
    app = await build_graph()

    # 1. Deterministic Execution: exact match query
    q_det = "Find the count of female students enrolled in secondary schools that have smart classrooms, grouped by school management."
    await test_path(app, q_det, "TEST 1: DETERMINISTIC FAST-PATH (Golden Match)")

    # 2. Normal Execution: novel community query not in fewshots
    q_norm = "What is the total number of beds and doctors in operational Area Hospitals having emergency care?"
    await test_path(app, q_norm, "TEST 2: NORMAL EXECUTION (Full RAG + LLM Generation)")

if __name__ == "__main__":
    asyncio.run(main())
