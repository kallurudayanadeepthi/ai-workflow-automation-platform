"""Hand-written example plans for the two business use cases.

They are used by the tests, shown as examples in the API docs, and in
Milestone 8 they become examples that teach the LLM the plan format.
Both are plain data, the same shape the LLM planner will produce.
"""

# "My laptop arrived damaged. I want a replacement." (customer C001, handled by a support agent)
SUPPORT_REPLACEMENT_PLAN = {
    "goal": "Replace customer C001's laptop that arrived damaged",
    "domain": "customer_support",
    "steps": [
        {
            "id": "s1",
            "tool": "find_customer_order",
            "purpose": "Find the laptop order",
            "inputs": {"customer_id": "C001", "product_hint": "laptop"},
        },
        {
            "id": "s2",
            "tool": "get_policy",
            "purpose": "Get the replacement policy for the product's category",
            "inputs": {"policy_type": "replacement", "category": "$s1.output.category"},
            "depends_on": ["s1"],
        },
        {
            "id": "s3",
            "tool": "check_replacement_eligibility",
            "purpose": "Apply the policy to the order",
            "inputs": {
                "order": "$s1.output",
                "policy": "$s2.output",
                "reason": "damaged_on_arrival",
            },
            "depends_on": ["s1", "s2"],
        },
        {
            "id": "s4",
            "tool": "create_replacement",
            "purpose": "Ship a replacement laptop",
            "inputs": {"order_id": "$s1.output.order_id", "reason": "damaged_on_arrival"},
            "depends_on": ["s3"],
            "condition": {"ref": "$s3.output.eligible", "operator": "equals", "value": True},
        },
        {
            "id": "s5",
            "tool": "send_customer_notification",
            "purpose": "Tell the customer the replacement is on its way",
            "inputs": {
                "customer_id": "C001",
                "channel": "email",
                "message": "Good news: replacement $s4.output.replacement_id for order "
                "$s1.output.order_id has been created and will ship soon.",
            },
            "depends_on": ["s4"],
        },
        {
            "id": "s6",
            "tool": "send_customer_notification",
            "purpose": "Explain the decision if the order is not eligible",
            "inputs": {
                "customer_id": "C001",
                "channel": "email",
                "message": "We are sorry: order $s1.output.order_id is not eligible for a "
                "replacement under our policy. A support agent will contact you.",
            },
            "depends_on": ["s3"],
            "condition": {"ref": "$s3.output.eligible", "operator": "equals", "value": False},
        },
    ],
}

# "Compare employee E102's expected salary with the credited salary for December." (HR analyst)
PAYROLL_COMPARISON_PLAN = {
    "goal": "Compare E102's expected and credited salary for December 2025",
    "domain": "hr_payroll",
    "steps": [
        {
            "id": "s1",
            "tool": "get_employee",
            "purpose": "Get the employee's profile",
            "inputs": {"employee_id": "E102"},
        },
        {
            "id": "s2",
            "tool": "get_payroll_record",
            "purpose": "Get what payroll actually credited",
            "inputs": {"employee_id": "E102", "month": "2025-12"},
        },
        {
            "id": "s3",
            "tool": "get_salary_structure_for_month",
            "purpose": "Find the grade in effect and its salary structure",
            "inputs": {"employee_id": "E102", "month": "2025-12"},
        },
        {
            "id": "s4",
            "tool": "calculate_expected_salary",
            "purpose": "Calculate what should have been paid",
            "inputs": {
                "employee_id": "E102",
                "month": "2025-12",
                "structure": "$s3.output.structure",
                "working_days": "$s2.output.working_days",
                "loss_of_pay_days": "$s2.output.loss_of_pay_days",
            },
            "depends_on": ["s2", "s3"],
        },
        {
            "id": "s5",
            "tool": "compare_salary_with_payroll",
            "purpose": "Compare expected with credited and list discrepancies",
            "inputs": {"expected": "$s4.output", "actual": "$s2.output"},
            "depends_on": ["s2", "s4"],
        },
    ],
}

# "My laptop arrived damaged. I purchased it 10 days ago and want a refund."
# (customer C001, handled by a support agent). Pauses for approval at s5.
REFUND_REQUEST_TEXT = "My laptop arrived damaged. I purchased it 10 days ago and want a refund."

REFUND_PLAN = {
    "goal": "Refund customer C001 for a laptop that arrived damaged",
    "domain": "customer_support",
    "steps": [
        {
            "id": "s1",
            "tool": "find_customer_order",
            "purpose": "Find the laptop order",
            "inputs": {"customer_id": "C001", "product_hint": "laptop"},
        },
        {
            "id": "s2",
            "tool": "get_policy",
            "purpose": "Get the refund policy for the product's category",
            "inputs": {"policy_type": "refund", "category": "$s1.output.category"},
            "depends_on": ["s1"],
        },
        {
            "id": "s3",
            "tool": "check_refund_eligibility",
            "purpose": "Apply the refund policy to the order",
            "inputs": {"order": "$s1.output", "policy": "$s2.output", "reason": "damaged_on_arrival"},
            "depends_on": ["s1", "s2"],
        },
        {
            "id": "s4",
            "tool": "calculate_refund_amount",
            "purpose": "Calculate the refund and prepare it for review",
            "inputs": {"order": "$s1.output", "policy": "$s2.output", "eligibility": "$s3.output"},
            "depends_on": ["s3"],
            "condition": {"ref": "$s3.output.eligible", "operator": "equals", "value": True},
        },
        {
            "id": "s5",
            "tool": "issue_refund",
            "purpose": "Refund the customer (needs supervisor approval)",
            "inputs": {"proposal": "$s4.output"},
            "depends_on": ["s4"],
        },
        {
            "id": "s6",
            "tool": "send_customer_notification",
            "purpose": "Confirm the refund to the customer",
            "inputs": {
                "customer_id": "C001",
                "channel": "email",
                "message": "Your refund $s5.output.refund_id of $s5.output.currency "
                "$s5.output.amount for order $s5.output.order_id has been processed.",
            },
            "depends_on": ["s5"],
        },
        {
            "id": "s7",
            "tool": "send_customer_notification",
            "purpose": "Explain the decision if the order is not eligible",
            "inputs": {
                "customer_id": "C001",
                "channel": "email",
                "message": "We are sorry: order $s1.output.order_id is not eligible for a refund "
                "under our policy. A support agent will contact you.",
            },
            "depends_on": ["s3"],
            "condition": {"ref": "$s3.output.eligible", "operator": "equals", "value": False},
        },
    ],
}
