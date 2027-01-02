"""Authenticated synthetic workspace backup and transactional restore."""

from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from io import BytesIO
import json
import sqlite3
from uuid import UUID, uuid4
from zipfile import ZIP_STORED, BadZipFile, ZipFile

import streamlit as st

from implementation.memory_store import STORAGE_SCHEMA_VERSION
from implementation.mvp41_encrypted_store import EncryptedMemoryStore
from implementation.mvp41_legacy_migration import TABLES
from implementation.mvp41_transfer_encryption import (
    HEADER_BYTES, MAX_PAYLOAD_BYTES, TAG_BYTES, decrypt_transfer, encrypt_transfer,
)
from implementation.mvp41_zip_history import (
    ZIP_HISTORY_TABLE, read_zip_history, record_zip_update, restore_zip_history,
)
from implementation.relational_history import require_id, utc_now
from mvp4_app import ERRORS

LEGACY_BACKUP_PREFIX = b"MVP41-SYNTHETIC-WORKSPACE\x01"
DATED_BACKUP_PREFIX = b"MVP41-SYNTHETIC-WORKSPACE\x02"
BACKUP_PREFIX = b"MVP41-SYNTHETIC-WORKSPACE\x03"
BACKUP_FILENAME = "synthetic-workspace.mvp41backup"
WITHDRAWALS_FILENAME = "synthetic-withdrawals.mvp41withdrawals"


WITHDRAWALS_PREFIX = b"MVP41-SYNTHETIC-WITHDRAWALS\x03"
VERSION_TABLE = "withdrawal_versions"
BACKUP_VERSION_TABLE = "backup_version"


@dataclass(frozen=True)
class WorkspaceBackup:
    image: bytes
    version: int | None
    created_at: datetime | None
    backup_id: str | None


