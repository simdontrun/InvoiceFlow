"""
Migration framework tests.

Covers: successful migration, validation rejections, duplicate detection,
orphan invoices, negative amounts, bad dates, financial reconciliation,
idempotency (repeated run), and rollback on failure.
"""

from __future__ import annotations

import os
import sys
from decimal import Decimal
from pathlib import Path

import pytest

# ---------------------------------------------------------------------------
# Path setup
# ---------------------------------------------------------------------------
_root = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(_root / "backend"))
os.environ.setdefault("DATABASE_URL", "sqlite:///./migration_test.db")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-ci-only-do-not-use-prod-32ch")
os.environ.setdefault("OPENAI_API_KEY", "sk-placeholder")

from migration.migrate import (  # noqa: E402
    Extractor,
    Validator,
    CustomerRecord,
    InvoiceRecord,
    run_migration,
    _parse_date,
    _parse_amount,
    _normalize_status,
)


# ===========================================================================
# Helper fixtures
# ===========================================================================

CUSTOMERS_CSV = str(_root / "migration/sample_data/legacy_customers.csv")
INVOICES_CSV = str(_root / "migration/sample_data/legacy_invoices.csv")
TEST_DB = "sqlite:///./migration_test.db"


# ===========================================================================
# UNIT: Parser helpers
# ===========================================================================

class TestParserHelpers:

    def test_parse_valid_date(self):
        d = _parse_date("2024-01-15")
        assert d is not None
        assert d.year == 2024

    def test_parse_invalid_date_returns_none(self):
        assert _parse_date("not-a-date") is None
        assert _parse_date("") is None
        assert _parse_date(None) is None

    def test_parse_valid_amount(self):
        assert _parse_amount("1500.00") == Decimal("1500.00")
        assert _parse_amount("0") == Decimal("0")
        assert _parse_amount("12,500.00") == Decimal("12500.00")

    def test_parse_invalid_amount_returns_none(self):
        assert _parse_amount("not-a-number") is None
        assert _parse_amount("") is None

    def test_normalize_status_maps_legacy_values(self):
        assert _normalize_status("open") == "pending"
        assert _normalize_status("complete") == "paid"
        assert _normalize_status("past_due") == "overdue"
        assert _normalize_status("paid") == "paid"  # pass-through


# ===========================================================================
# UNIT: Extractor
# ===========================================================================

class TestExtractor:

    def test_extract_customers_reads_all_rows(self):
        ext = Extractor()
        rows = ext.extract_customers(CUSTOMERS_CSV)
        assert len(rows) > 0
        assert "legacy_id" in rows[0]
        assert "name" in rows[0]

    def test_extract_invoices_reads_all_rows(self):
        ext = Extractor()
        rows = ext.extract_invoices(INVOICES_CSV)
        assert len(rows) > 0
        assert "legacy_invoice_id" in rows[0]
        assert "amount" in rows[0]


# ===========================================================================
# UNIT: Validator — customer rules
# ===========================================================================

class TestCustomerValidator:

    def _make_customer(self, **overrides) -> dict:
        base = {"legacy_id": "CUST-T01", "name": "Test Co", "email": "test@example.com",
                "phone": "555-0100", "address": "", "city": "", "country": "US",
                "company_name": "", "notes": "", "created_date": "2024-01-01"}
        return {**base, **overrides}

    def test_valid_customer_passes(self):
        v = Validator()
        valid, rejected = v.validate_customers([self._make_customer()])
        assert len(valid) == 1
        assert len(rejected) == 0

    def test_missing_name_rejected(self):
        v = Validator()
        valid, rejected = v.validate_customers([self._make_customer(name="")])
        assert len(valid) == 0
        assert "name" in rejected[0]["reason"].lower()

    def test_missing_legacy_id_rejected(self):
        v = Validator()
        valid, rejected = v.validate_customers([self._make_customer(legacy_id="")])
        assert len(valid) == 0
        assert "legacy_id" in rejected[0]["reason"].lower()

    def test_duplicate_legacy_id_rejected(self):
        v = Validator()
        c1 = self._make_customer(legacy_id="CUST-DUP", name="First")
        c2 = self._make_customer(legacy_id="CUST-DUP", name="Duplicate")
        valid, rejected = v.validate_customers([c1, c2])
        assert len(valid) == 1    # first one accepted
        assert len(rejected) == 1  # second rejected as duplicate
        assert "duplicate" in rejected[0]["reason"].lower()

    def test_real_csv_has_expected_rejections(self):
        """Validate the sample CSV produces known rejections (empty name + duplicate)."""
        v = Validator()
        ext = Extractor()
        rows = ext.extract_customers(CUSTOMERS_CSV)
        _, rejected = v.validate_customers(rows)
        reasons = [r["reason"].lower() for r in rejected]
        assert any("name" in r for r in reasons)      # CUST-009 missing name
        assert any("duplicate" in r for r in reasons)  # CUST-001 appears twice


