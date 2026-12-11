#!/usr/bin/env bash
# =============================================================================
# InvoiceFlow Log Analysis Script
# Parses application logs to identify errors, slow requests, auth failures.
#
# Usage:
#   ./scripts/analyze_logs.sh                       # analyze stdin / last 1000 lines
#   ./scripts/analyze_logs.sh /path/to/app.log
#   ./scripts/analyze_logs.sh /path/to/app.log --tail 500
#   cat app.log | ./scripts/analyze_logs.sh
#
# Exit codes:
#   0 = no critical issues found
#   1 = ERROR or 5xx events found
# =============================================================================

set -euo pipefail

LOG_FILE="${1:-}"
TAIL_LINES="${3:-1000}"
CRITICAL=0

# ── Colour output
if [ -t 1 ]; then RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'
else RED='' GREEN='' YELLOW='' CYAN='' NC=''; fi

# ── Determine log source
if [ -n "$LOG_FILE" ] && [ "$LOG_FILE" != "--tail" ]; then
    if [ ! -f "$LOG_FILE" ]; then
        echo -e "${RED}Log file not found: $LOG_FILE${NC}" >&2
        exit 1
    fi
    LOG_DATA=$(tail -n "$TAIL_LINES" "$LOG_FILE")
elif [ ! -t 0 ]; then
    LOG_DATA=$(cat)
else
    echo "No log file provided and no stdin. Usage: $0 [log_file]"
    exit 0
fi

echo "=============================================="
echo "  InvoiceFlow Log Analysis"
echo "  Analyzed: $(date)"
echo "=============================================="

# ── Helper: count matches safely
_count() {
    local pattern="$1"
    local count
    count=$(echo "$LOG_DATA" | grep -c "$pattern" 2>/dev/null) || count=0
    echo "$count"
}

# ── 1. ERROR messages ──────────────────────────────────────────────────────
echo ""
echo "── ERROR Messages"
ERROR_COUNT=$(_count "| ERROR")
if [ "$ERROR_COUNT" -gt 0 ]; then
    echo -e "  ${RED}Found $ERROR_COUNT ERROR entries${NC}"
    echo "$LOG_DATA" | grep "| ERROR" | tail -10 | sed 's/^/    /'
    CRITICAL=$((CRITICAL+1))
else
    echo -e "  ${GREEN}No ERROR entries found${NC}"
fi

# ── 2. WARNING messages ────────────────────────────────────────────────────
echo ""
echo "── WARNING Messages"
WARN_COUNT=$(_count "| WARNING")
if [ "$WARN_COUNT" -gt 0 ]; then
    echo -e "  ${YELLOW}Found $WARN_COUNT WARNING entries${NC}"
    echo "$LOG_DATA" | grep "| WARNING" | tail -5 | sed 's/^/    /'
else
    echo -e "  ${GREEN}No WARNING entries${NC}"
fi

# ── 3. HTTP 4xx errors ─────────────────────────────────────────────────────
echo ""
echo "── HTTP 4xx Client Errors"
HTTP4XX=$(echo "$LOG_DATA" | grep -E "→ 4[0-9]{2}" | wc -l | tr -d ' ')
echo "  Total 4xx responses: $HTTP4XX"
if [ "$HTTP4XX" -gt 0 ]; then
    echo "  Top endpoints with 4xx:"
    echo "$LOG_DATA" | grep -E "→ 4[0-9]{2}" | \
        awk '{for(i=1;i<=NF;i++) if($i~/^(GET|POST|PUT|PATCH|DELETE)$/) print $i, $(i+1)}' | \
        sort | uniq -c | sort -rn | head -5 | sed 's/^/    /'
fi

# ── 4. HTTP 5xx errors ─────────────────────────────────────────────────────
echo ""
echo "── HTTP 5xx Server Errors"
HTTP5XX=$(echo "$LOG_DATA" | grep -E "→ 5[0-9]{2}" | wc -l | tr -d ' ')
if [ "$HTTP5XX" -gt 0 ]; then
    echo -e "  ${RED}Found $HTTP5XX 5xx responses${NC}"
    echo "$LOG_DATA" | grep -E "→ 5[0-9]{2}" | tail -10 | sed 's/^/    /'
    CRITICAL=$((CRITICAL+1))
