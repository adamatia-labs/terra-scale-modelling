# ⚙️ [02] 《TERRA SCALE》 개발(기술) 기획서 (Technical Design Document)

> **문서 범위:** 엔진 아키텍처, 구형 월드 수학·중력 모델, 7단계 스케일 변환 물리·콜리전 공식, 대규모 군집(생태 스톰) 60 FPS 최적화 파이프라인, 세이브 데이터 JSON 스키마 및 10대 예외 상황(Edge Cases) 처리 규칙 확정.

---

## 1. 엔진 환경 및 구형 행성 좌표계 (Spherical World Engine)

### 1.1 엔진 구성 및 정밀도 관리
* **베이스 엔진:** Unreal Engine 5.4.x (C++20 기반 커스텀 `UTerraGravityMovementComponent`, `UTerraScaleManager`)
* **배정밀도 좌표계 (LWC + Dynamic Origin Rebasing):**
  * 행성 중심을 글로벌 절대 원점 $\vec{O}_{\text{planet}} = (0, 0, 0)$으로 둔다. 행성 기준 해수면 반지름 $R = 10,000.0\text{ m}$ (둘레 $2\pi R \approx 62,831.85\text{ m}$).
  * 미시 스케일($S \le 0.005$, 눈높이 $8\text{ mm}$ 이하)에서는 $0.01\text{ mm}$ 단위의 애니메이션·물리 연산이 필요하므로, 플레이어 로컬 카메라가 현재 렌더링 원점에서 **$0.5\text{ m}$(미시) 또는 $500\text{ m}$(거시)** 벗어날 때마다 즉시 `UWorld::SetNewWorldOrigin()`을 호출하여 부동소수점 지터링(Jittering)을 0으로 유지한다.

### 1.2 구면 중력 및 동적 업벡터(Up-Vector) 수학 모델 (극점 짐벌락 원천 차단)
평면 Z-Up 가정을 엔진 전역에서 해제하고 모든 액터와 물리 바디에 구심 중력을 적용한다.
* 임의 월드 위치 $\vec{P}$에서의 **로컬 업벡터(Up-Vector)** 및 **중력 벡터**:
  $$\hat{U}(\vec{P}) = \frac{\vec{P} - \vec{O}_{\text{planet}}}{\|\vec{P} - \vec{O}_{\text{planet}}\|}, \quad \vec{g}(\vec{P}, S) = -g_{\text{eff}}(S) \cdot \hat{U}(\vec{P})$$
* **북극/남극점($\phi = \pm 90^\circ$) 짐벌락 방지 규칙:** 캐릭터 회전은 오일러 각(Pitch/Yaw/Roll)을 절대 사용하지 않고 **단위 쿼터니언($\mathbf{q}_{\text{actor}}$)**으로만 누적 연산한다. 매 프레임 이전 업벡터 $\hat{U}_{t-1}$에서 현재 업벡터 $\hat{U}_t$로의 최소 회전 쿼터니언 $\Delta \mathbf{q} = \text{Quat::FindBetweenNormals}(\hat{U}_{t-1}, \hat{U}_t)$를 기존 회전에 곱해 극점을 똑바로 걸어 넘어가도 카메라가 뒤집히지 않게 한다.

---

## 2. 7단계 스케일 변환 물리 및 콜리전 아키텍처

### 2.1 스케일 배율($S$) 연동 물리 파라미터 수식
현재 스케일 배율 $S \in [0.000125, 1.0]$에 따라 캐릭터 캡슐과 이동 물리가 매 틱 연속 보간된다.

1. **캡슐 크기:** 반지름 $r(S) = 0.35\text{ m} \cdot S$, 절반 높이 $h(S) = 0.85\text{ m} \cdot S$
2. **유효 중력 가속도 $g_{\text{eff}}(S)$:**
   * 미시 세계에서 공기 점성(레이놀즈 수 감소)으로 인해 낙하 속도가 느려지고 가벼워지는 물리감을 구현하기 위해 단순 비례 대신 거듭제곱 감쇠를 적용한다:
   $$g_{\text{eff}}(S) = 9.81 \cdot S^{0.65} \quad (\text{단, 종단 낙하 속도 } V_{\text{terminal}}(S) = 25.0 \cdot S^{0.8}\text{ m/s})$$
   * 결과: $S = 0.001$ ($1.6\text{ mm}$)일 때 높은 나뭇잎에서 떨어져도 민들레 홀씨처럼 초속 $10\text{ cm/s}$로 사뿐히 착지하며 낙하 피해나 충격 경직이 전혀 발생하지 않는다.
