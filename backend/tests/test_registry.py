"""Tests for the tool registry and the @tool decorator (Milestone 3)."""

import json

import httpx
import pytest
from pydantic import BaseModel

from app.registry.base import (
    ToolContext,
    ToolExecutionError,
    ToolInputError,
    UnknownToolError,
    tool,
)
from app.registry.registry import ToolRegistry

EXPECTED_TOOLS = {
    "find_customer_order",
    "get_order",
    "get_policy",
    "check_replacement_eligibility",
    "create_replacement",
    "send_customer_notification",
    "check_refund_eligibility",
    "calculate_refund_amount",
    "issue_refund",
    "get_employee",
    "get_payroll_record",
    "get_salary_structure_for_month",
    "calculate_expected_salary",
    "compare_salary_with_payroll",
}


class _In(BaseModel):
    x: int


class _Out(BaseModel):
    y: int


def test_default_registry_contains_every_tool(registry):
    assert {spec.name for spec in registry.all()} == EXPECTED_TOOLS


def test_every_tool_is_fully_described(registry):
    for description in registry.describe():
        assert len(description.description) > 20, description.name
        assert ":" in description.permission, description.name
        assert description.risk_level in {"low", "medium", "high"}
        # Schemas must be plain JSON, because they are sent to the LLM.
        json.dumps(description.input_schema)
        json.dumps(description.output_schema)


def test_only_writes_carry_risk(registry):
    risky = {spec.name: spec.risk_level for spec in registry.all() if spec.risk_level != "low"}
    assert risky == {
        "create_replacement": "high",
        "issue_refund": "high",
        "send_customer_notification": "medium",
    }


def test_describe_filters_by_permission(registry):
    visible = {d.name for d in registry.describe(permissions={"orders:read"})}
    assert visible == {"find_customer_order", "get_order"}


def test_describe_filters_by_domain(registry):
    names = {d.name for d in registry.describe(domain="hr_payroll")}
    assert "get_employee" in names and "get_order" not in names


def test_unknown_tool_is_rejected(registry):
    with pytest.raises(UnknownToolError):
        registry.get("delete_all_orders")


def test_duplicate_names_are_rejected():
    @tool(name="echo_tool", description="Test tool.", domain="hr_payroll",
          permission="test:run", risk_level="low", idempotent=True)
    async def echo(args: _In, ctx: ToolContext) -> _Out:
        return _Out(y=args.x)

    reg = ToolRegistry([echo])
    with pytest.raises(ValueError):
        reg.register(echo)


def test_plain_functions_cannot_be_registered():
    async def sneaky(args, ctx):
        return {}

    with pytest.raises(TypeError):
        ToolRegistry().register(sneaky)


def test_decorator_requires_pydantic_type_hints():
    with pytest.raises(TypeError):

        @tool(name="untyped_tool", description="Missing hints.", domain="hr_payroll",
              permission="test:run", risk_level="low", idempotent=True)
        async def untyped(args, ctx):
            return {}


def test_decorator_requires_async_function():
    with pytest.raises(TypeError):

        @tool(name="sync_tool", description="Not async.", domain="hr_payroll",
              permission="test:run", risk_level="low", idempotent=True)
        def sync(args: _In, ctx: ToolContext) -> _Out:
            return _Out(y=1)


def test_tools_endpoint_lists_catalogue(client):
    response = client.get("/tools")
    assert response.status_code == 200
    tools = response.json()
    assert {t["name"] for t in tools} == EXPECTED_TOOLS
    assert "properties" in tools[0]["input_schema"]


def test_tools_endpoint_filters_by_domain(client):
    tools = client.get("/tools", params={"domain": "customer_support"}).json()
    assert {t["domain"] for t in tools} == {"customer_support"}


# --- running tools through ToolSpec.run ---------------------------------------



@pytest.mark.anyio
async def test_input_is_validated_before_the_tool_runs(registry, tool_ctx):
    with pytest.raises(ToolInputError) as caught:
        await registry.get("get_order").run({"order_id": "../admin"}, tool_ctx)
    assert caught.value.tool_name == "get_order"
    assert caught.value.retryable is False


@pytest.mark.anyio
async def test_missing_record_is_not_retryable(registry, tool_ctx):
    with pytest.raises(ToolExecutionError) as caught:
        await registry.get("get_order").run({"order_id": "ORD-9999", "customer_id": "C001"}, tool_ctx)
    assert caught.value.retryable is False
    assert "ORD-9999" in str(caught.value)


@pytest.mark.anyio
async def test_server_errors_are_retryable(registry):
    """A flaky enterprise system (HTTP 503) should be marked as worth retrying."""
    transport = httpx.MockTransport(lambda request: httpx.Response(503))
    async with httpx.AsyncClient(transport=transport, base_url="http://flaky") as http:
        with pytest.raises(ToolExecutionError) as caught:
            await registry.get("get_order").run({"order_id": "ORD-1001", "customer_id": "C001"}, ToolContext(http=http))
    assert caught.value.retryable is True


@pytest.mark.anyio
async def test_network_failures_are_retryable(registry):
    def refuse(request):
        raise httpx.ConnectError("connection refused")

    async with httpx.AsyncClient(transport=httpx.MockTransport(refuse), base_url="http://down") as http:
        with pytest.raises(ToolExecutionError) as caught:
            await registry.get("get_order").run({"order_id": "ORD-1001", "customer_id": "C001"}, ToolContext(http=http))
    assert caught.value.retryable is True


@pytest.mark.anyio
async def test_outputs_are_plain_json(registry, tool_ctx):
    output = await registry.get("get_order").run({"order_id": "ORD-1001", "customer_id": "C001"}, tool_ctx)
    json.dumps(output)  # would fail on Decimal or date objects
    assert output["total_amount"] == "72000.00"
