# InvoiceFlow — Defect Tracking

**Format:** JIRA-style defects identified during the Phase 0 audit and test execution.

---

## DEF-001 — Invoice Number Collision Under Rapid Creation

| Field | Detail |
|-------|--------|
| **ID** | DEF-001 |
| **Title** | Invoice number generation produces collisions when two invoices are created in the same second |
| **Severity** | High |
| **Priority** | High |
| **Status** | Open |
| **Reported** | 2026-12-11 |
| **Component** | `backend/app/main.py` — `create_invoice` endpoint |

**Description:**  
The invoice number is generated as `f"INV-{user.id}-{int(time.time())}"`. Two POST requests within the same second for the same user produce identical invoice numbers, causing a `UNIQUE constraint failed: invoices.invoice_number` database error and a 503 response to the client.

**Steps to Reproduce:**
1. Register and log in as a user.
2. Submit two POST `/api/v1/invoices` requests within the same second.
3. The second request returns HTTP 503.

**Expected Behaviour:** Each invoice receives a globally unique invoice number regardless of creation timing.

**Actual Behaviour:** Second request fails with `UNIQUE constraint failed` when both requests land in the same second.

**Evidence:** Reproduced in `tests/integration/test_invoices_api.py::TestCreateInvoice::test_invoice_number_is_unique`. The test adds a 1.1-second sleep to work around the defect.

**Proposed Fix:** Replace `int(time.time())` with `uuid.uuid4().hex[:8]` or a database sequence:
```python
invoice_number = f"INV-{current_user.id}-{uuid.uuid4().hex[:8].upper()}"
```

---

## DEF-002 — Existing Test Suite Uses Wrong Password for Test Users

| Field | Detail |
|-------|--------|
| **ID** | DEF-002 |
| **Title** | `test_auth.py` sends `"TestPass123"` which fails the special-character validator |
| **Severity** | Medium |
| **Priority** | Medium |
| **Status** | Pre-existing, documented |
| **Reported** | 2026-12-11 |
| **Component** | `backend/app/tests/test_auth.py` |

**Description:**  
`test_auth.py` registers with `password = "TestPass123"`. The `UserCreate` schema introduced a `validate_password_strength` validator requiring a special character. The test was written before the validator was added, so 3 of 4 tests in the file fail on a fresh run.

**Steps to Reproduce:**
1. `cd backend && python3 -m pytest app/tests/test_auth.py -v`
2. Observe 3 failures with `422 Unprocessable Entity`.

**Expected Behaviour:** Existing tests pass.

**Actual Behaviour:** 3/4 tests fail because `"TestPass123"` lacks a special character.

**Note:** This is a pre-existing defect in the original repository. The new test suite (`tests/`) uses `"TestPass123!"` and passes correctly.

---

## DEF-003 — `test_invoices.py` and `test_workflows.py` Hit Non-Existent URL Prefixes

| Field | Detail |
|-------|--------|
| **ID** | DEF-003 |
| **Title** | Original invoice and workflow tests target `/api/invoices/` instead of `/api/v1/invoices/` |
| **Severity** | Medium |
| **Priority** | Low |
| **Status** | Pre-existing, documented |
| **Reported** | 2026-12-11 |
| **Component** | `backend/app/tests/test_invoices.py`, `test_workflows.py` |

**Description:**  
The API prefix is `/api/v1/`. The original test files use `/api/invoices/` and `/api/workflows/` (missing the `v1` segment). Additionally, `pytest-asyncio` is not installed, so `@pytest.mark.asyncio` tests cannot run. These 59 tests would all fail or error if executed.

**Steps to Reproduce:**
1. `cd backend && python3 -m pytest app/tests/test_invoices.py -v`
2. All async tests are collected but fail with either 404 (wrong URL) or asyncio mark error.

---

## DEF-004 — Rate Limiter Uses Global In-Memory State Shared Across Tests

| Field | Detail |
|-------|--------|
| **ID** | DEF-004 |
| **Title** | In-memory rate limiter accumulates requests across the full test suite, causing 429 failures |
| **Severity** | Low |
| **Priority** | Low |
| **Status** | Mitigated (via env var in conftest.py) |
| **Reported** | 2026-12-11 |
| **Component** | `backend/app/main.py` — `RateLimitMiddleware` |

**Description:**  
The in-memory rate limit store is a module-level dict. When the full test suite runs (120+ tests), the testclient shares the same process and the IP counter accumulates. After ~120 requests in 60s, all subsequent tests get 429 responses.

**Mitigation:** `conftest.py` sets `RATE_LIMIT_REQUESTS=10000` before importing the app. For production, Redis-backed rate limiting is recommended.

---

## DEF-005 — `test_invoices.py` Requires `pytest-asyncio` Which Is Not in requirements.txt

| Field | Detail |
|-------|--------|
| **ID** | DEF-005 |
| **Title** | `pytest-asyncio` missing from `requirements.txt` |
| **Severity** | Low |
| **Priority** | Medium |
| **Status** | Pre-existing |
| **Reported** | 2026-12-11 |
| **Component** | `backend/requirements.txt` |

**Description:**  
`test_invoices.py`, `test_workflows.py`, and `test_ai_features.py` use `@pytest.mark.asyncio` decorators and `async def` test functions. `pytest-asyncio` is not listed in `requirements.txt`. The CI pipeline only runs `test_auth.py`, which avoids the issue.

**Proposed Fix:** Add `pytest-asyncio>=0.23` to `requirements.txt` and ensure `asyncio_mode = auto` or `strict` is set in `pytest.ini`.
