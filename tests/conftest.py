"""
Shared pytest fixtures for all InvoiceFlow test suites.

Uses an isolated SQLite database so tests never touch the real database.
Every test gets a clean, independent client via the TestClient fixture.
"""

from __future__ import annotations

import os
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# Point tests at an isolated SQLite database before importing the app
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_suite.db")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-ci-only-do-not-use-prod-32ch")
os.environ.setdefault("OPENAI_API_KEY", "sk-test-placeholder")
# Raise rate limit high enough that the test suite never hits it
os.environ.setdefault("RATE_LIMIT_REQUESTS", "10000")
os.environ.setdefault("RATE_LIMIT_WINDOW", "1")

from app.main import app  # noqa: E402  (must come after env vars)
from app.database import Base, get_db  # noqa: E402

# ---------------------------------------------------------------------------
# Isolated test database
# ---------------------------------------------------------------------------

TEST_DB_URL = "sqlite:///./test_suite.db"
_engine = create_engine(TEST_DB_URL, connect_args={"check_same_thread": False})
_TestSession = sessionmaker(autocommit=False, autoflush=False, bind=_engine)

# Create tables once at module import — before any test runs
Base.metadata.create_all(bind=_engine)


def _override_get_db():
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = _override_get_db


# ---------------------------------------------------------------------------
# Per-test HTTP client
# ---------------------------------------------------------------------------

@pytest.fixture
def client() -> TestClient:
    """Return a synchronous TestClient backed by the isolated test database."""
    return TestClient(app)


# ---------------------------------------------------------------------------
# Unique user factory
# ---------------------------------------------------------------------------

def _unique_email() -> str:
    return f"test_{uuid.uuid4().hex[:8]}@example.com"


@pytest.fixture
def unique_user_payload() -> dict:
    """Return a fresh registration payload with a compliant password."""
    return {
        "full_name": "Test User",
        "email": _unique_email(),
        "password": "TestPass123!",
    }


# ---------------------------------------------------------------------------
# Registered + logged-in user fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def registered_user(client: TestClient, unique_user_payload: dict) -> dict:
    """Register a new user and return the registration payload (including email/password)."""
    resp = client.post("/api/v1/auth/register", json=unique_user_payload)
    assert resp.status_code == 200, f"Registration failed: {resp.text}"
    return {**unique_user_payload, "id": resp.json()["id"]}


@pytest.fixture
def auth_headers(client: TestClient, registered_user: dict) -> dict:
    """Return Authorization headers for a freshly registered+logged-in user."""
    resp = client.post("/api/v1/auth/login", json={
        "email": registered_user["email"],
        "password": registered_user["password"],
    })
    assert resp.status_code == 200, f"Login failed: {resp.text}"
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# Customer fixture
# ---------------------------------------------------------------------------

@pytest.fixture
def test_customer(client: TestClient, auth_headers: dict) -> dict:
    """Create a customer and return its JSON response."""
    resp = client.post("/api/v1/customers", json={
        "name": "Acme Corp",
        "email": f"acme_{uuid.uuid4().hex[:6]}@example.com",
        "phone": "555-0100",
        "address": "123 Main St, Test City",
    }, headers=auth_headers)
    assert resp.status_code == 200, f"Customer creation failed: {resp.text}"
    return resp.json()


# ---------------------------------------------------------------------------
# Invoice fixture
# ---------------------------------------------------------------------------

@pytest.fixture
def test_invoice(client: TestClient, auth_headers: dict, test_customer: dict) -> dict:
    """Create an invoice with one line item and return its JSON response."""
    resp = client.post("/api/v1/invoices", json={
        "client_id": test_customer["id"],
        "due_date": "2027-03-31T00:00:00Z",
        "notes": "Integration test invoice",
        "items": [
            {
                "description": "Consulting Services",
                "quantity": "10",
                "unit_price": "150.00",
            }
        ],
    }, headers=auth_headers)
    assert resp.status_code == 200, f"Invoice creation failed: {resp.text}"
    return resp.json()
