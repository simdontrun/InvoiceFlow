#!/usr/bin/env bash
# =============================================================================
# InvoiceFlow API Smoke Test
# Quickly verifies that all major API endpoints are reachable and responding.
#
# Usage:
#   ./scripts/api_smoke_test.sh
#   BACKEND_URL=http://localhost:8000 ./scripts/api_smoke_test.sh
#
# Exit codes:
#   0 = all smoke tests passed
#   1 = one or more smoke tests failed
# =============================================================================

set -euo pipefail

BACKEND_URL="${BACKEND_URL:-http://localhost:8000}"
TIMEOUT=15
PASS=0
FAIL=0
SKIP=0

# ── Colour output
if [ -t 1 ]; then RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
else RED='' GREEN='' YELLOW='' NC=''; fi

echo "=============================================="
echo "  InvoiceFlow API Smoke Tests"
echo "  Target: $BACKEND_URL"
echo "  $(date)"
echo "=============================================="

# ── Helper: assert HTTP status code
assert_status() {
    local name="$1"
    local expected="$2"
    local actual="$3"

    if [ "$actual" = "$expected" ]; then
        PASS=$((PASS+1))
        [ "${VERBOSE:-}" = "1" ] && echo -e "  ${GREEN}✓${NC} $name (HTTP $actual)"
    else
        FAIL=$((FAIL+1))
        echo -e "  ${RED}✗${NC} $name — expected HTTP $expected, got HTTP $actual"
    fi
    return 0  # never fail the outer script on assertion failure
}

# ── 1. Platform endpoints ──────────────────────────────────────────────────
echo ""
echo "── Platform"

code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT "$BACKEND_URL/" 2>/dev/null || echo "000")
assert_status "GET / (root)" 200 "$code"

code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT "$BACKEND_URL/health" 2>/dev/null || echo "000")
assert_status "GET /health" 200 "$code"

code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT "$BACKEND_URL/ready" 2>/dev/null || echo "000")
assert_status "GET /ready" 200 "$code"

code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT "$BACKEND_URL/metrics" 2>/dev/null || echo "000")
assert_status "GET /metrics" 200 "$code"

code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT "$BACKEND_URL/db-check" 2>/dev/null || echo "000")
assert_status "GET /db-check" 200 "$code"

# ── 2. Auth endpoints ──────────────────────────────────────────────────────
echo ""
echo "── Authentication"

# Register with a unique email
UNIQUE_EMAIL="smoke_$(date +%s)@example.com"
PASS_WORD="Smoke#Test9!"

code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT \
    -X POST "$BACKEND_URL/api/v1/auth/register" \
    -H "Content-Type: application/json" \
    -d "{\"full_name\":\"Smoke Tester\",\"email\":\"$UNIQUE_EMAIL\",\"password\":\"$PASS_WORD\"}" \
    2>/dev/null || echo "000")
assert_status "POST /api/v1/auth/register (new user)" 200 "$code"

# Login
LOGIN_RESPONSE=$(curl -s --max-time $TIMEOUT \
    -X POST "$BACKEND_URL/api/v1/auth/login" \
    -H "Content-Type: application/json" \
    -d "{\"email\":\"$UNIQUE_EMAIL\",\"password\":\"$PASS_WORD\"}" \
    2>/dev/null || echo "{}")
LOGIN_CODE=$(echo "$LOGIN_RESPONSE" | python3 -c "import sys; print('200')" 2>/dev/null || echo "000")
TOKEN=$(echo "$LOGIN_RESPONSE" | python3 -c "import sys,json; print(json.load(sys.stdin).get('access_token',''))" 2>/dev/null || echo "")

if [ -n "$TOKEN" ]; then
    PASS=$((PASS+1))
    echo -e "  ${GREEN}✓${NC} POST /api/v1/auth/login — token obtained"
else
    FAIL=$((FAIL+1))
    echo -e "  ${RED}✗${NC} POST /api/v1/auth/login — no token in response"
fi

# Wrong password → 401
code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT \
    -X POST "$BACKEND_URL/api/v1/auth/login" \
    -H "Content-Type: application/json" \
    -d '{"email":"wrong@example.com","password":"wrong"}' \
    2>/dev/null || echo "000")
assert_status "POST /api/v1/auth/login (bad creds → 401)" 401 "$code"

# GET /me with token
if [ -n "$TOKEN" ]; then
    code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT \
        "$BACKEND_URL/api/v1/auth/me" \
        -H "Authorization: Bearer $TOKEN" \
        2>/dev/null || echo "000")
    assert_status "GET /api/v1/auth/me (authenticated)" 200 "$code"
fi

