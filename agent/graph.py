from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver
from agent.state import AgentState
from agent.nodes.triage import triage_node
from agent.nodes.remediation import remediation_node
from agent.nodes.explanation import explanation_node

# Module-level checkpointer — must be the SAME instance across both calls
# so the thread_id resolves correctly on resume.
# In production, swap MemorySaver for SqliteSaver or PostgresSaver.
_checkpointer = MemorySaver()


def route_after_triage(state: AgentState) -> str:
    score    = state.get("triage_score", 0.0)
    category = state.get("triage_category", "UNKNOWN")
    if score < 0.70 or category == "UNKNOWN":
        return "explanation"
    return "remediation"


def build_graph(with_interrupt: bool = False):
    """
    with_interrupt=False  → full pipeline, no pause (existing behaviour)
    with_interrupt=True   → pauses before remediation, waits for human approval
    """
    graph = StateGraph(AgentState)
    graph.add_node("triage",      triage_node)
    graph.add_node("remediation", remediation_node)
    graph.add_node("explanation", explanation_node)
    graph.set_entry_point("triage")
    graph.add_conditional_edges(
        "triage",
        route_after_triage,
        {"remediation": "remediation", "explanation": "explanation"}
    )
    graph.add_edge("remediation", "explanation")
    graph.add_edge("explanation", END)

    if with_interrupt:
        return graph.compile(
            checkpointer=_checkpointer,
            interrupt_before=["remediation"]  # pause here, wait for human
        )
    return graph.compile()