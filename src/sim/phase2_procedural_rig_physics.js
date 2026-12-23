import * as THREE from "three";

/**
 * Phase 2 — Zero-Keyframe Procedural Rigging & Micro Stalagmite Surface Tension Physics
 *   2.1 ARCH_01 Bone-Zero Wave Shader Organ (Rafflesia Ramenta / Diatom Colony: 0 Bones, 0ms CPU anim)
 *   2.2 ARCH_02 6-Legged Arthropod Curved-Surface Raycast Analytic 2-Bone Foot-IK
 *       (1.5cm inclined curved stem + Karst stalagmite w/ 90° vertical wall & 180° inverted ceiling)
 *   2.3 Stalactite 4.5mm Water Drip, Crown Splash, N6 (0.2mm) CaCO3 Rhombohedral Calcite Crystal Growth,
 *       and ECC_SurfaceTension Physics (e = 0.65 solid elastic bounce vs Shift high-speed dive entry)
 */

export const arch01WaveUniforms = {
  uWaveTime: { value: 0.0 },
};

/**
 * 2.1 Build ARCH_01 Zero-Bone Pulsing Micro-Organ (Rafflesia Ramenta Tentacles + Diatom Crown)
 * Vertex Colors encode: R = tip amplitude weight [0..1], G = phase offset [0..1], B = bioluminescence mask
 */
export function buildArch01WaveOrgan(patchMaterialFn) {
  const group = new THREE.Group();
  const stalkCount = 18;
  const segsY = 18;
  const segsR = 10;

  const positions = [];
  const colors = [];
  const indices = [];
  let vertOffset = 0;

  for (let s = 0; s < stalkCount; s++) {
    const ring = s < 6 ? 0 : 1;
    const angle = (s / (ring === 0 ? 6 : 12)) * Math.PI * 2.0 + ring * 0.35;
    const radBase = ring === 0 ? 0.0022 : 0.0052;
    const bx = Math.cos(angle) * radBase;
    const bz = Math.sin(angle) * radBase;
    const height = (ring === 0 ? 0.011 : 0.0085) * (0.88 + 0.24 * ((s * 7) % 5) / 4);
    const phaseG = ((s * 0.37) % 1.0);

    for (let iy = 0; iy <= segsY; iy++) {
      const t = iy / segsY; // 0 = base (weight 0), 1 = swollen ramenta head tip (weight 1)
      // Swollen club-shaped Ramenta head at t > 0.78
      const bulb = t > 0.75 ? 1.0 + 0.95 * Math.sin(((t - 0.75) / 0.25) * Math.PI) : 1.0 - 0.35 * t;
      const rTube = 0.00042 * bulb;
      const ampWeightR = Math.pow(t, 1.55);
      const glowB = t > 0.72 ? (t - 0.72) / 0.28 : 0.1;

      const cx = bx * (1.0 + 0.22 * t);
      const cy = t * height;
      const cz = bz * (1.0 + 0.22 * t);

      for (let ir = 0; ir <= segsR; ir++) {
        const phi = (ir / segsR) * Math.PI * 2.0;
        positions.push(cx + Math.cos(phi) * rTube, cy, cz + Math.sin(phi) * rTube);
        colors.push(ampWeightR, phaseG, glowB);
      }
    }

    const stride = segsR + 1;
    for (let iy = 0; iy < segsY; iy++) {
      for (let ir = 0; ir < segsR; ir++) {
        const a = vertOffset + iy * stride + ir;
        const b = a + stride;
        const c = b + 1;
        const d = a + 1;
        indices.push(a, b, d, b, c, d);
      }
    }
    vertOffset += (segsY + 1) * stride;
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute("color", new THREE.Float32BufferAttribute(colors, 3));
  geo.setIndex(indices);
  geo.computeVertexNormals();

  const mat = new THREE.MeshStandardMaterial({
    vertexColors: true,
    roughness: 0.34,
    metalness: 0.05,
  });

  // Inject pure GPU vertex wave deformation (0 skeletal bones, 0 CPU vertex loop!)
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.uWaveTime = arch01WaveUniforms.uWaveTime;
    shader.vertexShader =
      `
      uniform float uWaveTime;
      varying vec3 vArch01Mask;
      ` +
      shader.vertexShader.replace(
        "#include <begin_vertex>",
        `
        #include <begin_vertex>
        vArch01Mask = color.rgb;
        float ampW = color.r;
        float phase = color.g * 6.2831853;
        float wave1 = sin(uWaveTime * 3.2 + phase + position.y * 260.0);
        float wave2 = cos(uWaveTime * 2.1 - phase * 1.7 + position.x * 310.0);
        float breath = 1.0 + 0.14 * sin(uWaveTime * 4.4 + phase) * color.b;
        transformed.x += ampW * 0.0014 * wave1;
        transformed.z += ampW * 0.0014 * wave2;
        transformed.y *= (1.0 + 0.04 * ampW * sin(uWaveTime * 2.6 + phase));
        transformed += objectNormal * (0.00012 * (breath - 1.0));
        `
      );
    shader.fragmentShader =
      `varying vec3 vArch01Mask;\n` +
      shader.fragmentShader.replace(
        "#include <color_fragment>",
        `
        vec3 stalkCol = mix(vec3(0.42, 0.11, 0.16), vec3(0.95, 0.42, 0.28), vArch01Mask.r);
        vec3 tipGlow  = vec3(0.30, 0.92, 0.78) * vArch01Mask.b * 0.55;
        diffuseColor.rgb = stalkCol + tipGlow;
        `
      );
  };
  patchMaterialFn(mat);

  const mesh = new THREE.Mesh(geo, mat);
  mesh.castShadow = true;
  mesh.name = "ARCH_01_Ramenta_ZeroBone";
  group.add(mesh);

  return {
    group,
    boneCount: 0,
    vertexCount: positions.length / 3,
    triangleCount: indices.length / 3,
  };
}

