"""Reconstructed Phase 3/4 direct graph, with explicit intent supplied by the caller."""
from langgraph.graph import END, START, StateGraph

from app.ai.contracts import SalesAgentState
from app.ai.workflow import SALES_INTENTS, _workflow_nodes, traced_node


def run_simple_workflow(state, cfg, db, actor, request_id, models, on_step, on_section, *,
                        on_context, knowledge_store=None):
    if not state.get("intent"):
        # The baseline handles a bound customer and an explicit visit request without a model router.
        if state.get("customer_id") and "拜访" in state["user_query"]:
            state = {**state, "intent": "visit_preparation"}
        else:
            from app.core.exceptions import fail

            fail(422, "INTENT_REQUIRED", "请选择工作流类型")
    nodes = _workflow_nodes(cfg, db, actor, request_id, models, on_step, on_section,
                            on_context=on_context, knowledge_store=knowledge_store, direct=True)
    graph = StateGraph(SalesAgentState)
    for name, action in nodes.items():
        if name != "classify_intent":
            graph.add_node(name, traced_node(name, action))
    graph.add_conditional_edges(
        START, lambda s: "retrieve_knowledge" if s["intent"] == "knowledge_qa" else "resolve_customer",
        ["retrieve_knowledge", "resolve_customer"],
    )
    graph.add_conditional_edges(
        "resolve_customer",
        lambda s: "finalize_response" if s.get("candidates") else
        "sales_workflow" if s["intent"] in SALES_INTENTS else "load_customer_context",
        ["finalize_response", "sales_workflow", "load_customer_context"],
    )
    graph.add_conditional_edges(
        "load_customer_context", lambda s: "retrieve_knowledge" if s["intent"] == "combined_query"
        else "prepare_context", ["retrieve_knowledge", "prepare_context"],
    )
    graph.add_edge("retrieve_knowledge", "prepare_context")
    graph.add_edge("prepare_context", "generate_answer")
    graph.add_edge("generate_answer", "validate_answer")
    graph.add_edge("validate_answer", "finalize_response")
    graph.add_edge("sales_workflow", "finalize_response")
    graph.add_edge("finalize_response", END)
    return graph.compile().invoke(state, config={"recursion_limit": 12})
