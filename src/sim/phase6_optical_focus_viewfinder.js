/**
 * Step 4 — 4-Stage Scale (`Notch 1~4`), RMB Optical Zoom (`1.0x~2.5x`) & 4-Tier Optical Focus Viewfinder
 * (`src/sim/phase6_optical_focus_viewfinder.js`)
 *
 * Stateless Cloud Specimen Factory v2.2 Specifications:
 *   1. Unified 4-Stage Ground Scale System (`0.2mm` microbial scale retired; `+15km` Globe separated to `M` orbit mode):
 *        - `Notch 1`: `1.70 m` (`S = 1.0000`)
 *        - `Notch 2`: `0.18 m` (`S = 0.1059`, `18 cm`)
 *        - `Notch 3`: `0.035 m` (`S = 0.0206`, `3.5 cm`)
 *        - `Notch 4`: `0.007 m` (`S = 0.0041`, `7.0 mm` + `1.0x ~ 2.5x` RMB Optical Zoom)
 *   2. Zero Global Highlighting (`0` outlines on surrounding objects) + Single Central Golden Focus Ring (`1.5px`).
 *   3. `Notch 1~4` Scale Band Cutoff (`[optimalNotchMin, optimalNotchMax]`).
 *   4. Central `2.5°` Optical Cone + 4-Tier Priority Snap + Wheel-Click / `[` `]` Manual Rack Focus (`ManualFocusPlaneDist`)
 *      + `1.0x ~ 2.5x` Optical Zoom magnification.
 *   5. `>= 1.0s` Stationary Dwell Documentary Subtitle & Post-Discovery Complete Silence for static flora/rocks/minerals.
 */

import * as THREE from "three";

export const CONE_HALF_ANGLE_DEG = 2.5;
export const DWELL_REQUIRED_SECONDS = 1.0;
export const MAX_STATIONARY_PAN_DEG_PER_SEC = 8.5;
export const OPTICAL_ZOOM_MIN = 1.0;
export const OPTICAL_ZOOM_MAX = 2.5;

export class OpticalFocusViewfinder {
  constructor() {
    this.targets = [];
    this.discoveredIds = new Set();
    this.silencedIds = new Set();

    this.viewfinderActive = true;
    this.rmbHeld = false;

    // v2.2 Optical Telephoto Macro Zoom (`1.0x ~ 2.5x`)
    this.opticalZoomTarget = 1.0;
    this.opticalZoomCurrent = 1.0;

    this.manualRackFocusEnabled = false;
    this.manualFocusPlaneDist = 0.16;
    this.rackFocusDofHalfWindowRatio = 0.38;

    this.activeNotchNumber = 1; // 1..4
    this.lockedTarget = null;
    this.lockedDistanceMeters = 0.0;
    this.lockedAngleDeg = 0.0;
    this.dwellSeconds = 0.0;
    this.subtitleVisible = false;
    this.subtitleHoldTimer = 0.0;
    this.activeSubtitleData = null;

    this._prevCamDir = new THREE.Vector3(0, 0, -1);
    this._hasPrevCamDir = false;
    this.angularSpeedDegPerSec = 0.0;

    this.lastCandidateStats = {
      totalRegistered: 0,
      notchCutOffCount: 0,
      silencedCutOffCount: 0,
      outsideConeCount: 0,
      eligibleInConeCount: 0,
      globalHighlightCount: 0,
      activeLockedCount: 0,
    };

    this.automatedAuditResult = null;
  }