# ── 3. Customer endpoints ──────────────────────────────────────────────────
echo ""
echo "── Customers"

if [ -n "$TOKEN" ]; then
    # Create customer
    CUST_RESP=$(curl -s --max-time $TIMEOUT \
        -X POST "$BACKEND_URL/api/v1/customers" \
        -H "Authorization: Bearer $TOKEN" \
        -H "Content-Type: application/json" \
        -d '{"name":"Smoke Test Corp","email":"smoketest@example.com"}' \
        2>/dev/null || echo "{}")
    CUST_ID=$(echo "$CUST_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('id',''))" 2>/dev/null || echo "")

    if [ -n "$CUST_ID" ]; then
        PASS=$((PASS+1))
        echo -e "  ${GREEN}✓${NC} POST /api/v1/customers — created id=$CUST_ID"
    else
        FAIL=$((FAIL+1))
        echo -e "  ${RED}✗${NC} POST /api/v1/customers — failed to create"
    fi

    code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT \
        "$BACKEND_URL/api/v1/customers" \
        -H "Authorization: Bearer $TOKEN" \
        2>/dev/null || echo "000")
    assert_status "GET /api/v1/customers" 200 "$code"

    if [ -n "$CUST_ID" ]; then
        code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT \
            "$BACKEND_URL/api/v1/customers/$CUST_ID" \
            -H "Authorization: Bearer $TOKEN" \
            2>/dev/null || echo "000")
        assert_status "GET /api/v1/customers/{id}" 200 "$code"
    fi
else
    SKIP=$((SKIP+3))
    echo -e "  ${YELLOW}⤼${NC} Customer tests skipped (no auth token)"
fi

# ── 4. Invoice endpoints ───────────────────────────────────────────────────
echo ""
echo "── Invoices"

if [ -n "$TOKEN" ] && [ -n "$CUST_ID" ]; then
    INV_RESP=$(curl -s --max-time $TIMEOUT \
        -X POST "$BACKEND_URL/api/v1/invoices" \
        -H "Authorization: Bearer $TOKEN" \
        -H "Content-Type: application/json" \
        -d "{\"client_id\":$CUST_ID,\"due_date\":\"2027-12-31T00:00:00Z\",\"items\":[{\"description\":\"Smoke Test\",\"quantity\":\"1\",\"unit_price\":\"100.00\"}]}" \
        2>/dev/null || echo "{}")
    INV_ID=$(echo "$INV_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('id',''))" 2>/dev/null || echo "")

    if [ -n "$INV_ID" ]; then
        PASS=$((PASS+1))
        echo -e "  ${GREEN}✓${NC} POST /api/v1/invoices — created id=$INV_ID"
    else
        FAIL=$((FAIL+1))
        echo -e "  ${RED}✗${NC} POST /api/v1/invoices — failed: $(echo $INV_RESP | head -c 200)"
    fi

    code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT \
        "$BACKEND_URL/api/v1/invoices" \
        -H "Authorization: Bearer $TOKEN" \
        2>/dev/null || echo "000")
    assert_status "GET /api/v1/invoices" 200 "$code"

    if [ -n "$INV_ID" ]; then
        code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT \
            "$BACKEND_URL/api/v1/invoices/$INV_ID" \
            -H "Authorization: Bearer $TOKEN" \
            2>/dev/null || echo "000")
        assert_status "GET /api/v1/invoices/{id}" 200 "$code"
    fi
else
    SKIP=$((SKIP+3))
    echo -e "  ${YELLOW}⤼${NC} Invoice tests skipped"
fi

# ── 5. Negative cases ─────────────────────────────────────────────────────
echo ""
echo "── Negative Cases"

code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT \
    "$BACKEND_URL/api/v1/customers" \
    2>/dev/null || echo "000")
assert_status "GET /api/v1/customers (unauthenticated → 401)" 401 "$code"

code=$(curl -s -o /dev/null -w "%{http_code}" --max-time $TIMEOUT \
    "$BACKEND_URL/api/v1/invoices/999999" \
    -H "Authorization: Bearer ${TOKEN:-invalid}" \
    2>/dev/null || echo "000")
assert_status "GET /api/v1/invoices/999999 (not found → 404)" 404 "$code"

# ── Summary ────────────────────────────────────────────────────────────────
echo ""
echo "=============================================="
echo "  Results: $PASS passed, $FAIL failed, $SKIP skipped"
echo "=============================================="

if [ $FAIL -gt 0 ]; then
    echo -e "  ${RED}SMOKE TEST FAILED${NC}"
    exit 1
else
    echo -e "  ${GREEN}SMOKE TEST PASSED${NC}"
    exit 0
fi
