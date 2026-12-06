from agent.graph import route_after_triage


def test_high_confidence_goes_to_remediation():
    state = {"triage_score": 0.9, "triage_category": "FORMAT_CORRECTION"}
    assert route_after_triage(state) == "remediation"


def test_low_confidence_goes_to_explanation():
    state = {"triage_score": 0.5, "triage_category": "FORMAT_CORRECTION"}
    assert route_after_triage(state) == "explanation"


def test_unknown_category_goes_to_explanation():
    state = {"triage_score": 0.95, "triage_category": "UNKNOWN"}
    assert route_after_triage(state) == "explanation"
