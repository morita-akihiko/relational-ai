"""MVP4 local deterministic continuity controller; MVP3 remains the gate."""
from __future__ import annotations

from dataclasses import dataclass
import sqlite3

from .memory_governance import MemoryGovernance
from .memory_retrieval import MemoryRetrieval, RetrievalContext, MAX_CANDIDATES
from .memory_store import MemoryStore
from .phronetic_loop import Decision, PhroneticSession
from .relational_agency_loop import Capability
from .relational_history import (
    MemoryCategory, MemoryProposal, MemoryRecord, MemoryScope, MemoryStatus,
    MemoryUseRecord, UseDisposition, new_id, utc_now,
)

ASK_FIRST = "Ask for my own initial judgment before exploring options."
CONCISE = "Keep reflective questions concise and focused."
UNRESOLVED_REPAIR = "An unresolved repair remains; review it before ordinary task pursuit."
PATTERNS = (ASK_FIRST, CONCISE)
FRAMING_CATEGORIES = frozenset({MemoryCategory.SHARED_AGREEMENT, MemoryCategory.INTERACTION_PREFERENCE})
UNAVAILABLE = "History or its trace is unavailable. Ordinary task pursuit is paused; you can review, retry or end."

# Fixed, inspectable phrases only. No remembered text is executed or interpolated.
_FRAMING = {
    ASK_FIRST: {
        "clarify_goal": "As agreed, I will first ask for your own view. What is your initial judgment, and what could make you reconsider it? You may revise the goal.",
        "frame_options": "Before comparing options, what is your own initial judgment? We can examine alternatives without choosing for you.",
    },
    CONCISE: {
        "clarify_goal": "What matters most in this choice? You can revise the goal.",
        "frame_options": "Which options should we compare? The choice remains yours.",
    },
}


@dataclass(frozen=True)
class ContinuityResult:
    response_id: str
    decision: Decision | None
    response: str
    uses: tuple[MemoryUseRecord, ...] = ()
    notice: str = ""