3. **이동 속도 $V_{\text{walk}}(S)$:**
   * $V_{\text{walk}}(S) = 4.2 \cdot S^{0.88}\text{ m/s}$ (완전 선형 $S^{1.0}$으로 줄이면 $0.2\text{ mm}$에서 체감 이동이 너무 답답해지므로 지수 $0.88$ 보정을 걸어 미시 세계에서 곤충처럼 경쾌한 기동성을 확보한다).

### 2.2 커스텀 콜리전 채널 및 매질 전환 규칙
| 콜리전 채널명 | 활성화 스케일 구간 | 물리 판정 규칙 |
| :--- | :--- | :--- |
| `ECC_MacroTerrain` | 전 구간 ($S \in [0.000125, 1.0]$) | 지형, 암석, 나무 기둥, 건축물 기본 충돌 |
| `ECC_MicroSurface` | $S \le 0.02$ (`Notch 3~6`) | 나뭇잎 잎맥, 나무 수피 미세 골, 모래알 개별 입자, 이끼 줄기 고해상도 메시 콜리전 활성화 |
| `ECC_SurfaceTension` | $S \le 0.002$ (`Notch 5~6`) | **물방울($d \le 10\text{ mm}$) 및 얇은 수막 표면.** 고체 탄성체(반발 계수 $0.65$)로 판정되어 밟고 점프 가능. 단, `Shift` 가속 다이빙 충돌 시에만 표면 장력을 뚫고 물방울 내부 수중 모드로 진입 |
| `ECC_GiantFaunaBody` | 상대 체급 $10\text{배}$ 이상 생물 | 내가 $1.6\text{ mm}$일 때 호랑나비·코코넛 크랩·여우의 몸체를 움직이는 **이동 플랫폼(Moving Kinematic Mesh)**으로 판정하여 밟고 올라타 이동 가능 |

---

## 3. 대규모 군집(생태 스톰) 및 다중 스케일 60 FPS 최적화 파이프라인

정어리 5만 마리의 베이트볼 스톰이나 진딧물 5천 마리 군락, 호랑나비 2만 마리 대이동을 실사 그래픽으로 60 FPS(권장 RTX 4070 / 1440p 기준) 안에 돌리기 위한 **3단계 하이브리드 엔티티 아키텍처**를 확정한다.

### 3.1 `Niagara GPU Boids (VAT)` $\leftrightarrow$ `MassEntity` $\leftrightarrow$ `Full AI Actor` 3단 심리스 스왑
화면에 보이는 수만 마리의 생물을 전부 스켈레탈 메시 AI 액터로 스폰하는 것을 절대 금지한다.

1. **Tier C — 원경/대규모 군집 (`Niagara GPU Compute Boids + Vertex Animation Texture`):**
   * 카메라 거리(스케일 보정 상대 거리 $D_{\text{rel}} = \text{실제거리} / S$)가 $15\text{ m}$ 이상인 개체 또는 '생태 스톰' 배경 군집 최대 50,000마리.
   * 스켈레탈 본 연산 없이 Static Mesh 인스턴싱 + VAT(버텍스 애니메이션 텍스처) 셰이더만으로 날갯짓/유영 모션 재생. GPU Boids 셰이더에서 분리(Separation)·정렬(Alignment)·응집(Cohesion)·포식자 회피 벡터만 연산 (CPU 부하 $0.2\text{ ms}$ 이하).
2. **Tier B — 중거리 생태 개체 (`UE5 MassEntity ECS 프레임워크`):**
   * 상대 거리 $4\text{ m} \le D_{\text{rel}} < 15\text{ m}$ 이내 최대 200마리. 경량 데이터 지향 상태 머신으로 먹이 탐색·회피 루프 수행.
3. **Tier A — 근접 상호작용 개체 (`Full Skeletal AI Actor`):**
   * 플레이어 상대 거리 $D_{\text{rel}} < 4\text{ m}$ 이내 또는 플레이어가 **우클릭 포커스 렌즈로 조준 중인 개체 최대 15마리**만 즉시 동일한 위치·속도·애니메이션 프레임 값을 이어받아 정밀 Skeletal Mesh(Substrate 셰이더 + IK 발 디딤 + 정밀 히트박스 + 폴리 오디오 컴포넌트) 액터로 심리스 승격(Promote)시킨다. 멀어지면 다시 Tier B/C로 강등(Demote)한다.

### 3.2 어디서 작아져도 빈 땅이 없는 '프랙탈 마이크로 패치 스트리밍'
* 구형 지구 전체에 $0.2\text{ mm}$ 오브젝트를 미리 저장하지 않는다.
* 플레이어가 $S < 0.05$로 축소를 시작하는 순간, 플레이어 발밑 표면의 **`[바이옴 ID, 지면 머티리얼 태그(흙/이끼/수피/모래/산호/눈), 수분도, 시간대, 로컬 월드 좌표 해시값]`**을 시드로 삼아 반경 $(2,000 \cdot S)\text{ m}$ 영역에만 전용 미시 PCG 그래프를 실시간 생성한다.
* 동일 좌표 해시를 사용하므로 플레이어가 거시로 커졌다가 **다시 같은 바위틈으로 축소해 들어가도 아까 본 그 이끼 배치와 진딧물 군락 위치가 100% 동일하게 재현**된다(영구 변경된 공생 상호작용 상태만 별도 델타 테이블에서 덮어씀).

