# 🌍 《TERRA SCALE》 — Multi-Scale Asset & Spherical GIS Pipeline PoC

본 저장소는 1인칭 다중 스케일(`1.7m ~ 1.6mm`) 구형 행성 생태 탐험 샌드박스 **《TERRA SCALE》** 본 개발 착수 전 수행한 **오프라인 에셋 정규화 및 구면 GIS 지형 데이터 파이프라인 기술 검증(PoC)** 프로젝트입니다.

- **라이브 데모 1 — GitHub Pages (외부 AI·크롤러 제한 없는 권장 링크):** [https://adamatia-labs.github.io/terra-scale-modelling/](https://adamatia-labs.github.io/terra-scale-modelling/)
- **라이브 데모 2 — GCP Spark Free Tier:** [https://terra-scale-modelling.web.app](https://terra-scale-modelling.web.app)
- **AI·크롤러 전용 요약 텍스트 (`llms.txt`):** [https://adamatia-labs.github.io/terra-scale-modelling/llms.txt](https://adamatia-labs.github.io/terra-scale-modelling/llms.txt)
- **기획·기술 기준 문서:** [`docs/08_asset_data_pipeline_spec.md`](docs/08_asset_data_pipeline_spec.md), [`docs/02_technical_tdd.md`](docs/02_technical_tdd.md)
- **상업 라이선스 감사 및 데이터 출처:** [`CREDITS.md`](CREDITS.md) (`100% CC0-1.0 / Public Domain`)

---

## 핵심 검증 항목 및 달성 지표

1. **외부 박물관 3D 생물 스캔 자동 정규화 (`scripts/process_creatures.py`, Blender 5.3 Headless)**
   - **Smithsonian 국립자연사박물관(NMNH) Open Access 3D (`CC0-1.0`)** 15만 폴리곤 포토그래메트리 실스캔 3종 반입:
     - `CR_08` 왕게과(*Lithodidae*): `150,000 → 13,950 tris` (`-90.7%`) · 목표 `0.600000 m` (오차 `0.00000%`)
     - `CR_14` 금속 딱정벌레(*Psalidognathus superbus*): `149,999 → 5,580 tris` (`-96.3%`) · 목표 `0.007000 m` (`7.0 mm`, 오차 `0.00001%`) · `ARCH_02` 다리 소켓 6개(`Socket_Leg_L1~L3, R1~R3`) 자동 추출
     - `CR_02` 비단벌레류 미시 표본(*Julodis* sp.): `140,100 → 2,325 tris` (`-98.3%`) · 목표 `0.001800 m` (`1.8 mm`, 오차 `0.00000%`) · `ARCH_02` 다리 소켓 6개 자동 추출
   - 3D PCA 기반 직립 정렬(`Z = 0` 하단 중앙 피벗, `+Y` 정면 축) 및 `2048×2048` 박물관 UV/머티리얼 100% 보존.

2. **실측 위성·해양 수심 GeoTIFF 수계 보정 및 4대 바이옴 웨이트맵 (`scripts/process_terrain.py`)**
   - **NASA SRTM + USGS GMTED + NOAA ETOPO1** 통합 `512×512` `int16` GeoTIFF (후지산 `+3,719m` · 후지 5호 · 스루가만 심해 해구 `-1,642m`).
   - SRTM 레이더 반사 평탄 호수면 자동 탐지 및 수조 복원(최대 `-20.17 m`), Priority-Flood + D8 유량 누적 기반 실제 하천 역류 구간 제거(`97건 → 0건`).
   - 고도 기온 체감률(`-0.65°C / 100m`), 경사각, 수분 흐름 기반 4대 바이옴(`R` 온대림 · `G` 건조 화산/사막 · `B` 고산/북극 설원 · `A` 해안/심해) `RGBA uint8` 스플랫맵 생성 및 디스크 재로드 전수 검사(**`262,144 / 262,144` 픽셀 `R+G+B+A == 255`, 오차 픽셀 `0개`**).

3. **구면(`R = 300m` QuadSphere) 다중 스케일 뷰어 및 부동소수점 지터 방지 (`Vite + Three.js`)**
   - 마우스 휠 / 슬라이더 기반 `N1(1.7m)` → `N3(3.2cm)` → `N4(8mm)` → `N5(1.6mm)` 연속 스케일 다이빙 + 동적 `Near Clip`(`50mm → 0.08mm`) 및 `logarithmicDepthBuffer` 적용(전 노치 클리핑 `0%`).
   - **Camera-Relative Rendering(CPU `Float64` 원점 상대 변환) ON/OFF 실시간 토글:** `1.6mm` 초접사에서 월드 원점 `Float32`(`R=300m`, `1 ULP = 0.0305 mm`, `~17 px` 버텍스 떨림) 대비 상대 원점 재정렬(`1 ULP = 0.23 nm`, `Jitter 0 px`) 효과를 실시간 비교.

---

## 로컬 실행 방법

### 1) 웹 인스펙터 바로 실행 (전처리 산출물 `public/processed/` 포함)
```bash
npm install
npm run dev
```

### 2) 원천 오픈 데이터 다운로드부터 전처리 파이프라인 전체 재실행 (Python 3.11+ & Blender 4.x/5.x)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install numpy scipy trimesh pillow rasterio tifffile

python scripts/fetch_real_open_datasets.py   # Smithsonian CC0 3D + SRTM/ETOPO1 GeoTIFF 다운로드
python scripts/prepare_real_terrain.py       # 실측 호수·D8 하천망 추출
python scripts/process_creatures.py          # Blender 헤드리스 정규화·감축·소켓 추출
python scripts/process_terrain.py            # 수계 보정 및 합=255 바이옴 웨이트맵 생성
python scripts/check_license.py              # 상업 라이선스 자동 검수 및 CREDITS.md 갱신
```

---

## GCP 무료 티어 배포 (Firebase Hosting Spark / Cloud Run Always-Free)

- **GCP Firebase Hosting (Spark No-Cost Plan, 과금 카드 불필요 · 하드 캡 \$0):**
  ```bash
  npm run build
  firebase deploy --only hosting
  ```
- **GCP Cloud Run (Always-Free Tier `us-central1`, `min-instances=0`):**
  ```bash
  bash deploy/deploy_gcp_cloud_run_free.sh <GCP_PROJECT_ID>
  ```
