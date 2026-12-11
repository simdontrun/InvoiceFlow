# InvoiceFlow — System Architecture

## Original Application

InvoiceFlow is an AI-powered invoice management SaaS platform originally built by the project authors.

**Live deployment:** https://invoice-flow-flame-nu.vercel.app/

### Technology Stack

| Layer | Technology |
|-------|-----------|
| Frontend | Next.js 14, TypeScript, TailwindCSS |
| Backend | Python 3.11, FastAPI, Uvicorn |
| Database | PostgreSQL (production), SQLite (testing) |
| ORM | SQLAlchemy 2.0 |
| Auth | JWT (python-jose), bcrypt (passlib) |
| Scheduler | APScheduler |
| PDF | ReportLab |
| AI | OpenAI GPT-4 / Anthropic Claude (optional) |
| Container | Docker, Docker Compose |
| CI/CD | GitHub Actions |
| Deployment | Render (backend), Vercel (frontend) |

### Original Architecture Diagram

```mermaid
graph TB
    Browser["Browser / Next.js Frontend"] -->|HTTPS REST| API["FastAPI Backend"]
    API -->|SQLAlchemy ORM| DB[(PostgreSQL)]
    API -->|JWT Auth| AUTH["Auth Layer\n(bcrypt + jose)"]
    API -->|APScheduler| SCHED["Background Scheduler\n(reminders, recurring billing)"]
    API -->|Optional| AI["AI Provider\n(OpenAI / Anthropic)"]
    API -->|WebSocket| WS["Real-time Updates"]
```

### Database Schema (Core Tables)

```mermaid
erDiagram
    User ||--o{ Client : "owns"
    User ||--o{ Invoice : "creates"
    User ||--o{ Team : "belongs to"
    Client ||--o{ Invoice : "billed on"
    Invoice ||--o{ InvoiceItem : "contains"
    Invoice ||--o{ Payment : "receives"
    Invoice ||--o{ Reminder : "triggers"
    Team ||--o{ Client : "manages"
    Team ||--o{ Invoice : "manages"
```

---

## Engineering Enhancements (New Contributions)

The following capabilities were added on the `engineering-enhancements` branch for the Amagi Software Development Engineer Intern evaluation.

### Added Structure

```
InvoiceFlow/
├── tests/                      ← NEW: comprehensive test suite
│   ├── conftest.py             ← shared fixtures, isolated SQLite test DB
│   ├── unit/                   ← 49 unit tests (validation, calculations)
│   ├── integration/            ← 37 integration tests (API endpoints)
│   ├── regression/             ← 19 regression tests (post-change verification)
│   └── migration/              ← 26 migration tests
├── migration/                  ← NEW: data migration framework
│   ├── migrate.py              ← 8-stage ETL pipeline
│   ├── config.example.json     ← configuration template
│   └── sample_data/            ← synthetic legacy CSV datasets
├── performance/                ← NEW: Locust load testing
│   └── locustfile.py           ← realistic user workflow simulation
├── postman/                    ← NEW: API testing collection
│   ├── InvoiceFlow.postman_collection.json
│   └── environment.example.json
├── scripts/                    ← NEW: Bash automation
│   ├── health_check.sh
│   ├── run_tests.sh
│   ├── run_migration.sh
│   ├── analyze_logs.sh
│   └── api_smoke_test.sh
├── docs/                       ← NEW: documentation
└── reports/                    ← NEW: test + migration + perf reports
```

### Testing Pipeline Architecture

```mermaid
graph LR
    SRC["Source Code"] --> UNIT["Unit Tests\n49 tests\n(schemas, calculations)"]
    SRC --> INT["Integration Tests\n37 tests\n(API endpoints)"]
    SRC --> REG["Regression Suite\n19 tests\n(change safety net)"]
    SRC --> MIG["Migration Tests\n26 tests\n(ETL pipeline)"]
    UNIT & INT & REG & MIG --> RPT["Reports\n(HTML + JUnit XML\n+ Coverage)"]
    RPT --> CI["GitHub Actions CI"]
```

### Migration Pipeline Architecture

```mermaid
graph TD
    CSV_C["Legacy Customers CSV"] --> EXT["1. Extract"]
    CSV_I["Legacy Invoices CSV"]  --> EXT
    EXT --> VAL["2. Validate\n(required fields, amounts,\ndates, currencies)"]
    VAL --> CLEAN["3. Clean + Normalize\n(status mapping, whitespace)"]
    CLEAN --> DEDUP["4. Deduplicate\n(idempotency by legacy_id tag)"]
    DEDUP --> LOAD_C["5. Load Customers\n(batch inserts)"]
    LOAD_C --> LOAD_I["6. Load Invoices\n(referential integrity)"]
    LOAD_I --> POST_VAL["7. Post-Migration Validation\n(count + financial reconciliation)"]
    POST_VAL --> REPORT["8. Report\n(JSON + human sign-off)"]
    REPORT --> PASS_FAIL{"PASS / FAIL"}

    style PASS_FAIL fill:#f9f,stroke:#333
```

### Pre- and Post-Migration Validation

```mermaid
flowchart LR
    subgraph PRE["Pre-Migration Checks"]
        P1["Required fields present?"]
        P2["Amounts ≥ 0?"]
        P3["Dates parseable?"]
        P4["Currency supported?"]
        P5["Customer ref exists?"]
        P6["Duplicate legacy_id?"]
    end
    subgraph POST["Post-Migration Checks"]
        Q1["Customer count ≥ migrated?"]
        Q2["Invoice count ≥ migrated?"]
        Q3["Financial reconciliation\n|source - target| ≤ 0.01?"]
        Q4["No migration user errors?"]
    end
    PRE --> MIGRATE["Migration Runs"]
    MIGRATE --> POST
    POST --> SIGNOFF["Sign-Off Report\n(PASS / FAIL)"]
```

### CI/CD Pipeline

```mermaid
graph LR
    PUSH["git push"] --> CI["GitHub Actions"]
    CI --> LINT["Ruff Lint"]
    CI --> DEPS["Install Dependencies"]
    DEPS --> UNIT["Unit Tests"]
    UNIT --> INT["Integration Tests"]
    INT --> REG["Regression Tests"]
    REG --> MIG["Migration Tests"]
    MIG --> COV["Coverage Report"]
    COV --> ART["Upload Artifacts"]
    ART --> PASS_FAIL{"All passed?"}
    PASS_FAIL -->|Yes| OK["✓ CI Green"]
    PASS_FAIL -->|No| FAIL["✗ CI Red\n(blocks merge)"]
```
