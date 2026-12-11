# InvoiceFlow — AI-Powered Invoice Management Platform

> **Live Demo:** https://invoice-flow-simdontrun.vercel.app  
> **Backend API:** https://invoiceflow-xb3x.onrender.com  
> **Swagger Docs:** https://invoiceflow-xb3x.onrender.com/docs  
> **GitHub:** https://github.com/simdontrun/InvoiceFlow

---

## Overview

InvoiceFlow is a full-stack SaaS invoice management platform. This repository contains the original application plus a comprehensive software engineering layer added for the **Amagi Software Development Engineer Intern** application — covering automated testing, data migration, performance testing, Bash automation, and CI/CD.

---

## Attribution

The original InvoiceFlow application (frontend, backend, database schema, and core business logic) was built separately. The engineering enhancements on the `engineering-enhancements` branch — test suite, migration framework, performance testing, automation scripts, CI pipeline, and production deployment fixes — were implemented as a demonstration of SDET and backend engineering capabilities.

---

## System Architecture

```
Browser (Next.js 14)
        │  HTTPS
        ▼
Vercel CDN  ──────────────────────────────────────────────
        │  REST /api/v1
        ▼
Render Web Service (FastAPI + Uvicorn)
        │
        ├── SQLAlchemy ORM
        │       │
        │       ▼
        │   Render PostgreSQL (production)
        │   SQLite (testing / migration sandbox)
        │
        ├── APScheduler (recurring billing, reminders)
        ├── JWT Auth (python-jose + bcrypt)
        ├── OpenAI / Anthropic (optional AI features)
        └── ReportLab (PDF generation)
```

---

## Technology Stack

| Layer | Technology |
|-------|-----------|
| Frontend | Next.js 14, TypeScript, TailwindCSS |
| Backend | Python 3.11, FastAPI, Uvicorn |
| Database | PostgreSQL (production), SQLite (tests) |
| ORM | SQLAlchemy 2.0 |
| Auth | JWT (python-jose), bcrypt (passlib) |
| Scheduler | APScheduler |
| PDF | ReportLab |
| Testing | Pytest, pytest-cov, pytest-html |
| Performance | Locust |
| CI/CD | GitHub Actions |
| Frontend Deploy | Vercel |
| Backend Deploy | Render |

---

## Local Setup

### Backend

```bash
cd backend
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # fill in SECRET_KEY and DATABASE_URL
uvicorn app.main:app --reload --port 8000
```

### Frontend

```bash
cd frontend
npm install
cp .env.example .env.local    # set NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1
npm run dev
```

### Docker (full stack)

```bash
docker-compose up --build
```

---

## Environment Variables

### Frontend (Vercel)

| Variable | Value |
|----------|-------|
| `NEXT_PUBLIC_API_URL` | `https://invoiceflow-xb3x.onrender.com/api/v1` |

### Backend (Render)

| Variable | Purpose |
|----------|---------|
| `DATABASE_URL` | PostgreSQL connection string |
| `SECRET_KEY` | JWT signing key (min 32 chars) |
| `ALLOWED_ORIGINS` | Comma-separated CORS origins |
| `OPENAI_API_KEY` | Optional — enables AI features |

---

## API Endpoints

Full interactive docs: https://invoiceflow-xb3x.onrender.com/docs

| Group | Endpoints |
|-------|-----------|
| Auth | `POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `GET /api/v1/auth/me` |
| Customers | CRUD `/api/v1/customers` |
| Invoices | CRUD + status + PDF + reminder `/api/v1/invoices` |
| Recurring Billing | CRUD + generate `/api/v1/recurring-billing` |
| Dashboard | `GET /api/v1/dashboard/summary`, `GET /api/v1/dashboard/monthly-revenue` |
| Analytics | `/api/v1/analytics/kpis`, `/api/v1/analytics/late-payments` |
| Exports | `GET /api/v1/exports/invoices-csv` |
| Platform | `GET /health`, `GET /ready`, `GET /metrics` |

---

## Engineering Enhancements

### Testing Framework — Actual Results

**Command:** `python3 -m pytest tests/ -q`

```
collected 146 items

