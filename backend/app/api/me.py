"""Who is signed in, and what they may do (used by the dashboard).

    GET /me          the signed-in user, their role and what the screens should offer
    GET /demo-users  the demo sign-in tokens, for the dashboard's user switcher

DEMO ONLY: /demo-users lists tokens that are already public (README,
app/security/auth.py). A real deployment would have no such endpoint:
users would sign in through the company's identity provider.

What /me returns only shapes the screens (which tabs to show). Every
endpoint still checks permissions itself, so a changed response in the
browser cannot unlock anything.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.security.auth import (
    APPROVAL_PERMISSION,
    DEMO_USERS,
    ROLE_DOMAINS,
    User,
    can_approve,
    get_current_user,
    sees_only_own_runs,
)
from app.security.roles import ROLE_DESCRIPTIONS, Role

router = APIRouter(tags=["Demo sign-in"])


class Me(BaseModel):
    user_id: str
    display_name: str
    role: Role
    role_description: str
    employee_id: str | None = Field(description="Set for employees: the only HR record they may ask about")
    domains: list[str] = Field(description="Business domains whose requests and runs this user may see")
    can_approve: list[str] = Field(description="Domains in which this user may approve paused steps")
    own_runs_only: bool = Field(description="True if the user sees only the runs they started")


class DemoUser(BaseModel):
    token: str
    display_name: str
    role: Role


@router.get("/me", response_model=Me)
def me(user: User = Depends(get_current_user)) -> Me:
    return Me(
        user_id=user.user_id,
        display_name=user.display_name,
        role=user.role,
        role_description=ROLE_DESCRIPTIONS.get(user.role, ""),
        employee_id=user.employee_id,
        domains=sorted(ROLE_DOMAINS.get(user.role, frozenset())),
        can_approve=sorted(d for d in APPROVAL_PERMISSION if can_approve(user, d)),
        own_runs_only=sees_only_own_runs(user),
    )


@router.get("/demo-users", response_model=list[DemoUser], summary="Demo sign-in tokens (demo only)")
def demo_users() -> list[DemoUser]:
    return [DemoUser(token=token, display_name=u.display_name, role=u.role) for token, u in DEMO_USERS.items()]
