"""
Integration tests — customer (client) API endpoints.

Covers CRUD, ownership isolation, missing fields, and boundary cases.
"""

from __future__ import annotations

import uuid
import pytest
from fastapi.testclient import TestClient

VALID_PW = "Secure#Test9!"


def _cust_payload(**overrides) -> dict:
    base = {
        "name": f"Customer_{uuid.uuid4().hex[:6]}",
        "email": f"cust_{uuid.uuid4().hex[:6]}@example.com",
        "phone": "555-0199",
        "address": "1 Test Avenue",
    }
    return {**base, **overrides}


# ===========================================================================
# CREATE CUSTOMER
# ===========================================================================

class TestCreateCustomer:

    def test_create_customer_success(self, client: TestClient, auth_headers: dict):
        resp = client.post("/api/v1/customers", json=_cust_payload(), headers=auth_headers)
        assert resp.status_code == 200
        data = resp.json()
        assert "id" in data
        assert data["name"].startswith("Customer_")

    def test_create_customer_minimal_fields(self, client: TestClient, auth_headers: dict):
        """Only name is required; email/phone/address are optional."""
        resp = client.post("/api/v1/customers", json={"name": "MinimalCo"}, headers=auth_headers)
        assert resp.status_code == 200

    def test_create_customer_unauthenticated_rejected(self, client: TestClient):
        resp = client.post("/api/v1/customers", json=_cust_payload())
        assert resp.status_code == 401

    def test_create_customer_missing_name_rejected(self, client: TestClient, auth_headers: dict):
        resp = client.post("/api/v1/customers", json={"email": "no@name.com"}, headers=auth_headers)
        assert resp.status_code == 422


# ===========================================================================
# RETRIEVE CUSTOMERS
# ===========================================================================

class TestGetCustomers:

    def test_list_customers_returns_array(self, client: TestClient, auth_headers: dict):
        resp = client.get("/api/v1/customers", headers=auth_headers)
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_list_customers_contains_created(self, client: TestClient, auth_headers: dict):
        name = f"ListTest_{uuid.uuid4().hex[:6]}"
        client.post("/api/v1/customers", json={"name": name}, headers=auth_headers)
        resp = client.get("/api/v1/customers", headers=auth_headers)
        names = [c["name"] for c in resp.json()]
        assert name in names

    def test_get_customer_by_id(self, client: TestClient, auth_headers: dict):
        created = client.post("/api/v1/customers", json=_cust_payload(), headers=auth_headers).json()
        resp = client.get(f"/api/v1/customers/{created['id']}", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["id"] == created["id"]

    def test_get_nonexistent_customer_404(self, client: TestClient, auth_headers: dict):
        resp = client.get("/api/v1/customers/999999", headers=auth_headers)
        assert resp.status_code == 404

    def test_list_customers_unauthenticated_rejected(self, client: TestClient):
        resp = client.get("/api/v1/customers")
        assert resp.status_code == 401


# ===========================================================================
# UPDATE CUSTOMER
# ===========================================================================

class TestUpdateCustomer:

    def test_update_customer_name(self, client: TestClient, auth_headers: dict):
        created = client.post("/api/v1/customers", json=_cust_payload(), headers=auth_headers).json()
        resp = client.put(f"/api/v1/customers/{created['id']}", json={
            "name": "Updated Name",
            "email": created.get("email"),
            "phone": created.get("phone"),
            "address": created.get("address"),
        }, headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["name"] == "Updated Name"

    def test_update_nonexistent_customer_404(self, client: TestClient, auth_headers: dict):
        resp = client.put("/api/v1/customers/999999", json={"name": "Ghost", "email": None, "phone": None, "address": None}, headers=auth_headers)
        assert resp.status_code == 404


# ===========================================================================
# DELETE CUSTOMER
# ===========================================================================

class TestDeleteCustomer:

    def test_delete_customer_success(self, client: TestClient, auth_headers: dict):
        created = client.post("/api/v1/customers", json=_cust_payload(), headers=auth_headers).json()
        resp = client.delete(f"/api/v1/customers/{created['id']}", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["success"] is True

    def test_deleted_customer_no_longer_retrievable(self, client: TestClient, auth_headers: dict):
        created = client.post("/api/v1/customers", json=_cust_payload(), headers=auth_headers).json()
        client.delete(f"/api/v1/customers/{created['id']}", headers=auth_headers)
        resp = client.get(f"/api/v1/customers/{created['id']}", headers=auth_headers)
        assert resp.status_code == 404

    def test_delete_nonexistent_customer_404(self, client: TestClient, auth_headers: dict):
        resp = client.delete("/api/v1/customers/999999", headers=auth_headers)
        assert resp.status_code == 404


# ===========================================================================
# OWNERSHIP ISOLATION
# ===========================================================================

class TestCustomerOwnership:
    """A customer created by User A must not appear in User B's list."""

    def _register_and_login(self, client: TestClient) -> dict:
        email = f"owner_{uuid.uuid4().hex[:8]}@example.com"
        client.post("/api/v1/auth/register", json={"full_name": "Owner", "email": email, "password": VALID_PW})
        token = client.post("/api/v1/auth/login", json={"email": email, "password": VALID_PW}).json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    def test_customers_isolated_between_users(self, client: TestClient):
        headers_a = self._register_and_login(client)
        headers_b = self._register_and_login(client)

        name = f"UserAOnly_{uuid.uuid4().hex[:6]}"
        client.post("/api/v1/customers", json={"name": name}, headers=headers_a)

        resp_b = client.get("/api/v1/customers", headers=headers_b)
        names_b = [c["name"] for c in resp_b.json()]
        assert name not in names_b
