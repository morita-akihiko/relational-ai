"""Invalidate the local browser session after inactivity or an explicit lock."""

from time import monotonic

import streamlit as st

IDLE_SECONDS = 15 * 60
ACTIVITY_KEY = "mvp41_last_activity"


def start_unlocked_session(store) -> None:
    state = st.session_state
    state.mvp41_workspace = store
    state.mvp41_turns = []
    state[ACTIVITY_KEY] = monotonic()


def _expired(now: float) -> bool:
    last_activity = st.session_state.get(ACTIVITY_KEY)
    return last_activity is None or now - last_activity >= IDLE_SECONDS


def _lock() -> None:
    st.session_state.clear()
    st.rerun()


@st.fragment(run_every=5)
def _watch_idle() -> None:
    # A timed fragment is not user activity and must never extend the session.
    if _expired(monotonic()):
        _lock()


def render_session_lock() -> None:
    now = monotonic()
    if _expired(now) or st.button("Lock workspace"):
        _lock()
    st.session_state[ACTIVITY_KEY] = now
    _watch_idle()
