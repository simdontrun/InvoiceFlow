"""
Regression test suite — verifies that core application functionality
continues to work correctly after any change to the codebase.

Run this suite after every pull request merge or deployment to catch
unintended regressions before they reach production.

Usage:
    pytest tests/regression/test_regression_suite.py -v -m regression
"""

from __future__ import annotations

import uuid
import pytest
from fastapi.testclient import TestClient

pytestmark = pytest.mark.regression

VALID_PW = "Secure#Test9!"


def _email() -> str:
    return f"reg_{uuid.uuid4().hex[:8]}@example.com"


def _register_login(client: TestClient) -> tuple[dict, dict]:
    """Register a new user and return (user_data, auth_headers)."""
    email = _email()
    client.post("/api/v1/auth/register", json={"full_name": "RegTest User", "email": email, "password": VALID_PW})
    token = client.post("/api/v1/auth/login", json={"email": email, "password": VALID_PW}).json()["access_token"]
    return {"email": email}, {"Authorization": f"Bearer {token}"}


# ===========================================================================
# REG-001  Application boots and responds
# ===========================================================================

class TestAppBootRegression:

    def test_root_endpoint_alive(self, client: TestClient):
        resp = client.get("/")
        assert resp.status_code == 200, "Root endpoint must always respond"

    def test_health_check_healthy(self, client: TestClient):
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["database"] == "connected"

    def test_readiness_probe_ready(self, client: TestClient):
        resp = client.get("/ready")
        assert resp.status_code == 200
        assert resp.json()["ready"] is True


# ===========================================================================
# REG-002  Authentication flow end-to-end
# ===========================================================================

class TestAuthFlowRegression:

    def test_full_auth_flow(self, client: TestClient):
        """Register → Login → access /me — the core auth cycle must always work."""
        email = _email()
        # Register
        reg = client.post("/api/v1/auth/register", json={"full_name": "Full Auth", "email": email, "password": VALID_PW})
        assert reg.status_code == 200, f"Registration failed: {reg.text}"

        # Login
        login = client.post("/api/v1/auth/login", json={"email": email, "password": VALID_PW})
        assert login.status_code == 200, f"Login failed: {login.text}"
        token = login.json()["access_token"]
        assert token

        # Access protected endpoint
        me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        assert me.json()["email"] == email

    def test_wrong_password_always_rejected(self, client: TestClient):
        email = _email()
        client.post("/api/v1/auth/register", json={"full_name": "Guard", "email": email, "password": VALID_PW})
        resp = client.post("/api/v1/auth/login", json={"email": email, "password": "Wrong#Pass1"})
        assert resp.status_code == 401

    def test_no_token_always_rejected(self, client: TestClient):
        resp = client.get("/api/v1/auth/me")
        assert resp.status_code == 401

    def test_invalid_token_always_rejected(self, client: TestClient):
        resp = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer fake.token.here"})
        assert resp.status_code == 401


# ===========================================================================
# REG-003  Customer CRUD regression
# ===========================================================================

class TestCustomerCRUDRegression:

    def test_customer_create_read_delete(self, client: TestClient):
        _, headers = _register_login(client)
        name = f"RegrCust_{uuid.uuid4().hex[:6]}"

        # Create
        created = client.post("/api/v1/customers", json={"name": name}, headers=headers)
        assert created.status_code == 200
        cid = created.json()["id"]

        # Read
        read = client.get(f"/api/v1/customers/{cid}", headers=headers)
        assert read.status_code == 200
        assert read.json()["name"] == name

        # Delete
        deleted = client.delete(f"/api/v1/customers/{cid}", headers=headers)
        assert deleted.status_code == 200

        # Confirm gone
        gone = client.get(f"/api/v1/customers/{cid}", headers=headers)
        assert gone.status_code == 404

    def test_customers_list_always_returns_array(self, client: TestClient, auth_headers: dict):
        resp = client.get("/api/v1/customers", headers=auth_headers)
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)


