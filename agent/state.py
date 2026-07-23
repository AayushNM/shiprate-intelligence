from typing import TypedDict, Optional

class AgentState(TypedDict):
    # Input — what triggered the triage run
    failure_id:          str
    failure_type:        str
    failure_message:     str
    raw_payload:         str

    # Triage Agent writes these
    triage_score:        Optional[float]
    triage_category:     Optional[str]
    similar_cases:       Optional[list]

    # Remediation Agent writes these
    remediation_action:  Optional[str]
    remediation_notes:   Optional[str]

    # Explanation Agent writes this
    final_report:        Optional[str]

    # Control flow
    error:               Optional[str]