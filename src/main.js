import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";

import {
  arch01WaveUniforms,
  ArthropodFootIKWalker,
  buildArch01WaveOrgan,
  buildCaveStalagmiteAndCurvedStem,
  StalagmiteSurfaceTensionSystem,
} from "./sim/phase2_procedural_rig_physics.js";
import { EcologySymbiosisFSM } from "./sim/phase3_symbiosis_fsm.js";
import { VatBioStormManager } from "./sim/phase4_vat_swarm.js";
import { EdgeCaseRegressionSuite } from "./sim/phase5_edge_cases.js";
import { DWELL_REQUIRED_SECONDS, OpticalFocusViewfinder } from "./sim/phase6_optical_focus_viewfinder.js";

/**
 * TERRA SCALE — Pre-UE5 Pipeline & Simulation Sandbox Final Verification Gate (Phases 1~5)
 */

const R_SPHERE = 300.0;
let activeElevScale = 0.012;

const sharedPrecisionUniforms = {
  uCameraRelative: { value: 1.0 },
};

function hash3(x, y, z) {
  const h = Math.sin(x * 127.1 + y * 311.7 + z * 74.7) * 43758.5453123;
  return h - Math.floor(h);
}

function smoothNoise3(x, y, z) {
  const ix = Math.floor(x);
  const iy = Math.floor(y);
  const iz = Math.floor(z);
  const fx = x - ix;
  const fy = y - iy;
  const fz = z - iz;
  const ux = fx * fx * (3.0 - 2.0 * fx);
  const uy = fy * fy * (3.0 - 2.0 * fy);
  const uz = fz * fz * (3.0 - 2.0 * fz);
  const lerp = (a, b, t) => a + (b - a) * t;
  return lerp(
    lerp(
      lerp(hash3(ix, iy, iz), hash3(ix + 1, iy, iz), ux),
      lerp(hash3(ix, iy + 1, iz), hash3(ix + 1, iy + 1, iz), ux),
      uy
    ),
    lerp(
      lerp(hash3(ix, iy, iz + 1), hash3(ix + 1, iy, iz + 1), ux),
      lerp(hash3(ix, iy + 1, iz + 1), hash3(ix + 1, iy + 1, iz + 1), ux),
      uy
    ),
    uz
  );
}

function fbm3(x, y, z, octaves = 4) {
  let val = 0.0;
  let amp = 0.5;
  let freq = 1.0;
  let norm = 0.0;
  for (let i = 0; i < octaves; i++) {
    val += amp * (smoothNoise3(x * freq, y * freq, z * freq) * 2.0 - 1.0);
    norm += amp;
    amp *= 0.5;
    freq *= 2.07;
  }
  return val / norm;
}

function patchMaterialForPrecisionToggle(mat) {
  if (!mat || mat.userData._precisionPatched) return;
  mat.userData._precisionPatched = true;
  const prevCompile = mat.onBeforeCompile;
  mat.onBeforeCompile = (shader, renderer) => {
    if (prevCompile) prevCompile(shader, renderer);
    shader.uniforms.uCameraRelative = sharedPrecisionUniforms.uCameraRelative;
    shader.vertexShader =
      "uniform float uCameraRelative;\n" +
      shader.vertexShader.replace(
        "#include <project_vertex>",
        `
        vec4 mvPosition = vec4( transformed, 1.0 );
        #ifdef USE_BATCHING
          mvPosition = batchingMatrix * mvPosition;
        #endif
        #ifdef USE_INSTANCING
          mvPosition = instanceMatrix * mvPosition;
        #endif
        if ( uCameraRelative < 0.5 ) {
          vec4 worldPosF32 = modelMatrix * mvPosition;
          mvPosition = viewMatrix * worldPosF32;
        } else {
          mvPosition = modelViewMatrix * mvPosition;
        }
        gl_Position = projectionMatrix * mvPosition;
        `
      );
  };
  mat.needsUpdate = true;
}

const PATCH_ROTATION = new THREE.Matrix4().makeRotationFromEuler(
  new THREE.Euler(0.62, 0.48, -0.52, "XYZ")
);

function quadSphereUnitNormal(u, v) {
  const cx = (2.0 * u - 1.0) * 0.92;
  const cz = (2.0 * v - 1.0) * 0.92;
  const tx = Math.tan(cx * Math.PI * 0.25);
  const tz = Math.tan(cz * Math.PI * 0.25);
  return new THREE.Vector3(tx, 1.0, tz).normalize().applyMatrix4(PATCH_ROTATION).normalize();
}

function sampleDemBilinear(demF32, width, height, u, v) {
  const fx = THREE.MathUtils.clamp(u, 0, 1) * (width - 1);
  const fy = THREE.MathUtils.clamp(v, 0, 1) * (height - 1);
  const x0 = Math.floor(fx);
  const y0 = Math.floor(fy);
  const x1 = Math.min(width - 1, x0 + 1);
  const y1 = Math.min(height - 1, y0 + 1);
  const tx = fx - x0;
  const ty = fy - y0;
  const a = demF32[y0 * width + x0] * (1 - tx) + demF32[y0 * width + x1] * tx;
  const b = demF32[y1 * width + x0] * (1 - tx) + demF32[y1 * width + x1] * tx;
  return a + (b - a) * ty;
}

function evaluateQuadSpherePointF64(demF32, width, height, u, v) {
  const dir = quadSphereUnitNormal(u, v);
  const demMeters = sampleDemBilinear(demF32, width, height, u, v);
  const macroMicro = fbm3(dir.x * 45.0, dir.y * 45.0, dir.z * 45.0, 4) * 0.12;
  return dir.multiplyScalar(R_SPHERE + demMeters * activeElevScale + macroMicro);
}

function createTerrainBiomeMaterial(splatTexture) {
  const mat = new THREE.MeshStandardMaterial({ roughness: 0.82, metalness: 0.04 });
  mat.onBeforeCompile = (shader) => {
    shader.uniforms.uBiomeSplat = { value: splatTexture };
    shader.uniforms.uCameraRelative = sharedPrecisionUniforms.uCameraRelative;
    shader.vertexShader =
      `
      uniform float uCameraRelative;
      varying vec2 vTerrainUv;
      varying vec3 vLocalAnchorPos;
      ` +
      shader.vertexShader
        .replace(
          "#include <uv_vertex>",
          `#include <uv_vertex>\nvTerrainUv = uv;\nvLocalAnchorPos = position;`
        )
        .replace(
          "#include <project_vertex>",
          `
          vec4 mvPosition = vec4( transformed, 1.0 );
          if ( uCameraRelative < 0.5 ) {
            mvPosition = viewMatrix * (modelMatrix * mvPosition);
          } else {
            mvPosition = modelViewMatrix * mvPosition;
          }
          gl_Position = projectionMatrix * mvPosition;
          `
        );

    shader.fragmentShader =
      `
      uniform sampler2D uBiomeSplat;
      varying vec2 vTerrainUv;
      varying vec3 vLocalAnchorPos;
      float hash31(vec3 p) {
        p = fract(p * 0.1031);
        p += dot(p, p.yzx + 33.33);
        return fract((p.x + p.y) * p.z);
      }
      float valueNoise3(vec3 x) {
        vec3 i = floor(x);
        vec3 f = fract(x);
        f = f * f * (3.0 - 2.0 * f);
        return mix(
          mix(mix(hash31(i), hash31(i + vec3(1,0,0)), f.x),
              mix(hash31(i + vec3(0,1,0)), hash31(i + vec3(1,1,0)), f.x), f.y),
          mix(mix(hash31(i + vec3(0,0,1)), hash31(i + vec3(1,0,1)), f.x),
              mix(hash31(i + vec3(0,1,1)), hash31(i + vec3(1,1,1)), f.x), f.y),
          f.z
        );
      }
      ` +
      shader.fragmentShader.replace(
        "#include <map_fragment>",
        `
        vec4 w = texture2D(uBiomeSplat, vTerrainUv);
        w /= max(w.r + w.g + w.b + w.a, 0.0001);
        float nMeso  = valueNoise3(vLocalAnchorPos * 8.5);
        float nMicro = valueNoise3(vLocalAnchorPos * 260.0);
        float detail = 0.80 + 0.12 * nMeso + 0.08 * nMicro;
        vec3 colMeadow = mix(vec3(0.13, 0.36, 0.14), vec3(0.26, 0.52, 0.20), nMeso) * detail;
        vec3 colDesert = mix(vec3(0.66, 0.28, 0.15), vec3(0.82, 0.44, 0.23), nMeso) * detail;
        vec3 colSnow   = mix(vec3(0.82, 0.89, 0.96), vec3(0.98, 0.99, 1.00), nMicro);
        vec3 colOcean  = mix(vec3(0.05, 0.21, 0.36), vec3(0.58, 0.54, 0.40), smoothstep(0.35, 0.75, w.r + w.g));
        diffuseColor.rgb = w.r * colMeadow + w.g * colDesert + w.b * colSnow + w.a * colOcean;
        `
      );
  };
  mat.userData._precisionPatched = true;
  return mat;
}