# ===========================================================================
# UNIT: Validator — invoice rules
# ===========================================================================

class TestInvoiceValidator:

    _VALID_CUST_IDS = {"CUST-001", "CUST-002", "CUST-003"}

    def _make_invoice(self, **overrides) -> dict:
        base = {
            "legacy_invoice_id": "INV-T-001",
            "legacy_customer_id": "CUST-001",
            "description": "Test service",
            "amount": "1000.00",
            "currency": "USD",
            "issue_date": "2024-01-01",
            "due_date": "2024-01-31",
            "status": "paid",
            "notes": "",
        }
        return {**base, **overrides}

    def test_valid_invoice_passes(self):
        v = Validator()
        valid, rejected = v.validate_invoices([self._make_invoice()], self._VALID_CUST_IDS)
        assert len(valid) == 1
        assert len(rejected) == 0

    def test_missing_customer_reference_rejected(self):
        v = Validator()
        _, rejected = v.validate_invoices(
            [self._make_invoice(legacy_customer_id="CUST-999")],
            self._VALID_CUST_IDS,
        )
        assert len(rejected) == 1
        assert "customer" in rejected[0]["reason"].lower()

    def test_negative_amount_rejected(self):
        v = Validator()
        _, rejected = v.validate_invoices(
            [self._make_invoice(amount="-500.00")],
            self._VALID_CUST_IDS,
        )
        assert len(rejected) == 1
        assert "negative" in rejected[0]["reason"].lower()

    def test_invalid_date_rejected(self):
        v = Validator()
        _, rejected = v.validate_invoices(
            [self._make_invoice(issue_date="not-a-date")],
            self._VALID_CUST_IDS,
        )
        assert len(rejected) == 1
        assert "date" in rejected[0]["reason"].lower()

    def test_unsupported_currency_rejected(self):
        v = Validator()
        _, rejected = v.validate_invoices(
            [self._make_invoice(currency="XYZ")],
            self._VALID_CUST_IDS,
        )
        assert len(rejected) == 1
        assert "currency" in rejected[0]["reason"].lower()

    def test_real_csv_has_expected_rejections(self):
        """Sample invoice CSV should reject the orphan + bad-date rows."""
        v = Validator()
        ext = Extractor()
        cust_rows = ext.extract_customers(CUSTOMERS_CSV)
        inv_rows = ext.extract_invoices(INVOICES_CSV)

        valid_custs, _ = v.validate_customers(cust_rows)
        valid_ids = {c.legacy_id for c in valid_custs}

        _, rejected = v.validate_invoices(inv_rows, valid_ids)
        reasons = [r["reason"].lower() for r in rejected]
        # INV-L-013 references CUST-999 (not in valid set) → customer ref rejection
        assert any("customer" in r for r in reasons), f"Expected customer rejection, got: {reasons}"
        # INV-L-019 has bad issue_date → date rejection
        assert any("date" in r for r in reasons), f"Expected date rejection, got: {reasons}"
        # At least 2 rejections
        assert len(rejected) >= 2


# ===========================================================================
# INTEGRATION: Full pipeline — dry-run
# ===========================================================================

