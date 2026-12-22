# 🧬 [08] 《TERRA SCALE》 에셋·데이터 파이프라인 기획서 (Asset, Rigging & GIS Data Pipeline)

> **문서 범위:** 생물·지형 원천 오픈 데이터 수급 규격 및 상업 라이선스 필터링, **4대 생물 골격 아키타입별 리깅·절차적 애니메이션 공수 절감 파이프라인**, Blender 헤드리스(`bpy`) 자동 전처리 및 VAT 베이킹 규격, GIS(`GDAL`) 구면 지형 반입 공정, Google Antigravity 에이전트 자동화 역할 분담 확정.

---

## 1. 파이프라인 핵심 설계 원칙 (Zero-Bottleneck Principle)

24종의 초기 생물과 향후 매년 추가될 수백 종의 신종, 그리고 지름 $20\text{ km}$ 구형 지구의 다중 스케일 지형을 소수 정예 인력과 AI 에이전트(Antigravity)로 감당하기 위해 아래 **3대 자동화 대원칙**을 강제한다.

1. **스컬프팅 제로(Scan-First Sourcing):** 빈 화면에서 수작업 모델링을 시작하지 않는다. 검증된 자연사 박물관의 CT·포토그래메트리 학술 스캔본과 전 지구 위성·해양 측량 그리드를 원천 데이터로 반입해 배치 스크립트로 인게임 규격화한다.
2. **키프레임 최소화(Archetype & Procedural Animation):** 생물마다 개별 뼈대를 심고 걷기 키프레임을 찍는 수작업을 금지한다. 지구 생물을 **4대 물리 구동 아키타입**으로 분류하여 무골격 셰이더 변형, 모듈형 컨트롤 릭(Modular Control Rig) 조립, 절차적 레이캐스트 Foot-IK, 단일 마스터 릭 리타기팅으로 애니메이션 공수를 $80\%$ 이상 감축한다.
3. **오프라인 전처리 분리(Offline Preprocessing):** 좌표 변환, 하천·호수 수위 보정, 리토폴로지, 노멀/두께 맵 베이킹, 군집용 VAT(Vertex Animation Texture) 추출은 엔진 외부의 **Python CLI 및 Blender/Houdini 헤드리스 배치 파이프라인**에서 완결하고, 언리얼 엔진 5는 최종 렌더링과 런타임 생태 시뮬레이션만 담당한다.

---

## 2. 원천 데이터 수급처 및 라이선스 검증 규격 (Data Sourcing Matrix)

모든 외부 반입 데이터는 파이프라인 진입 전 메타데이터 파서(`check_license.py`)를 통해 **상업적 이용 가능 여부(`CC0`, `CC BY 4.0`, 상용 스토어 라이선스)**를 자동 검수하며, 비상업 제한(`CC BY-NC`) 표본은 형상 레퍼런스로만 참조하고 인게임 메쉬 직접 반입을 차단한다.

### 2.1 생물 3D 원형 수급 파이프라인
| 분류 대상 | 1순위 원천 데이터베이스 | 반입 포맷 | 라이선스 정책 및 파이프라인 처리 규칙 |
| :--- | :--- | :--- | :--- |
| **박물관 동식물·산호·패류** | **Smithsonian Open Access 3D**<br>(스미소니언 디지털 컬렉션 API) | `glTF 2.0` / `GLB` | **CC0 (퍼블릭 도메인).** 고해상도 포토그래메트리 알베도 텍스처 및 메쉬를 API로 직접 다운로드 후 자동 리토폴로지 큐에 투입. |
| **척추동물·양서류·심해 생물** | **MorphoSource** (듀크대 운영, GBIF 분류 코드 연동) / **국립중앙과학관 3D 생물자원** | `OBJ` / `PLY` / `STL` | 표본별 라이선스 상이 — API 쿼리 시 `commercial_use=true` 또는 `CC0 / CC-BY` 필터 강제 적용. CT 스캔 내부 장기 메쉬는 제거 후 외피( Hull )만 추출. |
| **미시 절지동물 (`0.5~30mm`)** | **scAnt 오픈 학술 컬렉션**<br>(초점 스태킹 매크로 3D 스캔 DB) | `OBJ` / `FBX` + `8K Albedo` | 다중 초점 합성(EDOF)으로 촬영된 곤충·거미류 정밀 스캔본. 미세 감각모와 외골격 요철을 `Normal` 및 `Cavity` 맵으로 구워 `Notch 4~5` 접사 디테일 확보. |
| **스캔본 없는 최신 신종** | 학술지(*Science Advances*, *Zootaxa* 등) 정면·측면·배면 기재 사진 $\to$ **Tripo AI / Hyper3D Rodin API** | `PNG` $\to$ `GLB` | 논문의 직교 표본 사진(Dorsal/Lateral view)을 입력해 쿼드 기반 대칭 3D 초안 메쉬 생성 후, Blender 스크립트로 좌우 대칭(`Symmetrize`) 및 실측 비율 보정. |