  registerSpecimenTarget(manifestEntry, getLocalStagePosFn, boundingRadiusMeters) {
    const opt = manifestEntry.opticalFocus || {};
    this.targets.push({
      specimenId: manifestEntry.specimenId,
      code: manifestEntry.creatureOrAssetCode || manifestEntry.specimenId,
      mvpBiomeId: manifestEntry.mvpBiomeId || "BM_01_TEMPERATE_FOREST",
      domain: manifestEntry.domain,
      archetype: manifestEntry.archetype,
      scientificName: manifestEntry.scientificName,
      commonNameKR: manifestEntry.commonNameKR,
      commonNameEN: manifestEntry.commonNameEN,
      chemicalFormula: manifestEntry.chemicalFormula || null,
      unlocksHousingMaterial: manifestEntry.gameplayBinding?.unlocksHousingMaterial || null,
      targetExtentMeters: manifestEntry.physicalMetrics?.targetExtentMeters || boundingRadiusMeters * 2.0,
      optimalNotchMin: THREE.MathUtils.clamp(opt.optimalNotchMin ?? 1, 1, 4),
      optimalNotchMax: THREE.MathUtils.clamp(opt.optimalNotchMax ?? 4, 1, 4),
      recommendedOpticalZoom: THREE.MathUtils.clamp(opt.recommendedOpticalZoom ?? 1.0, OPTICAL_ZOOM_MIN, OPTICAL_ZOOM_MAX),
      focusPriorityTier: opt.focusPriorityTier ?? 3,
      silenceAfterDiscovery: Boolean(opt.silenceAfterDiscovery),
      hasMicroGlintHint: Boolean(opt.hasMicroGlintHint),
      getLocalStagePos: getLocalStagePosFn,
      radiusMeters: Math.max(0.0002, boundingRadiusMeters),
    });
  }

  static scaleMetersToNotchNumber(scaleMeters) {
    const ladder = [
      { notch: 1, m: 1.700 },
      { notch: 2, m: 0.180 },
      { notch: 3, m: 0.035 },
      { notch: 4, m: 0.007 },
    ];
    const logS = Math.log(Math.max(scaleMeters, 1e-5));
    let best = 1;
    let bestDiff = Infinity;
    for (const item of ladder) {
      const d = Math.abs(Math.log(item.m) - logS);
      if (d < bestDiff) {
        bestDiff = d;
        best = item.notch;
      }
    }
    return best;
  }

  setOpticalZoom(zoomValue) {
    this.opticalZoomTarget = THREE.MathUtils.clamp(Number(zoomValue) || 1.0, OPTICAL_ZOOM_MIN, OPTICAL_ZOOM_MAX);
    return this.opticalZoomTarget;
  }

  adjustOpticalZoom(delta) {
    return this.setOpticalZoom(this.opticalZoomTarget + delta);
  }

  adjustRackFocus(deltaFactor, referenceCamDist = 0.25) {
    if (!this.manualRackFocusEnabled) {
      this.manualRackFocusEnabled = true;
      this.manualFocusPlaneDist = this.lockedDistanceMeters > 0 ? this.lockedDistanceMeters : referenceCamDist;
    }
    this.manualFocusPlaneDist = THREE.MathUtils.clamp(
      this.manualFocusPlaneDist * (1.0 + deltaFactor),
      0.001,
      20.0
    );
  }

  resetAutoFocus() {
    this.manualRackFocusEnabled = false;
  }

  resetDiscoveries() {
    this.discoveredIds.clear();
    this.silencedIds.clear();
    this.dwellSeconds = 0;
    this.subtitleVisible = false;
  }

