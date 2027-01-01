import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

/* =========================================================================
 *  Constants
 * ========================================================================= */
const R = 100;                       // globe radius in scene units
const EARTH_RADIUS_KM = 6371;
const DEG2RAD = Math.PI / 180;
const UP = new THREE.Vector3(0, 1, 0);
const DEPTH_RANGE = { min: 0, max: 700 };
const PLAY_DURATION_MS = 16000;      // full 1900 -> now animation
const PICK_EXTRA_MARGIN = 0.3;       // extra hover radius around each dot, in globe units

// depth (km) -> colour ramp: shallow warm red -> deep purple
const DEPTH_STOPS = [
  [0, '#ff3b30'],
  [70, '#ff9f0a'],
  [150, '#ffd60a'],
  [300, '#32d74b'],
  [500, '#0a84ff'],
  [700, '#bf5af2'],
];
const NO_DEPTH_HEX = '#8e8e93';
const STOP_COLORS = DEPTH_STOPS.map(([d, hex]) => [d, new THREE.Color(hex)]);

// USGS event "type" codes (see scripts/build_dataset.py)
const TYPE_EARTHQUAKE = 0;
const TYPE_NUCLEAR = 1;
const TYPE_EXPLOSION = 2;
const TYPE_VOLCANIC = 3;
const NON_NATURAL = {
  [TYPE_NUCLEAR]: { label: '核试验', color: '#f4f6fb' },
  [TYPE_EXPLOSION]: { label: '其他爆炸', color: '#ff5ce1' },
  [TYPE_VOLCANIC]: { label: '火山喷发', color: '#00e0c6' },
};

const INITIAL_VIEW = { lat: 8, lon: 120, dist: 300 };

// Coarse topographic contour lines sampled from vendor/textures/earth-topology.png.
// The source is a grayscale relative-relief map (0 = sea level, ~255 = highest peaks),
// so levels are expressed in that 0..255 scale rather than in metres.
const CONTOUR_W = 400;               // coarse grid columns (~0.9 deg per cell)
const CONTOUR_H = 200;               // coarse grid rows
const CONTOUR_RADIUS = R + 0.12;     // just above the globe surface
const CONTOUR_LEVELS = [20, 45, 80, 120, 165, 210];
const CONTOUR_COLORS = ['#587397', '#6c88ab', '#849fbf', '#9eb6d3', '#bacde6', '#d6e3f5'];

/* =========================================================================
 *  Small helpers
 * ========================================================================= */
const $ = (id) => document.getElementById(id);
const pad2 = (n) => String(n).padStart(2, '0');

function fmtDateUTC(ms) {
  const d = new Date(ms);
  return `${d.getUTCFullYear()}-${pad2(d.getUTCMonth() + 1)}-${pad2(d.getUTCDate())}`;
}
function fmtDateTimeUTC(ms) {
  const d = new Date(ms);
  return `${d.getUTCFullYear()}-${pad2(d.getUTCMonth() + 1)}-${pad2(d.getUTCDate())} ` +
         `${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}`;
}
function fmtInt(n) {
  return Number(n).toLocaleString('zh-CN');
}
function clamp(v, lo, hi) {
  return v < lo ? lo : v > hi ? hi : v;
}
const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, (ch) => ESC_MAP[ch]);
}

/** Geographic -> 3D on a sphere of radius r, matching THREE.SphereGeometry UVs. */
function latLonToVec3(lat, lon, r) {
  const theta = (90 - lat) * DEG2RAD;
  const phi = (lon + 180) * DEG2RAD;
  const sinT = Math.sin(theta);
  return new THREE.Vector3(
    -r * Math.cos(phi) * sinT,
    r * Math.cos(theta),
    r * Math.sin(phi) * sinT
  );
}

function depthColor(depth) {
  if (depth === null || depth === undefined || Number.isNaN(depth)) return new THREE.Color(NO_DEPTH_HEX);
  if (depth <= STOP_COLORS[0][0]) return STOP_COLORS[0][1].clone();
  const last = STOP_COLORS[STOP_COLORS.length - 1];
  if (depth >= last[0]) return last[1].clone();
  for (let i = 1; i < STOP_COLORS.length; i++) {
    const [d1, c1] = STOP_COLORS[i];
    if (depth <= d1) {
      const [d0, c0] = STOP_COLORS[i - 1];
      return c0.clone().lerp(c1, (depth - d0) / (d1 - d0));
    }
  }
  return last[1].clone();
}

/* =========================================================================
 *  Application state
 * ========================================================================= */
const state = {
  minMag: 5.5,
  depthMin: DEPTH_RANGE.min,
  depthMax: DEPTH_RANGE.max,
  timeEndMs: 0,
  showBars: true,
  showDots: true,
  autoRotate: true,
  exag: 3,
  playing: false,
  showContours: true,
  // non-earthquake events (USGS `type`): hidden by default
  showNuclear: false,
  showExplosion: false,
  showVolcanic: false,
};

