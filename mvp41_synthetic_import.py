"""Review fixed synthetic excerpts before approving any derived memory."""

from dataclasses import dataclass

import streamlit as st

from implementation.memory_governance import MemoryGovernance
from implementation.relational_continuity import ASK_FIRST
from implementation.relational_history import MemoryCategory, MemoryProposal, MemoryScope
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


def review_synthetic_import(governance: MemoryGovernance) -> None:
    with st.expander("Preview synthetic ChatGPT excerpts"):
        st.caption("Each approval saves the proposed memory and its source reference. "
                   "The excerpt stays in the preview. Scope: this relationship. No expiration.")
        for item in EXCERPTS:
            st.text(f"Source: {item.reference}")
            st.text(item.excerpt)
            st.text(f"Proposed memory: {item.memory}")
            st.caption(f"Category: {item.category.value}")
            with st.form(item.reference, clear_on_submit=True):
                confirmed = st.checkbox("I approve this exact memory and scope",
                                        key=f"approve_{item.reference}")
                submit = st.form_submit_button("Import this memory")
            if submit:
                proposal = MemoryProposal(
                    governance.relationship_id, item.reference, item.memory,
                    item.category, MemoryScope.RELATIONSHIP, memory_id=item.reference,
                )
                try:
                    governance.confirm(proposal, confirmed=confirmed)
                except ERRORS:
                    st.error("Memory was not imported. Confirm the item first. "
                             "Changed, withdrawn, or deleted items cannot be replayed.")
                else:
                    st.success("Approved memory is saved.")
