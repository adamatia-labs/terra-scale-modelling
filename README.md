# 🌍 《TERRA SCALE》 — Zero-Local Stateless Cloud Specimen Factory v2.1

본 저장소는 1인칭 다중 스케일(`1.7m ~ 0.2mm`) 구형 행성 생태 탐험 샌드박스 **《TERRA SCALE》**의 에셋·지형·시뮬레이션 파이프라인을 로컬 디스크나 Git 브랜치에 대용량 바이너리를 남기지 않는 **무상태 클라우드 만물 표본 팩토리(Zero-Local Stateless Cloud Specimen Factory v2.1)** 아키텍처로 구현한 프로젝트입니다.

- **라이브 웹 샌드박스 (GitHub Pages Artifact 직배포):** [https://adamatia-labs.github.io/terra-scale-modelling/](https://adamatia-labs.github.io/terra-scale-modelling/)
- **라이브 미러 (GCP Spark Free Tier):** [https://terra-scale-modelling.web.app](https://terra-scale-modelling.web.app)
- **UE5 반입용 롤링 릴리스 번들 (`latest-specimens`):** [https://github.com/adamatia-labs/terra-scale-modelling/releases/tag/latest-specimens](https://github.com/adamatia-labs/terra-scale-modelling/releases/tag/latest-specimens)
- **AI·크롤러 전용 요약 (`llms.txt`):** [https://adamatia-labs.github.io/terra-scale-modelling/llms.txt](https://adamatia-labs.github.io/terra-scale-modelling/llms.txt)
- **실측 학술·스캔 데이터 출처 및 라이선스 원장:** [`CREDITS.md`](CREDITS.md), [`config/harvest_ledger.json`](config/harvest_ledger.json)

---

## 핵심 아키텍처 원칙 (Zero-Local & No-Sculpting & Universal Codex v2.1)

1. **Git 대용량 바이너리 커밋 제로 (`< 2 MiB` & `0` Binary Guardrail):**
   - 모든 원천 수집(`raw_inbox`)과 중간 전처리 산출물(`work`, `out_web`, `out_ue5`)은 실행 컨테이너 임시 경로(`/tmp/terra_factory/`)에서만 스트리밍 처리되고 종료 시 휘발됩니다.
   - Git에는 소스 코드, 선언형 수집 쿼리([`config/harvest_queries.yaml`](config/harvest_queries.yaml)), 경량 SHA-256 수집 원장([`config/harvest_ledger.json`](config/harvest_ledger.json)), [`CREDITS.md`](CREDITS.md)만 커밋됩니다.
   - 웹 검수 뷰어 에셋은 **GitHub Pages Artifact**, 언리얼 엔진 5 반입용 에셋(`ue5_ready_bundle.zip`, `specimen_manifest.json`)은 **GitHub Releases(`latest-specimens`)**로 분리 배포됩니다.
2. **임의 조형 배제 (100% Real Scanned / Measured Open Data + Cloud Inbox):**
   - **Poly Haven REST API:** 자연 암석(`boulder_01`), 풍화 수피(`bark_debris_01`), 양치식물(`fern_02`), 솔이끼(`moss_01`) 포토그래메트리 + PBR + `16-bit _H` 변위 맵.
   - **Smithsonian Open Access 3D & Zenodo 학술 API:** 왕게과(`Lithodidae`), 금속 하늘소(`Psalidognathus superbus`), 미시 비단벌레(`Julodis`), 따개비·복족류 군체(`Balanus`), 해양 미시 유공충·석회질 각(`Micro-CT .stl`) 실스캔.
   - **COD 결정학 오픈 DB (`.cif`):** X선 회절 실측 단위포 상수(`a, b, c, alpha, beta, gamma`) 및 Miller/Wulff 반공간 교차로 복원한 방해석(`CaCO3`), 석영(`SiO2`), 감람석(`Mg2SiO4`) 미시 단결정.
   - **클라우드 워치 인박스 ([`scripts/cloud_inbox_connector.py`](scripts/cloud_inbox_connector.py)):** Google Drive 서비스 계정 또는 S3/Cloudflare R2 버킷 원격 스트리밍 인제스트 지원.

---

## 11대 정량 검증 게이트 (`11/11 ALL PASS`)

| 게이트 키 | 검증 내용 | 판정 |
| --- | --- | --- |
| `sourceHarvesterPass` | 멀티 REST API `/tmp` 스트리밍 수집, `NC`/`ND` 및 불량 스캔 즉시 폐기, `CREDITS.md` 갱신, Git 바이너리 `0건` | **PASS** |
| `universalSpecimenBindingPass` | `specimen_manifest.json (v2.1.0)` 전수 바인딩, GBIF·Wikidata·COD 학명·화학식·기지 해금 재질 및 광학 노치 역산 | **PASS** |
| `opticalFocusFilterPass` | 전체 하이라이트 금지(`0개`), `1.5px` 금빛 단일 초점 링, 스케일 노치 컷오프, `2.5°` 4단 우선순위, Rack Focus(`ManualFocusPlaneDist`), `≥1.0s` 정지 응시 다큐 자막, 기기록 정적 식생·암석 완전 침묵 | **PASS** |
| `socketSymmetryPass` | 박물관 표본 핀 제거, 코어 75% 반사 대칭 정렬, `--mask-folded-legs` 접힌 복부 다리 분리·클린 캡핑, 좌우 소켓 편차 `≤ 2.0%` | **PASS** |
| `cubeSphereSeamPass` | 해양성 수분 공급 보정(해안 산림 `99.6%`) 및 6면 `Cube-Sphere` 12개 경계 `dH = 0.0m`, `dAngle < 0.5°` | **PASS** |
| `footIkSlipPass` | 키프레임 0개 `ARCH_01` 무골격 파동 셰이더 + `ARCH_02` 6족 삼각 보행 곡면(`0°~180°` 천장) Raycast 2관절 Foot-IK (`Slip = 0.0`) | **PASS** |
| `surfaceTensionPass` | `4.5mm` 석순 낙수 + `N6(0.2mm)` 방해석 격자 + 탄성 반발(`e = 0.65`) vs `Shift` 다이빙 굴절 진입(`IOR = 1.333`) | **PASS** |
| `fsmSymbiosisPass` | `INT_01` 진딧물 5(`0.4mm` 감로) + 방어 개미 2(`≤4cm` 요격) + 포식자 1 + `[E]` 수지 장애물 개통 안정화 | **PASS** |
| `vatSwarm60FpsPass` | `62 tris` 60프레임 `Nearest` VAT + `25,000`마리 단일 드로우콜 + `Tier C ↔ B ↔ A` 무팝업 스왑(`0.000mm`) | **PASS** |
| `edgeCaseCollisionPass` | `EC-01`(`2cm` 틈 확대 지형 관통 `0.0m`) & `EC-02/03`(`15km/h` 거시 생물 로컬 탑승·`S > 0.05` 자동 분리) | **PASS** |
| `ue5ExportReady` | UE5 `+X/+Z` 미터 `.glb`(Interchange `×100` 대응) + 직접 센티미터 `socketsCm`(`×100` 중복 방지) + `ue5_ready_bundle.zip` + 원격 풀 검증 | **PASS** |

---

## 실행 방법

### 1) 무상태 파이프라인 로컬 드라이런 (`/tmp/terra_factory` 스트리밍 빌드)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python scripts/harvest_sources.py                    # Step 1: 외부 API -> /tmp/terra_factory/raw_inbox 스트리밍
python scripts/bind_specimen_metadata.py             # Step 2: GBIF/Wikidata/COD 학명·화학식·노치 바인딩 (v2.1.0)
python scripts/process_terrain.py                    # Step 3a: 구면 GIS 수계·해양성 수분 보정
python scripts/bake_swarm_vat.py                     # Step 3b: 62-tri 60프레임 Nearest VAT 베이킹
python scripts/process_specimens.py --mask-folded-legs  # Step 3c: Blender 5대 계 전처리 & COD .cif 결정 생성
python scripts/run_pre_ue5_gate_audit.py             # Step 4: 11/11 정량 게이트 통합 감사

npm install
npm run dev    # Vite가 /tmp/terra_factory/out_web 을 무상태 브리지로 직접 서빙
```

### 2) UE5 개발 머신에서 레포 클론 없이 최신 에셋 증분 풀 (`tools/ue5_remote_pull.py`)
`tools/ue5_remote_pull.py` 파일 하나만 언리얼 프로젝트에 두고 실행하면 GitHub Releases(`latest-specimens`)의 `specimen_manifest.json` SHA-256 해시를 비교해 변경된 에셋만 임시 버퍼로 내려받아 `/Game/TerraScale/Specimens/`에 자동 Interchange 임포트 후 임시 파일을 즉시 삭제합니다:
```bash
UnrealEditor-Cmd.exe "<Project.uproject>" -ExecutePythonScript="tools/ue5_remote_pull.py"
```