@dataclass(frozen=True)
class WithdrawalCheckpoint:
    relationship_id: str
    workspace_created_at: str
    memory_ids: frozenset[str]
    version: int
    issued_at: datetime
    backup_id: str

    def payload(self) -> bytes:
        return json.dumps({
            "relationship_id": self.relationship_id,
            "workspace_created_at": self.workspace_created_at,
            "withdrawn_ids": sorted(self.memory_ids),
            "version": self.version,
            "issued_at": self.issued_at.isoformat(),
            "backup_id": self.backup_id,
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
                                 passphrase: str, *, backup: WorkspaceBackup,
                                 initial: WithdrawalCheckpoint | None = None) -> bytes:
    if backup.backup_id is None or backup.created_at is None:
        raise ValueError("Create a backup with an ID before issuing withdrawals.")
    with store._transaction() as db:
        return _issue_withdrawal_checkpoint(db, relationship_id, passphrase, backup, initial=initial)


def _next_withdrawal_checkpoint(db, relationship_id, backup, *, initial=None):
    with _read_backup(backup, relationship_id) as (source, relationship):
        row = db.execute("SELECT created_at FROM relationships WHERE relationship_id=?",
                         (relationship_id,)).fetchone()
        if row is None or row["created_at"] != relationship["created_at"]:
            raise ValueError("The backup belongs to a different workspace.")
        recorded = _recorded_version(db, (relationship_id, row["created_at"]))
        previous_version = recorded["version"] if recorded is not None else 0
        if initial is not None:
            _check_checkpoint(source, relationship, initial, backup)
            previous_version = max(previous_version, initial.version)
        checkpoint = WithdrawalCheckpoint(
            relationship_id, row["created_at"], _withdrawal_ids(db, relationship_id),
            previous_version + 1, utc_now(), backup.backup_id,
        )
        _check_checkpoint(source, relationship, checkpoint, backup)
        if initial is not None:
            _check_bundle_update(initial, checkpoint)
        _compare_version(source, checkpoint)
        return checkpoint


def _issue_withdrawal_checkpoint(db, relationship_id, passphrase, backup, *, initial=None):
    checkpoint = _next_withdrawal_checkpoint(db, relationship_id, backup, initial=initial)
    return _seal_withdrawal_checkpoint(db, checkpoint, passphrase)


def _seal_withdrawal_checkpoint(db, checkpoint, passphrase):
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
    backup_id = _parse_backup_id(data.get("backup_id"))
    return WithdrawalCheckpoint(relationship_id, data["workspace_created_at"], frozenset(ids),
                                version, timestamp, backup_id)


def _parse_backup_id(value):
    if not isinstance(value, str) or len(value) != 32 or UUID(hex=value).hex != value:
        raise ValueError("Invalid backup ID.")
    return value


def _backup_metadata(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                  (BACKUP_VERSION_TABLE,)).fetchone() is None:
        return None
    row = db.execute("SELECT version, created_at FROM backup_version WHERE id=1").fetchone()
    if row is None or type(row["version"]) is not int or row["version"] < 1:
        raise ValueError("Invalid backup version.")
    created_at = datetime.fromisoformat(row["created_at"])
    if created_at.utcoffset() != timedelta(0):
        raise ValueError("Backup creation time must be in UTC.")
    return row["version"], created_at


def _save_backup_metadata(db, version, created_at):
    db.execute(
        "CREATE TABLE IF NOT EXISTS backup_version (id INTEGER PRIMARY KEY CHECK(id=1), "
        "version INTEGER NOT NULL, created_at TEXT NOT NULL)"
    )
    db.execute("INSERT OR REPLACE INTO backup_version VALUES (1, ?, ?)",
               (version, created_at.isoformat()))


def _checkpoint_matches_workspace(relationship, checkpoint):
    return (checkpoint is not None and checkpoint.relationship_id == relationship["relationship_id"]
            and checkpoint.workspace_created_at == relationship["created_at"])


def _check_checkpoint(source, relationship, checkpoint, backup):
    if not _checkpoint_matches_workspace(relationship, checkpoint):
        raise ValueError("The withdrawal file belongs to a different workspace.")
    if backup.created_at is None:
        raise ValueError("The backup creation time is unknown.")
    if backup.backup_id is None or checkpoint.backup_id != backup.backup_id:
        raise ValueError("The withdrawal file targets a different backup ID.")
    if checkpoint.issued_at < backup.created_at:
        raise ValueError("The withdrawal file predates the backup.")
    if not _withdrawal_ids(source, relationship["relationship_id"]) <= checkpoint.memory_ids:
        raise ValueError("The withdrawal file omits IDs recorded in the backup.")



def _compare_version(db, checkpoint):
    lineage = (checkpoint.relationship_id, checkpoint.workspace_created_at)
    recorded = _recorded_version(db, lineage)
    if recorded is not None and (
        checkpoint.version < recorded["version"]
        or (checkpoint.version == recorded["version"] and checkpoint.fingerprint() != recorded["fingerprint"])
    ):
        raise ValueError("Older or conflicting withdrawal version.")
    return recorded

def apply_backup_withdrawals(image: WorkspaceBackup, store: EncryptedMemoryStore, relationship_id: str,
                             checkpoint: WithdrawalCheckpoint) -> None:
    with _read_backup(image, relationship_id) as (source, relationship), store._transaction() as target:
        _check_checkpoint(source, relationship, checkpoint, image)
        _compare_version(source, checkpoint)
        _compare_version(target, checkpoint)
        if any(target.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
               for table in ("memory_records", "relational_events", "memory_uses")):
            raise ValueError("Restore requires a destination without existing history.")
        target.executemany("INSERT OR IGNORE INTO memory_tombstones VALUES (?, ?)",
                           [(relationship_id, memory_id) for memory_id in sorted(checkpoint.memory_ids)])
        _save_version(target, checkpoint)


def _prepare_workspace_backup(db, passphrase: str) -> tuple[bytes, WorkspaceBackup]:
    previous = _backup_metadata(db)
    version = (previous[0] if previous is not None else 0) + 1
    backup = WorkspaceBackup(db.serialize(), version, utc_now(), uuid4().hex)
    header = json.dumps({"version": version, "created_at": backup.created_at.isoformat(),
                         "backup_id": backup.backup_id}).encode("utf-8")
    encrypted = encrypt_transfer(
        BACKUP_PREFIX + len(header).to_bytes(4, "big") + header + backup.image, passphrase,
    )
    _save_backup_metadata(db, version, backup.created_at)
    return encrypted, backup


def create_workspace_backup(store: EncryptedMemoryStore, passphrase: str) -> bytes:
    with store._transaction() as db:
        encrypted, _ = _prepare_workspace_backup(db, passphrase)
    return encrypted


def _pack_workspace_bundle(backup: bytes, withdrawals: bytes) -> bytes:
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr(BACKUP_FILENAME, backup)
        archive.writestr(WITHDRAWALS_FILENAME, withdrawals)
    return output.getvalue()


def create_workspace_backup_bundle(store: EncryptedMemoryStore, relationship_id: str,
                                   backup_passphrase: str, withdrawal_passphrase: str) -> bytes:
    """Package two independently encrypted files from the same transaction."""
    with store._transaction() as db:
        encrypted_backup, backup = _prepare_workspace_backup(db, backup_passphrase)
        withdrawals = _issue_withdrawal_checkpoint(db, relationship_id, withdrawal_passphrase, backup)
        bundle = _pack_workspace_bundle(encrypted_backup, withdrawals)
    return bundle


def _read_workspace_bundle_members(blob: bytes) -> tuple[bytes, bytes]:
    member_limit = HEADER_BYTES + MAX_PAYLOAD_BYTES + TAG_BYTES
    if len(blob) > 2 * member_limit + 4096:
        raise ValueError("Backup ZIP exceeds the size limit.")
    try:
        with ZipFile(BytesIO(blob)) as archive:
            members = archive.infolist()
            if (len(members) != 2 or {entry.filename for entry in members}
                    != {BACKUP_FILENAME, WITHDRAWALS_FILENAME}):
                raise ValueError("Backup ZIP must contain exactly the backup and withdrawal files.")
            if any(entry.compress_type != ZIP_STORED or entry.flag_bits & 1
                   or entry.file_size > member_limit or entry.compress_size != entry.file_size
                   for entry in members):
                raise ValueError("Invalid backup ZIP member.")
            return archive.read(BACKUP_FILENAME), archive.read(WITHDRAWALS_FILENAME)
    except (BadZipFile, EOFError, RuntimeError) as exc:
        raise ValueError("Invalid backup ZIP.") from exc
def _unlock_workspace_bundle_members(members, backup_passphrase, withdrawal_passphrase, relationship_id):
    backup = unlock_workspace_backup(members[0], backup_passphrase)
    checkpoint = unlock_withdrawal_checkpoint(members[1], withdrawal_passphrase)
    with _read_backup(backup, relationship_id) as (source, relationship):
        _check_checkpoint(source, relationship, checkpoint, backup)
        _compare_version(source, checkpoint)
    return backup, checkpoint



def unlock_workspace_bundle(blob: bytes, backup_passphrase: str, withdrawal_passphrase: str,
                            relationship_id: str) -> tuple[WorkspaceBackup, WithdrawalCheckpoint]:
    return _unlock_workspace_bundle_members(
        _read_workspace_bundle_members(blob), backup_passphrase, withdrawal_passphrase, relationship_id,
    )


@dataclass(frozen=True)
class BundleUpdatePreview:
    backup_id: str
    current_version: int
    next_version: int
    added_ids: frozenset[str]


def _bundle_update_preview(current, later) -> BundleUpdatePreview:
    return BundleUpdatePreview(current.backup_id, current.version, later.version,
                               later.memory_ids - current.memory_ids)


def _check_reviewed_update(current, later, reviewed) -> None:
    actual = _bundle_update_preview(current, later)
    if not actual.added_ids:
        raise ValueError("No new withdrawal or deletion IDs. The ZIP and withdrawal version were kept.")
    if reviewed != actual:
        raise ValueError("Preview and approve the current changes before preparing the ZIP.")


def _validated_replacement(backup, current, replacement, passphrase, relationship_id):
    later = unlock_withdrawal_checkpoint(replacement, passphrase)
    with _read_backup(backup, relationship_id) as (source, relationship):
        _check_checkpoint(source, relationship, later, backup)
        _compare_version(source, later)
        _check_bundle_update(current, later)
    return later


def preview_workspace_bundle_update(blob: bytes, store: EncryptedMemoryStore, relationship_id: str, *,
                                    backup_passphrase: str, bundled_passphrase: str,
                                    replacement: bytes | None = None,
                                    later_passphrase: str = "") -> BundleUpdatePreview:
    backup, current = unlock_workspace_bundle(blob, backup_passphrase, bundled_passphrase, relationship_id)
    if replacement is None:
        with store._transaction() as db:
            later = _next_withdrawal_checkpoint(db, relationship_id, backup, initial=current)
    else:
        later = _validated_replacement(backup, current, replacement, later_passphrase, relationship_id)
    return _bundle_update_preview(current, later)


def update_workspace_bundle(blob: bytes, later_blob: bytes, relationship_id: str, *,
                            backup_passphrase: str, bundled_passphrase: str, later_passphrase: str,
                            store: EncryptedMemoryStore,
                            reviewed: BundleUpdatePreview | None = None) -> bytes:
    members = _read_workspace_bundle_members(blob)
    backup, current = _unlock_workspace_bundle_members(
        members, backup_passphrase, bundled_passphrase, relationship_id,
    )
    later = _validated_replacement(backup, current, later_blob, later_passphrase, relationship_id)
    _check_reviewed_update(current, later, reviewed)
    with store._transaction() as db:
        updated = _pack_workspace_bundle(members[0], later_blob)
        record_zip_update(db, reviewed.backup_id, reviewed.current_version, reviewed.next_version, reviewed.added_ids)
    return updated


def refresh_workspace_bundle(blob: bytes, store: EncryptedMemoryStore, relationship_id: str, *,
                             backup_passphrase: str, bundled_passphrase: str,
                             reviewed: BundleUpdatePreview) -> bytes:
    """Issue a reviewed checkpoint and preserve the selected ZIP's encrypted backup."""
    members = _read_workspace_bundle_members(blob)
    backup, current = _unlock_workspace_bundle_members(
        members, backup_passphrase, bundled_passphrase, relationship_id,
    )
    with store._transaction() as db:
        later = _next_withdrawal_checkpoint(db, relationship_id, backup, initial=current)
        _check_reviewed_update(current, later, reviewed)
        sealed = _seal_withdrawal_checkpoint(db, later, bundled_passphrase)
        refreshed = _pack_workspace_bundle(members[0], sealed)
        record_zip_update(db, reviewed.backup_id, reviewed.current_version, reviewed.next_version, reviewed.added_ids)
    return refreshed


def _check_bundle_update(initial: WithdrawalCheckpoint, later: WithdrawalCheckpoint) -> None:
    if (later.version <= initial.version or later.issued_at < initial.issued_at
            or not initial.memory_ids <= later.memory_ids):
        raise ValueError("Use a later withdrawal version that includes the bundled withdrawals.")


def unlock_workspace_backup(blob: bytes, passphrase: str) -> WorkspaceBackup:
    payload = decrypt_transfer(blob, passphrase)
    if payload.startswith(LEGACY_BACKUP_PREFIX):
        return WorkspaceBackup(payload[len(LEGACY_BACKUP_PREFIX):], None, None, None)
    has_backup_id = payload.startswith(BACKUP_PREFIX)
    if not has_backup_id and not payload.startswith(DATED_BACKUP_PREFIX):
        raise ValueError("Not a synthetic workspace backup.")
    prefix = BACKUP_PREFIX if has_backup_id else DATED_BACKUP_PREFIX
    body = payload[len(prefix):]
    size = int.from_bytes(body[:4], "big")
    if not 1 <= size <= 1024 or len(body) <= 4 + size:
        raise ValueError("Invalid backup header.")
    try:
        header = json.loads(body[4:4 + size])
    except (ValueError, RecursionError) as exc:
        raise ValueError("Invalid backup header.") from exc
    if not isinstance(header, dict):
        raise ValueError("Invalid backup header.")
    version, timestamp = header.get("version"), header.get("created_at")
    if type(version) is not int or not 1 <= version < 2**63 or not isinstance(timestamp, str):
        raise ValueError("Invalid backup version or creation time.")
    created_at = datetime.fromisoformat(timestamp)
    if created_at.utcoffset() != timedelta(0):
        raise ValueError("Backup creation time must be in UTC.")
    backup_id = _parse_backup_id(header.get("backup_id")) if has_backup_id else None
    return WorkspaceBackup(body[4 + size:], version, created_at, backup_id)


@contextmanager
def _read_backup(image: WorkspaceBackup, relationship_id: str):
    with closing(sqlite3.connect(":memory:")) as source:
        source.deserialize(image.image)
        source.row_factory = sqlite3.Row
        source.execute("PRAGMA trusted_schema=OFF")
        source.execute("PRAGMA query_only=ON")
        expected = {"relationships", *TABLES}
        tables = {row[0] for row in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if (source.execute("PRAGMA user_version").fetchone()[0] != STORAGE_SCHEMA_VERSION
                or tables - {"legacy_migration", VERSION_TABLE, BACKUP_VERSION_TABLE, ZIP_HISTORY_TABLE, "windows_owner"} != expected):
            raise ValueError("Unsupported backup schema.")
        relationships = source.execute("SELECT * FROM relationships").fetchall()
        if len(relationships) != 1 or relationships[0]["relationship_id"] != relationship_id:
            raise ValueError("Unexpected synthetic relationship.")
        if (source.execute("PRAGMA quick_check").fetchone()[0] != "ok"
                or source.execute("PRAGMA foreign_key_check").fetchone() is not None):
            raise ValueError("Invalid backup database.")
        yield source, relationships[0]


def inspect_workspace_backup(image: WorkspaceBackup, relationship_id: str) -> dict[str, int]:
    with _read_backup(image, relationship_id) as (source, _):
        return {table: source.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in TABLES}


def restore_workspace_backup(image: WorkspaceBackup, store: EncryptedMemoryStore, relationship_id: str,
                             *, checkpoint: WithdrawalCheckpoint | None = None) -> None:
    """Restore into an empty destination while preserving local withdrawal markers."""
    with _read_backup(image, relationship_id) as (source, relationship), store._transaction() as target:
        _check_checkpoint(source, relationship, checkpoint, image)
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
        version, created_at = image.version, image.created_at
        local_metadata = _backup_metadata(target)
        if local_metadata is None or local_metadata[0] < version:
            _save_backup_metadata(target, version, created_at)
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
        restore_zip_history(source, target)


def _is_workspace_zip(upload) -> bool:
    return getattr(upload, "name", "").lower().endswith(".zip") or upload.getvalue().startswith(b"PK")


def _render_workspace_bundle_update(store: EncryptedMemoryStore, relationship_id: str) -> None:
    state = st.session_state
    with st.expander("Update the withdrawal file inside a backup ZIP"):
        method = st.radio("Withdrawal update source", ("Current workspace", "Existing withdrawal file"))
        from_workspace = method == "Current workspace"
        original = st.file_uploader("ZIP to update", type=["zip"], key="mvp41_bundle_update_original")
        replacement = None
        if not from_workspace:
            replacement = st.file_uploader("Newer withdrawal file", type=["mvp41withdrawals"],
                                           key="mvp41_bundle_update_replacement")
        original_blob = original.getvalue() if original is not None else None
        replacement_blob = replacement.getvalue() if replacement is not None else None
        inputs = (method, original_blob, replacement_blob)
        for key in ("mvp41_bundle_update_preview", "mvp41_updated_bundle"):
            previous = state.get(key)
            if previous is not None and previous[0] != inputs:
                state.pop(key, None)
        pending = state.get("mvp41_bundle_update_preview")
        if pending is not None:
            review = pending[1]
            st.text(f"Backup ID: {review.backup_id}")
            shown_version = review.next_version if review.added_ids else review.current_version
            st.text(f"Withdrawal version: {review.current_version} → {shown_version}")
            if review.added_ids:
                st.caption("Withdrawal or deletion IDs to add")
                st.code("\n".join(sorted(review.added_ids)))
            else:
                st.info("No new withdrawals or deletions. The ZIP and version will stay unchanged.")
        with st.form("mvp41_update_bundle", clear_on_submit=True):
            backup_secret = st.text_input("Backup passphrase for ZIP update", type="password")
            current_secret = st.text_input("Current bundled withdrawal passphrase", type="password")
            later_secret = ""
            if from_workspace:
                st.caption("The refreshed ZIP uses the same two passphrases.")
            else:
                later_secret = st.text_input("Newer withdrawal file passphrase", type="password")
            preview = st.form_submit_button("Preview ZIP update")
            approve = False
            if pending is not None and pending[1].added_ids:
                st.caption("Re-enter the passphrases and approve the displayed changes to prepare the ZIP.")
                approve = st.form_submit_button("Approve and prepare updated ZIP")
        if preview or approve:
            state.pop("mvp41_updated_bundle", None)
            state.pop("mvp41_bundle_update_preview", None)
            try:
                if original_blob is None:
                    raise ValueError("Select the ZIP to update.")
                if not from_workspace and replacement_blob is None:
                    raise ValueError("Select the newer withdrawal file.")
                if preview:
                    review = preview_workspace_bundle_update(
                        original_blob, store, relationship_id, backup_passphrase=backup_secret,
                        bundled_passphrase=current_secret, replacement=replacement_blob,
                        later_passphrase=later_secret,
                    )
                    state.mvp41_bundle_update_preview = (inputs, review)
                    st.rerun()
                elif from_workspace:
                    updated = refresh_workspace_bundle(
                        original_blob, store, relationship_id, backup_passphrase=backup_secret,
                        bundled_passphrase=current_secret, reviewed=pending[1],
                    )
                else:
                    updated = update_workspace_bundle(
                        original_blob, replacement_blob, relationship_id, backup_passphrase=backup_secret,
                        bundled_passphrase=current_secret, later_passphrase=later_secret, store=store, reviewed=pending[1],
                    )
            except ValueError as exc:
                st.error(f"ZIP update blocked: {exc}")
            except ERRORS:
                st.error("Could not update the ZIP.")
            else:
                state.mvp41_updated_bundle = (inputs, updated)
                st.success("Updated ZIP prepared. The encrypted backup was copied unchanged.")
        if "mvp41_updated_bundle" in state:
            st.download_button("Download updated ZIP", state.mvp41_updated_bundle[1],
                               "synthetic-workspace-updated.zip", mime="application/zip")


def render_workspace_backup(store: EncryptedMemoryStore, relationship_id: str) -> None:
    _render_workspace_bundle_update(store, relationship_id)
    with st.expander("ZIP update history"):
        with store._transaction() as db:
            history = read_zip_history(db)
        if history:
            st.table([{
                "Backup ID": row["backup_id"], "Updated (UTC)": row["updated_at"],
                "Previous version": row["old_version"], "New version": row["new_version"],
                "Added withdrawal or deletion IDs": ", ".join(json.loads(row["added_ids"])),
            } for row in history])
        else:
            st.caption("No approved ZIP updates recorded.")
    state = st.session_state
    with st.expander("Back up and restore synthetic workspace"):
        with st.form("mvp41_prepare_backup", clear_on_submit=True):
            password = st.text_input("Backup passphrase", type="password")
            withdrawal_password = st.text_input("Initial withdrawal file passphrase", type="password")
            prepare = st.form_submit_button("Prepare backup and initial withdrawal file")
        if prepare:
            state.pop("mvp41_workspace_backup_bundle", None)
            try:
                state.mvp41_workspace_backup_bundle = create_workspace_backup_bundle(
                    store, relationship_id, password, withdrawal_password,
                )
            except ERRORS:
                st.error("Could not prepare the encrypted pair. Check the passphrases and backup size.")
        bundle = state.get("mvp41_workspace_backup_bundle")
        if bundle is not None:
            st.download_button("Download backup and withdrawal ZIP", bundle,
                               "synthetic-workspace-pair.zip", mime="application/zip")

        target_backup = st.file_uploader("Target backup or ZIP for withdrawal export",
                                         type=["mvp41backup", "zip"], key="mvp41_withdrawal_target")
        target_is_bundle = target_backup is not None and _is_workspace_zip(target_backup)
        with st.form("mvp41_prepare_withdrawals", clear_on_submit=True):
            target_secret = st.text_input("Target backup passphrase", type="password")
            bundled_secret = (st.text_input("Target ZIP bundled withdrawal passphrase", type="password")
                              if target_is_bundle else "")
            secret = st.text_input("Withdrawal file passphrase", type="password")
            prepare_withdrawals = st.form_submit_button("Prepare encrypted withdrawal file")
        if prepare_withdrawals:
            state.pop("mvp41_withdrawal_download", None)
            try:
                if target_backup is None:
                    raise ValueError("Select a target backup.")
                if target_is_bundle:
                    target, initial = unlock_workspace_bundle(
                        target_backup.getvalue(), target_secret, bundled_secret, relationship_id,
                    )
                else:
                    target, initial = unlock_workspace_backup(target_backup.getvalue(), target_secret), None
                state.mvp41_withdrawal_download = create_withdrawal_checkpoint(
                    store, relationship_id, secret, backup=target, initial=initial,
                )
            except ValueError as exc:
                st.error(f"Withdrawal export blocked: {exc}")
            except ERRORS:
                st.error("Could not prepare the withdrawal file. Check the target backup, its workspace and passphrases.")
            else:
                if target_is_bundle:
                    st.success(f"Target ZIP verified. Withdrawal file issued for backup ID {target.backup_id}.")
        if "mvp41_withdrawal_download" in state:
            st.download_button("Download encrypted withdrawal file", state.mvp41_withdrawal_download,
                               WITHDRAWALS_FILENAME, mime="application/octet-stream")

        upload = st.file_uploader("Encrypted workspace backup or ZIP", type=["mvp41backup", "zip"],
                                  key="mvp41_backup_upload")
        if upload is None:
            state.pop("mvp41_restore_preview", None)
            state.pop("mvp41_applied_checkpoint", None)
            return
        blob = upload.getvalue()
        is_bundle = _is_workspace_zip(upload)
        preview = state.get("mvp41_restore_preview")
        if preview is not None and preview[0] != blob:
            state.pop("mvp41_restore_preview", None)
        with st.form("mvp41_decrypt_backup", clear_on_submit=True):
            password = st.text_input("Backup passphrase for restore", type="password")
            bundle_secret = st.text_input("Bundled withdrawal passphrase", type="password") if is_bundle else ""
            inspect = st.form_submit_button("Inspect workspace backup")
        if inspect:
            state.pop("mvp41_restore_preview", None)
            state.pop("mvp41_applied_checkpoint", None)
            state.pop("mvp41_checkpoint_comparison", None)
            try:
                if is_bundle:
                    image, initial = unlock_workspace_bundle(blob, password, bundle_secret, relationship_id)
                else:
                    image, initial = unlock_workspace_backup(blob, password), None
                counts = inspect_workspace_backup(image, relationship_id)
            except ValueError as exc:
                st.error(f"Backup or ZIP rejected: {exc}")
            except ERRORS:
                st.error("Could not authenticate or validate the backup.")
            else:
                state.mvp41_restore_preview = (blob, image, counts, initial)
        preview = state.get("mvp41_restore_preview")
        if preview is not None:
            _, image, counts, initial = preview
            st.table([{"Data": table, "Records": count} for table, count in counts.items()])
            with _read_backup(image, relationship_id) as (source, relationship):
                same_lineage = relationship["created_at"]
            if image.created_at is None:
                st.warning("Backup version and creation time are unknown. Create a new backup to restore.")
                return
            if image.backup_id is None:
                st.warning("Backup ID is missing. Create a new backup to restore.")
                return
            version, created_at = image.version, image.created_at
            st.caption(f"Backup version {version} · created {created_at.isoformat()} · ID {image.backup_id}")
            st.caption("Latest version cannot be verified across offline devices. "
                       "Select the newest withdrawal file from the source, even if it has zero IDs.")
            if initial is not None:
                st.caption(f"ZIP verified: both files share backup ID {initial.backup_id}. "
                           f"Bundled withdrawal version {initial.version}.")
            withdrawal_file = st.file_uploader(
                "Later encrypted withdrawal file (optional)" if initial is not None else "Encrypted withdrawal file",
                type=["mvp41withdrawals"],
                                               key="mvp41_withdrawal_upload")
            withdrawal_blob = withdrawal_file.getvalue() if withdrawal_file is not None else None
            applied = state.get("mvp41_applied_checkpoint")
            if applied is not None and (applied[0], applied[1]) != (blob, withdrawal_blob):
                state.pop("mvp41_applied_checkpoint", None)
            if initial is not None and withdrawal_blob is None and st.button("Apply bundled withdrawal file"):
                state.pop("mvp41_applied_checkpoint", None)
                try:
                    apply_backup_withdrawals(image, store, relationship_id, initial)
                except ERRORS:
                    st.error("Could not apply the bundled withdrawals. Check the recorded version and destination.")
                else:
                    state.mvp41_applied_checkpoint = (blob, None, initial)
            if withdrawal_blob is not None:
                with st.form("mvp41_apply_checkpoint", clear_on_submit=True):
                    secret = st.text_input("Withdrawal passphrase for restore", type="password")
                    apply = st.form_submit_button("Verify and apply withdrawal file")
                if apply:
                    state.pop("mvp41_applied_checkpoint", None)
                    state.pop("mvp41_checkpoint_comparison", None)
                    try:
                        checkpoint = unlock_withdrawal_checkpoint(withdrawal_blob, secret)
                    except ERRORS:
                        st.error("Could not authenticate the withdrawal file.")
                    else:
                        same_workspace = (checkpoint.relationship_id == relationship_id
                                          and checkpoint.workspace_created_at == same_lineage)
                        new_enough = checkpoint.issued_at >= created_at
                        same_backup = checkpoint.backup_id == image.backup_id
                        state.mvp41_checkpoint_comparison = (
                            blob, withdrawal_blob, checkpoint, same_workspace, new_enough, same_backup,
                        )
                        if same_workspace and new_enough and same_backup:
                            try:
                                if initial is not None:
                                    _check_bundle_update(initial, checkpoint)
                                apply_backup_withdrawals(image, store, relationship_id, checkpoint)
                            except ValueError as exc:
                                st.error(f"Could not apply withdrawal file: {exc}")
                            except ERRORS:
                                st.error("Could not apply this withdrawal version. Check its version and destination.")
                            else:
                                state.mvp41_applied_checkpoint = (blob, withdrawal_blob, checkpoint)
            comparison = state.get("mvp41_checkpoint_comparison")
            if comparison is not None and comparison[:2] == (blob, withdrawal_blob):
                _, _, checkpoint, same_workspace, new_enough, same_backup = comparison
                st.table([
                    {"File": "Backup", "Version": version, "UTC": created_at.isoformat(),
                     "Backup ID": image.backup_id},
                    {"File": "Withdrawals", "Version": checkpoint.version, "UTC": checkpoint.issued_at.isoformat(),
                     "Backup ID": checkpoint.backup_id},
                ])
                if not same_workspace:
                    st.error("Different workspace: restore blocked.")
                if not new_enough:
                    st.error("The withdrawal file predates the backup: restore blocked.")
                if not same_backup:
                    st.error("Different backup ID: restore blocked.")
                if same_workspace and new_enough and same_backup:
                    st.caption("Same workspace. Backup IDs match and withdrawal issue time is at or after backup creation.")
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
