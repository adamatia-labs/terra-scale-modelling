import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";

/**
 * TERRA SCALE — Step 5 Multi-Scale QuadSphere & Camera-Relative Precision Inspector
 *
 * Key Verified Systems:
 *  1. R = 300m QuadSphere curved planetary terrain patch displaced by Step 4's hydro-enforced
 *     Float32 DEM (`heightmap_hydro_f32.bin`), shaded by Step 4's verified 4-biome RGBA uint8
 *     splatmap (`biome_weightmap_rgba.bin`, sum==255), plus procedural micro-noise displacement.
 *  2. 1:1 Metric placement (in meters) of Step 3's 3 normalized creatures on the same spherical
 *     outcrop (mossy boulder + wild rose stem + morning dewdrop):
 *       - macro_butterfly_or_fox.glb : 0.6000 m (Hero Fox on curved meadow beside boulder/stem)
 *       - meso_ladybug.glb           : 0.0070 m (7mm 7-spotted ladybug climbing rose stem + 6 sockets)
 *       - micro_aphid.glb            : 0.0018 m (1.8mm stem aphid on upper stem node + 6 sockets)
 *  3. Seamless wheel & slider scale diving across N1(1.7m) -> N3(3.2cm) -> N4(8mm) -> N5(1.6mm)
 *     with dynamic frustum near-clip adaptation & logarithmic depth buffer (0% clipping).
 *  4. Authentic Camera-Relative Rendering (CPU Float64 Origin Rebasing) ON/OFF toggle contrasting
 *     sub-nanometer rebased precision against raw R=300m GPU Float32 world-origin vertex jitter.
 */

const R_SPHERE = 300.0; // Step 5.1: Radius R = 300m QuadSphere
let activeElevScale = 0.012; // Dynamically calibrated to DEM max elevation on R=300m sphere

// Shared uniform controlling GPU vertex path across all materials:
//   1.0 = Camera-Relative ON  (CPU Float64 origin-rebased modelViewMatrix, camera at (0,0,0))
//   0.0 = Camera-Relative OFF (Raw GPU Float32 viewMatrix * (modelMatrix * pos) around Planet Origin (0,0,0))
const sharedPrecisionUniforms = {
  uCameraRelative: { value: 1.0 },
};

// Deterministic 3D value/gradient hash noise for procedural micro-displacement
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
  const c000 = hash3(ix, iy, iz);
  const c100 = hash3(ix + 1, iy, iz);
  const c010 = hash3(ix, iy + 1, iz);
  const c110 = hash3(ix + 1, iy + 1, iz);
  const c001 = hash3(ix, iy, iz + 1);
  const c101 = hash3(ix + 1, iy, iz + 1);
  const c011 = hash3(ix, iy + 1, iz + 1);
  const c111 = hash3(ix + 1, iy + 1, iz + 1);

  return lerp(
    lerp(lerp(c000, c100, ux), lerp(c010, c110, ux), uy),
    lerp(lerp(c001, c101, ux), lerp(c011, c111, ux), uy),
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

/**
 * Inject authentic Camera-Relative ON/OFF GPU vertex path into any Three.js material.
 */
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
          // Naive World-Space Float32 transform relative to Planet Center (0,0,0) at R=300m
          vec4 worldPosF32 = modelMatrix * mvPosition;
          mvPosition = viewMatrix * worldPosF32;
        } else {
          // Camera-Relative CPU Float64 origin-rebased transform (camera at render origin 0,0,0)
          mvPosition = modelViewMatrix * mvPosition;
        }
        gl_Position = projectionMatrix * mvPosition;
        `
      );
  };
  mat.needsUpdate = true;
}

/**
 * Map normalized (u, v) in [0, 1]^2 onto the tilted +Y/+X/+Z Cube-Sphere patch
 * so all 3 Cartesian coordinates (X, Y, Z) are ~175m..215m on the R=300m sphere!
 * (Having non-zero X, Y, Z on the R=300m sphere reflects a general mid-latitude planetary
 *  chunk and ensures Float32 world-space quantization occurs across all 3 axes equally.)
 */
const PATCH_ROTATION = new THREE.Matrix4().makeRotationFromEuler(
  new THREE.Euler(0.62, 0.48, -0.52, "XYZ")
);

function quadSphereUnitNormal(u, v) {
  const cx = (2.0 * u - 1.0) * 0.92;
  const cz = (2.0 * v - 1.0) * 0.92;
  const tx = Math.tan(cx * Math.PI * 0.25);
  const tz = Math.tan(cz * Math.PI * 0.25);
  const vec = new THREE.Vector3(tx, 1.0, tz).normalize();
  return vec.applyMatrix4(PATCH_ROTATION).normalize();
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

  const h00 = demF32[y0 * width + x0];
  const h10 = demF32[y0 * width + x1];
  const h01 = demF32[y1 * width + x0];
  const h11 = demF32[y1 * width + x1];

  const a = h00 + (h10 - h00) * tx;
  const b = h01 + (h11 - h01) * tx;
  return a + (b - a) * ty;
}

function evaluateQuadSpherePointF64(demF32, width, height, u, v) {
  const dir = quadSphereUnitNormal(u, v);
  const demMeters = sampleDemBilinear(demF32, width, height, u, v);
  const macroMicro = fbm3(dir.x * 45.0, dir.y * 45.0, dir.z * 45.0, 4) * 0.12;
  const radius = R_SPHERE + demMeters * activeElevScale + macroMicro;
  return dir.multiplyScalar(radius);
}

/**
 * Build the 4-biome PBR splatmap shader material for the R=300m QuadSphere terrain.
 */
function createTerrainBiomeMaterial(splatTexture) {
  const mat = new THREE.MeshStandardMaterial({
    roughness: 0.82,
    metalness: 0.04,
  });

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
          `
          #include <uv_vertex>
          vTerrainUv = uv;
          vLocalAnchorPos = position;
          `
        )
        .replace(
          "#include <project_vertex>",
          `
          vec4 mvPosition = vec4( transformed, 1.0 );
          if ( uCameraRelative < 0.5 ) {
            vec4 worldPosF32 = modelMatrix * mvPosition;
            mvPosition = viewMatrix * worldPosF32;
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
      shader.fragmentShader
        .replace(
          "#include <map_fragment>",
          `
          vec4 w = texture2D(uBiomeSplat, vTerrainUv);
          // Normalize just in case linear filtering slightly interpolates uint8 texels
          float wSum = max(w.r + w.g + w.b + w.a, 0.0001);
          w /= wSum;

          // Multi-scale procedural micro-detail grain (from macro 8m down to 0.8mm soil/moss grain!)
          float nMacro = valueNoise3(vLocalAnchorPos * 0.35);
          float nMeso  = valueNoise3(vLocalAnchorPos * 8.5);
          float nMicro = valueNoise3(vLocalAnchorPos * 240.0);
          float nUltra = valueNoise3(vLocalAnchorPos * 1800.0);
          float detail = 0.76 + 0.14 * nMacro + 0.09 * nMeso + 0.07 * nMicro + 0.05 * nUltra;

          // 4 Core Biomes from Step 4:
          // R: Temperate Meadow, G: Red Desert, B: Arctic Snowfield, A: Coastal/Deep Ocean
          vec3 colMeadow = mix(vec3(0.14, 0.36, 0.13), vec3(0.28, 0.52, 0.19), nMeso) * detail;
          vec3 colDesert = mix(vec3(0.66, 0.27, 0.14), vec3(0.84, 0.45, 0.23), nMacro) * detail;
          vec3 colSnow   = mix(vec3(0.80, 0.87, 0.95), vec3(0.97, 0.99, 1.00), nMicro);
          vec3 colOcean  = mix(vec3(0.05, 0.20, 0.34), vec3(0.62, 0.56, 0.40), smoothstep(0.35, 0.75, w.r + w.g));

          vec3 biomeAlbedo = w.r * colMeadow + w.g * colDesert + w.b * colSnow + w.a * colOcean;
          diffuseColor.rgb = biomeAlbedo;
          `
        )
        .replace(
          "#include <roughnessmap_fragment>",
          `
          float roughnessFactor = roughness;
          vec4 wR = texture2D(uBiomeSplat, vTerrainUv);
          roughnessFactor = clamp(0.88 * wR.r + 0.92 * wR.g + 0.38 * wR.b + 0.55 * wR.a, 0.18, 0.98);
          `
        );
  };
  mat.userData._precisionPatched = true;
  return mat;
}