### 2.2 행성 지형·수심 및 미시 표면 수급 파이프라인
| 스케일 층위 | 원천 데이터 소스 | 반입 포맷 | 데이터 가공 및 인게임 매핑 용도 |
| :--- | :--- | :--- | :--- |
| **거시 대륙·해구 (`Notch 0~1`)** | **GEBCO Grid** (전 지구 해저 수심 + 육지 고도 통합 15초 그리드) + 지역별 **0.5m급 항공 LiDAR DEM** | `GeoTIFF` (`Float32`) / `netCDF` | 산맥 능선, 대륙붕, 블루홀, 초심해 해구(`-2,000m` 인게임 압축)의 실제 지질학적 침식 패턴 추출용 원천 하이트맵. |
| **중간·미시 표면 (`Notch 2~6`)** | **Epic Fab (Quixel Megascans)** 하이 티어 자연 스캔 라이브러리 | `EXR` (`16-bit Displacement _H`) + `8K PBR` | 수피(나무껍질), 현무암, 이끼 융단, 산호 표면, 사막 모래 물결. 반드시 실제 변위 높이맵(`_H`)만 추출하여 나나이트 마이크로 테셀레이션에 연결(`AO` 맵 대체 사용 절대 금지). |

---

## 3. 생물 4대 골격 아키타입별 리깅 & 애니메이션 공정

24종 핵심 생물 및 향후 확장 생물은 아래 **4대 아키타입(`ARCH_01` ~ `ARCH_04`)** 중 하나로 분류되어 지정된 자동화 공정을 탄다.

### 3.1 아키타입 분류 및 기술 스펙 매트릭스
| 아키타입 ID | 대상 생물 (`06`번 문서 기준) | 스켈레톤(Bone) 구성 | 웨이트 페인팅 방식 | 애니메이션 구동 메커니즘 (수작업 키프레임 대체) |
| :--- | :--- | :--- | :--- | :--- |
| **`ARCH_01`**<br>**무골격·파동형** | 규조류(`CR_12`), 빙핵 박테리아(`CR_18`), 발광 버섯(`CR_07`), 유리해면(`CR_24`), 빗해파리(`CR_22`), 45m 관해파리(`CR_21`) | **Bone 0개**<br>(Static Mesh 전용) | **없음**<br>(버텍스 컬러 `R/G/B` 채널에 부위별 흔들림 강도·위상차만 자동 베이킹) | • **근접(`Tier A`):** Substrate 머티리얼의 `World Position Offset(WPO)` 3차원 사인파·컬 노이즈 유체 변형.<br>• **군집(`Tier C`):** Houdini 소프트바디 시뮬레이션 2초 루프를 **VAT 텍스처**로 구워 Niagara에서 재생. |
| **`ARCH_02`**<br>**외골격 다족·날개형** | 호랑나비(`CR_01`), 진딧물(`CR_02`), 왕개미(`CR_03`), 무당벌레(`CR_04`), 각다귀(`CR_05`), 코코넛 크랩(`CR_08`), 나미브 딱정벌레(`CR_14`), 개미귀신(`CR_15`) | **UE5 모듈형 컨트롤 릭**<br>(`Root` + `Thorax` + `Abdomen` + 다리/날개/더듬이 소켓 조립) | **100% 하드 스키닝(Rigid Bind)**<br>(곤충 외골격은 살이 늘어나지 않으므로 마디 메쉬별 웨이트 `1.0` 자동 할당 — 수작업 페인팅 0분) | • **절차적 다족 보행 솔버:** 삼각 보행(6족: `L1-R2-L3` 교차) 및 파동 보행(10족) 위상 그래프 + 실시간 구면/줄기 표면 `SphereTrace` Foot-IK.<br>• **날개:** 종별 고유 날갯짓 주파수($10\text{ Hz}$ 나비 $\sim 180\text{ Hz}$ 각다귀) 커브로 절차적 회전 구동. |
| **`ARCH_03`**<br>**척추 파동 유영·연체형** | 청소놀래기(`CR_10`), 갯민숭달팽이(`CR_11`), 비늘발고둥(`CR_23`), 대왕쥐가오리(`CR_09`), 대왕오징어(`CR_20`), 향유고래(`CR_19`), 정어리 스톰 군집 | **단일 척추 스플라인 체인**<br>(`Head` $\to$ `Spine_01~08` $\to$ `Tail` + 좌우 지느러미/촉완 체인) | 지오메트리 볼륨 기반 자동 히트맵 바인딩(`Voxel Heat Diffuse Skinning`) | • **유영 솔버:** 이동 궤적 스플라인을 따라 머리부터 꼬리까지 진행파($y(x,t) = A(x)\sin(kx - \omega t)$)를 흘려보내는 절차적 유영.<br>• **5만 마리 정어리 스톰:** 1.5초 유영 사이클 VAT 베이킹 + Niagara GPU Boids 방향 벡터 정렬. |
| **`ARCH_04`**<br>**사족보행 척추동물형** | 북극여우(`CR_16`), 페넥여우(`CR_13`), 붉은여우, 순록(`CR_17`), 수원청개구리(`CR_06` 양서류 변형) | **표준 사족보행 마스터 스켈레톤**<br>(척추 5, 네 다리 각 4관절, 목·머리·귀·꼬리 체인) | 히어로 급 정밀 스무스 스키닝 + 관절 보조 본(Corrective Bone) | • **마스터 로코모션 1회 제작 & 리타기팅:** 물리 보정 애니메이팅 툴(**Cascadeur**)을 활용해 `마스터 여우` 1종의 보행·질주·스노우 다이빙·낮잠 모션 세트 제작 후, 체구와 귀 크기가 다른 북극여우·페넥여우에 **UE5 IK Retargeter**로 즉시 공유 + 경사면 Foot-IK 보정. |

