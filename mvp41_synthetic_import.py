"""Review and approve memory from synthetic excerpts only."""

from dataclasses import dataclass
from datetime import date, datetime, time, timezone
import json
import re

import streamlit as st

from implementation.memory_governance import MemoryGovernance
from implementation.relational_continuity import ASK_FIRST
from implementation.relational_history import (
    MemoryCategory, MemoryProposal, MemoryScope, require_text, utc_now,
)
from mvp4_app import ERRORS


@dataclass(frozen=True)
class SyntheticExcerpt:
    reference: str
    excerpt: str
    memory: str
    category: MemoryCategory


EXCERPTS = (
    SyntheticExcerpt(
        "synthetic-chatgpt-draft-v1-turn-03",
        "Fictional user: When we discuss my imaginary career decision, please ask for "
        "my initial judgment before we explore the options.",
        ASK_FIRST,
        MemoryCategory.SHARED_AGREEMENT,
    ),
    SyntheticExcerpt(
        "synthetic-chatgpt-draft-v1-turn-07",
        "Fictional user: During the imaginary lighthouse project, naming uncertainty "
        "before discussing next steps was a turning point for me.",
        "In the fictional lighthouse project, naming uncertainty was a turning point.",
        MemoryCategory.TURNING_POINT,
    ),
)


MAX_FILE_BYTES = 64 * 1024
IMPORT_CATEGORIES = {MemoryCategory.SHARED_AGREEMENT, MemoryCategory.INTERACTION_PREFERENCE,
                     MemoryCategory.TURNING_POINT}


def parse_synthetic_file(raw: bytes) -> tuple[SyntheticExcerpt, ...]:
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError("The file exceeds 64 KiB.")
    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        raise ValueError("Provide a UTF-8 JSON file.") from exc
    if (not isinstance(payload, dict) or payload.get("format") != "mvp41-synthetic-v1"
            or payload.get("synthetic") is not True):
        raise ValueError("The file must declare the MVP4.1 synthetic format.")
    items = payload.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= 20:
        raise ValueError("Provide between 1 and 20 items.")
    excerpts = {}
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Each item must be a JSON object.")
        reference = item.get("reference")
        if not isinstance(reference, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", reference):
            raise ValueError("Use a source reference of 1–80 letters, digits, underscores or hyphens.")
        reference = f"synthetic-file:{reference}"
        if reference in excerpts:
            raise ValueError("Source references must be unique within the file.")
        excerpt, memory = item.get("excerpt"), item.get("memory")
        require_text(excerpt)
        require_text(memory)
        category = MemoryCategory(item.get("category"))
        if category not in IMPORT_CATEGORIES:
            raise ValueError("Unsupported import category.")
        excerpts[reference] = SyntheticExcerpt(reference, excerpt.strip(), memory.strip(), category)
    return tuple(excerpts.values())


def review_synthetic_import(governance: MemoryGovernance) -> None:
    with st.expander("Preview synthetic ChatGPT excerpts"):
        st.caption("Use invented data only. Saved items include approved memory and source reference.")
        source = st.radio("Excerpt source", ("Fixed samples", "Local synthetic JSON"), horizontal=True)
        items = EXCERPTS
        if source == "Local synthetic JSON":
            upload = st.file_uploader("Synthetic JSON file", type=["json"])
            if upload is None:
                return
            try:
                items = parse_synthetic_file(upload.getvalue())
            except ValueError:
                st.error("Invalid synthetic file. Check the format, fields, and size in the implementation guide.")
                return

        ref = st.selectbox("Source reference", [item.reference for item in items])
        item = next(item for item in items if item.reference == ref)
        st.text(item.excerpt)
        st.text(f"Suggested memory: {item.memory}")
        st.caption(f"Category: {item.category.value}")
        with st.form(f"prepare_{ref}"):
            memory = st.text_area("Memory text", value=item.memory, key=f"memory_{ref}")
            scope = st.selectbox("Scope", ("relationship", "project"))
            project = st.text_input("Project ID (project scope only)")
            expiry = st.text_input("Expiry date in UTC (YYYY-MM-DD, optional)")
            preview = st.form_submit_button("Preview edited memory")
        if preview:
            st.session_state.pop("mvp41_import_preview", None)
            try:
                scope_choice = MemoryScope(scope)
                expires_at = datetime.combine(date.fromisoformat(expiry.strip()), time.min,
                                              tzinfo=timezone.utc) if expiry.strip() else None
                if expires_at is not None and expires_at <= utc_now():
                    raise ValueError("Expiry must be in the future.")
                proposal = MemoryProposal(
                    governance.relationship_id, ref, memory.strip(), item.category, scope_choice,
                    project.strip() if scope_choice is MemoryScope.PROJECT else None,
                    expires_at=expires_at, memory_id=ref,
                )
            except ValueError:
                st.error("Check the memory text, project ID and future expiry date.")
            else:
                st.session_state.mvp41_import_preview = (item, proposal)

        saved_preview = st.session_state.get("mvp41_import_preview")
        if saved_preview is None or saved_preview[0] != item:
            return
        _, proposal = saved_preview
        st.text(f"Memory to approve: {proposal.content}")
        st.text(f"Scope: {proposal.scope.value}"
                + (f" · {proposal.scope_id}" if proposal.scope_id else ""))
        st.text(f"Expires: {proposal.expires_at or 'Never'}")
        if st.button("Approve and import preview", key=f"confirm_{ref}"):
            try:
                governance.confirm(proposal, confirmed=True)
            except ERRORS:
                st.error("Import failed. Previously changed, withdrawn or deleted items cannot be replayed.")
            else:
                st.success("Approved memory is saved.")
