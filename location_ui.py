"""Browser location, used only for ordering nearby observations in this session."""

import math
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

_component = components.declare_component(
    "browser_location", path=str(Path(__file__).parent / "location_component")
)


def browser_location():
    current = st.session_state.get("browser_location")
    result = _component(current=current, default=None, key="browser_location_control")
    if isinstance(result, dict):
        if result.get("status") == "ok":
            lat, lon = result.get("lat"), result.get("lon")
            if (isinstance(lat, (int, float)) and isinstance(lon, (int, float))
                    and math.isfinite(lat) and math.isfinite(lon)
                    and -90 <= lat <= 90 and -180 <= lon <= 180):
                st.session_state["browser_location"] = {"status": "ok", "lat": lat, "lon": lon}
        elif result.get("status") == "error":
            st.session_state["browser_location"] = {"status": "error"}
    current = st.session_state.get("browser_location")
    return (current["lat"], current["lon"]) if current and current["status"] == "ok" else None
