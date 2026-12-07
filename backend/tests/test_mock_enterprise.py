"""Tests for the simulated CRM and HR/payroll APIs (Milestone 2)."""

from datetime import date, timedelta
from decimal import Decimal

from app.mock_enterprise.data_store import EnterpriseDataStore


def test_health_reports_phase_2(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["phase"] == "2"


# --- CRM -------------------------------------------------------------------


def test_damaged_laptop_order_is_recent_and_delivered(client):
    order = client.get("/mock/crm/orders/ORD-1001").json()
    assert order["product_name"] == "Nimbus Pro 14 Laptop"
    assert order["status"] == "delivered"
    assert Decimal(order["total_amount"]) == Decimal("72000")
    # Stored as "4 days ago", so it stays inside the 30-day window whenever tests run.
    assert order["delivery_date"] == (date.today() - timedelta(days=4)).isoformat()


def test_customer_orders_are_newest_first(client):
    orders = client.get("/mock/crm/customers/C001/orders").json()
    assert [o["order_id"] for o in orders] == ["ORD-1001", "ORD-1004"]


def test_unknown_order_returns_404(client):
    response = client.get("/mock/crm/orders/ORD-9999")
    assert response.status_code == 404
    assert "ORD-9999" in response.json()["detail"]


def test_policies_can_be_filtered(client):
    policies = client.get(
        "/mock/crm/policies", params={"policy_type": "replacement", "category": "electronics"}
    ).json()
    assert [p["policy_id"] for p in policies] == ["POL-REPL-ELEC"]
    assert policies[0]["window_days"] == 30


def test_replacement_is_idempotent(client):
    body = {"order_id": "ORD-1001", "reason": "damaged_on_arrival"}

    first = client.post("/mock/crm/replacements", json=body)
    assert first.status_code == 201
    assert first.json()["already_existed"] is False

    retry = client.post("/mock/crm/replacements", json=body)
    assert retry.status_code == 200
    assert retry.json()["already_existed"] is True
    assert retry.json()["replacement_id"] == first.json()["replacement_id"]


def test_replacement_for_unknown_order_returns_404(client):
    response = client.post(
        "/mock/crm/replacements", json={"order_id": "ORD-9999", "reason": "defective"}
    )
    assert response.status_code == 404


def test_notification_goes_to_customer_email(client):
    response = client.post(
        "/mock/crm/notifications",
        json={"customer_id": "C001", "channel": "email", "message": "Your replacement is on its way."},
    )
    assert response.status_code == 201
    assert response.json()["recipient"] == "ananya.rao@example.com"


# --- HR / payroll ------------------------------------------------------------


def test_employee_current_grade_reflects_promotion(client):
    employee = client.get("/mock/hr/employees/E102").json()
    assert employee["full_name"] == "Arjun Sharma"
    assert employee["current_grade"] == "G4"


def test_december_payroll_for_e102_used_old_grade(client):
    """The planted discrepancy the payroll use case must find later."""
    record = client.get("/mock/hr/employees/E102/payroll/2025-12").json()
    assert record["grade_applied"] == "G3"
    assert Decimal(record["net_credited"]) == Decimal("70300")


def test_payroll_list_is_newest_first(client):
    records = client.get("/mock/hr/employees/E102/payroll").json()
    assert [r["month"] for r in records] == ["2025-12", "2025-11"]


def test_invalid_month_format_is_rejected(client):
    response = client.get("/mock/hr/employees/E102/payroll/December")
    assert response.status_code == 422


def test_missing_payroll_month_returns_404(client):
    response = client.get("/mock/hr/employees/E102/payroll/2024-01")
    assert response.status_code == 404


def test_salary_structure_lookup(client):
    structure = client.get("/mock/hr/salary-structures/G4").json()
    assert Decimal(structure["monthly_earnings"]["basic"]) == Decimal("60000")


# --- data integrity ----------------------------------------------------------


def test_every_payroll_record_adds_up():
    """Synthetic data must be internally consistent, or later comparisons are meaningless."""
    store = EnterpriseDataStore()
    for record in store.payroll.values():
        earnings = record.earnings
        deductions = record.deductions
        assert record.gross_pay == earnings.basic + earnings.hra + earnings.special_allowance
        assert record.total_deductions == (
            deductions.provident_fund + deductions.professional_tax + deductions.income_tax
        )
        assert record.net_credited == record.gross_pay - record.total_deductions
        assert record.employee_id in store.employees
        assert record.grade_applied in store.salary_structures


def test_every_order_belongs_to_a_known_customer():
    store = EnterpriseDataStore()
    for order in store.orders.values():
        assert order.customer_id in store.customers
