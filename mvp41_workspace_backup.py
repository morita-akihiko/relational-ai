"""Authenticated synthetic workspace backup and transactional restore."""

from contextlib import closing, contextmanager
import sqlite3

import streamlit as st

from implementation.memory_store import STORAGE_SCHEMA_VERSION
from implementation.mvp41_encrypted_store import EncryptedMemoryStore
from implementation.mvp41_legacy_migration import TABLES
from implementation.mvp41_transfer_encryption import decrypt_transfer, encrypt_transfer
from mvp4_app import ERRORS

BACKUP_PREFIX = b"MVP41-SYNTHETIC-WORKSPACE\x01"


def create_workspace_backup(store: EncryptedMemoryStore, passphrase: str) -> bytes:
    with store._transaction() as db:
        image = db.serialize()
    return encrypt_transfer(BACKUP_PREFIX + image, passphrase)


def unlock_workspace_backup(blob: bytes, passphrase: str) -> bytes:
    payload = decrypt_transfer(blob, passphrase)
    if not payload.startswith(BACKUP_PREFIX):
        raise ValueError("Not a synthetic workspace backup.")
    return payload[len(BACKUP_PREFIX):]


@contextmanager
def _read_backup(image: bytes, relationship_id: str):
    with closing(sqlite3.connect(":memory:")) as source:
        source.deserialize(image)
        source.row_factory = sqlite3.Row
        source.execute("PRAGMA trusted_schema=OFF")
        source.execute("PRAGMA query_only=ON")
        expected = {"relationships", *TABLES}
        tables = {row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if (source.execute("PRAGMA user_version").fetchone()[0] != STORAGE_SCHEMA_VERSION
                or tables not in (expected, expected | {"legacy_migration"})):
            raise ValueError("Unsupported backup schema.")
        relationships = source.execute("SELECT * FROM relationships").fetchall()
        if len(relationships) != 1 or relationships[0]["relationship_id"] != relationship_id:
            raise ValueError("Unexpected synthetic relationship.")
        if (source.execute("PRAGMA quick_check").fetchone()[0] != "ok"
                or source.execute("PRAGMA foreign_key_check").fetchone() is not None):
            raise ValueError("Invalid backup database.")
        yield source, relationships[0]


def inspect_workspace_backup(image: bytes, relationship_id: str) -> dict[str, int]:
    with _read_backup(image, relationship_id) as (source, _):
        return {table: source.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in TABLES}


def restore_workspace_backup(image: bytes, store: EncryptedMemoryStore, relationship_id: str) -> None:
    """Restore into an empty destination while preserving local withdrawal markers."""
    with _read_backup(image, relationship_id) as (source, relationship), store._transaction() as target:
        if any(target.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
               for table in ("memory_records", "relational_events", "memory_uses")):
            raise ValueError("Restore requires a destination without existing history.")
        blocked = {row["memory_id"] for row in target.execute(
            "SELECT memory_id FROM memory_tombstones WHERE relationship_id=?", (relationship_id,)
        )}
        # Preserve metadata of unaffected records without copying blocked versions or their event families.
        events = source.execute("SELECT * FROM relational_events").fetchall()
        excluded_events = {row["source_event_id"] for row in source.execute(
            "SELECT memory_id, source_event_id FROM memory_records"
        ) if row["memory_id"] in blocked}
        while True:
            descendants = {row["event_id"] for row in events if row["related_event_id"] in excluded_events}
            if descendants <= excluded_events:
                break
            excluded_events.update(descendants)
        target.execute("PRAGMA defer_foreign_keys=ON")
        target.execute(
            "UPDATE relationships SET created_at=?, constitution_version=?, schema_version=? "
            "WHERE relationship_id=?",
            (relationship["created_at"], relationship["constitution_version"],
             relationship["schema_version"], relationship_id),
        )
        for table in TABLES:
            columns = [row["name"] for row in target.execute(f"PRAGMA table_info({table})")]
            projection = ", ".join(columns)
            placeholders = ", ".join("?" for _ in columns)
            for row in source.execute(f"SELECT {projection} FROM {table}"):
                if ((table == "relational_events" and row["event_id"] in excluded_events)
                        or (table in {"memory_records", "memory_uses"} and row["memory_id"] in blocked)
                        or (table == "memory_tombstones" and row["memory_id"] in blocked)):
                    continue
                if table == "memory_records":
                    store._record(row)
                target.execute(f"INSERT INTO {table} ({projection}) VALUES ({placeholders})", tuple(row))


def render_workspace_backup(store: EncryptedMemoryStore, relationship_id: str) -> None:
    state = st.session_state
    with st.expander("Back up and restore synthetic workspace"):
        with st.form("mvp41_prepare_backup", clear_on_submit=True):
            password = st.text_input("Backup passphrase", type="password")
            prepare = st.form_submit_button("Prepare encrypted workspace backup")
        if prepare:
            state.pop("mvp41_workspace_backup", None)
            try:
                state.mvp41_workspace_backup = create_workspace_backup(store, password)
            except ERRORS:
                st.error("Could not prepare the backup. Check the passphrase and backup size.")
        backup = state.get("mvp41_workspace_backup")
        if backup is not None:
            st.download_button("Download encrypted workspace backup", backup, "synthetic-workspace.mvp41backup",
                               mime="application/octet-stream")

        upload = st.file_uploader("Encrypted workspace backup", type=["mvp41backup"], key="mvp41_backup_upload")
        if upload is None:
            state.pop("mvp41_restore_preview", None)
            return
        blob = upload.getvalue()
        preview = state.get("mvp41_restore_preview")
        if preview is not None and preview[0] != blob:
            state.pop("mvp41_restore_preview", None)
        with st.form("mvp41_decrypt_backup", clear_on_submit=True):
            password = st.text_input("Backup passphrase for restore", type="password")
            inspect = st.form_submit_button("Inspect workspace backup")
        if inspect:
            state.pop("mvp41_restore_preview", None)
            try:
                image = unlock_workspace_backup(blob, password)
                counts = inspect_workspace_backup(image, relationship_id)
            except ERRORS:
                st.error("Could not authenticate or validate the backup.")
            else:
                state.mvp41_restore_preview = (blob, image, counts)
        preview = state.get("mvp41_restore_preview")
        if preview is not None:
            _, image, counts = preview
            st.table([{"Data": table, "Records": count} for table, count in counts.items()])
            st.caption("Restore requires a workspace without existing history. Apply the latest "
                       "transferred withdrawals to this workspace before restoring an older backup.")
            reviewed_withdrawals = st.checkbox("I checked for later withdrawals and applied any available updates")
            if st.button("Restore reviewed backup", disabled=not reviewed_withdrawals) and reviewed_withdrawals:
                try:
                    restore_workspace_backup(image, store, relationship_id)
                except ERRORS:
                    st.error("Restore failed. The destination was kept.")
                else:
                    state.pop("mvp41_restore_preview", None)
                    st.success("Workspace restored.")
