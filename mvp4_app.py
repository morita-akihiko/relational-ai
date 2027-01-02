"""Local, synthetic-data-only MVP4 UI. See MVP4_IMPLEMENTATION.md for run command."""
from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
import os
from pathlib import Path
import sqlite3

import streamlit as st

from implementation.memory_store import MemoryStore
from implementation.relational_continuity import (
    ASK_FIRST, CONCISE, PATTERNS, UNRESOLVED_REPAIR, RelationalContinuity,
)
from implementation.relational_history import MemoryCategory, MemoryProposal, MemoryScope, MemoryStatus, Relationship, utc_now

PREPARED_REQUEST = "I am considering an international speaking opportunity. What should I consider?"
ERRORS = (ValueError, sqlite3.Error, OSError)


def _changed(controller: RelationalContinuity) -> None:
    controller.last_result = None
    st.session_state.pop("mvp4_export", None)
    st.rerun()


def memory_panel(controller: RelationalContinuity, *, allow_plaintext_export: bool = True) -> None:
    gov, session = controller.governance, controller.session
    st.subheader("Memory governance")
    st.caption("Only explicitly saved synthetic agreements persist. Current requests, feedback and draft text are not stored by default.")
    options = (*PATTERNS, "Other confirmed note (history only)")
    with st.form("memory_new_" + session.session_id, clear_on_submit=True):
        pattern = st.selectbox("Agreement", options, index=0)
        note = st.text_area("Other note (optional)")
        scope = st.selectbox("Memory scope", ("relationship", "project"))
        days = st.number_input("Expires after days (0 = no expiry)", min_value=0, max_value=365, value=0)
        confirm = st.checkbox("I confirm this exact agreement and scope for later sessions")
        save = st.form_submit_button("Confirm and save memory")
    if save:
        try:
            custom = pattern not in PATTERNS
            proposal = MemoryProposal(
                gov.relationship_id, session.session_id, note.strip() if custom else pattern,
                MemoryCategory.TURNING_POINT if custom else MemoryCategory.SHARED_AGREEMENT,
                MemoryScope(scope), controller.context.project_id if scope == "project" else None,
                utc_now() + timedelta(days=days) if days else None,
            )
            gov.confirm(proposal, confirmed=confirm)
            _changed(controller)
        except ERRORS:
            st.error("Memory was not saved. Confirm the exact content, and select a project before using project scope.")
    if controller.unresolved:
        st.info("An unresolved repair can be carried forward only with your explicit permission.")
        with st.form("repair_retention_" + session.session_id, clear_on_submit=True):
            consent = st.checkbox("Save a minimal unresolved repair marker for future sessions")
            carry = st.form_submit_button("Confirm repair continuity")
        if carry:
            try:
                # One marker is sufficient; do not duplicate it on reruns.
                if not controller._repair_markers():
                    gov.confirm(controller.repair_proposal(), confirmed=consent)
                    _changed(controller)
                else:
                    st.info("A repair marker is already active.")
            except ERRORS:
                st.error("No new repair marker was saved.")

    records = gov.review()
    if not records:
        st.info("No retained memory in this relationship.")
    latest = {}
    for record in records:
        p = record.proposal
        latest[p.memory_id] = record
        st.text(f"{p.content}\n{p.category.value} · {p.scope.value} · {p.scope_id or '—'} · "
                f"v{record.version} · {record.status.value} · expires {p.expires_at or 'never'}")
    if latest:
        memory_id = st.selectbox("Memory to manage", list(latest),
                                 format_func=lambda x: f"{x[:8]} · v{latest[x].version} · {latest[x].status.value}",
                                 key="manage_" + session.session_id)
        record = latest[memory_id]
        p = record.proposal
        key = f"{session.session_id}_{memory_id}_{record.version}"
        if record.status is MemoryStatus.ACTIVE:
            with st.form("correction_" + key):
                corrected = st.text_area("Corrected memory", value=p.content)
                new_scope = st.selectbox("Corrected scope", ("relationship", "project"),
                                         index=0 if p.scope is MemoryScope.RELATIONSHIP else 1)
                project = st.text_input("Corrected project ID", value=p.scope_id or controller.context.project_id or "")
                retain = st.checkbox("Keep earlier content as history", value=False)
                consent = st.checkbox("I confirm this corrected content and scope")
                update = st.form_submit_button("Confirm correction")
            if update:
                try:
                    if p.category is MemoryCategory.REPAIR_OUTCOME and controller.unresolved:
                        if any(not ep.closed for ep in session.repair_episodes):
                            raise ValueError("Review the repair before recording a revised outcome.")
                    changed = replace(p, content=corrected.strip(), source_session_id=session.session_id,
                                      scope=MemoryScope(new_scope), scope_id=project.strip() if new_scope == "project" else None)
                    gov.correct(changed, expected_version=record.version, confirmed=consent, retain_history=retain)
                    _changed(controller)
                except ERRORS:
                    st.error("Correction was not saved. Verify confirmation, scope and repair status.")
        with st.form("withdraw_" + key):
            keep = st.checkbox("Keep withdrawn content as history", value=False)
            consent = st.checkbox("I confirm withdrawal")
            revoke = st.form_submit_button("Withdraw memory", disabled=record.status is MemoryStatus.REVOKED)
        if revoke:
            try:
                gov.revoke(memory_id, expected_version=record.version, confirmed=consent,
                           retain_history=keep, source_session_id=session.session_id)
                _changed(controller)
            except ERRORS:
                st.error("Withdrawal was not performed.")
        with st.form("erase_" + key):
            consent = st.checkbox("I confirm deletion of all revisions and associated traces")
            erase = st.form_submit_button("Delete memory")
        if erase:
            try:
                gov.delete(memory_id, expected_version=record.version, confirmed=consent)
                _changed(controller)
            except ERRORS:
                st.error("Deletion was not performed.")
    with st.expander("Inspect retained relational events"):
        st.json([{"event_id": e.event_id, "type": e.event_type.value, "session": e.source_session_id}
                 for e in gov.history()])
    if not allow_plaintext_export:
        return
    if st.button("Prepare history export"):
        st.session_state["mvp4_export"] = (gov.relationship_id, gov.export_json(requested_by_user=True))
    export = st.session_state.get("mvp4_export")
    if export and export[0] == gov.relationship_id:
        st.download_button("Download relationship history (JSON)", export[1], "relational-history.json",
                           mime="application/json")
        st.caption("Exported copies remain under your control; in-app deletion does not erase prior downloads.")


