"""Recent official incidents and their surrounding satellite observations."""

import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from firms_data import FirmsError
from forest_data import ForestError, fetch_recent_forest_events
from incident_firms import fetch_noaa21_for_events, match_incident_firms
from official_view import render_official_location, resolve_official_location
from safety_cache import get_safety_page
from safetydata_data import SafetyDataError


@st.cache_data(ttl=900, show_spinner=False)
def cached_forest(key):
    return fetch_recent_forest_events(key, 10)


def cached_safety(key, start, end, page):
    return get_safety_page(key, start, end, page)


def render_safety_records(key):
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    dates = st.date_input("산불 발생 기간", value=(today - timedelta(days=6), today), max_value=today,
                          key="safety_week_date_range")
    if len(dates) != 2:
        st.info("조회 시작일과 종료일을 선택하세요.")
        return [], None
    start, end = dates
    _, total, _ = cached_safety(key, start, end, 1)
    pages = max(1, (total + 9) // 10)
    st.caption(f"행안부 산불정보 · 총 {total:,}건 · 한국 시간")
    page_key = f"safety_page_{start}_{end}"
    page = min(st.session_state.get(page_key, 1), pages)
    st.session_state[page_key] = page
    events, _, from_cache = cached_safety(key, start, end, page)
    st.caption("서버에 저장된 조회 결과입니다." if from_cache else "API에서 조회한 결과를 서버에 저장했습니다.")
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


@st.cache_data(ttl=300, show_spinner=False, max_entries=64)
def cached_noaa21_for_events(key, event_specs, bounds):
    return fetch_noaa21_for_events(key, event_specs, bounds)


def render_thermal_records(event, location, frame, unavailable):
    st.markdown("#### 전후 시점 조회")
    if not location:
        st.info("위치 후보 또는 좌표가 있어야 열감지 기록을 조회할 수 있습니다.")
        return
    st.caption("NOAA-21 · 발생 시각 전후 24시간 · 기준점 반경 10km · FRP 0 초과")
    if unavailable:
        st.caption(f"FIRMS 제공 기간 밖인 UTC 날짜 {len(unavailable)}일은 조회에서 제외했습니다.")
    frame = match_incident_firms(frame, location["lat"], location["lon"], event["occurred"])
    if not frame.empty:
        before_count = int((frame["observed_kst"] < event["occurred"]).sum())
        after_count = len(frame) - before_count
        nearest = frame.loc[frame["distance_km"].idxmin()]
        delta_minutes = int(abs((nearest["observed_kst"] - event["occurred"]).total_seconds()) // 60)
        max_frp = frame["frp"].max()
        frp_text = f"{max_frp:.1f} MW" if pd.notna(max_frp) else "정보 없음"
        st.info(
            f"조건에 맞는 NOAA-21 관측 {len(frame)}건 · 발생 전 {before_count}건 / 후 {after_count}건\n\n"
            f"가장 가까운 관측: 위치 {nearest['distance_km']:.1f}km · 시각 차 {delta_minutes}분 · 최대 FRP {frp_text}"
        )
    else:
        st.info("공식 발생 시각 전후 24시간·반경 10km 안에서 NOAA-21 열감지가 없습니다. 산불이 없었다는 뜻은 아닙니다.")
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
        table = rows[["observed_kst", "satellite", "latitude", "longitude", "frp", "distance_km"]].head(50).copy()
        table["observed_kst"] = table["observed_kst"].dt.strftime("%Y-%m-%d %H:%M")
        st.dataframe(table.rename(columns={
            "observed_kst": "관측 시각(KST)", "satellite": "위성", "latitude": "위도", "longitude": "경도",
            "frp": "FRP(MW)", "distance_km": "기준점 거리(km)",
        }), hide_index=True, use_container_width=True)
    st.caption("9MW 표시는 이 조회의 매칭 기준에 포함되지 않습니다. 주변 열감지에는 다른 열원이 포함될 수 있어 동일 산불 여부는 확인되지 않습니다.")


def render_timeline(frame, region, mode, map_days, cached_firms):
    st.divider()
    st.subheader("공식 산불 기록과 위성 관측 대조")
    st.caption("공식 산불 기록 주변에서 NOAA-21 관측이 있었는지 확인합니다. 후보 대조 결과이며 동일 화재로 확정하지 않습니다.")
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
                selected_matches = pd.DataFrame()
                unavailable = []
                if events:
                    located = [(event, float(event["lat"]), float(event["lon"]))
                               for event in events if event.get("lat") is not None and event.get("lon") is not None]
                    matchable = {}
                    if located:
                        event_specs = tuple((lat, lon, event["occurred"]) for event, lat, lon in located)
                        bounds = (min(lon for _, _, lon in located) - 0.15,
                                  min(lat for _, lat, _ in located) - 0.15,
                                  max(lon for _, _, lon in located) + 0.15,
                                  max(lat for _, lat, _ in located) + 0.15)
                        try:
                            with st.spinner("이 기록에 맞는 NOAA-21 관측을 확인하는 중입니다."):
                                satellite_frame, unavailable = cached_noaa21_for_events(
                                    os.getenv("FIRMS_MAP_KEY", "").strip(), event_specs, bounds
                                )
                            for event_index, event in enumerate(events):
                                if event.get("lat") is None or event.get("lon") is None:
                                    continue
                                lat, lon = float(event["lat"]), float(event["lon"])
                                matches = match_incident_firms(satellite_frame, lat, lon, event["occurred"])
                                if not matches.empty:
                                    matchable[event_index] = matches
                        except FirmsError as exc:
                            st.error(str(exc))

                    st.caption("초록색 행은 NOAA-21 관측이 발생 전후 24시간·반경 10km 안에 있습니다. 초록색 행을 선택하면 상세 조회합니다.")
                    full_table = pd.DataFrame([
                        {"발생 시각(KST)": event["occurred"].strftime("%Y-%m-%d %H:%M"),
                         "발생 장소": event["address"], "원인": event["cause"]}
                        for event in events
                    ])

                    def color_matchable_rows(row):
                        if row.name in matchable:
                            return ["background-color: #e3f4e7; color: #183f25"] * len(row)
                        return [""] * len(row)

                    styled_table = full_table.style.apply(color_matchable_rows, axis=1)
                    selection = st.dataframe(
                        styled_table, hide_index=True, use_container_width=True,
                        on_select="rerun", selection_mode="single-row",
                        key=f"official_rows_{source}_{hash(tuple(event.get('id', event['occurred'].isoformat()) for event in events))}",
                    )
                    if selection.selection.rows:
                        selected_index = selection.selection.rows[0]
                        if selected_index in matchable:
                            selected_event = events[selected_index]
                            selected_matches = matchable[selected_index]
                    st.caption(f"현재 페이지 공식 기록 {len(events)}건 중 {len(matchable)}건에서 발생 전후 24시간·반경 10km 내 NOAA-21 관측을 찾았습니다. 나머지는 해당 범위에서 감지가 없었거나 위치 정보가 부족한 기록입니다.")
                    if unavailable:
                        st.caption(f"FIRMS 제공 기간 밖인 UTC 날짜 {len(unavailable)}일은 기록 판정에서 제외했습니다.")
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
            render_thermal_records(selected_event, location, selected_matches, unavailable)
        else:
            st.info("왼쪽에서 공식 산불 기록을 선택하세요.")
    if selected_event:
        render_official_location(selected_event, location)
    st.caption("위성 열감지는 산불 확정 기록이 아닙니다. 공식 통계의 반영 시점은 달라질 수 있습니다.")
