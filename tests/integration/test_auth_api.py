"""
Integration tests — authentication API endpoints.

Covers: registration, login, /me, duplicate email, bad credentials,
invalid token, expired/missing token.
"""

from __future__ import annotations

import uuid
import pytest
from fastapi.testclient import TestClient


def _email() -> str:
    return f"auth_{uuid.uuid4().hex[:8]}@example.com"


VALID_PW = "Secure#Test9!"


# ===========================================================================
# REGISTRATION
# ===========================================================================

class TestRegistration:

    def test_register_success(self, client: TestClient):
        resp = client.post("/api/v1/auth/register", json={
            "full_name": "Jane Doe",
            "email": _email(),
            "password": VALID_PW,
        })
        assert resp.status_code == 200
        data = resp.json()
        assert "id" in data
        assert "email" in data
        assert "hashed_password" not in data  # never expose hash

    def test_register_returns_user_fields(self, client: TestClient):
        resp = client.post("/api/v1/auth/register", json={
            "full_name": "John Smith",
            "email": _email(),
            "password": VALID_PW,
        })
        data = resp.json()
        assert data["full_name"] == "John Smith"
        assert data["is_active"] is True

    def test_duplicate_email_rejected(self, client: TestClient):
        email = _email()
        payload = {"full_name": "User", "email": email, "password": VALID_PW}
        client.post("/api/v1/auth/register", json=payload)
        resp = client.post("/api/v1/auth/register", json=payload)
        assert resp.status_code == 400

    def test_weak_password_rejected(self, client: TestClient):
        resp = client.post("/api/v1/auth/register", json={
            "full_name": "Bad User",
            "email": _email(),
            "password": "weakpass",
        })
        assert resp.status_code == 422

    def test_missing_email_rejected(self, client: TestClient):
        resp = client.post("/api/v1/auth/register", json={
            "full_name": "No Email",
            "password": VALID_PW,
        })
        assert resp.status_code == 422

    def test_invalid_email_format_rejected(self, client: TestClient):
        resp = client.post("/api/v1/auth/register", json={
            "full_name": "Bad Email",
            "email": "not-an-email",
            "password": VALID_PW,
        })
        assert resp.status_code == 422

    def test_missing_full_name_rejected(self, client: TestClient):
        resp = client.post("/api/v1/auth/register", json={
            "email": _email(),
            "password": VALID_PW,
        })
        assert resp.status_code == 422


# ===========================================================================
# LOGIN
# ===========================================================================

class TestLogin:

    @pytest.fixture
    def user_creds(self, client: TestClient) -> dict:
        email = _email()
        client.post("/api/v1/auth/register", json={
            "full_name": "Login Tester",
            "email": email,
            "password": VALID_PW,
        })
        return {"email": email, "password": VALID_PW}

    def test_login_success(self, client: TestClient, user_creds: dict):
        resp = client.post("/api/v1/auth/login", json=user_creds)
        assert resp.status_code == 200
        data = resp.json()
        assert "access_token" in data
        assert "refresh_token" in data
        assert data["token_type"] == "bearer"

    def test_wrong_password_rejected(self, client: TestClient, user_creds: dict):
        resp = client.post("/api/v1/auth/login", json={
            "email": user_creds["email"],
            "password": "Wrong#Pass1",
        })
        assert resp.status_code == 401

    def test_nonexistent_user_rejected(self, client: TestClient):
        resp = client.post("/api/v1/auth/login", json={
            "email": "ghost@nowhere.example",
            "password": VALID_PW,
        })
        assert resp.status_code == 401

    def test_empty_credentials_rejected(self, client: TestClient):
        resp = client.post("/api/v1/auth/login", json={"email": "", "password": ""})
        assert resp.status_code == 422


# ===========================================================================
# AUTHENTICATED /me ENDPOINT
# ===========================================================================

class TestGetMe:

    def test_get_me_authenticated(self, client: TestClient, auth_headers: dict, registered_user: dict):
        resp = client.get("/api/v1/auth/me", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["email"] == registered_user["email"]

    def test_get_me_no_token_rejected(self, client: TestClient):
        resp = client.get("/api/v1/auth/me")
        assert resp.status_code == 401

    def test_get_me_invalid_token_rejected(self, client: TestClient):
        resp = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer totallyinvalidtoken"})
        assert resp.status_code == 401

    def test_get_me_malformed_header_rejected(self, client: TestClient):
        resp = client.get("/api/v1/auth/me", headers={"Authorization": "NotBearer sometoken"})
        assert resp.status_code == 401


# ===========================================================================
# HEALTH / PLATFORM
# ===========================================================================

class TestPlatformEndpoints:

    def test_root_returns_service_info(self, client: TestClient):
        resp = client.get("/")
        assert resp.status_code == 200
        assert "service" in resp.json()

    def test_health_check_returns_status(self, client: TestClient):
        resp = client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert "status" in data
        assert "database" in data

    def test_readiness_probe(self, client: TestClient):
        resp = client.get("/ready")
        assert resp.status_code == 200
        assert resp.json()["ready"] is True

    def test_metrics_endpoint(self, client: TestClient):
        resp = client.get("/metrics")
        assert resp.status_code == 200
        data = resp.json()
        assert "total_invoices" in data
        assert "total_users" in data
