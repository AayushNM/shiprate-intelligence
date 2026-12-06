import os
import httpx
from cachetools import TTLCache
from dotenv import load_dotenv

load_dotenv()

JAVA_API = os.getenv("SHIPRATE_API_URL", "http://localhost:8080")

client = httpx.Client(base_url=JAVA_API, timeout=10.0)

# The Java API issues 24h tokens. Cache one for an hour so each tool call
# doesn't trigger a fresh login. TTLCache isn't thread-safe, so two concurrent
# requests may occasionally both log in, which is harmless.
_token_cache = TTLCache(maxsize=1, ttl=3600)


def get_jwt_token() -> str:
    token = _token_cache.get("token")
    if token:
        return token
    response = client.post("/auth/login", json={
        "username": os.getenv("SHIPRATE_API_USERNAME"),
        "password": os.getenv("SHIPRATE_API_PASSWORD")
    })
    response.raise_for_status()
    token = response.json()["token"]
    _token_cache["token"] = token
    return token


def get_open_failures() -> list:
    token = get_jwt_token()
    response = client.get(
        "/api/failures",
        params={"status": "OPEN"},
        headers={"Authorization": f"Bearer {token}"}
    )
    response.raise_for_status()
    return response.json()


def get_failure(failure_id: str) -> dict:
    token = get_jwt_token()
    response = client.get(
        f"/api/failures/{failure_id}",
        headers={"Authorization": f"Bearer {token}"}
    )
    response.raise_for_status()
    return response.json()


def update_failure_status(
    failure_id: str,
    status: str,
    remediation_notes: str = None,
    triage_score: float = None
) -> dict:
    token = get_jwt_token()
    params = {"status": status}
    if remediation_notes:
        params["remediationNotes"] = remediation_notes
    if triage_score:
        params["triageScore"] = triage_score

    response = client.patch(
        f"/api/failures/{failure_id}/status",
        params=params,
        headers={"Authorization": f"Bearer {token}"}
    )
    response.raise_for_status()
    return response.json()


def calculate_surcharge(
    origin: str,
    destination: str,
    weight: float,
    service_type: str
) -> dict:
    token = get_jwt_token()
    response = client.post(
        "/api/surcharge/calculate",
        json={
            "origin": origin,
            "destination": destination,
            "weight": weight,
            "serviceType": service_type
        },
        headers={"Authorization": f"Bearer {token}"}
    )
    response.raise_for_status()
    return response.json()