---

## 4. Blender 헤드리스(`bpy`) 생물 에셋 자동 전처리 파이프라인

원천 스캔 파일(`raw_scan.glb/obj`)을 폴더에 넣으면 안티그래비티 에이전트 또는 CI 워커가 `blender --background --python process_creature.py` 명령으로 실행하는 **5단계 자동 가공 명세**다.

### 4.1 단계별 자동 처리 규격
1. **실측 치수 정규화 및 원점 정렬 (`Step 1: Metric Normalization`):**
   * `creature_manifest.json`에 정의된 종별 실제 체장(예: `CR_02_APHID`: `0.0018` m, `CR_01_SWALLOWTAIL`: `0.095` m)을 읽어 메쉬 바운딩 박스 최대 축을 정확히 일치시키고 `Scale = (1.0, 1.0, 1.0)`으로 프리즈(Apply Transform)한다.
   * 피벗 원점을 생물 복부 최하단 중심(지면 접지점)에 맞추고 전방 방향을 언리얼 표준 `+X` 축으로 회전 정렬한다.
2. **LOD 및 인게임 리토폴로지 감축 (`Step 2: Adaptive Remesh & LOD`):**
   * 스켈레탈 변형이 필요한 생물은 나나이트 대신 아래 폴리곤(Triangles) 예산에 맞춰 쿼드 리메쉬 및 4단계 LOD를 자동 생성한다:
     * **히어로 거시종 (`ARCH_04`, 고래, 코코넛 크랩):** `LOD0` 45,000 tris / `LOD1` 18,000 / `LOD2` 6,000 / `LOD3` 1,500
     * **중간·미시 상호작용종 (`ARCH_02` 개미, 진딧물, 무당벌레):** `LOD0` 12,000 tris / `LOD1` 4,500 / `LOD2` 1,200
     * **생태 스톰 VAT 인스턴스 메쉬 (정어리·나비 원경 군집용):** 단일 메쉬 **350 ~ 600 tris 이하** 초경량 고정.
3. **고해상도 광학 텍스처 4종 자동 베이킹 (`Step 3: Optical Map Baking`):**
   * 원본 하이폴리 스캔 메쉬에서 인게임 `LOD0` UV로 아래 4장의 텍스처(`4096x4096`, 미시 군집종은 `2048x2048`, `BC7`/`BC5` 압축)를 Cycles 베이커로 자동 추출한다:
     * `T_[ID]_A` (Albedo — 그림자 제거 딜라이팅 처리)
     * `T_[ID]_N` (Tangent Space Normal — 미세 솜털·비늘 요철)
     * `T_[ID]_ORM` (`R`: Ambient Occlusion / `G`: Roughness / `B`: Metallic — 비늘발고둥 황화철 비늘만 `B=0.92`, 일반 생물은 `B=0.0`)
     * `T_[ID]_T` (**Thickness / SSS 투과 두께 맵** — 역광 레이캐스트 거리 계산으로 진딧물 복부·나비 날개·사막여우 귀의 빛 투과 농도 결정)
