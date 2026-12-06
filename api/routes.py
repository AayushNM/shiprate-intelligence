import uuid
from fastapi import APIRouter, HTTPException
from tools.shiprate_tools import (
    get_open_failures,
    get_failure,
    update_failure_status
)
from agent.graph import build_graph, _checkpointer

router = APIRouter()


# ── Standard endpoints ─────────────────────────────────────────────────────────

@router.get("/health")
def health():
    return {"status": "ok", "service": "shiprate-intelligence"}


@router.get("/failures/open")
def list_open_failures():
    return get_open_failures()


@router.post("/triage/{failure_id}")
def run_triage(failure_id: str):
    """
    Full pipeline with no human approval step.
    Triage → Remediation (if confident enough) → Explanation → done.
    Use this endpoint when you want the system to handle everything automatically.
    """
    try:
        failure = get_failure(failure_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"Failure not found: {e}")

    initial_state = _build_initial_state(failure_id, failure)

    agent  = build_graph()
    result = agent.invoke(initial_state)

    action = result.get("remediation_action", "ESCALATED")
    status = _action_to_status(action)

    update_failure_status(
        failure_id=failure_id,
        status=status,
        remediation_notes=result.get("remediation_notes"),
        triage_score=result.get("triage_score")
    )

    return {
        "failure_id": failure_id,
        "category":   result.get("triage_category"),
        "confidence": result.get("triage_score"),
        "action":     action,
        "status":     status,
        "report":     result.get("final_report"),
        "error":      result.get("error"),
    }


# ── Human-in-the-loop endpoints ────────────────────────────────────────────────

@router.post("/triage/start/{failure_id}")
def start_triage_with_review(failure_id: str):
    """
    STEP 1 — Smart triage with automatic routing.

    Runs the Triage Agent, then decides the path based on the result:

      AUTO_RESOLVE (confidence >= 0.90 + FORMAT_CORRECTION)
        → resumes immediately, no human needed → REMEDIATED

      ESCALATED (confidence < 0.70 or UNKNOWN)
        → graph routes to explanation, skips remediation → ESCALATED

      SUGGESTED (everything else)
        → graph pauses before remediation, returns thread_id
        → call POST /triage/approve/{thread_id} to continue
        → call POST /triage/reject/{thread_id} to override
    """
    try:
        failure = get_failure(failure_id)
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"Failure not found: {e}")

    thread_id = str(uuid.uuid4())
    config    = {"configurable": {"thread_id": thread_id}}

    initial_state = _build_initial_state(failure_id, failure)

    # Always build with interrupt — LangGraph only fires the interrupt
    # if the graph is actually about to run the "remediation" node.
    # ESCALATED cases route to "explanation" and finish without pausing.
    agent = build_graph(with_interrupt=True)
    agent.invoke(initial_state, config=config)

    snapshot = agent.get_state(config)
    current  = snapshot.values
    score    = current.get("triage_score", 0.0)
    category = current.get("triage_category", "UNKNOWN")

    # ── Case 1: Graph ran to completion (ESCALATED — routed past remediation) ──
    if not snapshot.next:
        update_failure_status(
            failure_id=failure_id,
            status="ESCALATED",
            remediation_notes=current.get("remediation_notes"),
            triage_score=score
        )
        return {
            "thread_id":  None,
            "failure_id": failure_id,
            "category":   category,
            "confidence": score,
            "action":     "ESCALATED",
            "status":     "ESCALATED",
            "report":     current.get("final_report"),
            "message":    "Low confidence — automatically escalated for human handling."
        }

    # ── Case 2: Graph paused before remediation ────────────────────────────────

    if score >= 0.90 and category == "FORMAT_CORRECTION":
        # AUTO_RESOLVE — high confidence + low risk, resume without human
        result = agent.invoke(None, config=config)
        update_failure_status(
            failure_id=failure_id,
            status="REMEDIATED",
            remediation_notes=result.get("remediation_notes"),
            triage_score=result.get("triage_score")
        )
        return {
            "thread_id":  None,
            "failure_id": failure_id,
            "category":   category,
            "confidence": score,
            "action":     "AUTO_RESOLVE",
            "status":     "REMEDIATED",
            "report":     result.get("final_report"),
            "message":    "Auto-resolved. No human approval required."
        }

    # SUGGESTED — pause and return to human for review
    update_failure_status(
        failure_id=failure_id,
        status="TRIAGED",
        remediation_notes=current.get("remediation_notes"),
        triage_score=score
    )

    return {
        "thread_id":      thread_id,
        "failure_id":     failure_id,
        "category":       category,
        "confidence":     score,
        "notes":          current.get("remediation_notes"),
        "paused_at": list(snapshot.next),
        "action_required": "human_review",
        "instructions":   (
            f"Review the triage above. "
            f"Call POST /triage/approve/{thread_id} to proceed "
            f"or POST /triage/reject/{thread_id} to override."
        )
    }


