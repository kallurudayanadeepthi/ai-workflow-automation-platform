"""The tool registry: the platform's approved catalogue of actions.

If a tool is not registered here, nothing can run it. The planner only
sees tools from this catalogue, and the validator (Milestone 4) rejects
any plan that names something else.

Adding a new capability means writing a new @tool function and adding
it to build_default_registry(). The workflow engine does not change.
"""

from collections.abc import Iterable
from functools import lru_cache

from .base import Domain, ToolDescription, ToolSpec, UnknownToolError


class ToolRegistry:
    def __init__(self, tools: Iterable[ToolSpec] = ()) -> None:
        self._tools: dict[str, ToolSpec] = {}
        for spec in tools:
            self.register(spec)

    def register(self, spec: ToolSpec) -> None:
        if not isinstance(spec, ToolSpec):
            raise TypeError("Only ToolSpec objects (made with @tool) can be registered")
        if spec.name in self._tools:
            raise ValueError(f"A tool named '{spec.name}' is already registered")
        self._tools[spec.name] = spec

    def get(self, name: str) -> ToolSpec:
        try:
            return self._tools[name]
        except KeyError:
            raise UnknownToolError(f"No registered tool named '{name}'") from None

    def has(self, name: str) -> bool:
        return name in self._tools

    def all(self) -> list[ToolSpec]:
        return sorted(self._tools.values(), key=lambda t: (t.domain, t.name))

    def describe(
        self,
        *,
        domain: Domain | None = None,
        permissions: set[str] | None = None,
    ) -> list[ToolDescription]:
        """Catalogue entries, optionally narrowed.

        `permissions` lets us show a user (and the planner acting for them)
        only the tools they are allowed to use.
        """
        return [
            spec.describe()
            for spec in self.all()
            if (domain is None or spec.domain == domain)
            and (permissions is None or spec.permission in permissions)
        ]


def build_default_registry() -> ToolRegistry:
    # Imported here so that importing the registry module alone stays cheap
    # and free of circular imports.
    from .tools import payroll_tools, refund_tools, support_tools

    return ToolRegistry([*support_tools.TOOLS, *refund_tools.TOOLS, *payroll_tools.TOOLS])


@lru_cache
def get_registry() -> ToolRegistry:
    """The shared registry used by the API (built once, on first use)."""
    return build_default_registry()