4. **절지동물 마디 분할 및 소켓 생성 (`Step 4: Rigid Segment & Socket Tagging`):**
   * `ARCH_02` 생물은 곡률 골짜기(Cavity Threshold) 및 대칭 축 기반으로 머리(`Head`), 가슴(`Thorax`), 배(`Abdomen`), 다리 마디(`Leg_L1_Coxa`, `Femur`, `Tibia`, `Tarsus`) 버텍스 그룹을 분리하고 관절 경계 중심점에 표준 본/소켓 더미를 생성한다.
5. **검증 리포트 및 익스포트 (`Step 5: Validation & FBX/VAT Export`):**
   * 비다양체(Non-manifold) 버텍스, 뒤집힌 노멀, UV 겹침이 $0\%$인지 자동 검사 후 `SK_[CreatureID].fbx` 및 VAT용 `SM_[CreatureID]_VAT.fbx` + `T_[CreatureID]_VAT_Pos.exr` (`16-bit Float`, 필터링 `Nearest` 강제)로 출력한다.

### 4.2 생물 매니페스트 스키마 (`creature_manifest.json`)
파이프라인 스크립트와 언리얼 `DA_CreatureSpec` 자동 임포터가 공유하는 단일 진실 공급원(Single Source of Truth) 정의 파일이다.

```json
{
  "creatureID": "CR_02",
  "commonNameKR": "줄기 진딧물",
  "scientificName": "Aphis rosae",
  "archetype": "ARCH_02_EXOSKELETON",
  "realLengthMeters": 0.0018,
  "optimalScaleNotch": 5,
  "sourceScan": {
    "repository": "scAnt_Open_Arthropod",
    "license": "CC-BY-4.0",
    "attribution": " Natural History Scan Lab",
    "rawFile": "raw_scans/aphis_rosae_edof.obj"
  },
  "modularRigConfig": {
    "legPairs": 3,
    "hasWings": false,
    "antennaSegments": 4,
    "gaitPattern": "TRIPOD_SLOW",
    "stepHeightRatio": 0.25
  },
  "shaderMaster": "MM_Bio_TranslucentSSS",
  "shaderParams": {
    "baseTint": [0.42, 0.78, 0.35, 1.0],
    "sssMeanFreePathMM": 1.2,
    "roughness": 0.32
  },
  "vatSwarmConfig": {
    "enableSwarm": true,
    "loopDurationSec": 2.0,
    "frameCount": 60,
    "swarmMeshMaxTris": 420
  }
}
```

---

## 5. 구형 지구 GIS 지형 & 다층 식생 데이터 반입 파이프라인

### 5.1 오프라인 GIS 가공 4단계 공정 (`Python GDAL` $\to$ `Gaea/Houdini`)
1. **실측 지형 타일 추출 및 수계 정합 (`gdal_hydro_fix.py`):**
   * `GEBCO` 해구 지형(블루홀·열수구 모티프)과 대륙 산맥·사구·피오르드 실측 DEM 타일을 추출한다.
   * 위성 DEM 특유의 '평평하게 메워진 호수 수면'과 '지형 높이보다 위로 흐르는 강줄기 오류'를 제거하기 위해, 벡터 수계 마스크(`HydroSHEDS`)를 따라 하천 바닥을 $-2.5\text{ m} \sim -8.0\text{ m}$ 음각으로 파내고 호수 수조(Basin)를 포아송 방정식으로 매끄럽게 보정한 `32-bit Float` 마스터 하이트맵을 생성한다.
2. **침식 디테일 증폭 및 8대 바이옴 웨이트맵 베이크:**
   * Gaea/Houdini CLI 노드를 거쳐 열수 침식과 사구 풍식 디테일을 입힌 뒤, 구형 행성의 6면 큐브맵(`Cube-Sphere Face 0~5`, 각 면 $8192 \times 8192\text{ px}$ `16-bit PNG`) 하이트맵으로 투영 변환한다(구면 극점 늘어남 왜곡 원천 제거).
   * 각 픽셀의 `[위도, 고도, 경사각, 수분 흐름량]`을 계산해 8대 바이옴 웨이트맵을 추출하되, **모든 픽셀에서 8개 바이옴 채널 가중치 총합이 정확히 `255`(`1.0`)가 되도록 정규화 검증**을 수행해 경계선 검은 줄 아티팩트를 방지한다.
