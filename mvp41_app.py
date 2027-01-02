"""Standalone, localhost-only MVP4.1 synthetic dialogue experiment."""

import os
from pathlib import Path
from sqlite3 import IntegrityError

import streamlit as st

from implementation.memory_governance import MemoryGovernance
from implementation.mvp41_encrypted_store import EncryptedMemoryStore
from implementation.mvp41_dialogue import render_dialogue
from implementation.mvp41_session_lock import render_session_lock, start_unlocked_session
from implementation.mvp41_windows_auth import WindowsAuthenticationError, confirm_windows_owner
from implementation.mvp41_legacy_migration import (
    LEGACY_FILENAMES, compare_legacy_synthetic_store, delete_verified_legacy_store,
    migrate_legacy_synthetic_store,
)
from implementation.relational_continuity import RelationalContinuity
from implementation.relational_history import Relationship
from mvp4_app import ERRORS, memory_panel
from mvp41_memory_transfer import render_memory_transfer
from mvp41_synthetic_import import review_synthetic_import
from mvp41_workspace_backup import render_workspace_backup


SYNTHETIC_RELATIONSHIP_ID = "mvp41-local-synthetic"


def open_synthetic_store(passphrase: str, owner_sid: str) -> EncryptedMemoryStore:
    directory = Path.home() / ".relational-ai-mvp41-synthetic"
    directory.mkdir(mode=0o700, exist_ok=True)
    store = EncryptedMemoryStore(directory / "sealed-history.sqlite3", passphrase)
    store.bind_windows_owner(owner_sid)
    if store.get_relationship(SYNTHETIC_RELATIONSHIP_ID) is None:
        try:
            store.create_relationship(Relationship(relationship_id=SYNTHETIC_RELATIONSHIP_ID))
        except IntegrityError:
            # Another browser may have initialized the same workspace.
            if store.get_relationship(SYNTHETIC_RELATIONSHIP_ID) is None:
                raise
    return store