class TestMigrationDryRun:

    def test_dry_run_completes_with_pass_status(self):
        """In dry-run mode, no DB writes happen; the status should be PASS
        because validation succeeded (there are valid records to migrate)."""
        result = run_migration(
            customers_csv=CUSTOMERS_CSV,
            invoices_csv=INVOICES_CSV,
            database_url=TEST_DB,
            dry_run=True,
        )
        # Dry-run result status is PASS when pipeline runs without critical errors
        # (reconciliation is skipped in dry-run; errors list must be empty)
        assert result.status == "PASS", f"Errors: {result.errors}"

    def test_dry_run_counts_source_records(self):
        result = run_migration(
            customers_csv=CUSTOMERS_CSV,
            invoices_csv=INVOICES_CSV,
            database_url=TEST_DB,
            dry_run=True,
        )
        assert result.customers_source_total > 0
        assert result.invoices_source_total > 0

    def test_dry_run_identifies_rejections(self):
        result = run_migration(
            customers_csv=CUSTOMERS_CSV,
            invoices_csv=INVOICES_CSV,
            database_url=TEST_DB,
            dry_run=True,
        )
        assert result.customers_invalid > 0
        assert result.invoices_invalid > 0

    def test_dry_run_does_not_write_to_db(self):
        """After a dry run, no customers should exist in the target DB."""
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from app.database import Base
        from app import models

        engine = create_engine(TEST_DB, connect_args={"check_same_thread": False})
        Base.metadata.create_all(bind=engine)
        Session = sessionmaker(bind=engine)

        # Count before
        s = Session()
        before = s.query(models.Client).count()
        s.close()

        run_migration(
            customers_csv=CUSTOMERS_CSV,
            invoices_csv=INVOICES_CSV,
            database_url=TEST_DB,
            dry_run=True,
        )

        s = Session()
        after = s.query(models.Client).count()
        s.close()

        assert after == before  # dry-run must not write


# ===========================================================================
# INTEGRATION: Full pipeline — live migration
# ===========================================================================

class TestMigrationLive:
    """Uses a fresh DB file so previous idempotent tests don't interfere."""

    _DB = "sqlite:///./migration_live_test.db"

    def setup_method(self):
        """Remove the live test DB before each test method so every test starts fresh."""
        import os
        db_path = self._DB.replace("sqlite:///./", "")
        if os.path.exists(db_path):
            os.remove(db_path)

    def test_live_migration_migrates_valid_records(self):
        result = run_migration(
            customers_csv=CUSTOMERS_CSV,
            invoices_csv=INVOICES_CSV,
            database_url=self._DB,
            dry_run=False,
        )
        assert result.customers_migrated > 0
        assert result.invoices_migrated > 0
        assert result.status == "PASS", f"Errors: {result.errors}"

    def test_live_migration_idempotent(self):
        """Running migration twice must not duplicate records."""
        from sqlalchemy import create_engine
        from sqlalchemy.orm import sessionmaker
        from app import models

        engine = create_engine(self._DB, connect_args={"check_same_thread": False})
        Session = sessionmaker(bind=engine)

        # First run
        run_migration(CUSTOMERS_CSV, INVOICES_CSV, self._DB, dry_run=False)

        s = Session()
        after_first = s.query(models.Client).count()
        inv_first = s.query(models.Invoice).count()
        s.close()

        # Second run — idempotency check
        result2 = run_migration(CUSTOMERS_CSV, INVOICES_CSV, self._DB, dry_run=False)

        s = Session()
        after_second = s.query(models.Client).count()
        inv_second = s.query(models.Invoice).count()
        s.close()

        assert after_second == after_first
        assert inv_second == inv_first
        assert result2.customers_duplicate > 0

    def test_financial_reconciliation_passes(self):
        """Source and target totals for migrated invoices must match within $0.01."""
        result = run_migration(
            customers_csv=CUSTOMERS_CSV,
            invoices_csv=INVOICES_CSV,
            database_url=self._DB,
            dry_run=False,
        )
        # source_total_amount = sum of amounts processed in this run
        # target_total_amount = same amount accumulated during loader
        diff = abs(result.source_total_amount - result.target_total_amount)
        assert diff <= Decimal("0.01"), (
            f"Reconciliation failed: source={result.source_total_amount}, "
            f"target={result.target_total_amount}, diff={diff}"
        )


# ===========================================================================
# INTEGRATION: Cohort migration
# ===========================================================================

class TestCohortMigration:

    def test_cohort_migration_only_migrates_specified_customers(self):
        """With cohort CUST-001,CUST-002, source includes both occurrences of CUST-001 from CSV."""
        result = run_migration(
            customers_csv=CUSTOMERS_CSV,
            invoices_csv=INVOICES_CSV,
            database_url=TEST_DB,
            dry_run=True,
            cohort=["CUST-001", "CUST-002"],
        )
        # CUST-001 appears twice in the CSV (original + duplicate) = 3 source rows total
        assert result.customers_source_total <= 3
        # Only customers matching the cohort are considered — not the full 13
        assert result.customers_source_total < 10
        assert result.status == "PASS"