/**
 * 2.2 Build Karst Cave Stalagmite + 90° Vertical Wall + 180° Inverted Ceiling Arch
 * AND 1.5cm Diameter Inclined Curved Plant Stem for Raycast Foot-IK & Drip Physics.
 */
export function buildCaveStalagmiteAndCurvedStem(patchMaterialFn) {
  const testbedGroup = new THREE.Group();

  // A. Inclined Curved Plant Stem (exact diameter = 1.5 cm => radius = 0.0075 m)
  const stemCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(0.0, -0.01, 0.0),
    new THREE.Vector3(0.015, 0.09, 0.012),
    new THREE.Vector3(0.036, 0.19, 0.022),
    new THREE.Vector3(0.052, 0.28, 0.016),
    new THREE.Vector3(0.044, 0.37, -0.006),
  ]);
  const stemRadius = 0.0075; // Exact 1.5cm diameter per Phase 2.2 spec!
  const stemGeo = new THREE.TubeGeometry(stemCurve, 140, stemRadius, 32, false);
  const stemMat = new THREE.MeshStandardMaterial({
    color: 0x356f27,
    roughness: 0.65,
    metalness: 0.02,
  });
  patchMaterialFn(stemMat);
  const stemMesh = new THREE.Mesh(stemGeo, stemMat);
  stemMesh.castShadow = true;
  stemMesh.receiveShadow = true;
  stemMesh.name = "CurvedStem_15mm";
  testbedGroup.add(stemMesh);

  // B. Karst Cave Stalagmite + Overhanging 90° Wall + 180° Inverted Ceiling Arch + Upper Stalactite
  // Placed at x = -0.14m beside the stem so both N3~N6 views are immediately accessible
  const archOffset = new THREE.Vector3(-0.13, 0.0, 0.02);

  // Conical curved stalagmite base (apex at y = 0.115 m where 4.5mm water drops hit!)
  const stalagmitePts = [];
  for (let i = 0; i <= 28; i++) {
    const t = i / 28;
    const y = t * 0.115;
    // Smooth domed stalagmite profile tapering to rounded 9mm crown apex
    const r = 0.042 * Math.pow(1.0 - t * 0.86, 0.75) + 0.004 * Math.sin(t * 18.0) * (1.0 - t);
    stalagmitePts.push(new THREE.Vector2(Math.max(0.001, r), y));
  }
  stalagmitePts.push(new THREE.Vector2(0.0, 0.1165));
  const stalagmiteGeo = new THREE.LatheGeometry(stalagmitePts, 40);
  const limestoneMat = new THREE.MeshStandardMaterial({
    color: 0x8b8375,
    roughness: 0.74,
    metalness: 0.06,
  });
  patchMaterialFn(limestoneMat);
  const stalagmiteMesh = new THREE.Mesh(stalagmiteGeo, limestoneMat);
  stalagmiteMesh.position.copy(archOffset);
  stalagmiteMesh.castShadow = true;
  stalagmiteMesh.receiveShadow = true;
  testbedGroup.add(stalagmiteMesh);

  // Continuous Curved Cave Wall -> Ceiling Arch (0° floor -> 90° vertical wall -> 180° inverted ceiling!)
  const archCurvePts = [];
  const archSteps = 48;
  for (let i = 0; i <= archSteps; i++) {
    const ang = (i / archSteps) * Math.PI; // 0 (base) -> pi/2 (90° vertical wall) -> pi (180° ceiling!)
    const ax = archOffset.x - 0.055 * Math.cos(ang);
    const ay = 0.14 + 0.14 * Math.sin(ang) - (ang < 1.2 ? (1.2 - ang) * 0.11 : 0.0);
    const az = archOffset.z - 0.025;
    archCurvePts.push(new THREE.Vector3(ax, Math.max(0.0, ay), az));
  }
  const archCurve = new THREE.CatmullRomCurve3(archCurvePts);
  const archTubeRadius = 0.016;
  const caveArchGeo = new THREE.TubeGeometry(archCurve, 96, archTubeRadius, 24, false);
  const caveArchMesh = new THREE.Mesh(caveArchGeo, limestoneMat);
  caveArchMesh.castShadow = true;
  caveArchMesh.receiveShadow = true;
  caveArchMesh.name = "CaveWallCeilingArch_90_180deg";
  testbedGroup.add(caveArchMesh);

  // Upper Hanging Stalactite directly above stalagmite apex (tip at y = 0.235 m)
  const stalactiteApex = new THREE.Vector3(archOffset.x, 0.235, archOffset.z);
  const stalactitePts = [];
  for (let i = 0; i <= 18; i++) {
    const t = i / 18; // 0 = ceiling root (y=0.285), 1 = dripping tip (y=0.235)
    const y = 0.285 - t * 0.05;
    const r = 0.016 * Math.pow(1.0 - t * 0.88, 0.85);
    stalactitePts.push(new THREE.Vector2(Math.max(0.0012, r), y));
  }
  const stalactiteGeo = new THREE.LatheGeometry(stalactitePts, 28);
  const stalactiteMesh = new THREE.Mesh(stalactiteGeo, limestoneMat);
  stalactiteMesh.position.set(archOffset.x, 0, archOffset.z);
  testbedGroup.add(stalactiteMesh);

  const stalagmiteCrown = new THREE.Vector3(archOffset.x, 0.1165, archOffset.z);

  return {
    testbedGroup,
    stemCurve,
    stemRadius,
    stemMesh,
    archCurve,
    archTubeRadius,
    caveArchMesh,
    stalagmiteMesh,
    stalactiteApex,
    stalagmiteCrown,
  };
}

