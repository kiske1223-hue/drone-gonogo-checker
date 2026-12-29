import math
import requests
import streamlit as st
from streamlit_js_eval import get_geolocation

st.set_page_config(page_title="드론 비행 Go/No-Go 판독기", page_icon="🚁", layout="centered")

st.title("🚁 드론 비행 Go/No-Go 판독기")
st.caption("DJI Mini 3 Pro 기준 | API 키 없이 실시간 지자기(Kp) · 기상 · 공역 1차 체크")

# ---------------------------------------------------------
# 1. 주요 공역(관제권/비행금지) 1차 체크용 대표 좌표 (반경 km)
# ※ 실제 법적 효력은 반드시 아래 '드론원스톱'에서 최종 확인하세요.
# ---------------------------------------------------------
NO_FLY_ZONES = [
    {"name": "김해국제공항 관제권(추정 반경)", "lat": 35.1795, "lon": 128.9382, "radius_km": 9.3},
    {"name": "사천공항 관제권(추정 반경)", "lat": 35.0886, "lon": 128.0703, "radius_km": 9.3},
    {"name": "진해 해군기지/비행장 주변", "lat": 35.1411, "lon": 128.6956, "radius_km": 5.5},
    {"name": "서울 도심 비행금지구역(P-73 참고)", "lat": 37.5759, "lon": 126.9768, "radius_km": 8.3},
]

PRESET_LOCATIONS = {
    "창원 성산구 (기본)": (35.2000, 128.6800),
    "밀양": (35.5038, 128.7466),
    "직접/GPS 위치 사용": None,
}

# DJI Mini 3 Pro 기준 임계값
MAX_WIND_MS = 10.7        # 기체 최대 풍속 저항
CAUTION_WIND_MS = 7.0     # 주의 풍속


def haversine_km(lat1, lon1, lat2, lon2):
    """두 위경도 좌표 사이의 거리(km) 계산"""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def get_kp_index():
    """NOAA 실시간 지자기 Kp 지수 조회 (API 키 불필요)"""
    try:
        url = "https://services.swpc.noaa.gov/products/noaa-planetary-k-index.json"
        res = requests.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
        res.raise_for_status()
        data = res.json()
        latest = data[-1]
        # 딕셔너리 또는 리스트 형식 모두 대응
        if isinstance(latest, dict):
            kp_val = float(latest.get("Kp", 0))
            time_tag = latest.get("time_tag", "")
        else:
            kp_val = float(latest[1])
            time_tag = latest[0]
        return kp_val, time_tag
    except Exception:
        return None, None


def get_weather(lat, lon):
    """Open-Meteo 실시간 기상 정보 조회 (API 키 불필요)"""
    try:
        url = (
            f"https://api.open-meteo.com/v1/forecast?"
            f"latitude={lat}&longitude={lon}"
            f"&current=temperature_2m,precipitation,wind_speed_10m,wind_gusts_10m"
            f"&wind_speed_unit=ms&timezone=Asia%2FSeoul"
        )
        res = requests.get(url, timeout=8)
        res.raise_for_status()
        return res.json().get("current", {})
    except Exception:
        return None


# ---------------------------------------------------------
# 2. 위치 설정 (GPS 버튼 + 기본 지역)
# ---------------------------------------------------------
st.subheader("1. 위치 확인 (GPS / 지역 선택)")
loc_choice = st.radio("위치 선택 방식", list(PRESET_LOCATIONS.keys()), horizontal=True)

lat, lon = None, None
if loc_choice == "직접/GPS 위치 사용":
    st.info("브라우저에서 **위치 권한 허용**을 눌러야 현재 GPS 좌표를 불러옵니다.")
    loc = get_geolocation()
    if loc and "coords" in loc:
        lat = loc["coords"]["latitude"]
        lon = loc["coords"]["longitude"]
        st.success(f"GPS 수신 완료: 위도 `{lat:.5f}`, 경도 `{lon:.5f}`")
    else:
        st.warning("GPS 신호를 기다리는 중이거나 권한이 꺼져 있습니다. 아래에서 직접 입력할 수도 있습니다.")
        col1, col2 = st.columns(2)
        lat = col1.number_input("위도", value=35.2000, format="%.5f")
        lon = col2.number_input("경도", value=128.6800, format="%.5f")
else:
    lat, lon = PRESET_LOCATIONS[loc_choice]
    st.write(f"선택된 좌표: 위도 `{lat:.4f}`, 경도 `{lon:.4f}`")

st.divider()

