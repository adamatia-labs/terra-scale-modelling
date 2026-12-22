# 🌍 《TERRA SCALE》 — Pre-UE5 Pipeline & Simulation Sandbox Final Verification Gate

본 저장소는 1인칭 다중 스케일(`1.7m ~ 0.2mm`) 구형 행성 생태 탐험 샌드박스 **《TERRA SCALE》**의 언리얼 엔진 5(UE5) 본 개발 이관 직전 수행한 **사전 검수 게이트(Pre-UE5 Pipeline & Simulation Sandbox, Phase 1 ~ 5)** 프로젝트입니다.

- **라이브 데모 1 — GitHub Pages (외부 AI·크롤러 제한 없는 권장 링크):** [https://adamatia-labs.github.io/terra-scale-modelling/](https://adamatia-labs.github.io/terra-scale-modelling/)
- **라이브 데모 2 — GCP Spark Free Tier:** [https://terra-scale-modelling.web.app](https://terra-scale-modelling.web.app)
- **AI·크롤러 전용 요약 텍스트 (`llms.txt`):** [https://adamatia-labs.github.io/terra-scale-modelling/llms.txt](https://adamatia-labs.github.io/terra-scale-modelling/llms.txt)
- **UE5 직결 매니페스트 (`DA_CreatureSpec`):** [`public/processed/ue5_ready/ue5_creature_manifest.json`](public/processed/ue5_ready/ue5_creature_manifest.json)
- **기획·기술 기준 문서:** [`docs/08_asset_data_pipeline_spec.md`](docs/08_asset_data_pipeline_spec.md), [`docs/02_technical_tdd.md`](docs/02_technical_tdd.md)
- **상업 라이선스 감사 및 데이터 출처:** [`CREDITS.md`](CREDITS.md) (`100% CC0-1.0 / Public Domain`)

---

## Pre-UE5 8대 정량 게이트 검증 결과 (`8/8 ALL PASS`)

| 게이트 키 | Phase | 합격 기준 (Acceptance Criteria) | 실측 결과 | 판정 |
| --- | --- | --- | --- | --- |
| `socketSymmetryPass` | Phase 1.1 | 코어 75% 반사 대칭 정렬(장축=전방축 일치) & `ARCH_02` 좌우 다리 소켓 `Z` 편차 ≤ 체고 `2.0%` | 박물관 표본 핀 자동 제거 · 3종 장축=`+Y` 일치 · 소켓 편차 `0.000%` / `0.927%` | **PASS** |
| `cubeSphereSeamPass` | Phase 1.2 | 해양성 수분 공급 보정 & 6면 `Cube-Sphere` 12개 청크 경계 고도차=`0m`, 법선 오차 `< 0.5°` | 해안 급경사 산림 우세도 `99.6%` · 780쌍 경계 `dH = 0.0 m`, `dAngle = 0.000001°` | **PASS** |
| `ue5ExportReady` | Phase 1.3 | `--target threejs \| ue5 \| both` 듀얼 익스포트 (`+X` Forward, `+Z` Up, cm 매니페스트) | `SK_CR_08/14/02_UE5.glb` 3종 + `DA_CreatureSpec` JSON 동시 생성 | **PASS** |
| `footIkSlipPass` | Phase 2.1~2.2 | 키프레임 0개 무골격 파동(`ARCH_01`) + 6족 삼각 보행 곡면(`1.5cm` 줄기·`90°` 벽·`180°` 천장) Analytic 2관절 Raycast Foot-IK (`Slip < 0.01`) | `0 Bone / 0ms CPU` 파동 셰이더 · `0°~180°` 접착 `footSlipRatio = 0.000000` | **PASS** |
| `surfaceTensionPass` | Phase 2.3 | `4.5mm` 석순 낙수 + `N6(0.2mm)` 방해석(`CaCO3`) 결정 격자 + 탄성 반발(`e=0.65`) vs `Shift` 가속 관통 | 탄성 반발 `e = 0.6500` (`We=0.45`) / `Shift` 다이빙 관통(`We=130.02`, `IOR=1.333`) | **PASS** |
| `fsmSymbiosisPass` | Phase 3 | `INT_01` 진딧물 5(`0.4mm` 감로) + 방어 개미 2(`≤4cm` 요격) + 포식자 1 + `[E]` 수지 개통 안정화 | 차단 중 포식자 접근 → `[E]` 개통 즉시 `≤4.0cm` 돌진 요격·격퇴 및 감로 수확 안정화 | **PASS** |
| `vatSwarm60FpsPass` | Phase 4 | `≤600 tris` 60프레임 `Nearest` VAT + 최대 `25,000`마리 1 DC + `Tier C ↔ B ↔ A` 무팝업 스왑 | `62 tris` 나비 VAT · `25,000`마리 `120 Avg / 106 1% Low FPS` · 스왑 오차 `0.000000 mm` | **PASS** |
| `edgeCaseCollisionPass` | Phase 5 | `EC-01`(`2cm` 틈 확대 지형 관통=`0`) & `EC-02/03`(`15km/h` 거시 생물 로컬 탑승·`S>0.05` 분리) | `penetrationDepth = 0.0 m` · 로컬 표면 보행 슬립 `0.0 mm` · `S = 0.05101` 자동 분리 | **PASS** |

---

## 로컬 실행 방법

### 1) 웹 시뮬레이션 샌드박스 바로 실행 (전처리 산출물 `public/processed/` 포함)
```bash
npm install
npm run dev
```

### 2) 오프라인 전처리 파이프라인 & 8대 정량 게이트 감사 전체 재실행 (Python 3.11+ & Blender 4.x/5.x)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install numpy scipy trimesh pillow rasterio tifffile

python scripts/fetch_real_open_datasets.py         # Smithsonian CC0 3D + SRTM/ETOPO1 GeoTIFF 다운로드
python scripts/prepare_real_terrain.py             # 실측 호수·D8 하천망 추출
python scripts/process_creatures.py --target both  # 반사 대칭·미러 소켓 보정 및 Three.js + UE5(+X/+Z) 동시 생성
python scripts/process_terrain.py                  # 해양성 수분 보정, Cube-Sphere 이음매 감사, 12바이옴·수직 앵커 추출
python scripts/bake_swarm_vat.py                   # 62-tri 60프레임 Nearest VAT 위치 오프셋 텍스처 베이킹
python scripts/check_license.py                    # 상업 라이선스 자동 검수 및 CREDITS.md 갱신
python scripts/run_pre_ue5_gate_audit.py           # Phase 1~5 8대 정량 게이트 통합 감사 (pipeline_report.json & llms.txt)
```

---

## 배포 (GitHub Pages & GCP Spark Free Tier)

- **GitHub Pages (`.github/workflows/build-verify.yml`):** `main` 브랜치 푸시 시 8대 정량 게이트 및 정적 SSG HTML 무결성을 CI에서 자동 검증한 뒤 배포합니다.
- **GCP Firebase Hosting (Spark No-Cost Plan, 과금 카드 불필요 · 하드 캡 \$0):**
  ```bash
  npm run build
  firebase deploy --only hosting --project terra-scale-modelling
  ```