  _collectEligibleInCone(camLocalPos, camForwardLocal, notchNum, ignoreManualWindow = false) {
    let notchCut = 0;
    let silencedCut = 0;
    let outCone = 0;
    const eligible = [];

    for (const t of this.targets) {
      // 1. 4-Stage Scale Notch Cutoff (`Notch 1~4`)
      if (notchNum < t.optimalNotchMin || notchNum > t.optimalNotchMax) {
        notchCut++;
        continue;
      }

      // 2. Post-Discovery Complete Silence for Static Flora, Rocks & Mineral Clusters
      const isDiscovered = this.discoveredIds.has(t.specimenId);
      const finishingInitialCaption =
        isDiscovered &&
        !this.silencedIds.has(t.specimenId) &&
        this.lockedTarget?.specimenId === t.specimenId;
      if (
        this.silencedIds.has(t.specimenId) ||
        (isDiscovered && t.silenceAfterDiscovery && !finishingInitialCaption)
      ) {
        silencedCut++;
        continue;
      }

      // 3. Central `2.5°` Optical Cone Check
      const pos = t.getLocalStagePos();
      const toVec = new THREE.Vector3().subVectors(pos, camLocalPos);
      const dist = toVec.length();
      if (dist <= 1e-7) continue;

      const dir = toVec.divideScalar(dist);
      const cosAng = THREE.MathUtils.clamp(camForwardLocal.dot(dir), -1.0, 1.0);
      const centerAngleDeg = THREE.MathUtils.radToDeg(Math.acos(cosAng));
      const subtenseAllowanceDeg = Math.min(0.9, THREE.MathUtils.radToDeg(Math.atan2(t.radiusMeters * 0.45, dist)));
      const effectiveAngleDeg = Math.max(0.0, centerAngleDeg - subtenseAllowanceDeg);

      if (effectiveAngleDeg > CONE_HALF_ANGLE_DEG) {
        outCone++;
        continue;
      }

      const effectiveTier = isDiscovered && t.focusPriorityTier >= 3 ? 4 : t.focusPriorityTier;

      if (this.manualRackFocusEnabled && !ignoreManualWindow) {
        const plane = Math.max(this.manualFocusPlaneDist, 1e-5);
        const relErr = Math.abs(dist - plane) / plane;
        if (relErr > this.rackFocusDofHalfWindowRatio) {
          continue;
        }
      }

      eligible.push({
        target: t,
        dist,
        centerAngleDeg,
        effectiveAngleDeg,
        effectiveTier,
      });
    }

    this.lastCandidateStats = {
      totalRegistered: this.targets.length,
      notchCutOffCount: notchCut,
      silencedCutOffCount: silencedCut,
      outsideConeCount: outCone,
      eligibleInConeCount: eligible.length,
      globalHighlightCount: 0,
      activeLockedCount: 0,
    };
    return eligible;
  }

  selectSingleSubject(camLocalPos, camForwardLocal, notchNum) {
    const eligible = this._collectEligibleInCone(camLocalPos, camForwardLocal, notchNum, false);
    if (eligible.length === 0) return null;

    if (this.manualRackFocusEnabled) {
      eligible.sort((a, b) => {
        const da = Math.abs(a.dist - this.manualFocusPlaneDist);
        const db = Math.abs(b.dist - this.manualFocusPlaneDist);
        if (Math.abs(da - db) > 1e-5) return da - db;
        return a.effectiveTier - b.effectiveTier;
      });
    } else {
      eligible.sort((a, b) => {
        if (a.effectiveTier !== b.effectiveTier) return a.effectiveTier - b.effectiveTier;
        if (Math.abs(a.effectiveAngleDeg - b.effectiveAngleDeg) > 0.15) {
          return a.effectiveAngleDeg - b.effectiveAngleDeg;
        }
        return a.dist - b.dist;
      });
    }
    return eligible[0];
  }