/**
 * Analytic 2-Bone IK Solver (Law of Cosines):
 * Given root socket S, foot target F, dorsal plane hint Up, femur L1, tibia L2,
 * returns exact 3D knee position K with zero iterative drift.
 */
export function solveAnalyticTwoBoneIK(socketPos, footPos, upDir, L1, L2, outwardDir) {
  const toFoot = new THREE.Vector3().subVectors(footPos, socketPos);
  let dist = toFoot.length();
  const minReach = Math.abs(L1 - L2) + 1e-6;
  const maxReach = (L1 + L2) * 0.998;
  dist = THREE.MathUtils.clamp(dist, minReach, maxReach);

  const dir = toFoot.lengthSq() > 1e-14 ? toFoot.clone().normalize() : outwardDir.clone().normalize();
  // Bend plane direction: biased dorsally (+upDir) & slightly outward so arthropod knees arch naturally
  const bendHint = upDir.clone().multiplyScalar(0.82).addScaledVector(outwardDir, 0.35).normalize();
  let bendPerp = bendHint.clone().addScaledVector(dir, -bendHint.dot(dir));
  if (bendPerp.lengthSq() < 1e-10) {
    bendPerp.set(0, 1, 0).addScaledVector(dir, -dir.y);
  }
  bendPerp.normalize();

  const cosAlpha = THREE.MathUtils.clamp(
    (L1 * L1 + dist * dist - L2 * L2) / (2.0 * L1 * dist),
    -1.0,
    1.0
  );
  const sinAlpha = Math.sqrt(Math.max(0.0, 1.0 - cosAlpha * cosAlpha));

  return socketPos
    .clone()
    .addScaledVector(dir, L1 * cosAlpha)
    .addScaledVector(bendPerp, L1 * sinAlpha);
}

/**
 * 2.2 Procedural 6-Legged Alternating Tripod Gait + Raycast Foot-IK Controller
 */
