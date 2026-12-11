"""
InvoiceFlow Performance & Load Testing
=======================================

Simulates realistic user workflows against a LOCAL test environment only.
NEVER point this at the production server.

Usage:
    # Headless baseline (5 users, 60 seconds)
    locust -f performance/locustfile.py --headless -u 5 -r 1 --run-time 60s \
           --host http://localhost:8000 --csv reports/performance/baseline

    # Light load (10 users)
    locust -f performance/locustfile.py --headless -u 10 -r 2 --run-time 60s \
           --host http://localhost:8000 --csv reports/performance/light

    # Web UI (interactive)
    locust -f performance/locustfile.py --host http://localhost:8000
"""

from __future__ import annotations

import json
import random
import time
import uuid

from locust import HttpUser, TaskSet, between, events, task


# ---------------------------------------------------------------------------
# Shared test data
# ---------------------------------------------------------------------------

VALID_PASSWORD = "Perf#Test2024!"
_registered_tokens: list[str] = []  # pool of valid tokens for read-only tasks


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------

def _register_and_login(client) -> str | None:
    """Register a unique user and return their access token."""
    email = f"perf_{uuid.uuid4().hex[:8]}@example.com"
    reg = client.post(
        "/api/v1/auth/register",
        json={"full_name": "PerfTest User", "email": email, "password": VALID_PASSWORD},
        name="/api/v1/auth/register",
        catch_response=True,
    )
    if reg.status_code != 200:
        reg.failure(f"Registration failed: {reg.status_code}")
        return None

    login = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": VALID_PASSWORD},
        name="/api/v1/auth/login",
        catch_response=True,
    )
    if login.status_code == 200:
        token = login.json().get("access_token")
        return token
    login.failure(f"Login failed: {login.status_code}")
    return None


# ---------------------------------------------------------------------------
# Task Sets
# ---------------------------------------------------------------------------

class AuthTaskSet(TaskSet):
    """Authentication-focused tasks."""

    def on_start(self):
        """Each simulated user gets their own token on start."""
        self.token = _register_and_login(self.client)
        self.headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}

    @task(3)
    def login(self):
        """Simulate repeated login (token refresh scenario)."""
        self.client.post(
            "/api/v1/auth/login",
            json={"email": f"nonexistent_{uuid.uuid4().hex[:6]}@example.com", "password": VALID_PASSWORD},
            name="/api/v1/auth/login [invalid]",
        )

    @task(5)
    def get_me(self):
        if self.headers:
            self.client.get("/api/v1/auth/me", headers=self.headers, name="/api/v1/auth/me")

    @task(1)
    def health_check(self):
        self.client.get("/health", name="/health")


class InvoiceReadTaskSet(TaskSet):
    """Read-heavy invoice and customer tasks (most realistic production pattern)."""

    def on_start(self):
        self.token = _register_and_login(self.client)
        self.headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        self.customer_id = None
        self.invoice_id = None
        if self.token:
            self._setup_data()

    def _setup_data(self):
        """Pre-create a customer and invoice for read tests."""
        cust = self.client.post(
            "/api/v1/customers",
            json={"name": f"PerfCust_{uuid.uuid4().hex[:6]}"},
            headers=self.headers,
            name="/api/v1/customers [setup]",
        )
        if cust.status_code == 200:
            self.customer_id = cust.json().get("id")

        if self.customer_id:
            inv = self.client.post(
                "/api/v1/invoices",
                json={
                    "client_id": self.customer_id,
                    "due_date": "2027-12-31T00:00:00Z",
                    "notes": "Perf test invoice",
                    "items": [{"description": "Service", "quantity": "1", "unit_price": "500.00"}],
                },
                headers=self.headers,
                name="/api/v1/invoices [setup]",
            )
            if inv.status_code == 200:
                self.invoice_id = inv.json().get("id")

    @task(10)
    def list_invoices(self):
        if self.headers:
            self.client.get("/api/v1/invoices", headers=self.headers, name="GET /api/v1/invoices")

    @task(5)
    def get_invoice(self):
        if self.invoice_id and self.headers:
            self.client.get(
                f"/api/v1/invoices/{self.invoice_id}",
                headers=self.headers,
                name="GET /api/v1/invoices/{id}",
            )

    @task(5)
    def list_customers(self):
        if self.headers:
            self.client.get("/api/v1/customers", headers=self.headers, name="GET /api/v1/customers")

    @task(2)
    def platform_health(self):
        self.client.get("/health", name="/health")

    @task(1)
    def metrics(self):
        self.client.get("/metrics", name="/metrics")


class InvoiceWriteTaskSet(TaskSet):
    """Write operations — invoice creation and customer management."""

    def on_start(self):
        self.token = _register_and_login(self.client)
        self.headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}

    @task(3)
    def create_customer_and_invoice(self):
        if not self.headers:
            return

        cust = self.client.post(
            "/api/v1/customers",
            json={"name": f"WriteCust_{uuid.uuid4().hex[:6]}"},
            headers=self.headers,
            name="POST /api/v1/customers",
        )
        if cust.status_code != 200:
            return

        cid = cust.json().get("id")
        self.client.post(
            "/api/v1/invoices",
            json={
                "client_id": cid,
                "due_date": "2027-12-31T00:00:00Z",
                "items": [{"description": "Load test item", "quantity": "1", "unit_price": "100.00"}],
            },
            headers=self.headers,
            name="POST /api/v1/invoices",
        )

    @task(1)
    def invalid_login_attempt(self):
        """Simulate failed auth — tests rate limiting under load."""
        self.client.post(
            "/api/v1/auth/login",
            json={"email": "attacker@example.com", "password": "wrong"},
            name="POST /api/v1/auth/login [invalid creds]",
        )


# ---------------------------------------------------------------------------
# User classes
# ---------------------------------------------------------------------------

class ReadHeavyUser(HttpUser):
    """
    Represents a typical user browsing invoices and customers.
    80% of real traffic is reads.
    """
    tasks = [InvoiceReadTaskSet]
    wait_time = between(1, 3)
    weight = 4


class WriteUser(HttpUser):
    """
    Represents a user actively creating invoices.
    """
    tasks = [InvoiceWriteTaskSet]
    wait_time = between(2, 5)
    weight = 1


class AuthStressUser(HttpUser):
    """
    Dedicated auth-flow user — simulates login/token refresh patterns.
    """
    tasks = [AuthTaskSet]
    wait_time = between(1, 2)
    weight = 1


# ---------------------------------------------------------------------------
# Event hooks — log summary stats
# ---------------------------------------------------------------------------

@events.quitting.add_listener
def _(environment, **kwargs):
    stats = environment.runner.stats.total
    print("\n" + "=" * 60)
    print("  LOCUST PERFORMANCE SUMMARY")
    print("=" * 60)
    print(f"  Total requests    : {stats.num_requests}")
    print(f"  Failed requests   : {stats.num_failures}")
    print(f"  Error rate        : {stats.fail_ratio * 100:.1f}%")
    print(f"  Avg response (ms) : {stats.avg_response_time:.1f}")
    print(f"  Median (ms)       : {stats.median_response_time:.1f}")
    print(f"  P95 (ms)          : {stats.get_response_time_percentile(0.95):.1f}")
    print(f"  P99 (ms)          : {stats.get_response_time_percentile(0.99):.1f}")
    print(f"  Req/sec           : {stats.current_rps:.1f}")
    print("=" * 60)