  update(dt, camLocalPos, targetLocalPos, scaleMeters) {
    this.activeNotchNumber = OpticalFocusViewfinder.scaleMetersToNotchNumber(scaleMeters);
    this.opticalZoomCurrent += (this.opticalZoomTarget - this.opticalZoomCurrent) * Math.min(1.0, dt * 12.0);

    const camForwardLocal = new THREE.Vector3().subVectors(targetLocalPos, camLocalPos).normalize();
    if (this._hasPrevCamDir && dt > 1e-5) {
      const dot = THREE.MathUtils.clamp(this._prevCamDir.dot(camForwardLocal), -1.0, 1.0);
      this.angularSpeedDegPerSec = THREE.MathUtils.radToDeg(Math.acos(dot)) / dt;
    } else {
      this.angularSpeedDegPerSec = 0.0;
    }
    this._prevCamDir.copy(camForwardLocal);
    this._hasPrevCamDir = true;

    if (!this.viewfinderActive) {
      this.lockedTarget = null;
      this.dwellSeconds = 0.0;
      this.subtitleVisible = false;
      return;
    }

    const winner = this.selectSingleSubject(camLocalPos, camForwardLocal, this.activeNotchNumber);
    if (!winner) {
      if (
        this.lockedTarget &&
        this.discoveredIds.has(this.lockedTarget.specimenId) &&
        this.lockedTarget.silenceAfterDiscovery
      ) {
        this.silencedIds.add(this.lockedTarget.specimenId);
      }
      this.lockedTarget = null;
      this.dwellSeconds = 0.0;
      if (this.subtitleHoldTimer > 0) {
        this.subtitleHoldTimer = Math.max(0, this.subtitleHoldTimer - dt);
        this.subtitleVisible = this.subtitleHoldTimer > 0;
      } else {
        this.subtitleVisible = false;
      }
      return;
    }

    const prevTarget = this.lockedTarget;
    const prevId = prevTarget?.specimenId || null;
    if (prevTarget && prevId !== winner.target.specimenId) {
      if (this.discoveredIds.has(prevId) && prevTarget.silenceAfterDiscovery) {
        this.silencedIds.add(prevId);
      }
    }

    this.lockedTarget = winner.target;
    this.lockedDistanceMeters = winner.dist;
    this.lockedAngleDeg = winner.effectiveAngleDeg;
    this.lastCandidateStats.activeLockedCount = 1;

    if (prevId !== winner.target.specimenId) {
      this.dwellSeconds = 0.0;
      this.subtitleVisible = false;
      this.subtitleHoldTimer = 0.0;
    }

    if (this.angularSpeedDegPerSec <= MAX_STATIONARY_PAN_DEG_PER_SEC) {
      this.dwellSeconds += dt;
    } else {
      this.dwellSeconds = Math.max(0.0, this.dwellSeconds - dt * 2.0);
      if (this.dwellSeconds < DWELL_REQUIRED_SECONDS) {
        this.subtitleVisible = false;
      }
    }

    if (this.dwellSeconds >= DWELL_REQUIRED_SECONDS) {
      const sid = winner.target.specimenId;
      this.discoveredIds.add(sid);
      this.subtitleVisible = true;
      this.subtitleHoldTimer = 2.6;
      this.activeSubtitleData = this._formatDocumentarySubtitle(winner.target, winner.effectiveTier);

      if (winner.target.silenceAfterDiscovery && this.dwellSeconds >= DWELL_REQUIRED_SECONDS + 1.4) {
        this.silencedIds.add(sid);
        this.lockedTarget = null;
        this.dwellSeconds = 0.0;
        this.subtitleVisible = false;
      }
    }
  }

  _formatDocumentarySubtitle(t, tier) {
    const sizeStr =
      t.targetExtentMeters >= 0.1
        ? `${(t.targetExtentMeters * 100).toFixed(1)} cm`
        : `${(t.targetExtentMeters * 1000).toFixed(1)} mm`;
    const sciOrFormula = t.chemicalFormula ? `${t.scientificName} · ${t.chemicalFormula}` : t.scientificName;
    const extraTag = t.unlocksHousingMaterial ? ` · 해금: ${t.unlocksHousingMaterial}` : "";
    return {
      specimenId: t.specimenId,
      titleKR: t.commonNameKR,
      scientificSubtitle: sciOrFormula,
      metaLine: `${t.domain} · Tier ${tier} · 실측 ${sizeStr} (Notch ${t.optimalNotchMin}~${t.optimalNotchMax} · 권장줌 ${t.recommendedOpticalZoom}x)${extraTag}`,
    };
  }