/* =========================================================================
 *  Data (parallel typed arrays for speed)
 * ========================================================================= */
let meta = null;
let N = 0;
let times, lats, lons, depths, mags, places, colorHexes, types;
let dirX, dirY, dirZ;        // radial unit vector
let xX, xY, xZ;              // bar local X axis (orthonormal)
let zX, zY, zZ;              // bar local Z axis
let dotRArr, barRArr;
let missingDepthCount = 0;
let eqCount = 0;
const nnCounts = { [TYPE_NUCLEAR]: 0, [TYPE_EXPLOSION]: 0, [TYPE_VOLCANIC]: 0 };

/* =========================================================================
 *  Scene objects
 * ========================================================================= */
let renderer, scene, camera, controls, sun;
let dotsMesh = null, barsMesh = null;
let contourLines = null;
let globeMesh = null;
let lastHoverIdx = -1;
let lastHoverInner = '';

/* =========================================================================
 *  Setup renderer / scene / lights / globe
 * ========================================================================= */
function setupScene() {
  const container = $('globe');

  renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setSize(window.innerWidth, window.innerHeight);
  container.appendChild(renderer.domElement);

  scene = new THREE.Scene();
  scene.background = new THREE.Color('#04060d');

  camera = new THREE.PerspectiveCamera(45, window.innerWidth / window.innerHeight, 0.1, 5000);
  camera.position.copy(latLonToVec3(INITIAL_VIEW.lat, INITIAL_VIEW.lon, INITIAL_VIEW.dist));
  camera.lookAt(0, 0, 0);

  controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.085;
  controls.enablePan = false;
  controls.minDistance = 125;
  controls.maxDistance = 720;
  controls.rotateSpeed = 0.55;
  controls.zoomSpeed = 0.9;
  controls.autoRotate = state.autoRotate;
  controls.autoRotateSpeed = 0.45;

  // lights (sun follows the camera so the visible hemisphere stays lit)
  scene.add(new THREE.AmbientLight(0xffffff, 0.9));
  sun = new THREE.DirectionalLight(0xffffff, 2.6);
  scene.add(sun);

  // starfield background (equirectangular texture) — falls back to plain dark
  const loader = new THREE.TextureLoader();
  loader.load(
    'vendor/textures/night-sky.png',
    (tex) => {
      tex.mapping = THREE.EquirectangularReflectionMapping;
      tex.colorSpace = THREE.SRGBColorSpace;
      scene.background = tex;
      scene.backgroundIntensity = 0.85;
    },
    undefined,
    () => {}
  );

  // globe
  const dayTex = loader.load('vendor/textures/earth-blue-marble.jpg');
  dayTex.colorSpace = THREE.SRGBColorSpace;
  dayTex.anisotropy = renderer.capabilities.getMaxAnisotropy();
  const bumpTex = loader.load('vendor/textures/earth-topology.png');

  const globeMat = new THREE.MeshPhongMaterial({
    map: dayTex,
    bumpMap: bumpTex,
    bumpScale: 1.4,
    color: 0xc6d1e3,
    emissive: 0x0a1424,
    emissiveIntensity: 0.6,
    specular: 0x1c2c44,
    shininess: 10,
    transparent: true,
    opacity: 0.82,
    depthWrite: true,
  });
  globeMesh = new THREE.Mesh(new THREE.SphereGeometry(R, 128, 96), globeMat);
  globeMesh.renderOrder = 0;
  scene.add(globeMesh);

  // atmosphere glow
  const atmoMat = new THREE.ShaderMaterial({
    vertexShader: `
      varying vec3 vNormal;
      void main() {
        vNormal = normalize(normalMatrix * normal);
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }`,
    fragmentShader: `
      varying vec3 vNormal;
      void main() {
        float d = max(0.0, 0.72 - dot(vNormal, vec3(0.0, 0.0, 1.0)));
        float i = pow(d, 3.0) * 1.5;
        gl_FragColor = vec4(0.30, 0.62, 1.0, 1.0) * i;
      }`,
    side: THREE.BackSide,
    blending: THREE.AdditiveBlending,
    transparent: true,
    depthWrite: false,
  });
  const atmoMesh = new THREE.Mesh(new THREE.SphereGeometry(R * 1.16, 64, 48), atmoMat);
  atmoMesh.renderOrder = 2;
  scene.add(atmoMesh);

  window.addEventListener('resize', onResize);
}

function onResize() {
  camera.aspect = window.innerWidth / window.innerHeight;
  camera.updateProjectionMatrix();
  renderer.setSize(window.innerWidth, window.innerHeight);
}

/* =========================================================================
 *  Coarse topographic contour lines
 *  Marching squares over a down-sampled copy of the relief map, drawn as
 *  line segments floating just above the globe. Ocean (value 0) yields none.
 * ========================================================================= */
