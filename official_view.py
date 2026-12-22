"""Display a selected official incident and its approximate satellite location."""

import folium
import streamlit as st
from streamlit_folium import st_folium

from geocoding import LocationError, locate_address
from sentinel_data import SentinelError, bbox_2000m
from sentinel_ui import cached_comparison, display_comparison


@st.cache_data(ttl=604800, max_entries=256, show_spinner=False)
def cached_locations(address):
    return locate_address(address)


def resolve_official_location(event):
    if event.get("lat") is not None and event.get("lon") is not None:
        st.caption("행안부 산불정보에서 제공한 좌표입니다. 현장 위치와 차이가 있을 수 있습니다.")
        return {"lat": event["lat"], "lon": event["lon"], "label": event["address"]}
    try:
        candidates = cached_locations(event["address"])
    except LocationError as exc:
        st.error(str(exc))
        candidates = []

    location = None
    if candidates:
        location = candidates[0]
        st.warning("주소 검색으로 추정한 위치입니다. 산불 발화 지점의 공식 좌표는 아닙니다.")
    else:
        st.info("주소에 해당하는 위치를 찾지 못했습니다.")
    return location


def render_official_location(event, location):
    st.divider()
    st.subheader("선택한 공식 산불의 위성영상")
    occurred = event["occurred"]
    if not location:
        st.info("영상 조회에 필요한 주소 위치를 찾지 못했습니다.")
        return

    lat, lon = location["lat"], location["lon"]
    west, south, east, north = bbox_2000m(lat, lon)
    map_view = folium.Map(location=[lat, lon], tiles="OpenStreetMap", control_scale=True)
    map_view.fit_bounds([[south, west], [north, east]])
    folium.Marker([lat, lon], tooltip="조회 기준 위치").add_to(map_view)
    st_folium(map_view, height=300, use_container_width=True, returned_objects=[],
              key=f"official-map-{lat}-{lon}")
    st.caption(f"영상 중심 {lat:.5f}, {lon:.5f} · 약 2km × 2km · 공식 발생 시각 기준")
    try:
        with st.spinner("공식 발생 시각 전후의 Sentinel-2 영상을 찾는 중입니다."):
            result = cached_comparison(lat, lon, occurred.isoformat())
        display_comparison(result)
    except SentinelError as exc:
        st.error(str(exc))
