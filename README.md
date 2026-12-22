# FireScope

NASA FIRMS 위성 열 이상 관측을 지도와 시간별 기록으로 살펴보는 산불 모니터링 MVP입니다. 나라스페이스 전략기획 포트폴리오용으로 구성했습니다.

## 실행

Python 3.12 환경에서 프로젝트 폴더로 이동한 뒤 실행합니다.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp -n .env.example .env
```

`.env`에 NASA에서 발급받은 `FIRMS_MAP_KEY`를 설정합니다. 이미 이 프로젝트에 키가 설정되어 있다면 복사 명령은 건너뜁니다.

```bash
streamlit run app.py
```

기본 주소는 http://localhost:8501 입니다. 로컬 키 파일은 Git 추적에서 제외되어 있습니다.

## 데이터 수집

```bash
python collect.py --region '한반도 남부' --days 3
```

수집 결과는 `data/UTC시각/` 아래에 CSV와 메타데이터로 저장됩니다. 대시보드의 **저장된 관측**에서 다시 볼 수 있습니다. NASA 실측 모드는 조회할 때 API를 호출하며 15분간 결과를 재사용합니다. 화면 예시는 가상 데이터임을 표시합니다.

## 구현 범위

- NASA FIRMS VIIRS NOAA-20 관측 조회
- 위경도 범위와 최근 1·3·7·10일 선택
- 지도, 최근 관측, 복사열 출력(FRP), 날짜별 지점 수
- 관측 CSV 다운로드와 수집 기록 재조회
- 관심 지역 신규 열 이상 경보 및 확인 처리
- 최근 위성 관측과 산림청 산불 발생 시각 조회 및 선택 비교

지역 범위는 행정 경계가 아닌 사각형입니다. 열 이상에는 산불 이외의 열원도 포함될 수 있습니다. 한 화재가 여러 지점으로 관측될 수 있으므로 지점 수를 화재 건수로 해석하면 안 됩니다. FRP는 피해 면적이나 화재 위험 등급을 의미하지 않습니다.

Sentinel-2 전후 영상 비교와 피해 면적 추정은 후속 개발 범위입니다. 실제 재난 대응에는 관계 기관의 확인이 필요합니다.

## 조기 경보

대시보드의 **산불 조기 경보**에서 감시 지역을 선택하고 설정을 저장합니다. 처음 조회한 관측은 기준 기록으로 저장합니다. 이후 15분 간격으로 조회해 최근 6시간 내 신뢰도 보통 또는 높음인 새 관측을 경보로 기록합니다. 같은 지역에서 3km 이내, 6시간 이내에 생성한 경보는 중복을 줄이기 위해 묶습니다.

대시보드가 열려 있으면 화면의 감시 기능이 동작합니다. 화면을 닫아도 감시하려면 별도 터미널에서 다음 작업을 실행한 상태로 유지합니다.

```bash
source .venv/bin/activate
python monitor.py
```

감시 설정과 경보는 로컬 `.firescope/monitor.db`에 저장됩니다. 독립 작업은 새 경보를 터미널에도 표시합니다. 이메일이나 휴대전화 푸시 발송은 제공하지 않습니다.

FIRMS는 위성 통과와 데이터 제공 시점에 의존합니다. 15분은 서비스의 조회 주기이며 화재 발생 후 15분 내 탐지를 보장하지 않습니다. 열 이상에는 산불 이외의 열원이 포함됩니다. 경보는 현장 확인을 위한 참고 자료이며 공식 재난 경보로 사용할 수 없습니다.

## Sentinel-2 영상 비교

지도에서 열감지 점을 누르면 해당 위치로 확대하고 반경 약 250m 원을 표시합니다. 아래의 **위성영상 불러오기**를 누르면 약 2km × 2km 영역의 관측 전후 영상과 dNBR 변화를 조회합니다.

로컬 `.env`에 `COPERNICUS_CLIENT_ID`와 `COPERNICUS_CLIENT_SECRET`을 설정합니다. [Copernicus 인증 안내](https://documentation.dataspace.copernicus.eu/APIs/SentinelHub/Overview/Authentication.html)

열감지 시각 이전 60일과 이후 최대 30일에서 영상을 찾습니다. 구름과 유효하지 않은 픽셀은 변화 계산에서 제외합니다. 관측 이후 영상이 아직 없으면 전후 비교가 표시되지 않습니다. dNBR은 관측 전후의 NBR 차이이며 계절 변화나 벌채에도 영향을 받습니다.

## 산림청 발생 기록

`SAFETYDATA_API_KEY`를 설정하면 공식 산불 기록에서 행정안전부 [산불정보](https://safetydata.go.kr/disaster-data/view?dataSn=882)를 기본 조회합니다. 기간과 페이지를 선택할 수 있으며, 제공 좌표가 있으면 이를 위성영상 및 열감지 비교에 사용합니다. 산림청 통계는 출처 선택으로 계속 조회할 수 있습니다.

행안부 API는 시작일 조건과 최신순 페이지를 제공하므로, 종료일 이후 기록 수를 반영해 요청 페이지를 계산합니다. 데이터가 갱신되는 동안 페이지 경계가 달라질 수 있습니다.

최근 산불 시각 조회에서 공식 기록을 선택하면 주소를 OpenStreetMap Nominatim에 조회하고, 찾은 위치 후보에 지도와 Sentinel-2 전후 영상을 표시합니다. 주소 검색 결과는 발화 지점의 공식 좌표가 아닙니다. 지번을 찾지 못하면 읍면동 또는 시군구 수준의 위치가 표시될 수 있습니다.

위성 열감지 기록은 선택한 공식 산불의 발생 시각 전후 24시간과 추정 위치 반경 10km를 기준으로 조회합니다. NASA FIRMS의 제공 기간에 따라 NOAA-20 NRT 또는 표준 처리 자료를 사용합니다. 제공 기간 밖의 날짜는 화면에 표시합니다.

위성 기록 목록의 기본 FRP 기준은 10 MW이며 화면에서 조절할 수 있습니다. 작은 산불도 이 기준 아래일 수 있습니다. 이 기준은 목록을 줄이기 위한 설정입니다.

주소 조회는 사용자가 기록을 선택할 때 실행하며 결과를 캐시합니다. 운영 규모가 커지면 [Nominatim 이용 정책](https://operations.osmfoundation.org/policies/nominatim/)에 맞는 별도 지오코딩 서비스를 사용하세요. 검색 주소는 `NOMINATIM_SEARCH_URL`로 변경할 수 있습니다.

[공공데이터포털 산림청 산불발생통계](https://www.data.go.kr/data/3070842/openapi.do)에서 활용신청 후 발급받은 인증키를 로컬 `.env`의 `FOREST_API_KEY`에 설정합니다. NASA 키와 별도입니다. 인증키가 없으면 공식 기록 영역에 신청 링크를 표시합니다.

공식 API의 발생 시각은 한국 시간으로 해석합니다. API는 주소를 제공하므로 위성 좌표와 자동으로 같은 사건임을 판정하지 않습니다. 두 기록을 직접 선택하면 시각 차이를 볼 수 있습니다. 실제 API 응답은 인증키 발급 후 확인해야 합니다.

## 데이터 출처

- 한국 관측 필터와 시군구 주소는 [kr-admin-geojson](https://github.com/KnellBalm/kr-admin-geojson)의 `sig.geojson`을 사용합니다. 2023년 경계를 단순화한 자료로, 해안이나 행정 경계 부근의 관측은 제외되거나 인접 시군구로 표시될 수 있습니다.
- 주의 지점의 지도 확대는 중심 주변 약 500m × 500m 범위를 기준으로 합니다.
- [NASA FIRMS API 안내](https://firms.modaps.eosdis.nasa.gov/content/academy/data_api/firms_api_use.html)
- [Copernicus STAC 문서](https://documentation.dataspace.copernicus.eu/APIs/STAC.html)
- 지도 배경 © OpenStreetMap contributors

## 전략기획

[사업 기획과 검증 과제](STRATEGY.md)에서 고객, 수익모델 가설, 다음 개발 우선순위를 정리했습니다.