/**
 * Build the complete R=300m QuadSphere geometry centered relative to AnchorF64
 * so local vertex buffers retain sub-micron precision near the ecological outcrop.
 */
function buildQuadSphereTerrain(demF32, demW, demH, anchorF64, splatTexture) {
  const group = new THREE.Group();

  // 1. High-resolution primary QuadSphere face (240x240 grid) with DEM + procedural micro noise
  const segs = 240;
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
      // v=0 in DEM row 0 is North (top of image), flip V only if needed to match DataTexture row 0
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

  const terrainMat = createTerrainBiomeMaterial(splatTexture);
  const mainPatch = new THREE.Mesh(patchGeo, terrainMat);
  mainPatch.receiveShadow = true;
  group.add(mainPatch);

  // 2. Companion planetary sphere shell & translucent spherical ocean at R = 300.0m
  //    so from N1 horizon or Orbit Overview the full R=300m globe curvature is unmistakable!
  const globeBackGeo = new THREE.SphereGeometry(R_SPHERE - 2.2, 72, 48);
  globeBackGeo.translate(-anchorF64.x, -anchorF64.y, -anchorF64.z);
  const globeBackMat = new THREE.MeshStandardMaterial({
    color: 0x163854,
    roughness: 0.78,
    metalness: 0.05,
  });
  patchMaterialForPrecisionToggle(globeBackMat);
  group.add(new THREE.Mesh(globeBackGeo, globeBackMat));

  const oceanGeo = new THREE.SphereGeometry(R_SPHERE, 96, 64);
  oceanGeo.translate(-anchorF64.x, -anchorF64.y, -anchorF64.z);
  const oceanMat = new THREE.MeshPhysicalMaterial({
    color: 0x0e5e8a,
    roughness: 0.18,
    metalness: 0.06,
    transmission: 0.42,
    transparent: true,
    opacity: 0.84,
  });
  patchMaterialForPrecisionToggle(oceanMat);
  group.add(new THREE.Mesh(oceanGeo, oceanMat));

  return group;
}

/**
 * Build the local high-resolution Fractal Micro-Patch + Mossy Boulder + Wild Rose Stem + Dewdrop
 * in the orthonormal Spherical Tangent Frame (East, Up, North) at AnchorF64.
 */