else
    echo -e "  ${GREEN}No 5xx responses${NC}"
fi

# ── 5. Slow requests (>1000ms) ─────────────────────────────────────────────
echo ""
echo "── Slow Requests (>1000ms)"
SLOW=$(echo "$LOG_DATA" | grep -E "\([0-9]{4,}ms\)" | wc -l | tr -d ' ')
if [ "$SLOW" -gt 0 ]; then
    echo -e "  ${YELLOW}Found $SLOW slow requests${NC}"
    echo "$LOG_DATA" | grep -E "\([0-9]{4,}ms\)" | tail -5 | sed 's/^/    /'
else
    echo -e "  ${GREEN}No requests exceeded 1000ms${NC}"
fi

# ── 6. Failed authentication attempts ─────────────────────────────────────
echo ""
echo "── Failed Authentication"
AUTH_FAIL=$(echo "$LOG_DATA" | grep -i "invalid email or password\|authentication required\|token is invalid\|credentials invalid" | wc -l | tr -d ' ')
echo "  Failed auth attempts: $AUTH_FAIL"
if [ "$AUTH_FAIL" -gt 20 ]; then
    echo -e "  ${YELLOW}Warning: High number of auth failures ($AUTH_FAIL) — possible brute-force${NC}"
fi

# ── 7. Rate limiting events ────────────────────────────────────────────────
echo ""
echo "── Rate Limiting"
RATE_LIMIT=$(echo "$LOG_DATA" | grep -E "429|rate limit" | wc -l | tr -d ' ')
if [ "$RATE_LIMIT" -gt 0 ]; then
    echo -e "  ${YELLOW}Found $RATE_LIMIT rate limit events${NC}"
else
    echo -e "  ${GREEN}No rate limit events${NC}"
fi

# ── 8. Migration events ────────────────────────────────────────────────────
echo ""
echo "── Migration Activity"
MIG_PASS=$(echo "$LOG_DATA" | grep "MIGRATED customer\|MIGRATED invoice" | wc -l | tr -d ' ')
MIG_FAIL=$(echo "$LOG_DATA" | grep "migration rolled back\|migration failed" | wc -l | tr -d ' ')
MIG_SKIP=$(echo "$LOG_DATA" | grep "SKIP.*already migrated" | wc -l | tr -d ' ')
echo "  Records migrated : $MIG_PASS"
echo "  Records skipped  : $MIG_SKIP"
[ "$MIG_FAIL" -gt 0 ] && echo -e "  ${RED}Migration failures: $MIG_FAIL${NC}" && CRITICAL=$((CRITICAL+1)) \
    || echo -e "  ${GREEN}No migration failures${NC}"

# ── 9. Request volume summary ──────────────────────────────────────────────
echo ""
echo "── Request Volume"
TOTAL=$(echo "$LOG_DATA" | grep -E "(GET|POST|PUT|PATCH|DELETE)" | grep "→ [0-9]" | wc -l | tr -d ' ')
SUCCESS=$(echo "$LOG_DATA" | grep -E "→ 2[0-9]{2}" | wc -l | tr -d ' ')
echo "  Total logged requests : $TOTAL"
echo "  Successful (2xx)      : $SUCCESS"

# ── Summary ────────────────────────────────────────────────────────────────
echo ""
echo "=============================================="
echo "  ANALYSIS SUMMARY"
echo "  Errors       : $ERROR_COUNT"
echo "  5xx responses: $HTTP5XX"
echo "  Auth failures: $AUTH_FAIL"
echo "  Slow requests: $SLOW"
echo "  Rate limits  : $RATE_LIMIT"
echo "=============================================="

if [ $CRITICAL -gt 0 ]; then
    echo -e "  ${RED}CRITICAL ISSUES FOUND — review required${NC}"
    exit 1
else
    echo -e "  ${GREEN}No critical issues found${NC}"
    exit 0
fi