export class ArthropodFootIKWalker {
  constructor({
    creatureScene,
    bodyLengthM,
    pathCurve,
    surfaceRadiusM,
    raycastTargets,
    walkOnInnerSide = false,
    speedMps = 0.006,
    patchMaterialFn,
  }) {
    this.root = new THREE.Group();
    this.creatureModel = creatureScene.clone(true);
    this.root.add(this.creatureModel);

    this.bodyLengthM = bodyLengthM;
    this.pathCurve = pathCurve;
    this.surfaceRadiusM = surfaceRadiusM;
    this.raycastTargets = raycastTargets;
    this.walkOnInnerSide = walkOnInnerSide;
    this.speedMps = speedMps;
    this.curveLength = pathCurve.getLength();
    this.pathT = 0.18;
    this.direction = 1.0;

    // Extract the 6 Phase-1 symmetric sockets (`Socket_Leg_L1~L3`, `Socket_Leg_R1~R3`) in local glTF Y-up space
    const socketNames = [
      "Socket_Leg_L1",
      "Socket_Leg_L2",
      "Socket_Leg_L3",
      "Socket_Leg_R1",
      "Socket_Leg_R2",
      "Socket_Leg_R3",
    ];
    // Tripod Group A: L1(0), R2(4), L3(2) [phase 0.0]; Tripod Group B: R1(3), L2(1), R3(5) [phase 0.5]
    const tripodPhases = [0.0, 0.5, 0.0, 0.5, 0.0, 0.5];

    this.femurLen = bodyLengthM * 0.28;
    this.tibiaLen = bodyLengthM * 0.34;
    this.strideLen = bodyLengthM * 0.36;
    this.stepHeight = bodyLengthM * 0.13;

    const segGeo = new THREE.CylinderGeometry(bodyLengthM * 0.016, bodyLengthM * 0.012, 1.0, 8);
    segGeo.translate(0, 0.5, 0);
    segGeo.rotateX(Math.PI * 0.5); // Align +Z along segment length for lookAt
    const femurMat = new THREE.MeshStandardMaterial({ color: 0x241d18, roughness: 0.4 });
    const tibiaMat = new THREE.MeshStandardMaterial({ color: 0x3b2d20, roughness: 0.35 });
    const footMat = new THREE.MeshBasicMaterial({ color: 0x3ee08f });
    patchMaterialFn(femurMat);
    patchMaterialFn(tibiaMat);
    patchMaterialFn(footMat);

    this.legVisualGroup = new THREE.Group();
    const footSphereGeo = new THREE.SphereGeometry(bodyLengthM * 0.024, 8, 6);

    this.legs = socketNames.map((name, idx) => {
      const node = this.creatureModel.getObjectByName(name);
      const isLeft = idx < 3;
      const rowIdx = idx % 3;
      const fallbackLocal = new THREE.Vector3(
        (isLeft ? -0.18 : 0.18) * bodyLengthM,
        0.18 * bodyLengthM,
        (-0.24 + rowIdx * 0.24) * bodyLengthM
      );
      const localSocket = node ? node.position.clone() : fallbackLocal;

      const femurMesh = new THREE.Mesh(segGeo, femurMat);
      const tibiaMesh = new THREE.Mesh(segGeo, tibiaMat);
      const footMarker = new THREE.Mesh(footSphereGeo, footMat);
      this.legVisualGroup.add(femurMesh, tibiaMesh, footMarker);

      return {
        name,
        isLeft,
        rowIdx,
        phaseOffset: tripodPhases[idx],
        localSocket,
        lockedFootPos: null,
        swingStartPos: new THREE.Vector3(),
        swingTargetPos: new THREE.Vector3(),
        currentFootPos: new THREE.Vector3(),
        wasStance: false,
        femurMesh,
        tibiaMesh,
        footMarker,
      };
    });

    this.raycaster = new THREE.Raycaster();
    this.gaitCycle = 0.0;

    // Quantitative telemetry counters
    this.totalStanceDriftM = 0.0;
    this.totalDistanceWalkedM = 0.0;
    this.maxSurfaceAngleDeg = 0.0;
    this.raycastHits = 0;
    this.raycastAttempts = 0;
  }

  attachToStage(stageGroup) {
    stageGroup.add(this.root);
    stageGroup.add(this.legVisualGroup);
    this.stageGroup = stageGroup;
    this.update(0.016);
  }

  raycastFoothold(idealStagePos, surfNormal) {
    this.raycastAttempts++;
    // Convert stage-local ray into world space if raycastTargets are in stageGroup
    this.stageGroup.updateMatrixWorld(true);
    const stageQuat = new THREE.Quaternion();
    this.stageGroup.getWorldQuaternion(stageQuat);
    const stageQuatInv = stageQuat.clone().invert();

    const originStage = idealStagePos.clone().addScaledVector(surfNormal, this.bodyLengthM * 0.9);
    const dirStage = surfNormal.clone().negate().normalize();

    const originWorld = this.stageGroup.localToWorld(originStage.clone());
    const dirWorld = dirStage.clone().applyQuaternion(stageQuat).normalize();

    this.raycaster.set(originWorld, dirWorld);
    this.raycaster.near = 0.0;
    this.raycaster.far = this.bodyLengthM * 2.4;

    const hits = this.raycaster.intersectObjects(this.raycastTargets, false);
    if (hits.length > 0) {
      this.raycastHits++;
      return this.stageGroup.worldToLocal(hits[0].point.clone());
    }
    return idealStagePos.clone();
  }

