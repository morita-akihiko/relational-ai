"""Explicit local transfer of synthetic memory and content-free withdrawal IDs."""

from dataclasses import dataclass
from datetime import datetime
import json

import streamlit as st

from implementation.memory_governance import MemoryGovernance
from implementation.memory_store import MemoryStore
from implementation.relational_history import (
    MemoryCategory, MemoryProposal, MemoryScope, require_id, utc_now,
)
from mvp4_app import ERRORS

FORMAT = "mvp41-synthetic-transfer-v1"
MAX_BYTES = 1024 * 1024


@dataclass(frozen=True)
class TransferItem:
    proposal: MemoryProposal
    source_revision: int


def export_synthetic_memory(store: MemoryStore, relationship_id: str) -> bytes:
    snapshot = store.export_snapshot(relationship_id, include_tombstones=True)
    latest = {record["memory_id"]: record for record in snapshot["memory_records"]}
    blocked = set(snapshot["deleted_memory_ids"])
    blocked.update(key for key, record in latest.items() if record["status"] == "revoked")
    fields = ("memory_id", "source_session_id", "content", "category",
              "scope", "scope_id", "expires_at", "version")
    now = utc_now()
    items = [
        {field: record[field] for field in fields}
        for key, record in latest.items()
        if key not in blocked and record["status"] == "active"
        and (record["expires_at"] is None or datetime.fromisoformat(record["expires_at"]) > now)
    ]
    payload = json.dumps({"format": FORMAT, "synthetic": True, "items": items,
                          "withdrawn_ids": sorted(blocked)}, ensure_ascii=False).encode("utf-8")
    if len(payload) > MAX_BYTES:
        raise ValueError("The transfer exceeds 1 MiB.")
    return payload


def parse_transfer(raw: bytes, relationship_id: str) -> tuple[tuple[TransferItem, ...], tuple[str, ...]]:
    if len(raw) > MAX_BYTES:
        raise ValueError("The transfer exceeds 1 MiB.")
    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        raise ValueError("Invalid transfer JSON.") from exc
    if (not isinstance(payload, dict) or payload.get("format") != FORMAT
            or payload.get("synthetic") is not True):
        raise ValueError("Invalid synthetic transfer format.")
    items, withdrawals = payload.get("items"), payload.get("withdrawn_ids")
    if not isinstance(items, list) or not isinstance(withdrawals, list):
        raise ValueError("Invalid transfer contents.")
    for memory_id in withdrawals:
        require_id(memory_id)
    seen = set(withdrawals)
    if len(seen) != len(withdrawals):
        raise ValueError("Duplicate withdrawal IDs.")
    candidates = []
    for entry in items:
        if not isinstance(entry, dict):
            raise ValueError("Invalid transfer item.")
        version, expires = entry.get("version"), entry.get("expires_at")
        if type(version) is not int or version < 1 or (expires is not None and not isinstance(expires, str)):
            raise ValueError("Invalid revision or expiry.")
        proposal = MemoryProposal(
            relationship_id, entry.get("source_session_id"), entry.get("content"),
            MemoryCategory(entry.get("category")), MemoryScope(entry.get("scope")),
            entry.get("scope_id"), datetime.fromisoformat(expires) if expires else None,
            memory_id=entry.get("memory_id"),
        )
        if proposal.memory_id in seen or proposal.scope is MemoryScope.SESSION or expires == "":
            raise ValueError("Duplicate or invalid transfer memory.")
        seen.add(proposal.memory_id)
        candidates.append(TransferItem(proposal, version))
    return tuple(candidates), tuple(withdrawals)


def render_memory_transfer(store: MemoryStore, governance: MemoryGovernance) -> None:
    relationship_id = governance.relationship_id
    with st.expander("Transfer approved synthetic memory"):
        try:
            payload = export_synthetic_memory(store, relationship_id)
        except ERRORS:
            st.error("The synthetic transfer could not be prepared.")
        else:
            st.download_button("Export synthetic memory", payload, file_name="synthetic-memory-transfer.json",
                               mime="application/json")
        file = st.file_uploader("Synthetic memory transfer", type=["json"], key="mvp41_transfer")
        if file is None:
            return
        try:
            items, withdrawn_ids = parse_transfer(file.getvalue(), relationship_id)
        except ValueError:
            st.error("Invalid synthetic memory transfer.")
            return
        if withdrawn_ids:
            st.caption("Confirm withdrawal IDs to stop their use here and block older imports.")
            st.code("\n".join(withdrawn_ids))
            if st.button("Apply transferred withdrawals"):
                store.apply_transferred_withdrawals(relationship_id, withdrawn_ids)
                st.success("Withdrawals applied.")
        if not items:
            return
        by_id = {item.proposal.memory_id: item for item in items}
        selected = st.selectbox("Memory to review", list(by_id))
        item = by_id[selected]
        proposal = item.proposal
        st.text(proposal.content)
        st.text(f"Source: {proposal.source_session_id} · source revision {item.source_revision}")
        st.text(f"Category: {proposal.category.value}")
        st.text(f"Scope: {proposal.scope.value} · {proposal.scope_id or '—'}")
        st.text(f"Expires: {proposal.expires_at or 'Never'}")
        expired = proposal.expires_at is not None and proposal.expires_at <= utc_now()
        if expired:
            st.caption("This memory has expired.")
        if st.button("Approve transferred memory", disabled=expired):
            try:
                governance.confirm(proposal, confirmed=True)
            except ERRORS:
                st.error("Could not import this memory. A changed, withdrawn or deleted ID cannot be replayed.")
            else:
                st.success("Transferred memory approved.")
