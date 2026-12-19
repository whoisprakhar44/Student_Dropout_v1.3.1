"""
agent.py
--------
Constructs and compiles the LangGraph agent.

Graph flow:
  START -> intent_node -> initialize_node -> tool_node -> llm_node â†” tool_node -> verify_node -> END
                                                                      v (RETRY)
                                                                   llm_node (re-generate SQL)

intent_node classifies the user query and enriches state with:
  - intent: classified label (e.g. "student_risk_list")
  - department_scope: relevant YAML departments (e.g. ["ap_citizen360"])
  - query_type: "data_query" | "document_query" | "hybrid" | "greeting"
"""
import os
import asyncio
import json
import logging
from typing import Any, Literal

logger = logging.getLogger("app")

IMPALA_HOST = os.getenv("IMPALA_HOST") or os.getenv("HIVE_HOST", "dl-dev-cl-dn05.datalake-dev.local")
IMPALA_PORT = os.getenv("IMPALA_PORT") or os.getenv("HIVE_PORT", "21050")

try:
    from production_logger import set_current_user
except ImportError:
    def set_current_user(u: Any) -> None:
        pass

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, START, StateGraph

from my_agent.utils.nodes import (
    build_tool_node, initialize_node, intent_node, llm_node, verify_node,
    route_node, doc_search_node, synthesize_node, greeting_node,
    deterministic_search_node, eval_fast_path_node, summarization_node,
    valkey_cache_check_node
)
from my_agent.utils.state import AgentState
from my_agent.utils.tools import cleanup_tools, init_tools


def after_valkey_cache_check(state: AgentState) -> Literal["tool_node", "intent_node"]:
    if state.get("fast_sql"):
        return "tool_node"
    return "intent_node"


def should_continue(state: AgentState) -> Literal["tool_node", "verify_node", "__end__"]:
    """
    After llm_node:
    - If the LLM emitted tool calls -> run the tools.
    - If verified is True (verify_node already confirmed the answer) -> stop.
    - Otherwise -> stop (no tool calls and not yet verified means a plain answer).
    """
    last_message = state["messages"][-1]
    if getattr(last_message, "tool_calls", None):
        return "tool_node"
    return END


def after_tool_node(state: AgentState) -> Literal["verify_node", "summarization_node", "llm_node", "synthesize_node", "eval_fast_path_node"]:
    """
    After tool_node executes:
    - If the tool was search_exact_fewshot -> go to eval_fast_path_node.
    - If the tool was execute_sql:
        - SUCCESS -> summarization_node directly (no verify needed, results are real data).
        - FAILURE -> verify_node for targeted RAG re-retrieval and SQL rewrite.
    - If the tool was search_documents -> go to synthesize_node.
    - Otherwise (schema retrieval) -> go back to llm_node to generate SQL.
    """
    last_ai_message = None
    for msg in reversed(state.get("messages", [])):
        if isinstance(msg, AIMessage) or getattr(msg, "__class__", None).__name__ == "AIMessage":
            last_ai_message = msg
            break

    if last_ai_message and getattr(last_ai_message, "tool_calls", None):
        tool_names = [tc["name"] for tc in last_ai_message.tool_calls]
        if "search_exact_fewshot" in tool_names:
            return "eval_fast_path_node"
        if "execute_sql" in tool_names:
            # Peek at the most recent ToolMessage to check execution outcome.
            # execute_sql returns {"status": "error", ...} on failure; anything
            # else (columns + rows) means the query ran successfully.
            for msg in reversed(state.get("messages", [])):
                if getattr(msg, "type", None) == "tool" or msg.__class__.__name__ == "ToolMessage":
                    try:
                        import json as _json
                        content = msg.content
                        if isinstance(content, list):
                            # Some ToolMessage implementations wrap content in a list
                            content = content[0].get("text", "") if content else ""
                        payload = _json.loads(content)
                        if payload.get("status") == "error":
                            return "verify_node"   # SQL failed -> error recovery loop
                        rows = payload.get("rows") or []
                        if not rows and state.get("verify_calls", 0) < 2:
                            return "verify_node"   # 0 rows -> verify WHERE filter values against live DB
                        return "summarization_node"  # SQL succeeded with rows -> summarize directly
                    except Exception:
                        break  # Can't parse -> fall back to verify_node below
            return "verify_node"
        if "get_column_values" in tool_names:
            return "llm_node"
        if "search_documents" in tool_names:
            return "synthesize_node"

    return "llm_node"



def after_eval_fast_path(state: AgentState) -> Literal["tool_node", "initialize_node"]:
    if state.get("fast_sql"):
        return "tool_node"
    return "initialize_node"