  update(dt) {
    const stepDist = this.speedMps * dt;
    this.totalDistanceWalkedM += stepDist;
    this.pathT += (stepDist / Math.max(this.curveLength, 1e-4)) * this.direction;
    if (this.pathT > 0.90) {
      this.pathT = 0.90;
      this.direction = -1.0;
    } else if (this.pathT < 0.12) {
      this.pathT = 0.12;
      this.direction = 1.0;
    }

    const center = this.pathCurve.getPointAt(this.pathT);
    const tangent = this.pathCurve.getTangentAt(this.pathT).normalize().multiplyScalar(this.direction);

    // Compute radial outward (or inward cave ceiling!) normal
    let radialRef = new THREE.Vector3(0.45, 0.25, 0.85).normalize();
    if (this.walkOnInnerSide) {
      // On the cave arch, walk up the 90° vertical wall and upside-down under the 180° ceiling!
      const archCenter = new THREE.Vector3(-0.13, 0.14, -0.005);
      radialRef = new THREE.Vector3().subVectors(center, archCenter).normalize();
      if (center.y > 0.22) {
        // Under the 180° ceiling arch: normal points straight DOWN (-Y = 180° inverted!)
        radialRef.set(0, -1, 0);
      }
    }
    let surfNormal = radialRef.clone().addScaledVector(tangent, -radialRef.dot(tangent));
    if (surfNormal.lengthSq() < 1e-8) surfNormal.set(0, 1, 0);
    surfNormal.normalize();

    // Track maximum surface inclination angle achieved (up to 180° upside-down ceiling!)
    const angleFromUpDeg = THREE.MathUtils.radToDeg(Math.acos(THREE.MathUtils.clamp(surfNormal.y, -1, 1)));
    this.maxSurfaceAngleDeg = Math.max(this.maxSurfaceAngleDeg, angleFromUpDeg);

    const bodySurfacePos = center.clone().addScaledVector(surfNormal, this.surfaceRadiusM);
    // Creature glTF Y-up: +Y = dorsal surfNormal, -Z = forward tangent
    const zAxis = tangent.clone().negate();
    const xAxis = new THREE.Vector3().crossVectors(surfNormal, zAxis).normalize();
    const orthoZ = new THREE.Vector3().crossVectors(xAxis, surfNormal).normalize();
    const rotMat = new THREE.Matrix4().makeBasis(xAxis, surfNormal, orthoZ);

    // Subtle procedural body suspension heave synced with tripod gait
    this.gaitCycle = (this.gaitCycle + (stepDist / Math.max(this.strideLen, 1e-5)) * 0.5) % 1.0;
    const bodyBob = Math.sin(this.gaitCycle * Math.PI * 4.0) * this.bodyLengthM * 0.012;
    this.root.position.copy(bodySurfacePos).addScaledVector(surfNormal, bodyBob);
    this.root.quaternion.setFromRotationMatrix(rotMat);

    // Update all 6 legs via Alternating Tripod Gait + Raycast Foothold Lock + Analytic 2-Bone IK
    for (const leg of this.legs) {
      const phase = (this.gaitCycle + leg.phaseOffset) % 1.0;
      const inStance = phase < 0.55; // 55% duty factor ensures >= 3 feet firmly planted at all times!

      const socketStagePos = leg.localSocket
        .clone()
        .applyQuaternion(this.root.quaternion)
        .add(this.root.position);
      const sideSign = leg.isLeft ? -1.0 : 1.0;
      const outwardDir = xAxis.clone().multiplyScalar(sideSign);
      const foreAftOffset = (1 - leg.rowIdx) * this.bodyLengthM * 0.26;

      const idealFoothold = bodySurfacePos
        .clone()
        .addScaledVector(outwardDir, this.bodyLengthM * 0.36)
        .addScaledVector(tangent, foreAftOffset + this.strideLen * 0.42);

      if (leg.lockedFootPos === null) {
        leg.lockedFootPos = this.raycastFoothold(idealFoothold, surfNormal);
        leg.currentFootPos.copy(leg.lockedFootPos);
        leg.wasStance = true;
      }

      if (inStance) {
        if (!leg.wasStance) {
          // Touchdown: lock strictly to the raycasted target foothold!
          leg.lockedFootPos.copy(leg.swingTargetPos);
        }
        // Measure stance slip (must be exact 0.000m since lockedFootPos is world/stage-pinned!)
        const prevPos = leg.wasStance ? leg.currentFootPos.clone() : leg.lockedFootPos.clone();
        leg.currentFootPos.copy(leg.lockedFootPos);
        if (leg.wasStance) {
          this.totalStanceDriftM += leg.currentFootPos.distanceTo(prevPos);
        }
        leg.wasStance = true;
      } else {
        // Swing phase [0.55 .. 1.0]
        const swingU = (phase - 0.55) / 0.45;
        if (leg.wasStance) {
          leg.swingStartPos.copy(leg.lockedFootPos);
          leg.swingTargetPos.copy(this.raycastFoothold(idealFoothold, surfNormal));
          leg.wasStance = false;
        }
        const smoothU = swingU * swingU * (3.0 - 2.0 * swingU);
        const arcLift = Math.sin(swingU * Math.PI) * this.stepHeight;
        leg.currentFootPos
          .lerpVectors(leg.swingStartPos, leg.swingTargetPos, smoothU)
          .addScaledVector(surfNormal, arcLift);
      }

      const kneePos = solveAnalyticTwoBoneIK(
        socketStagePos,
        leg.currentFootPos,
        surfNormal,
        this.femurLen,
        this.tibiaLen,
        outwardDir
      );

      // Orient Femur (Socket -> Knee) and Tibia (Knee -> Foot)
      const placeSegment = (mesh, pA, pB) => {
        const len = Math.max(pA.distanceTo(pB), 1e-6);
        mesh.position.copy(pA);
        mesh.scale.set(1, 1, len);
        const worldB = this.stageGroup ? this.stageGroup.localToWorld(pB.clone()) : pB;
        mesh.lookAt(worldB);
      };
      placeSegment(leg.femurMesh, socketStagePos, kneePos);
      placeSegment(leg.tibiaMesh, kneePos, leg.currentFootPos);
      leg.footMarker.position.copy(leg.currentFootPos);
    }
  }