# ---------------------------------------------------------
# 3. 원클릭 판독 실행
# ---------------------------------------------------------
if st.button("🚦 지금 비행 가능 여부 판독하기", type="primary", use_container_width=True):
    with st.spinner("공역 · 지자기(Kp) · 기상 데이터를 불러오는 중..."):
        kp, kp_time = get_kp_index()
        weather = get_weather(lat, lon)

    # ① 공역 1차 체크
    in_restricted = []
    for z in NO_FLY_ZONES:
        dist = haversine_km(lat, lon, z["lat"], z["lon"])
        if dist <= z["radius_km"]:
            in_restricted.append((z["name"], dist))

    # 상태 집계 (go / caution / nogo)
    status = "go"
    reasons = []

    if in_restricted:
        status = "nogo"
        for name, dist in in_restricted:
            reasons.append(f"공역 주의: **{name}** 반경 내 위치 (중심과 약 {dist:.1f}km)")

    # ② 지자기(Kp) 판독
    kp_status = "확인 불가"
    if kp is not None:
        if kp >= 5:
            status = "nogo"
            kp_status = f"🔴 위험 (Kp {kp})"
            reasons.append(f"지자기 교란 심함 (Kp {kp}) - GPS 오작동·기체 이탈 위험")
        elif kp >= 4:
            if status != "nogo":
                status = "caution"
            kp_status = f"🟡 주의 (Kp {kp})"
            reasons.append(f"지자기 약한 교란 (Kp {kp}) - 나침반/위성 수 주의")
        else:
            kp_status = f"🟢 안전 (Kp {kp})"
    else:
        reasons.append("지자기(Kp) 데이터를 일시적으로 불러오지 못했습니다.")

    # ③ 기상(풍속·돌풍·강수) 판독
    wind = weather.get("wind_speed_10m") if weather else None
    gust = weather.get("wind_gusts_10m") if weather else None
    rain = weather.get("precipitation") if weather else None
    temp = weather.get("temperature_2m") if weather else None

    if weather:
        if rain and rain > 0:
            status = "nogo"
            reasons.append(f"강수 감지 ({rain} mm) - 기체 손상 위험")
        if (wind is not None and wind >= MAX_WIND_MS) or (gust is not None and gust >= MAX_WIND_MS):
            status = "nogo"
            reasons.append(f"강풍/돌풍 초과 (풍속 {wind}m/s, 돌풍 {gust}m/s)")
        elif (wind is not None and wind >= CAUTION_WIND_MS) or (gust is not None and gust >= CAUTION_WIND_MS):
            if status != "nogo":
                status = "caution"
            reasons.append(f"바람 주의 (풍속 {wind}m/s, 돌풍 {gust}m/s)")

    # 종합 결과 배너
    if status == "go":
        st.success("## 🟢 GO — 비행 적합\n현재 지자기·기상 조건이 양호합니다. 이륙 전 아래 **드론원스톱**에서 최종 공역만 확인하세요!")
    elif status == "caution":
        st.warning("## 🟡 CAUTION — 주의 비행\n비행은 가능하나 아래 주의 사항을 꼭 확인하고 저고도·가시권 내로 비행하세요.")
    else:
        st.error("## 🔴 NO-GO — 비행 금지 권장\n현재 조건에서는 비행을 미루는 것이 안전합니다.")

    if reasons:
        st.write("**주요 판독 사유:**")
        for r in reasons:
            st.write(f"- {r}")

    # 상세 수치 카드
    c1, c2, c3 = st.columns(3)
    c1.metric("지자기 (Kp)", f"{kp}" if kp is not None else "-", delta="안전(0~3)" if (kp is not None and kp < 4) else "주의/위험")
    c2.metric("풍속 / 돌풍", f"{wind} / {gust} m/s" if wind is not None else "-")
    c3.metric("기온 / 강수", f"{temp}°C / {rain}mm" if temp is not None else "-")

    if kp_time:
        st.caption(f"지자기 기준 시각(UTC): {kp_time} | 기체 기준: DJI Mini 3 Pro (최대 풍속 저항 10.7m/s)")

# ---------------------------------------------------------
# 4. 최종 법적 공역 확인 (드론원스톱 바로가기)
# ---------------------------------------------------------
st.divider()
st.subheader("2. 최종 법적 공역 확인 (필수)")
st.write("무료 1차 체크에는 군사보호구역 등 비공개 구역이 모두 반영되지 않을 수 있습니다. 이륙 전 반드시 공식 지도에서 확인하세요.")
st.link_button("🗺️ 드론원스톱(Drone One Stop) 열기", "https://drone.onestop.go.kr/common/flightArea", use_container_width=True)
