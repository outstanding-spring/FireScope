from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

from alerts import (
    acknowledge, poll_enabled, recent_events, save_regions, watches, worker_is_active,
)
from firms_data import REGIONS

KST = ZoneInfo("Asia/Seoul")


def format_time(value):
    return datetime.fromtimestamp(value, KST).strftime("%m.%d %H:%M") if value else "아직 없음"


@st.fragment(run_every=60)
def render_alerts():
    st.subheader("산불 조기 경보")
    st.caption("새로운 위성 열 이상 관측을 확인 대상으로 알려드립니다. 산불 확정 정보는 아닙니다.")
    state = watches()
    enabled = [region for region in REGIONS if state.get(region, {}).get("enabled")]
    with st.expander("감시 지역 설정", expanded=not bool(enabled)):
        selected = st.multiselect("감시할 지역", list(REGIONS), default=enabled, key="watch_regions")
        if st.button("감시 설정 저장", key="save_watches"):
            save_regions(selected)
            state = watches()
            enabled = [region for region in REGIONS if state.get(region, {}).get("enabled")]
            st.success("감시 설정을 저장했습니다.")
        st.caption("15분마다 조회합니다. 처음 조회한 기록은 기준으로 저장하고 이후 새 관측부터 알립니다.")

    results = poll_enabled()
    for result in results:
        if result.get("new_events"):
            st.toast(f"{result['region']}에 확인 필요 관측이 추가됐습니다.", icon="⚠️")
    state = watches()
    if worker_is_active():
        st.caption("독립 감시 작업 실행 중 · 대시보드를 닫아도 작업이 유지되는 동안 조회합니다.")
    else:
        st.caption("대시보드가 열려 있는 동안 조회합니다. 독립 감시는 monitor.py를 실행하세요.")
    for region in enabled:
        watch = state.get(region, {})
        if watch.get("error"):
            st.error(f"{region} · {watch['error']}")
        else:
            st.caption(f"{region} · 마지막 정상 조회 {format_time(watch.get('last_success'))} KST")
    if enabled and st.button("감시 데이터 새로 조회", key="poll_watches"):
        poll_enabled(force=True)
        st.rerun()

    events = recent_events()
    unread = sum(not event["acknowledged"] for event in events)
    if unread:
        st.warning(f"최근 경보 기록 중 미확인 {unread}건")
        st.button("모두 확인 처리", key="ack_watches", on_click=acknowledge)
    if events:
        rows = []
        for event in events:
            rows.append({
                "지역": event["region"],
                "관측 시각(KST)": format_time(event["observed"]),
                "경보 시각(KST)": format_time(event["detected"]),
                "위도": event["latitude"],
                "경도": event["longitude"],
                "FRP(MW)": event["frp"],
                "신뢰도": "높음" if event["confidence"] == "h" else "보통",
                "상태": "확인 처리" if event["acknowledged"] else "확인 필요",
            })
        st.dataframe(rows, use_container_width=True, hide_index=True)
    else:
        st.info("아직 생성된 경보가 없습니다." if enabled else "감시 지역을 저장하면 새 관측을 확인합니다.")
    st.caption("최근 6시간 내 신뢰도 보통·높음 관측을 대상으로 합니다. 3km 이내에서 6시간 안에 생성된 경보는 중복 표시를 줄이기 위해 묶습니다.")