function buildQuadSphereTerrain(demF32, demW, demH, anchorF64, splatTexture, anchorsJson) {
  const group = new THREE.Group();
  const segs = 220;
  const vertCount = (segs + 1) * (segs + 1);
  const positions = new Float32Array(vertCount * 3);
  const uvs = new Float32Array(vertCount * 2);
  const indices = new Uint32Array(segs * segs * 6);

  for (let iv = 0; iv <= segs; iv++) {
    const v = iv / segs;
    for (let iu = 0; iu <= segs; iu++) {
      const u = iu / segs;
      const idx = iv * (segs + 1) + iu;
      const pWorld = evaluateQuadSpherePointF64(demF32, demW, demH, u, v);
      positions[idx * 3 + 0] = pWorld.x - anchorF64.x;
      positions[idx * 3 + 1] = pWorld.y - anchorF64.y;
      positions[idx * 3 + 2] = pWorld.z - anchorF64.z;
      uvs[idx * 2 + 0] = u;
      uvs[idx * 2 + 1] = v;
    }
  }

  let ptr = 0;
  for (let iv = 0; iv < segs; iv++) {
    for (let iu = 0; iu < segs; iu++) {
      const a = iv * (segs + 1) + iu;
      const b = a + 1;
      const c = a + (segs + 1);
      const d = c + 1;
      indices[ptr++] = a;
      indices[ptr++] = c;
      indices[ptr++] = b;
      indices[ptr++] = b;
      indices[ptr++] = c;
      indices[ptr++] = d;
    }
  }

  const patchGeo = new THREE.BufferGeometry();
  patchGeo.setAttribute("position", new THREE.BufferAttribute(positions, 3));
  patchGeo.setAttribute("uv", new THREE.BufferAttribute(uvs, 2));
  patchGeo.setIndex(new THREE.BufferAttribute(indices, 1));
  patchGeo.computeVertexNormals();

  const mainPatch = new THREE.Mesh(patchGeo, createTerrainBiomeMaterial(splatTexture));
  mainPatch.receiveShadow = true;
  group.add(mainPatch);

  const globeBackGeo = new THREE.SphereGeometry(R_SPHERE - 2.2, 64, 42);
  globeBackGeo.translate(-anchorF64.x, -anchorF64.y, -anchorF64.z);
  const globeBackMat = new THREE.MeshStandardMaterial({ color: 0x163854, roughness: 0.78 });
  patchMaterialForPrecisionToggle(globeBackMat);
  group.add(new THREE.Mesh(globeBackGeo, globeBackMat));

  const oceanGeo = new THREE.SphereGeometry(R_SPHERE, 72, 48);
  oceanGeo.translate(-anchorF64.x, -anchorF64.y, -anchorF64.z);
  const oceanMat = new THREE.MeshPhysicalMaterial({
    color: 0x0e5e8a,
    roughness: 0.2,
    transparent: true,
    opacity: 0.84,
  });
  patchMaterialForPrecisionToggle(oceanMat);
  group.add(new THREE.Mesh(oceanGeo, oceanMat));

  // Render Karst Sinkhole (cyan beacon) & Giant Flora Rafflesia (gold beacon) vertical anchors on globe!
  if (anchorsJson) {
    const markerGeo = new THREE.CylinderGeometry(0.6, 0.15, 6.0, 8);
    const karstMat = new THREE.MeshBasicMaterial({ color: 0x38e8ff });
    const floraMat = new THREE.MeshBasicMaterial({ color: 0xf6c453 });
    patchMaterialForPrecisionToggle(karstMat);
    patchMaterialForPrecisionToggle(floraMat);

    for (const k of anchorsJson.karstCaveSinkholes || []) {
      const m = new THREE.Mesh(markerGeo, karstMat);
      m.position.set(
        k.spherePositionMeters[0] - anchorF64.x,
        k.spherePositionMeters[1] - anchorF64.y,
        k.spherePositionMeters[2] - anchorF64.z
      );
      group.add(m);
    }
    for (const f of anchorsJson.specialGiantFloraAnchors || []) {
      const m = new THREE.Mesh(markerGeo, floraMat);
      m.position.set(
        f.spherePositionMeters[0] - anchorF64.x,
        f.spherePositionMeters[1] - anchorF64.y,
        f.spherePositionMeters[2] - anchorF64.z
      );
      group.add(m);
    }
  }

  return group;
}

function attachSocketGizmos(creatureScene, markerRadius) {
  const socketNames = [
    "Socket_Leg_L1",
    "Socket_Leg_L2",
    "Socket_Leg_L3",
    "Socket_Leg_R1",
    "Socket_Leg_R2",
    "Socket_Leg_R3",
  ];
  const geo = new THREE.SphereGeometry(markerRadius, 10, 8);
  const matL = new THREE.MeshBasicMaterial({ color: 0x38e8ff });
  const matR = new THREE.MeshBasicMaterial({ color: 0xffc845 });
  patchMaterialForPrecisionToggle(matL);
  patchMaterialForPrecisionToggle(matR);

  let foundCount = 0;
  for (const name of socketNames) {
    const node = creatureScene.getObjectByName(name);
    if (node) {
      node.add(new THREE.Mesh(geo, name.includes("_L") ? matL : matR));
      foundCount++;
    }
  }
  return {
    foundCount,
    toggle: (vis) => {
      for (const name of socketNames) {
        const node = creatureScene.getObjectByName(name);
        if (node) node.visible = vis;
      }
    },
  };
}

function enableStaticFallbackMode(reason) {
  console.info("[TERRA SCALE] Activating static non-WebGL report fallback:", reason);
  document.body.classList.add("static-fallback-mode");
  const reportDrawer = document.getElementById("static-poc-report");
  if (reportDrawer) reportDrawer.classList.remove("webgl-collapsed");
}

