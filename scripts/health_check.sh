#!/usr/bin/env bash
# =============================================================================
# InvoiceFlow Health Check Script
# Verifies: backend availability, API health, DB connectivity, env vars
#
# Usage:
#   ./scripts/health_check.sh                  # check localhost:8000
#   BACKEND_URL=http://myhost:8000 ./scripts/health_check.sh
#   ./scripts/health_check.sh --quiet          # only print failures
#
# Exit codes:
#   0 = all checks passed
#   1 = one or more checks failed
# =============================================================================

set -euo pipefail

BACKEND_URL="${BACKEND_URL:-http://localhost:8000}"
QUIET="${1:-}"
PASS=0
FAIL=0
TIMEOUT=10  # seconds per curl request

# ── Colour output (disabled when not a terminal)
if [ -t 1 ]; then
    RED='\033[0;31m'
    GREEN='\033[0;32m'
    YELLOW='\033[1;33m'
    NC='\033[0m'
else
    RED='' GREEN='' YELLOW='' NC=''
fi

_pass() { PASS=$((PASS+1)); [ "$QUIET" != "--quiet" ] && echo -e "  ${GREEN}✓${NC} $1"; }
_fail() { FAIL=$((FAIL+1)); echo -e "  ${RED}✗${NC} $1"; }
_warn() { echo -e "  ${YELLOW}⚠${NC} $1"; }
_header() { echo ""; echo "── $1"; }

echo "=============================================="
echo "  InvoiceFlow Health Check"
echo "  Target: $BACKEND_URL"
echo "  $(date)"
echo "=============================================="

# ── 1. Environment variables ───────────────────────────────────────────────
_header "Environment"

check_env() {
    local var="$1"
    if [ -n "${!var:-}" ]; then
        _pass "$var is set"
    else
        _warn "$var is not set (may be required)"
    fi
}

# Change to backend dir to source .env if present
if [ -f backend/.env ]; then
    set -a; source backend/.env 2>/dev/null || true; set +a
fi

check_env "DATABASE_URL"
check_env "SECRET_KEY"
# Never print the actual values — just confirm presence
[ -n "${OPENAI_API_KEY:-}" ] && _pass "OPENAI_API_KEY is set" || _warn "OPENAI_API_KEY not set (AI features disabled)"

# ── 2. Backend reachability ────────────────────────────────────────────────
_header "Backend Connectivity"

http_code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT "$BACKEND_URL/" 2>/dev/null || echo "000")

if [ "$http_code" -eq 200 ]; then
    _pass "Root endpoint reachable (HTTP 200)"
else
    _fail "Root endpoint returned HTTP $http_code (expected 200)"
fi

# ── 3. Health endpoint ─────────────────────────────────────────────────────
_header "Health Endpoint"

health_response=$(curl -s --max-time $TIMEOUT "$BACKEND_URL/health" 2>/dev/null || echo "{}")
health_status=$(echo "$health_response" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('status','unknown'))" 2>/dev/null || echo "parse_error")
db_status=$(echo "$health_response" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('database','unknown'))" 2>/dev/null || echo "parse_error")

if [ "$health_status" = "healthy" ]; then
    _pass "Application status: healthy"
elif [ "$health_status" = "degraded" ]; then
    _fail "Application status: degraded"
else
    _fail "Health endpoint returned unexpected status: $health_status"
fi

# ── 4. Database connectivity ───────────────────────────────────────────────
_header "Database"

if [ "$db_status" = "connected" ]; then
    _pass "Database connection: connected"
else
    _fail "Database connection: $db_status"
fi

db_check_code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT "$BACKEND_URL/db-check" 2>/dev/null || echo "000")
if [ "$db_check_code" -eq 200 ]; then
    _pass "DB-check endpoint: OK"
else
    _fail "DB-check endpoint: HTTP $db_check_code"
fi

# ── 5. Readiness probe ─────────────────────────────────────────────────────
_header "Readiness"

ready_code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT "$BACKEND_URL/ready" 2>/dev/null || echo "000")
if [ "$ready_code" -eq 200 ]; then
    _pass "Readiness probe: ready"
else
    _fail "Readiness probe: HTTP $ready_code"
fi

# ── 6. Auth API smoke test ─────────────────────────────────────────────────
_header "API Smoke Test"

auth_code=$(curl -s -o /dev/null -w "%{http_code}" \
    --max-time $TIMEOUT \
    -X POST "$BACKEND_URL/api/v1/auth/login" \
    -H "Content-Type: application/json" \
    -d '{"email":"health_check@example.com","password":"wrong"}' \
    2>/dev/null || echo "000")

# 401 means the auth endpoint is alive (correctly rejecting bad creds)
if [ "$auth_code" -eq 401 ]; then
    _pass "Auth API alive (correctly rejected bad credentials)"
elif [ "$auth_code" -eq 422 ]; then
    _pass "Auth API alive (validation layer active)"
else
    _fail "Auth API returned unexpected code: HTTP $auth_code"
fi

# ── 7. Metrics endpoint ────────────────────────────────────────────────────
_header "Metrics"

metrics_code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT "$BACKEND_URL/metrics" 2>/dev/null || echo "000")
if [ "$metrics_code" -eq 200 ]; then
    _pass "Metrics endpoint: OK"
else
    _fail "Metrics endpoint: HTTP $metrics_code"
fi

# ── Summary ────────────────────────────────────────────────────────────────
echo ""
echo "=============================================="
echo "  Results: $PASS passed, $FAIL failed"
echo "=============================================="

if [ "$FAIL" -gt 0 ]; then
    echo -e "  ${RED}HEALTH CHECK FAILED${NC}"
    exit 1
else
    echo -e "  ${GREEN}HEALTH CHECK PASSED${NC}"
    exit 0
fi
