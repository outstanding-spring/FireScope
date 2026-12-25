"""Ten-point horizontal selector for chronological FIRMS observations."""

from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

_timeline = components.declare_component(
    "observation_timeline", path=str(Path(__file__).parent / "observation_timeline_component")
)


def observation_timeline(points, default_index):
    event = _timeline(points=points, default_index=default_index, selected_index=default_index,
                      default={"index": default_index}, key="observation_timeline")
    if isinstance(event, dict) and event.get("nonce") != st.session_state.get("timeline_component_nonce"):
        st.session_state["timeline_component_nonce"] = event.get("nonce")
        index = event.get("index")
        if isinstance(index, int) and 0 <= index < len(points):
            return index
    return default_index
