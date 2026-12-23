# 🌍 《TERRA SCALE》 — Zero-Local Stateless Cloud Specimen Factory v2.2 (4-Stage Scale & MVP 15-Specimen Edition)

본 저장소는 1인칭 구형 행성 생태 탐험 샌드박스 **《TERRA SCALE》**의 에셋·지형·시뮬레이션 파이프라인을 로컬 디스크나 Git 브랜치에 대용량 바이너리를 쌓아두지 않는 **무상태 클라우드 만물 표본 팩토리(Zero-Local Stateless Cloud Specimen Factory v2.2)** 아키텍처로 구현한 프로젝트입니다.

- **라이브 웹 샌드박스 (GitHub Pages Artifact 직배포):** [https://adamatia-labs.github.io/terra-scale-modelling/](https://adamatia-labs.github.io/terra-scale-modelling/)
- **라이브 미러 (GCP Spark Free Tier):** [https://terra-scale-modelling.web.app](https://terra-scale-modelling.web.app)
- **UE5 반입용 롤링 릴리스 번들 (`latest-specimens`):** [https://github.com/adamatia-labs/terra-scale-modelling/releases/tag/latest-specimens](https://github.com/adamatia-labs/terra-scale-modelling/releases/tag/latest-specimens)
- **AI·크롤러 전용 요약 (`llms.txt`):** [https://adamatia-labs.github.io/terra-scale-modelling/llms.txt](https://adamatia-labs.github.io/terra-scale-modelling/llms.txt)
- **실스캔 데이터 출처 및 라이선스 원장:** [`CREDITS.md`](CREDITS.md), [`config/harvest_ledger.json`](config/harvest_ledger.json)

---

## 핵심 아키텍처 및 스케일 체계 (`v2.2`)

1. **지상 4단계 고정 스케일(`Notch 1~4`) + 우클릭 광학 줌(`1.0x~2.5x`) + 성층권 지구본(`M` 키, `+15km`):**
   - `Notch 1`: `1.70 m` (`S = 1.0000`, 인간 거시 탐험 시점)
   - `Notch 2`: `18.0 cm` (`S = 0.1059`, 호랑나비·관중 고사리·수련 꽃 시점)
   - `Notch 3`: `3.5 cm` (`S = 0.0206`, 청개구리·발광 버섯·방해석·석영 결정 클러스터 시점)
   - `Notch 4`: `7.0 mm` (`S = 0.0041`, 왕개미·무당벌레·솔이끼·`6.0mm` 석순 물방울 시점 + 우클릭 `1.0x ~ 2.5x` 광학 줌)
   - 성층권 지구본 뷰(`M` 키, `+15km`): 캐릭터 스케일 노치가 아닌 별도 궤도 맵 카메라 모드로 분리.
2. **Git 대용량 바이너리 커밋 제로 (`< 2 MiB` & `0` Binary Guardrail):**
   - 모든 원천 수집(`raw_inbox`)과 전처리(`work`, `out_web`, `out_ue5`)는 실행 컨테이너 임시 경로(`/tmp/terra_factory/`)에서만 스트리밍 수행 후 휘발됩니다.
   - Git에는 소스 코드, MVP 3대 바이옴 수집 설정([`config/harvest_queries.yaml`](config/harvest_queries.yaml)), 해시 원장([`config/harvest_ledger.json`](config/harvest_ledger.json)), [`CREDITS.md`](CREDITS.md)만 추적됩니다.
   - 웹 뷰어 에셋은 **GitHub Pages Artifact**, 언리얼 엔진 5 반입용 번들(`ue5_ready_bundle.zip`, `specimen_manifest.json`)은 **GitHub Releases(`latest-specimens`)**로만 배포됩니다.
3. **수작업·절차적 도형 생성 배제 & MVP 3대 바이옴(`BM_01` · `BM_07` · `BM_09`) 100% 실스캔 도감 바인딩 (`v2.2.0`):**
   - **Poly Haven REST API:** 참나무 그루터기·풍화 수피·관중 양치식물·솔이끼·현무암 노두·습지 수생 화초 실사 포토그래메트리(glTF + PBR + `16-bit _H` 변위 맵).
   - **Smithsonian Open Access 3D & Zenodo 학술·박물관 스캔 API:** `CC0` / `CC-BY-4.0` 박물관 매크로 개미·딱정벌레·갑각류·양서류·버섯·동굴 석순(`Socket_DripTip` 자동 태깅)·방해석·석영 결정 클러스터(`3~30cm`) 실제 3D 스캔.
   - **MorphoSource / Sketchfab v3 선택적 시크릿 & 클라우드 워치 인박스 ([`scripts/cloud_inbox_connector.py`](scripts/cloud_inbox_connector.py)):** 시크릿 설정 시 보충 스캔 및 Google Drive / S3·R2 상용 Fab 스캔 스트리밍 인제스트.

---

## 11대 Pre-UE5 정량 검증 게이트 (`11/11 ALL PASS`)

| 게이트 키 | 검증 내용 | 판정 |
| --- | --- | --- |
| `sourceHarvesterPass` | MVP 3대 바이옴 15종 이상 외부 실스캔 API 스트리밍 수집, `NC`/`ND` 및 불량 스캔 격리, `CREDITS.md` 기록, Git `2MB` 초과·바이너리 `0건` | **PASS** |
| `universalSpecimenBindingPass` | `specimen_manifest.json (v2.2.0)` 전수 바인딩, GBIF·Wikidata 학명/지질 명칭 및 `Notch 1~4` 스케일 대역·광학 줌(`1.0~2.5x`) 매핑 | **PASS** |
| `opticalFocusFilterPass` | 우클릭 단일 초점 링(`1.5px`, 주변 전체 발광 금지), `Notch 1~4` 대역 컷오프, `2.5°` 4단 우선순위 스냅, `휠 클릭` Rack Focus + `1x~2.5x` 줌, 기기록 정적 식생·암석 침묵 전환(`1.0초` 응시 시에만 하단 자막) | **PASS** |
| `socketSymmetryPass` | 박물관 표본 핀 제거(5~95%), 코어 75% 복셀 반사 대칭 정렬, `--mask-folded-legs` 접힌 복부 다리 분리·클린 캡핑, 좌우 소켓 편차 `≤ 2.0%` | **PASS** |
| `cubeSphereSeamPass` | 해양성 수분 공급 보정(해안 산림 `99.6%`) 및 6면 `Cube-Sphere` 12개 경계 `dH = 0.0m`, `dAngle < 0.5°` | **PASS** |
| `footIkSlipPass` | 키프레임 0개 `ARCH_01` 무골격 파동 셰이더 + `ARCH_02` 6족 삼각 보행 곡면(`0°~180°` 천장) Raycast 2관절 Foot-IK (`Slip = 0.0`) | **PASS** |
| `surfaceTensionPass` | `Notch 4(7mm)` 시점 vs 종유석 `Socket_DripTip` `6.0mm` 물방울 웨버 수 탄성 반발(`e = 0.65`) / `Shift` 다이빙 굴절 진입(`IOR = 1.333`) | **PASS** |
| `fsmSymbiosisPass` | `INT_01` 진딧물 5(`0.4mm` 감로) + 방어 개미 2(`≤4cm` 요격) + 포식자 1 + `[E]` 수지 장애물 개통 안정화 | **PASS** |
| `vatSwarm60FpsPass` | `62 tris` 60프레임 `Nearest` VAT(`OpenEXR .exr` 포함) + `25,000`마리 단일 드로우콜 + `Tier C ↔ B ↔ A` 무팝업 스왑(`0.000mm`) | **PASS** |
| `edgeCaseCollisionPass` | `EC-01`(`7mm → 1.7m` `2cm` 틈 확대 지형 관통 `0.0m`) & `EC-02/03`(`15km/h` 거시 생물 로컬 탑승·`S > 0.05` 자동 분리) | **PASS** |
| `ue5ExportReady` | UE5 `+X/+Z` 미터 `.glb`(Interchange `×100` 대응) + 직접 센티미터 `socketsCm` + `Socket_DripTip` + `T_CR01_Butterfly_VAT_Pos.exr` + `ue5_ready_bundle.zip` + 원격 풀 검증 | **PASS** |

---

## 실행 방법

### 1) 무상태 파이프라인 로컬 드라이런 (`/tmp/terra_factory` 스트리밍 빌드)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python scripts/harvest_sources.py                       # Step 1: MVP 3대 바이옴 15종+ 실스캔 -> /tmp/terra_factory/raw_inbox
python scripts/bind_specimen_metadata.py                # Step 2: GBIF/Wikidata 학명·지질 명칭 & Notch 1~4 바인딩 (v2.2.0)
python scripts/process_terrain.py                       # Step 3a: 구면 GIS 수계·해양성 수분 보정
python scripts/bake_swarm_vat.py                        # Step 3b: 나비 60프레임 Nearest VAT (.exr + .bin) 베이킹
python scripts/process_specimens.py --mask-folded-legs  # Step 3c: Blender 실스캔 전처리, Socket_DripTip & UE5 번들 패키징
python scripts/run_pre_ue5_gate_audit.py                # Step 4: 11/11 정량 게이트 통합 감사

npm install
npm run dev    # Vite가 /tmp/terra_factory/out_web 을 무상태 브리지로 직접 서빙
```

### 2) UE5 개발 머신에서 레포 클론 없이 최신 에셋 증분 풀 (`tools/ue5_remote_pull.py`)
`tools/ue5_remote_pull.py` 단일 파일을 언리얼 프로젝트에서 실행하면 GitHub Releases(`latest-specimens`)의 `specimen_manifest.json (v2.2.0)` 해시를 대조해 변경된 에셋만 임시 버퍼로 HTTPS 스트리밍 다운로드 → `/Game/TerraScale/Specimens/` 자동 Interchange 임포트(`socketsCm` `×100` 중복 곱셈 방지 포함) → 임시 버퍼 즉시 삭제까지 수행합니다:
```bash
UnrealEditor-Cmd.exe "<Project.uproject>" -ExecutePythonScript="tools/ue5_remote_pull.py"
```
