"""Tests for the plan validator (Milestone 4).

Most tests take a known-good example plan, break one thing, and check
that the validator reports exactly that problem.
"""

import copy

import pytest

from app.planning.examples import PAYROLL_COMPARISON_PLAN, SUPPORT_REPLACEMENT_PLAN
from app.planning.models import find_references, is_whole_reference
from app.planning.validator import validate_plan


def support_plan():
    return copy.deepcopy(SUPPORT_REPLACEMENT_PLAN)


def payroll_plan():
    return copy.deepcopy(PAYROLL_COMPARISON_PLAN)


def step(plan, step_id):
    return next(s for s in plan["steps"] if s["id"] == step_id)


def codes(result):
    return {(issue.code, issue.step_id) for issue in result.errors}


@pytest.fixture
def check(registry):
    def _check(plan, role="support_agent"):
        return validate_plan(plan, registry=registry, role=role)

    return _check


# --- valid plans -----------------------------------------------------------------


def test_support_example_is_valid(check):
    result = check(support_plan())
    assert result.valid, result.errors
    # s4 and s6 both wait only on s3 (and earlier), so they share a wave.
    assert result.plan.stages == [["s1"], ["s2"], ["s3"], ["s4", "s6"], ["s5"]]


def test_payroll_example_is_valid_and_parallel(check):
    result = check(payroll_plan(), role="hr_analyst")
    assert result.valid, result.errors
    assert result.plan.stages == [["s1", "s2", "s3"], ["s4"], ["s5"]]


def test_high_risk_step_always_requires_approval(check):
    plan = support_plan()
    step(plan, "s4")["requires_approval"] = False  # the plan tries to skip approval
    result = check(plan)
    s4 = next(s for s in result.plan.steps if s.id == "s4")
    assert s4.requires_approval is True
    assert "high-risk" in s4.approval_reason


def test_plan_may_add_approval_to_low_risk_step(check):
    plan = support_plan()
    step(plan, "s5")["requires_approval"] = True
    s5 = next(s for s in check(plan).plan.steps if s.id == "s5")
    assert s5.requires_approval is True


def test_no_approval_needed_for_read_only_payroll(check):
    result = check(payroll_plan(), role="hr_analyst")
    assert not any(s.requires_approval for s in result.plan.steps)


def test_supervisor_can_run_support_plan(check):
    assert check(support_plan(), role="support_supervisor").valid


# --- permissions -----------------------------------------------------------------


def test_support_agent_cannot_run_payroll_tools(check):
    result = check(payroll_plan(), role="support_agent")
    assert not result.valid
    assert {code for code, _ in codes(result)} == {"permission_denied"}
    assert len(result.errors) == 5


def test_hr_analyst_cannot_run_support_tools(check):
    result = check(support_plan(), role="hr_analyst")
    assert not result.valid
    assert ("permission_denied", "s4") in codes(result)


def test_employee_may_check_only_their_own_pay(registry):
    own = validate_plan(payroll_plan(), registry=registry, role="employee", subject={"employee_id": "E102"})
    assert own.valid

    other = validate_plan(payroll_plan(), registry=registry, role="employee", subject={"employee_id": "E103"})
    # Every step that names an employee is refused, so nothing about E102 can be read.
    assert codes(other) == {("outside_scope", s) for s in ("s1", "s2", "s3", "s4")}


def test_self_service_refuses_references_for_the_subject(registry):
    plan = payroll_plan()
    step(plan, "s2")["inputs"]["employee_id"] = "$s1.output.employee_id"
    step(plan, "s2")["depends_on"] = ["s1"]
    result = validate_plan(plan, registry=registry, role="employee", subject={"employee_id": "E102"})
    assert codes(result) == {("outside_scope", "s2")}


def test_employee_has_no_support_tools(check):
    assert "permission_denied" in {c for c, _ in codes(check(support_plan(), role="employee"))}


def test_staff_have_no_subject_limit(check):
    assert check(payroll_plan(), role="hr_analyst").valid


def test_unknown_role_is_denied(check):
    result = check(support_plan(), role="superuser")
    assert codes(result) == {("unknown_role", None)}


# --- tools and inputs --------------------------------------------------------------


def test_unknown_tool(check):
    plan = support_plan()
    step(plan, "s4")["tool"] = "wire_money_abroad"
    assert ("unknown_tool", "s4") in codes(check(plan))


def test_tool_from_another_domain(check):
    plan = support_plan()
    plan["steps"].append({"id": "s7", "tool": "get_employee", "inputs": {"employee_id": "E102"}})
    found = codes(check(plan))
    assert ("domain_mismatch", "s7") in found
    assert ("permission_denied", "s7") in found


def test_missing_required_input(check):
    plan = support_plan()
    del step(plan, "s1")["inputs"]["customer_id"]
    assert ("missing_input", "s1") in codes(check(plan))


def test_invented_input_name(check):
    plan = support_plan()
    step(plan, "s1")["inputs"]["priority"] = "urgent"
    assert ("unknown_input", "s1") in codes(check(plan))


@pytest.mark.parametrize(
    "step_id, name, bad_value",
    [
        ("s1", "customer_id", "../admin"),  # path tricks in an ID
        ("s3", "reason", "just_because"),  # not an allowed reason
        ("s5", "channel", "carrier_pigeon"),
    ],
)
def test_invalid_literal_input(check, step_id, name, bad_value):
    plan = support_plan()
    step(plan, step_id)["inputs"][name] = bad_value
    assert ("invalid_input", step_id) in codes(check(plan))