function loadImage(src) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(`无法加载贴图：${src}`));
    img.src = src;
  });
}

// edge ids of a marching-squares cell: 0 top, 1 right, 2 bottom, 3 left
// bitmask: TL=8, TR=4, BR=2, BL=1
const MS_TABLE = [
  [], [[3, 2]], [[2, 1]], [[3, 1]], [[0, 1]], [[0, 1], [3, 2]], [[0, 2]], [[0, 3]],
  [[0, 3]], [[0, 2]], [[0, 3], [1, 2]], [[0, 1]], [[3, 1]], [[1, 2]], [[3, 2]], [],
];

async function buildContours() {
  const img = await loadImage('vendor/textures/earth-topology.png');
  const W = CONTOUR_W, H = CONTOUR_H;

  // Down-sample the relief map to a coarse grid; the browser's bilinear
  // filtering keeps the field smooth enough for marching squares.
  const cv = document.createElement('canvas');
  cv.width = W; cv.height = H;
  const ctx = cv.getContext('2d', { willReadFrequently: true });
  ctx.imageSmoothingEnabled = true;
  ctx.imageSmoothingQuality = 'medium';
  ctx.drawImage(img, 0, 0, W, H);
  const px = ctx.getImageData(0, 0, W, H).data;
  const field = new Float32Array(W * H);
  for (let i = 0; i < W * H; i++) field[i] = px[i * 4];   // grayscale -> red channel
  const at = (r, c) => field[r * W + (c % W)];            // wraps across the antimeridian

  const positions = [];
  const colors = [];
  const color = new THREE.Color();

  // grid pixel coordinates (x right, y down) -> point just above the sphere
  const pushVertex = (x, y) => {
    const theta = (y / H) * Math.PI;          // colatitude
    const phi = (x / W) * Math.PI * 2;        // lon + 180
    const s = Math.sin(theta) * CONTOUR_RADIUS;
    positions.push(-Math.cos(phi) * s, Math.cos(theta) * CONTOUR_RADIUS, Math.sin(phi) * s);
    colors.push(color.r, color.g, color.b);
  };

  for (let li = 0; li < CONTOUR_LEVELS.length; li++) {
    const level = CONTOUR_LEVELS[li];
    color.set(CONTOUR_COLORS[li]);
    for (let r = 0; r < H - 1; r++) {
      for (let c = 0; c < W; c++) {
        const tl = at(r, c), tr = at(r, c + 1), br = at(r + 1, c + 1), bl = at(r + 1, c);
        const mask = (tl > level ? 8 : 0) | (tr > level ? 4 : 0) | (br > level ? 2 : 0) | (bl > level ? 1 : 0);
        if (mask === 0 || mask === 15) continue;
        const pairs = MS_TABLE[mask];
        for (let k = 0; k < pairs.length; k++) {
          const e = pairs[k];
          for (let m = 0; m < 2; m++) {
            const edge = e[m];
            let t, x, y;
            if (edge === 0) { t = (level - tl) / (tr - tl); x = c + t; y = r; }
            else if (edge === 1) { t = (level - tr) / (br - tr); x = c + 1; y = r + t; }
            else if (edge === 2) { t = (level - bl) / (br - bl); x = c + t; y = r + 1; }
            else { t = (level - tl) / (bl - tl); x = c; y = r + t; }
            pushVertex(x, y);
          }
        }
      }
    }
  }

  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  const mat = new THREE.LineBasicMaterial({
    vertexColors: true,
    transparent: true,
    opacity: 0.9,
    depthWrite: false,
    toneMapped: false,
  });
  const lines = new THREE.LineSegments(geo, mat);
  lines.renderOrder = 1;       // after the globe (0), before the atmosphere (2)
  lines.name = 'contours';
  return lines;
}

/* =========================================================================
 *  Load dataset
 * ========================================================================= */
/**
 * Fetch the dataset in a way that works on any static host (GitHub Pages,
 * `python -m http.server`, server.py, ...):
 *   - the payload is the pre-gzipped data/earthquakes.json.gz (~0.97 MB instead of ~2.9 MB);
 *   - if the host does not transparently decode it, we gunzip it in the browser
 *     via DecompressionStream; if a server already decoded it (Content-Encoding),
 *     the response is plain JSON and parsed directly.
 */
async function fetchDataset() {
  const res = await fetch('data/earthquakes.json.gz', { cache: 'no-cache' });
  if (!res.ok) throw new Error(`加载数据失败：HTTP ${res.status}（data/earthquakes.json.gz）`);
  const raw = new Uint8Array(await res.arrayBuffer());

  if (raw.length < 2 || raw[0] !== 0x1f || raw[1] !== 0x8b) {
    return JSON.parse(new TextDecoder('utf-8').decode(raw));   // already decompressed by the server
  }
  if (typeof DecompressionStream === 'undefined') {
    throw new Error('当前浏览器不支持 gzip 解压（DecompressionStream），请使用新版 Edge / Chrome / Firefox / Safari');
  }
  const stream = new Response(raw).body.pipeThrough(new DecompressionStream('gzip'));
  return JSON.parse(await new Response(stream).text());
}

