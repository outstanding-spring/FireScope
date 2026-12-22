"""Recent official incidents and their surrounding satellite observations."""

import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import streamlit as st

from firms_data import FirmsError
from forest_data import ForestError, fetch_recent_forest_events
from incident_firms import fetch_incident_firms
from official_view import render_official_location, resolve_official_location
from safetydata_data import SafetyDataError, fetch_safety_events


@st.cache_data(ttl=900, show_spinner=False)
def cached_forest(key):
    return fetch_recent_forest_events(key, 10)


@st.cache_data(ttl=300, show_spinner=False, max_entries=128)
def cached_safety(key, start, end, page):
    return fetch_safety_events(key, start, end, page)


def render_safety_records(key):
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    dates = st.date_input("산불 발생 기간", value=(today - timedelta(days=6), today), max_value=today,
                          key="safety_week_date_range")
    if len(dates) != 2:
        st.info("조회 시작일과 종료일을 선택하세요.")
        return [], None
    start, end = dates
    _, total = cached_safety(key, start, end, 1)
    pages = max(1, (total + 9) // 10)
    st.caption(f"행안부 산불정보 · 총 {total:,}건 · 한국 시간")
    page_key = f"safety_page_{start}_{end}"
    page = min(st.session_state.get(page_key, 1), pages)
    st.session_state[page_key] = page
    events = cached_safety(key, start, end, page)[0]
    return events, (page, pages, page_key)


def set_safety_page(page_key, page):
    st.session_state[page_key] = page


def render_safety_pagination(pagination):
    if not pagination:
        return
    page, pages, page_key = pagination
    first = ((page - 1) // 5) * 5 + 1
    numbers = list(range(first, min(first + 5, pages + 1)))
    controls = ([('‹', first - 1)] if first > 1 else [])
    controls += [(str(n), n) for n in numbers]
    controls += ([('›', first + 5)] if first + 5 <= pages else [])
    columns = st.columns([0.7] * len(controls) + [max(2, 8 - 0.7 * len(controls))], gap="small")
    for col, (label, target) in zip(columns, controls):
        col.button(f"**{label}**" if target == page else label, key=f"{page_key}_button_{target}",
                   type="tertiary", on_click=set_safety_page, args=(page_key, target))


@st.cache_data(ttl=900, show_spinner=False, max_entries=100)
def cached_incident_firms(key, lat, lon, occurred):
    return fetch_incident_firms(key, lat, lon, occurred)


def render_thermal_records(event, location):
    st.markdown("#### 전후 시점 조회")
    st.caption("선택한 공식 발생 시각 전후 24시간, 추정 위치 반경 10km")
    if not location:
        st.info("위치 후보 또는 좌표가 있어야 열감지 기록을 조회할 수 있습니다.")
        return
    threshold = st.number_input("최소 FRP(MW)", min_value=0.0, value=10.0, step=5.0,
                                key="timeline_frp")
    try:
        with st.spinner("해당 시점의 FIRMS 관측을 조회하는 중입니다."):
            frame, unavailable = cached_incident_firms(
                os.getenv("FIRMS_MAP_KEY", "").strip(), location["lat"], location["lon"], event["occurred"]
            )
    except FirmsError as exc:
        st.error(str(exc))
        return
    if unavailable:
        st.caption(f"FIRMS 제공 기간 밖인 UTC 날짜 {len(unavailable)}일은 조회에서 제외했습니다.")
    if not frame.empty:
        frame = frame[frame["frp"] >= threshold]
    for label, before in (("공식 발생 전", True), ("공식 발생 후", False)):
        st.markdown(f"**{label}**")
        if frame.empty:
            st.caption("조건에 맞는 관측이 없습니다.")
            continue
        rows = frame[frame["observed_kst"] < event["occurred"]] if before else frame[
            frame["observed_kst"] >= event["occurred"]
        ]
        if rows.empty:
            st.caption("조건에 맞는 관측이 없습니다.")
            continue
        table = rows[["observed_kst", "latitude", "longitude", "frp", "distance_km"]].head(50).copy()
        table["observed_kst"] = table["observed_kst"].dt.strftime("%Y-%m-%d %H:%M")
        st.dataframe(table.rename(columns={
            "observed_kst": "관측 시각(KST)", "latitude": "위도", "longitude": "경도",
            "frp": "FRP(MW)", "distance_km": "기준점 거리(km)",
        }), hide_index=True, use_container_width=True)
    st.caption("주변 열감지에는 다른 열원이 포함될 수 있습니다. 동일 산불 여부는 확인되지 않았습니다.")


def render_timeline(frame, region, mode, map_days, cached_firms):
    st.divider()
    st.subheader("최근 산불 시각 조회")
    left, right = st.columns(2, gap="large")
    selected_event = None
    location = None
    with left:
        st.markdown("#### 공식 산불 기록")
        safety_key = os.getenv("SAFETYDATA_API_KEY", "").strip()
        forest_key = os.getenv("FOREST_API_KEY", "").strip()
        sources = (["행안부 산불정보"] if safety_key else []) + (["산림청 산불통계"] if forest_key else [])
        if not sources:
            st.info("공식 산불정보 API 키를 설정하세요.")
        else:
            source = st.radio("공식 자료 출처", sources, horizontal=True, key="official_source") if len(sources) > 1 else sources[0]
            pagination = None
            try:
                if source == "행안부 산불정보":
                    events, pagination = render_safety_records(safety_key)
                else:
                    st.caption("산림청 통계 · 전국 최근 10건 · 한국 시간")
                    events = cached_forest(forest_key)
                if events:
                    table = [{"발생 시각(KST)": event["occurred"].strftime("%Y-%m-%d %H:%M"),
                              "발생 장소": event["address"], "원인": event["cause"]} for event in events]
                    selection = st.dataframe(table, hide_index=True, use_container_width=True,
                        on_select="rerun", selection_mode="single-row",
                        key=f"official_rows_{source}_{events[0].get('id', events[0]['occurred'].isoformat())}")
                    st.caption("기록을 선택하면 해당 위치와 발생 시각 전후를 조회합니다.")
                    if selection.selection.rows:
                        selected_event = events[selection.selection.rows[0]]
                else:
                    st.info("선택한 조건에 표시할 산불 기록이 없습니다.")
                render_safety_pagination(pagination)
            except (ForestError, SafetyDataError) as exc:
                st.error(str(exc))
        if selected_event:
            location = resolve_official_location(selected_event)
    with right:
        st.markdown("#### 위성 열감지 기록")
        if selected_event:
            render_thermal_records(selected_event, location)
        else:
            st.info("왼쪽에서 공식 산불 기록을 선택하세요.")
    if selected_event:
        render_official_location(selected_event, location)
    st.caption("위성 열감지는 산불 확정 기록이 아닙니다. 공식 통계의 반영 시점은 달라질 수 있습니다.")
