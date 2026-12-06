import os
import anthropic
from agent.state import AgentState

client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))


def explanation_node(state: AgentState) -> dict:
    """
    Explanation Agent node — always runs last.
    
    Generates a plain-English report for the operations team.
    This is the human-in-the-loop gate: AUTO_RESOLVE means it's done,
    SUGGESTED means a human reads this report and approves,
    ESCALATED means a human reads this and handles it manually.
    """
    action = state.get("remediation_action", "ESCALATED")

    status_line = {
        "AUTO_RESOLVE": "The system has automatically applied the fix. No action required.",
        "SUGGESTED":    "A correction has been recommended but nothing has been executed. Operations must review and apply it manually.",
        "ESCALATED":    "The system could not remediate this failure. Human intervention required.",
    }.get(action, "Status unknown.")

    prompt = f"""You are writing a remediation report for a shipping operations manager.
Be direct, specific, and professional. Write 3-4 sentences only. No bullet points.
Do not say a fix is staged, applied or ready for execution unless the action taken is AUTO_RESOLVE.

Failure:
- Type: {state['failure_type']}
- Message: {state['failure_message']}
- Original payload: {state['raw_payload']}

System findings:
- Triage category: {state.get('triage_category')}
- Confidence: {state.get('triage_score', 0):.0%}
- Action taken: {action}
- {status_line}

Technical notes: {state.get('remediation_notes', 'None')}

Write the report now:"""

    try:
        response = client.messages.create(
            model="claude-sonnet-4-6",
            max_tokens=300,
            messages=[{"role": "user", "content": prompt}]
        )
        report = response.content[0].text.strip()

    except Exception as e:
        report = (
            f"Report generation failed: {e}. "
            f"Manual review required for failure {state['failure_id']}."
        )

    return {"final_report": report}