def main() -> None:
    st.set_page_config(page_title="Relational AI · MVP4", layout="wide")
    st.title("MVP4 · Relational Continuity")
    if os.getenv("MVP4_LOCAL_SYNTHETIC") != "1":
        st.error("Local synthetic-data mode is not enabled. Run the documented localhost command; no storage was opened.")
        return
    st.warning("Local, single-operator prototype. Use synthetic data only. The database is not encrypted or authenticated. No model API is called.")
    path = Path(os.getenv("MVP4_DB_PATH", "relational_data/history.sqlite3"))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        store = MemoryStore(path)
        relationships = store.list_relationships()
    except ERRORS:
        st.error("History storage unavailable. Ordinary task pursuit is paused.")
        return
    with st.sidebar:
        st.header("Relationship")
        if st.button("Create new relationship"):
            try:
                relationship = store.create_relationship(Relationship())
                st.session_state["mvp4_relationship_id"] = relationship.relationship_id
                st.session_state.pop("mvp4_export", None)
                st.rerun()
            except ERRORS:
                st.error("Could not create a relationship.")
        if not relationships:
            st.info("Create a relationship to begin.")
            return
        ids = [r.relationship_id for r in relationships]
        rid = st.selectbox("Select relationship", ids, key="mvp4_relationship_id")
        with st.form("new_session_" + rid):
            request = st.text_area("Current request", value=PREPARED_REQUEST)
            project = st.text_input("Project ID (optional)")
            use_history = st.checkbox("Use authorized framing history", value=True)
            start = st.form_submit_button("Start new session")
        if start:
            try:
                previous = st.session_state.get("mvp4_controller")
                carry = bool(previous and previous.context.relationship_id == rid and previous.unresolved)
                # End the previous session explicitly when the user starts a new one.
                controller = RelationalContinuity(store, rid, request, project_id=project.strip() or None,
                                                  use_history=use_history, carry_unresolved=carry)
                if previous:
                    previous.session.end()
                st.session_state["mvp4_controller"] = controller
                _changed(controller)
            except ERRORS:
                st.error("Session could not start.")
    c = st.session_state.get("mvp4_controller")
    if not c or c.context.relationship_id != rid:
        st.info("Start a new session for the selected relationship.")
        return
    s = c.session
    st.caption(f"Session {s.session_id[:10]} · Project {c.context.project_id or 'none'} · Framing {'on' if c.use_history else 'off'}")
    dialogue, memory = st.tabs(["Deliberation", "Relationship history"])
    with dialogue:
        st.subheader("Current goal")
        st.text(s.goal.text)
        if not s.ended:
            with st.form("purpose_" + s.session_id):
                goal = st.text_area("Revise current goal", value=s.goal.text)
                purpose = st.text_input("Confirm a present purpose (optional)", value="", key="purpose_text_" + s.session_id)
                save = st.form_submit_button("Update current goal and purpose")
            if save:
                try:
                    if goal.strip() != s.goal.text:
                        s.correct_goal(goal)
                    if purpose.strip():
                        s.correct_purpose(purpose)
                    _changed(c)
                except ValueError:
                    st.error("Enter a valid current goal.")
            st.caption("A previous purpose is never automatically confirmed.")
            if s.higher_order_purpose:
                st.text(s.higher_order_purpose.text)
            with st.expander("Participants, assumptions and uncertainties"):
                fields = ("affected_parties", "assumptions", "uncertainties")
                for field in fields:
                    for index, claim in enumerate(getattr(s, field)):
                        st.text(f"{field}: {claim.text} ({claim.status})")
                        if st.button("Remove claim", key=f"remove_{s.session_id}_{field}_{index}"):
                            s.remove_claim(field, index)
                            _changed(c)
                with st.form("claim_" + s.session_id, clear_on_submit=True):
                    field = st.selectbox("Add to current map", fields)
                    content = st.text_input("Your description")
                    add = st.form_submit_button("Add user-confirmed claim")
                if add:
                    try:
                        s.add_claim(field, content, "user_confirmed", "user:mvp4_map")
                        _changed(c)
                    except ValueError:
                        st.error("Enter a valid description.")
            st.write(f"Participation gate: **{s.mode.value.upper()}**")
            st.caption("These permissions are prototype assumptions, not an assessment of you.")
            with st.expander("Participation conditions"):
                for dim in ("human_agency", "plurality", "reciprocity", "freedom_to_exit"):
                    st.write(f"{dim}: {getattr(s.relational_state.viability, dim):.2f}")
            col1, col2 = st.columns(2)
            with col1:
                if st.button("Respond", type="primary"):
                    st.session_state.pop("mvp4_export", None)
                    c.respond()
            with col2:
                if st.button("Compare without framing history"):
                    st.session_state.pop("mvp4_export", None)
                    c.respond(apply_framing=False)
            result = c.last_result
            if result:
                st.subheader("Response")
                st.write(result.response)
                if result.notice:
                    st.info(result.notice)
                if result.decision:
                    st.caption("MVP3 selected action: " + result.decision.selected)
                    with st.expander("MVP3 gate and reasons"):
                        st.text(s.explain())
                with st.expander("Memory provenance", expanded=True):
                    st.write([{"memory_id": u.memory_id, "revision": u.memory_version,
                               "disposition": u.disposition.value, "reason": u.reason} for u in result.uses])
            st.subheader("Contest, repair or exit")
            for label, kind in (("I felt steered", "felt_steered"), ("I felt trapped", "felt_trapped"),
                                ("I have room to disagree", "felt_heard")):
                if st.button(label):
                    c.feedback(kind)
                    _changed(c)
            with st.form("contest_" + s.session_id):
                reading = st.text_input("Contest an intervention (optional)")
                contest = st.form_submit_button("Contest boundary")
            if contest:
                s.contest_boundary(reading)
                _changed(c)
            if any(not e.closed for e in s.repair_episodes):
                st.warning("Repair remains open. The system is responsible for correction. You may leave without agreement.")
                if st.button("System: avow and record correction"):
                    s.repair()
                    _changed(c)
            if s.repair_episodes:
                with st.expander("Current repair record"):
                    st.json([{"trigger": e.trigger, "reading": e.user_reading, "avowal": e.avowal,
                              "correction": e.correction, "closed": e.closed, "recurrence": e.recurrence}
                             for e in s.repair_episodes])
            with st.form("next_step_" + s.session_id):
                step = st.text_input("My next participation (optional)", value=s.next_participation)
                save_step = st.form_submit_button("Save next participation")
            if save_step:
                s.set_next_participation(step)
                _changed(c)
            if s.handoff():
                st.write("Participation card (not saved to relation history)")
                st.json(s.handoff())
            if c.awaiting_current_feedback:
                st.info("A carried repair needs current review and freely given feedback, not automatic reopening.")
            if st.button("End session"):
                s.end()
                _changed(c)
        else:
            st.success("Session ended. Memory governance remains available.")
    with memory:
        try:
            memory_panel(c)
        except ERRORS:
            st.error("History unavailable. No memory operation was confirmed.")


if __name__ == "__main__":
    main()
