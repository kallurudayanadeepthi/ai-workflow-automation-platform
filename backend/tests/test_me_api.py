"""Who am I (Milestone 11, Part A): what the dashboard needs to adapt its screens."""

import httpx
import pytest

from app.main import app
from app.security.auth import DEMO_USERS

pytestmark = pytest.mark.anyio


@pytest.fixture
async def http():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        yield client


async def me(http, token):
    response = await http.get("/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    return response.json()


async def test_supervisor(http):
    body = await me(http, "demo-supervisor-vikram")
    assert body["user_id"] == "supervisor.vikram" and body["role"] == "support_supervisor"
    assert body["domains"] == ["customer_support"] and body["can_approve"] == ["customer_support"]
    assert body["own_runs_only"] is False and body["employee_id"] is None
    assert body["role_description"]


async def test_agent_cannot_approve(http):
    body = await me(http, "demo-agent-asha")
    assert body["domains"] == ["customer_support"] and body["can_approve"] == []


async def test_analyst(http):
    body = await me(http, "demo-analyst-meera")
    assert body["domains"] == ["hr_payroll"] and body["can_approve"] == []


async def test_employee_is_self_scoped(http):
    body = await me(http, "demo-employee-arjun")
    assert body["employee_id"] == "E102" and body["own_runs_only"] is True
    assert body["domains"] == ["hr_payroll"] and body["can_approve"] == []


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer not-a-token"}])
async def test_me_needs_a_demo_token(http, headers):
    assert (await http.get("/me", headers=headers)).status_code == 401


async def test_demo_users_lists_every_demo_token(http):
    response = await http.get("/demo-users")
    assert response.status_code == 200
    users = response.json()
    assert [u["token"] for u in users] == list(DEMO_USERS)
    assert {"token", "display_name", "role"} == set(users[0])
