// 3D test cell. Meshes are fetched once; each telemetry frame moves them.
// Renders on demand only (new pose, camera move, resize), not 60 times a second.
import * as THREE from "three";
import { OrbitControls } from "three/addons/OrbitControls.js";
import { api } from "./api.js";
import { h } from "./ui.js";

const CELL = 0x1b2130;

export async function createViewer(container, msgEl) {
  const dpr = Math.min(window.devicePixelRatio || 1, 1.5);   // sharper buys little, costs a lot on phones
  const renderer = new THREE.WebGLRenderer({ antialias: dpr < 1.5, powerPreference: "high-performance" });
  renderer.setPixelRatio(dpr);
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  container.prepend(renderer.domElement);

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(CELL);
  scene.fog = new THREE.Fog(CELL, 5, 11);

  // MuJoCo is Z-up: keep its coordinates and tell the camera which way is up
  const camera = new THREE.PerspectiveCamera(38, 1, 0.05, 40);
  camera.up.set(0, 0, 1);
  camera.position.set(2.3, 1.5, 1.25);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.set(0, 0, 0.72);
  controls.enableDamping = true;
  controls.minDistance = 0.8;
  controls.maxDistance = 6;
  controls.maxPolarAngle = Math.PI * 0.53;   // don't go under the floor

  scene.add(new THREE.HemisphereLight(0xe8ecff, 0x1b2130, 1.5));
  const key = new THREE.DirectionalLight(0xffffff, 2.4);
  key.position.set(2, -1.4, 3.6);
  key.castShadow = true;
  scene.add(key.target);
  key.shadow.mapSize.set(1024, 1024);
  key.shadow.radius = 4;
  Object.assign(key.shadow.camera, { left: -1.2, right: 1.2, top: 1.2, bottom: -1.2, near: 1, far: 8 });
  scene.add(key);
  const rim = new THREE.DirectionalLight(0x9aa6ff, 0.9);
  rim.position.set(-2.5, 2, 2);
  scene.add(rim);

  const floor = new THREE.Mesh(new THREE.CircleGeometry(12, 64), new THREE.MeshStandardMaterial({ color: 0x232b3d, roughness: 1 }));
  floor.receiveShadow = true;
  scene.add(floor);
  const grid = new THREE.GridHelper(12, 48, 0x34405a, 0x2a3348);
  grid.rotation.x = Math.PI / 2;
  grid.position.z = 0.001;
  scene.add(grid);

  // ---- render on demand ----
  let follow = true;
  const pelvis = new THREE.Vector3(0, 0, 0.72);
  let queued = false, requestedAt = 0;
  const frame = () => {
    queued = false;
    const moving = controls.update();      // true while damping is still settling
    const following = follow && controls.target.distanceToSquared(pelvis) > 1e-6;
    if (following) controls.target.lerp(pelvis, 0.15);
    renderer.render(scene, camera);
    if (window.r1) window.r1.renders = (window.r1.renders || 0) + 1;   // for checking on-demand rendering
    measure(performance.now() - requestedAt);
    if (moving || following) requestRender();
  };
  const requestRender = () => { if (!queued) { queued = true; requestedAt = performance.now(); requestAnimationFrame(frame); } };

  // ---- adapt to slow devices: if frames keep taking too long, drop shadows, then resolution ----
  const SLOW_MS = 70;
  let slowAvg = 0, samples = 0, level = 0;
  const measure = (ms) => {
    slowAvg = samples ? slowAvg * 0.8 + ms * 0.2 : ms;
    if (++samples < 8 || slowAvg < SLOW_MS || level >= 2) return;
    level++;
    samples = 0;
    if (level === 1) {
      renderer.shadowMap.enabled = false;
      key.castShadow = false;
      scene.traverse((o) => { if (o.material) o.material.needsUpdate = true; });
    } else {
      renderer.setPixelRatio(Math.min(dpr, 0.75));
      resize();
    }
    if (window.r1) window.r1.quality = level;
    console.info(`3D view simplified (step ${level}): frames took ~${Math.round(slowAvg)} ms on this device`);
  };
  controls.addEventListener("change", requestRender);

  const resize = () => {
    const { clientWidth: w, clientHeight: hh } = container;
    renderer.setSize(w, hh, false);
    camera.aspect = w / Math.max(hh, 1);
    camera.updateProjectionMatrix();
    requestRender();
  };
  new ResizeObserver(resize).observe(container);
  resize();

  // ---- robot meshes ----
  msgEl.textContent = "Loading the robot model…";
  const meta = await api.get("/api/scene");
  const blob = await api.get(`/api/scene/meshes.bin?v=${meta.version}`);   // versioned: never a stale cached copy
  const allVerts = new Float32Array(blob, 0, meta.vert_bytes / 4);
  const allFaces = new Uint32Array(blob, meta.vert_bytes);
  const geometries = meta.meshes.map((m) => {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(allVerts.subarray(m.vert_offset * 3, (m.vert_offset + m.vert_count) * 3), 3));
    g.setIndex(new THREE.BufferAttribute(allFaces.subarray(m.face_offset * 3, (m.face_offset + m.face_count) * 3), 1));
    g.computeVertexNormals();
    return g;
  });
  const materials = new Map();   // share one material per colour
  const parts = meta.geoms.map((gm) => {
    const keyc = gm.rgba.join();
    if (!materials.has(keyc)) {
      const [r, g, b, a] = gm.rgba;
      materials.set(keyc, new THREE.MeshStandardMaterial({ color: new THREE.Color(r, g, b), roughness: 0.38, metalness: 0.2,
        transparent: a < 1, opacity: a }));
    }
    const mesh = new THREE.Mesh(geometries[gm.mesh], materials.get(keyc));
    mesh.castShadow = true;
    scene.add(mesh);
    return mesh;
  });
  msgEl.remove();

  let last = null;
  api.on("telemetry", (t) => {
    const p = t.poses;
    if (last && p.length === last.length) {
      let same = true;
      for (let i = 0; i < p.length; i++) if (p[i] !== last[i]) { same = false; break; }
      if (same) return;   // robot didn't move: nothing to draw
    }
    last = p;
    for (let i = 0; i < parts.length; i++) {
      const o = i * 7;
      parts[i].position.set(p[o], p[o + 1], p[o + 2]);
      parts[i].quaternion.set(p[o + 4], p[o + 5], p[o + 6], p[o + 3]);   // MuJoCo is (w,x,y,z)
    }
    pelvis.set(p[0], p[1], Math.max(0.15, p[2] - 0.02));
    key.position.set(p[0] + 2, p[1] - 1.4, 3.6);   // the shadow box (±1.2 m) travels with the robot
    key.target.position.set(p[0], p[1], 0);
    requestRender();
  });

  // ---- camera presets + follow toggle ----
  const view = (x, y, z) => () => {
    camera.position.set(controls.target.x + x, controls.target.y + y, z);
    requestRender();
  };
  const followBox = h("input", { type: "checkbox", checked: true, onchange: (e) => { follow = e.target.checked; requestRender(); } });
  container.append(h("div.cell-tools", {},
    h("button.cell-btn", { onclick: view(2.6, 0, 1.0) }, "Front"),
    h("button.cell-btn", { onclick: view(0, -2.6, 1.0) }, "Side"),
    h("button.cell-btn", { onclick: view(2.3, 1.5, 1.25) }, "Angle"),
    h("label.cell-btn.cell-check", {}, followBox, "Follow"),
  ));
  requestRender();
}
