"""Deterministic eligibility and bounded selection, separate from actual use.

No text matching, model inference, or response generation takes place here.
The user-selected relationship and project context must be supplied by the app.
"""
from __future__ import annotations

from dataclasses import dataclass

from .memory_store import MemoryStore
from .relational_history import (
    MemoryCategory, MemoryRecord, MemoryScope, MemoryStatus, require_id, utc_now,
)

MAX_CANDIDATES = 20


@dataclass(frozen=True)
class RetrievalContext:
    relationship_id: str
    project_id: str | None = None
    categories: frozenset[MemoryCategory] = frozenset()
    limit: int = 5

    def __post_init__(self) -> None:
        require_id(self.relationship_id)
        if self.project_id is not None:
            require_id(self.project_id)
        if not isinstance(self.categories, frozenset) or any(
            not isinstance(c, MemoryCategory) for c in self.categories
        ):
            raise ValueError("Categories must be explicitly typed.")
        if type(self.limit) is not int or not 1 <= self.limit <= MAX_CANDIDATES:
            raise ValueError("Candidate limit must be between 1 and 20.")


@dataclass(frozen=True)
class SelectedMemory:
    record: MemoryRecord
    reason: str


class MemoryRetrieval:
    def __init__(self, store: MemoryStore) -> None:
        self._store = store

    def select(self, context: RetrievalContext) -> tuple[SelectedMemory, ...]:
        if self._store.get_relationship(context.relationship_id) is None:
            raise ValueError("Unknown relationship; history unavailable.")
        if not context.categories:
            # Explicit categorical relevance required; never retrieve all by default.
            return ()
        now = utc_now()
        latest: dict[str, MemoryRecord] = {}
        for record in self._store.list_memory(context.relationship_id):
            key = record.proposal.memory_id
            if key not in latest or latest[key].version < record.version:
                latest[key] = record
        eligible = []
        for record in latest.values():
            p = record.proposal
            if (
                p.relationship_id != context.relationship_id
                or record.status is not MemoryStatus.ACTIVE
                or record.source != "user_confirmed"
                or p.category not in context.categories
                or (p.expires_at is not None and p.expires_at <= now)
            ):
                continue
            if p.scope is MemoryScope.PROJECT and p.scope_id == context.project_id:
                reason = "Confirmed current revision; project and category match."
            elif p.scope is MemoryScope.RELATIONSHIP:
                reason = "Confirmed current revision; relationship and category match."
            else:
                continue
            eligible.append(SelectedMemory(record, reason))
        # Project-specific candidates first, most recently confirmed first.
        # This is an inspectable ordering, not a normative conflict resolution.
        eligible.sort(key=lambda item: item.record.proposal.memory_id)
        eligible.sort(key=lambda item: item.record.confirmed_at, reverse=True)
        eligible.sort(key=lambda item: item.record.proposal.scope is MemoryScope.PROJECT, reverse=True)
        return tuple(eligible[:context.limit])

    def revalidate(self, context: RetrievalContext,
                   previously_selected: tuple[SelectedMemory, ...]) -> tuple[SelectedMemory, ...]:
        """Drop any selection no longer current/eligible; never silently add one."""
        allowed = {(x.record.proposal.memory_id, x.record.version): x for x in self.select(context)}
        return tuple(allowed[key] for item in previously_selected
                     if item.record.proposal.relationship_id == context.relationship_id
                     and (key := (item.record.proposal.memory_id, item.record.version)) in allowed
                     and allowed[key].record == item.record)