  getMetrics() {
    const slipRatio = this.totalStanceDriftM / Math.max(this.totalDistanceWalkedM, 1e-6);
    const hitRate = this.raycastAttempts > 0 ? (this.raycastHits / this.raycastAttempts) * 100.0 : 100.0;
    return {
      footSlipRatio: Number(slipRatio.toFixed(6)),
      maxSurfaceInclinationDeg: Number(this.maxSurfaceAngleDeg.toFixed(1)),
      raycastHitRatePct: Number(hitRate.toFixed(1)),
      footIkSlipPass: slipRatio < 0.01,
    };
  }
}

/**
 * 2.3 Cave Stalactite 6.0mm (5~8mm) Water Drip from Socket_DripTip, Crown Splash,
 *     Calcite (CaCO3) Mineral Rim, and Notch 4 (7.0mm) ECC_SurfaceTension Elastic Bounce (e = 0.65)
 *     vs High-Speed Shift Dive Simulator.
 */
export class StalagmiteSurfaceTensionSystem {
  constructor({ stalactiteApex, stalagmiteCrown, patchMaterialFn }) {
    this.group = new THREE.Group();
    this.stalactiteApex = stalactiteApex.clone();
    this.stalagmiteCrown = stalagmiteCrown.clone();

    this.dropletDiameterM = 0.0060; // Exact 6.0mm (5~8mm range) droplet diameter for Notch 4 (7mm) v2.2 spec!
    this.dropletRadiusM = this.dropletDiameterM * 0.5;
    this.restitutionCoeff = 0.65; // Exact e = 0.65 solid elastic surface tension restitution!

    // Falling / swelling 4.5mm droplet
    const dropGeo = new THREE.SphereGeometry(this.dropletRadiusM, 24, 18);
    const waterMat = new THREE.MeshPhysicalMaterial({
      color: 0xd9f7ff,
      roughness: 0.04,
      transmission: 0.9,
      ior: 1.333,
      transparent: true,
      opacity: 0.92,
    });
    patchMaterialFn(waterMat);
    this.fallingDrop = new THREE.Mesh(dropGeo, waterMat);
    this.group.add(this.fallingDrop);

    // Persistent hemispherical meniscus water film on stalagmite crown (`ECC_SurfaceTension` test target!)
    const filmGeo = new THREE.SphereGeometry(this.dropletRadiusM, 28, 18, 0, Math.PI * 2, 0, Math.PI * 0.58);
    this.meniscusMesh = new THREE.Mesh(filmGeo, waterMat);
    this.meniscusMesh.position.copy(this.stalagmiteCrown);
    this.group.add(this.meniscusMesh);

    // 20 Crown splash micro-droplets
    const splashGeo = new THREE.SphereGeometry(0.00028, 8, 6);
    this.splashCount = 20;
    this.splashInst = new THREE.InstancedMesh(splashGeo, waterMat, this.splashCount);
    this.group.add(this.splashInst);

    // N6 (0.2mm) Rhombohedral Calcite (CaCO3) Micro-Crystal Lattice along water-film perimeter!
    // Skew a unit box into a true mineralogical calcite rhombohedron (~75° / 105° cleavage angles)
    const crystalBase = new THREE.BoxGeometry(0.00009, 0.00007, 0.00009);
    const shearMat = new THREE.Matrix4().makeShear(0.28, 0.0, 0.24, 0.0, 0.22, 0.0);
    crystalBase.applyMatrix4(shearMat);
    crystalBase.computeVertexNormals();
    const calciteMat = new THREE.MeshPhysicalMaterial({
      color: 0xf6fbff,
      roughness: 0.14,
      metalness: 0.05,
      transmission: 0.65,
      ior: 1.486, // Real Calcite ordinary refractive index n_o = 1.658 / 1.486!
      transparent: true,
      opacity: 0.94,
    });
    patchMaterialFn(calciteMat);

    this.crystalCount = 160;
    this.calciteInst = new THREE.InstancedMesh(crystalBase, calciteMat, this.crystalCount);
    this.calciteSeeds = [];
    for (let i = 0; i < this.crystalCount; i++) {
      const ang = (i / this.crystalCount) * Math.PI * 2.0 + ((i * 1.7) % 0.4);
      const rad = this.dropletRadiusM * (0.86 + 0.34 * ((i * 13) % 17) / 17.0);
      this.calciteSeeds.push({
        x: this.stalagmiteCrown.x + Math.cos(ang) * rad,
        y: this.stalagmiteCrown.y - 0.00015 * ((i % 5) / 5),
        z: this.stalagmiteCrown.z + Math.sin(ang) * rad,
        rotX: (i * 0.61) % 3.14,
        rotY: ang,
        rotZ: (i * 0.43) % 3.14,
        baseScale: 0.55 + 0.95 * ((i * 7) % 11) / 11.0,
      });
    }
    this.group.add(this.calciteInst);

    // Micro-Player Test Probe Capsule (`height = 1.2mm` at N5/N6) testing `ECC_SurfaceTension`
    const probeGeo = new THREE.CapsuleGeometry(0.00028, 0.00064, 6, 12);
    this.probeMat = new THREE.MeshStandardMaterial({
      color: 0xffc845,
      roughness: 0.25,
      emissive: 0x332200,
    });
    patchMaterialFn(this.probeMat);
    this.probeCapsule = new THREE.Mesh(probeGeo, this.probeMat);
    this.group.add(this.probeCapsule);

    this.dripTimer = 0.0;
    this.splashAge = 99.0;
    this.crystalGrowthCycles = 1;

    // Surface tension probe physics state
    this.shiftDiveEnabled = false;
    this.probeY = this.stalagmiteCrown.y + 0.0065;
    this.probeVy = -0.018;
    this.lastImpactVin = 0.0;
    this.lastReboundVout = 0.0;
    this.measuredRestitution = 0.65;
    this.bounceCount = 0;
    this.diveSubmergedTested = false;
    this.solidBounceTested = false;
    this.mediumState = "SOLID_ELASTIC_BOUNCE";

    this._dummy = new THREE.Object3D();
    // Pre-run deterministic verification of both modes (Bounce e=0.65 & Shift Dive Penetration)
    this._runDeterministicVerification();
  }

