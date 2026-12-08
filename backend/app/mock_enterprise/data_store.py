"""In-memory "database" for the simulated enterprise systems.

On first use it loads the synthetic JSON files in ./data and checks
every record with the Pydantic models. Replacements and notifications
created through the API are kept in memory only, so restarting the
server resets the mock systems to a clean demo state.

Order dates are stored in crm.json as "days ago" and turned into real
dates when loading. That keeps the demo order recent no matter when
the project is run (a fixed date would drift out of the 30-day
replacement window within a month).
"""

import json
import threading
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

from .models import (
    Customer,
    Employee,
    Notification,
    NotificationRequest,
    Order,
    PayrollRecord,
    Policy,
    Refund,
    RefundRequest,
    Replacement,
    ReplacementRequest,
    SalaryStructure,
)

DATA_DIR = Path(__file__).parent / "data"


TWO_PLACES = Decimal("0.01")


def _to_money(text: str) -> Decimal:
    """Turn a JSON number like 72000.0 into Decimal('72000.00')."""
    return Decimal(text).quantize(TWO_PLACES)


def _read_json(filename: str) -> dict:
    # Reading decimals as Decimal (not float) keeps money exact:
    # 72000.00 stays 72000.00, never 71999.9999.
    with open(DATA_DIR / filename, encoding="utf-8") as f:
        return json.load(f, parse_float=_to_money)


def _days_ago(today: date, days: int | None) -> date | None:
    return None if days is None else today - timedelta(days=days)


class RefundConflict(Exception):
    """The order already has a refund under a different idempotency key."""


class EnterpriseDataStore:
    """Holds every mock record, keyed by ID for fast lookup."""

    def __init__(self, today: date | None = None) -> None:
        today = today or date.today()
        crm = _read_json("crm.json")
        hr = _read_json("hr.json")

        self.customers = {c["customer_id"]: Customer(**c) for c in crm["customers"]}

        self.orders: dict[str, Order] = {}
        for raw in crm["orders"]:
            raw = dict(raw)
            raw["order_date"] = _days_ago(today, raw.pop("ordered_days_ago"))
            raw["delivery_date"] = _days_ago(today, raw.pop("delivered_days_ago"))
            self.orders[raw["order_id"]] = Order(**raw)

        self.policies = [Policy(**p) for p in crm["policies"]]

        self.employees = {e["employee_id"]: Employee(**e) for e in hr["employees"]}
        self.salary_structures = {
            s["grade"]: SalaryStructure(**s) for s in hr["salary_structures"]
        }
        self.payroll = {
            (p["employee_id"], p["month"]): PayrollRecord(**p) for p in hr["payroll_records"]
        }

        # Records created at runtime. The lock matters because the workflow
        # engine will later call these endpoints in parallel.
        self.replacements: dict[str, Replacement] = {}
        self.notifications: list[Notification] = []
        self.refunds: dict[str, Refund] = {}
        # Fault injection for demos and tests: when True, the refund
        # endpoint answers 503 as if the payment system were down.
        self.refund_outage = False
        self._lock = threading.Lock()

    # --- writes ------------------------------------------------------------

    def create_replacement(self, request: ReplacementRequest) -> Replacement:
        """Create a replacement, or return the existing one for this order.

        Returning the existing record instead of creating a second one makes
        the call idempotent: if the workflow engine retries after a timeout,
        the customer still gets exactly one replacement.
        """
        with self._lock:
            for existing in self.replacements.values():
                if existing.order_id == request.order_id:
                    return existing.model_copy(update={"already_existed": True})

            replacement = Replacement(
                replacement_id=f"REPL-{len(self.replacements) + 1:04d}",
                order_id=request.order_id,
                reason=request.reason,
                status="created",
                created_at=datetime.now(timezone.utc),
            )
            self.replacements[replacement.replacement_id] = replacement
            return replacement

    def create_refund(self, request: RefundRequest) -> Refund:
        """Issue a refund, keyed by idempotency key.

        * Same key again      -> the original refund comes back (no new money moves).
        * Different key, same order -> RefundConflict: an order is refunded once.
        """
        with self._lock:
            for existing in self.refunds.values():
                if existing.idempotency_key == request.idempotency_key:
                    return existing.model_copy(update={"already_existed": True})
            for existing in self.refunds.values():
                if existing.order_id == request.order_id:
                    raise RefundConflict(
                        f"Order {request.order_id} was already refunded ({existing.refund_id})"
                    )
            refund = Refund(
                refund_id=f"RFD-{len(self.refunds) + 1:04d}",
                order_id=request.order_id,
                amount=request.amount,
                currency=request.currency,
                reason=request.reason,
                status="processed",
                idempotency_key=request.idempotency_key,
                created_at=datetime.now(timezone.utc),
            )
            self.refunds[refund.refund_id] = refund
            return refund

    def send_notification(self, request: NotificationRequest, recipient: str) -> Notification:
        with self._lock:
            notification = Notification(
                notification_id=f"NTF-{len(self.notifications) + 1:04d}",
                customer_id=request.customer_id,
                channel=request.channel,
                recipient=recipient,
                message=request.message,
                status="sent",
                sent_at=datetime.now(timezone.utc),
            )
            self.notifications.append(notification)
            return notification


@lru_cache
def get_store() -> EnterpriseDataStore:
    """Return the single shared store, creating it on first call."""
    return EnterpriseDataStore()


def reset_store() -> None:
    """Forget the shared store so the next call reloads clean data (used by tests)."""
    get_store.cache_clear()
