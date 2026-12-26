import html
import json
import math
import os
from pathlib import Path

import folium
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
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
from observation_timeline import observation_timeline
from snapshot_store import load_fresh_api_cache, save_api_cache

RED_FRP_THRESHOLD = 9.0
FOCUSED_MAP_ZOOM = 14
KOREA_MAP_BOUNDS = [[33.0, 124.5], [38.7, 132.0]]
NEARBY_MERGE_METERS = 2000 * 0.3048

load_dotenv()
try:
    for secret_name, secret_value in st.secrets.items():
        os.environ.setdefault(secret_name, str(secret_value))
except st.errors.StreamlitSecretNotFoundError:
    pass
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
[class*="st-key-feed-card-"] button {width:100%;height:auto;min-height:66px;justify-content:flex-start;text-align:left;white-space:normal;border:1px solid #d5dfea;border-left:4px solid #2864ab;border-radius:5px;background:#fff;color:#173441;padding:10px 13px;line-height:1.45;}
[class*="st-key-feed-card-"] button:hover {border-color:#2864ab;background:#f0f5fc;color:#173441;}
.pill {display:inline-block;border-radius:20px;padding:3px 9px;font-size:10px;font-weight:700;background:#fff0df;color:#a14c0a;}
.livepill {background:#dcf4ec;color:#176448;}
.brand {font-size:22px;font-weight:800;letter-spacing:-1px;color:#163d70;}
.brandnote {font-size:11px;color:#536b85;letter-spacing:1px;margin-bottom:18px;}
[data-testid="stVerticalBlockBorderWrapper"] {border-color:#d4deea;}
</style>
""", unsafe_allow_html=True)


@st.cache_data(ttl=900, show_spinner=False)
def cached_firms(key, bounds, days, region, source="VIIRS_NOAA21_NRT"):
    persisted = load_fresh_api_cache(region, days, source)
    if persisted is not None:
        return persisted[0]
    frame = fetch_firms(key, bounds, days, source)
    save_api_cache(frame, region, bounds, days, source)
    return frame


def snapshot_label(metadata_path):
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if metadata.get("label"):
        return metadata["label"]
    return metadata_path.parent.name


def focus_observation(lat, lon, observed):
    st.session_state["selected_hotspot"] = (lat, lon, observed)
    st.session_state["timeline_capture_id"] = pd.Timestamp(observed).floor("30min").isoformat()
    st.session_state["sentinel_loaded"] = f"{lat}|{lon}|{observed}"
    st.session_state["last_hotspot_click"] = None
    st.session_state["map_epoch"] = st.session_state.get("map_epoch", 0) + 1


def toggle_alert_sort():
    st.session_state["alert_sort"] = (
        "latest" if st.session_state.get("alert_sort", "latest") == "nearby" else "nearby"
    )


def merge_nearby_records(records, radius_m=NEARBY_MERGE_METERS):
    """Merge nearby points from one capture pass, keeping the highest FRP."""
    if not records:
        return []
    if len(records) == 1:
        record = records[0].copy()
        record["merged_count"] = 1
        return [record]
    parents = list(range(len(records)))

    def find(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(first, second):
        first_root, second_root = find(first), find(second)
        if first_root != second_root:
            parents[second_root] = first_root

    for first in range(len(records)):
        lat1, lon1 = records[first]["latitude"], records[first]["longitude"]
        for second in range(first + 1, len(records)):
            lat2, lon2 = records[second]["latitude"], records[second]["longitude"]
            mean_lat = math.radians((lat1 + lat2) / 2)
            dy = math.radians(lat2 - lat1) * 6_371_000
            dx = math.radians(lon2 - lon1) * math.cos(mean_lat) * 6_371_000
            if dx * dx + dy * dy <= radius_m * radius_m:
                union(first, second)

    groups = {}
    for index, record in enumerate(records):
        groups.setdefault(find(index), []).append(record)
    merged = []
    for group in groups.values():
        representative = max(group, key=lambda item: item["frp"] if pd.notna(item["frp"]) else float("-inf")).copy()
        representative["merged_count"] = len(group)
        merged.append(representative)
    return sorted(merged, key=lambda item: item["observed_kst"], reverse=True)


def nearby_capture_count(frame, latitude, longitude, radius_m=NEARBY_MERGE_METERS):
    """Count distinct 30-minute captures within the nearby-point merge radius."""
    if frame.empty:
        return 0
    mean_lat = math.radians(latitude)
    dy = (frame["latitude"] - latitude) * (math.pi / 180) * 6_371_000
    dx = (frame["longitude"] - longitude) * (math.pi / 180) * 6_371_000 * math.cos(mean_lat)
    nearby = frame.loc[(dx * dx + dy * dy) <= radius_m * radius_m, "observed_utc"]
    return int(nearby.dt.floor("30min").nunique())


with st.sidebar:
    st.markdown('<div class="brand"><span class="service-mark"></span> FireScope</div><div class="brandnote">산림재난 위성정보</div>', unsafe_allow_html=True)
    st.subheader("조회 설정")
    default_mode = 0 if os.getenv("FIRMS_MAP_KEY", "").strip() else 2
    mode = st.radio("데이터 모드", ["NASA 실측", "저장된 관측", "화면 예시"],
                    index=default_mode, horizontal=False, key="data_mode")
    snapshots = sorted(Path("data").glob("*/metadata.json"), reverse=True)
    selected_snapshot = None
    if mode == "저장된 관측" and snapshots:
        selected_snapshot = st.selectbox("수집 기록", snapshots, format_func=snapshot_label)
        snapshot_meta = json.loads(selected_snapshot.read_text(encoding="utf-8"))
        region, days = snapshot_meta["region"], snapshot_meta["days"]
        kind = "API 캐시" if snapshot_meta.get("storage_type") == "api_cache" else "수집 기록"
        collected = pd.Timestamp(snapshot_meta["collected_utc"]).tz_convert("Asia/Seoul")
        st.caption(f"{kind} · {region} · {days}일 조회 · {collected:%Y-%m-%d %H:%M} KST 저장")
    else:
        region = st.selectbox("관심 지역", list(REGIONS), key="region_select")
        days = st.radio("조회 기간", [1, 3, 7, 10], index=3, horizontal=True,
                        format_func=lambda x: f"{x}일", key="query_days")
    if st.button("데이터 새로고침", use_container_width=True):
        cached_firms.clear()
    st.divider()
    st.caption("데이터 출처")
    st.markdown("[NASA FIRMS](https://firms.modaps.eosdis.nasa.gov/) · VIIRS NOAA-21")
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
            frame = cached_firms(key, bounds, days, region)
    except FirmsError as exc:
        error = str(exc)

frame = filter_korean_observations(frame)

st.markdown("""
<div class="hero">
  <div class="servicebar"><span class="service-mark" aria-hidden="true"></span><span class="service-name">FireScope</span><span class="service-desc">산림재난 위성정보 서비스</span></div>
  <div class="eyebrow">산림재난 위성 관측 검토</div>
  <h1>위성 열 이상 관측 검토</h1>
  <p>NOAA-21 관측과 공식 산불 기록을 대조해 확인이 필요한 지점을 살펴봅니다.</p>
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

count = len(frame)
latest = frame["observed_kst"].max().strftime("%m.%d %H:%M") if count else "—"
max_frp = f'{frame["frp"].max():.1f}' if count and frame["frp"].notna().any() else "—"
if count:
    age = pd.Timestamp.now(tz="Asia/Seoul") - frame["observed_kst"].max()
    age_minutes = max(0, int(age.total_seconds() // 60))
    age_label = f"{age_minutes // 60}시간 {age_minutes % 60}분" if age_minutes >= 60 else f"{age_minutes}분"
else:
    age_label = "—"
metrics = [
    ("열 이상 감지 지점", f"{count:,}" if not error else "—", f"조회 기간 {days}일"),
    ("최근 관측", latest, "한국 시간 기준"),
    ("최대 복사열 출력", f"{max_frp} MW" if max_frp != "—" else "—", "FRP 관측값"),
    ("최근 관측 경과", age_label, "관측 시각 기준 · 실시간 아님"),
]
cards = "".join(
    f'<div class="metricbox"><div class="label">{html.escape(str(label))}</div><div class="value">{html.escape(str(value))}</div><div class="note">{html.escape(str(note))}</div></div>'
    for label, value, note in metrics
)
st.markdown(f'<div class="metricgrid">{cards}</div>', unsafe_allow_html=True)
st.caption(f"조회 기간({days}일) 간 위성 열 이상 관측을 표시합니다. 산불 확정 정보가 아니며 현장 확인이 필요합니다.")
if not origin:
    st.session_state["alert_sort"] = "latest"

if not frame.empty and "frp" in frame:
    high_frp = frame.loc[frame["frp"] >= RED_FRP_THRESHOLD].sort_values("observed_kst", ascending=False).reset_index(drop=True)
    if not high_frp.empty:
        st.markdown('<div class="sectionlabel">확인 필요 관측</div>', unsafe_allow_html=True)
        nearby = st.session_state.get("alert_sort", "latest") == "nearby" and bool(origin)
        description, sort_control = st.columns([5, 1], vertical_alignment="center")
        description.caption(f"FRP {RED_FRP_THRESHOLD:.1f} MW 이상을 모아 표시합니다. 이 값은 산불 판정·위험도 기준이 아닙니다. · {len(high_frp)}개 관측")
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
            repeat_count = nearby_capture_count(frame, lat, lon)
            identifier = f"{lat:.6f}|{lon:.6f}|{observed}|{observation['satellite']}"
            observations[identifier] = (lat, lon, observed)
            distance = f' · 내 위치에서 {observation["distance_km"]:.1f}km' if nearby else ""
            prefix = "가상 예시 · " if mode == "화면 예시" else ""
            slides.append({
                "id": identifier, "district": str(observation["district"]),
                "detail": f'{prefix}FRP {observation["frp"]:.1f} MW · {observation["observed_kst"]:%m.%d %H:%M} KST · 조회 내 610m 이내 {repeat_count}회 감지{distance}',
                "coords": f"{lat:.5f}, {lon:.5f}",
            })
        selected_card = observation_carousel(slides)
        if selected_card in observations:
            focus_observation(*observations[selected_card])

st.write("")
map_context = (region, mode, str(selected_snapshot))
if st.session_state.get("map_context") != map_context:
    st.session_state["map_context"] = map_context
    st.session_state["selected_hotspot"] = None
    st.session_state["last_hotspot_click"] = None
    st.session_state.pop("timeline_capture_id", None)
    st.session_state["map_epoch"] = st.session_state.get("map_epoch", 0) + 1

map_col, feed_col = st.columns([2.25, 1], gap="large")
with map_col:
    st.markdown('<div class="sectionlabel">관측 위치 지도</div>', unsafe_allow_html=True)
    st.markdown('<div class="subtext">촬영 시점을 선택하면 해당 시점의 관측 위치를 표시합니다.</div>', unsafe_allow_html=True)
    if count:
        frame = frame.copy()
        frame["capture_bucket"] = frame["observed_utc"].dt.floor("30min")
        capture_times = sorted(frame["capture_bucket"].drop_duplicates().tolist())[-10:]
        point_count = len(capture_times)
        timeline_points = []
        for capture_time in capture_times:
            pass_frame = frame[frame["capture_bucket"] == capture_time]
            latest_row = pass_frame.loc[pass_frame["observed_utc"].idxmax()]
            time_counts = pass_frame["observed_kst"].value_counts()
            most_common = time_counts[time_counts == time_counts.max()].index.min()
            timeline_points.append({
                "id": capture_time.isoformat(),
                "time": most_common.strftime("%m.%d %H:%M"),
                "frp": f"{latest_row['frp']:.1f}" if pd.notna(latest_row["frp"]) else "—",
            })
        capture_ids = [point["id"] for point in timeline_points]
        saved_capture_id = st.session_state.get("timeline_capture_id")
        default_timeline_index = capture_ids.index(saved_capture_id) if saved_capture_id in capture_ids else point_count - 1
        selected_timeline_index = observation_timeline(timeline_points, default_timeline_index)
        timeline_selection = timeline_points[selected_timeline_index]
        current_capture_id = timeline_selection["id"]
        if st.session_state.get("timeline_capture_id") != current_capture_id:
            st.session_state["selected_hotspot"] = None
            st.session_state["last_hotspot_click"] = None
            st.session_state["map_epoch"] = st.session_state.get("map_epoch", 0) + 1
        st.session_state["timeline_capture_id"] = current_capture_id
        capture_time = pd.Timestamp(current_capture_id)
        capture_frame = frame[frame["capture_bucket"] == capture_time].copy()
    else:
        st.info("시간순으로 선택할 관측 기록이 없습니다.")
        capture_frame = frame
    selected = st.session_state.get("selected_hotspot")
    map_view = folium.Map(
        location=list(selected[:2]) if selected else [35.9, 127.8],
        tiles="OpenStreetMap", zoom_start=FOCUSED_MAP_ZOOM if selected else 7, control_scale=True,
    )
    map_view.fit_bounds(KOREA_MAP_BOUNDS, padding=(20, 20))
    if selected and count and pd.Timestamp(selected[2]).floor("30min") == capture_time:
        lat, lon = selected[:2]
        folium.Circle(
            location=[lat, lon], radius=250,
            color="#087f75", fill=True, fill_opacity=0.08, interactive=False,
        ).add_to(map_view)
    if not capture_frame.empty:
        for _, row in capture_frame.iterrows():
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
    if clicked and not capture_frame.empty:
        signature = (clicked.get("lat"), clicked.get("lng"), (interaction or {}).get("last_object_clicked_count"))
        if signature != st.session_state.get("last_hotspot_click"):
            st.session_state["last_hotspot_click"] = signature
            if signature[0] is not None and signature[1] is not None:
                nearest = ((capture_frame["latitude"] - signature[0]) ** 2 +
                           ((capture_frame["longitude"] - signature[1]) * 0.8) ** 2).idxmin()
                row = capture_frame.loc[nearest]
                st.session_state["selected_hotspot"] = (
                    float(row["latitude"]), float(row["longitude"]), row["observed_utc"].isoformat()
                )
                st.session_state["timeline_capture_id"] = row["observed_utc"].floor("30min").isoformat()
                st.session_state["map_epoch"] += 1
                st.rerun()
    st.caption(f"● 주황색 FRP {RED_FRP_THRESHOLD:.1f} MW 미만 또는 미상    ● 적색 FRP {RED_FRP_THRESHOLD:.1f} MW 이상 · 색은 표시 구분이며 산불 판정이 아닙니다.")

with feed_col:
    selected_time_label = timeline_selection["time"] if count else "—"
    st.markdown(f'<div class="sectionlabel">최근 관측 기록</div><div class="subtext">{selected_time_label} 촬영 · {NEARBY_MERGE_METERS:.0f}m 이내 인접 관측은 FRP 최댓값으로 통합합니다.</div>', unsafe_allow_html=True)
    if capture_frame.empty:
        st.info("표시할 관측 기록이 없습니다." if not error else "데이터 연결 후 기록을 표시합니다.")
    else:
        recent_records = merge_nearby_records(capture_frame.to_dict("records"))
        recent_records.sort(key=lambda row: row["frp"] if pd.notna(row["frp"]) else float("-inf"), reverse=True)
        for row in recent_records[:7]:
            frp_label = f'{row["frp"]:.1f} MW' if pd.notna(row["frp"]) else "정보 없음"
            satellite = html.escape(str(row["satellite"]))
            district = html.escape(str(row.get("district") or "행정구역 미상"))
            merged_note = f' · {row["merged_count"]}개 통합' if row["merged_count"] > 1 else ""
            point_id = f"{row['latitude']:.6f}|{row['longitude']:.6f}|{row['observed_utc'].isoformat()}"
            label = (
                f"**{district} · {frp_label}**"
                f"\n\n{row['latitude']:.3f}°, {row['longitude']:.3f}° · {row['observed_kst']:%m.%d %H:%M} KST · {satellite}{merged_note}"
            )
            if st.button(label, key=f"feed-card-{point_id}", use_container_width=True):
                st.session_state["selected_hotspot"] = (
                    float(row["latitude"]), float(row["longitude"]), row["observed_utc"].isoformat()
                )
                st.session_state["timeline_capture_id"] = row["observed_utc"].floor("30min").isoformat()
                st.session_state["last_hotspot_click"] = None
                st.session_state["map_epoch"] = st.session_state.get("map_epoch", 0) + 1
                st.rerun()

render_comparison(st.session_state.get("selected_hotspot"), mode)
render_timeline(frame, region, mode, days, cached_firms)
st.divider()
render_alerts()
st.divider()
if count:
    export = frame[["latitude", "longitude", "observed_kst", "frp", "confidence", "satellite"]].copy()
    export["observed_kst"] = export["observed_kst"].astype(str)
    csv_col, pdf_col = st.columns(2)
    csv_col.download_button("관측 기록 CSV 다운로드", export.to_csv(index=False).encode("utf-8-sig"), "firescope_observations.csv", "text/csv", use_container_width=True)
    with pdf_col:
        components.html("""
<button onclick="printFireScope()">PDF 출력</button>
<script>
function printFireScope() {
  const parentWindow = window.parent;
  const doc = parentWindow.document;
  let style = doc.getElementById('firescope-print-style');
  if (!style) {
    style = doc.createElement('style');
    style.id = 'firescope-print-style';
    style.textContent = `
      @page { size: A4 landscape; margin: 8mm; }
      @media print {
        [data-testid="stSidebar"], [data-testid="stHeader"], [data-testid="stToolbar"],
        [data-testid="stStatusWidget"], [data-testid="stDecoration"] { display: none !important; }
        [data-testid="stAppViewContainer"] { background: #fff !important; }
        .block-container { max-width: none !important; padding: 0 !important; }
        html, body { -webkit-print-color-adjust: exact !important; print-color-adjust: exact !important; }
      }
    `;
    doc.head.appendChild(style);
  }
  parentWindow.focus();
  parentWindow.print();
}
</script>
<style>
  html, body { margin:0; padding:0; height:42px; }
  button { box-sizing:border-box; width:100%; height:40px; border:1px solid #cbd7e5; border-radius:5px; background:#fff; color:#16365c; font:600 14px 'Noto Sans KR','Malgun Gothic',sans-serif; cursor:pointer; }
  button:hover { border-color:#2864ab; background:#f0f5fc; }
</style>
""", height=42, scrolling=False)
else:
    components.html("""
<button onclick="printFireScope()">PDF 출력</button>
<script>
function printFireScope() {
  const parentWindow = window.parent;
  const doc = parentWindow.document;
  let style = doc.getElementById('firescope-print-style');
  if (!style) {
    style = doc.createElement('style');
    style.id = 'firescope-print-style';
    style.textContent = '@page { size: A4 landscape; margin: 8mm; } @media print { [data-testid="stSidebar"], [data-testid="stHeader"], [data-testid="stToolbar"], [data-testid="stStatusWidget"], [data-testid="stDecoration"] { display:none !important; } [data-testid="stAppViewContainer"] { background:#fff !important; } .block-container { max-width:none !important; padding:0 !important; } html,body { -webkit-print-color-adjust:exact !important; print-color-adjust:exact !important; } }';
    doc.head.appendChild(style);
  }
  parentWindow.focus(); parentWindow.print();
}
</script>
<style>html,body{margin:0;padding:0;height:42px}button{box-sizing:border-box;width:100%;height:40px;border:1px solid #cbd7e5;border-radius:5px;background:#fff;color:#16365c;font:600 14px 'Noto Sans KR','Malgun Gothic',sans-serif;cursor:pointer}button:hover{border-color:#2864ab;background:#f0f5fc}</style>
""", height=42, scrolling=False)

with st.expander("데이터 해석과 서비스 범위"):
    st.write("FIRMS 열 이상 지점에는 산불 이외의 열원도 포함될 수 있습니다. 한 화재가 여러 지점으로 관측될 수 있으며 지점 수는 산불 건수나 피해 면적을 뜻하지 않습니다.")
    st.write("지역은 행정 경계가 아닌 사각형 위경도 범위입니다. 위성 관측에는 구름과 관측 시점에 따른 한계가 있습니다. 현장 확인이 필요합니다.")
    st.write("Sentinel-2 비교는 선택한 열감지 시각을 기준으로 합니다. 영상 변화에는 계절이나 벌채의 영향도 포함될 수 있습니다.")
