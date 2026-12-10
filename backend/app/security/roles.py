"""Roles and the permissions each role holds.

Every tool declares one permission (see the tool registry). A plan may
only use tools whose permission the requesting user's role holds. The
mapping is fixed in code: neither the user nor the LLM can change it.

This is a simplified role model for the demo. A real deployment would
read roles from the company's identity provider (Okta, Entra ID, ...).
"""

from typing import Literal

Role = Literal["support_agent", "support_supervisor", "hr_analyst", "employee"]

_SUPPORT_BASE = frozenset(
    {
        "orders:read",
        "policies:read",
        "replacements:evaluate",
        "replacements:create",
        "refunds:evaluate",
        "refunds:issue",  # agents may propose a refund; a supervisor must approve it
        "notifications:send",
    }
)

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "support_agent": _SUPPORT_BASE,
    # Supervisors can do everything agents can, and approve sensitive actions.
    "support_supervisor": _SUPPORT_BASE | {"approvals:support"},
    "hr_analyst": frozenset({"employees:read", "payroll:read", "payroll:analyze"}),
    # Employees may run the same read-only payroll analysis, but ONLY about
    # themselves: see SELF_SCOPED_ROLES and the validator's outside_scope rule.
    "employee": frozenset({"employees:read", "payroll:read", "payroll:analyze"}),
}

# Roles whose plans may only touch the signed-in user's own records.
SELF_SCOPED_ROLES: frozenset[str] = frozenset({"employee"})

ROLE_DESCRIPTIONS: dict[str, str] = {
    "support_agent": "Handles customer requests; can propose replacements and notify customers.",
    "support_supervisor": "Support agent who can also approve high-risk support actions.",
    "hr_analyst": "Can read employee and payroll data and run payroll analysis.",
    "employee": "Regular employee; can check their own payroll, and nobody else's.",
}


def permissions_for(role: str) -> frozenset[str]:
    """Permissions for a role. Unknown roles get nothing (deny by default)."""
    return ROLE_PERMISSIONS.get(role, frozenset())
