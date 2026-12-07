"""Simulated CRM / order-management system.

Pretend this is a third-party system such as Salesforce or an order
service owned by another team. Our workflow tools will call these
routes over HTTP, exactly as they would call a real external API.

The mock system stores and returns data. It does NOT decide whether a
customer deserves a replacement; that business rule lives in our own
tools, so the decision is visible, testable and auditable.
"""

from fastapi import APIRouter, Depends, HTTPException, Response, status

from .data_store import EnterpriseDataStore, get_store
from .models import (
    Customer,
    Notification,
    NotificationRequest,
    Order,
    Policy,
    Replacement,
    ReplacementRequest,
)

router = APIRouter(prefix="/mock/crm", tags=["Mock CRM"])


def _not_found(kind: str, key: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{kind} '{key}' not found")


@router.get("/customers/{customer_id}", response_model=Customer)
def get_customer(customer_id: str, store: EnterpriseDataStore = Depends(get_store)) -> Customer:
    customer = store.customers.get(customer_id)
    if customer is None:
        raise _not_found("Customer", customer_id)
    return customer


@router.get("/customers/{customer_id}/orders", response_model=list[Order])
def list_customer_orders(
    customer_id: str, store: EnterpriseDataStore = Depends(get_store)
) -> list[Order]:
    """All orders for one customer, newest first."""
    if customer_id not in store.customers:
        raise _not_found("Customer", customer_id)
    orders = [o for o in store.orders.values() if o.customer_id == customer_id]
    return sorted(orders, key=lambda o: o.order_date, reverse=True)


@router.get("/orders/{order_id}", response_model=Order)
def get_order(order_id: str, store: EnterpriseDataStore = Depends(get_store)) -> Order:
    order = store.orders.get(order_id)
    if order is None:
        raise _not_found("Order", order_id)
    return order


@router.get("/policies", response_model=list[Policy])
def list_policies(
    policy_type: str | None = None,
    category: str | None = None,
    store: EnterpriseDataStore = Depends(get_store),
) -> list[Policy]:
    """Policies, optionally filtered, e.g. ?policy_type=replacement&category=electronics."""
    return [
        p
        for p in store.policies
        if (policy_type is None or p.policy_type == policy_type)
        and (category is None or p.category == category)
    ]


@router.post("/replacements", response_model=Replacement, status_code=status.HTTP_201_CREATED)
def create_replacement(
    request: ReplacementRequest,
    response: Response,
    store: EnterpriseDataStore = Depends(get_store),
) -> Replacement:
    """Create a replacement shipment (simulated).

    Idempotent: calling it again for the same order returns the existing
    replacement with status 200 instead of creating a duplicate.
    """
    if request.order_id not in store.orders:
        raise _not_found("Order", request.order_id)
    replacement = store.create_replacement(request)
    if replacement.already_existed:
        response.status_code = status.HTTP_200_OK
    return replacement


@router.post(
    "/notifications", response_model=Notification, status_code=status.HTTP_201_CREATED
)
def send_notification(
    request: NotificationRequest, store: EnterpriseDataStore = Depends(get_store)
) -> Notification:
    """Send an email or SMS to a customer (simulated: nothing is really sent)."""
    customer = store.customers.get(request.customer_id)
    if customer is None:
        raise _not_found("Customer", request.customer_id)
    recipient = customer.email if request.channel == "email" else customer.phone
    return store.send_notification(request, recipient)