3. **메모리 안전 분할 임포트 (`Region Chunk Streaming`):**
   * 언리얼 에디터 반입 시 구면 전체 청크를 한 번에 메모리에 올리는 것을 금지한다(나나이트 지형 프록시 빌드 시 타일당 메모리 급증 방지). 큐브맵 각 면을 $8 \times 8$ 리전(총 384개 스트리밍 청크, 청크당 약 $1.3\text{ km} \times 1.3\text{ km}$)으로 분할하여 파이썬 배치 스크립트가 **리전 1개씩 순차 로드 $\to$ 나나이트 메쉬 빌드 $\to$ 저장 및 언로드**를 반복 수행한다.
4. **3단 스케일 PCG 식생 스캐터링 (`UE5 PCG Framework`):**
   * **Macro Layer (`Notch 0~1`):** 거목, 야자수, 선인장 기둥, 거대 테이블산호, 열수구 굴뚝 스폰.
   * **Meso Layer (`Notch 2~3`):** 야생 장미 덤불, 갈대, 양치식물, 바위 틈 고사목, 말미잘 스폰.
   * **Micro Carpet Layer (`Notch 4~6` 카메라 반경 동적 활성화):** 맨땅 텍스처가 노출되지 않도록 카메라 발밑 반경 $(2,000 \cdot S)\text{ m}$에만 미세 이끼 줄기, 클로버 솜털, 지의류 결정, 모래 석영 알갱이, 산호 폴립 HISM/나나이트 인스턴스를 실시간 피워낸다.

---

## 6. 안티그래비티(Google Antigravity) 에이전트 자동화 역할 분담

실제 MVP 및 본편 개발 시 사람이 수작업으로 막히는 구간이 없도록 **안티그래비티 에이전트에게 위임할 자동화 스크립트 영역**과 **인간 디렉터의 검수 게이트**를 아래와 같이 확정한다.

| 파이프라인 단계 | 안티그래비티 에이전트 수행 작업 (CLI / Python / MCP 자동화) | 인간 개발자·디렉터 최종 검수 게이트 (Human-in-the-Loop) |
| :--- | :--- | :--- |
| **1. 원천 데이터 수집** | Smithsonian / MorphoSource 오픈 API 쿼리 스크립트 작성 및 실행, `CC0`/`CC-BY` 라이선스 자동 검증 로그 및 출처 크레딧 파일(`CREDITS.md`) 자동 갱신 | 선정된 스캔 표본의 외형 미학 및 생태적 대표성 승인 |
| **2. Blender 에셋 가공** | `process_creature.py` 헤드리스 스크립트 작성·디버깅, 24종 스캔본 일괄 치수 정규화·리토폴로지·4종 광학 맵 베이킹·마디 분리 배치 실행 | `Notch 5` 초접사 뷰에서 노멀·두께 맵(`SSS`) 퀄리티 룩뎁 확인 |
| **3. 리깅 & VAT 생성** | `creature_manifest.json` 기반으로 언리얼 에디터 Python API / Unreal MCP를 호출해 모듈형 컨트롤 릭 소켓 자동 조립 및 Niagara VAT 데이터 에셋 일괄 연결 | 사족보행 히어로 종(`마스터 여우` 1종)의 자연스러운 무게중심 및 교감 모션 감성 검수 |
| **4. 구면 지형 & PCG** | `GDAL` 수계 보정 파이썬 코드 실행, 384개 구면 청크 순차 빌드 자동화 스크립트 구동, 8대 바이옴 PCG 밀도 파라미터 JSON 튜닝 | 5대 핵심 랜드마크(생명의 거목, 블루홀 등)의 카메라 구도 및 내셔널 지오그래픽급 일조량·안개 분위기 최종 디렉팅 |
| **5. 프로토타입 검증** | 웹 3D(`Three.js`) 또는 엔진 테스트 빌드 자동 실행, 7단계 스케일 전환 시 프레임 드랍·콜리전 끼임(`EC-01~10`) 자동 회귀 테스트 리포트 생성 | 직접 걸어 다니고 축소 다이빙하며 느끼는 '장엄함과 손맛' 최종 승인 |