async function loadData() {
  const payload = await fetchDataset();
  meta = payload.meta;
  const rows = payload.rows || [];
  N = rows.length;

  times = new Float64Array(N);
  lats = new Float32Array(N);
  lons = new Float32Array(N);
  depths = new Float32Array(N);
  mags = new Float32Array(N);
  places = new Array(N);
  colorHexes = new Array(N);
  types = new Uint8Array(N);
  dirX = new Float32Array(N); dirY = new Float32Array(N); dirZ = new Float32Array(N);
  xX = new Float32Array(N); xY = new Float32Array(N); xZ = new Float32Array(N);
  zX = new Float32Array(N); zY = new Float32Array(N); zZ = new Float32Array(N);
  dotRArr = new Float32Array(N);
  barRArr = new Float32Array(N);

  missingDepthCount = 0;
  eqCount = 0;
  nnCounts[TYPE_NUCLEAR] = 0; nnCounts[TYPE_EXPLOSION] = 0; nnCounts[TYPE_VOLCANIC] = 0;
  for (let i = 0; i < N; i++) {
    const row = rows[i];
    const t = row[0], lat = row[1], lon = row[2], dep = row[3], mag = row[4], place = row[5];
    const etype = row[6] || TYPE_EARTHQUAKE;
    types[i] = etype;
    if (etype === TYPE_EARTHQUAKE) eqCount++;
    else if (etype in nnCounts) nnCounts[etype]++; else nnCounts[TYPE_EXPLOSION]++;
    times[i] = t;
    lats[i] = lat;
    lons[i] = lon;
    const hasDepth = dep !== null && dep !== undefined;
    depths[i] = hasDepth ? dep : NaN;
    if (!hasDepth) missingDepthCount++;
    mags[i] = mag;
    places[i] = place || '';

    const d = latLonToVec3(lat, lon, 1);
    dirX[i] = d.x; dirY[i] = d.y; dirZ[i] = d.z;

    // orthonormal basis with Y = radial direction (for oriented cylinder bars)
    let ax, ay, az;
    if (Math.abs(d.y) < 0.99) { ax = 0; ay = 1; az = 0; } else { ax = 1; ay = 0; az = 0; }
    let xx = ay * d.z - az * d.y;
    let xy = az * d.x - ax * d.z;
    let xz = ax * d.y - ay * d.x;
    const xl = Math.hypot(xx, xy, xz) || 1;
    xx /= xl; xy /= xl; xz /= xl;
    // Z = X × Y (right-handed)
    const zx = xy * d.z - xz * d.y;
    const zy = xz * d.x - xx * d.z;
    const zz = xx * d.y - xy * d.x;
    xX[i] = xx; xY[i] = xy; xZ[i] = xz;
    zX[i] = zx; zY[i] = zy; zZ[i] = zz;

    dotRArr[i] = 0.55 + 0.30 * (mag - 5.5) + (etype === TYPE_EARTHQUAKE ? 0 : 0.18);
    barRArr[i] = 0.18 + 0.095 * (mag - 5.5);

    const c = etype === TYPE_EARTHQUAKE ? depthColor(hasDepth ? dep : null)
      : new THREE.Color((NON_NATURAL[etype] || NON_NATURAL[TYPE_EXPLOSION]).color);
    colorHexes[i] = '#' + c.getHexString();
  }
}

/* =========================================================================
 *  GPU layers: instanced dots + instanced depth bars
 * ========================================================================= */
function createLayers() {
  // surface markers: tiny octahedra (8 triangles each — cheap at 40k instances)
  const dotGeo = new THREE.OctahedronGeometry(1.15, 0);
  const dotMat = new THREE.MeshBasicMaterial({ toneMapped: false });
  dotsMesh = new THREE.InstancedMesh(dotGeo, dotMat, N);
  dotsMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  dotsMesh.frustumCulled = false;

  // depth bars: unit cylinder, height along local Y, scaled/oriented per instance
  const barGeo = new THREE.CylinderGeometry(1, 1, 1, 5, 1, false);
  const barMat = new THREE.MeshBasicMaterial({ toneMapped: false });
  barsMesh = new THREE.InstancedMesh(barGeo, barMat, N);
  barsMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  barsMesh.frustumCulled = false;

  const c = new THREE.Color();
  for (let i = 0; i < N; i++) {
    c.set(colorHexes[i]);
    dotsMesh.setColorAt(i, c);
    barsMesh.setColorAt(i, c);
  }
  dotsMesh.instanceColor.needsUpdate = true;
  barsMesh.instanceColor.needsUpdate = true;

  scene.add(dotsMesh, barsMesh);
}