function setupReportDrawerControls() {
  const reportDrawer = document.getElementById("static-poc-report");
  const btnOpen = document.getElementById("btn-toggle-report");
  const btnClose = document.getElementById("btn-close-report");
  if (!reportDrawer) return;
  if (btnOpen) {
    btnOpen.addEventListener("click", () => {
      const isHidden = reportDrawer.classList.toggle("webgl-collapsed");
      btnOpen.classList.toggle("active", !isHidden);
    });
  }
  if (btnClose) {
    btnClose.addEventListener("click", () => {
      reportDrawer.classList.add("webgl-collapsed");
      if (btnOpen) btnOpen.classList.remove("active");
    });
  }
}

async function init() {
  setupReportDrawerControls();
  const container = document.getElementById("canvas-container");

  let renderer;
  try {
    const testCanvas = document.createElement("canvas");
    const gl = testCanvas.getContext("webgl2") || testCanvas.getContext("webgl");
    if (!gl) {
      enableStaticFallbackMode("WebGL context unavailable");
      return;
    }
    renderer = new THREE.WebGLRenderer({
      antialias: true,
      powerPreference: "high-performance",
      logarithmicDepthBuffer: true,
    });
  } catch (err) {
    enableStaticFallbackMode(err?.message || "WebGLRenderer creation failed");
    return;
  }

  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.setSize(window.innerWidth, window.innerHeight);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.1;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  container.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x88b6da);
  const camera = new THREE.PerspectiveCamera(52, window.innerWidth / window.innerHeight, 0.05, 1400);

  const worldRoot = new THREE.Group();
  scene.add(worldRoot);

  // Load all processed pipeline, Universal Specimen Manifest (v2.1.0), & VAT buffers in parallel
  const [report, specimenManifest, demBuf, splatBuf, anchorsJson, swarmMeshJson, vatBuf] = await Promise.all([
    fetch("./processed/pipeline_report.json").then((r) => r.json()),
    fetch("./processed/specimen_manifest.json")
      .then((r) => (r.ok ? r.json() : { specimens: [] }))
      .catch(() => ({ specimens: [] })),
    fetch("./processed/terrain/heightmap_hydro_f32.bin").then((r) => r.arrayBuffer()),
    fetch("./processed/terrain/biome_weightmap_rgba.bin").then((r) => r.arrayBuffer()),
    fetch("./processed/terrain/planetary_anchors.json").then((r) => r.json()),
    fetch("./processed/swarm/swarm_butterfly_mesh.json").then((r) => r.json()),
    fetch("./processed/swarm/vat_butterfly_pos_f32.bin").then((r) => r.arrayBuffer()),
  ]);

  const [demH, demW] = report.terrainPipeline.gridShape;
  const [, maxElevMeters] = report.terrainPipeline.heightEncodingRangeMeters || [-1642, 3719];
  activeElevScale = 36.0 / Math.max(1500.0, maxElevMeters);

  const demF32 = new Float32Array(demBuf);
  const splatBytes = new Uint8Array(splatBuf);

  const splatTexture = new THREE.DataTexture(splatBytes, demW, demH, THREE.RGBAFormat, THREE.UnsignedByteType);
  splatTexture.minFilter = THREE.LinearFilter;
  splatTexture.magFilter = THREE.LinearFilter;
  splatTexture.wrapS = THREE.ClampToEdgeWrapping;
  splatTexture.wrapT = THREE.ClampToEdgeWrapping;
  splatTexture.colorSpace = THREE.NoColorSpace;
  splatTexture.premultiplyAlpha = false;
  splatTexture.needsUpdate = true;

  const anchorU = 0.35;
  const anchorV = 0.33;
  const anchorF64 = evaluateQuadSpherePointF64(demF32, demW, demH, anchorU, anchorV);

  const upVec = anchorF64.clone().normalize();
  const refAxis = Math.abs(upVec.y) < 0.9 ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(1, 0, 0);
  const eastVec = new THREE.Vector3().crossVectors(refAxis, upVec).normalize();
  const northVec = new THREE.Vector3().crossVectors(upVec, eastVec).normalize();
  const localFrameQuat = new THREE.Quaternion().setFromRotationMatrix(
    new THREE.Matrix4().makeBasis(eastVec, upVec, northVec)
  );
  const localToPlanetF64 = (vLocal) => vLocal.clone().applyQuaternion(localFrameQuat).add(anchorF64);

  // Spherical lighting
  const hemiLight = new THREE.HemisphereLight(0xdbeeff, 0x3b4d36, 1.1);
  hemiLight.position.copy(upVec).multiplyScalar(50);
  scene.add(hemiLight);

  const sunDir = new THREE.Vector3(0.55, 0.74, 0.38).normalize().applyQuaternion(localFrameQuat);
  const sunLight = new THREE.DirectionalLight(0xfff4e0, 2.3);
  sunLight.position.copy(sunDir).multiplyScalar(120);
  sunLight.castShadow = true;
  sunLight.shadow.mapSize.set(1024, 1024);
  scene.add(sunLight);
  scene.add(sunLight.target);

  const fillLight = new THREE.DirectionalLight(0x9fd8ff, 0.85);
  fillLight.position.copy(sunDir).negate().addScaledVector(upVec, 0.6).multiplyScalar(40);
  scene.add(fillLight);

  // 1. R=300m QuadSphere + Karst Sinkhole / Giant Flora Vertical Anchors
  worldRoot.add(buildQuadSphereTerrain(demF32, demW, demH, anchorF64, splatTexture, anchorsJson));

  // 2. Local Spherical Stage
  const stage = new THREE.Group();
  stage.quaternion.copy(localFrameQuat);
  worldRoot.add(stage);

  // Micro ground carpet
  const carpetGeo = new THREE.CircleGeometry(0.95, 48);
  carpetGeo.rotateX(-Math.PI * 0.5);
  const carpetMat = new THREE.MeshStandardMaterial({ color: 0x2d5a24, roughness: 0.9 });
  patchMaterialForPrecisionToggle(carpetMat);
  const carpet = new THREE.Mesh(carpetGeo, carpetMat);
  carpet.position.y = 0.0005;
  carpet.receiveShadow = true;
  stage.add(carpet);

  // Phase 2 Testbed: 1.5cm Curved Plant Stem + Karst Cave Stalagmite (90° Wall & 180° Ceiling Arch)
  const testbed = buildCaveStalagmiteAndCurvedStem(patchMaterialForPrecisionToggle);
  stage.add(testbed.testbedGroup);

  // Phase 2.1: ARCH_01 Zero-Bone Wave Shader Organ (Rafflesia Ramenta Cluster beside stalagmite base)
  const arch01Organ = buildArch01WaveOrgan(patchMaterialForPrecisionToggle);
  arch01Organ.group.position.set(-0.075, 0.0, 0.045);
  stage.add(arch01Organ.group);

  // Load Phase-1 Symmetry-Normalized Smithsonian CC0 `.glb` creatures
  const loader = new GLTFLoader();
  const loadGlb = (url) => new Promise((res, rej) => loader.load(url, res, undefined, rej));
  const [macroGltf, mesoGltf, microGltf] = await Promise.all([
    loadGlb("./processed/creatures/macro_butterfly_or_fox.glb"),
    loadGlb("./processed/creatures/meso_ladybug.glb"),
    loadGlb("./processed/creatures/micro_aphid.glb"),
  ]);

  const patchGlb = (root) => {
    root.traverse((ch) => {
      if (ch.isMesh) {
        ch.castShadow = true;
        ch.receiveShadow = true;
        const mats = Array.isArray(ch.material) ? ch.material : [ch.material];
        mats.forEach(patchMaterialForPrecisionToggle);
      }
    });
  };
  patchGlb(macroGltf.scene);
  patchGlb(mesoGltf.scene);
  patchGlb(microGltf.scene);

  const mesoSockets = attachSocketGizmos(mesoGltf.scene, 0.00022);
  const microSockets = attachSocketGizmos(microGltf.scene, 0.000065);

  // Place Macro Hero (`0.60m` Lithodidae King Crab) 1:1 on ground beside stem & cave outcrop
  macroGltf.scene.position.set(0.36, 0.0, -0.04);
  macroGltf.scene.rotation.y = -0.5;
  stage.add(macroGltf.scene);

  // Step 4: Instantiate 4-Tier Optical Focus Viewfinder & load all 5-Kingdom processed specimens (`v2.1.0`)
  const opticalViewfinder = new OpticalFocusViewfinder();
  opticalViewfinder.runAutomatedVerification();

  const extraSpecimenEntries = (specimenManifest.specimens || []).filter((s) => !s.legacyAliasId);
  const loadedExtraSpecimens = await Promise.all(
    extraSpecimenEntries.map(async (spec) => {
      const url = spec.outputs?.webGlbPath || `./processed/specimens/${spec.specimenId.toLowerCase()}.glb`;
      try {
        const gltf = await loadGlb(url);
        patchGlb(gltf.scene);
        const posArr = spec.gameplayBinding?.stagePlacementLocalMeters || [0, 0, 0];
        gltf.scene.position.set(posArr[0], posArr[1], posArr[2]);
        gltf.scene.rotation.y = spec.gameplayBinding?.stageYawRad || 0;
        stage.add(gltf.scene);
        return { spec, object3d: gltf.scene };
      } catch (e) {
        console.warn("[TERRA SCALE] Optional specimen load skipped:", spec.specimenId, e);
        return null;
      }
    })
  );

  // Register all 12 real specimens (3 core dynamic fauna + 9 additional 5-Kingdom scans/crystals) in Optical Viewfinder
  const byLegacy = Object.fromEntries(
    (specimenManifest.specimens || []).filter((s) => s.legacyAliasId).map((s) => [s.legacyAliasId, s])
  );
  if (byLegacy.macro_butterfly_or_fox) {
    opticalViewfinder.registerSpecimenTarget(
      byLegacy.macro_butterfly_or_fox,
      () => macroGltf.scene.position.clone().add(new THREE.Vector3(0, 0.14, 0)),
      0.28
    );
  }

  // Place a multi-depth Rack Focus sightline cluster near `refMeso` (`N4 8mm` / `N3 3.2cm`) so foreground Tier-1 Beetle,
  // midground Tier-3 Haircap Moss, and background Tier-2 Quartz Crystal align cleanly inside the 2.5° cone on Phase 6!
  for (const item of loadedExtraSpecimens) {
    if (!item) continue;
    const halfExt = (item.spec.physicalMetrics?.targetExtentMeters || 0.02) * 0.5;
    opticalViewfinder.registerSpecimenTarget(
      item.spec,
      () => item.object3d.position.clone().add(new THREE.Vector3(0, halfExt * 0.5, 0)),
      halfExt
    );
  }

  // Phase 2.2: Two Procedural 6-Legged Alternating Tripod Raycast Analytic Foot-IK Walkers!
  //   Walker A (`7.0mm` CR_14 Beetle): Crawls up the 90° vertical cave wall & upside-down under the 180° ceiling arch!
  const caveWallWalker = new ArthropodFootIKWalker({
    creatureScene: mesoGltf.scene,
    bodyLengthM: 0.007,
    pathCurve: testbed.archCurve,
    surfaceRadiusM: testbed.archTubeRadius,
    raycastTargets: [testbed.caveArchMesh, testbed.stalagmiteMesh],
    walkOnInnerSide: true,
    speedMps: 0.014,
    patchMaterialFn: patchMaterialForPrecisionToggle,
  });
  caveWallWalker.attachToStage(stage);

  //   Walker B (`4.5mm` CR_02 Micro Arthropod on Notch 4): Crawls along lower section of the 1.5cm curved plant stem
  const stemMicroWalker = new ArthropodFootIKWalker({
    creatureScene: microGltf.scene,
    bodyLengthM: byLegacy.micro_aphid?.physicalMetrics?.targetExtentMeters || 0.0045,
    pathCurve: testbed.stemCurve,
    surfaceRadiusM: testbed.stemRadius,
    raycastTargets: [testbed.stemMesh],
    walkOnInnerSide: false,
    speedMps: 0.0055,
    patchMaterialFn: patchMaterialForPrecisionToggle,
  });
  stemMicroWalker.attachToStage(stage);

  // Also keep a stationary reference pair on the stem at t=0.38 & t=0.42 so N4/N5 Camera-Relative jitter test
  // has a rock-steady close-up reference specimen!
  const refMeso = mesoGltf.scene.clone(true);
  const refMicro = microGltf.scene.clone(true);
  const placeStaticRefOnStem = (obj, t, ang) => {
    const c = testbed.stemCurve.getPointAt(t);
    const tan = testbed.stemCurve.getTangentAt(t).normalize();
    const fRef = new THREE.Vector3(0.48, 0, 0.88).normalize();
    const fNorm = fRef.clone().addScaledVector(tan, -fRef.dot(tan)).normalize();
    const sNorm = new THREE.Vector3().crossVectors(tan, fNorm).normalize();
    const outN = fNorm.multiplyScalar(Math.cos(ang)).addScaledVector(sNorm, Math.sin(ang)).normalize();
    obj.position.copy(c).addScaledVector(outN, testbed.stemRadius);
    const zAx = tan.clone().negate();
    const xAx = new THREE.Vector3().crossVectors(outN, zAx).normalize();
    const oZ = new THREE.Vector3().crossVectors(xAx, outN).normalize();
    obj.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(xAx, outN, oZ));
    return obj.position.clone().addScaledVector(outN, 0.001);
  };
  const targetRefN4 = placeStaticRefOnStem(refMeso, 0.36, 0.02);
  const targetRefN5 = placeStaticRefOnStem(refMicro, 0.41, -0.04);
  stage.add(refMeso, refMicro);

  if (byLegacy.meso_ladybug) {
    opticalViewfinder.registerSpecimenTarget(byLegacy.meso_ladybug, () => targetRefN4.clone(), 0.0035);
  }
  if (byLegacy.micro_aphid) {
    opticalViewfinder.registerSpecimenTarget(byLegacy.micro_aphid, () => targetRefN5.clone(), 0.0009);
  }

  // Phase 2.3: Stalactite 4.5mm Drip + Crown Splash + N6 (0.2mm) CaCO3 Calcite Crystals + ECC_SurfaceTension
  const surfaceTensionSys = new StalagmiteSurfaceTensionSystem({
    stalactiteApex: testbed.stalactiteApex,
    stalagmiteCrown: testbed.stalagmiteCrown,
    patchMaterialFn: patchMaterialForPrecisionToggle,
  });
  stage.add(surfaceTensionSys.group);

  // Phase 3: INT_01 Honeydew Symbiosis & Predator Intercept Finite State Machine on 1.5cm Curved Stem
  const ecologyFsm = new EcologySymbiosisFSM({
    stemCurve: testbed.stemCurve,
    stemRadius: testbed.stemRadius,
    mesoTemplate: mesoGltf.scene,
    microTemplate: microGltf.scene,
    patchMaterialFn: patchMaterialForPrecisionToggle,
  });
  stage.add(ecologyFsm.group);

  // Phase 4: 25,000-Instance GPU VAT Bio-Storm + Tier C <-> Tier B <-> Tier A Seamless Swap
  const vatStorm = new VatBioStormManager({
    meshJson: swarmMeshJson,
    vatFloat32Buf: vatBuf,
    patchMaterialFn: patchMaterialForPrecisionToggle,
  });
  stage.add(vatStorm.group);

  // Phase 5: EC-01 (2cm Crevice Expansion) & EC-02/03 (Moving Carrier Hitchhike + S>0.05 Detach)
  const edgeCaseSuite = new EdgeCaseRegressionSuite({
    patchMaterialFn: patchMaterialForPrecisionToggle,
  });
  stage.add(edgeCaseSuite.group);

  // 4-Stage Fixed Ground Scale System (Notch 1: 1.7m, Notch 2: 18cm, Notch 3: 3.5cm, Notch 4: 7mm)
  // + Separate Stratospheric Orbital Globe Mode (`M` key, +15km) + RMB Optical Zoom (1.0x ~ 2.5x)
  const targetN1 = new THREE.Vector3(0.1, 0.16, 0.02);
  const targetN2 = new THREE.Vector3(-0.08, 0.11, 0.09); // Frames 18cm butterfly / fern / waterlily blossom
  const targetN3 = testbed.stemCurve.getPointAt(0.58); // Frames 3.5cm tree frog, mushroom, crystal clusters & stem FSM
  const MAX_NOTCH_IDX = 3; // 4 ground notches: indices 0 (N1), 1 (N2), 2 (N3), 3 (N4)

  const NOTCHES = [
    { id: "N1", notchNum: 1, scaleMeters: 1.7, scaleFactor: 1.0, targetLocal: targetN1, distance: 1.45, near: 0.05, far: 1400, fov: 50, yaw: 0.45, pitch: 0.14 },
    { id: "N2", notchNum: 2, scaleMeters: 0.18, scaleFactor: 0.1059, targetLocal: targetN2, distance: 0.34, near: 0.008, far: 1300, fov: 51, yaw: 0.46, pitch: 0.16 },
    { id: "N3", notchNum: 3, scaleMeters: 0.035, scaleFactor: 0.0206, targetLocal: targetN3, distance: 0.105, near: 0.002, far: 1200, fov: 52, yaw: 0.48, pitch: 0.15 },
    { id: "N4", notchNum: 4, scaleMeters: 0.007, scaleFactor: 0.0041, targetLocal: targetRefN4, distance: 0.0145, near: 0.00035, far: 1200, fov: 54, yaw: 0.52, pitch: 0.18 },
  ];

  const state = {
    sliderTarget: 0.0,
    sliderCurrent: 0.0,
    customTargetOverride: null,
    orbitOverview: false,
    cameraRelative: true,
    microDrift: true,
    showSockets: true,
    activePhaseTab: 1,
    userYawOffset: 0.0,
    userPitchOffset: 0.0,
    fps: 60,
  };

  // UI Bindings
  const sliderEl = document.getElementById("scale-slider");
  const sliderReadoutEl = document.getElementById("slider-readout");
  const hudFpsEl = document.getElementById("hud-fps");
  const hudNotchEl = document.getElementById("hud-notch");
  const hudDrawCallsEl = document.getElementById("hud-drawcalls");
  const hudCamRelEl = document.getElementById("hud-camrel-state");
  const hudTiersEl = document.getElementById("hud-tiers");
  const hudIkLiveEl = document.getElementById("hud-ik-live");
  const hudDropLiveEl = document.getElementById("hud-drop-live");
  const hudFsmLiveEl = document.getElementById("hud-fsm-live");
  const hudFsmLogEl = document.getElementById("hud-fsm-log");
  const hudOpticalLiveEl = document.getElementById("hud-optical-live");

  const opticalReticleEl = document.getElementById("optical-focus-reticle");
  const reticleDwellArcEl = document.getElementById("reticle-dwell-arc");
  const reticleRackBadgeEl = document.getElementById("reticle-rack-badge");
  const reticleZoomBadgeEl = document.getElementById("reticle-zoom-badge");
  const docSubtitleEl = document.getElementById("documentary-subtitle");
  const docSubTitleEl = document.getElementById("doc-sub-title");
  const docSubSciEl = document.getElementById("doc-sub-sci");
  const docSubMetaEl = document.getElementById("doc-sub-meta");

  const btnOpticalZoom = document.getElementById("btn-optical-zoom");
  const btnRackFocus = document.getElementById("btn-rack-focus");
  const btnResetCodex = document.getElementById("btn-reset-codex");
  const gateHarvestValEl = document.getElementById("gate-harvest-val");
  const gateUe5ValEl = document.getElementById("gate-ue5-val");
  const loadedSpecTotal = (specimenManifest.specimens || []).length;
  if (loadedSpecTotal > 0) {
    if (gateHarvestValEl) gateHarvestValEl.textContent = `PASS ${loadedSpecTotal}종`;
    if (gateUe5ValEl) gateUe5ValEl.textContent = `READY ${loadedSpecTotal}종`;
  }
  const btnClearResin = document.getElementById("btn-clear-resin");
  const btnShiftDive = document.getElementById("btn-shift-dive");
  const btnToggleCamRel = document.getElementById("btn-toggle-camrel");
  const camRelBtnText = document.getElementById("camrel-btn-text");
  const btnToggleDrift = document.getElementById("btn-toggle-drift");
  const btnToggleSockets = document.getElementById("btn-toggle-sockets");
  const btnOrbitOverview = document.getElementById("btn-orbit-overview");
  const notchBtns = Array.from(document.querySelectorAll(".notch-btn"));
  const phaseBtns = Array.from(document.querySelectorAll(".phase-btn"));
  const swarmBtns = Array.from(document.querySelectorAll(".swarm-btn"));

  function toggleOrbitalGlobeMode(forceState) {
    state.orbitOverview = typeof forceState === "boolean" ? forceState : !state.orbitOverview;
    btnOrbitOverview.classList.toggle("active", state.orbitOverview);
  }

  function syncOpticalZoomUi() {
    const z = opticalViewfinder.opticalZoomTarget;
    if (btnOpticalZoom) {
      btnOpticalZoom.textContent = `광학 줌: ${z.toFixed(1)}x (우클릭+휠)`;
      btnOpticalZoom.classList.toggle("pass", z > 1.02);
    }
    if (reticleZoomBadgeEl) {
      reticleZoomBadgeEl.textContent = `${z.toFixed(1)}x`;
      reticleZoomBadgeEl.classList.toggle("hidden", z <= 1.02);
    }
  }

  function setNotchTarget(val, clearOverride = true) {
    state.orbitOverview = false;
    btnOrbitOverview.classList.remove("active");
    if (clearOverride) state.customTargetOverride = null;
    state.sliderTarget = THREE.MathUtils.clamp(val, 0, MAX_NOTCH_IDX);
    sliderEl.value = state.sliderTarget.toFixed(3);
    const nearest = Math.round(state.sliderTarget);
    notchBtns.forEach((b, idx) => b.classList.toggle("active", idx === nearest));
  }

  function focusPhasePreset(phaseNum) {
    state.activePhaseTab = phaseNum;
    phaseBtns.forEach((b) => b.classList.toggle("active", Number(b.dataset.phase) === phaseNum));
    state.userYawOffset = 0;
    state.userPitchOffset = 0;

    if (phaseNum === 1) {
      setNotchTarget(3, true); // N4 7mm symmetric arthropod & 3-biome close-up
    } else if (phaseNum === 2) {
      // Frame the Cave Stalactite 6.0mm drip + 90°/180° ceiling Foot-IK walker + ARCH_01 wave organ
      state.customTargetOverride = new THREE.Vector3(-0.13, 0.145, 0.01);
      setNotchTarget(1.85, false);
    } else if (phaseNum === 3) {
      // Frame the 1.5cm stem INT_01 FSM (Aphids + Honeydew + Ants + Resin + Predator) at Notch 3 (3.5cm)
      state.customTargetOverride = testbed.stemCurve.getPointAt(0.60);
      setNotchTarget(2.0, false);
    } else if (phaseNum === 4) {
      // Frame the Golden Butterfly VAT Vortex + promoted Tier A close-up actors at Notch 2 (18cm)
      state.customTargetOverride = new THREE.Vector3(0.05, 0.22, 0.02);
      setNotchTarget(1.1, false);
    } else if (phaseNum === 5) {
      // Frame EC-01 2cm rock crevice & EC-02/03 flying carrier hitchhike
      state.customTargetOverride = new THREE.Vector3(0.14, 0.12, 0.14);
      setNotchTarget(1.0, false);
    } else if (phaseNum === 6) {
      // Phase 6 Optical Viewfinder, 1.0x~2.5x Zoom & Rack Focus Preset at Notch 4 (7mm)
      opticalViewfinder.resetAutoFocus();
      opticalViewfinder.setOpticalZoom(1.5);
      syncOpticalZoomUi();
      state.customTargetOverride = targetRefN4.clone();
      setNotchTarget(3.0, false);
    }
  }

  phaseBtns.forEach((btn) => {
    btn.addEventListener("click", () => focusPhasePreset(Number(btn.dataset.phase)));
  });

  sliderEl.addEventListener("input", (e) => setNotchTarget(parseFloat(e.target.value), true));
  notchBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      state.userYawOffset = 0;
      state.userPitchOffset = 0;
      setNotchTarget(parseFloat(btn.dataset.notch), true);
    });
  });

  // Phase 3 [E] Clear Resin Blockage Trigger
  function handleClearResin() {
    const nowBlocked = ecologyFsm.triggerPlayerClearResin();
    if (!nowBlocked) {
      btnClearResin.textContent = "[E] 수로 개통 완료 (재차단 테스트)";
      btnClearResin.classList.remove("warn");
      btnClearResin.classList.add("pass");
    } else {
      btnClearResin.textContent = "[E] 수지 장애물 제거 (수로 개통)";
      btnClearResin.classList.add("warn");
      btnClearResin.classList.remove("pass");
    }
  }
  btnClearResin.addEventListener("click", handleClearResin);
  window.addEventListener("keydown", (e) => {
    if (e.code === "KeyE") handleClearResin();
    if (e.code === "KeyM") toggleOrbitalGlobeMode();
    if (e.key === "]") {
      opticalViewfinder.adjustRackFocus(0.32, 0.08);
      syncRackFocusBtn();
    } else if (e.key === "[") {
      opticalViewfinder.adjustRackFocus(-0.24, 0.08);
      syncRackFocusBtn();
    } else if (e.key === "=" || e.key === "+") {
      opticalViewfinder.adjustOpticalZoom(0.25);
      syncOpticalZoomUi();
    } else if (e.key === "-") {
      opticalViewfinder.adjustOpticalZoom(-0.25);
      syncOpticalZoomUi();
    }
  });

  if (btnOpticalZoom) {
    const zoomSteps = [1.0, 1.5, 2.0, 2.5];
    btnOpticalZoom.addEventListener("click", () => {
      const cur = opticalViewfinder.opticalZoomTarget;
      const nextIdx = (zoomSteps.findIndex((z) => Math.abs(z - cur) < 0.15) + 1) % zoomSteps.length;
      opticalViewfinder.setOpticalZoom(zoomSteps[nextIdx]);
      syncOpticalZoomUi();
    });
  }

  function syncRackFocusBtn() {
    if (!btnRackFocus) return;
    if (opticalViewfinder.manualRackFocusEnabled) {
      btnRackFocus.textContent = `Rack Focus: 수동 ${formatMetric(opticalViewfinder.manualFocusPlaneDist)} (AUTO 복귀 클릭)`;
      btnRackFocus.classList.add("pass");
    } else {
      btnRackFocus.textContent = "Rack Focus (휠클릭 / ])";
      btnRackFocus.classList.remove("pass");
    }
  }

  if (btnRackFocus) {
    btnRackFocus.addEventListener("click", () => {
      if (opticalViewfinder.manualRackFocusEnabled) {
        opticalViewfinder.resetAutoFocus();
      } else {
        opticalViewfinder.adjustRackFocus(0.45, 0.06);
      }
      syncRackFocusBtn();
    });
  }

    if (btnResetCodex) {
    btnResetCodex.addEventListener("click", () => {
      opticalViewfinder.resetDiscoveries();
      opticalViewfinder.resetAutoFocus();
      opticalViewfinder.setOpticalZoom(1.0);
      syncRackFocusBtn();
      syncOpticalZoomUi();
    });
  }

  renderer.domElement.addEventListener("contextmenu", (e) => e.preventDefault());
  renderer.domElement.addEventListener("mousedown", (e) => {
    if (e.button === 2) opticalViewfinder.rmbHeld = true;
    // RMB + Middle-Wheel Click (or Middle-Wheel Click alone) cycles/pushes ManualFocusPlaneDist Rack Focus!
    if (e.button === 1) {
      e.preventDefault();
      opticalViewfinder.adjustRackFocus(0.35, 0.08);
      syncRackFocusBtn();
    }
  });
  window.addEventListener("mouseup", (e) => {
    if (e.button === 2) opticalViewfinder.rmbHeld = false;
  });

  // Phase 2.3 Shift Dive Surface Tension Toggle
  btnShiftDive.addEventListener("click", () => {
    const next = !surfaceTensionSys.shiftDiveEnabled;
    surfaceTensionSys.setShiftDive(next);
    btnShiftDive.classList.toggle("pass", next);
    btnShiftDive.textContent = next
      ? "6mm 물방울: Shift 다이빙(굴절 진입 ON)"
      : "6mm 물방울: 탄성(e=0.65) ⇄ Shift 다이빙";
  });

  // Phase 4 Swarm Count Toggle (1,000 / 10,000 / 25,000)
  swarmBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const cnt = Number(btn.dataset.count);
      vatStorm.setSwarmCount(cnt);
      swarmBtns.forEach((b) => b.classList.toggle("active", b === btn));
    });
  });

  function setCameraRelative(enabled) {
    state.cameraRelative = Boolean(enabled);
    sharedPrecisionUniforms.uCameraRelative.value = state.cameraRelative ? 1.0 : 0.0;
    btnToggleCamRel.classList.toggle("jitter-off", !state.cameraRelative);
    camRelBtnText.textContent = state.cameraRelative
      ? "Camera-Relative Rendering: ON (떨림 방지)"
      : "Camera-Relative Rendering: OFF (R=300m Float32 지터)";
  }
  btnToggleCamRel.addEventListener("click", () => setCameraRelative(!state.cameraRelative));

  btnToggleDrift.addEventListener("click", () => {
    state.microDrift = !state.microDrift;
    btnToggleDrift.classList.toggle("active", state.microDrift);
    btnToggleDrift.textContent = `미세 공전: ${state.microDrift ? "ON" : "OFF"}`;
  });

  btnToggleSockets.addEventListener("click", () => {
    state.showSockets = !state.showSockets;
    mesoSockets.toggle(state.showSockets);
    microSockets.toggle(state.showSockets);
    btnToggleSockets.classList.toggle("active", state.showSockets);
    btnToggleSockets.textContent = `관절 소켓: ${state.showSockets ? "ON" : "OFF"}`;
  });

  btnOrbitOverview.addEventListener("click", () => {
    toggleOrbitalGlobeMode();
  });

  renderer.domElement.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      // Right-Mouse Held + Wheel: Smooth Optical Zoom (`1.0x ~ 2.5x`) without changing character scale notch!
      if (opticalViewfinder.rmbHeld && !state.orbitOverview) {
        opticalViewfinder.adjustOpticalZoom(-e.deltaY * 0.0025);
        syncOpticalZoomUi();
        return;
      }
      if (state.orbitOverview && e.deltaY > 0) {
        toggleOrbitalGlobeMode(false);
      }
      setNotchTarget(state.sliderTarget + e.deltaY * 0.0022, false);
    },
    { passive: false }
  );

  let dragging = false;
  let px = 0;
  let py = 0;
  renderer.domElement.addEventListener("pointerdown", (e) => {
    dragging = true;
    px = e.clientX;
    py = e.clientY;
  });
  window.addEventListener("pointerup", () => {
    dragging = false;
  });
  window.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    state.userYawOffset -= (e.clientX - px) * 0.0065;
    state.userPitchOffset = THREE.MathUtils.clamp(state.userPitchOffset + (e.clientY - py) * 0.0055, -0.55, 0.85);
    px = e.clientX;
    py = e.clientY;
  });

  window.addEventListener("resize", () => {
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(window.innerWidth, window.innerHeight);
  });

  const formatMetric = (m) => {
    if (m >= 0.1) return `${m.toFixed(2)} m`;
    if (m >= 0.01) return `${(m * 100).toFixed(2)} cm`;
    return `${(m * 1000).toFixed(2)} mm`;
  };

  // Programmatic Diagnostics API for Automated Audit
  window.__TERRA_INSPECTOR__ = {
    focusPhase: focusPhasePreset,
    setNotchIndex: (idx) => {
      setNotchTarget(idx, true);
      state.sliderCurrent = state.sliderTarget;
    },
    setSwarmCount: (n) => vatStorm.setSwarmCount(n),
    triggerClearResin: handleClearResin,
    setShiftDive: (on) => surfaceTensionSys.setShiftDive(on),
    setCameraRelative,
    setOrbitalGlobeMode: (on) => toggleOrbitalGlobeMode(Boolean(on)),
    setOpticalZoom: (z) => {
      opticalViewfinder.setOpticalZoom(z);
      syncOpticalZoomUi();
    },
    verifyOpticalFocusGate: () => opticalViewfinder.runAutomatedVerification(),
    adjustRackFocus: (delta) => {
      opticalViewfinder.adjustRackFocus(delta, 0.08);
      syncRackFocusBtn();
    },
    resetOpticalAutoFocus: () => {
      opticalViewfinder.resetAutoFocus();
      syncRackFocusBtn();
    },
    getDiagnostics: () => ({
      gates: report.verificationGates,
      specimenCount: (specimenManifest.specimens || []).length,
      opticalFocus: opticalViewfinder.getMetrics(),
      phase2: {
        arch01BoneCount: arch01Organ.boneCount,
        caveWalkerIK: caveWallWalker.getMetrics(),
        stemWalkerIK: stemMicroWalker.getMetrics(),
        surfaceTension: surfaceTensionSys.getMetrics(),
      },
      phase3Fsm: ecologyFsm.getMetrics(),
      phase4Vat: vatStorm.getMetrics(),
      phase5EdgeCases: edgeCaseSuite.getMetrics(),
      rendererDrawCalls: renderer.info.render.calls,
      fps: state.fps,
    }),
  };

  // Main Simulation & Camera-Relative Render Loop
  let lastNow = performance.now();
  let hudTimer = 0;

  function animate(now) {
    requestAnimationFrame(animate);
    const dt = Math.min(0.05, (now - lastNow) / 1000.0);
    lastNow = now;
    const tSec = now * 0.001;

    if (dt > 0.0005) {
      const instFps = 1.0 / dt;
      vatStorm.recordFrameFps(instFps);
      state.fps = vatStorm.avgFps;
    }

    // Step all Phase 2 ~ 5 zero-keyframe simulations
    arch01WaveUniforms.uWaveTime.value = tSec;
    caveWallWalker.update(dt);
    stemMicroWalker.update(dt);
    ecologyFsm.update(dt);
    edgeCaseSuite.update(dt);

    state.sliderCurrent += (state.sliderTarget - state.sliderCurrent) * Math.min(1.0, dt * 10.0);

    let targetLocal;
    let camDist;
    let nearClip;
    let farClip;
    let fov;
    let scaleMeters;
    let sFactor;
    let notchId;

    if (state.orbitOverview) {
      targetLocal = new THREE.Vector3(0, -140, 0);
      camDist = 560.0;
      nearClip = 1.0;
      farClip = 2400.0;
      fov = 46;
      scaleMeters = 15000.0; // Separate +15km Stratospheric Orbital Globe Map Camera Mode (`[M]` key)
      sFactor = 1.0;
      notchId = "GLOBE(+15km)";
    } else {
      const u = THREE.MathUtils.clamp(state.sliderCurrent, 0, MAX_NOTCH_IDX);
      const i0 = Math.min(MAX_NOTCH_IDX - 1, Math.floor(u));
      const frac = u - i0;
      const n0 = NOTCHES[i0];
      const n1 = NOTCHES[i0 + 1];
      const logLerp = (a, b, t) => Math.exp(Math.log(a) * (1 - t) + Math.log(b) * t);

      targetLocal = state.customTargetOverride
        ? state.customTargetOverride.clone()
        : n0.targetLocal.clone().lerp(n1.targetLocal, frac);
      camDist = logLerp(n0.distance, n1.distance, frac);
      nearClip = logLerp(n0.near, n1.near, frac);
      farClip = THREE.MathUtils.lerp(n0.far, n1.far, frac);
      fov = THREE.MathUtils.lerp(n0.fov, n1.fov, frac);
      scaleMeters = logLerp(n0.scaleMeters, n1.scaleMeters, frac);
      sFactor = logLerp(n0.scaleFactor, n1.scaleFactor, frac);
      notchId = NOTCHES[Math.round(u)].id;
    }

    surfaceTensionSys.update(dt, state.orbitOverview ? 1.7 : scaleMeters);

    const driftYaw = state.microDrift ? Math.sin(now * 0.0011) * 0.12 : 0.0;
    const driftPitch = state.microDrift ? Math.cos(now * 0.00085) * 0.03 : 0.0;

    const uClamped = THREE.MathUtils.clamp(state.sliderCurrent, 0, MAX_NOTCH_IDX);
    const bi = Math.min(MAX_NOTCH_IDX - 1, Math.floor(uClamped));
    const bf = uClamped - bi;
    const baseYaw = THREE.MathUtils.lerp(NOTCHES[bi].yaw, NOTCHES[bi + 1].yaw, bf);
    const basePitch = THREE.MathUtils.lerp(NOTCHES[bi].pitch, NOTCHES[bi + 1].pitch, bf);

    const totalYaw = baseYaw + state.userYawOffset + driftYaw;
    const totalPitch = THREE.MathUtils.clamp(basePitch + state.userPitchOffset + driftPitch, 0.04, 1.35);

    const horiz = camDist * Math.cos(totalPitch);
    const camLocalPos = targetLocal
      .clone()
      .add(new THREE.Vector3(Math.sin(totalYaw) * horiz, Math.sin(totalPitch) * camDist, Math.cos(totalYaw) * horiz));

    // Step Phase 4 VAT 3-Tier Spatial Swap & Step 4 Optical Focus Viewfinder (`2.5°` cone, 1.5px ring, >=1.0s dwell)
    vatStorm.update(tSec, camLocalPos, sFactor);
    opticalViewfinder.update(dt, camLocalPos, targetLocal, state.orbitOverview ? 1.7 : scaleMeters);

    const effectiveOpticalZoom = state.orbitOverview ? 1.0 : opticalViewfinder.opticalZoomCurrent;

    // Update 1.5px Golden Focus Reticle Arc & >=1.0s Documentary Subtitle every frame for smooth 60/120Hz feedback
    if (opticalReticleEl && reticleDwellArcEl) {
      const hasLock = Boolean(opticalViewfinder.lockedTarget);
      opticalReticleEl.classList.toggle("locked", hasLock);
      const prog = hasLock ? Math.min(1.0, opticalViewfinder.dwellSeconds / DWELL_REQUIRED_SECONDS) : 0.0;
      const circum = 175.93;
      reticleDwellArcEl.style.strokeDashoffset = (circum * (1.0 - prog)).toFixed(2);
      if (reticleRackBadgeEl) {
        reticleRackBadgeEl.classList.toggle("hidden", !opticalViewfinder.manualRackFocusEnabled);
      }
    }
    if (docSubtitleEl) {
      if (opticalViewfinder.subtitleVisible && opticalViewfinder.activeSubtitleData) {
        docSubtitleEl.classList.remove("hidden");
        docSubTitleEl.textContent = opticalViewfinder.activeSubtitleData.titleKR;
        docSubSciEl.textContent = opticalViewfinder.activeSubtitleData.scientificSubtitle;
        docSubMetaEl.textContent = opticalViewfinder.activeSubtitleData.metaLine;
      } else {
        docSubtitleEl.classList.add("hidden");
      }
    }

    const targetWorldF64 = localToPlanetF64(targetLocal);
    const camWorldF64 = localToPlanetF64(camLocalPos);

    camera.near = nearClip;
    camera.far = farClip;
    camera.fov = fov / effectiveOpticalZoom;
    camera.up.copy(upVec);
    camera.updateProjectionMatrix();

    if (state.cameraRelative) {
      worldRoot.position.set(
        anchorF64.x - camWorldF64.x,
        anchorF64.y - camWorldF64.y,
        anchorF64.z - camWorldF64.z
      );
      camera.position.set(0, 0, 0);
      camera.lookAt(
        targetWorldF64.x - camWorldF64.x,
        targetWorldF64.y - camWorldF64.y,
        targetWorldF64.z - camWorldF64.z
      );
      sunLight.target.position.set(
        targetWorldF64.x - camWorldF64.x,
        targetWorldF64.y - camWorldF64.y,
        targetWorldF64.z - camWorldF64.z
      );
    } else {
      worldRoot.position.copy(anchorF64);
      camera.position.copy(camWorldF64);
      camera.lookAt(targetWorldF64);
      sunLight.target.position.copy(targetWorldF64);
    }

    renderer.render(scene, camera);

    // Throttled HUD refresh (5 Hz) to avoid DOM layout overhead during 25k VAT benchmark
    hudTimer += dt;
    if (hudTimer >= 0.2) {
      hudTimer = 0;
      const vatM = vatStorm.getMetrics();
      const ikM = caveWallWalker.getMetrics();
      const stM = surfaceTensionSys.getMetrics();
      const fsmM = ecologyFsm.getMetrics();

      hudFpsEl.textContent = `${vatM.avgFps} / ${vatM.onePercentLowFps}`;
      const zoomTag = `${effectiveOpticalZoom.toFixed(1)}x`;
      sliderReadoutEl.textContent = state.orbitOverview
        ? "ORBIT +15km"
        : `${formatMetric(scaleMeters)} · ${zoomTag}`;
      const nearStr = nearClip < 0.001 ? `${(nearClip * 1000).toFixed(2)}mm` : `${nearClip.toFixed(3)}m`;
      hudNotchEl.textContent = state.orbitOverview
        ? `GLOBE (+15km 궤도 맵 · Near 1.0m)`
        : `${notchId} — ${formatMetric(scaleMeters)} · ${zoomTag} (Near ${nearStr})`;
      hudDrawCallsEl.textContent = `${renderer.info.render.calls} DC · ${(specimenManifest.specimens || []).length || 16}종 + ${vatM.activeSwarmCount.toLocaleString()}마리`;
      hudTiersEl.textContent = `${vatM.tierCCount}/${vatM.tierBCount}/${vatM.tierACount} (${vatM.maxPromoteSwapErrorMm.toFixed(3)}mm)`;

      if (hudOpticalLiveEl) {
        const optM = opticalViewfinder.getMetrics();
        const modeTag = optM.manualRackFocusEnabled
          ? `RACK(${formatMetric(optM.manualFocusPlaneDistMeters)}) ${zoomTag}`
          : `AUTO ${zoomTag}`;
        if (optM.lockedSpecimenNameKR) {
          hudOpticalLiveEl.textContent = `${modeTag} · ${optM.lockedSpecimenNameKR} (${optM.dwellSeconds.toFixed(1)}s/1.0s · 침묵 ${optM.silencedStaticCount})`;
          hudOpticalLiveEl.className = "status-pass";
        } else {
          hudOpticalLiveEl.textContent = `${modeTag} · 노치컷 ${optM.candidateStats.notchCutOffCount} · 침묵 ${optM.silencedStaticCount} (발광 0)`;
          hudOpticalLiveEl.className = "";
        }
      }

      const activeMag = state.cameraRelative ? camDist : camWorldF64.length();
      const ulpM = Math.pow(2, Math.floor(Math.log2(Math.max(activeMag, 1e-9)))) * Math.pow(2, -23);
      if (state.cameraRelative) {
        const ulpStr = ulpM < 1e-8 ? `${(ulpM * 1e9).toFixed(2)}nm` : `${(ulpM * 1000).toFixed(5)}mm`;
        hudCamRelEl.textContent = `ON · ${ulpStr} (Jitter 0px)`;
        hudCamRelEl.className = "cell-value status-pass";
      } else {
        const jitPx = Math.round((ulpM / Math.max(scaleMeters, 1e-6)) * window.innerHeight);
        hudCamRelEl.textContent = `OFF · ${(ulpM * 1000).toFixed(4)}mm (~${jitPx}px 떨림)`;
        hudCamRelEl.className = "cell-value status-fail";
      }

      hudIkLiveEl.textContent = `Slip ${ikM.footSlipRatio.toFixed(4)} · 최대경사 ${ikM.maxSurfaceInclinationDeg}° 접착`;
      hudDropLiveEl.textContent = stM.mediumState;
      hudDropLiveEl.className = surfaceTensionSys.shiftDiveEnabled ? "status-pass" : "";

      if (fsmM.resinBlocked) {
        hudFsmLiveEl.textContent = `RESIN_BLOCKED (포식자 ${fsmM.predatorState})`;
        hudFsmLiveEl.className = "status-warn";
      } else {
        hudFsmLiveEl.textContent = `CHANNEL_OPEN · 격퇴 ${fsmM.predatorRepelledCount}회 · 수확 ${fsmM.honeydewHarvestCount}회`;
        hudFsmLiveEl.className = "status-pass";
      }
      if (fsmM.recentTransitions.length > 0) {
        const latest = fsmM.recentTransitions[0];
        hudFsmLogEl.textContent = `[t=${latest.t}s] ${latest.actor}: ${latest.from} → ${latest.to} (${latest.detail})`;
      }
    }
  }

  requestAnimationFrame(animate);
}

init().catch((err) => {
  console.warn("[TERRA SCALE Sandbox Fallback]", err);
  enableStaticFallbackMode(err?.message || "Runtime fallback");
});
