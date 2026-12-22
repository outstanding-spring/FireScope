"""Scrollable observation cards with selection returned to Streamlit."""

from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

_carousel = components.declare_component(
    "observation_carousel", path=str(Path(__file__).parent / "carousel_component")
)


def observation_carousel(cards):
    event = _carousel(cards=cards, default=None, key="observation_carousel")
    if isinstance(event, dict) and event.get("nonce") != st.session_state.get("carousel_nonce"):
        if event.get("id") and event.get("nonce"):
            st.session_state["carousel_nonce"] = event["nonce"]
            return event["id"]
    return None