/* =========================================================================
 *  Filtering / rebuild of instanced matrices
 * ========================================================================= */
let rebuildQueued = false;

function scheduleRebuild() {
  if (rebuildQueued) return;
  rebuildQueued = true;
  requestAnimationFrame(() => {
    rebuildQueued = false;
    rebuild();
  });
}

function typeEnabled(t) {
  switch (t) {
    case TYPE_EARTHQUAKE: return true;
    case TYPE_NUCLEAR: return state.showNuclear;
    case TYPE_EXPLOSION: return state.showExplosion;
    case TYPE_VOLCANIC: return state.showVolcanic;
    default: return false;
  }
}

function isVisibleIndex(i) {
  if (!typeEnabled(types[i])) return false;
  if (times[i] > state.timeEndMs || mags[i] < state.minMag) return false;
  const dep = depths[i];
  if (Number.isNaN(dep)) {
    return state.depthMin <= DEPTH_RANGE.min && state.depthMax >= DEPTH_RANGE.max;
  }
  return dep >= state.depthMin && dep <= state.depthMax;
}

function rebuild() {
  if (!meta || !dotsMesh) return;

  const dotsArr = dotsMesh.instanceMatrix.array;
  const barsArr = barsMesh.instanceMatrix.array;
  const minMag = state.minMag;
  const dMin = state.depthMin, dMax = state.depthMax;
  const tEnd = state.timeEndMs;
  const fullDepth = dMin <= DEPTH_RANGE.min && dMax >= DEPTH_RANGE.max;
  const kmToUnits = (R * state.exag) / EARTH_RADIUS_KM;
  const dotOffset = R + 0.35;

  let shown = 0;
  let maxMagShown = 0;
  let maxDepthShown = 0;
  let hasDepthShown = false;

  for (let i = 0; i < N; i++) {
    const o = i * 16;
    const dep = depths[i];
    const hasDepth = !Number.isNaN(dep);
    const etype = types[i];

    let vis = typeEnabled(etype) && times[i] <= tEnd && mags[i] >= minMag;
    if (vis) {
      if (!hasDepth) vis = fullDepth;
      else vis = dep >= dMin && dep <= dMax;
    }

    if (!vis) {
      dotsArr.fill(0, o, o + 16);
      barsArr.fill(0, o, o + 16);
      continue;
    }

    shown++;
    if (mags[i] > maxMagShown) maxMagShown = mags[i];
    if (hasDepth && dep > maxDepthShown) { maxDepthShown = dep; hasDepthShown = true; }

    const dx = dirX[i], dy = dirY[i], dz = dirZ[i];

    // --- surface dot: uniform scale + translation along the radial direction
    const s = dotRArr[i];
    dotsArr[o] = s;      dotsArr[o + 1] = 0;  dotsArr[o + 2] = 0;  dotsArr[o + 3] = 0;
    dotsArr[o + 4] = 0;  dotsArr[o + 5] = s;  dotsArr[o + 6] = 0;  dotsArr[o + 7] = 0;
    dotsArr[o + 8] = 0;  dotsArr[o + 9] = 0;  dotsArr[o + 10] = s; dotsArr[o + 11] = 0;
    dotsArr[o + 12] = dx * dotOffset;
    dotsArr[o + 13] = dy * dotOffset;
    dotsArr[o + 14] = dz * dotOffset;
    dotsArr[o + 15] = 1;

    // --- depth bar: cylinder from the surface inward (natural earthquakes only)
    if (etype === TYPE_EARTHQUAKE && hasDepth && dep > 0) {
      const height = dep * kmToUnits + 0.5;     // top sits 0.25 above the surface
      const rMid = R + 0.25 - height / 2;
      const br = barRArr[i];
      barsArr[o] = xX[i] * br;   barsArr[o + 1] = xY[i] * br;   barsArr[o + 2] = xZ[i] * br;   barsArr[o + 3] = 0;
      barsArr[o + 4] = dx * height; barsArr[o + 5] = dy * height; barsArr[o + 6] = dz * height; barsArr[o + 7] = 0;
      barsArr[o + 8] = zX[i] * br; barsArr[o + 9] = zY[i] * br; barsArr[o + 10] = zZ[i] * br; barsArr[o + 11] = 0;
      barsArr[o + 12] = dx * rMid; barsArr[o + 13] = dy * rMid; barsArr[o + 14] = dz * rMid; barsArr[o + 15] = 1;
    } else {
      barsArr.fill(0, o, o + 16);
    }
  }

  dotsMesh.instanceMatrix.needsUpdate = true;
  barsMesh.instanceMatrix.needsUpdate = true;
  dotsMesh.visible = state.showDots;
  barsMesh.visible = state.showBars;

  $('stat-shown').textContent = fmtInt(shown);
  $('stat-maxmag').textContent = shown ? maxMagShown.toFixed(1) : '–';
  $('stat-deepest').textContent = hasDepthShown ? fmtInt(Math.round(maxDepthShown)) : '–';
  hoverDirty = true;
}