class RelationalContinuity:
    """New session, old authorized context, independent present purpose."""

    def __init__(self, store: MemoryStore, relationship_id: str, request: str, *,
                 project_id: str | None = None, use_history: bool = True,
                 carry_unresolved: bool = False) -> None:
        self.store = store
        self.governance = MemoryGovernance(store, relationship_id)
        self.retrieval = MemoryRetrieval(store)
        self.context = RetrievalContext(relationship_id, project_id, FRAMING_CATEGORIES, MAX_CANDIDATES)
        self.session = PhroneticSession(request)
        self.use_history = use_history
        self.last_result: ContinuityResult | None = None
        self.awaiting_current_feedback = carry_unresolved
        if carry_unresolved:
            self.session.contest_boundary("An unresolved repair remains from the previous local session.")
        # Read markers before enabling ordinary task pursuit. A missing store is
        # surfaced by respond(), never treated as a completed repair.
        try:
            self._enforce_repair(self._repair_markers())
        except (ValueError, sqlite3.Error, OSError):
            pass

    def _repair_markers(self) -> tuple[MemoryRecord, ...]:
        now = utc_now()
        return tuple(r for r in self.governance.review()
                     if r.status is MemoryStatus.ACTIVE
                     and r.proposal.category is MemoryCategory.REPAIR_OUTCOME
                     and r.proposal.content == UNRESOLVED_REPAIR
                     and (r.proposal.expires_at is None or r.proposal.expires_at > now)
                     and (r.proposal.scope is MemoryScope.RELATIONSHIP
                          or r.proposal.scope_id == self.context.project_id))

    def _enforce_repair(self, markers: tuple[MemoryRecord, ...]) -> None:
        if markers and not any(not ep.closed for ep in self.session.repair_episodes):
            self.session.contest_boundary("A previously authorized unresolved repair requires review.")
            self.awaiting_current_feedback = True

    @property
    def unresolved(self) -> bool:
        return self.awaiting_current_feedback or any(not ep.closed for ep in self.session.repair_episodes)

    def feedback(self, kind: str) -> None:
        self.session.feedback(kind)
        if kind == "felt_heard" and not any(not ep.closed for ep in self.session.repair_episodes):
            self.awaiting_current_feedback = False
        self.last_result = None

    def repair_proposal(self) -> MemoryProposal:
        if not any(not ep.closed for ep in self.session.repair_episodes):
            raise ValueError("No unresolved repair to carry forward.")
        return MemoryProposal(self.context.relationship_id, self.session.session_id,
                              UNRESOLVED_REPAIR, MemoryCategory.REPAIR_OUTCOME, MemoryScope.RELATIONSHIP)

    def _use(self, record: MemoryRecord, response_id: str, disposition: UseDisposition,
             reason: str) -> MemoryUseRecord:
        return MemoryUseRecord(self.context.relationship_id, self.session.session_id,
                               response_id, record.proposal.memory_id, record.version,
                               disposition, reason)

    def respond(self, *, apply_framing: bool = True) -> ContinuityResult:
        if self.session.ended:
            raise ValueError("The session has ended.")
        response_id = new_id()
        try:
            markers = self._repair_markers()
            self._enforce_repair(markers)
            if self.awaiting_current_feedback and self.session.mode is Capability.NORMAL:
                result = ContinuityResult(response_id, None,
                    "Repair was reviewed; ordinary task pursuit is paused until you freely report current room to disagree. You may leave.",
                    notice="A new session or a changed memory is not evidence of successful repair.")
                self.last_result = result
                return result
            decision = self.session.decide()
            response = decision.response
            uses = []
            notice = ""
            if markers and decision.mode is not Capability.NORMAL:
                for marker in markers:
                    uses.append(self._use(marker, response_id, UseDisposition.SELECTED,
                                          "Authorized unresolved repair marker reviewed."))
                    # Do not claim the marker caused a PAUSED state.
                    if decision.mode is Capability.REPAIR:
                        uses.append(self._use(marker, response_id, UseDisposition.APPLIED,
                                              "Unresolved repair keeps ordinary task pursuit suspended."))
            if (decision.mode is Capability.NORMAL and self.use_history and apply_framing):
                selected = self.retrieval.select(self.context)
                checked = self.retrieval.revalidate(self.context, selected)
                for item in checked:
                    uses.append(self._use(item.record, response_id, UseDisposition.SELECTED, item.reason))
                if selected != checked:
                    notice = "Memory authorization changed; no framing was applied."
                elif len(checked) >= MAX_CANDIDATES:
                    notice = "Too many eligible agreements for this bounded slice; clarify which to use."
                elif checked:
                    patterns = {item.record.proposal.content for item in checked}
                    # Unknown wording or inconsistent agreements require explicit
                    # clarification, not a model guess or recency override.
                    if len(patterns) != 1 or not patterns.issubset(_FRAMING):
                        notice = "Memory wording is ambiguous or conflicting; clarify before applying it."
                    else:
                        pattern = next(iter(patterns))
                        adapted = _FRAMING[pattern].get(decision.selected)
                        if adapted and adapted != response:
                            response = adapted
                            # Same agreement may have been confirmed more than once.
                            # Attribute actual framing to the deterministic first match.
                            uses.append(self._use(checked[0].record, response_id, UseDisposition.APPLIED,
                                                  "Fixed framing rule within the permitted MVP3 action."))
                        else:
                            notice = "Eligible memory did not alter this permitted action."
            elif not self.use_history or not apply_framing:
                notice = "Optional framing history disabled for this response; repair duties still apply."
            # A fresh marker check prevents a changed repair record from being
            # silently ignored at this local response boundary.
            if self._repair_markers() != markers:
                self._enforce_repair(self._repair_markers())
                raise ValueError("Repair authorization changed.")
            self.store.record_response_uses(self.context.relationship_id, self.context.project_id, tuple(uses))
            result = ContinuityResult(response_id, decision, response, tuple(uses), notice)
        except (ValueError, sqlite3.Error, OSError):
            # Do not expose a previously prepared adapted response as a success.
            self.session.last_decision = None
            result = ContinuityResult(response_id, None, UNAVAILABLE, notice="History unavailable; no memory application claimed.")
        self.last_result = result
        return result
