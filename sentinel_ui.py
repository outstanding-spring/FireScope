import pandas as pd
import streamlit as st

from sentinel_data import SentinelError, load_comparison


@st.cache_data(ttl=3600, show_spinner=False, max_entries=40)
def cached_comparison(lat, lon, observed):
    return load_comparison(lat, lon, observed)


def render_comparison(selected, mode):
    st.divider()
    st.subheader("Sentinel-2 위성영상 비교")
    if selected is None:
        st.info("지도에서 열감지 점을 누르면 주변 2km × 2km 위성영상을 조회할 수 있습니다.")
        return
    lat, lon, observed = selected
    local_time = pd.Timestamp(observed).tz_convert("Asia/Seoul").strftime("%Y-%m-%d %H:%M")
    st.caption(f"선택 위치 {lat:.4f}, {lon:.4f} · 관측 {local_time} KST · 영상 영역 약 2km × 2km")
    with st.expander("관측 후 영상과 dNBR은 무엇인가요?"):
        st.write("관측 후 영상은 열감지 시각 이후 Sentinel-2가 촬영한 지표면의 자연색 영상입니다. 실제 진화 후 영상이라는 뜻은 아닙니다.")
        st.write("dNBR은 관측 전 NBR에서 관측 후 NBR을 뺀 값입니다. 붉은색은 양의 변화가 큰 곳으로 연소 흔적을 검토할 후보입니다. 파란색은 음의 변화, 흰색은 0에 가까운 변화입니다.")
        st.write("구름과 유효하지 않은 픽셀은 제외합니다. 계절 변화나 벌채도 dNBR에 영향을 줄 수 있습니다.")
    if mode == "화면 예시":
        st.info("가상 관측에는 위성영상을 연결하지 않습니다. NASA 실측 또는 저장된 관측을 선택하세요.")
        return
    selection_id = f"{lat}|{lon}|{observed}"
    if st.button("위성영상 불러오기", key="load_sentinel"):
        st.session_state["sentinel_loaded"] = selection_id
    if st.session_state.get("sentinel_loaded") != selection_id:
        st.caption("영상 조회 시 Copernicus Sentinel Hub에서 데이터를 가져옵니다.")
        return
    try:
        with st.spinner("관측 전후 Sentinel-2 영상을 찾는 중입니다."):
            result = cached_comparison(lat, lon, observed)
    except SentinelError as exc:
        st.error(str(exc))
        return
    display_comparison(result)


def display_comparison(result):
    if not result:
        st.info("검색 기간에 사용할 수 있는 Sentinel-2 영상이 없습니다.")
        return
    columns = st.columns(3)
    for col, name, label in zip(columns, ["before", "after", "dnbr"], ["관측 전", "관측 후", "dNBR 변화"]):
        with col:
            st.markdown(f"#### {label}")
            if name == "dnbr":
                if "dnbr" in result:
                    st.image(result["dnbr"], use_container_width=True)
                    st.caption(f"유효 산림·나지 픽셀 {result['valid_fraction']:.0%} · 파랑 음수, 흰색 0, 적색 양수")
                else:
                    st.info("전후 영상이 모두 있어야 계산할 수 있습니다.")
            elif name in result:
                scene = result[name]
                st.image(scene["image"], use_container_width=True)
                date = pd.Timestamp(scene["date"]).tz_convert("Asia/Seoul").strftime("%Y-%m-%d %H:%M")
                st.caption(f"{date} KST · 타일 구름 {scene['cloud']:.0f}% · 표시 가능 {scene['clear_fraction']:.0%}")
                if scene["clear_fraction"] < 0.1:
                    st.warning("해당 영역에 표시 가능한 픽셀이 거의 없습니다.")
            else:
                st.info("해당 기간의 영상을 찾지 못했습니다." if name == "before"
                        else "열감지 이후 촬영된 영상이 아직 없거나 검색 조건을 충족하지 못했습니다.")
    st.caption("열감지 시각 기준 이전 60일과 이후 최대 30일을 검색합니다. 투명 영역은 구름 또는 유효하지 않은 픽셀입니다. dNBR은 연소 흔적의 후보 지표이며 산불 확정이나 피해 면적을 뜻하지 않습니다.")
