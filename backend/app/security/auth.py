"""DEMO-ONLY sign-in: fixed bearer tokens for synthetic users.

    Authorization: Bearer demo-supervisor-vikram

Each token maps to one made-up user with one role. In Swagger (/docs),
click "Authorize" and paste a token.

THIS IS NOT REAL AUTHENTICATION. The tokens are public (they are in this
file and the README). A real deployment would verify a signed token from
the company's identity provider (Okta, Entra ID, ...) and read the user's
role from it; everything downstream of get_current_user would stay the same.
"""

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from .roles import SELF_SCOPED_ROLES, Role, permissions_for


class User(BaseModel):
    user_id: str
    display_name: str
    role: Role
    employee_id: str | None = None  # the HR record this user IS (for self-service)

    @property
    def permissions(self) -> frozenset[str]:
        return permissions_for(self.role)


DEMO_USERS: dict[str, User] = {
    "demo-agent-asha": User(user_id="agent.asha", display_name="Asha (support agent)", role="support_agent"),
    "demo-agent-ravi": User(user_id="agent.ravi", display_name="Ravi (support agent)", role="support_agent"),
    "demo-supervisor-vikram": User(
        user_id="supervisor.vikram", display_name="Vikram (support supervisor)", role="support_supervisor"
    ),
    "demo-supervisor-neha": User(
        user_id="supervisor.neha", display_name="Neha (support supervisor)", role="support_supervisor"
    ),
    "demo-analyst-meera": User(user_id="analyst.meera", display_name="Meera (HR analyst)", role="hr_analyst"),
    "demo-employee-arjun": User(
        user_id="employee.arjun", display_name="Arjun Sharma (employee E102)", role="employee", employee_id="E102"
    ),
}

# Which business domains each role may see runs and approvals for.
ROLE_DOMAINS: dict[str, frozenset[str]] = {
    "support_agent": frozenset({"customer_support"}),
    "support_supervisor": frozenset({"customer_support"}),
    "hr_analyst": frozenset({"hr_payroll"}),
    "employee": frozenset({"hr_payroll"}),  # their own runs only (see sees_only_own_runs)
}

# The permission needed to approve a paused step, per domain.
APPROVAL_PERMISSION: dict[str, str] = {
    "customer_support": "approvals:support",
    "hr_payroll": "approvals:hr",
}

_bearer = HTTPBearer(auto_error=False, description="Demo token, e.g. demo-supervisor-vikram")


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> User:
    user = DEMO_USERS.get(credentials.credentials) if credentials else None
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in with a demo bearer token (see README: Demo users)",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def can_see_domain(user: User, domain: str) -> bool:
    return domain in ROLE_DOMAINS.get(user.role, frozenset())


def can_approve(user: User, domain: str) -> bool:
    permission = APPROVAL_PERMISSION.get(domain)
    return permission is not None and permission in user.permissions


def subject_of(user: User) -> dict[str, str] | None:
    """For self-service users, the only record their plans may touch.

    Returns None for staff roles, which may work on anyone in their domain.
    An employee with no HR record gets an ID that matches nothing.
    """
    if user.role not in SELF_SCOPED_ROLES:
        return None
    return {"employee_id": user.employee_id or "-"}


def sees_only_own_runs(user: User) -> bool:
    return user.role in SELF_SCOPED_ROLES