def main() -> None:
    st.title("MVP4.1 · Interactive Relational Continuity")
    if os.getenv("MVP41_LOCAL_SYNTHETIC") != "1" or st.get_option("server.address") != "127.0.0.1":
        st.error("Enable synthetic mode and bind the server to 127.0.0.1.")
        return
    st.caption("Synthetic data only. Memory and metadata are encrypted on this PC.")
    state = st.session_state
    if "mvp41_workspace" not in state:
        with st.form("mvp41_unlock_storage", clear_on_submit=True):
            st.caption("Unlock opens a Windows desktop credential prompt. "
                       "Use the Windows account running this app.")
            passphrase = st.text_input("Storage passphrase", type="password")
            unlock = st.form_submit_button("Unlock synthetic memory")
        if not unlock:
            return
        try:
            owner_sid = confirm_windows_owner()
            store = open_synthetic_store(passphrase, owner_sid)
        except WindowsAuthenticationError as exc:
            st.error(str(exc))
            return
        except ERRORS:
            st.error("Synthetic history storage could not be unlocked for this account.")
            return
        start_unlocked_session(store)
        st.rerun()

    render_session_lock()

    use_model = False
    if os.getenv("MVP41_ENABLE_LLM") == "1":
        use_model = st.checkbox("Send synthetic dialogue turns to the configured OpenAI model")
        st.metric("API call attempts", state.get("mvp41_api_attempts", 0))

    def count_api_attempt() -> None:
        state.mvp41_api_attempts = state.get("mvp41_api_attempts", 0) + 1

    store = state.mvp41_workspace
    legacy_files = [
        store.path.with_name(name) for name in LEGACY_FILENAMES
        if store.path.with_name(name).is_file()
    ]
    if legacy_files:
        with st.expander("Migrate a legacy synthetic SQLite workspace"):
            st.caption("Choose a synthetic-only source. Migration requires an empty sealed workspace "
                       "and keeps the source file.")
            with st.form("mvp41_legacy_migration", clear_on_submit=True):
                source = st.selectbox("Legacy SQLite file", legacy_files, format_func=lambda path: path.name)
                legacy_secret = st.text_input("Legacy passphrase (encrypted-history.sqlite3 only)", type="password")
                confirm = st.checkbox("I confirm this workspace contains synthetic data only")
                migrate = st.form_submit_button("Migrate legacy workspace")
            if migrate and confirm:
                try:
                    counts = migrate_legacy_synthetic_store(source, store, SYNTHETIC_RELATIONSHIP_ID, legacy_secret)
                except ERRORS:
                    st.error("Migration failed. Check the legacy passphrase, source format and destination.")
                else:
                    st.success(f"Migrated {counts['memory_records']} memory revisions and "
                               f"{counts['memory_tombstones']} deletion markers.")
            elif migrate:
                st.error("Confirm that the source contains synthetic data only.")
        with st.expander("Verify and delete a migrated legacy SQLite file"):
            st.caption("Close the legacy app first. Deletion removes the selected local database file.")
            source = st.selectbox("Legacy file to verify", legacy_files, format_func=lambda path: path.name)
            with st.form("mvp41_legacy_verify", clear_on_submit=True):
                verify_secret = st.text_input("Legacy passphrase for comparison (if encrypted)", type="password")
                verify = st.form_submit_button("Compare legacy and sealed workspaces")
            if verify:
                state.pop("mvp41_legacy_comparison", None)
                try:
                    state.mvp41_legacy_comparison = compare_legacy_synthetic_store(
                        source, store, SYNTHETIC_RELATIONSHIP_ID, verify_secret,
                    )
                except ERRORS:
                    st.error("Could not compare the workspaces. The legacy file was kept.")
            comparison = state.get("mvp41_legacy_comparison")
            if comparison is not None and comparison.source == source:
                st.table([{"Data": table, "Legacy": old, "Sealed": new, "Match": "Yes" if match else "No"}
                          for table, old, new, match in comparison.counts])
                if not comparison.matching:
                    st.warning("The workspaces differ. The legacy file was kept.")
                else:
                    st.success("Source and destination match.")
                    with st.form("mvp41_legacy_delete", clear_on_submit=True):
                        delete_secret = st.text_input("Legacy passphrase for deletion check (if encrypted)",
                                                      type="password")
                        approved = st.checkbox("I authorize permanent deletion of this legacy SQLite file")
                        delete = st.form_submit_button("Delete verified legacy file")
                    if delete:
                        try:
                            delete_verified_legacy_store(
                                source, store, SYNTHETIC_RELATIONSHIP_ID, delete_secret,
                                reviewed=comparison, approved=approved,
                            )
                        except ERRORS:
                            state.pop("mvp41_legacy_comparison", None)
                            st.error("Deletion was blocked. The legacy file was kept.")
                        else:
                            state.pop("mvp41_legacy_comparison", None)
                            state.mvp41_deleted_legacy_name = source.name
                            st.rerun()
    deleted_name = state.pop("mvp41_deleted_legacy_name", None)
    if deleted_name:
        st.success(f"Deleted legacy SQLite file: {deleted_name}")
    try:
        governance = MemoryGovernance(store, SYNTHETIC_RELATIONSHIP_ID)
        review_synthetic_import(governance)
        render_memory_transfer(store, governance)
        render_workspace_backup(store, SYNTHETIC_RELATIONSHIP_ID)
    except ERRORS:
        st.error("Synthetic history is unavailable.")
        return
    controller = state.get("mvp41_controller")
    if controller is not None and st.button("Start a new dialogue session"):
        controller.session.end()
        state.mvp41_previous = controller
        del state.mvp41_controller
        state.mvp41_turns = []
        state.pop("mvp4_export", None)
        st.rerun()

    for request, result in state.mvp41_turns:
        with st.chat_message("user"):
            st.text(request)
        with st.chat_message("assistant"):
            st.text(result.response)
            if result.notice:
                st.caption(result.notice)
            for use in result.uses:
                st.caption(f"{use.disposition.value} · {use.memory_id} · revision {use.memory_version}")

    if controller is not None:
        with st.sidebar:
            try:
                memory_panel(controller, allow_plaintext_export=False)
            except ERRORS:
                st.error("History is unavailable.")
        session = controller.session
        if st.button("End dialogue"):
            session.end()
        if not session.ended:
            if st.button("I felt steered"):
                controller.feedback("felt_steered")
            if any(not episode.closed for episode in session.repair_episodes):
                if st.button("Record a correction"):
                    session.repair()
            if st.button("I have room to disagree"):
                controller.feedback("felt_heard")

    project_id = None
    if controller is None:
        project_id = st.text_input("Dialogue project ID (optional)", max_chars=128).strip() or None
    elif controller.context.project_id is not None:
        st.caption(f"Dialogue project: {controller.context.project_id}")

    request = st.chat_input("Enter a synthetic turn", max_chars=1000,
                            disabled=controller is not None and controller.session.ended)
    if not request or not request.strip():
        return
    request = request.strip()
    try:
        if controller is None:
            previous = state.get("mvp41_previous")
            controller = RelationalContinuity(
                store, SYNTHETIC_RELATIONSHIP_ID, request, project_id=project_id,
                carry_unresolved=previous is not None and previous.unresolved,
            )
            state.mvp41_controller = controller
            state.pop("mvp41_previous", None)
        else:
            controller.session.correct_goal(request)
        result = controller.respond()
        if use_model:
            result = render_dialogue(
                request, result, state.mvp41_turns, on_api_attempt=count_api_attempt,
            )
    except ERRORS:
        st.error("The turn could not be processed.")
        return
    state.mvp41_turns = [*state.mvp41_turns[-49:], (request, result)]
    st.rerun()


if __name__ == "__main__":
    main()