/* =========================================================================
 *  Hover picking (angular nearest neighbour; fast for 40k points)
 * ========================================================================= */
const raycaster = new THREE.Raycaster();
const mouse = { inside: false, ndc: new THREE.Vector2(), x: 0, y: 0 };
let hoverDirty = false;
let lastHoverAt = 0;
const globeSphere = new THREE.Sphere(new THREE.Vector3(0, 0, 0), R);
const hitPoint = new THREE.Vector3();

function onPointerMove(e) {
  const rect = renderer.domElement.getBoundingClientRect();
  mouse.x = e.clientX;
  mouse.y = e.clientY;
  mouse.ndc.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
  mouse.ndc.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
  mouse.inside = true;
  hoverDirty = true;
}
function onPointerLeave() {
  mouse.inside = false;
  hoverDirty = false;
  hideTooltip();
  renderer.domElement.style.cursor = '';
}

function doHover() {
  if (!mouse.inside || !meta) { hideTooltip(); return; }
  raycaster.setFromCamera(mouse.ndc, camera);
  if (!raycaster.ray.intersectSphere(globeSphere, hitPoint)) {
    hideTooltip();
    renderer.domElement.style.cursor = '';
    return;
  }

  const hx = hitPoint.x / R, hy = hitPoint.y / R, hz = hitPoint.z / R;

  // A point is a candidate when the pointer is within its rendered dot radius
  // (+ a small margin); the candidate with the smallest normalised distance wins.
  let bestIdx = -1;
  let bestScore = Infinity;
  for (let i = 0; i < N; i++) {
    if (!isVisibleIndex(i)) continue;
    const dot = dirX[i] * hx + dirY[i] * hy + dirZ[i] * hz;
    if (dot <= 0) continue;
    const tol = (dotRArr[i] + PICK_EXTRA_MARGIN) / R;
    if (dot < Math.cos(tol)) continue;
    const score = Math.acos(Math.min(1, dot)) / tol;
    if (score < bestScore) {
      bestScore = score;
      bestIdx = i;
    }
  }

  if (bestIdx < 0) {
    hideTooltip();
    renderer.domElement.style.cursor = '';
    return;
  }
  renderer.domElement.style.cursor = 'pointer';
  showTooltip(bestIdx, mouse.x, mouse.y);
}

function tooltipHTML(i) {
  const dep = depths[i];
  const depthStr = Number.isNaN(dep)
    ? '深度 <b>未知</b>'
    : `深度 <b>${dep < 10 ? dep.toFixed(1) : dep.toFixed(0)}</b> km`;
  const lat = lats[i], lon = lons[i];
  const latStr = `${Math.abs(lat).toFixed(2)}°${lat >= 0 ? 'N' : 'S'}`;
  const lonStr = `${Math.abs(lon).toFixed(2)}°${lon >= 0 ? 'E' : 'W'}`;
  const place = places[i] ? escapeHtml(places[i]) : '未知区域';
  const nn = types[i] !== TYPE_EARTHQUAKE ? (NON_NATURAL[types[i]] || NON_NATURAL[TYPE_EXPLOSION]) : null;
  const typeRow = nn ? `<div class="tt-type">${nn.label} · USGS 标记的非天然事件</div>` : '';
  return (
    `<div class="tt-title">M ${mags[i].toFixed(1)}<i class="tt-dot" style="background:${colorHexes[i]}"></i></div>` +
    typeRow +
    `<div class="tt-place">${place}</div>` +
    `<div class="tt-row">${depthStr}</div>` +
    `<div class="tt-row">${fmtDateTimeUTC(times[i])} UTC</div>` +
    `<div class="tt-row tt-coord">${latStr}, ${lonStr}</div>`
  );
}

const tooltipEl = () => $('tooltip');

function showTooltip(i, cx, cy) {
  const el = tooltipEl();
  if (i !== lastHoverIdx) {
    lastHoverIdx = i;
    lastHoverInner = tooltipHTML(i);
    el.innerHTML = lastHoverInner;
  }
  el.hidden = false;
  const pad = 12;
  const tw = el.offsetWidth, th = el.offsetHeight;
  let x = cx + 18;
  let y = cy + 18;
  if (x + tw + pad > window.innerWidth) x = cx - tw - 18;
  if (y + th + pad > window.innerHeight) y = cy - th - 18;
  el.style.left = Math.max(pad, x) + 'px';
  el.style.top = Math.max(pad, y) + 'px';
}

function hideTooltip() {
  const el = tooltipEl();
  if (!el.hidden) el.hidden = true;
  lastHoverIdx = -1;
}

/* =========================================================================
 *  Timeline / playback
 * ========================================================================= */
let lastPlaybackRebuild = 0;