def after_verify_node(state: AgentState) -> Literal["llm_node", "tool_node", "summarization_node"]:
    """
    After verify_node:
    - CORRECT (verified=True) -> summarization_node to summarize the result.
    - RETRY with forced tool call (verified=False, last message has tool_calls) ->
        go to tool_node to execute the pending tool (e.g. forced RAG re-retrieval).
    - RETRY plain correction (verified=False) -> loop back to llm_node.
    """
    if state.get("verified", False):
        return "summarization_node"
    # If verify_node emitted a forced tool call (e.g. RAG re-retrieval on SQL error),
    # route directly to tool_node to execute it rather than passing through llm_node.
    last_message = state["messages"][-1]
    if getattr(last_message, "tool_calls", None):
        return "tool_node"
    return "llm_node"


async def build_graph():
    """
    Initialises MCP tools, builds the graph, compiles, and returns it.
    Call once at application startup.
    """
    await init_tools()
    _base_tool_node = build_tool_node()
    
    import time
    from datetime import datetime, timezone

    def _build_step_entry(node_name: str, state: AgentState, res: Any, duration_ms: float) -> dict:
        timestamp = datetime.now(timezone.utc).isoformat()
        res_dict = res if isinstance(res, dict) else {}
        status = "completed"
        icon = "⚡"
        title = node_name.replace("_", " ").title()
        decision = ""
        inputs = {}
        outputs = {}

        if node_name == "valkey_cache_check_node":
            icon = "⚡"
            title = "Valkey / Milvus Semantic Cache Lookup"
            has_fast = bool(res_dict.get("fast_sql") or state.get("fast_sql"))
            inputs = {
                "question": state.get("user_query", ""),
                "layer": state.get("layer", "curated"),
                "department": state.get("department", "ap_citizen360")
            }
            if has_fast:
                status = "cache_hit"
                decision = "Cache HIT: Retrieved verified exact match or high-confidence semantic SQL from cache. Bypassing LLM generation."
                outputs = {"cache_hit": True, "fast_sql": res_dict.get("fast_sql") or state.get("fast_sql")}
            else:
                decision = "Cache MISS: Query similarity below hit threshold or force miss enabled. Routing to Intent Classification."
                outputs = {"cache_hit": False}

        elif node_name == "intent_node":
            icon = "🧠"
            title = "Query Intent & Domain Routing"
            intent = res_dict.get("intent") or state.get("intent", "data_query")
            scope = res_dict.get("department_scope") or state.get("department_scope", [])
            entities = res_dict.get("entities") or state.get("entities", {})
            query_type = res_dict.get("query_type", "data_query")
            inputs = {"query": state.get("user_query", "")}
            decision = f"Classified intent as '{intent}' ({query_type}). Scope: {scope}. Extracted entities: {entities}. Routing to initialization."
            outputs = {"intent": intent, "query_type": query_type, "department_scope": scope, "entities": entities}

        elif node_name == "initialize_node":
            icon = "📝‹"
            title = "Context & Few-Shot Initialization"
            inputs = {"layer": state.get("layer"), "department": state.get("department")}
            decision = "Initialized session context and prepared tool call to query exact few-shot exemplar catalog."
            outputs = {"queued_tool": "search_exact_fewshot"}

        elif node_name == "eval_fast_path_node":
            icon = "🎯"
            title = "Fast-Path Validation"
            has_fast = bool(res_dict.get("fast_sql") or state.get("fast_sql"))
            if has_fast:
                status = "cache_hit"
                decision = "Fast-Path SQL matched from verified few-shot exemplar. Executing query directly on database."
                outputs = {"fast_path_matched": True, "fast_sql": res_dict.get("fast_sql")}
            else:
                decision = "No exact few-shot exemplar matched. Routing to Dynamic Schema RAG retrieval."
                outputs = {"fast_path_matched": False}

        elif node_name == "llm_node":
            icon = "🤖"
            title = "LLM SQL Query Synthesis"
            messages = res_dict.get("messages", []) if isinstance(res_dict, dict) else []
            last_m = messages[-1] if messages else None
            tool_calls = getattr(last_m, "tool_calls", None) or []
            tc_names = [tc.get("name") for tc in tool_calls]
            decision = f"Synthesized SQL candidate query and generated tool calls: {tc_names}." if tc_names else "Synthesized direct textual response without tool calls."
            outputs = {"tool_calls": tc_names, "llm_calls": state.get("llm_calls", 0) + 1}

        elif node_name == "verify_node":
            icon = "🛡️"
            title = "SQL Verification & Safety Guard"
            verified = res_dict.get("verified", state.get("verified", False))
            if verified:
                decision = "Verification PASSED: SQL query confirmed valid, syntax validated, and safe for execution."
                outputs = {"verified": True}
            else:
                status = "retry"
                decision = "Verification detected retry condition: re-evaluating RAG retrieval or SQL syntax correction."
                outputs = {"verified": False}

        elif node_name == "summarization_node":
            icon = "📝"
            title = "Executive Summary & Result Formatting"
            decision = "Formatted final tabular result dataset and synthesized natural-language executive summary."
            outputs = {"formatted": True}

        elif node_name == "greeting_node":
            icon = "👋"
            title = "Conversational Greeting"
            decision = "Recognized greeting query intent. Generated friendly welcome response and query guidelines."
            outputs = {"intent": "greeting"}

        elif node_name == "doc_search_node":
            icon = "📝š"
            title = "Administrative Document Search"
            decision = "Dispatched search_documents tool to search policy guidelines and government orders."
            outputs = {"queued_tool": "search_documents"}

        elif node_name == "synthesize_node":
            icon = "📝"
            title = "Document Passages Synthesis"
            decision = "Synthesized answers from retrieved administrative document passages."
            outputs = {"synthesized": True}

        elif node_name == "deterministic_search_node":
            icon = "🔍"
            title = "Deterministic Exact Match Search"
            decision = "Executing deterministic pattern search across column lookup dictionaries."
            outputs = {"pattern_search": True}

        else:
            title = node_name.replace("_", " ").title()
            decision = f"Executed node {node_name}."

        return {
            "node_id": node_name,
            "name": title,
            "icon": icon,
            "status": status,
            "duration_ms": duration_ms,
            "timestamp": timestamp,
            "decision": decision,
            "inputs": inputs,
            "outputs": outputs,
        }

    def make_traced_node(node_name: str, node_func):
        async def _traced_node(state: AgentState):
            t0 = time.perf_counter()
            if asyncio.iscoroutinefunction(node_func):
                res = await node_func(state)
            else:
                res = node_func(state)
            duration_ms = round((time.perf_counter() - t0) * 1000, 2)
            step_entry = _build_step_entry(node_name, state, res, duration_ms)
            if isinstance(res, dict):
                existing_trace = res.get("trace_steps") or []
                res["trace_steps"] = existing_trace + [step_entry]
            return res
        return _traced_node

    async def wrapped_tool_node(state: AgentState):
        if state.get("username"):
            set_current_user(state["username"])
        t0 = time.perf_counter()
        messages = state.get("messages", [])
        last_msg = messages[-1] if messages else None
        tool_calls = getattr(last_msg, "tool_calls", None) or []
        
        # Log tool invocations & retrieval starts
        tool_desc_list = []
        for tc in tool_calls:
            name = tc.get("name", "unknown")
            args = tc.get("args", {})
            if name == "execute_sql":
                sql_preview = (args.get("sql") or args.get("query") or "").strip().replace("\n", " ")
                if not sql_preview:
                    logger.warning("⚠️  [TOOL INVOKE] execute_sql called with EMPTY SQL query! Args: %s", args)
                logger.info(f"⚙️  [TOOL INVOKE] execute_sql | Impala: {IMPALA_HOST}:{IMPALA_PORT} | SQL: {sql_preview}")
                tool_desc_list.append(f"execute_sql on Impala cluster ({IMPALA_HOST}:{IMPALA_PORT})")
            elif name in ("retrive_schema_rag", "search_documents"):
                query = args.get("query", "")
                top_k = args.get("top_k", 6)
                logger.info(f"🔍 [RETRIEVAL START] {name} | Query: '{query}' | top_k={top_k}")
                tool_desc_list.append(f"{name} (query='{query}', top_k={top_k})")
            elif name == "search_exact_fewshot":
                query = args.get("query", "")
                logger.info(f"🎯 [RETRIEVAL START] search_exact_fewshot | Query: '{query}'")
                tool_desc_list.append(f"search_exact_fewshot (query='{query}')")
            elif name == "get_column_values":
                tbl = args.get("table", "")
                col = args.get("column", "")
                pat = args.get("pattern", "")
                pat_str = f" | Pattern: '{pat}'" if pat else ""
                logger.info(f"⚙️  [TOOL INVOKE] get_column_values | Table: {tbl} | Column: {col}{pat_str}")
                tool_desc_list.append(f"get_column_values ({tbl}.{col})")
            else:
                args_str = json.dumps(args, default=str)
                logger.info(f"⚙️  [TOOL INVOKE] {name} | Args: {args_str}")
                tool_desc_list.append(name)

        result = await _base_tool_node.ainvoke(state)
        duration_ms = (time.perf_counter() - t0) * 1000
        exec_time = state.get("exec_time", 0.0) + (duration_ms / 1000.0)

        # Log tool completion outcomes, row counts, and retrieval results
        new_msgs = result.get("messages", []) if isinstance(result, dict) else []
        outcome_desc = ""
        tool_status = "completed"
        for tm in new_msgs:
            tool_name = getattr(tm, "name", "") or "tool"
            raw_content = getattr(tm, "content", "")
            if isinstance(raw_content, list):
                if raw_content:
                    first = raw_content[0]
                    if isinstance(first, dict):
                        raw_content = first.get("text", "")
                    elif hasattr(first, "text"):
                        raw_content = getattr(first, "text", "")
                    elif hasattr(first, "content"):
                        raw_content = getattr(first, "content", "")
                    else:
                        raw_content = str(first)
                else:
                    raw_content = ""
            elif hasattr(raw_content, "text"):
                raw_content = getattr(raw_content, "text", "")
            elif hasattr(raw_content, "content"):
                raw_content = getattr(raw_content, "content", "")

            if tool_name == "execute_sql":
                try:
                    payload = json.loads(raw_content)
                    if isinstance(payload, dict) and payload.get("status") == "error":
                        err_msg = payload.get("error_msg") or payload.get("error_type") or "SQL error"
                        tool_status = "failed"
                        outcome_desc = f"SQL execution failed: {err_msg}"
                        logger.warning(f"⚠️ [TOOL ERROR] execute_sql | Impala: {IMPALA_HOST}:{IMPALA_PORT} | duration={duration_ms:.2f}ms | Error: {err_msg}")
                    else:
                        rows = payload if isinstance(payload, list) else payload.get("rows", []) if isinstance(payload, dict) else []
                        row_cnt = len(rows) if isinstance(rows, list) else 0
                        outcome_desc = f"SQL executed successfully on Impala ({IMPALA_HOST}:{IMPALA_PORT}). Rows returned: {row_cnt} in {duration_ms:.2f}ms."
                        logger.info(f"✅ [TOOL COMPLETED] execute_sql | Impala: {IMPALA_HOST}:{IMPALA_PORT} | duration={duration_ms:.2f}ms | Rows returned: {row_cnt}")
                except Exception:
                    outcome_desc = f"SQL executed on Impala in {duration_ms:.2f}ms."
                    logger.info(f"✅ [TOOL COMPLETED] execute_sql | Impala: {IMPALA_HOST}:{IMPALA_PORT} | duration={duration_ms:.2f}ms")
            elif tool_name in ("retrive_schema_rag", "search_documents"):
                try:
                    payload = json.loads(raw_content)
                    cnt = len(payload) if isinstance(payload, list) else len(payload.get("results", [])) if isinstance(payload, dict) else 1
                    outcome_desc = f"Retrieved {cnt} relevant schema/document matches in {duration_ms:.2f}ms."
                    logger.info(f"🔍 [RETRIEVAL COMPLETED] {tool_name} | duration={duration_ms:.2f}ms | Retrieved {cnt} schema/doc match(es)")
                except Exception:
                    outcome_desc = f"Completed {tool_name} in {duration_ms:.2f}ms."
                    logger.info(f"🔍 [RETRIEVAL COMPLETED] {tool_name} | duration={duration_ms:.2f}ms")
            elif tool_name == "search_exact_fewshot":
                try:
                    payload = json.loads(raw_content)
                    match_found = bool(payload) and payload.get("status") != "not_found"
                    status_text = "Found exact template match" if match_found else "No exact match in fewshot catalog"
                    outcome_desc = f"{status_text} in {duration_ms:.2f}ms."
                    logger.info(f"🎯 [RETRIEVAL COMPLETED] search_exact_fewshot | duration={duration_ms:.2f}ms | Status: {status_text}")
                except Exception:
                    outcome_desc = f"search_exact_fewshot finished in {duration_ms:.2f}ms."
                    logger.info(f"🎯 [RETRIEVAL COMPLETED] search_exact_fewshot | duration={duration_ms:.2f}ms")
            else:
                outcome_desc = f"Completed {tool_name} in {duration_ms:.2f}ms."
                logger.info(f"✅ [TOOL COMPLETED] {tool_name} | duration={duration_ms:.2f}ms")

        # Record step entry for tool_node
        tool_step = {
            "node_id": "tool_node",
            "name": "Database & RAG Tool Execution",
            "icon": "📝Š" if any("execute_sql" in d for d in tool_desc_list) else "🔍",
            "status": tool_status,
            "duration_ms": round(duration_ms, 2),
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "decision": outcome_desc or f"Executed tools: {', '.join(tool_desc_list)}.",
            "inputs": {"tool_calls": tool_desc_list},
            "outputs": {"completed": True, "status": tool_status},
        }

        if isinstance(result, dict):
            result["exec_time"] = exec_time
            existing_trace = result.get("trace_steps") or []
            result["trace_steps"] = existing_trace + [tool_step]
        return result

    builder = StateGraph(AgentState)
    builder.add_node("valkey_cache_check_node", make_traced_node("valkey_cache_check_node", valkey_cache_check_node))
    builder.add_node("intent_node",      make_traced_node("intent_node", intent_node))
    builder.add_node("initialize_node",  make_traced_node("initialize_node", initialize_node))
    builder.add_node("llm_node",         make_traced_node("llm_node", llm_node))
    builder.add_node("tool_node",        wrapped_tool_node)
    builder.add_node("verify_node",      make_traced_node("verify_node", verify_node))
    builder.add_node("doc_search_node",  make_traced_node("doc_search_node", doc_search_node))
    builder.add_node("synthesize_node",  make_traced_node("synthesize_node", synthesize_node))
    builder.add_node("greeting_node",    make_traced_node("greeting_node", greeting_node))
    builder.add_node("deterministic_search_node", make_traced_node("deterministic_search_node", deterministic_search_node))
    builder.add_node("eval_fast_path_node",       make_traced_node("eval_fast_path_node", eval_fast_path_node))
    builder.add_node("summarization_node",        make_traced_node("summarization_node", summarization_node))

    # Cache check -> Intent classification or Tool execution
    builder.add_edge(START, "valkey_cache_check_node")
    builder.add_conditional_edges(
        "valkey_cache_check_node",
        after_valkey_cache_check,
        ["tool_node", "intent_node"]
    )
    
    builder.add_conditional_edges(
        "intent_node",
        route_node,
        ["initialize_node", "doc_search_node", "deterministic_search_node", "greeting_node", END],
    )
    
    builder.add_edge("initialize_node", "tool_node")
    builder.add_edge("doc_search_node", "tool_node")
    builder.add_edge("deterministic_search_node", "tool_node")
    builder.add_edge("greeting_node", END)

    # llm_node -> tool_node (tool call) or END (plain answer)
    builder.add_conditional_edges(
        "llm_node",
        should_continue,
        ["tool_node", END],
    )

    # tool_node goes to verify_node, summarization_node (fast path), synthesize_node,
    # eval_fast_path_node, or llm_node
    builder.add_conditional_edges(
        "tool_node",
        after_tool_node,
        ["verify_node", "summarization_node", "llm_node", "synthesize_node", "eval_fast_path_node"],
    )

    # eval_fast_path_node goes to tool_node (if match) or initialize_node (fallback)
    builder.add_conditional_edges(
        "eval_fast_path_node",
        after_eval_fast_path,
        ["tool_node", "initialize_node"],
    )

    # verify_node -> summarization_node (correct) or llm_node (retry plain) or tool_node (retry with forced tool call)
    builder.add_conditional_edges(
        "verify_node",
        after_verify_node,
        ["llm_node", "tool_node", "summarization_node"],
    )
    
    builder.add_edge("synthesize_node", END)
    builder.add_edge("summarization_node", END)

    graph = builder.compile()
    logger.info("Agent graph compiled successfully.")
    return graph


async def main():
    graph = await build_graph()
    user_query = "List dropout students from AAY ration-card households in Anantapur in 2025-26."
    result = await graph.ainvoke(
        {
            "user_query": user_query,
            "messages": [HumanMessage(content=user_query)],
            "retrieved_context": [],
            "llm_calls": 0,
            "rag_calls": 0,
            "verify_calls": 0,
            "verified": False,
            # intent_node will populate these at runtime:
            "intent": None,
            "department_scope": None,
            "entities": None,
        }
    )

    logger.info("\n" + "=" * 60 + "\nCONVERSATION TRACE\n" + "=" * 60)
    for message in result["messages"]:
        logger.info("[TRACE] %s: %s", type(message).__name__, getattr(message, "content", str(message)))
    logger.info(
        "LLM calls made: %d | Verify loops: %d | Verified: %s | Intent: %s | Dept scope: %s | Entities: %s",
        result['llm_calls'], result['verify_calls'], result['verified'],
        result.get('intent', 'N/A'), result.get('department_scope', 'N/A'), result.get('entities', 'N/A')
    )

    await cleanup_tools()


if __name__ == "__main__":
    asyncio.run(main())