tests/unit/test_unit_validation.py          49 passed
tests/integration/test_auth_api.py          19 passed
tests/integration/test_customers_api.py     15 passed
tests/integration/test_invoices_api.py      20 passed
tests/migration/test_migration.py           26 passed
tests/regression/test_regression_suite.py   17 passed

146 passed in 49.53s
```

**Coverage:** 24% overall (expected — AI/service files require external API keys not present in CI)  
**Notable:** `app/schemas.py` 99%, `app/models.py` 100%, `app/main.py` 50%, `app/auth.py` 54%

| Suite | Tests | What it covers |
|-------|-------|---------------|
| Unit | 49 | Password validation, invoice calculations, schema rules |
| Integration | 54 | Auth, customer and invoice CRUD, ownership isolation |
| Regression | 17 | Full lifecycle, cross-user isolation, change safety net |
| Migration | 26 | ETL pipeline, idempotency, reconciliation, rollback |

### Running Tests

```bash
# All tests
python3 -m pytest tests/ -v

# With reports
bash scripts/run_tests.sh

# Individual suites
python3 -m pytest tests/unit/
python3 -m pytest tests/integration/
python3 -m pytest tests/regression/ -m regression
python3 -m pytest tests/migration/
```

---

### Migration Framework — Actual Results

Migrates customers and invoices from legacy CSV data into the InvoiceFlow database.

**Pipeline stages:** Extract → Validate → Clean → Deduplicate → Load Customers → Load Invoices → Post-Migration Validation → Report

**Execution (live run, isolated SQLite):**

```
Source customers read   : 13
Source invoices read    : 20

Customers valid         : 11    Customers rejected  : 2
Invoices valid          : 18    Invoices rejected   : 2

Rejections (expected):
  CUST-009 — missing name field
  CUST-001 — duplicate legacy_id in source
  INV-L-013 — orphan customer reference (CUST-999)
  INV-L-019 — invalid issue_date ('not-a-date')

Customers migrated      : 11
Invoices migrated       : 18

Financial reconciliation:
  Source total  : $226,450.00
  Target total  : $226,450.00
  Variance      : $0.00  ✓ PASSED

Idempotency: re-running detects all 11 customers and 18 invoices
             as already migrated — zero duplicates inserted

FINAL STATUS: ✓ PASS
```

**Running migration:**

```bash
# Dry-run (validate only, no DB writes)
bash scripts/run_migration.sh --dry-run

# Live migration
bash scripts/run_migration.sh

# Cohort (specific customers only)
bash scripts/run_migration.sh --cohort CUST-001,CUST-002
```

Reports are written to `reports/migration/`.

---

### Performance Testing — Actual Results

Tests run against a local backend (SQLite) using Locust. **Production infrastructure was not load tested.**

| Users | Req/s | Avg (ms) | Median (ms) | P95 (ms) | Real Failures |
|-------|-------|----------|-------------|----------|---------------|
| 10 | 4.6 | 65 | 12 | 85 | 0 |
| 25 | 13.2 | 17 | 10 | 38 | 0 |
| 50 | 24.1 | 42 | 9 | 190 | 0 |

*"Failures" in Locust output are intentional 401s from invalid-credential test tasks — not real errors.*

**Key endpoint performance at 50 users:**

| Endpoint | Median | P95 |
|----------|--------|-----|
| `GET /api/v1/invoices` | 9ms | 300ms |
| `GET /api/v1/customers` | 8ms | 99ms |
| `POST /api/v1/invoices` | 11ms | 86ms |
| `GET /health` | 6ms | 280ms |

P95 spike at 50 users is expected on SQLite under concurrent writes. PostgreSQL in production handles this significantly better.

**Running load tests:**

```bash
# Start local backend first
cd backend
DATABASE_URL=sqlite:///./app_perf.db SECRET_KEY=test-key-32chars RATE_LIMIT_REQUESTS=10000 \
  python3 -m uvicorn app.main:app --port 8001

