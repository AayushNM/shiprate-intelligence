# rag/retriever.py
import os
import httpx
from dotenv import load_dotenv

load_dotenv()

JAVA_API = os.getenv("SHIPRATE_API_URL", "http://localhost:8080")
client   = httpx.Client(base_url=JAVA_API, timeout=10.0)


def get_similar_failures(failure_type: str, limit: int = 3) -> list:
    """
    Retrieves past failures of the same type that were successfully remediated.
    Passed to the Triage Agent as few-shot context examples.

    Production version: pgvector semantic search over failure embeddings.
    Current version: exact failure_type match filtered to REMEDIATED status.
    Both are RAG — retrieve relevant context, augment the generation.
    The retrieval strategy is what differs.
    """
    from tools.shiprate_tools import get_jwt_token

    token    = get_jwt_token()
    response = client.get(
        "/api/failures",
        params={"status": "REMEDIATED"},
        headers={"Authorization": f"Bearer {token}"}
    )
    response.raise_for_status()
    all_remediated = response.json()

    # Filter to same failure type, return most recent up to limit
    similar = [
        {
            "failureType":      f.get("failureType"),
            "failureMessage":   f.get("failureMessage"),
            "remediationNotes": f.get("remediationNotes"),
            "triageScore":      f.get("triageScore"),
        }
        for f in all_remediated
        if f.get("failureType") == failure_type
    ][:limit]

    return similar