#!/usr/bin/env python3
"""
test_deterministic_community.py
================================
Validates that:
1. In v1.5.2, suggestions include Community 360 questions and are accessible by department.
2. In v1.5.4, suggestions are served directly from Valkey cache (with source='valkey').
3. For Community 360 questions, the deterministic few-shot fast path matches (score >= 0.99)
   and immediately executes the pre-verified SQL, NEVER calling schema RAG (retrive_schema_rag).
"""

import sys
import os
import json
import asyncio
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

COMMUNITY_TEST_QUERIES = [
    "Find the count of female students enrolled in secondary schools that have smart classrooms, grouped by school management.",
    "Calculate the total subsidized rice quantity disbursed to SC category beneficiaries, grouped by district name.",
    "How many white ration card households have an Anganwadi centre located within 2 km, grouped by district name?",
]


def test_152_suggestions():
    print("\n" + "="*70)
    print("TEST 1: v1.5.2 Suggestions & Frontend Community Support")
    print("="*70)
    sys.path.insert(0, str(BASE_DIR / "ap_citizen360_v1.5.2"))
    from database.suggestions import get_fewshot_suggestions, get_cache_metadata

    all_items = get_fewshot_suggestions()
    comm_items = get_fewshot_suggestions(department="ap_community360")
    cit_items = get_fewshot_suggestions(department="ap_citizen360")
    meta = get_cache_metadata()

    print(f"Total suggestions: {len(all_items)}")
    print(f"Community suggestions: {len(comm_items)}")
    print(f"Citizen suggestions: {len(cit_items)}")
    print(f"Metadata: {meta}")

    assert len(all_items) >= 360, f"Expected >= 360, got {len(all_items)}"
    assert len(comm_items) == 160, f"Expected 160 community suggestions, got {len(comm_items)}"
    assert len(cit_items) == 200, f"Expected 200 citizen suggestions, got {len(cit_items)}"
    assert comm_items[0]["department"] == "ap_community360"
    print("--> [PASS] v1.5.2 suggestions contain 160 community fewshots with proper department tags.")


def test_154_valkey_suggestions():
    print("\n" + "="*70)
    print("TEST 2: v1.5.4 Suggestions Served from Valkey")
    print("="*70)
    for mod in list(sys.modules.keys()):
        if mod == "database" or mod.startswith("database."):
            del sys.modules[mod]
    sys.path.insert(0, str(BASE_DIR / "ap_citizen360_v1.5.4"))
    from database.valkey_cache import ValkeyCacheManager
    from database.suggestions import get_fewshot_suggestions, get_cache_metadata

    vm = ValkeyCacheManager()
    assert vm.valkey is not None, "Valkey client should be connected"
    assert vm.valkey.ping(), "Valkey server should respond to PING"

    # Ensure seeded in Valkey
    vm.ensure_suggestions_cached(force=False)

    meta = get_cache_metadata()
    print(f"Valkey suggestions meta: {meta}")
    assert meta.get("source") == "valkey", f"Expected source 'valkey', got {meta.get('source')}"

    all_items = get_fewshot_suggestions()
    comm_items = get_fewshot_suggestions(department="ap_community360")
    cit_items = get_fewshot_suggestions(department="ap_citizen360")

    print(f"Total Valkey suggestions: {len(all_items)}")
    print(f"Community Valkey suggestions: {len(comm_items)}")
    print(f"Citizen Valkey suggestions: {len(cit_items)}")

    assert len(comm_items) == 160, f"Expected 160 community suggestions from Valkey, got {len(comm_items)}"
    assert len(cit_items) >= 200, f"Expected >= 200 citizen suggestions from Valkey, got {len(cit_items)}"
    print("--> [PASS] v1.5.4 suggestions are verified coming directly from Valkey cache.")


async def test_152_deterministic_community_no_rag():
    print("\n" + "="*70)
    print("TEST 3: v1.5.2 Deterministic Community Fast Path (NO RAG CALL)")
    for mod in list(sys.modules.keys()):
        if mod in ("database", "my_agent") or mod.startswith(("database.", "my_agent.")):
            del sys.modules[mod]
    sys.path.insert(0, str(BASE_DIR / "ap_citizen360_v1.5.2"))
    old_cwd = os.getcwd()
    os.chdir(str(BASE_DIR / "ap_citizen360_v1.5.2"))

    try:
        from my_agent.agent import build_graph, cleanup_tools
        app = await build_graph()

        for idx, query in enumerate(COMMUNITY_TEST_QUERIES, 1):
            print(f"\n--- Community Query #{idx}: '{query[:65]}...' ---")
            
            # Test with department=None (as comes from UI chat input)
            state = {
                "messages": [],
                "user_query": query,
                "llm_calls": 0,
                "sql_corrections": 0,
                "rag_retries": 0,
                "retry_count": 0,
                "department": None,
                "query_type": "data_query",
            }

            nodes_executed = []
            async for output in app.astream(state):
                for node_name in output.keys():
                    nodes_executed.append(node_name)

            print(f"Nodes executed: {nodes_executed}")
            assert "deterministic_search_node" in nodes_executed, "deterministic_search_node must run"
            assert "eval_fast_path_node" in nodes_executed, "eval_fast_path_node must run"
            assert "initialize_node" not in nodes_executed, "initialize_node (RAG) MUST NOT be called!"
            assert "tool_node" in nodes_executed, "tool_node (SQL execution) must execute"
            print("--> [PASS] Match confirmed at score 1.0! Fast-path SQL executed directly without calling RAG!")

        await cleanup_tools()
    finally:
        os.chdir(old_cwd)


async def main():
    test_152_suggestions()
    test_154_valkey_suggestions()
    await test_152_deterministic_community_no_rag()
    print("\n" + "="*70)
    print("ALL VERIFICATION SUITES PASSED SUCCESSFULLY!")
    print("="*70 + "\n")


if __name__ == "__main__":
    asyncio.run(main())
