"""Shared login helpers for API tests. This module does not import the app."""

import uuid

from fastapi.testclient import TestClient


def register_user(
    client: TestClient,
    name: str,
    email: str | None = None,
    password: str = "correct-horse-1",
) -> dict[str, str]:
    """Register a human and return the CSRF token from the response body."""
    if email is None:
        email = f"user-{uuid.uuid4()}@example.com"
    response = client.post(
        "/auth/register",
        json={"email": email, "name": name, "password": password},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {
        "email": email,
        "password": password,
        "name": name,
        "csrf_token": body["csrf_token"],
        "user_id": body["user"]["id"],
    }


def csrf_headers(token: str) -> dict[str, str]:
    return {"X-CSRF-Token": token}


def bearer(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}"}