# ===========================================================================
# REG-004  Invoice CRUD regression
# ===========================================================================

class TestInvoiceCRUDRegression:

    def test_invoice_create_read_delete(self, client: TestClient):
        _, headers = _register_login(client)

        # Create a customer first
        cust = client.post("/api/v1/customers", json={"name": "RegCust"}, headers=headers).json()

        # Create invoice
        inv = client.post("/api/v1/invoices", json={
            "client_id": cust["id"],
            "due_date": "2027-12-31T00:00:00Z",
            "notes": "Regression test",
            "items": [{"description": "Work", "quantity": "1", "unit_price": "500.00"}],
        }, headers=headers)
        assert inv.status_code == 200
        inv_id = inv.json()["id"]
        assert inv.json()["total_amount"] == "500.00"

        # Read
        read = client.get(f"/api/v1/invoices/{inv_id}", headers=headers)
        assert read.status_code == 200

        # Delete
        deleted = client.delete(f"/api/v1/invoices/{inv_id}", headers=headers)
        assert deleted.status_code in (200, 204)

    def test_invoices_list_always_returns_array(self, client: TestClient, auth_headers: dict):
        resp = client.get("/api/v1/invoices", headers=auth_headers)
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_invoice_total_amount_is_sum_of_items(self, client: TestClient):
        _, headers = _register_login(client)
        cust = client.post("/api/v1/customers", json={"name": "CalcCust"}, headers=headers).json()

        inv = client.post("/api/v1/invoices", json={
            "client_id": cust["id"],
            "due_date": "2027-01-01T00:00:00Z",
            "items": [
                {"description": "A", "quantity": "3", "unit_price": "100.00"},
                {"description": "B", "quantity": "2", "unit_price": "150.00"},
            ],
        }, headers=headers).json()

        assert float(inv["total_amount"]) == pytest.approx(600.0)


# ===========================================================================
# REG-005  API validation regression (must always reject bad input)
# ===========================================================================

class TestValidationRegression:

    def test_register_always_rejects_weak_password(self, client: TestClient):
        resp = client.post("/api/v1/auth/register", json={
            "full_name": "Weak", "email": _email(), "password": "password"
        })
        assert resp.status_code == 422

    def test_invoice_always_rejects_empty_items(self, client: TestClient, auth_headers: dict, test_customer: dict):
        resp = client.post("/api/v1/invoices", json={
            "client_id": test_customer["id"],
            "items": [],
        }, headers=auth_headers)
        assert resp.status_code == 422

    def test_404_for_nonexistent_resources(self, client: TestClient, auth_headers: dict):
        assert client.get("/api/v1/customers/999999", headers=auth_headers).status_code == 404
        assert client.get("/api/v1/invoices/999999", headers=auth_headers).status_code == 404


# ===========================================================================
# REG-006  Cross-user data isolation regression
# ===========================================================================

class TestDataIsolationRegression:

    def test_user_cannot_see_another_users_customers(self, client: TestClient):
        _, h_a = _register_login(client)
        _, h_b = _register_login(client)

        name = f"Priv_{uuid.uuid4().hex[:6]}"
        client.post("/api/v1/customers", json={"name": name}, headers=h_a)

        resp = client.get("/api/v1/customers", headers=h_b)
        assert name not in [c["name"] for c in resp.json()]

    def test_user_cannot_see_another_users_invoices(self, client: TestClient):
        _, h_a = _register_login(client)
        _, h_b = _register_login(client)

        cust = client.post("/api/v1/customers", json={"name": "PrivCust"}, headers=h_a).json()
        inv = client.post("/api/v1/invoices", json={
            "client_id": cust["id"],
            "items": [{"description": "X", "quantity": "1", "unit_price": "10.00"}],
        }, headers=h_a).json()

        resp_b = client.get("/api/v1/invoices", headers=h_b)
        assert inv["id"] not in [i["id"] for i in resp_b.json()]