def test_invalid_month_format(check):
    plan = payroll_plan()
    step(plan, "s2")["inputs"]["month"] = "December"
    assert ("invalid_input", "s2") in codes(check(plan, role="hr_analyst"))


# --- dependencies and references ------------------------------------------------------


def test_duplicate_step_id(check):
    plan = support_plan()
    step(plan, "s2")["id"] = "s1"
    assert ("duplicate_step_id", "s1") in codes(check(plan))


def test_unknown_dependency(check):
    plan = support_plan()
    step(plan, "s2")["depends_on"] = ["s1", "s99"]
    assert ("unknown_dependency", "s2") in codes(check(plan))


def test_self_dependency(check):
    plan = support_plan()
    step(plan, "s2")["depends_on"] = ["s1", "s2"]
    assert ("self_dependency", "s2") in codes(check(plan))


def test_dependency_cycle(check):
    plan = support_plan()
    step(plan, "s1")["depends_on"] = ["s3"]  # s1 -> s3 -> s2 -> s1
    assert ("dependency_cycle", None) in codes(check(plan))


def test_reference_without_dependency(check):
    plan = support_plan()
    step(plan, "s2")["depends_on"] = []  # still uses $s1.output.category
    assert ("missing_dependency", "s2") in codes(check(plan))


def test_indirect_dependency_is_enough(check):
    """s5 uses $s1 output; it depends on s4, which (through s3) depends on s1."""
    assert check(support_plan()).valid


def test_reference_to_unknown_step(check):
    plan = support_plan()
    step(plan, "s2")["inputs"]["category"] = "$s42.output.category"
    assert ("invalid_reference", "s2") in codes(check(plan))


def test_reference_to_field_the_tool_does_not_return(check):
    plan = support_plan()
    step(plan, "s2")["inputs"]["category"] = "$s1.output.colour"
    result = check(plan)
    assert ("invalid_reference", "s2") in codes(result)
    assert "colour" in result.errors[0].message


def test_reference_to_nested_field(check):
    plan = payroll_plan()
    step(plan, "s4")["inputs"]["structure"] = "$s3.output.structure.no_such_field"
    assert ("invalid_reference", "s4") in codes(check(plan, role="hr_analyst"))


def test_reference_inside_text_is_checked(check):
    plan = support_plan()
    step(plan, "s5")["inputs"]["message"] = "Your code is $s4.output.tracking_code"
    assert ("invalid_reference", "s5") in codes(check(plan))


def test_condition_must_reference_a_dependency(check):
    plan = support_plan()
    step(plan, "s6")["depends_on"] = ["s1"]
    assert ("missing_dependency", "s6") in codes(check(plan))


def test_condition_must_be_a_single_reference(check):
    plan = support_plan()
    step(plan, "s4")["condition"]["ref"] = "eligible == true"
    assert ("invalid_condition", "s4") in codes(check(plan))


# --- format ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "plan",
    [
        {"goal": "No steps", "domain": "customer_support", "steps": []},
        {"goal": "Bad domain", "domain": "marketing", "steps": [{"id": "s1", "tool": "get_order"}]},
        {"domain": "customer_support", "steps": [{"id": "s1", "tool": "get_order"}]},
        {"goal": "Bad id", "domain": "customer_support", "steps": [{"id": "Step 1!", "tool": "get_order"}]},
        {"goal": "Too long", "domain": "customer_support",
         "steps": [{"id": f"s{i}", "tool": "get_order"} for i in range(16)]},
    ],
)
def test_malformed_plans(check, plan):
    result = check(plan)
    assert not result.valid
    assert {i.code for i in result.errors} == {"invalid_plan_format"}


def test_all_problems_are_reported_together(check):
    plan = support_plan()
    step(plan, "s1")["tool"] = "teleport_order"
    step(plan, "s3")["inputs"]["reason"] = "whim"
    step(plan, "s5")["inputs"]["mood"] = "happy"
    found = codes(check(plan))
    assert {("unknown_tool", "s1"), ("invalid_input", "s3"), ("unknown_input", "s5")} <= found


# --- reference helpers ------------------------------------------------------------------


def test_find_references_in_nested_values():
    refs = find_references({"a": ["$s1.output.x", {"b": "Hi $s2.output and $s3.output.y.z"}]})
    assert [(r.step_id, r.path) for r in refs] == [("s1", ("x",)), ("s2", ()), ("s3", ("y", "z"))]


def test_whole_reference_detection():
    assert is_whole_reference("$s1.output.order_id")
    assert not is_whole_reference("Order $s1.output.order_id")
    assert not is_whole_reference("$50 voucher")


# --- API -------------------------------------------------------------------------------


def test_validate_endpoint_accepts_good_plan(client):
    response = client.post("/plans/validate", json={"role": "hr_analyst", "plan": PAYROLL_COMPARISON_PLAN})
    assert response.status_code == 200
    assert response.json()["valid"] is True


def test_validate_endpoint_reports_problems(client):
    response = client.post("/plans/validate", json={"role": "support_agent", "plan": PAYROLL_COMPARISON_PLAN})
    body = response.json()
    assert response.status_code == 200
    assert body["valid"] is False
    assert body["errors"][0]["code"] == "permission_denied"