@router.post("/triage/approve/{thread_id}")
def approve_and_resume(
    thread_id: str,
    override_category: str = None,
    override_notes:    str = None
):
    """
    STEP 2A — Human approves the triage result.

    Resumes the paused graph from the remediation node.

    Optional overrides — pass these query parameters to correct the AI's output
    before remediation runs:
      override_category — replace the triage category (e.g. FUZZY_MATCH → FORMAT_CORRECTION)
      override_notes    — append a human note to the remediation_notes field

    Leave both empty to accept the AI result as-is.

    Example with override:
      POST /triage/approve/abc123?override_category=FORMAT_CORRECTION&override_notes=Confirmed+CA
    """
    config = {"configurable": {"thread_id": thread_id}}
    agent  = build_graph(with_interrupt=True)

    snapshot = agent.get_state(config)
    if not snapshot or not snapshot.next:
        raise HTTPException(
            status_code=400,
            detail=(
                f"No paused graph found for thread_id {thread_id}. "
                f"Either it was already resumed or the server restarted "
                f"(MemorySaver does not persist across restarts)."
            )
        )

    # Build state overrides if the human corrected the AI's output
    state_update = {}
    if override_category:
        state_update["triage_category"] = override_category
        state_update["triage_score"]    = 1.0  # human override = full confidence
    if override_notes:
        existing = snapshot.values.get("remediation_notes", "")
        state_update["remediation_notes"] = (
            existing + f"\n[HUMAN OVERRIDE] {override_notes}"
        )

    # None → resume with existing state
    # dict → LangGraph merges overrides into state before running next node
    resume_input = state_update if state_update else None
    result = agent.invoke(resume_input, config=config)

    failure_id = result.get("failure_id")
    action     = result.get("remediation_action", "ESCALATED")
    # Only AUTO_RESOLVE actually executed a fix. SUGGESTED means a correction was
    # prepared but not applied, so it stays SUGGESTED and out of the REMEDIATED
    # pool that retrieval uses for few-shot examples.
    status = {"AUTO_RESOLVE": "REMEDIATED", "SUGGESTED": "SUGGESTED"}.get(action, "ESCALATED")

    if failure_id:
        update_failure_status(
            failure_id=failure_id,
            status=status,
            remediation_notes=result.get("remediation_notes"),
            triage_score=result.get("triage_score")
        )

    return {
        "thread_id":      thread_id,
        "failure_id":     failure_id,
        "human_overrode": bool(state_update),
        "action":         action,
        "status":         status,
        "report":         result.get("final_report"),
        "error":          result.get("error"),
    }


@router.post("/triage/reject/{thread_id}")
def reject_and_escalate(
    thread_id: str,
    reason: str = "Human reviewer rejected AI triage output"
):
    """
    STEP 2B — Human rejects the triage result.

    Discards the paused graph state and escalates the failure
    for full manual handling. The remediation node never runs.
    """
    config   = {"configurable": {"thread_id": thread_id}}
    agent    = build_graph(with_interrupt=True)
    snapshot = agent.get_state(config)

    if not snapshot:
        raise HTTPException(
            status_code=400,
            detail=f"No paused graph found for thread_id {thread_id}."
        )

    failure_id = snapshot.values.get("failure_id")

    if failure_id:
        update_failure_status(
            failure_id=failure_id,
            status="ESCALATED",
            remediation_notes=f"[REJECTED BY HUMAN] {reason}"
        )

    return {
        "thread_id":  thread_id,
        "failure_id": failure_id,
        "status":     "ESCALATED",
        "reason":     reason,
        "message":    "Failure escalated for manual handling. Remediation was not attempted."
    }


# ── Private helpers ────────────────────────────────────────────────────────────

def _build_initial_state(failure_id: str, failure: dict) -> dict:
    """Builds the initial LangGraph state from a Java API failure record."""
    return {
        "failure_id":         failure_id,
        "failure_type":       failure["failureType"],
        "failure_message":    failure["failureMessage"],
        "raw_payload":        failure["rawPayload"],
        "triage_score":       None,
        "triage_category":    None,
        "similar_cases":      None,
        "remediation_action": None,
        "remediation_notes":  None,
        "final_report":       None,
        "error":              None,
    }


def _action_to_status(action: str) -> str:
    """Maps the agent's internal action name to the Java API status string."""
    return {
        "AUTO_RESOLVE": "REMEDIATED",
        "SUGGESTED":    "SUGGESTED",
        "ESCALATED":    "ESCALATED",
    }.get(action, "ESCALATED")