import operator
from typing import List, Dict, Any
from typing_extensions import Annotated, NotRequired, TypedDict
from langchain_core.messages import AnyMessage


class AgentState(TypedDict):
    # Original user query
    user_query: str

    # Username of requester for logging correlation
    username: NotRequired[str | None]

    # Active schema layer and department
    layer: NotRequired[str | None]
    department: NotRequired[str | None]


    # Whether the user has permission to see PII columns in query results.
    # Resolved once at request entry via RBAC check_user_privilege("pii_access").
    # When False, PII columns are masked with "***" before the LLM summarizes.
    pii_access: NotRequired[bool]

    # Context chunks returned by RAG MCP server
    retrieved_context: List[Dict[str, Any]]

    # Full conversation / tool-call message history
    messages: Annotated[List[AnyMessage], operator.add]

    # Detailed execution trace steps recorded across all visited nodes for stepper UI
    trace_steps: NotRequired[Annotated[List[Dict[str, Any]], operator.add]]

    # Tracks how many times the LLM has been invoked
    llm_calls: int

    # Tracks how many RAG (retrive_schema_rag) calls have been made
    rag_calls: int

    # Set when a template SQL fast-path is used (skip extra LLM turns)
    fast_sql: NotRequired[str | None]

    gen_time: NotRequired[float]
    exec_time: NotRequired[float]

    # Tracks how many verification rounds have run (max 5)
    verify_calls: int

    # True once the LLM confirms the SQL result is correct
    verified: bool

    # ── Intent node additions ─────────────────────────────────────────────────

    # Classified intent label (e.g. "student_risk_list", "school_hotspot")
    intent: NotRequired[str | None]

    # Department scope derived from YAML 'department' field
    # e.g. ["school", "canonicalmodel"] — drives RAG query enrichment
    department_scope: NotRequired[List[str] | None]

    # Extracted entities: district_name, academic_year, current_grade, social_category
    entities: NotRequired[Dict[str, str] | None]

    # ── Document routing additions ────────────────────────────────────────────

    # Query routing classification set by intent_node:
    #   "data_query"     → SQL path only (existing pipeline)
    #   "document_query" → Document RAG + LLM synthesis path
    #   "hybrid"         → Both paths (SQL + document context)
    query_type: NotRequired[str | None]

    # Formatted document passages returned by search_documents MCP tool.
    # Stored here so synthesize_node can read them from state directly.
    doc_context: NotRequired[str | None]

    # List of source filenames cited in the document answer (for UI display)
    doc_sources: NotRequired[List[str] | None]

    # True if input query has already passed content guardrail checks at the API gateway
    guardrail_verified: NotRequired[bool]