function sliderToMs(v) {
  return meta.fromMs + (v / 1000) * (meta.toMs - meta.fromMs);
}
function msToSlider(ms) {
  return Math.round(clamp((ms - meta.fromMs) / (meta.toMs - meta.fromMs), 0, 1) * 1000);
}

function updateTimelineUI() {
  if (!meta) return;
  const el = $('time-slider');
  const label = $('time-label');
  el.value = String(msToSlider(state.timeEndMs));
  label.textContent = state.timeEndMs >= meta.toMs
    ? `${fmtDateUTC(meta.fromMs)} → ${fmtDateUTC(meta.toMs)}`
    : fmtDateUTC(state.timeEndMs);
}

function setPlaying(on) {
  state.playing = on;
  const btn = $('play-btn');
  btn.textContent = on ? '⏸' : '▶';
  btn.setAttribute('aria-label', on ? '暂停时间轴' : '播放时间轴');
  btn.title = on ? '暂停时间轴' : '播放时间轴';
}

function togglePlay() {
  if (!meta) return;
  if (state.playing) { setPlaying(false); return; }
  if (state.timeEndMs >= meta.toMs - 1) state.timeEndMs = meta.fromMs;
  setPlaying(true);
  lastPlaybackRebuild = 0;
  rebuild();
  updateTimelineUI();
}

/* =========================================================================
 *  UI bindings
 * ========================================================================= */
function updateDepthLabel() {
  $('depth-out').textContent = `${state.depthMin} – ${state.depthMax} km`;
}

function selectedNonNaturalCount() {
  return (state.showNuclear ? nnCounts[TYPE_NUCLEAR] : 0) +
         (state.showExplosion ? nnCounts[TYPE_EXPLOSION] : 0) +
         (state.showVolcanic ? nnCounts[TYPE_VOLCANIC] : 0);
}

function updateNonNaturalOut() {
  const nn = selectedNonNaturalCount();
  $('nn-out').textContent = nn > 0 ? `显示 ${fmtInt(nn)} 次` : '隐藏';
  $('stat-total').textContent = fmtInt(eqCount + nn);
}

function bindUI() {
  const minMagEl = $('min-mag');
  const minMagOut = $('min-mag-out');
  minMagEl.addEventListener('input', () => {
    state.minMag = parseFloat(minMagEl.value);
    minMagOut.textContent = 'M ' + state.minMag.toFixed(1);
    scheduleRebuild();
  });

  const depthMinEl = $('depth-min');
  const depthMaxEl = $('depth-max');
  depthMinEl.addEventListener('input', () => {
    let v = parseFloat(depthMinEl.value);
    if (v > state.depthMax) state.depthMax = v;
    state.depthMin = v;
    depthMaxEl.value = String(state.depthMax);
    updateDepthLabel();
    scheduleRebuild();
  });
  depthMaxEl.addEventListener('input', () => {
    let v = parseFloat(depthMaxEl.value);
    if (v < state.depthMin) state.depthMin = v;
    state.depthMax = v;
    depthMinEl.value = String(state.depthMin);
    updateDepthLabel();
    scheduleRebuild();
  });

  const exagEl = $('exag');
  const exagOut = $('exag-out');
  exagEl.addEventListener('input', () => {
    state.exag = parseFloat(exagEl.value);
    exagOut.textContent = '×' + state.exag;
    scheduleRebuild();
  });

  $('show-bars').addEventListener('change', (e) => {
    state.showBars = e.target.checked;
    if (barsMesh) barsMesh.visible = state.showBars;
    hoverDirty = true;
  });
  $('show-dots').addEventListener('change', (e) => {
    state.showDots = e.target.checked;
    if (dotsMesh) dotsMesh.visible = state.showDots;
    hoverDirty = true;
  });
  $('show-contours').addEventListener('change', (e) => {
    state.showContours = e.target.checked;
    if (contourLines) contourLines.visible = state.showContours;
  });
  $('auto-rotate').addEventListener('change', (e) => {
    state.autoRotate = e.target.checked;
    controls.autoRotate = state.autoRotate;
  });

  // non-earthquake event categories (hidden by default)
  const nnBindings = [
    ['show-nuclear', 'showNuclear'],
    ['show-explosion', 'showExplosion'],
    ['show-volcanic', 'showVolcanic'],
  ];
  for (const [id, key] of nnBindings) {
    $(id).addEventListener('change', (e) => {
      state[key] = e.target.checked;
      updateNonNaturalOut();
      scheduleRebuild();
    });
  }

  $('reset-filters').addEventListener('click', resetFilters);
  $('reset-view').addEventListener('click', resetView);

  $('play-btn').addEventListener('click', togglePlay);

  const timeSlider = $('time-slider');
  timeSlider.addEventListener('input', () => {
    if (!meta) return;
    if (state.playing) setPlaying(false);
    state.timeEndMs = sliderToMs(parseFloat(timeSlider.value));
    $('time-label').textContent = fmtDateUTC(state.timeEndMs);
    scheduleRebuild();
  });

  // hover events on the canvas only (panels sit above it and swallow their own events)
  const dom = renderer.domElement;
  dom.addEventListener('pointermove', onPointerMove);
  dom.addEventListener('pointerdown', onPointerMove);
  dom.addEventListener('pointerleave', onPointerLeave);
  dom.addEventListener('pointercancel', onPointerLeave);

  controls.addEventListener('change', () => {
    if (mouse.inside) hoverDirty = true;
  });
}

