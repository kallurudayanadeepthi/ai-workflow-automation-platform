"""Plans shown to a user, kept briefly so the SAME plan can be run.

    POST /requests/plan                  -> the plan, and a preview_id
    POST /requests/previews/{id}/run     -> runs exactly that plan (no second LLM call)

Without this, confirming a previewed plan would ask the model again, and the
plan that runs could differ from the one the person reviewed.

A preview can be run once, only by the user who made it, and only within
its time limit (15 minutes by default). Previews live in memory: after a
restart the user simply previews again. Nothing personal is kept that the
run would not keep anyway (the request text is already redacted).
"""

import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.planning.planner import PlanningResult

PREVIEW_ID_PATTERN = r"^pre_[a-f0-9]{16}$"


@dataclass
class _Preview:
    user_id: str
    expires_at: datetime
    result: PlanningResult


def _now() -> datetime:
    return datetime.now(timezone.utc)


class PlanPreviews:
    def __init__(
        self,
        *,
        ttl: timedelta = timedelta(minutes=15),
        max_items: int = 500,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self.ttl = ttl
        self.max_items = max_items
        self._clock = clock
        self._items: dict[str, _Preview] = {}

    def save(self, result: PlanningResult, user_id: str) -> str:
        """Keep a valid plan; returns its preview ID."""
        if result.status != "planned" or result.validation is None:
            raise ValueError("Only a valid plan can be kept for running")
        self._prune()
        preview_id = f"pre_{secrets.token_hex(8)}"
        self._items[preview_id] = _Preview(user_id, self._clock() + self.ttl, result)
        return preview_id

    def take(self, preview_id: str, user_id: str) -> PlanningResult | None:
        """The plan, once. None if unknown, expired, used, or someone else's."""
        item = self._items.get(preview_id)
        if item is None or item.user_id != user_id:
            return None  # someone else's preview stays usable by its owner
        del self._items[preview_id]
        return item.result if item.expires_at > self._clock() else None

    def __len__(self) -> int:
        return len(self._items)

    def _prune(self) -> None:
        now = self._clock()
        for key in [k for k, v in self._items.items() if v.expires_at <= now]:
            del self._items[key]
        while len(self._items) >= self.max_items:  # oldest first (dicts keep insertion order)
            del self._items[next(iter(self._items))]
