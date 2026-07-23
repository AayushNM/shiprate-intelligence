import json
from agent.state import AgentState
from tools.shiprate_tools import calculate_surcharge

# Full US state name → 2-letter code lookup
# The agent uses this to auto-correct FORMAT_CORRECTION failures
STATE_NAME_TO_CODE = {
    "ALABAMA": "AL", "ALASKA": "AK", "ARIZONA": "AZ", "ARKANSAS": "AR",
    "CALIFORNIA": "CA", "COLORADO": "CO", "CONNECTICUT": "CT", "DELAWARE": "DE",
    "FLORIDA": "FL", "GEORGIA": "GA", "HAWAII": "HI", "IDAHO": "ID",
    "ILLINOIS": "IL", "INDIANA": "IN", "IOWA": "IA", "KANSAS": "KS",
    "KENTUCKY": "KY", "LOUISIANA": "LA", "MAINE": "ME", "MARYLAND": "MD",
    "MASSACHUSETTS": "MA", "MICHIGAN": "MI", "MINNESOTA": "MN", "MISSISSIPPI": "MS",
    "MISSOURI": "MO", "MONTANA": "MT", "NEBRASKA": "NE", "NEVADA": "NV",
    "NEW HAMPSHIRE": "NH", "NEW JERSEY": "NJ", "NEW MEXICO": "NM", "NEW YORK": "NY",
    "NORTH CAROLINA": "NC", "NORTH DAKOTA": "ND", "OHIO": "OH", "OKLAHOMA": "OK",
    "OREGON": "OR", "PENNSYLVANIA": "PA", "RHODE ISLAND": "RI", "SOUTH CAROLINA": "SC",
    "SOUTH DAKOTA": "SD", "TENNESSEE": "TN", "TEXAS": "TX", "UTAH": "UT",
    "VERMONT": "VT", "VIRGINIA": "VA", "WASHINGTON": "WA", "WEST VIRGINIA": "WV",
    "WISCONSIN": "WI", "WYOMING": "WY"
}


def normalize_state(value: str) -> str | None:
    """
    Try to normalize a state value to a 2-letter code.
    Returns None if we can't confidently map it.
    """
    v = value.strip().upper()
    if v in STATE_NAME_TO_CODE:
        return STATE_NAME_TO_CODE[v]
    if len(v) == 2 and v.isalpha():
        return v  # already a valid code format
    return None


def remediation_node(state: AgentState) -> dict:
    """
    Remediation Agent node.
    
    Tiered logic — confidence AND risk both matter:
      HIGH confidence (>=0.90) + LOW risk (FORMAT_CORRECTION)  → AUTO_RESOLVE
      HIGH confidence (>=0.90) + MEDIUM risk                   → SUGGESTED (human approves)
      MEDIUM confidence (0.70-0.89)                            → SUGGESTED
      LOW confidence (<0.70) or UNKNOWN                        → ESCALATED (handled in routing)
    
    For AUTO_RESOLVE: applies the fix and verifies it by calling the Java rating engine.
    For SUGGESTED: prepares the recommendation but does not execute.
    """
    score    = state.get("triage_score", 0.0)
    category = state.get("triage_category", "UNKNOWN")

    # Determine action
    if score >= 0.90 and category == "FORMAT_CORRECTION":
        action = "AUTO_RESOLVE"
    else:
        action = "SUGGESTED"

    notes_prefix = state.get("remediation_notes", "")

    try:
        payload = json.loads(state["raw_payload"])
        origin      = payload.get("origin", "")
        destination = payload.get("destination", "")
        weight      = payload.get("weight", 1.0)
        service     = payload.get("serviceType", "GROUND")

        # Attempt to fix the values
        fixed_origin      = normalize_state(origin)      or origin
        fixed_destination = normalize_state(destination) or destination

        if action == "AUTO_RESOLVE":
            # Verify the fix works by calling the Java rating engine live
            result = calculate_surcharge(
                origin=fixed_origin,
                destination=fixed_destination,
                weight=weight,
                service_type=service
            )
            remedy = (
                f"\n[REMEDIATION] Action: AUTO_RESOLVE. "
                f"Corrected origin '{origin}'→'{fixed_origin}', "
                f"destination '{destination}'→'{fixed_destination}'. "
                f"Verified with rating engine — finalCharge: ${result.get('finalCharge', 'N/A')}. "
                f"Shipment ID: {result.get('shipmentId', 'N/A')}."
            )
        else:
            remedy = (
                f"\n[REMEDIATION] Action: SUGGESTED. "
                f"Proposed correction: origin '{origin}'→'{fixed_origin}', "
                f"destination '{destination}'→'{fixed_destination}'. "
                f"Confidence {score:.0%} — awaiting human approval before executing."
            )

    except Exception as e:
        action = "SUGGESTED"
        remedy = f"\n[REMEDIATION] Could not apply fix automatically: {e}. Flagged for human review."

    return {
        "remediation_action": action,
        "remediation_notes":  notes_prefix + remedy,
    }