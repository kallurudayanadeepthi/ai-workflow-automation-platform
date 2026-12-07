"""Read-only view of the tool catalogue.

There is deliberately no endpoint that runs a tool directly: tools run
only inside a validated, permission-checked workflow (Milestone 5+).
"""

from fastapi import APIRouter, Depends

from app.registry.base import Domain, ToolDescription
from app.registry.registry import ToolRegistry, get_registry

router = APIRouter(prefix="/tools", tags=["Tool registry"])


@router.get("", response_model=list[ToolDescription])
def list_tools(
    domain: Domain | None = None, registry: ToolRegistry = Depends(get_registry)
) -> list[ToolDescription]:
    """Every registered tool with its schemas, permission and risk level."""
    return registry.describe(domain=domain)