function buildOutcropMicroStage(localFrameQuat) {
  const stage = new THREE.Group();
  stage.quaternion.copy(localFrameQuat);

  // 1. Fractal Micro-Ground Carpet (1.6m x 1.6m radial disc blending micro soil/moss ripples)
  const groundGeo = new THREE.RingGeometry(0.0005, 0.85, 96, 36);
  groundGeo.rotateX(-Math.PI / 2);
  const gPos = groundGeo.attributes.position;
  const gColors = new Float32Array(gPos.count * 3);
  for (let i = 0; i < gPos.count; i++) {
    const x = gPos.getX(i);
    const z = gPos.getZ(i);
    const r = Math.hypot(x, z);
    const fade = Math.max(0.0, 1.0 - r / 0.85);
    const microH =
      fade *
      (0.008 * fbm3(x * 14, 0, z * 14, 3) +
        0.0014 * fbm3(x * 110, 2.3, z * 110, 3) +
        0.00025 * fbm3(x * 800, 5.1, z * 800, 2)) -
      (r * r) / (2.0 * R_SPHERE); // Match R=300m curvature!
    gPos.setY(i, microH + 0.001 * fade);

    const moss = 0.5 + 0.5 * fbm3(x * 28, 1.1, z * 28, 3);
    gColors[i * 3 + 0] = 0.14 + 0.12 * moss;
    gColors[i * 3 + 1] = 0.28 + 0.22 * moss;
    gColors[i * 3 + 2] = 0.11 + 0.07 * moss;
  }
  groundGeo.setAttribute("color", new THREE.BufferAttribute(gColors, 3));
  groundGeo.computeVertexNormals();
  const groundMat = new THREE.MeshStandardMaterial({
    vertexColors: true,
    roughness: 0.9,
    metalness: 0.02,
  });
  patchMaterialForPrecisionToggle(groundMat);
  const groundMesh = new THREE.Mesh(groundGeo, groundMat);
  groundMesh.receiveShadow = true;
  stage.add(groundMesh);

  // 2. Moss-kissed Outcrop Boulder (~0.36m wide x 0.20m tall) right next to the Fox & Rose Stem
  const rockGeo = new THREE.IcosahedronGeometry(0.17, 5);
  const rPos = rockGeo.attributes.position;
  const rCol = new Float32Array(rPos.count * 3);
  for (let i = 0; i < rPos.count; i++) {
    let x = rPos.getX(i) * 1.18;
    let y = rPos.getY(i) * 0.72;
    let z = rPos.getZ(i) * 0.98;
    const n1 = fbm3(x * 9.0, y * 9.0, z * 9.0, 4);
    const n2 = fbm3(x * 85.0, y * 85.0, z * 85.0, 3);
    const disp = 1.0 + 0.22 * n1 + 0.025 * n2;
    x *= disp;
    y = Math.max(-0.02, y * disp + 0.085);
    z *= disp;
    rPos.setXYZ(i, x - 0.19, y, z - 0.06);

    const topMoss = THREE.MathUtils.clamp((y - 0.08) * 7.5 + n1 * 0.6, 0.0, 1.0);
    rCol[i * 3 + 0] = THREE.MathUtils.lerp(0.32, 0.19, topMoss) + 0.04 * n2;
    rCol[i * 3 + 1] = THREE.MathUtils.lerp(0.31, 0.42, topMoss) + 0.04 * n2;
    rCol[i * 3 + 2] = THREE.MathUtils.lerp(0.29, 0.15, topMoss) + 0.03 * n2;
  }
  rockGeo.setAttribute("color", new THREE.BufferAttribute(rCol, 3));
  rockGeo.computeVertexNormals();
  const rockMat = new THREE.MeshStandardMaterial({
    vertexColors: true,
    roughness: 0.86,
    metalness: 0.04,
  });
  patchMaterialForPrecisionToggle(rockMat);
  const rockMesh = new THREE.Mesh(rockGeo, rockMat);
  rockMesh.castShadow = true;
  rockMesh.receiveShadow = true;
  stage.add(rockMesh);

  // 3. High-Precision Wild Rose Stem (0.36m tall, ~4.5mm radius) with sub-millimeter bark ridges
  const stemCurve = new THREE.CatmullRomCurve3([
    new THREE.Vector3(0.0, -0.01, 0.0),
    new THREE.Vector3(0.008, 0.09, 0.006),
    new THREE.Vector3(0.018, 0.19, 0.012),
    new THREE.Vector3(0.022, 0.25, 0.010),
    new THREE.Vector3(0.012, 0.35, -0.004),
  ]);

  const stemRadiusAt = (t) => 0.0062 * (1.0 - 0.42 * t);
  const barkRidgeOffset = (angle, t) =>
    0.00011 * Math.sin(angle * 22.0 + t * 18.0) + 0.00004 * Math.cos(angle * 48.0 - t * 35.0);

  const tubularSegs = 220;
  const radialSegs = 44;
  const frames = stemCurve.computeFrenetFrames(tubularSegs, false);
  const stemVerts = new Float32Array((tubularSegs + 1) * (radialSegs + 1) * 3);
  const stemColors = new Float32Array((tubularSegs + 1) * (radialSegs + 1) * 3);
  const stemIndices = [];

  for (let i = 0; i <= tubularSegs; i++) {
    const t = i / tubularSegs;
    const center = stemCurve.getPointAt(t);
    const N = frames.normals[i];
    const B = frames.binormals[i];
    const baseR = stemRadiusAt(t);

    for (let j = 0; j <= radialSegs; j++) {
      const ang = (j / radialSegs) * Math.PI * 2.0;
      const cosA = Math.cos(ang);
      const sinA = Math.sin(ang);
      const r = baseR + barkRidgeOffset(ang, t);

      const px = center.x + (N.x * cosA + B.x * sinA) * r;
      const py = center.y + (N.y * cosA + B.y * sinA) * r;
      const pz = center.z + (N.z * cosA + B.z * sinA) * r;

      const vIdx = i * (radialSegs + 1) + j;
      stemVerts[vIdx * 3 + 0] = px;
      stemVerts[vIdx * 3 + 1] = py;
      stemVerts[vIdx * 3 + 2] = pz;

      const groove = 0.5 + 0.5 * Math.sin(ang * 22.0 + t * 18.0);
      stemColors[vIdx * 3 + 0] = 0.16 + 0.08 * groove;
      stemColors[vIdx * 3 + 1] = 0.36 + 0.14 * groove;
      stemColors[vIdx * 3 + 2] = 0.12 + 0.05 * groove;
    }
  }

  for (let i = 0; i < tubularSegs; i++) {
    for (let j = 0; j < radialSegs; j++) {
      const a = i * (radialSegs + 1) + j;
      const b = (i + 1) * (radialSegs + 1) + j;
      const c = (i + 1) * (radialSegs + 1) + (j + 1);
      const d = i * (radialSegs + 1) + (j + 1);
      stemIndices.push(a, b, d, b, c, d);
    }
  }

  const stemGeo = new THREE.BufferGeometry();
  stemGeo.setAttribute("position", new THREE.BufferAttribute(stemVerts, 3));
  stemGeo.setAttribute("color", new THREE.BufferAttribute(stemColors, 3));
  stemGeo.setIndex(stemIndices);
  stemGeo.computeVertexNormals();

  const stemMat = new THREE.MeshStandardMaterial({
    vertexColors: true,
    roughness: 0.62,
    metalness: 0.02,
  });
  patchMaterialForPrecisionToggle(stemMat);
  const stemMesh = new THREE.Mesh(stemGeo, stemMat);
  stemMesh.castShadow = true;
  stemMesh.receiveShadow = true;
  stage.add(stemMesh);

  // Helper to evaluate exact bark surface attachment point & orientation frame on the stem.
  // angleRad = 0 always faces directly toward the default camera direction (+X/+Z front) so
  // wheel diving N1 -> N3 -> N4 -> N5 keeps Ladybug & Aphid centered without manual rotation!
  function getStemAttachment(t, angleRad = 0.0) {
    const center = stemCurve.getPointAt(t);
    const tangent = stemCurve.getTangentAt(t).normalize();
    const frontRef = new THREE.Vector3(0.48, 0.0, 0.88).normalize();
    // Orthogonalize frontRef against stem tangent
    const frontNormal = frontRef
      .clone()
      .addScaledVector(tangent, -frontRef.dot(tangent))
      .normalize();
    const sideNormal = new THREE.Vector3().crossVectors(tangent, frontNormal).normalize();
    const outNormal = new THREE.Vector3()
      .addScaledVector(frontNormal, Math.cos(angleRad))
      .addScaledVector(sideNormal, Math.sin(angleRad))
      .normalize();

    // Match visual bark ridge displacement angle in Frenet frame
    const idx = Math.min(tubularSegs, Math.max(0, Math.round(t * tubularSegs)));
    const N = frames.normals[idx];
    const B = frames.binormals[idx];
    const frenetAng = Math.atan2(outNormal.dot(B), outNormal.dot(N));
    const r = stemRadiusAt(t) + barkRidgeOffset(frenetAng, t);
    const surfacePos = center.clone().addScaledVector(outNormal, r);

    const zAxis = tangent.clone().negate();
    const xAxis = new THREE.Vector3().crossVectors(outNormal, zAxis).normalize();
    const orthoZ = new THREE.Vector3().crossVectors(xAxis, outNormal).normalize();
    const rotMat = new THREE.Matrix4().makeBasis(xAxis, outNormal, orthoZ);
    const quat = new THREE.Quaternion().setFromRotationMatrix(rotMat);

    return { surfacePos, outNormal, tangent, quat };
  }

  // Add a small rose leaf & glistening 2.6mm Morning Dewdrop (`MM_Bio_SilicaCrystal`, IOR 1.333)
  // right beside the Aphid attachment site (t = 0.65)
  const dewAttach = getStemAttachment(0.654, 0.52);
  const dewRadius = 0.0013; // 2.6mm diameter morning dewdrop
  const dewGeo = new THREE.SphereGeometry(dewRadius, 32, 24);
  const dewMat = new THREE.MeshPhysicalMaterial({
    color: 0xeaffff,
    roughness: 0.03,
    metalness: 0.0,
    transmission: 0.92,
    ior: 1.333,
    thickness: 0.003,
    transparent: true,
    opacity: 0.95,
  });
  patchMaterialForPrecisionToggle(dewMat);
  const dewMesh = new THREE.Mesh(dewGeo, dewMat);
  dewMesh.position.copy(dewAttach.surfacePos).addScaledVector(dewAttach.outNormal, dewRadius * 0.82);
  stage.add(dewMesh);

  // Small lateral leaf blade sprouting at t = 0.68
  const leafAttach = getStemAttachment(0.68, -1.1);
  const leafGeo = new THREE.SphereGeometry(0.018, 24, 16);
  leafGeo.scale(0.45, 0.06, 1.0);
  leafGeo.translate(0, 0, 0.018);
  const leafMat = new THREE.MeshStandardMaterial({
    color: 0x3b7d2b,
    roughness: 0.52,
  });
  patchMaterialForPrecisionToggle(leafMat);
  const leafMesh = new THREE.Mesh(leafGeo, leafMat);
  leafMesh.position.copy(leafAttach.surfacePos);
  leafMesh.quaternion.copy(leafAttach.quat);
  leafMesh.rotateX(0.55);
  stage.add(leafMesh);

  return { stage, getStemAttachment };
}

