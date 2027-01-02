"""Authenticated synthetic workspace backup and transactional restore."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
import json
import sqlite3

import streamlit as st

from implementation.memory_store import STORAGE_SCHEMA_VERSION
from implementation.mvp41_encrypted_store import EncryptedMemoryStore
from implementation.mvp41_legacy_migration import TABLES
from implementation.mvp41_transfer_encryption import decrypt_transfer, encrypt_transfer
from implementation.relational_history import require_id, utc_now
from mvp4_app import ERRORS

BACKUP_PREFIX = b"MVP41-SYNTHETIC-WORKSPACE\x01"


WITHDRAWALS_PREFIX = b"MVP41-SYNTHETIC-WITHDRAWALS\x02"
VERSION_TABLE = "withdrawal_versions"


@dataclass(frozen=True)
class WithdrawalCheckpoint:
    relationship_id: str
    workspace_created_at: str
    memory_ids: frozenset[str]
    version: int
    issued_at: datetime

    def payload(self) -> bytes:
        return json.dumps({
            "relationship_id": self.relationship_id,
            "workspace_created_at": self.workspace_created_at,
            "withdrawn_ids": sorted(self.memory_ids),
            "version": self.version,
            "issued_at": self.issued_at.isoformat(),
        }, sort_keys=True).encode("utf-8")

    def fingerprint(self) -> str:
        return sha256(self.payload()).hexdigest()


def _recorded_version(db, lineage):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                  (VERSION_TABLE,)).fetchone() is None:
        return None
    return db.execute(
        "SELECT version, fingerprint FROM withdrawal_versions "
        "WHERE relationship_id=? AND workspace_created_at=?", lineage,
    ).fetchone()


def _save_version(db, checkpoint):
    db.execute(
        "CREATE TABLE IF NOT EXISTS withdrawal_versions ("
        "relationship_id TEXT NOT NULL, workspace_created_at TEXT NOT NULL, version INTEGER NOT NULL, "
        "fingerprint TEXT NOT NULL, PRIMARY KEY (relationship_id, workspace_created_at))"
    )
    db.execute("INSERT OR REPLACE INTO withdrawal_versions VALUES (?, ?, ?, ?)",
               (checkpoint.relationship_id, checkpoint.workspace_created_at,
                checkpoint.version, checkpoint.fingerprint()))


def _withdrawal_ids(db: sqlite3.Connection, relationship_id: str) -> frozenset[str]:
    return frozenset(row[0] for row in db.execute(
        "SELECT memory_id FROM memory_tombstones WHERE relationship_id=? "
        "UNION SELECT memory_id FROM memory_records WHERE relationship_id=? AND status='revoked'",
        (relationship_id, relationship_id),
    ))


def create_withdrawal_checkpoint(store: EncryptedMemoryStore, relationship_id: str,
                                 passphrase: str) -> bytes:
    with store._transaction() as db:
        row = db.execute("SELECT created_at FROM relationships WHERE relationship_id=?",
                         (relationship_id,)).fetchone()
        if row is None:
            raise ValueError("Unknown workspace.")
        recorded = _recorded_version(db, (relationship_id, row["created_at"]))
        checkpoint = WithdrawalCheckpoint(
            relationship_id, row["created_at"], _withdrawal_ids(db, relationship_id),
            (recorded["version"] if recorded is not None else 0) + 1, utc_now(),
        )
        encrypted = encrypt_transfer(WITHDRAWALS_PREFIX + checkpoint.payload(), passphrase)
        _save_version(db, checkpoint)
    return encrypted


def unlock_withdrawal_checkpoint(blob: bytes, passphrase: str) -> WithdrawalCheckpoint:
    payload = decrypt_transfer(blob, passphrase)
    if not payload.startswith(WITHDRAWALS_PREFIX):
        raise ValueError("Not a withdrawal checkpoint.")
    try:
        data = json.loads(payload[len(WITHDRAWALS_PREFIX):])
    except (ValueError, RecursionError) as exc:
        raise ValueError("Invalid withdrawal checkpoint.") from exc
    if not isinstance(data, dict) or not isinstance(data.get("workspace_created_at"), str):
        raise ValueError("Invalid withdrawal checkpoint.")
    relationship_id, ids = data.get("relationship_id"), data.get("withdrawn_ids")
    require_id(relationship_id)
    if not isinstance(ids, list):
        raise ValueError("Invalid withdrawal IDs.")
    for memory_id in ids:
        require_id(memory_id)
    version, issued = data.get("version"), data.get("issued_at")
    if type(version) is not int or not 1 <= version < 2**63 or not isinstance(issued, str):
        raise ValueError("Invalid withdrawal version or issue time.")
    timestamp = datetime.fromisoformat(issued)
    if timestamp.utcoffset() != timedelta(0):
        raise ValueError("Withdrawal issue time must be in UTC.")
    return WithdrawalCheckpoint(relationship_id, data["workspace_created_at"], frozenset(ids), version, timestamp)


def _check_checkpoint(source, relationship, checkpoint):
    if (checkpoint is None or checkpoint.relationship_id != relationship["relationship_id"]
            or checkpoint.workspace_created_at != relationship["created_at"]
            or not _withdrawal_ids(source, relationship["relationship_id"]) <= checkpoint.memory_ids):
        raise ValueError("A matching withdrawal checkpoint is required.")



def _compare_version(db, checkpoint):
    lineage = (checkpoint.relationship_id, checkpoint.workspace_created_at)
    recorded = _recorded_version(db, lineage)
    if recorded is not None and (
        checkpoint.version < recorded["version"]
        or (checkpoint.version == recorded["version"] and checkpoint.fingerprint() != recorded["fingerprint"])
    ):
        raise ValueError("Older or conflicting withdrawal version.")
    return recorded

def apply_backup_withdrawals(image: bytes, store: EncryptedMemoryStore, relationship_id: str,
                             checkpoint: WithdrawalCheckpoint) -> None:
    with _read_backup(image, relationship_id) as (source, relationship), store._transaction() as target:
        _check_checkpoint(source, relationship, checkpoint)
        _compare_version(source, checkpoint)
        _compare_version(target, checkpoint)
        if any(target.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
               for table in ("memory_records", "relational_events", "memory_uses")):
            raise ValueError("Restore requires a destination without existing history.")
        target.executemany("INSERT OR IGNORE INTO memory_tombstones VALUES (?, ?)",
                           [(relationship_id, memory_id) for memory_id in sorted(checkpoint.memory_ids)])
        _save_version(target, checkpoint)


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
                or tables - {"legacy_migration", VERSION_TABLE} != expected):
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


def restore_workspace_backup(image: bytes, store: EncryptedMemoryStore, relationship_id: str,
                             *, checkpoint: WithdrawalCheckpoint | None = None) -> None:
    """Restore into an empty destination while preserving local withdrawal markers."""
    with _read_backup(image, relationship_id) as (source, relationship), store._transaction() as target:
        _check_checkpoint(source, relationship, checkpoint)
        _compare_version(source, checkpoint)
        recorded = _compare_version(target, checkpoint)
        if recorded is None or recorded["version"] != checkpoint.version:
            raise ValueError("Apply the withdrawal checkpoint before restoring.")
        if any(target.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
               for table in ("memory_records", "relational_events", "memory_uses")):
            raise ValueError("Restore requires a destination without existing history.")
        blocked = {row["memory_id"] for row in target.execute(
            "SELECT memory_id FROM memory_tombstones WHERE relationship_id=?", (relationship_id,)
        )}
        if not checkpoint.memory_ids <= blocked:
            raise ValueError("Apply the withdrawal checkpoint before restoring.")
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

        with st.form("mvp41_prepare_withdrawals", clear_on_submit=True):
            secret = st.text_input("Withdrawal file passphrase", type="password")
            prepare_withdrawals = st.form_submit_button("Prepare encrypted withdrawal file")
        if prepare_withdrawals:
            state.pop("mvp41_withdrawal_download", None)
            try:
                state.mvp41_withdrawal_download = create_withdrawal_checkpoint(store, relationship_id, secret)
            except ERRORS:
                st.error("Could not prepare the withdrawal file.")
        if "mvp41_withdrawal_download" in state:
            st.download_button("Download encrypted withdrawal file", state.mvp41_withdrawal_download,
                               "synthetic-withdrawals.mvp41withdrawals", mime="application/octet-stream")

        upload = st.file_uploader("Encrypted workspace backup", type=["mvp41backup"], key="mvp41_backup_upload")
        if upload is None:
            state.pop("mvp41_restore_preview", None)
            state.pop("mvp41_applied_checkpoint", None)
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
            state.pop("mvp41_applied_checkpoint", None)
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
            st.caption("Latest version cannot be verified across offline devices. "
                       "Select the newest withdrawal file from the source, even if it has zero IDs.")
            withdrawal_file = st.file_uploader("Encrypted withdrawal file", type=["mvp41withdrawals"],
                                               key="mvp41_withdrawal_upload")
            withdrawal_blob = withdrawal_file.getvalue() if withdrawal_file is not None else None
            applied = state.get("mvp41_applied_checkpoint")
            if applied is not None and (applied[0], applied[1]) != (blob, withdrawal_blob):
                state.pop("mvp41_applied_checkpoint", None)
            if withdrawal_blob is not None:
                with st.form("mvp41_apply_checkpoint", clear_on_submit=True):
                    secret = st.text_input("Withdrawal passphrase for restore", type="password")
                    apply = st.form_submit_button("Verify and apply withdrawal file")
                if apply:
                    state.pop("mvp41_applied_checkpoint", None)
                    try:
                        checkpoint = unlock_withdrawal_checkpoint(withdrawal_blob, secret)
                        apply_backup_withdrawals(image, store, relationship_id, checkpoint)
                    except ERRORS:
                        st.error("Could not apply this withdrawal file. It may be invalid, older than the recorded version, or conflicting.")
                    else:
                        state.mvp41_applied_checkpoint = (blob, withdrawal_blob, checkpoint)
            applied = state.get("mvp41_applied_checkpoint")
            if applied is not None:
                checkpoint = applied[2]
                st.success(f"Applied withdrawal version {checkpoint.version}, issued "
                           f"{checkpoint.issued_at.isoformat()} · {len(checkpoint.memory_ids)} IDs.")
            if st.button("Restore reviewed backup", disabled=applied is None) and applied is not None:
                try:
                    restore_workspace_backup(image, store, relationship_id, checkpoint=applied[2])
                except ERRORS:
                    st.error("Restore failed. The destination was kept.")
                else:
                    state.pop("mvp41_restore_preview", None)
                    state.pop("mvp41_applied_checkpoint", None)
                    st.success("Workspace restored.")