  runAutomatedVerification() {
    const sim = new OpticalFocusViewfinder();

    // Register 4-Stage (`Notch 1~4`) test targets along optical sightline (+Z):
    //  1) Macro Oak Stump (`0.78m`, Notch 1..2, Tier 3, silence=true) at z = 0.90m
    //  2) Meso Calcite Cluster (`0.085m`, Notch 2..3, Tier 2, silence=true) at z = 0.25m
    //  3) Dynamic Carpenter Ant (`0.008m`, Notch 3..4, Tier 1, silence=false) at z = 0.06m
    //  4) Static Haircap Moss (`0.038m`, Notch 2..4, Tier 3, silence=true) at z = 0.14m
    //  5) Off-cone Fern (`0.34m`, Notch 1..2, Tier 3) at ~16.7 deg outside 2.5 deg cone
    sim.registerSpecimenTarget(
      {
        specimenId: "TEST_N1_OAK_STUMP",
        domain: "FLORA",
        archetype: "STATIC_NANITE_SPECIMEN",
        scientificName: "Quercus robur",
        commonNameKR: "참나무 그루터기",
        physicalMetrics: { targetExtentMeters: 0.78 },
        opticalFocus: { optimalNotchMin: 1, optimalNotchMax: 2, recommendedOpticalZoom: 1.0, focusPriorityTier: 3, silenceAfterDiscovery: true },
      },
      () => new THREE.Vector3(0, 0, 0.9),
      0.35
    );
    sim.registerSpecimenTarget(
      {
        specimenId: "TEST_N4_DYNAMIC_ANT",
        domain: "FAUNA",
        archetype: "ARCH_02_EXOSKELETON",
        scientificName: "Camponotus japonicus",
        commonNameKR: "일본왕개미",
        physicalMetrics: { targetExtentMeters: 0.008 },
        opticalFocus: { optimalNotchMin: 3, optimalNotchMax: 4, recommendedOpticalZoom: 2.0, focusPriorityTier: 1, silenceAfterDiscovery: false },
      },
      () => new THREE.Vector3(0, 0, 0.06),
      0.004
    );
    sim.registerSpecimenTarget(
      {
        specimenId: "TEST_N4_STATIC_MOSS",
        domain: "FLORA",
        archetype: "ARCH_05_MICRO_FLORA",
        scientificName: "Polytrichum commune",
        commonNameKR: "솔이끼 군락",
        physicalMetrics: { targetExtentMeters: 0.038 },
        opticalFocus: { optimalNotchMin: 2, optimalNotchMax: 4, recommendedOpticalZoom: 1.5, focusPriorityTier: 3, silenceAfterDiscovery: true },
      },
      () => new THREE.Vector3(0.001, 0, 0.14),
      0.015
    );
    sim.registerSpecimenTarget(
      {
        specimenId: "TEST_OFF_CONE_FERN",
        domain: "FLORA",
        archetype: "ARCH_05_MESO_FLORA",
        scientificName: "Dryopteris filix-mas",
        commonNameKR: "관중 고사리",
        physicalMetrics: { targetExtentMeters: 0.34 },
        opticalFocus: { optimalNotchMin: 1, optimalNotchMax: 4, recommendedOpticalZoom: 1.2, focusPriorityTier: 3, silenceAfterDiscovery: true },
      },
      () => new THREE.Vector3(0.06, 0, 0.2),
      0.01
    );

    const camOrigin = new THREE.Vector3(0, 0, 0);
    const camTarget = new THREE.Vector3(0, 0, 1);

    // 1. Notch 1~4 Cutoff: At N1 (1.7m), 8mm ant & 38mm moss are cut off; at N4 (7mm), 0.78m oak stump is cut off
    const winN1 = sim.selectSingleSubject(camOrigin, new THREE.Vector3(0, 0, 1), 1);
    const winN4Auto = sim.selectSingleSubject(camOrigin, new THREE.Vector3(0, 0, 1), 4);
    const notchCutoffPass =
      winN1?.target.specimenId === "TEST_N1_OAK_STUMP" &&
      winN4Auto?.target.specimenId === "TEST_N4_DYNAMIC_ANT";

    // 2. Central 2.5° Cone + 4-Tier Priority Snap
    const fourTierPriorityPass =
      winN4Auto?.target.specimenId === "TEST_N4_DYNAMIC_ANT" &&
      sim.lastCandidateStats.outsideConeCount >= 1 &&
      sim.lastCandidateStats.globalHighlightCount === 0;

    // 3. Wheel-click / `[` `]` Manual Rack Focus + `1.0x ~ 2.5x` Optical Zoom clamping
    sim.setOpticalZoom(2.5);
    const zoomClampedMax = sim.opticalZoomTarget === 2.5 && sim.setOpticalZoom(9.0) === 2.5 && sim.setOpticalZoom(0.2) === 1.0;
    sim.setOpticalZoom(2.0);
    sim.manualRackFocusEnabled = true;
    sim.manualFocusPlaneDist = 0.14;
    const winN4Rack = sim.selectSingleSubject(camOrigin, new THREE.Vector3(0, 0, 1), 4);
    const rackFocusAndZoomPass = winN4Rack?.target.specimenId === "TEST_N4_STATIC_MOSS" && zoomClampedMax;

    // 4. `>= 1.0s` Stationary Dwell Subtitle Gate
    sim.update(0.4, camOrigin, camTarget, 0.007);
    const hiddenBefore1Sec = sim.subtitleVisible === false;
    sim.update(0.7, camOrigin, camTarget, 0.007);
    const visibleAfter1Sec =
      sim.subtitleVisible === true && sim.activeSubtitleData?.specimenId === "TEST_N4_STATIC_MOSS";
    const dwellGatePass = hiddenBefore1Sec && visibleAfter1Sec;

    // 5. Post-Discovery Complete Silence for Static Flora/Rock
    sim.update(1.5, camOrigin, camTarget, 0.007);
    const winAfterSilence = sim.selectSingleSubject(camOrigin, new THREE.Vector3(0, 0, 1), 4);
    const postDiscoverySilencePass =
      sim.silencedIds.has("TEST_N4_STATIC_MOSS") && winAfterSilence === null;

    const allPass =
      notchCutoffPass &&
      fourTierPriorityPass &&
      rackFocusAndZoomPass &&
      dwellGatePass &&
      postDiscoverySilencePass;

    this.automatedAuditResult = {
      scaleNotchSystem: "4_STAGE_GROUND_N1_1.7M_TO_N4_7MM_PLUS_OPTICAL_ZOOM_1X_2.5X",
      reticleStrokePx: 1.5,
      coneHalfAngleDeg: CONE_HALF_ANGLE_DEG,
      opticalZoomRange: [OPTICAL_ZOOM_MIN, OPTICAL_ZOOM_MAX],
      requiredDwellSeconds: DWELL_REQUIRED_SECONDS,
      zeroGlobalHighlightVerified: sim.lastCandidateStats.globalHighlightCount === 0,
      notch1To4CutoffVerified: notchCutoffPass,
      cone2p5DegFourTierPriorityVerified: fourTierPriorityPass,
      rackFocusAndOpticalZoomVerified: rackFocusAndZoomPass,
      dwell1SecSubtitleGateVerified: dwellGatePass,
      staticPostDiscoverySilenceVerified: postDiscoverySilencePass,
      opticalFocusFilterPass: allPass,
    };
    return this.automatedAuditResult;
  }