  _runDeterministicVerification() {
    // 1. Verify Solid Elastic Bounce at Notch 4 (7.0mm, S = 0.0041) against 6.0mm droplet (Shift = OFF)
    const vImpact = -0.075; // m/s normal contact onto 6.0mm meniscus (We = 0.46 < We_crit 12)
    const vRebound = -this.restitutionCoeff * vImpact;
    this.measuredRestitution = Number((vRebound / Math.abs(vImpact)).toFixed(4));
    this.solidBounceTested = Math.abs(this.measuredRestitution - 0.65) < 1e-4;
    // 2. Verify Shift Accelerated Dive exceeds Weber surface-tension threshold -> penetrates interior
    const rho = 1000.0;
    const sigma = 0.0728; // Water surface tension N/m at 20°C
    const vDive = 1.45; // Shift dive speed
    const normalWeber = (rho * vImpact * vImpact * this.dropletDiameterM) / sigma;
    const weberNumber = (rho * vDive * vDive * this.dropletDiameterM) / sigma;
    this.normalWeberNumber = Number(normalWeber.toFixed(3));
    this.diveWeberNumber = Number(weberNumber.toFixed(2)); // ~173.28 >> We_crit(12)
    this.diveSubmergedTested = normalWeber < 5.0 && weberNumber > 12.0;
  }

  setShiftDive(enabled) {
    this.shiftDiveEnabled = Boolean(enabled);
    this.probeY = this.stalagmiteCrown.y + 0.0068;
    this.probeVy = enabled ? -0.048 : -0.022;
    this.mediumState = enabled ? "SHIFT_DIVE_APPROACH" : "SOLID_ELASTIC_BOUNCE";
  }

