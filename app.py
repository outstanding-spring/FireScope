import html
import json
import os
from pathlib import Path

import folium
import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from streamlit_folium import st_folium

from firms_data import FirmsError, REGIONS, fetch_firms, prepare_observations, sample_observations
from alerts_ui import render_alerts
from timeline_ui import render_timeline
from sentinel_ui import render_comparison
from korea_regions import filter_korean_observations
from location_ui import browser_location
from carousel_ui import observation_carousel
from alerts import distance_km

RED_FRP_THRESHOLD = 3.0
FOCUSED_MAP_ZOOM = 14  # 한국 위도에서 축척 막대가 약 500 m / 2,000 ft를 표시합니다.

load_dotenv()
st.set_page_config(page_title="FireScope | 산불 모니터링", page_icon="🛰️", layout="wide")

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Noto+Sans+KR:wght@400;500;600;700;800&display=swap');
html, body, [data-testid="stAppViewContainer"] {font-family:'Noto Sans KR','Malgun Gothic',sans-serif;}
.block-container {padding-top:2rem; padding-bottom:3rem; max-width:1600px;}
[data-testid="stAppDeployButton"], [data-testid="stMainMenu"], [data-testid="stToolbarActions"], [data-testid="stDecoration"] {display:none !important;}
[data-testid="stHeader"] {height:40px !important; min-height:40px !important; background:transparent !important;}
[data-testid="stSidebar"] {background:#fff; border-right:1px solid #d4deea;}
.hero {background:#fff;color:#142b49;border:1px solid #cbd7e5;border-top:4px solid #1558a6;border-radius:4px;padding:20px 26px 22px;margin-bottom:22px;}
.servicebar {display:flex;align-items:center;gap:10px;padding-bottom:13px;margin-bottom:16px;border-bottom:1px solid #e0e7ef;}
.service-mark {display:inline-block;width:24px;height:24px;flex:none;border-radius:50%;background:linear-gradient(145deg,#d53b46 0 42%,#fff 43% 50%,#1759a8 51% 100%);}
.service-name {font-size:19px;letter-spacing:-.6px;font-weight:800;color:#133c70;}
.service-desc {font-size:13px;font-weight:600;color:#52647a;border-left:1px solid #cbd7e5;padding-left:10px;}
.eyebrow {font-size:12px;letter-spacing:0;font-weight:700;color:#185aa6;}
.hero h1 {font-size:32px;letter-spacing:-1.3px;margin:5px 0 5px;color:#142b49;line-height:1.3;}
.hero p {margin:0;color:#42566e;font-size:14px;}
.hero .hero-note {margin-top:14px;padding:9px 12px;background:#f0f5fc;border-left:3px solid #2864ab;color:#334f70;font-size:12px;}
.metricgrid {display:grid;grid-template-columns:repeat(4,220px);gap:12px;overflow-x:auto;padding-bottom:4px;}
.metricbox {box-sizing:border-box;width:220px;height:120px;overflow:hidden;background:white;border:1px solid #cfdbe8;border-top:3px solid #2864ab;border-radius:5px;padding:16px 19px;}
.metricbox > div {white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
.metricbox .label {font-size:12px;font-weight:700;color:#526976;}
.metricbox .value {font-size:29px;font-weight:700;line-height:1.35;color:#173441;letter-spacing:-1px;}
.metricbox .note {font-size:11px;color:#687e89;}
.sectionlabel {font-size:20px;font-weight:700;color:#16365c;margin:5px 0 2px;border-left:4px solid #2864ab;padding-left:10px;}
.subtext {font-size:12px;color:#5e7480;margin-bottom:10px;}
.feeditem {background:#fff;border:1px solid #d5dfea;border-radius:5px;padding:12px 14px;margin-bottom:8px;}
.feeditem strong {color:#173441;font-size:14px;}
.feeditem small {display:block;color:#647a86;font-size:11px;margin-top:3px;}
.pill {display:inline-block;border-radius:20px;padding:3px 9px;font-size:10px;font-weight:700;background:#fff0df;color:#a14c0a;}
.livepill {background:#dcf4ec;color:#176448;}
.brand {font-size:22px;font-weight:800;letter-spacing:-1px;color:#163d70;}
.brandnote {font-size:11px;color:#536b85;letter-spacing:1px;margin-bottom:18px;}
[data-testid="stVerticalBlockBorderWrapper"] {border-color:#d4deea;}
</style>
""", unsafe_allow_html=True)


@st.cache_data(ttl=900, show_spinner=False)
def cached_firms(key, bounds, days):
    return fetch_firms(key, bounds, days)


def focus_observation(lat, lon, observed):
    st.session_state["selected_hotspot"] = (lat, lon, observed)
    st.session_state["sentinel_loaded"] = f"{lat}|{lon}|{observed}"
    st.session_state["last_hotspot_click"] = None
    st.session_state["map_epoch"] = st.session_state.get("map_epoch", 0) + 1


def toggle_alert_sort():
    st.session_state["alert_sort"] = (
        "latest" if st.session_state.get("alert_sort", "latest") == "nearby" else "nearby"
    )


with st.sidebar:
    st.markdown('<div class="brand"><span class="service-mark"></span> FireScope</div><div class="brandnote">산림재난 위성정보</div>', unsafe_allow_html=True)
    st.subheader("조회 설정")
    mode = st.radio("데이터 모드", ["NASA 실측", "저장된 관측", "화면 예시"], horizontal=False, key="data_mode")
    snapshots = sorted(Path("data").glob("*/metadata.json"), reverse=True)
    selected_snapshot = None
    if mode == "저장된 관측" and snapshots:
        selected_snapshot = st.selectbox("수집 기록", snapshots, format_func=lambda p: p.parent.name)
        snapshot_meta = json.loads(selected_snapshot.read_text(encoding="utf-8"))
        region, days = snapshot_meta["region"], snapshot_meta["days"]
        st.caption(f"{region} · {days}일 조회 · {snapshot_meta['collected_utc']} UTC 수집")
    else:
        region = st.selectbox("관심 지역", list(REGIONS), key="region_select")
        days = st.radio("조회 기간", [1, 3, 7, 10], index=1, horizontal=True, format_func=lambda x: f"{x}일")
    if st.button("데이터 새로고침", use_container_width=True):
        cached_firms.clear()
    st.divider()
    st.caption("데이터 출처")
    st.markdown("[NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/) · VIIRS NOAA-20")
    st.caption("지도 배경 © OpenStreetMap contributors")
    st.caption("위성 관측 시각은 한국 시간으로 표시합니다.")

origin = browser_location()
bounds = REGIONS[region]
frame = pd.DataFrame()
error = None
if mode == "화면 예시":
    frame = sample_observations(bounds, days)
elif mode == "저장된 관측":
    if selected_snapshot is None:
        error = "저장된 관측 기록이 없습니다. collect.py로 데이터를 수집하세요."
    elif snapshot_meta["observation_count"]:
        raw = pd.read_csv(selected_snapshot.parent / "observations.csv", encoding="utf-8-sig")
        if not raw.empty:
            frame = prepare_observations(raw)
else:
    key = os.getenv("FIRMS_MAP_KEY", "").strip()
    try:
        with st.spinner("NASA FIRMS 데이터를 불러오는 중입니다."):
            frame = cached_firms(key, bounds, days)
    except FirmsError as exc:
        error = str(exc)

frame = filter_korean_observations(frame)

st.markdown("""
<div class="hero">
  <div class="servicebar"><span class="service-mark" aria-hidden="true"></span><span class="service-name">FireScope</span><span class="service-desc">산림재난 위성정보 서비스</span></div>
  <div class="eyebrow">산림재난 모니터링</div>
  <h1>대한민국 산불 실시간 모니터링</h1>
  <p>위성 열 이상 관측을 지도와 시간 흐름으로 살펴봅니다.</p>
  <p class="hero-note">⚠️ 위성은 해당 지역을 통과할 때 관측하므로, 최신 관측 시각이 현재보다 수 시간 이상 이전일 수 있습니다.</p>
</div>
""", unsafe_allow_html=True)

if mode == "화면 예시":
    st.info("화면 예시 모드입니다. 표시된 좌표와 수치는 가상 데이터입니다.")
elif mode == "저장된 관측" and selected_snapshot:
    st.info(f"저장된 NASA 관측 기록입니다. 수집 시각은 {snapshot_meta['collected_utc']} UTC입니다.")
if error:
    st.error(error)
    st.caption("프로젝트의 .env 파일에 FIRMS_MAP_KEY를 설정하거나 API 연결 상태를 확인하세요.")

if not origin:
    st.session_state["alert_sort"] = "latest"

if not frame.empty and "frp" in frame:
    high_frp = frame.loc[frame["frp"] >= RED_FRP_THRESHOLD].sort_values("observed_kst", ascending=False).reset_index(drop=True)
    if not high_frp.empty:
        st.markdown('<div class="sectionlabel">주의 지점</div>', unsafe_allow_html=True)
        nearby = st.session_state.get("alert_sort", "latest") == "nearby" and bool(origin)
        description, sort_control = st.columns([5, 1], vertical_alignment="center")
        description.caption(f"한국 내 FRP {RED_FRP_THRESHOLD:.1f} MW 이상을 기준으로 표시합니다. · {len(high_frp)}개 관측")
        sort_control.button("내 위치 기준" if nearby else "최신기준", on_click=toggle_alert_sort,
                            disabled=not bool(origin), key="alert_sort_toggle", use_container_width=True,
                            help="페이지의 위치 공유 요청을 허용하면 거리순으로 전환할 수 있습니다.")
        if nearby:
            high_frp["distance_km"] = [distance_km(*origin, lat, lon)
                                       for lat, lon in zip(high_frp["latitude"], high_frp["longitude"])]
            high_frp = high_frp.sort_values("distance_km", kind="stable").reset_index(drop=True)
        slides, observations = [], {}
        for _, observation in high_frp.iterrows():
            lat, lon = float(observation["latitude"]), float(observation["longitude"])
            observed = observation["observed_utc"].isoformat()
            identifier = f"{lat:.6f}|{lon:.6f}|{observed}|{observation['satellite']}"
            observations[identifier] = (lat, lon, observed)
            distance = f' · 내 위치에서 {observation["distance_km"]:.1f}km' if nearby else ""
            prefix = "가상 예시 · " if mode == "화면 예시" else ""
            slides.append({
                "id": identifier, "district": str(observation["district"]),
                "detail": f'{prefix}FRP {observation["frp"]:.1f} MW · {observation["observed_kst"]:%m.%d %H:%M} KST{distance}',
                "coords": f"{lat:.5f}, {lon:.5f}",
            })
        selected_card = observation_carousel(slides)
        if selected_card in observations:
            focus_observation(*observations[selected_card])
        st.caption("열 이상 관측에 따른 임시 경보입니다. 실제 산불 여부는 현장 확인이 필요합니다.")

count = len(frame)
latest = frame["observed_kst"].max().strftime("%m.%d %H:%M") if count else "—"
max_frp = f'{frame["frp"].max():.1f}' if count and frame["frp"].notna().any() else "—"
metrics = [
    ("열 이상 감지 지점", f"{count:,}" if not error else "—", f"조회 기간 {days}일"),
    ("최근 관측", latest, "한국 시간 기준"),
    ("최대 복사열 출력", f"{max_frp} MW" if max_frp != "—" else "—", "FRP 관측값"),
    ("조회 영역", region, "설정된 위경도 범위"),
]
cards = "".join(
    f'<div class="metricbox"><div class="label">{html.escape(str(label))}</div><div class="value">{html.escape(str(value))}</div><div class="note">{html.escape(str(note))}</div></div>'
    for label, value, note in metrics
)
st.markdown(f'<div class="metricgrid">{cards}</div>', unsafe_allow_html=True)

st.write("")
map_context = (region, mode, str(selected_snapshot))
if st.session_state.get("map_context") != map_context:
    st.session_state["map_context"] = map_context
    st.session_state["selected_hotspot"] = None
    st.session_state["last_hotspot_click"] = None
    st.session_state["map_epoch"] = st.session_state.get("map_epoch", 0) + 1

if st.session_state.get("selected_hotspot"):
    if st.button("지도 확대 초기화"):
        st.session_state["selected_hotspot"] = None
        st.session_state["last_hotspot_click"] = None
        st.session_state["map_epoch"] += 1

map_col, feed_col = st.columns([2.25, 1], gap="large")
with map_col:
    st.markdown('<div class="sectionlabel">관측 위치 지도</div><div class="subtext">원형 표시는 위성이 감지한 열 이상 지점입니다.</div>', unsafe_allow_html=True)
    south, west, north, east = bounds[1], bounds[0], bounds[3], bounds[2]
    selected = st.session_state.get("selected_hotspot")
    map_view = folium.Map(
        location=list(selected[:2]) if selected else [(south+north)/2, (west+east)/2],
        tiles="OpenStreetMap", zoom_start=FOCUSED_MAP_ZOOM if selected else 7, control_scale=True,
    )
    if selected:
        lat, lon = selected[:2]
        folium.Circle(
            location=[lat, lon], radius=250,
            color="#087f75", fill=True, fill_opacity=0.08, interactive=False,
        ).add_to(map_view)
    else:
        map_view.fit_bounds([[south, west], [north, east]], padding=(20, 20))
    if count:
        for _, row in frame.iterrows():
            frp = row["frp"]
            color = "#d94c32" if pd.notna(frp) and frp >= RED_FRP_THRESHOLD else "#e99335"
            frp_label = f"{frp:.1f} MW" if pd.notna(frp) else "정보 없음"
            popup = f'{row["observed_kst"]:%Y-%m-%d %H:%M} KST<br>FRP {frp_label}<br>{row["latitude"]:.3f}, {row["longitude"]:.3f}'
            folium.CircleMarker(
                [row["latitude"], row["longitude"]], radius=6, color=color,
                fill=True, fill_color=color, fill_opacity=0.8, weight=1.5,
                popup=folium.Popup(popup, max_width=240),
            ).add_to(map_view)
    interaction = st_folium(
        map_view, height=480, use_container_width=True,
        center=(selected[0], selected[1]) if selected else None,
        zoom=FOCUSED_MAP_ZOOM if selected else None,
        returned_objects=["last_object_clicked", "last_object_clicked_count"],
        key=f"map-{st.session_state['map_epoch']}",
    )
    clicked = (interaction or {}).get("last_object_clicked")
    if clicked and count:
        signature = (clicked.get("lat"), clicked.get("lng"), (interaction or {}).get("last_object_clicked_count"))
        if signature != st.session_state.get("last_hotspot_click"):
            st.session_state["last_hotspot_click"] = signature
            if signature[0] is not None and signature[1] is not None:
                nearest = ((frame["latitude"] - signature[0]) ** 2 +
                           ((frame["longitude"] - signature[1]) * 0.8) ** 2).idxmin()
                row = frame.loc[nearest]
                st.session_state["selected_hotspot"] = (
                    float(row["latitude"]), float(row["longitude"]), row["observed_utc"].isoformat()
                )
                st.session_state["map_epoch"] += 1
                st.rerun()
    st.caption(f"● 주황색 FRP {RED_FRP_THRESHOLD:.1f} MW 미만 또는 미상    ● 적색 FRP {RED_FRP_THRESHOLD:.1f} MW 이상 · 임시 표시 기준입니다.")

with feed_col:
    st.markdown('<div class="sectionlabel">최근 관측 기록</div><div class="subtext">최신 관측 순서로 표시합니다.</div>', unsafe_allow_html=True)
    if not count:
        st.info("표시할 관측 기록이 없습니다." if not error else "데이터 연결 후 기록을 표시합니다.")
    else:
        for _, row in frame.head(7).iterrows():
            frp_label = f'{row["frp"]:.1f} MW' if pd.notna(row["frp"]) else "정보 없음"
            satellite = html.escape(str(row["satellite"]))
            st.markdown(
                f'<div class="feeditem"><strong>{row["latitude"]:.3f}°, {row["longitude"]:.3f}°</strong> '
                f'<span class="pill">{frp_label}</span><small>{row["observed_kst"]:%m.%d %H:%M} KST · {satellite}</small></div>',
                unsafe_allow_html=True,
            )

render_comparison(st.session_state.get("selected_hotspot"), mode)
render_timeline(frame, region, mode, days, cached_firms)
st.divider()
render_alerts()
st.divider()
if count:
    export = frame[["latitude", "longitude", "observed_kst", "frp", "confidence", "satellite"]].copy()
    export["observed_kst"] = export["observed_kst"].astype(str)
    st.download_button("관측 기록 CSV 다운로드", export.to_csv(index=False).encode("utf-8-sig"), "firescope_observations.csv", "text/csv")

with st.expander("데이터 해석과 서비스 범위"):
    st.write("FIRMS 열 이상 지점에는 산불 이외의 열원도 포함될 수 있습니다. 한 화재가 여러 지점으로 관측될 수 있으며 지점 수는 산불 건수나 피해 면적을 뜻하지 않습니다.")
    st.write("지역은 행정 경계가 아닌 사각형 위경도 범위입니다. 위성 관측에는 구름과 관측 시점에 따른 한계가 있습니다. 현장 확인이 필요합니다.")
    st.write("Sentinel-2 비교는 선택한 열감지 시각을 기준으로 합니다. 영상 변화에는 계절이나 벌채의 영향도 포함될 수 있습니다.")
