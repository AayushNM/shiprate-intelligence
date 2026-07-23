import os
import json
import re
import anthropic
from agent.state import AgentState
from rag.retriever import get_similar_failures


client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

# These become the few-shot examples in the prompt
FAILURE_CATEGORIES = {
    "FORMAT_CORRECTION": {
        "risk": "LOW",
        "description": "Input format is wrong but the correct value is unambiguous",
        "examples": "failureType=INVALID_ORIGIN_OR_DESTINATION with 'CALIFORNIA'→CA, 'new york'→NY, 'Texas'→TX"
    },
    "FUZZY_MATCH": {
        "risk": "MEDIUM",
        "description": "Input is ambiguous — multiple valid corrections exist, context required",
        "examples": "failureType=INVALID_ORIGIN_OR_DESTINATION with 'Cali' (CA or Colombia?), 'Geo' (GA or GE?)"
    },
    "RATE_NOT_FOUND": {
        "risk": "MEDIUM",
        "description": "Valid codes but no pricing rule exists for this route or service type",
        "examples": "failureType=RATE_NOT_FOUND with valid state codes but unsupported origin/destination/service combination"
    },
    "SURCHARGE_MISMATCH": {
        "risk": "HIGH",
        "description": "Rate calculated but result is unexpected — possible pricing logic or data error",
        "examples": "failureType=SURCHARGE_CALCULATION_ERROR where finalCharge is implausibly high or low for the weight"
    },
    "UNKNOWN": {
        "risk": "HIGH",
        "description": "Cannot classify — escalate to human review",
        "examples": "failureType=SYSTEM_ERROR, NullPointerException, database errors, unrecognized patterns"
    }
}


def triage_node(state: AgentState) -> dict:
    """
    Triage Agent node.
    Sends the failure to Claude with few-shot examples.
    Returns: triage_category, triage_score, remediation_notes.
    LangGraph merges the returned dict into the full state automatically.
    """

    # Build few-shot examples by formatting the categories dict into the prompt.
    # This is what makes it few-shot: we show Claude worked examples of
    # each category before asking it to classify the new one.
    category_guide = "\n\n".join([
        f"Category: {name}\n"
        f"Risk level: {info['risk']}\n"
        f"When to use: {info['description']}\n"
        f"Examples: {info['examples']}"
        for name, info in FAILURE_CATEGORIES.items()
    ])

    system_prompt = f"""You are a shipping rate failure triage system for an enterprise logistics platform.
Your job is to classify rating failures so they can be routed to the correct remediation path.

Here are the five categories you must choose from:

{category_guide}

You MUST respond with valid JSON only. No explanation, no markdown, no preamble.
Use exactly this structure:
{{
  "category": "<one of the 5 category names above>",
  "confidence": <float 0.0 to 1.0>,
  "risk_level": "<LOW | MEDIUM | HIGH>",
  "suggested_fix": "<concrete action to resolve this failure>",
  "reasoning": "<one sentence explaining your classification>"
}}"""

    # Retrieve similar past cases for context
    similar = get_similar_failures(state["failure_type"], limit=3)
    state["similar_cases"] = similar  # not strictly needed but good for debugging

    # Format them into the prompt if any exist
    context_block = ""
    if similar:
        examples = "\n\n".join([
            f"Past case (score {c['triageScore']}):\n"
            f"Message: {c['failureMessage']}\n"
            f"Resolution: {c['remediationNotes']}"
            for c in similar
        ])
        context_block = f"\n\nSimilar past cases that were successfully resolved:\n{examples}\n"

    # Then inject context_block into the user_message:
    user_message = (
        f"Classify this shipping rate failure:\n\n"
        f"Failure type: {state['failure_type']}\n"
        f"Error message: {state['failure_message']}\n"
        f"Original request payload: {state['raw_payload']}"
        f"{context_block}"   # empty string if no past cases exist
    )

    try:
        response = client.messages.create(
            model="claude-sonnet-4-6",   # fix model string too
            max_tokens=500,
            system=system_prompt,
            messages=[{"role": "user", "content": user_message}]
        )

        raw = response.content[0].text.strip()
        print(f"\n=== Claude raw response ===\n{raw}\n===========================\n")

        # Strip markdown code fences if Claude wrapped the JSON
        raw = re.sub(r'^```(?:json)?\s*', '', raw)
        raw = re.sub(r'\s*```$', '', raw)

        result = json.loads(raw)
        ...

        return {
            "triage_category":    result["category"],
            "triage_score":       result["confidence"],
            "remediation_notes":  (
                f"[TRIAGE] {result['reasoning']} "
                f"| Suggested fix: {result['suggested_fix']}"
            ),
            "error": None
        }

    except Exception as e:
        # If anything fails, route to UNKNOWN so a human handles it
        return {
            "triage_category": "UNKNOWN",
            "triage_score":    0.0,
            "error":           str(e)
        }