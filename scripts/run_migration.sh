#!/usr/bin/env bash
# =============================================================================
# InvoiceFlow Migration Automation Script
# Runs pre-validation, migration, post-validation, and sign-off reporting.
#
# Usage:
#   ./scripts/run_migration.sh --dry-run
#   ./scripts/run_migration.sh
#   ./scripts/run_migration.sh --cohort CUST-001,CUST-002
#   ./scripts/run_migration.sh --batch-size 25
#
# Exit codes:
#   0 = migration successful (PASS status)
#   1 = migration failed or critical validation errors
# =============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
REPORTS_DIR="$PROJECT_ROOT/reports/migration"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
LOG_FILE="$REPORTS_DIR/migration_run_$TIMESTAMP.log"

# Defaults
DRY_RUN=""
COHORT=""
BATCH_SIZE="50"
CUSTOMERS_CSV="$PROJECT_ROOT/migration/sample_data/legacy_customers.csv"
INVOICES_CSV="$PROJECT_ROOT/migration/sample_data/legacy_invoices.csv"
DATABASE_URL="${DATABASE_URL:-sqlite:///./migration_target.db}"

mkdir -p "$REPORTS_DIR"

# ── Colour output
if [ -t 1 ]; then RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
else RED='' GREEN='' YELLOW='' NC=''; fi

# ── Parse arguments
while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run)     DRY_RUN="--dry-run" ;;
        --cohort)      COHORT="--cohort $2"; shift ;;
        --batch-size)  BATCH_SIZE="$2"; shift ;;
        --db)          DATABASE_URL="$2"; shift ;;
        *) echo "Unknown argument: $1"; exit 1 ;;
    esac
    shift
done

echo "=============================================="
echo "  InvoiceFlow Migration Runner"
echo "  Mode: ${DRY_RUN:-LIVE}"
echo "  DB  : $DATABASE_URL"
echo "  $(date)"
echo "=============================================="

# ── Environment
export DATABASE_URL
export SECRET_KEY="${SECRET_KEY:-migration-secret-key-32-chars-long!!}"
export OPENAI_API_KEY="${OPENAI_API_KEY:-sk-placeholder}"

# ── Pre-validation check
echo ""
echo "── Step 1: Validating source CSV files"

if [ ! -f "$CUSTOMERS_CSV" ]; then
    echo -e "  ${RED}✗ Customers CSV not found: $CUSTOMERS_CSV${NC}"
    exit 1
fi
echo "  ✓ Customers CSV: $CUSTOMERS_CSV"

if [ ! -f "$INVOICES_CSV" ]; then
    echo -e "  ${RED}✗ Invoices CSV not found: $INVOICES_CSV${NC}"
    exit 1
fi
echo "  ✓ Invoices CSV: $INVOICES_CSV"

# Count source records
CUST_COUNT=$(tail -n +2 "$CUSTOMERS_CSV" | wc -l | tr -d ' ')
INV_COUNT=$(tail -n +2 "$INVOICES_CSV" | wc -l | tr -d ' ')
echo "  ✓ Source customers: $CUST_COUNT records"
echo "  ✓ Source invoices : $INV_COUNT records"

# ── Run migration
echo ""
echo "── Step 2: Running migration pipeline"

cd "$PROJECT_ROOT"
set +e
python3 migration/migrate.py \
    --customers-csv "$CUSTOMERS_CSV" \
    --invoices-csv "$INVOICES_CSV" \
    --database-url "$DATABASE_URL" \
    --batch-size "$BATCH_SIZE" \
    $DRY_RUN \
    $COHORT \
    2>&1 | tee "$LOG_FILE"
MIGRATION_EXIT=$?
set -e

# ── Find the latest sign-off report
LATEST_SIGNOFF=$(ls -t "$REPORTS_DIR"/migration_signoff_*.txt 2>/dev/null | head -1 || true)
LATEST_JSON=$(ls -t "$REPORTS_DIR"/migration_*.json 2>/dev/null | head -1 || true)

# ── Print sign-off
if [ -n "$LATEST_SIGNOFF" ]; then
    echo ""
    echo "── Step 3: Migration Sign-Off Report"
    cat "$LATEST_SIGNOFF"
fi

# ── Summary
echo ""
echo "=============================================="
echo "  Artifacts:"
[ -n "$LATEST_JSON" ]    && echo "  JSON report : $LATEST_JSON"
[ -n "$LATEST_SIGNOFF" ] && echo "  Sign-off    : $LATEST_SIGNOFF"
echo "  Run log     : $LOG_FILE"
echo "=============================================="

if [ $MIGRATION_EXIT -eq 0 ]; then
    echo -e "  ${GREEN}MIGRATION COMPLETED SUCCESSFULLY${NC}"
else
    echo -e "  ${RED}MIGRATION FAILED (exit code: $MIGRATION_EXIT)${NC}"
fi
echo "=============================================="

exit $MIGRATION_EXIT
