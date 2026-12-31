"""Explicit local user-governance boundary; no autonomous writes or export.

The caller must obtain authorization from the user in the selected relationship.
This API is not authentication or a substitute for the future review UI.
"""
from __future__ import annotations

import json

from .memory_store import MemoryStore
from .relational_history import MemoryProposal, MemoryRecord, RelationalEvent, require_id


class MemoryGovernance:
    def __init__(self, store: MemoryStore, relationship_id: str) -> None:
        require_id(relationship_id)
        if store.get_relationship(relationship_id) is None:
            raise ValueError("Unknown relationship.")
        self._store = store
        self.relationship_id = relationship_id

    @staticmethod
    def _require_confirmation(confirmed: bool) -> None:
        if confirmed is not True:
            raise ValueError("Explicit user confirmation is required.")

    def review(self) -> list[MemoryRecord]:
        """Management/history view, including retained superseded/revoked items."""
        return self._store.list_memory(self.relationship_id)

    def history(self) -> list[RelationalEvent]:
        return self._store.list_events(self.relationship_id)

    def confirm(self, proposal: MemoryProposal, *, confirmed: bool) -> MemoryRecord:
        self._require_confirmation(confirmed)
        return self._store.confirm(self.relationship_id, proposal, confirmed=confirmed)

    def correct(self, proposal: MemoryProposal, *, expected_version: int,
                confirmed: bool, retain_history: bool) -> MemoryRecord:
        """A scope change is a correction, requiring confirmation of the entire revision."""
        self._require_confirmation(confirmed)
        return self._store.correct(self.relationship_id, proposal, expected_version=expected_version,
                                   confirmed=confirmed, retain_history=retain_history)

    def revoke(self, memory_id: str, *, expected_version: int,
               confirmed: bool, retain_history: bool, source_session_id: str) -> bool:
        self._require_confirmation(confirmed)
        return self._store.revoke(self.relationship_id, memory_id, expected_version=expected_version,
                                  retain_history=retain_history, source_session_id=source_session_id)

    def delete(self, memory_id: str, *, expected_version: int, confirmed: bool) -> bool:
        self._require_confirmation(confirmed)
        return self._store.delete(self.relationship_id, memory_id, expected_version=expected_version)

    def export_json(self, *, requested_by_user: bool) -> str:
        self._require_confirmation(requested_by_user)
        return json.dumps(self._store.export_snapshot(self.relationship_id),
                          ensure_ascii=False, indent=2, allow_nan=False)
