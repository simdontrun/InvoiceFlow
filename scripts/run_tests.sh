#!/usr/bin/env bash
# =============================================================================
# InvoiceFlow Automated Test Runner
# Runs the full test suite and generates reports.
#
# Usage:
#   ./scripts/run_tests.sh                     # run all tests
#   ./scripts/run_tests.sh --unit              # unit tests only
#   ./scripts/run_tests.sh --integration       # integration tests only
#   ./scripts/run_tests.sh --regression        # regression suite only
#   ./scripts/run_tests.sh --migration         # migration tests only
#   ./scripts/run_tests.sh --fast              # skip slow tests
#
# Exit codes:
#   0 = all tests passed
#   1 = one or more tests failed
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
REPORTS_DIR="$PROJECT_ROOT/reports/testing"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
LOG_FILE="$REPORTS_DIR/test_run_$TIMESTAMP.log"
MODE="${1:-all}"

mkdir -p "$REPORTS_DIR"

# ── Colour output
if [ -t 1 ]; then RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
else RED='' GREEN='' YELLOW='' NC=''; fi

echo "=============================================="
echo "  InvoiceFlow Test Runner"
echo "  Mode: $MODE"
echo "  $(date)"
echo "=============================================="

# ── Environment setup
export DATABASE_URL="sqlite:///./test_suite.db"
export SECRET_KEY="test-secret-key-for-ci-only-do-not-use-prod-32ch"
export OPENAI_API_KEY="sk-test-placeholder"
export RATE_LIMIT_REQUESTS="10000"
export RATE_LIMIT_WINDOW="1"

# ── Determine which tests to run
case "$MODE" in
    --unit)        TEST_PATH="$PROJECT_ROOT/tests/unit/" ;;
    --integration) TEST_PATH="$PROJECT_ROOT/tests/integration/" ;;
    --regression)  TEST_PATH="$PROJECT_ROOT/tests/regression/" ;;
    --migration)   TEST_PATH="$PROJECT_ROOT/tests/migration/" ;;
    --fast)        TEST_PATH="$PROJECT_ROOT/tests/unit/ $PROJECT_ROOT/tests/integration/" ;;
    all|*)         TEST_PATH="$PROJECT_ROOT/tests/" ;;
esac

echo "Running tests in: $TEST_PATH"
echo "Log file: $LOG_FILE"
echo ""

# ── Run pytest
cd "$PROJECT_ROOT"

set +e
python3 -m pytest $TEST_PATH \
    --pythonpath backend \
    --tb=short \
    -v \
    --html="$REPORTS_DIR/test_report_$TIMESTAMP.html" \
    --self-contained-html \
    --junitxml="$REPORTS_DIR/junit_$TIMESTAMP.xml" \
    --cov=backend/app \
    --cov-report="html:$REPORTS_DIR/coverage_$TIMESTAMP" \
    --cov-report="term-missing" \
    2>&1 | tee "$LOG_FILE"
EXIT_CODE=$?
set -e

# ── Report outcome
echo ""
echo "=============================================="
if [ $EXIT_CODE -eq 0 ]; then
    echo -e "  ${GREEN}ALL TESTS PASSED${NC}"
    echo "  HTML report  : $REPORTS_DIR/test_report_$TIMESTAMP.html"
    echo "  Coverage     : $REPORTS_DIR/coverage_$TIMESTAMP/index.html"
    echo "  JUnit XML    : $REPORTS_DIR/junit_$TIMESTAMP.xml"
else
    echo -e "  ${RED}TESTS FAILED (exit code: $EXIT_CODE)${NC}"
    echo "  Review log   : $LOG_FILE"
fi
echo "=============================================="

exit $EXIT_CODE