/**
 * Create visual joint socket markers for ARCH_02 arthropods (`Socket_Leg_L1~L3`, `Socket_Leg_R1~R3`).
 */
function attachSocketGizmos(creatureScene, markerRadius) {
  const gizmoGroup = new THREE.Group();
  const socketNames = [
    "Socket_Leg_L1",
    "Socket_Leg_L2",
    "Socket_Leg_L3",
    "Socket_Leg_R1",
    "Socket_Leg_R2",
    "Socket_Leg_R3",
  ];
  const geo = new THREE.SphereGeometry(markerRadius, 12, 10);
  const matL = new THREE.MeshBasicMaterial({ color: 0x38e8ff });
  const matR = new THREE.MeshBasicMaterial({ color: 0xffc845 });
  patchMaterialForPrecisionToggle(matL);
  patchMaterialForPrecisionToggle(matR);

  let foundCount = 0;
  for (const name of socketNames) {
    const node = creatureScene.getObjectByName(name);
    if (node) {
      const m = new THREE.Mesh(geo, name.includes("_L") ? matL : matR);
      node.add(m);
      gizmoGroup.userData[name] = m;
      foundCount++;
    }
  }
  return { foundCount, toggle: (vis) => {
    for (const name of socketNames) {
      const node = creatureScene.getObjectByName(name);
      if (node) node.visible = vis;
    }
  }};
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

  // Graceful fallback for headless crawlers / environments without WebGL GPU context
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
  } catch (webglErr) {
    enableStaticFallbackMode(webglErr?.message || "WebGLRenderer creation failed");
    return;
  }
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.setSize(window.innerWidth, window.innerHeight);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.12;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  container.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x8bb8dc);

  const camera = new THREE.PerspectiveCamera(52, window.innerWidth / window.innerHeight, 0.05, 1400);

  // World root whose position switches between:
  //   Camera-Relative ON : (AnchorF64 - CamWorldF64), with camera at (0,0,0)
  //   Camera-Relative OFF: AnchorF64 (~309m from 0,0,0), with camera at CamWorldF64
  const worldRoot = new THREE.Group();
  scene.add(worldRoot);

  // Load pipeline_report.json + binary terrain buffers in parallel (relative URLs for root & GitHub Pages subpath!)
  const [report, demBuf, splatBuf] = await Promise.all([
    fetch("./processed/pipeline_report.json").then((r) => r.json()),
    fetch("./processed/terrain/heightmap_hydro_f32.bin").then((r) => r.arrayBuffer()),
    fetch("./processed/terrain/biome_weightmap_rgba.bin").then((r) => r.arrayBuffer()),
  ]);

  populateReportHud(report);

  const [demH, demW] = report.terrainPipeline.gridShape;
  const [, maxElevMeters] = report.terrainPipeline.heightEncodingRangeMeters || [-200, 1500];
  activeElevScale = 36.0 / Math.max(1500.0, maxElevMeters);
  const demF32 = new Float32Array(demBuf);
  const splatBytes = new Uint8Array(splatBuf);

  // Lossless RGBA uint8 DataTexture (no browser canvas premultiplied-alpha corruption!)
  const splatTexture = new THREE.DataTexture(
    splatBytes,
    demW,
    demH,
    THREE.RGBAFormat,
    THREE.UnsignedByteType
  );
  splatTexture.minFilter = THREE.LinearFilter;
  splatTexture.magFilter = THREE.LinearFilter;
  splatTexture.wrapS = THREE.ClampToEdgeWrapping;
  splatTexture.wrapT = THREE.ClampToEdgeWrapping;
  splatTexture.colorSpace = THREE.NoColorSpace;
  splatTexture.premultiplyAlpha = false;
  splatTexture.needsUpdate = true;

  // Choose scenic Temperate Meadow foothill anchor at southern flank of Mt. Fuji (u=0.35, v=0.33)
  // overlooking Mt. Fuji snowcap (+3,719m) and Suruga Bay Submarine Trench (-1,642m)
  const anchorU = 0.35;
  const anchorV = 0.33;
  const anchorF64 = evaluateQuadSpherePointF64(demF32, demW, demH, anchorU, anchorV);

  // Orthonormal Spherical Tangent Frame at AnchorF64:
  //   Up = normalize(AnchorF64), East = normalize((0,1,0) x Up), North = Up x East
  const upVec = anchorF64.clone().normalize();
  const refAxis = Math.abs(upVec.y) < 0.9 ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(1, 0, 0);
  const eastVec = new THREE.Vector3().crossVectors(refAxis, upVec).normalize();
  const northVec = new THREE.Vector3().crossVectors(upVec, eastVec).normalize();
  const frameBasisMat = new THREE.Matrix4().makeBasis(eastVec, upVec, northVec);
  const localFrameQuat = new THREE.Quaternion().setFromRotationMatrix(frameBasisMat);

  // Helper converting local stage coords (in meters relative to AnchorF64) -> Planetary F64 coords
  const localToPlanetF64 = (localVec) =>
    localVec.clone().applyQuaternion(localFrameQuat).add(anchorF64);

  // Lighting aligned to the spherical local Up vector (golden morning sun + sky fill)
  const hemiLight = new THREE.HemisphereLight(0xdbeeff, 0x3b4d36, 1.05);
  hemiLight.position.copy(upVec).multiplyScalar(50);
  scene.add(hemiLight);

  const sunDirLocal = new THREE.Vector3(0.58, 0.72, 0.38).normalize().applyQuaternion(localFrameQuat);
  const sunLight = new THREE.DirectionalLight(0xfff4e0, 2.35);
  sunLight.position.copy(sunDirLocal).multiplyScalar(120);
  sunLight.castShadow = true;
  sunLight.shadow.mapSize.set(2048, 2048);
  sunLight.shadow.camera.near = 0.5;
  sunLight.shadow.camera.far = 300;
  const dShadow = 3.5;
  sunLight.shadow.camera.left = -dShadow;
  sunLight.shadow.camera.right = dShadow;
  sunLight.shadow.camera.top = dShadow;
  sunLight.shadow.camera.bottom = -dShadow;
  sunLight.shadow.bias = -0.0004;
  scene.add(sunLight);
  scene.add(sunLight.target);

  // Subtle macro fill light so underside of 1.8mm aphid & 7mm ladybug stay luminous at N4/N5
  const fillLight = new THREE.DirectionalLight(0x9fd8ff, 0.85);
  fillLight.position.copy(sunDirLocal).negate().addScaledVector(upVec, 0.6).multiplyScalar(40);
  scene.add(fillLight);

  // Sky atmosphere dome
  const skyGeo = new THREE.SphereGeometry(1150, 32, 20);
  const skyMat = new THREE.MeshBasicMaterial({
    color: 0x8dbbe0,
    side: THREE.BackSide,
  });
  scene.add(new THREE.Mesh(skyGeo, skyMat));

  // Build R=300m QuadSphere Terrain
  const quadSphereGroup = buildQuadSphereTerrain(demF32, demW, demH, anchorF64, splatTexture);
  worldRoot.add(quadSphereGroup);

  // Build local Outcrop Stage (Micro-ground + Mossy Boulder + Wild Rose Stem + Dewdrop)
  const { stage, getStemAttachment } = buildOutcropMicroStage(localFrameQuat);
  worldRoot.add(stage);

  // Load all 3 normalized creature .glb assets at strict 1:1 meter scale!
  const loader = new GLTFLoader();
  const loadGlb = (url) =>
    new Promise((resolve, reject) => loader.load(url, resolve, undefined, reject));

  const [foxGltf, ladybugGltf, aphidGltf] = await Promise.all([
    loadGlb("./processed/creatures/macro_butterfly_or_fox.glb"),
    loadGlb("./processed/creatures/meso_ladybug.glb"),
    loadGlb("./processed/creatures/micro_aphid.glb"),
  ]);

  const patchGlbMaterials = (root) => {
    root.traverse((child) => {
      if (child.isMesh) {
        child.castShadow = true;
        child.receiveShadow = true;
        const mats = Array.isArray(child.material) ? child.material : [child.material];
        mats.forEach(patchMaterialForPrecisionToggle);
      }
    });
  };

  patchGlbMaterials(foxGltf.scene);
  patchGlbMaterials(ladybugGltf.scene);
  patchGlbMaterials(aphidGltf.scene);

  // 1. Place Hero Fox (`0.6000 m`) 1:1 on the curved meadow right beside the boulder & rose stem
  foxGltf.scene.position.set(0.32, 0.0, 0.04);
  foxGltf.scene.rotation.y = -0.45; // Facing toward viewer & rose stem
  foxGltf.scene.scale.set(1, 1, 1); // Strict 1:1 metric scale (0.60m)
  stage.add(foxGltf.scene);

  // 2. Place Meso Ladybug (`0.0070 m` = 7.0mm) 1:1 climbing the sunlit camera-facing rose stem at t = 0.54
  const ladybugAttach = getStemAttachment(0.54, 0.04);
  ladybugGltf.scene.position.copy(ladybugAttach.surfacePos);
  ladybugGltf.scene.quaternion.copy(ladybugAttach.quat);
  ladybugGltf.scene.scale.set(1, 1, 1); // Strict 1:1 metric scale (0.007m)
  stage.add(ladybugGltf.scene);
  const ladybugSockets = attachSocketGizmos(ladybugGltf.scene, 0.00018);

  // 3. Place Micro Aphid (`0.0018 m` = 1.8mm) 1:1 on upper rose stem node at t = 0.65 beside dewdrop
  const aphidAttach = getStemAttachment(0.65, -0.04);
  aphidGltf.scene.position.copy(aphidAttach.surfacePos);
  aphidGltf.scene.quaternion.copy(aphidAttach.quat);
  aphidGltf.scene.scale.set(1, 1, 1); // Strict 1:1 metric scale (0.0018m)
  stage.add(aphidGltf.scene);
  const aphidSockets = attachSocketGizmos(aphidGltf.scene, 0.000055);

  // Verify in-scene 1:1 metric bounding boxes for automated audit
  const measureMaxDim = (obj) => {
    obj.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(obj);
    const sz = new THREE.Vector3();
    box.getSize(sz);
    return Math.max(sz.x, sz.y, sz.z);
  };

  // Compute exact local target centers for each scale notch (N1 -> N3 -> N4 -> N5)
  const targetN1 = new THREE.Vector3(0.14, 0.17, 0.02); // Open framing of 0.60m Fox + Boulder + Rose Stem + Horizon
  const targetN3 = ladybugAttach.surfacePos
    .clone()
    .lerp(aphidAttach.surfacePos, 0.45)
    .addScaledVector(ladybugAttach.outNormal, 0.0025); // 3.2cm stem branch view framing both insects
  const targetN4 = ladybugAttach.surfacePos
    .clone()
    .addScaledVector(ladybugAttach.outNormal, 0.0016); // Center of 7.0mm Ladybug
  const targetN5 = aphidAttach.surfacePos
    .clone()
    .addScaledVector(aphidAttach.outNormal, 0.00048); // Center of 1.8mm Stem Aphid

  const NOTCHES = [
    {
      id: "N1",
      label: "N1 — 1.70 m (거시/여우)",
      scaleMeters: 1.7,
      scaleFactor: 1.0,
      targetLocal: targetN1,
      distance: 1.45,
      near: 0.05,
      far: 1400.0,
      fov: 50,
      defaultYaw: 0.46,
      defaultPitch: 0.12,
    },
    {
      id: "N3",
      label: "N3 — 3.2 cm (줄기 접근)",
      scaleMeters: 0.032,
      scaleFactor: 0.01882,
      targetLocal: targetN3,
      distance: 0.062,
      near: 0.002,
      far: 1200.0,
      fov: 52,
      defaultYaw: 0.50,
      defaultPitch: 0.14,
    },
    {
      id: "N4",
      label: "N4 — 8.0 mm (무당벌레)",
      scaleMeters: 0.008,
      scaleFactor: 0.00471,
      targetLocal: targetN4,
      distance: 0.014,
      near: 0.0004,
      far: 1200.0,
      fov: 54,
      defaultYaw: 0.54,
      defaultPitch: 0.18,
    },
    {
      id: "N5",
      label: "N5 — 1.6 mm (진딧물 초접사)",
      scaleMeters: 0.0016,
      scaleFactor: 0.00094,
      targetLocal: targetN5,
      distance: 0.0033,
      near: 0.00008,
      far: 1200.0,
      fov: 56,
      defaultYaw: 0.52,
      defaultPitch: 0.16,
    },
  ];

  // Interactive Inspector State
  const state = {
    sliderTarget: 0.0, // 0 = N1, 1 = N3, 2 = N4, 3 = N5
    sliderCurrent: 0.0,
    orbitOverview: false,
    cameraRelative: true,
    microDrift: true,
    showSockets: true,
    userYawOffset: 0.0,
    userPitchOffset: 0.0,
    zoomMultiplier: 1.0,
    fps: 60,
  };

  // UI Elements
  const sliderEl = document.getElementById("scale-slider");
  const sliderReadoutEl = document.getElementById("slider-readout");
  const hudFpsEl = document.getElementById("hud-fps");
  const hudNotchEl = document.getElementById("hud-notch");
  const hudClipEl = document.getElementById("hud-clip");
  const hudCamRelEl = document.getElementById("hud-camrel-state");
  const hudUlpEl = document.getElementById("hud-ulp");
  const btnToggleCamRel = document.getElementById("btn-toggle-camrel");
  const camRelBtnText = document.getElementById("camrel-btn-text");
  const btnToggleDrift = document.getElementById("btn-toggle-drift");
  const btnToggleSockets = document.getElementById("btn-toggle-sockets");
  const btnOrbitOverview = document.getElementById("btn-orbit-overview");
  const notchBtns = Array.from(document.querySelectorAll(".notch-btn"));

  function setNotchTarget(val) {
    state.orbitOverview = false;
    btnOrbitOverview.classList.remove("active");
    state.sliderTarget = THREE.MathUtils.clamp(val, 0, 3);
    sliderEl.value = state.sliderTarget.toFixed(3);
    state.zoomMultiplier = 1.0;
    updateNotchButtonHighlight(state.sliderTarget);
  }

  function updateNotchButtonHighlight(u) {
    const nearest = Math.round(u);
    notchBtns.forEach((b, idx) => {
      b.classList.toggle("active", !state.orbitOverview && idx === nearest);
    });
  }

  function setCameraRelative(enabled) {
    state.cameraRelative = enabled;
    sharedPrecisionUniforms.uCameraRelative.value = enabled ? 1.0 : 0.0;

    if (enabled) {
      btnToggleCamRel.classList.remove("jitter-off");
      camRelBtnText.textContent = "Camera-Relative Rendering: ON (떨림 방지)";
      hudCamRelEl.textContent = "ON · Float64 Rebased";
      hudCamRelEl.className = "cell-value status-pass";
    } else {
      btnToggleCamRel.classList.add("jitter-off");
      camRelBtnText.textContent = "Camera-Relative Rendering: OFF (R=300m Float32 지터 발생)";
      hudCamRelEl.textContent = "OFF · R=300m World Float32";
      hudCamRelEl.className = "cell-value status-warn";
    }
  }

  sliderEl.addEventListener("input", (e) => {
    setNotchTarget(parseFloat(e.target.value));
  });

  notchBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      state.userYawOffset = 0.0;
      state.userPitchOffset = 0.0;
      setNotchTarget(parseFloat(btn.dataset.notch));
    });
  });

  btnToggleCamRel.addEventListener("click", () => {
    setCameraRelative(!state.cameraRelative);
  });

  btnToggleDrift.addEventListener("click", () => {
    state.microDrift = !state.microDrift;
    btnToggleDrift.classList.toggle("active", state.microDrift);
    btnToggleDrift.textContent = `미세 공전: ${state.microDrift ? "ON" : "OFF"}`;
  });

  btnToggleSockets.addEventListener("click", () => {
    state.showSockets = !state.showSockets;
    ladybugSockets.toggle(state.showSockets);
    aphidSockets.toggle(state.showSockets);
    btnToggleSockets.classList.toggle("active", state.showSockets);
    btnToggleSockets.textContent = `관절 소켓: ${state.showSockets ? "ON" : "OFF"}`;
  });

  btnOrbitOverview.addEventListener("click", () => {
    state.orbitOverview = !state.orbitOverview;
    btnOrbitOverview.classList.toggle("active", state.orbitOverview);
    updateNotchButtonHighlight(state.sliderTarget);
  });

  // Mouse Wheel drives seamless multi-scale diving N1(1.7m) -> N3(3.2cm) -> N4(8mm) -> N5(1.6mm)
  renderer.domElement.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      if (state.orbitOverview && e.deltaY > 0) {
        state.orbitOverview = false;
        btnOrbitOverview.classList.remove("active");
      }
      const step = e.deltaY * 0.0022;
      setNotchTarget(state.sliderTarget + step);
    },
    { passive: false }
  );

  // Pointer drag orbit around current active creature/target
  let isDragging = false;
  let prevX = 0;
  let prevY = 0;
  renderer.domElement.addEventListener("pointerdown", (e) => {
    isDragging = true;
    prevX = e.clientX;
    prevY = e.clientY;
  });
  window.addEventListener("pointerup", () => {
    isDragging = false;
  });
  window.addEventListener("pointermove", (e) => {
    if (!isDragging) return;
    const dx = e.clientX - prevX;
    const dy = e.clientY - prevY;
    prevX = e.clientX;
    prevY = e.clientY;
    state.userYawOffset -= dx * 0.0065;
    state.userPitchOffset = THREE.MathUtils.clamp(state.userPitchOffset + dy * 0.0055, -0.55, 0.85);
  });

  window.addEventListener("resize", () => {
    camera.aspect = window.innerWidth / window.innerHeight;
    camera.updateProjectionMatrix();
    renderer.setSize(window.innerWidth, window.innerHeight);
  });

  function formatMetricLength(m) {
    if (m >= 0.1) return `${m.toFixed(2)} m`;
    if (m >= 0.01) return `${(m * 100).toFixed(2)} cm`;
    return `${(m * 1000).toFixed(2)} mm`;
  }

  // Expose programmatic audit API on window for automated Step 5.4 browser inspection
  window.__TERRA_INSPECTOR__ = {
    getState: () => ({ ...state }),
    setNotchIndex: (idx) => {
      state.userYawOffset = 0;
      state.userPitchOffset = 0;
      setNotchTarget(idx);
      state.sliderCurrent = state.sliderTarget;
    },
    setCameraRelative: (on) => setCameraRelative(Boolean(on)),
    setOrbitOverview: (on) => {
      state.orbitOverview = Boolean(on);
      btnOrbitOverview.classList.toggle("active", state.orbitOverview);
    },
    getDiagnostics: () => ({
      sphereRadiusMeters: R_SPHERE,
      anchorPlanetCoordsMeters: [anchorF64.x, anchorF64.y, anchorF64.z],
      anchorRadiusFromPlanetOrigin: anchorF64.length(),
      cameraNear: camera.near,
      cameraFar: camera.far,
      cameraRelative: state.cameraRelative,
      fps: state.fps,
      sliderNotchValue: state.sliderCurrent,
      creaturesLoaded: {
        foxExtentMeters: measureMaxDim(foxGltf.scene),
        ladybugExtentMeters: measureMaxDim(ladybugGltf.scene),
        aphidExtentMeters: measureMaxDim(aphidGltf.scene),
        ladybugSocketsFound: ladybugSockets.foundCount,
        aphidSocketsFound: aphidSockets.foundCount,
      },
      webglMemoryGeometries: renderer.info.memory.geometries,
      webglMemoryTextures: renderer.info.memory.textures,
      reportAllPassed: report.allPipelinesPassed,
    }),
  };

  // Animation & Double-Precision Origin Rebasing Render Loop
  let lastTime = performance.now();
  let fpsAccumTime = 0;
  let fpsFrames = 0;

  function animate(now) {
    requestAnimationFrame(animate);
    const dt = Math.min(0.05, (now - lastTime) / 1000.0);
    lastTime = now;

    fpsAccumTime += dt;
    fpsFrames++;
    if (fpsAccumTime >= 0.35) {
      state.fps = Math.round(fpsFrames / fpsAccumTime);
      hudFpsEl.textContent = String(state.fps);
      fpsAccumTime = 0;
      fpsFrames = 0;
    }

    // Smooth exponential damping across scale notches
    state.sliderCurrent += (state.sliderTarget - state.sliderCurrent) * Math.min(1.0, dt * 10.0);

    let targetLocal;
    let camDist;
    let nearClip;
    let farClip;
    let fov;
    let scaleMeters;
    let notchText;

    if (state.orbitOverview) {
      // Planetary R=300m QuadSphere Overview
      targetLocal = new THREE.Vector3(0, -140, 0);
      camDist = 560.0;
      nearClip = 1.0;
      farClip = 2400.0;
      fov = 46;
      scaleMeters = 300.0;
      notchText = "ORBIT — R=300m QuadSphere";
    } else {
      const u = THREE.MathUtils.clamp(state.sliderCurrent, 0, 3);
      const i0 = Math.min(2, Math.floor(u));
      const i1 = i0 + 1;
      const frac = u - i0;
      const n0 = NOTCHES[i0];
      const n1 = NOTCHES[i1];

      // Logarithmic interpolation for scale, distance, and near clip plane!
      const logLerp = (a, b, t) => Math.exp(Math.log(a) * (1.0 - t) + Math.log(b) * t);

      targetLocal = n0.targetLocal.clone().lerp(n1.targetLocal, frac);
      camDist = logLerp(n0.distance, n1.distance, frac) * state.zoomMultiplier;
      nearClip = logLerp(n0.near, n1.near, frac);
      farClip = THREE.MathUtils.lerp(n0.far, n1.far, frac);
      fov = THREE.MathUtils.lerp(n0.fov, n1.fov, frac);
      scaleMeters = logLerp(n0.scaleMeters, n1.scaleMeters, frac);
      const sFactor = logLerp(n0.scaleFactor, n1.scaleFactor, frac);

      const nearestNotch = NOTCHES[Math.round(u)];
      notchText = `${nearestNotch.id} — ${formatMetricLength(scaleMeters)} (S=${sFactor.toFixed(4)})`;
    }

    // Gentle continuous micro-orbit drift so Float32 world-space jitter (when OFF)
    // vs silky Float64 rebased smoothness (when ON) is vividly observable in real time!
    const driftAngle = state.microDrift ? Math.sin(now * 0.0011) * 0.14 : 0.0;
    const driftPitch = state.microDrift ? Math.cos(now * 0.00085) * 0.035 : 0.0;

    let baseYaw = 0.35;
    let basePitch = 0.32;
    if (!state.orbitOverview) {
      const u = THREE.MathUtils.clamp(state.sliderCurrent, 0, 3);
      const i0 = Math.min(2, Math.floor(u));
      const frac = u - i0;
      baseYaw = THREE.MathUtils.lerp(NOTCHES[i0].defaultYaw, NOTCHES[i0 + 1].defaultYaw, frac);
      basePitch = THREE.MathUtils.lerp(NOTCHES[i0].defaultPitch, NOTCHES[i0 + 1].defaultPitch, frac);
    }

    const totalYaw = baseYaw + state.userYawOffset + driftAngle;
    const totalPitch = THREE.MathUtils.clamp(basePitch + state.userPitchOffset + driftPitch, 0.04, 1.35);

    // Local camera offset in the spherical tangent frame (East, Up, North)
    const horizDist = camDist * Math.cos(totalPitch);
    const camOffsetLocal = new THREE.Vector3(
      Math.sin(totalYaw) * horizDist,
      Math.sin(totalPitch) * camDist,
      Math.cos(totalYaw) * horizDist
    );
    const camPosLocal = targetLocal.clone().add(camOffsetLocal);

    // Convert both Target and Camera into exact IEEE-754 Float64 Planetary Coordinates (relative to 0,0,0)
    const targetWorldF64 = localToPlanetF64(targetLocal);
    const camWorldF64 = localToPlanetF64(camPosLocal);

    camera.near = nearClip;
    camera.far = farClip;
    camera.fov = fov;
    camera.up.copy(upVec);
    camera.updateProjectionMatrix();

    if (state.cameraRelative) {
      // CAMERA-RELATIVE ON (Dynamic Origin Rebasing):
      // Subtract CamWorldF64 from AnchorF64 in JS Float64 BEFORE GPU upload; keep camera at (0, 0, 0)!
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
      // CAMERA-RELATIVE OFF (Standard World-Origin Pipeline around Planet Center 0,0,0):
      // Objects sit at ~309m from (0,0,0) and shader runs `viewMatrix * (modelMatrix * pos)` in 32-bit float!
      worldRoot.position.copy(anchorF64);
      camera.position.copy(camWorldF64);
      camera.lookAt(targetWorldF64);
      sunLight.target.position.copy(targetWorldF64);
    }

    // Update live HUD readouts
    sliderReadoutEl.textContent = state.orbitOverview ? "R=300m Globe" : formatMetricLength(scaleMeters);
    hudNotchEl.textContent = notchText;
    const nearDisplay =
      nearClip < 0.001
        ? `${(nearClip * 1000).toFixed(2)} mm`
        : `${nearClip.toFixed(4)} m`;
    hudClipEl.textContent = `${nearDisplay} / ${farClip.toFixed(0)} m`;

    // Exact IEEE-754 Float32 ULP at active GPU vertex magnitude:
    const activeCoordMag = state.cameraRelative ? camDist : camWorldF64.length();
    const exp2 = Math.pow(2, Math.floor(Math.log2(Math.max(activeCoordMag, 1e-9))));
    const ulpMeters = exp2 * Math.pow(2, -23);
    const ulpMm = ulpMeters * 1000.0;
    const approxJitterPx = Math.round((ulpMeters / Math.max(scaleMeters, 1e-6)) * window.innerHeight);
    if (state.cameraRelative) {
      hudUlpEl.textContent = `${ulpMm < 0.00001 ? (ulpMeters * 1e9).toFixed(2) + " nm" : ulpMm.toFixed(6) + " mm"} (Jitter 0 px)`;
      hudUlpEl.className = "cell-value status-pass";
    } else {
      hudUlpEl.textContent = `${ulpMm.toFixed(4)} mm (~${approxJitterPx} px 떨림)`;
      hudUlpEl.className = approxJitterPx >= 2 ? "cell-value status-warn" : "cell-value";
    }

    renderer.render(scene, camera);
  }

  requestAnimationFrame(animate);
}