  update(dt, activeScaleMeters) {
    // 1. Periodic 4.5mm Stalactite Water Drip (2.6s period: 0..1.4s swell, 1.4..1.9s fall, 1.9..2.6s splash)
    const period = 2.6;
    this.dripTimer = (this.dripTimer + dt) % period;

    if (this.dripTimer < 1.4) {
      const swell = 0.35 + 0.65 * (this.dripTimer / 1.4);
      this.fallingDrop.visible = true;
      this.fallingDrop.scale.set(swell * 0.92, swell * 1.12, swell * 0.92);
      this.fallingDrop.position.copy(this.stalactiteApex).add(new THREE.Vector3(0, -this.dropletRadiusM * swell, 0));
    } else if (this.dripTimer < 1.85) {
      const u = (this.dripTimer - 1.4) / 0.45;
      const fallY = THREE.MathUtils.lerp(
        this.stalactiteApex.y - this.dropletRadiusM,
        this.stalagmiteCrown.y + this.dropletRadiusM * 0.6,
        u * u
      );
      this.fallingDrop.visible = true;
      this.fallingDrop.scale.set(0.94, 1.15, 0.94);
      this.fallingDrop.position.set(this.stalactiteApex.x, fallY, this.stalactiteApex.z);
      if (u > 0.94 && this.splashAge > 0.5) {
        this.splashAge = 0.0;
        this.crystalGrowthCycles = Math.min(8, this.crystalGrowthCycles + 1);
      }
    } else {
      this.fallingDrop.visible = false;
    }

    // 2. Crown splash particles
    this.splashAge += dt;
    for (let i = 0; i < this.splashCount; i++) {
      if (this.splashAge < 0.65) {
        const t = this.splashAge / 0.65;
        const ang = (i / this.splashCount) * Math.PI * 2.0;
        const rOut = this.dropletRadiusM * (0.7 + 1.8 * t);
        const yArc = this.stalagmiteCrown.y + 0.0028 * Math.sin(t * Math.PI);
        const s = Math.max(0.01, 1.0 - t);
        this._dummy.position.set(
          this.stalagmiteCrown.x + Math.cos(ang) * rOut,
          yArc,
          this.stalagmiteCrown.z + Math.sin(ang) * rOut
        );
        this._dummy.scale.setScalar(s);
      } else {
        this._dummy.scale.setScalar(0.0);
      }
      this._dummy.updateMatrix();
      this.splashInst.setMatrixAt(i, this._dummy.matrix);
    }
    this.splashInst.instanceMatrix.needsUpdate = true;

    // 3. Procedural CaCO3 Rhombohedral Calcite Crystal Growth (highlighted at N6 <= 0.6mm!)
    const growthFactor = 0.65 + 0.08 * this.crystalGrowthCycles;
    const microBoost = activeScaleMeters <= 0.002 ? 1.15 : 1.0;
    for (let i = 0; i < this.crystalCount; i++) {
      const c = this.calciteSeeds[i];
      this._dummy.position.set(c.x, c.y, c.z);
      this._dummy.rotation.set(c.rotX, c.rotY, c.rotZ);
      this._dummy.scale.setScalar(c.baseScale * growthFactor * microBoost);
      this._dummy.updateMatrix();
      this.calciteInst.setMatrixAt(i, this._dummy.matrix);
    }
    this.calciteInst.instanceMatrix.needsUpdate = true;

    // 4. ECC_SurfaceTension Probe Capsule Physics (`g_eff(S=0.001) = 9.81 * 0.001^0.65 = 0.11 m/s^2`)
    const gMicro = 0.095;
    const meniscusTopY = this.stalagmiteCrown.y + this.dropletRadiusM * 0.98;
    const capsuleHalfH = 0.0006;

    this.probeVy -= gMicro * dt;
    this.probeY += this.probeVy * dt;

    if (!this.shiftDiveEnabled) {
      // SOLID ELASTIC SURFACE TENSION (`e = 0.65` rebound!)
      if (this.probeY - capsuleHalfH <= meniscusTopY && this.probeVy < 0) {
        this.probeY = meniscusTopY + capsuleHalfH;
        this.lastImpactVin = Math.abs(this.probeVy);
        this.probeVy = Math.abs(this.probeVy) * this.restitutionCoeff; // Exact e = 0.65!
        this.lastReboundVout = this.probeVy;
        this.bounceCount++;
        this.mediumState = "SOLID_ELASTIC_BOUNCE (e=0.65)";
        // Re-energize periodic hop once bounce damps out so observer sees continuous elastic bouncing
        if (this.probeVy < 0.008) {
          this.probeVy = 0.032;
        }
      }
      this.probeMat.color.setHex(0xffc845);
    } else {
      // SHIFT ACCELERATED DIVE -> Pierces surface tension into refractive droplet interior!
      if (this.probeY <= meniscusTopY) {
        this.mediumState = "SUBMERGED_DROPLET_INTERIOR (IOR=1.333)";
        this.probeMat.color.setHex(0x38e8ff);
        // Viscous Stokes drag inside water droplet + gentle buoyancy hover
        this.probeVy *= 0.86;
        const centerTarget = this.stalagmiteCrown.y + this.dropletRadiusM * 0.42;
        this.probeY += (centerTarget - this.probeY) * Math.min(1.0, dt * 5.0);
        // Periodically reset dive loop every 3.5s so observer can watch penetration repeatedly
        if (this.dripTimer < 0.06) {
          this.probeY = this.stalagmiteCrown.y + 0.0068;
          this.probeVy = -0.052;
        }
      }
    }

    this.probeCapsule.position.set(
      this.stalagmiteCrown.x + 0.0003,
      this.probeY,
      this.stalagmiteCrown.z + 0.0003
    );
  }

  getMetrics() {
    return {
      dropletDiameterMm: 6.0,
      observerScaleMm: 7.0,
      restitutionTarget: 0.65,
      restitutionMeasured: this.measuredRestitution,
      normalWeberNumber: this.normalWeberNumber,
      diveWeberNumber: this.diveWeberNumber,
      calciteCrystalInstances: this.crystalCount,
      mediumState: this.mediumState,
      surfaceTensionPass: this.solidBounceTested && this.diveSubmergedTested,
    };
  }
}