function resetFilters() {
  if (!meta) return;
  setPlaying(false);
  state.minMag = 5.5;
  state.depthMin = DEPTH_RANGE.min;
  state.depthMax = DEPTH_RANGE.max;
  state.exag = 3;
  state.showBars = true;
  state.showDots = true;
  state.showContours = true;
  state.autoRotate = true;
  state.showNuclear = false;
  state.showExplosion = false;
  state.showVolcanic = false;
  state.timeEndMs = meta.toMs;

  $('min-mag').value = '5.5';
  $('min-mag-out').textContent = 'M 5.5';
  $('depth-min').value = String(DEPTH_RANGE.min);
  $('depth-max').value = String(DEPTH_RANGE.max);
  updateDepthLabel();
  $('exag').value = '3';
  $('exag-out').textContent = '×3';
  $('show-bars').checked = true;
  $('show-dots').checked = true;
  $('show-contours').checked = true;
  $('auto-rotate').checked = true;
  if (contourLines) contourLines.visible = true;
  $('show-nuclear').checked = false;
  $('show-explosion').checked = false;
  $('show-volcanic').checked = false;
  controls.autoRotate = true;

  updateNonNaturalOut();
  updateTimelineUI();
  rebuild();
}

function resetView() {
  if (!camera) return;
  camera.position.copy(latLonToVec3(INITIAL_VIEW.lat, INITIAL_VIEW.lon, INITIAL_VIEW.dist));
  controls.target.set(0, 0, 0);
  controls.update();
}

/* =========================================================================
 *  Render loop
 * ========================================================================= */
let prevT = performance.now();

function animate(now) {
  requestAnimationFrame(animate);
  const dt = Math.min(now - prevT, 100);
  prevT = now;

  if (state.playing && meta) {
    const span = meta.toMs - meta.fromMs;
    state.timeEndMs += span * (dt / PLAY_DURATION_MS);
    const ended = state.timeEndMs >= meta.toMs;
    if (ended) {
      state.timeEndMs = meta.toMs;
      setPlaying(false);
    }
    if (ended || now - lastPlaybackRebuild >= 50) {
      lastPlaybackRebuild = now;
      rebuild();
      updateTimelineUI();
    }
  }

  controls.update();
  if (sun) sun.position.copy(camera.position);

  if (mouse.inside && hoverDirty && now - lastHoverAt >= 45) {
    lastHoverAt = now;
    hoverDirty = false;
    doHover();
  }

  renderer.render(scene, camera);
}

/* =========================================================================
 *  Boot
 * ========================================================================= */
async function main() {
  setupScene();
  await loadData();
  createLayers();
  try {
    contourLines = await buildContours();
    contourLines.visible = state.showContours;
    scene.add(contourLines);
  } catch (err) {
    console.warn('等高线生成失败（已跳过）：', err);
  }

  state.timeEndMs = meta.toMs;
  $('cnt-nuclear').textContent = fmtInt(nnCounts[TYPE_NUCLEAR]);
  $('cnt-explosion').textContent = fmtInt(nnCounts[TYPE_EXPLOSION]);
  $('cnt-volcanic').textContent = fmtInt(nnCounts[TYPE_VOLCANIC]);
  $('legend-nodepth').textContent = fmtInt(missingDepthCount);
  const totalNN = nnCounts[TYPE_NUCLEAR] + nnCounts[TYPE_EXPLOSION] + nnCounts[TYPE_VOLCANIC];
  const yFrom = new Date(meta.fromMs).getUTCFullYear();
  const yTo = new Date(meta.toMs).getUTCFullYear();
  $('subtitle').textContent =
    `USGS ComCat · M ≥ ${meta.minMag} · ${yFrom}–${yTo} · 天然地震 ${fmtInt(eqCount)} · 非天然事件 ${fmtInt(totalNN)}`;
  updateNonNaturalOut();

  bindUI();
  updateDepthLabel();
  updateTimelineUI();
  setPlaying(false);
  rebuild();

  const loading = $('loading');
  loading.classList.add('hidden');
  setTimeout(() => loading.remove(), 500);

  prevT = performance.now();
  requestAnimationFrame(animate);
}

function showError(err) {
  console.error(err);
  const loading = $('loading');
  if (loading) loading.classList.add('hidden');
  const el = $('error');
  el.hidden = false;
  el.textContent = '无法加载三维地震可视化：\n' + (err && err.message ? err.message : String(err));
}

main().catch(showError);
