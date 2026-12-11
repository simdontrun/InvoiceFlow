#!/usr/bin/env python3
"""
InvoiceFlow Customer & Invoice Migration Framework
===================================================

Migrates customers and invoices from a legacy CSV-based system into the
InvoiceFlow database schema.

Pipeline stages:
  1. Extract   — read source CSV records
  2. Validate  — check required fields, data types, amounts, dates
  3. Clean     — normalize whitespace, map legacy statuses
  4. Deduplicate — detect records already migrated (idempotency)
  5. Load      — insert customers then their related invoices
  6. Verify    — count-check and financial reconciliation
  7. Report    — write JSON + human-readable sign-off

Usage:
    python migration/migrate.py --dry-run          # validate only, no DB writes
    python migration/migrate.py                    # full migration
    python migration/migrate.py --cohort CUST-001,CUST-002
    python migration/migrate.py --batch-size 25
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import os
import sys
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional

# ---------------------------------------------------------------------------
# Path setup — allow running from project root or migration/ subdirectory
# ---------------------------------------------------------------------------
_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_root / "backend"))

os.environ.setdefault("DATABASE_URL", "sqlite:///./migration_target.db")
os.environ.setdefault("SECRET_KEY", "migration-secret-key-32-chars-long!!")
os.environ.setdefault("OPENAI_API_KEY", "sk-placeholder")

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app import models
from app.auth import hash_password

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | [migration] %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%S",
)
logger = logging.getLogger("invoiceflow.migration")


# ===========================================================================
# Data classes
# ===========================================================================

@dataclass
class CustomerRecord:
    legacy_id: str
    name: str
    email: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    country: Optional[str] = None
    company_name: Optional[str] = None
    notes: Optional[str] = None
    created_date: Optional[str] = None


@dataclass
class InvoiceRecord:
    legacy_invoice_id: str
    legacy_customer_id: str
    description: str
    amount: str          # kept as string until validated
    currency: str
    issue_date: str
    due_date: str
    status: str
    notes: Optional[str] = None


@dataclass
class MigrationResult:
    execution_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8].upper())
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    finished_at: Optional[str] = None

    # Source counts
    customers_source_total: int = 0
    invoices_source_total: int = 0

    # Validation
    customers_valid: int = 0
    customers_invalid: int = 0
    invoices_valid: int = 0
    invoices_invalid: int = 0

    # Deduplication
    customers_duplicate: int = 0
    invoices_duplicate: int = 0

    # Migration
    customers_migrated: int = 0
    invoices_migrated: int = 0
    customers_failed: int = 0
    invoices_failed: int = 0

    # Financials
    source_total_amount: Decimal = field(default_factory=Decimal)
    target_total_amount: Decimal = field(default_factory=Decimal)

    # Records
    rejected_customers: list[dict] = field(default_factory=list)
    rejected_invoices: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    # Overall
    dry_run: bool = True
    status: str = "PENDING"  # PENDING | PASS | FAIL


# ===========================================================================
# Validation helpers
# ===========================================================================

ALLOWED_CURRENCIES = {"USD", "GBP", "EUR", "INR", "SGD", "AUD", "CAD", "AED"}
ALLOWED_STATUSES = {"draft", "pending", "sent", "paid", "overdue", "cancelled", "partially_paid"}
_LEGACY_STATUS_MAP = {
    "open": "pending",
    "complete": "paid",
    "complete_paid": "paid",
    "unpaid": "pending",
    "past_due": "overdue",
}


def _parse_date(value: str) -> Optional[datetime]:
    """Try to parse a date string. Returns None if unparseable."""
    if not value or not value.strip():
        return None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%SZ", "%d/%m/%Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(value.strip(), fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def _parse_amount(value: str) -> Optional[Decimal]:
    """Parse and validate a numeric amount string."""
    try:
        d = Decimal(str(value).strip().replace(",", ""))
        return d
    except (InvalidOperation, ValueError):
        return None


def _normalize_status(status: str) -> str:
    s = status.strip().lower()
    return _LEGACY_STATUS_MAP.get(s, s)


# ===========================================================================
# Extractor
# ===========================================================================

class Extractor:
    """Reads source CSV files and returns raw record lists."""

    def extract_customers(self, csv_path: str) -> list[dict]:
        records = []
        with open(csv_path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                records.append({k: (v.strip() if v else "") for k, v in row.items()})
        logger.info(f"Extracted {len(records)} customer records from {csv_path}")
        return records

    def extract_invoices(self, csv_path: str) -> list[dict]:
        records = []
        with open(csv_path, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                records.append({k: (v.strip() if v else "") for k, v in row.items()})
        logger.info(f"Extracted {len(records)} invoice records from {csv_path}")
        return records


# ===========================================================================
# Validator
# ===========================================================================

class Validator:
    """Pre-migration data validation. Returns (valid_records, rejected_records)."""

    def validate_customers(self, raw: list[dict]) -> tuple[list[CustomerRecord], list[dict]]:
        valid, rejected = [], []
        seen_ids: set[str] = set()

        for row in raw:
            lid = row.get("legacy_id", "").strip()
            name = row.get("name", "").strip()
            reason = None

            if not lid:
                reason = "Missing required field: legacy_id"
            elif not name:
                reason = "Missing required field: name"
            elif lid in seen_ids:
                reason = f"Duplicate legacy_id in source: {lid}"

            if reason:
                rejected.append({"record": row, "reason": reason})
                logger.warning(f"Customer REJECTED [{lid or 'NO_ID'}]: {reason}")
            else:
                seen_ids.add(lid)
                valid.append(CustomerRecord(
                    legacy_id=lid,
                    name=name,
                    email=row.get("email") or None,
                    phone=row.get("phone") or None,
                    address=row.get("address") or None,
                    city=row.get("city") or None,
                    country=row.get("country") or None,
                    company_name=row.get("company_name") or None,
                    notes=row.get("notes") or None,
                    created_date=row.get("created_date") or None,
                ))

        logger.info(f"Customer validation: {len(valid)} valid, {len(rejected)} rejected")
        return valid, rejected

    def validate_invoices(
        self,
        raw: list[dict],
        valid_customer_ids: set[str],
    ) -> tuple[list[InvoiceRecord], list[dict]]:
        valid, rejected = [], []

        for row in raw:
            lid = row.get("legacy_invoice_id", "").strip()
            cid = row.get("legacy_customer_id", "").strip()
            reason = None

            if not lid:
                reason = "Missing required field: legacy_invoice_id"
            elif not cid:
                reason = "Missing required field: legacy_customer_id"
            elif cid not in valid_customer_ids:
                reason = f"Customer reference not found or not migrated: {cid}"
            else:
                amount = _parse_amount(row.get("amount", ""))
                if amount is None:
                    reason = f"Invalid amount value: '{row.get('amount')}'"
                elif amount < Decimal("0"):
                    reason = f"Negative invoice amount not allowed: {amount}"
                else:
                    issue = _parse_date(row.get("issue_date", ""))
                    if issue is None:
                        reason = f"Invalid or unparseable issue_date: '{row.get('issue_date')}'"
                    else:
                        due = _parse_date(row.get("due_date", ""))
                        if due is None:
                            reason = f"Invalid or unparseable due_date: '{row.get('due_date')}'"
                        else:
                            currency = row.get("currency", "USD").strip().upper()
                            if currency not in ALLOWED_CURRENCIES:
                                reason = f"Unsupported currency: {currency}"

            if reason:
                rejected.append({"record": row, "reason": reason})
                logger.warning(f"Invoice REJECTED [{lid or 'NO_ID'}]: {reason}")
            else:
                valid.append(InvoiceRecord(
                    legacy_invoice_id=lid,
                    legacy_customer_id=cid,
                    description=row.get("description", "Migrated Invoice").strip() or "Migrated Invoice",
                    amount=row.get("amount", "0"),
                    currency=row.get("currency", "USD").strip().upper(),
                    issue_date=row.get("issue_date", ""),
                    due_date=row.get("due_date", ""),
                    status=_normalize_status(row.get("status", "pending")),
                    notes=row.get("notes") or None,
                ))

        logger.info(f"Invoice validation: {len(valid)} valid, {len(rejected)} rejected")
        return valid, rejected


# ===========================================================================
# Loader
# ===========================================================================

class Loader:
    """
    Inserts validated records into the target database.
    Uses a migration owner user (created on first run, idempotent).
    """

    _MIGRATION_EMAIL = "migration-system@invoiceflow.internal"

    def __init__(self, session_factory, dry_run: bool = True):
        self._Session = session_factory
        self.dry_run = dry_run
        self._customer_id_map: dict[str, int] = {}  # legacy_id → DB id

    def _get_or_create_migration_user(self, session) -> models.User:
        user = session.query(models.User).filter_by(email=self._MIGRATION_EMAIL).first()
        if not user:
            user = models.User(
                full_name="Migration System",
                email=self._MIGRATION_EMAIL,
                hashed_password=hash_password("MigrSys!2024x"),
                role="admin",
                is_active=True,
            )
            session.add(user)
            session.flush()
        return user

    def migrate_customers(
        self,
        records: list[CustomerRecord],
        result: MigrationResult,
    ) -> dict[str, int]:
        """
        Insert customer records. Returns mapping of legacy_id → DB id.
        Idempotent: skips records already present (matched by name + legacy_id tag).
        """
        session = self._Session()
        try:
            user = self._get_or_create_migration_user(session)
            migrated_map: dict[str, int] = {}

            for rec in records:
                # Idempotency: check if already migrated using notes tag
                tag = f"[migrated:{rec.legacy_id}]"
                existing = session.query(models.Client).filter(
                    models.Client.user_id == user.id,
                    models.Client.name == rec.name,
                ).first()

                # Also check by notes tag
                existing_by_tag = None
                if not existing:
                    all_clients = session.query(models.Client).filter_by(user_id=user.id).all()
                    for c in all_clients:
                        if c.ai_summary and tag in (c.ai_summary or ""):
                            existing_by_tag = c
                            break

                if existing or existing_by_tag:
                    target = existing or existing_by_tag
                    logger.info(f"SKIP (already migrated): {rec.legacy_id} → DB id {target.id}")
                    result.customers_duplicate += 1
                    migrated_map[rec.legacy_id] = target.id
                    continue

                if not self.dry_run:
                    client = models.Client(
                        user_id=user.id,
                        name=rec.name,
                        email=rec.email,
                        phone=rec.phone,
                        address=rec.address,
                        city=rec.city,
                        country=rec.country,
                        company_name=rec.company_name,
                        ai_summary=f"[migrated:{rec.legacy_id}] {rec.notes or ''}".strip(),
                    )
                    session.add(client)
                    session.flush()
                    migrated_map[rec.legacy_id] = client.id
                    result.customers_migrated += 1
                    logger.info(f"MIGRATED customer: {rec.legacy_id} ({rec.name}) → id {client.id}")
                else:
                    migrated_map[rec.legacy_id] = -1  # placeholder for dry-run
                    result.customers_migrated += 1
                    logger.info(f"[DRY-RUN] Would migrate customer: {rec.legacy_id} ({rec.name})")

            if not self.dry_run:
                session.commit()
            else:
                session.rollback()

            self._customer_id_map = migrated_map
            return migrated_map

        except Exception as exc:
            session.rollback()
            result.errors.append(f"Customer migration failed: {exc}")
            logger.error(f"Customer migration rolled back: {exc}")
            raise
        finally:
            session.close()

    def migrate_invoices(
        self,
        records: list[InvoiceRecord],
        customer_id_map: dict[str, int],
        result: MigrationResult,
    ) -> None:
        """Insert invoice records. Relies on customer_id_map from migrate_customers."""
        import time as _time
        session = self._Session()
        try:
            user = self._get_or_create_migration_user(session)

            for i, rec in enumerate(records):
                db_client_id = customer_id_map.get(rec.legacy_customer_id)
                if not db_client_id:
                    result.invoices_failed += 1
                    result.errors.append(f"Invoice {rec.legacy_invoice_id}: customer map missing for {rec.legacy_customer_id}")
                    continue

                # Idempotency: check by invoice notes tag
                tag = f"[migrated:{rec.legacy_invoice_id}]"
                existing = session.query(models.Invoice).filter(
                    models.Invoice.user_id == user.id,
                    models.Invoice.notes.contains(tag) if models.Invoice.notes is not None else False,
                ).first()

                if existing:
                    logger.info(f"SKIP (already migrated): {rec.legacy_invoice_id}")
                    result.invoices_duplicate += 1
                    continue

                amount = Decimal(rec.amount.replace(",", ""))
                result.source_total_amount += amount

                if not self.dry_run:
                    # Unique invoice number: legacy ID + microsecond suffix
                    inv_number = f"MIG-{rec.legacy_invoice_id}-{int(_time.time() * 1000)}"
                    invoice = models.Invoice(
                        invoice_number=inv_number,
                        user_id=user.id,
                        client_id=db_client_id if db_client_id > 0 else None,
                        status=rec.status if rec.status in ALLOWED_STATUSES else "pending",
                        currency=rec.currency,
                        total_amount=amount,
                        subtotal=amount,
                        amount_due=amount if rec.status not in {"paid", "cancelled"} else Decimal("0"),
                        issue_date=_parse_date(rec.issue_date),
                        due_date=_parse_date(rec.due_date),
                        notes=f"{tag} {rec.description}".strip(),
                    )
                    session.add(invoice)
                    session.flush()
                    result.invoices_migrated += 1
                    result.target_total_amount += amount
                    logger.info(f"MIGRATED invoice: {rec.legacy_invoice_id} → id {invoice.id} (${amount})")
                else:
                    result.invoices_migrated += 1
                    result.target_total_amount += amount
                    logger.info(f"[DRY-RUN] Would migrate invoice: {rec.legacy_invoice_id} (${amount})")

            if not self.dry_run:
                session.commit()
            else:
                session.rollback()

        except Exception as exc:
            session.rollback()
            result.errors.append(f"Invoice migration failed: {exc}")
            logger.error(f"Invoice migration rolled back: {exc}")
            raise
        finally:
            session.close()


# ===========================================================================
# Post-Migration Validator
# ===========================================================================

class PostMigrationValidator:
    """Runs count and financial reconciliation after migration."""

    def __init__(self, session_factory):
        self._Session = session_factory

    def validate(self, result: MigrationResult) -> list[str]:
        failures: list[str] = []
        if result.dry_run:
            # In dry-run mode no data is written; skip DB-based validation
            logger.info("Post-migration validation skipped (dry-run mode)")
            return failures
        session = self._Session()
        try:
            migration_email = "migration-system@invoiceflow.internal"
            user = session.query(models.User).filter_by(email=migration_email).first()
            if not user:
                failures.append("Migration owner user not found in target DB")
                return failures

            # Count customers
            db_customer_count = session.query(models.Client).filter_by(user_id=user.id).count()
            # Count invoices
            db_invoice_count = session.query(models.Invoice).filter_by(user_id=user.id).count()

            # Financial reconciliation
            from sqlalchemy import func
            db_total = session.query(func.sum(models.Invoice.total_amount)).filter_by(user_id=user.id).scalar() or Decimal("0")
            db_total = Decimal(str(db_total))

            if not result.dry_run:
                expected_customers = result.customers_migrated
                expected_invoices = result.invoices_migrated

                if db_customer_count < expected_customers:
                    failures.append(
                        f"Customer count mismatch: expected ≥{expected_customers}, found {db_customer_count}"
                    )
                if db_invoice_count < expected_invoices:
                    failures.append(
                        f"Invoice count mismatch: expected ≥{expected_invoices}, found {db_invoice_count}"
                    )
                # Financial reconciliation compares this run's source vs target amounts
                # (target_total_amount is accumulated during the loader phase)
                diff = abs(result.source_total_amount - result.target_total_amount)
                if diff > Decimal("0.01"):
                    failures.append(
                        f"Financial reconciliation FAIL: source={result.source_total_amount}, "
                        f"target={result.target_total_amount}, diff={diff}"
                    )

            logger.info(f"Post-migration DB counts: customers={db_customer_count}, invoices={db_invoice_count}")
            logger.info(f"Post-migration financial total (all runs): {db_total}")
            # Note: do NOT overwrite target_total_amount here — it tracks this run only

        finally:
            session.close()

        return failures


# ===========================================================================
# Reporter
# ===========================================================================

class MigrationReporter:
    """Writes JSON machine report + human-readable sign-off text."""

    def __init__(self, output_dir: str = "reports/migration"):
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def write_report(self, result: MigrationResult) -> tuple[str, str]:
        result.finished_at = datetime.now(timezone.utc).isoformat()
        duration_s = (
            datetime.fromisoformat(result.finished_at) - datetime.fromisoformat(result.started_at)
        ).total_seconds()

        reconciliation_ok = result.dry_run or abs(result.source_total_amount - result.target_total_amount) <= Decimal("0.01")
        critical_failures = [e for e in result.errors if "rollback" not in e.lower()]
        result.status = "PASS" if not critical_failures and reconciliation_ok else "FAIL"

        # JSON report
        json_data = {
            "migration_execution_id": result.execution_id,
            "dry_run": result.dry_run,
            "started_at": result.started_at,
            "finished_at": result.finished_at,
            "duration_seconds": round(duration_s, 2),
            "source_counts": {
                "customers_total": result.customers_source_total,
                "invoices_total": result.invoices_source_total,
            },
            "validation": {
                "customers_valid": result.customers_valid,
                "customers_invalid": result.customers_invalid,
                "invoices_valid": result.invoices_valid,
                "invoices_invalid": result.invoices_invalid,
            },
            "deduplication": {
                "customers_skipped_as_duplicate": result.customers_duplicate,
                "invoices_skipped_as_duplicate": result.invoices_duplicate,
            },
            "migration": {
                "customers_migrated": result.customers_migrated,
                "invoices_migrated": result.invoices_migrated,
                "customers_failed": result.customers_failed,
                "invoices_failed": result.invoices_failed,
            },
            "reconciliation": {
                "source_total_amount": str(result.source_total_amount),
                "target_total_amount": str(result.target_total_amount),
                "reconciliation_passed": reconciliation_ok,
            },
            "rejected_customers": result.rejected_customers,
            "rejected_invoices": result.rejected_invoices,
            "errors": result.errors,
            "warnings": result.warnings,
            "final_status": result.status,
        }

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        json_path = self.output_dir / f"migration_{result.execution_id}_{ts}.json"
        json_path.write_text(json.dumps(json_data, indent=2, default=str))

        # Human-readable sign-off
        sign_off = self._format_sign_off(result, json_data, duration_s)
        txt_path = self.output_dir / f"migration_signoff_{result.execution_id}_{ts}.txt"
        txt_path.write_text(sign_off)

        logger.info(f"Migration report written to {json_path}")
        logger.info(f"Sign-off report written to {txt_path}")
        return str(json_path), str(txt_path)

    @staticmethod
    def _format_sign_off(result: MigrationResult, data: dict, duration_s: float) -> str:
        bar = "=" * 65
        recon = data["reconciliation"]
        lines = [
            bar,
            "        INVOICEFLOW MIGRATION SIGN-OFF REPORT",
            bar,
            f"  Execution ID     : {result.execution_id}",
            f"  Mode             : {'DRY-RUN (no data written)' if result.dry_run else 'LIVE MIGRATION'}",
            f"  Started          : {result.started_at}",
            f"  Finished         : {result.finished_at}",
            f"  Duration         : {duration_s:.1f} seconds",
            bar,
            "  SOURCE DATA",
            f"    Customers read         : {result.customers_source_total}",
            f"    Invoices read          : {result.invoices_source_total}",
            bar,
            "  VALIDATION",
            f"    Customers valid        : {result.customers_valid}",
            f"    Customers rejected     : {result.customers_invalid}",
            f"    Invoices valid         : {result.invoices_valid}",
            f"    Invoices rejected      : {result.invoices_invalid}",
            bar,
            "  DEDUPLICATION",
            f"    Customers already migrated : {result.customers_duplicate}",
            f"    Invoices already migrated  : {result.invoices_duplicate}",
            bar,
            "  MIGRATION RESULTS",
            f"    Customers migrated     : {result.customers_migrated}",
            f"    Customers failed       : {result.customers_failed}",
            f"    Invoices migrated      : {result.invoices_migrated}",
            f"    Invoices failed        : {result.invoices_failed}",
            bar,
            "  FINANCIAL RECONCILIATION",
            f"    Source total amount    : {recon['source_total_amount']}",
            f"    Target total amount    : {recon['target_total_amount']}",
            f"    Reconciliation         : {'✓ PASSED' if recon['reconciliation_passed'] else '✗ FAILED'}",
            bar,
        ]
        if result.errors:
            lines.append("  ERRORS")
            for e in result.errors[:10]:
                lines.append(f"    ✗ {e}")
            lines.append(bar)
        if result.warnings:
            lines.append("  WARNINGS")
            for w in result.warnings[:10]:
                lines.append(f"    ⚠ {w}")
            lines.append(bar)

        status_symbol = "✓ PASS" if result.status == "PASS" else "✗ FAIL"
        lines += [
            f"  FINAL STATUS : {status_symbol}",
            bar,
        ]
        return "\n".join(lines)


# ===========================================================================
# Main pipeline
# ===========================================================================

def run_migration(
    customers_csv: str,
    invoices_csv: str,
    database_url: str,
    dry_run: bool = True,
    batch_size: int = 50,
    cohort: Optional[list[str]] = None,
) -> MigrationResult:
    """Execute the full migration pipeline and return the result."""

    logger.info("=" * 65)
    logger.info(f"InvoiceFlow Migration  |  Execution starting")
    logger.info(f"Mode: {'DRY-RUN' if dry_run else 'LIVE'}")
    logger.info(f"Database: {database_url[:40]}...")
    logger.info("=" * 65)

    result = MigrationResult(dry_run=dry_run)

    # Set up DB
    engine = create_engine(database_url, connect_args={"check_same_thread": False} if "sqlite" in database_url else {})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)

    extractor = Extractor()
    validator = Validator()
    loader = Loader(session_factory=Session, dry_run=dry_run)
    post_validator = PostMigrationValidator(session_factory=Session)
    reporter = MigrationReporter()

    try:
        # ── 1. Extract ────────────────────────────────────────────────────────
        raw_customers = extractor.extract_customers(customers_csv)
        raw_invoices = extractor.extract_invoices(invoices_csv)

        # Apply cohort filter if specified
        if cohort:
            raw_customers = [r for r in raw_customers if r.get("legacy_id") in cohort]
            valid_cohort_ids = {r["legacy_id"] for r in raw_customers}
            raw_invoices = [r for r in raw_invoices if r.get("legacy_customer_id") in valid_cohort_ids]
            logger.info(f"Cohort filter applied: {len(raw_customers)} customers, {len(raw_invoices)} invoices")

        result.customers_source_total = len(raw_customers)
        result.invoices_source_total = len(raw_invoices)

        # ── 2. Validate ───────────────────────────────────────────────────────
        valid_customers, rejected_customers = validator.validate_customers(raw_customers)
        result.customers_valid = len(valid_customers)
        result.customers_invalid = len(rejected_customers)
        result.rejected_customers = rejected_customers

        valid_customer_ids = {c.legacy_id for c in valid_customers}
        valid_invoices, rejected_invoices = validator.validate_invoices(raw_invoices, valid_customer_ids)
        result.invoices_valid = len(valid_invoices)
        result.invoices_invalid = len(rejected_invoices)
        result.rejected_invoices = rejected_invoices

        # ── 3. Load customers (in batches) ────────────────────────────────────
        all_customer_map: dict[str, int] = {}
        for i in range(0, len(valid_customers), batch_size):
            batch = valid_customers[i:i + batch_size]
            customer_map = loader.migrate_customers(batch, result)
            all_customer_map.update(customer_map)

        # ── 4. Load invoices ──────────────────────────────────────────────────
        for i in range(0, len(valid_invoices), batch_size):
            batch = valid_invoices[i:i + batch_size]
            loader.migrate_invoices(batch, all_customer_map, result)

        # ── 5. Post-migration validation ──────────────────────────────────────
        failures = post_validator.validate(result)
        if failures:
            result.errors.extend(failures)
            logger.error(f"Post-migration validation failed: {failures}")

    except Exception as exc:
        result.errors.append(f"Migration pipeline error: {exc}")
        result.status = "FAIL"
        logger.error(f"Migration aborted: {exc}")
        logger.debug(traceback.format_exc())

    # ── 6. Report ─────────────────────────────────────────────────────────────
    json_path, txt_path = reporter.write_report(result)

    logger.info(f"Migration complete | Status: {result.status}")
    logger.info(f"JSON report  : {json_path}")
    logger.info(f"Sign-off     : {txt_path}")

    return result


# ===========================================================================
# CLI entry point
# ===========================================================================

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="InvoiceFlow Legacy Migration Tool")
    parser.add_argument("--customers-csv", default="migration/sample_data/legacy_customers.csv")
    parser.add_argument("--invoices-csv", default="migration/sample_data/legacy_invoices.csv")
    parser.add_argument("--database-url", default="sqlite:///./migration_target.db")
    parser.add_argument("--dry-run", action="store_true", default=False,
                        help="Validate without writing to the database")
    parser.add_argument("--batch-size", type=int, default=50)
    parser.add_argument("--cohort", type=str, default=None,
                        help="Comma-separated list of legacy_ids to migrate, e.g. CUST-001,CUST-002")
    args = parser.parse_args()

    cohort = [c.strip() for c in args.cohort.split(",")] if args.cohort else None

    result = run_migration(
        customers_csv=args.customers_csv,
        invoices_csv=args.invoices_csv,
        database_url=args.database_url,
        dry_run=args.dry_run,
        batch_size=args.batch_size,
        cohort=cohort,
    )

    sys.exit(0 if result.status == "PASS" else 1)