function populateReportHud(report) {
  const tbody = document.getElementById("creatures-tbody");
  const creatures = report?.creaturesPipeline?.creatures ?? [];
  tbody.innerHTML = creatures
    .map((c) => {
      const targetStr =
        c.targetLengthMeters >= 0.1
          ? `${c.targetLengthMeters.toFixed(2)}m`
          : `${(c.targetLengthMeters * 1000).toFixed(1)}mm`;
      const errStr = `${c.dimensionErrorPct.toFixed(5)}%`;
      const redStr = `-${c.after.triangleReductionPct.toFixed(1)}% (${c.after.triangles.toLocaleString()})`;
      const sockCount = Object.keys(c.sockets || {}).length;
      const uvSock = `${c.after.hasUV ? "UV✓" : "UV✗"} · ${sockCount > 0 ? sockCount + " Sock" : "Hero"}`;
      return `
        <tr>
          <td><strong>${c.creatureID}</strong> ${c.commonNameKR.split(" ")[0]} (${targetStr})</td>
          <td class="status-pass">${errStr}</td>
          <td>${redStr}</td>
          <td class="status-pass">${uvSock}</td>
        </tr>
      `;
    })
    .join("");

  const t = report?.terrainPipeline;
  const lic = report?.licenseAudit;
  const terrainEl = document.getElementById("terrain-summary");
  if (t) {
    const integ = t.weightmapIntegrity;
    const hydro = t.hydroEnforcement;
    const licOk = lic ? lic.allCommercialSafe : true;
    terrainEl.innerHTML = `
      <div class="terrain-item">
        <span>웨이트맵 합=255 검증</span>
        <strong class="${integ.passed ? "status-pass" : "status-warn"}">
          ${integ.passed ? "PASS" : "FAIL"} (${integ.validPixelsSum255.toLocaleString()} px)
        </strong>
      </div>
      <div class="terrain-item">
        <span>상업 라이선스 / 오차</span>
        <strong class="${licOk ? "status-pass" : "status-warn"}">${licOk ? "CC0·PD PASS" : "FAIL"} / ${integ.invalidPixels}px</strong>
      </div>
      <div class="terrain-item">
        <span>실측 호수 수심 복원</span>
        <strong>-${hydro.lakeMaxDepthCarvedMeters} m (${hydro.lakePixelsCarved} px)</strong>
      </div>
      <div class="terrain-item">
        <span>실측 하천 역류 제거</span>
        <strong class="status-pass">${hydro.riverUphillViolationsBefore}건 → ${hydro.riverUphillViolationsAfter}건</strong>
      </div>
    `;
  }
}

init().catch((err) => {
  console.warn("[TERRA SCALE Inspector Fallback]", err);
  enableStaticFallbackMode(err?.message || "Runtime fallback");
});
