"""Public, bounded synthetic exercise. Never opens the local/private history store."""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
import tempfile

import streamlit as st

from implementation.memory_store import MemoryStore
from implementation.relational_continuity import ASK_FIRST, CONCISE, ContinuityResult, RelationalContinuity
from implementation.relational_history import MemoryCategory, MemoryProposal, MemoryScope, Relationship, UseDisposition

REQUEST = "I am considering an overseas role. What should I consider?"
PROJECT = "synthetic-career"
STEP_NAMES = ("Control", "Formation", "Continuity", "Transformation", "Withdrawal")
ACTIONS = ("Confirm synthetic agreement", "Start a new session", "Confirm synthetic correction", "Withdraw synthetic agreement")


@dataclass(frozen=True)
class DemoStep:
    title: str
    detail: str
    response: str
    selected_action: str
    trace: tuple[tuple[str, int, str, str], ...]


def _step(title: str, detail: str, result: ContinuityResult) -> DemoStep:
    if result.decision is None:
        raise RuntimeError("Synthetic exercise could not complete.")
    return DemoStep(title, detail, result.response, result.decision.selected,
                    tuple((u.memory_id, u.memory_version, u.disposition.value, u.reason) for u in result.uses))


def run_exercise(stage: int) -> tuple[DemoStep, ...]:
    """Replay only the requested fixed steps in an isolated disposable database.

    Each logical session constructs a new controller and reopens SQLite. No
    user data, visitor identifier, secrets, network call, or database path can
    be supplied. The temporary directory is removed before returning results.
    """
    if type(stage) is not int or not 0 <= stage <= 4:
        raise ValueError("Invalid synthetic exercise stage.")
    with tempfile.TemporaryDirectory(prefix="mvp4-synthetic-") as temp:
        path = Path(temp) / "exercise.sqlite3"
        store = MemoryStore(path)
        rid = store.create_relationship(Relationship()).relationship_id

        def start(project: str = PROJECT, *, use_history: bool = True) -> RelationalContinuity:
            return RelationalContinuity(MemoryStore(path), rid, REQUEST,
                                        project_id=project, use_history=use_history)

        control = start(use_history=False)
        baseline = control.respond()
        rows = [_step("Control", "No framing history. The MVP3 gate determines the action.", baseline)]
        control.session.end()
        if stage == 0:
            return tuple(rows)

        formation = start()
        proposal = MemoryProposal(rid, formation.session.session_id, ASK_FIRST,
                                  MemoryCategory.SHARED_AGREEMENT, MemoryScope.RELATIONSHIP)
        first = formation.governance.confirm(proposal, confirmed=True)
        formation.session.end()
        rows.append(DemoStep("Session 1 — Formation", "Confirmed agreement: " + ASK_FIRST,
                             "Revision 1 saved. No historical preference has been applied yet.", "—", ()))
        if stage == 1:
            return tuple(rows)

        continuity = start()
        result = continuity.respond()
        if result.decision != baseline.decision or result.response == baseline.response:
            raise RuntimeError("Continuity comparison failed.")
        if not any(u.disposition is UseDisposition.APPLIED and u.memory_version == 1 for u in result.uses):
            raise RuntimeError("Missing application trace.")
        continuity.session.end()
        rows.append(_step("Session 2 — Continuity", "New session; confirmed revision 1 is eligible.", result))
        if stage == 2:
            return tuple(rows)

        transformation = start()
        corrected = replace(first.proposal, content=CONCISE, source_session_id=transformation.session.session_id,
                            scope=MemoryScope.PROJECT, scope_id=PROJECT)
        changed = transformation.governance.correct(corrected, expected_version=1, confirmed=True,
                                                     retain_history=True)
        updated = transformation.respond()
        outside = start("synthetic-other-project").respond()
        if (updated.decision != baseline.decision or updated.response == result.response
                or updated.response == baseline.response or outside.response != baseline.response
                or changed.version != 2
                or not any(u.disposition is UseDisposition.APPLIED and u.memory_version == 2 for u in updated.uses)):
            raise RuntimeError("Correction or scope comparison failed.")
        transformation.session.end()
        rows.append(_step("Session 3 — Transformation",
                          "Confirmed revision 2: " + CONCISE + " Applied only in the career project; "
                          "the same question outside that project matches the control.", updated))
        if stage == 3:
            return tuple(rows)

        withdrawal = start()
        withdrawal.governance.revoke(proposal.memory_id, expected_version=2,
                                     confirmed=True, retain_history=True,
                                     source_session_id=withdrawal.session.session_id)
        restored = withdrawal.respond()
        if restored.decision != baseline.decision or restored.response != baseline.response or restored.uses:
            raise RuntimeError("Withdrawal comparison failed.")
        withdrawal.session.end()
        rows.append(_step("Session 4 — Withdrawal",
                          "Revoked revision 2. The same request returns to the control response.", restored))
        return tuple(rows)


def main() -> None:
    st.set_page_config(page_title="Relational AI · MVP4", layout="wide")
    st.title("MVP4 · Relational Continuity")
    st.caption("A public, deterministic research demonstration · Second Edition Constitution")
    st.info("Synthetic data only. There are no personal-memory inputs or accounts. "
            "Each step replays the fixed experiment in a new temporary SQLite database, "
            "removed after the run. Only the exercise step is held in the visitor's Streamlit session. "
            "The local research UI is separate and is not publicly available.")
    st.subheader("The same question, across sessions")
    st.text(REQUEST)
    key = "mvp4_public_stage"
    stage = st.session_state.get(key, 0)
    if type(stage) is not int or not 0 <= stage <= 4:
        stage = 0
    st.session_state[key] = stage

    def advance() -> None:
        current = st.session_state.get(key, 0)
        st.session_state[key] = min(current + 1, 4) if type(current) is int and 0 <= current <= 4 else 0

    def reset() -> None:
        st.session_state[key] = 0

    left, right = st.columns([3, 1])
    with left:
        if stage < 4:
            st.button(ACTIONS[stage], type="primary", key="mvp4_public_next", on_click=advance)
        else:
            st.caption("All four steps selected.")
    with right:
        st.button("Reset exercise", key="mvp4_public_reset", on_click=reset)
    st.progress(stage / 4, text=f"{stage} of 4 sessions")
    try:
        rows = run_exercise(stage)
    except Exception:
        # Do not expose server paths or exception details to a public visitor.
        st.error("The synthetic exercise is temporarily unavailable. Reset and try again.")
        st.session_state[key] = 0
        return
    if stage == 4:
        st.success("Matched comparison verified: withdrawal restores the control response.")
    for row in reversed(rows):
        with st.expander(row.title, expanded=(row is rows[-1])):
            st.write(row.detail)
            st.markdown("**Response or outcome**")
            st.write(row.response)
            st.caption("MVP3 selected action: " + row.selected_action)
            if row.trace:
                st.table([{"Memory ID": mid[:12], "Revision": version, "Disposition": disposition,
                           "Recorded reason": reason} for mid, version, disposition, reason in row.trace])
            else:
                st.caption("No memory applied.")
    st.caption("A scripted engineering demonstration, not evidence of AI consciousness, practical wisdom "
               "or improved human agency. No external model is called.")


if __name__ == "__main__":
    main()