---

## 4. 세이브 데이터 아키텍처 (Save Schema Specification)

절차적 월드 전체를 저장하지 않고 **마스터 시드 대비 플레이어가 변화시킨 델타(Delta) 상태만 직렬화(CBOR 바이너리 압축, 디버그 시 JSON 호환)**하여 세이브 파일 용량을 $15\text{ MB}$ 이하로 유지한다.

```json
{
  "saveVersion": "2.0.0",
  "worldMasterSeed": 20260420,
  "planetaryTime": {
    "dayCount": 42,
    "solarAngleRad": 1.842,
    "seasonPhase": 0.65
  },
  "playerState": {
    "sphericalPos": { "x": 6421.42015, "y": 120.88412, "z": 7664.91004 },
    "rotationQuat": { "x": 0.12, "y": 0.45, "z": -0.21, "w": 0.85 },
    "currentScaleNotch": 5,
    "exactScaleFactor": 0.001,
    "attachedParentEntityGUID": null,
    "equippedBiomimicry": {
      "glideSlot": "MOD_SWALLOWTAIL_WING",
      "climbSlot": "MOD_COCONUT_CHITIN",
      "thermalColdSlot": "MOD_ARCTIC_FOX_FUR",
      "thermalHeatSlot": "MOD_NAMIB_BEETLE_SHELL",
      "pressureSlot": "MOD_SCALY_FOOT_IRON",
      "senseSlot": "MOD_DEEP_SONAR"
    }
  },
  "codexProgress": {
    "SP_SWALLOWTAIL": { "tier1_seen": true, "tier2_behavior": true, "tier3_symbiosis": true, "byproductAnalyzed": true },
    "SP_STEM_APHID": { "tier1_seen": true, "tier2_behavior": true, "tier3_symbiosis": true, "byproductAnalyzed": true }
  },
  "biomeResonance": {
    "BM_01_TEMPERATE": { "points": 1450, "tier": 3 },
    "BM_05_DESERT": { "points": 820, "tier": 2 }
  },
  "constructedBases": [
    {
      "baseGUID": "BASE_001",
      "rootPos": { "x": 8810.2, "y": -3102.5, "z": 3578.1 },
      "upNormal": { "x": 0.881, "y": -0.310, "z": 0.357 },
      "modules": [
        { "moduleID": "MOD_DOME_SILICA", "localOffset": [0,0,0], "glassTint": "AMBER_RESIN", "colonizationAgeDays": 14.2 }
      ],
      "microClimateCore": {
        "isActive": true,
        "radiusMeters": 250.0,
        "waterSlot": "CLIM_NAMIB_CONDENSER",
        "tempSlot": "CLIM_ENDOTHERMIC_MYCELIUM",
        "airSlot": "CLIM_ICE_NUCLEATING_BACTERIA",
        "transplantedSpecies": ["SP_ARCTIC_FOX"]
      }
    }
  ],
  "microSymbiosisDeltas": [
    { "cellHash": "0x8F3A21C0", "interactionType": "UNCLOG_DEW_CHANNEL", "timestamp": 12450.5 }
  ]
}
```

---

## 5. 10대 개발 예외 상황(Edge Cases) 강제 처리 규칙

개발 중 기획 재문의가 발생하지 않도록 모든 경계 조건의 처리 로직을 아래 표로 확정한다.