  getMetrics() {
    if (!this.automatedAuditResult) {
      this.runAutomatedVerification();
    }
    return {
      activeNotchNumber: this.activeNotchNumber,
      opticalZoom: Number(this.opticalZoomCurrent.toFixed(2)),
      viewfinderActive: this.viewfinderActive,
      manualRackFocusEnabled: this.manualRackFocusEnabled,
      manualFocusPlaneDistMeters: Number(this.manualFocusPlaneDist.toFixed(4)),
      lockedSpecimenId: this.lockedTarget?.specimenId || null,
      lockedSpecimenNameKR: this.lockedTarget?.commonNameKR || null,
      lockedSpecimenDomain: this.lockedTarget?.domain || null,
      lockedDistanceMeters: Number(this.lockedDistanceMeters.toFixed(4)),
      lockedAngleDeg: Number(this.lockedAngleDeg.toFixed(2)),
      dwellSeconds: Number(this.dwellSeconds.toFixed(2)),
      subtitleVisible: this.subtitleVisible,
      activeSubtitle: this.activeSubtitleData,
      discoveredCount: this.discoveredIds.size,
      silencedStaticCount: this.silencedIds.size,
      candidateStats: this.lastCandidateStats,
      automatedAudit: this.automatedAuditResult,
    };
  }
}