# Then run Locust
locust -f performance/locustfile.py --headless -u 10 -r 2 --run-time 45s \
  --host http://localhost:8001 --csv reports/performance/load_10users
```

---

### Bash Automation Scripts

All scripts in `scripts/`. All verified on macOS (zsh-compatible).

| Script | Purpose | Result |
|--------|---------|--------|
| `health_check.sh` | 7-point backend health verification | 7/7 passed |
| `api_smoke_test.sh` | 17-point live API smoke test | 17/17 passed |
| `run_tests.sh` | Full test suite with HTML+JUnit+coverage reports | 49 unit tests passed |
| `run_migration.sh` | End-to-end migration with sign-off report | PASS |
| `analyze_logs.sh` | Parses logs for errors, 4xx/5xx, slow reqs, auth failures | 4 warnings detected |

```bash
# Example usage
BACKEND_URL=http://localhost:8001 bash scripts/health_check.sh
BACKEND_URL=http://localhost:8001 bash scripts/api_smoke_test.sh
bash scripts/run_tests.sh
bash scripts/run_migration.sh --dry-run
cat app.log | bash scripts/analyze_logs.sh
```

---

### CI/CD Pipeline

`.github/workflows/ci.yml` — triggers on push to `main` and `engineering-enhancements`.

| Job | What it does |
|-----|-------------|
| `backend-original` | Runs original `test_auth.py` (preserved exactly) |
| `backend-new-tests` | Lint → unit → integration → regression → migration → coverage → artifact upload |
| `frontend` | `npm run build` TypeScript compilation check |
| `migration-dry-run` | Validates all 20 invoice records against migration rules |

Reports are uploaded as 30-day GitHub Actions artifacts.

---

## Postman Collection

Import `postman/InvoiceFlow.postman_collection.json` and `postman/environment.example.json`.

40 requests covering: auth, customer CRUD, invoice CRUD, negative cases, authorization boundaries.

The Login request auto-sets `{{authToken}}` for all subsequent requests.

---

## Known Defects

| ID | Severity | Description |
|----|----------|-------------|
| DEF-001 | High | Invoice numbers use `int(time.time())` — two requests in the same second collide. Fix: use `uuid4().hex[:8]`. |
| DEF-002 | Medium | Original `test_auth.py` sends password without special char — fails password validator. Pre-existing. |
| DEF-003 | Medium | Original `test_invoices.py` hits wrong URL prefix `/api/invoices/` instead of `/api/v1/invoices/`. Pre-existing. |
| DEF-004 | Low | In-memory rate limiter shared across test process — mitigated via `RATE_LIMIT_REQUESTS=10000` in conftest. |
| DEF-005 | Low | `pytest-asyncio` missing from `requirements.txt`. Pre-existing. |

Full details in `docs/defect_tracking.md`.

---

## Repository Structure

```
InvoiceFlow/
├── backend/                    Original FastAPI backend
├── frontend/                   Original Next.js frontend
├── tests/
│   ├── conftest.py             Shared fixtures, isolated test DB
│   ├── unit/                   49 unit tests
│   ├── integration/            54 integration tests
│   ├── regression/             17 regression tests
│   └── migration/              26 migration tests
├── migration/
│   ├── migrate.py              8-stage ETL pipeline
│   ├── config.example.json
│   └── sample_data/            Synthetic legacy CSV datasets
├── performance/
│   └── locustfile.py           Locust load test (3 user classes)
├── postman/
│   ├── InvoiceFlow.postman_collection.json
│   └── environment.example.json
├── scripts/
│   ├── health_check.sh
│   ├── api_smoke_test.sh
│   ├── run_tests.sh
│   ├── run_migration.sh
│   └── analyze_logs.sh
├── docs/
│   ├── architecture.md         Mermaid architecture diagrams
│   └── defect_tracking.md      JIRA-style defect reports
├── reports/
│   ├── testing/                HTML test reports, JUnit XML, coverage
│   ├── migration/              JSON + sign-off reports
│   └── performance/            CSV results, HTML Locust reports
└── .github/workflows/ci.yml    Extended CI pipeline
```