| 번호 | 예외 상황 시나리오 | 엔진 강제 처리 로직 (확정안) |
| :--- | :--- | :--- |
| **EC-01** | **좁은 바위틈·줄기 구멍 안에서 인간 크기로 확대(`X` 또는 휠 업) 시도** | 확대 목표 스케일의 캡슐 볼륨으로 매 프레임 `SphereSweep` 사전 검사 수행. 천장·벽면 간섭 감지 시 ① 먼저 주변 열린 공간 방향으로 최대 $(1.5 \cdot S_{\text{target}})\text{ m}$ 부드럽게 밀어내기(Depenetration Slide)를 시도하고, ② 사방이 막힌 굴 내부라면 충돌 직전 최대 허용 스케일에서 확대를 자동 정지시킨 뒤 화면 중앙에 잔잔한 공간 부족 파동 링 피드백만 표시(끼임·지형 뚫림 0%). |
| **EC-02** | **날아가는 호랑나비나 헤엄치는 고래 몸 위에 미시 크기로 올라탄 상태의 좌표 이동** | 미시 상태에서 움직이는 거대 생물 표면에 착지하면 플레이어의 이동 기준 좌표계를 즉시 해당 생물의 가장 가까운 스켈레탈 본 로컬 스페이스(`AttachToComponent` + 로컬 표면 보행 투영)로 전환한다. 나비가 시속 $15\text{ km}$로 날아가도 플레이어는 나비 등 위에서 흔들림 없이 걸어 다닐 수 있다. |
| **EC-03** | **호랑나비에 올라탄 채로 인간 크기로 급격히 확대 시도** | 플레이어 체급이 탑승 생물 체급의 $1/5$을 초과하는 배율($S > 0.05$)에 도달하는 즉시 로컬 부착(Attachment)을 자동 해제하고, 생물의 비행 궤적을 방해하지 않도록 옆쪽 허공으로 자연스럽게 분리 낙하(활강 전환 가능)시킨다. |
| **EC-04** | **미시 상태($1.6\text{ mm}$)로 땅 위를 걷고 있는데 거시 동물(여우, 코코넛 크랩)의 발이 플레이어를 밟는 위치로 내려옴** | 비폭력·비사망 원칙에 따라 밟혀 죽지 않는다. 거시 동물 발바닥 반경 내에 미시 플레이어가 감지되면 ① 동물 AI의 IK 발 디딤 목표점을 플레이어 옆으로 미세하게 비켜 디디게 보정하고, ② 피할 수 없는 경우 발이 닿기 직전 지면 공기의 풍압 충격파로 플레이어가 부드럽게 옆 풀잎 위로 튕겨 밀려나는 연출로 처리한다. |
| **EC-05** | **물방울($3\text{ mm}$) 안에 들어가 있는 상태에서 인간 크기로 확대** | 플레이어 캡슐 지름이 물방울 지름의 $80\%$를 넘어서는 순간 물방울 메시가 이슬 터지듯 자연스러운 물보라 파티클로 흩어지며 지상 보행 모드로 심리스 전환된다(플레이어 손등에 젖음 셰이더 5초 적용). |
| **EC-06** | **사막에 만든 '눈꽃 설원 미소 기후($r=250\text{ m}$)'와 옆에 지은 다른 기지의 '열대 우림 미소 기후' 반경이 서로 겹침** | 두 기후 코어의 거리가 합산 반경보다 가까울 경우 건설 시 프리뷰 링에 경계 중첩을 표시하며, 겹친 영역은 **최근에 활성화한 코어가 아닌 두 코어 출력값의 거리 가중 평균($T, M$ 보간)**으로 계산되어 경계선에 안개 낀 온대 이끼 완충림이 자연스럽게 형성된다. |
| **EC-07** | **사막의 설원 기후 코어를 껐을 때 그 안에 정착해 살던 이식 북극여우는 어떻게 되는가?** | 생물이 즉사하거나 허공에서 펑 사라지는 연출을 금지한다. 기후 코어 정지 후 눈이 녹기 시작하면 북극여우가 기지 쪽을 한 번 돌아본 뒤, 화면 밖 사구 능선 너머(또는 은신 굴)로 걸어가 자연스럽게 시야에서 퇴장(Despawn)하며, 코어를 재가동하면 다시 돌아온다. |
| **EC-08** | **실내 책상 위 '마이크로 비바리움' 유리병 안에서 `M` 키(성층권 궤도 뷰)를 눌렀을 때** | 실내 천장 메시에 카메라가 막히지 않도록, 유리병을 빠져나온 직후 기지 지붕 외벽이 $0.3\text{초}$ 동안 디더링 투명화되며 대기권 밖으로 막힘없이 수직 줌아웃한다. |
| **EC-09** | **수면(바다/호수) 경계선에서 미시 크기로 전환할 때 파도 높낮이 출렁임 문제** | 인간 시점의 큰 파도(Gerstner Wave) 위에서 $S \le 0.01$로 줄어들면 거시 파도 버텍스 변위를 로컬 카메라 기준 완만한 장주기 너울로 감쇠시켜 멀미를 방지하고, 수면 경계에서 표면 장력 수막 레이어를 생성한다. |
| **EC-10** | **하우징 건물을 경사진 절벽이나 울퉁불퉁한 해저 암반에 배치할 때 바닥이 뜨는 문제** | 모든 건축 모듈 하단에는 최대 $6\text{ m}$까지 지형 법선을 향해 자동으로 뻗어 내려가 박히는 **절차적 생체 뿌리 지지대(Procedural Root Pillars)**가 생성되어 어떤 경사면에서도 건물이 공중에 붕 뜨지 않는다. |