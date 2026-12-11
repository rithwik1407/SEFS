// The semantic map in 3D: every document is a sphere, every folder a glowing
// territory around its documents. Positions come from the engine's layout,
// so distance means "different meaning". Rotate, zoom, click to inspect.

import { useEffect, useRef } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { CSS2DObject, CSS2DRenderer } from "three/examples/jsm/renderers/CSS2DRenderer.js";
import type { Graph } from "../api";
import type { Theme } from "../theme";
import { prefersReducedMotion } from "../util";

const SCALE = 6;          // engine coordinates are in [-1, 1]
const NODE_R = 0.16;

type Props = {
  graph: Graph;
  colors: Map<number, string>;
  fallback: string;
  theme: Theme;
  selected: number | null;
  focusFolder: number | null;
  autoRotate: boolean;
  resetKey: number;
  onSelect: (id: number | null) => void;
  onHover?: (name: string | null) => void;
};

type NodeObj = {
  mesh: THREE.Mesh<THREE.SphereGeometry, THREE.MeshStandardMaterial>;
  target: THREE.Vector3;
  scale: number;          // animated
  targetScale: number;
  folderId: number | null;
  misplaced: boolean;
  label: CSS2DObject;
  pin?: THREE.Mesh;
  dying?: boolean;
};

type FolderObj = {
  group: THREE.Group;
  shell: THREE.Mesh<THREE.SphereGeometry, THREE.MeshBasicMaterial>;
  core: THREE.Mesh<THREE.SphereGeometry, THREE.MeshBasicMaterial>;
  label: CSS2DObject;
  target: THREE.Vector3;
  radius: number;
  phase: number;
};

type Ctx = {
  renderer: THREE.WebGLRenderer;
  labels: CSS2DRenderer;
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  nodes: Map<number, NodeObj>;
  folders: Map<number, FolderObj>;
  edges: THREE.LineSegments<THREE.BufferGeometry, THREE.LineBasicMaterial>;
  edgePairs: [number, number][];
  halo: THREE.Mesh<THREE.RingGeometry, THREE.MeshBasicMaterial>;
  stars: THREE.Points<THREE.BufferGeometry, THREE.PointsMaterial>;
  hemi: THREE.HemisphereLight;
  focusTarget: THREE.Vector3 | null;
  hovered: number | null;
  intro: boolean;
  raf: number;
};

const sphereGeo = new THREE.SphereGeometry(1, 32, 20);

function makeLabel(className: string, text: string): CSS2DObject {
  const div = document.createElement("div");
  div.className = className;
  div.textContent = text;
  return new CSS2DObject(div);
}

export default function Map3D(props: Props) {
  const host = useRef<HTMLDivElement>(null);
  const ctx = useRef<Ctx | null>(null);
  const latest = useRef(props);
  latest.current = props;

  // ---------- build the scene once ----------
  useEffect(() => {
    const el = host.current!;
    const reduce = prefersReducedMotion();
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setClearColor(0x000000, 0);
    el.appendChild(renderer.domElement);

    const labels = new CSS2DRenderer();
    labels.domElement.className = "map3d-labels";
    el.appendChild(labels.domElement);

    const scene = new THREE.Scene();
    scene.fog = new THREE.Fog(0x000000, 18, 40);
    const camera = new THREE.PerspectiveCamera(50, 1, 0.1, 200);
    camera.position.set(0, 4, reduce ? 15 : 34);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.08;
    controls.minDistance = 4;
    controls.maxDistance = 40;
    controls.autoRotateSpeed = 0.6;

    const hemi = new THREE.HemisphereLight(0xffffff, 0x223344, 1.4);
    scene.add(hemi);
    const key = new THREE.DirectionalLight(0xffffff, 1.6);
    key.position.set(6, 10, 8);
    scene.add(key);

    const edges = new THREE.LineSegments(
      new THREE.BufferGeometry(),
      new THREE.LineBasicMaterial({ transparent: true, opacity: 0.28, depthWrite: false }),
    );
    scene.add(edges);

    const halo = new THREE.Mesh(
      new THREE.RingGeometry(1.35, 1.6, 48),
      new THREE.MeshBasicMaterial({ transparent: true, opacity: 0.9, side: THREE.DoubleSide, depthWrite: false }),
    );
    halo.visible = false;
    scene.add(halo);

    // a faint star field gives depth when rotating
    const starPos = new Float32Array(900 * 3);
    for (let i = 0; i < 900; i++) {
      const r = 30 + Math.random() * 40;
      const t = Math.random() * Math.PI * 2;
      const p = Math.acos(2 * Math.random() - 1);
      starPos.set([r * Math.sin(p) * Math.cos(t), r * Math.cos(p), r * Math.sin(p) * Math.sin(t)], i * 3);
    }
    const starGeo = new THREE.BufferGeometry();
    starGeo.setAttribute("position", new THREE.BufferAttribute(starPos, 3));
    const stars = new THREE.Points(starGeo, new THREE.PointsMaterial({ size: 0.12, transparent: true, opacity: 0.6, depthWrite: false }));
    scene.add(stars);

    const c: Ctx = {
      renderer, labels, scene, camera, controls, edges, halo, stars, hemi,
      nodes: new Map(), folders: new Map(), edgePairs: [], focusTarget: null, hovered: null,
      intro: !reduce, raf: 0,
    };
    ctx.current = c;
    controls.addEventListener("start", () => (c.intro = false));

    const resize = () => {
      const w = el.clientWidth, h = el.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h);
      labels.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    };
    const ro = new ResizeObserver(resize);
    ro.observe(el);
    resize();

    // ---------- picking ----------
    const ray = new THREE.Raycaster();
    const ndc = new THREE.Vector2();
    const pick = (ev: PointerEvent): number | null => {
      const r = renderer.domElement.getBoundingClientRect();
      ndc.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
      ray.setFromCamera(ndc, camera);
      const meshes = [...c.nodes.values()].filter((n) => !n.dying).map((n) => n.mesh);
      const hit = ray.intersectObjects(meshes, false)[0];
      return hit ? (hit.object.userData.id as number) : null;
    };
    let down: { x: number; y: number } | null = null;
    const onMove = (ev: PointerEvent) => {
      const id = pick(ev);
      if (id !== c.hovered) {
        c.hovered = id;
        renderer.domElement.style.cursor = id !== null ? "pointer" : "grab";
        latest.current.onHover?.(id !== null ? latest.current.graph.files.find((f) => f.id === id)?.name ?? null : null);
      }
    };
    const onDown = (ev: PointerEvent) => (down = { x: ev.clientX, y: ev.clientY });
    const onUp = (ev: PointerEvent) => {
      if (!down || Math.hypot(ev.clientX - down.x, ev.clientY - down.y) > 5) return;
      latest.current.onSelect(pick(ev));
    };
    renderer.domElement.addEventListener("pointermove", onMove);
    renderer.domElement.addEventListener("pointerdown", onDown);
    renderer.domElement.addEventListener("pointerup", onUp);

    // ---------- animation loop ----------
    const clock = new THREE.Clock();
    const tmp = new THREE.Vector3();
    const loop = () => {
      c.raf = requestAnimationFrame(loop);
      const dt = Math.min(clock.getDelta(), 0.05);
      const t = clock.elapsedTime;
      const k = reduce ? 1 : 1 - Math.pow(0.0015, dt);      // smooth, frame-rate independent
      const { selected, focusFolder } = latest.current;

      // camera intro and focus
      if (c.focusTarget) {
        c.controls.target.lerp(c.focusTarget, k * 0.6);
        if (c.controls.target.distanceTo(c.focusTarget) < 0.01) c.focusTarget = null;
      }
      if (c.intro) {
        tmp.copy(camera.position).sub(c.controls.target).setLength(19).add(c.controls.target);
        camera.position.lerp(tmp, k * 0.35);
        if (camera.position.distanceTo(tmp) < 0.05) c.intro = false;
      }
      c.controls.autoRotate = latest.current.autoRotate && !reduce && c.hovered === null;

      for (const [id, n] of c.nodes) {
        n.mesh.position.lerp(n.target, k);
        const hover = id === c.hovered || id === selected;
        let want = n.dying ? 0 : n.targetScale * (hover ? 1.45 : 1);
        if (n.misplaced && !reduce && !n.dying) want *= 1 + 0.18 * Math.sin(t * 4 + id);
        n.scale += (want - n.scale) * k;
        n.mesh.scale.setScalar(Math.max(n.scale, 0.0001) * NODE_R);
        const dim = focusFolder !== null && n.folderId !== focusFolder;
        n.mesh.material.opacity += ((dim ? 0.15 : 1) - n.mesh.material.opacity) * k;
        n.label.visible = hover && !n.dying;
        if (n.pin) n.pin.rotation.z += dt * 1.5;
        if (n.dying && n.scale < 0.02) {
          scene.remove(n.mesh);
          n.mesh.material.dispose();
          c.nodes.delete(id);
        }
      }
      for (const [fid, f] of c.folders) {
        f.group.position.lerp(f.target, k);
        const breathe = reduce ? 1 : 1 + 0.03 * Math.sin(t * 1.2 + f.phase);
        f.shell.scale.setScalar(f.radius * breathe);
        f.core.scale.setScalar(f.radius * 0.55 * breathe);
        const dim = focusFolder !== null && fid !== focusFolder;
        f.shell.material.opacity += ((dim ? 0.015 : 0.075) - f.shell.material.opacity) * k;
        f.core.material.opacity += ((dim ? 0.01 : 0.05) - f.core.material.opacity) * k;
        (f.label.element as HTMLElement).style.opacity = dim ? "0.25" : "1";
      }

      // edges follow the animated spheres
      const pos = c.edges.geometry.getAttribute("position") as THREE.BufferAttribute | undefined;
      if (pos && pos.count === c.edgePairs.length * 2) {
        c.edgePairs.forEach(([a, b], i) => {
          const na = c.nodes.get(a), nb = c.nodes.get(b);
          if (!na || !nb) return;
          pos.setXYZ(i * 2, na.mesh.position.x, na.mesh.position.y, na.mesh.position.z);
          pos.setXYZ(i * 2 + 1, nb.mesh.position.x, nb.mesh.position.y, nb.mesh.position.z);
        });
        pos.needsUpdate = true;
      }

      const sel = selected !== null ? c.nodes.get(selected) : undefined;
      c.halo.visible = Boolean(sel && !sel.dying);
      if (sel) {
        c.halo.position.copy(sel.mesh.position);
        c.halo.scale.setScalar(NODE_R * 1.45 * (1 + (reduce ? 0 : 0.08 * Math.sin(t * 3))));
        c.halo.quaternion.copy(camera.quaternion);
        c.halo.material.color.copy(sel.mesh.material.color);
      }
      c.stars.rotation.y += dt * 0.004;

      c.controls.update();
      renderer.render(scene, camera);
      labels.render(scene, camera);
    };
    loop();

    return () => {
      cancelAnimationFrame(c.raf);
      ro.disconnect();
      renderer.domElement.removeEventListener("pointermove", onMove);
      renderer.domElement.removeEventListener("pointerdown", onDown);
      renderer.domElement.removeEventListener("pointerup", onUp);
      controls.dispose();
      scene.traverse((o) => {
        const m = o as THREE.Mesh;
        if (m.geometry && m.geometry !== sphereGeo) m.geometry.dispose();
        const mat = m.material as THREE.Material | THREE.Material[] | undefined;
        if (Array.isArray(mat)) mat.forEach((x) => x.dispose());
        else mat?.dispose();
      });
      renderer.dispose();
      el.removeChild(renderer.domElement);
      el.removeChild(labels.domElement);
      ctx.current = null;
    };
  }, []);

  // ---------- theme ----------
  useEffect(() => {
    const c = ctx.current;
    if (!c) return;
    const night = props.theme === "night";
    (c.scene.fog as THREE.Fog).color.set(night ? 0x0e1621 : 0xeef1f4);
    c.stars.visible = night;
    c.stars.material.color.set(0xc9d6ff);
    c.edges.material.color.set(night ? 0x9fb2c8 : 0x5b6b7c);
    c.hemi.intensity = night ? 1.2 : 1.6;
  }, [props.theme]);

  // ---------- sync data -> scene ----------
  useEffect(() => {
    const c = ctx.current;
    if (!c) return;
    const { graph, colors, fallback, theme } = props;
    const night = theme === "night";
    const ready = graph.files.filter((f) => f.status === "ready");
    const seen = new Set<number>();

    for (const f of ready) {
      seen.add(f.id);
      const folderId = f.target_folder_id ?? f.folder_id;
      const color = new THREE.Color(colors.get(folderId ?? -1) ?? fallback);
      const target = new THREE.Vector3(f.x * SCALE, f.y * SCALE, (f.z ?? 0) * SCALE);
      let n = c.nodes.get(f.id);
      if (!n) {
        const mat = new THREE.MeshStandardMaterial({ roughness: 0.35, metalness: 0.15, transparent: true });
        const mesh = new THREE.Mesh(sphereGeo, mat);
        mesh.userData.id = f.id;
        mesh.position.set(0, 0, 0);       // new documents fly out from the centre
        const label = makeLabel("map3d-file", f.name);
        label.position.set(0, 1.9, 0);
        mesh.add(label);
        c.scene.add(mesh);
        n = { mesh, target, scale: 0, targetScale: 1, folderId, misplaced: f.misplaced, label };
        c.nodes.set(f.id, n);
      }
      n.dying = false;
      n.target.copy(target);
      n.folderId = folderId;
      n.misplaced = f.misplaced;
      (n.label.element as HTMLElement).textContent = f.name;
      n.mesh.material.color.copy(color);
      n.mesh.material.emissive.copy(color).multiplyScalar(night ? 0.45 : 0.12);
      n.mesh.material.wireframe = f.misplaced;
      if (f.pinned && !n.pin) {
        n.pin = new THREE.Mesh(new THREE.TorusGeometry(1.6, 0.12, 8, 32),
          new THREE.MeshBasicMaterial({ color: night ? 0xffffff : 0x1b2a3a }));
        n.mesh.add(n.pin);
      } else if (!f.pinned && n.pin) {
        n.mesh.remove(n.pin);
        n.pin = undefined;
      }
    }
    for (const [id, n] of c.nodes) if (!seen.has(id)) n.dying = true;

    // folders
    const live = new Set<number>();
    for (const fo of graph.folders) {
      const members = ready.filter((f) => (f.target_folder_id ?? f.folder_id) === fo.id);
      if (!members.length) continue;
      live.add(fo.id);
      const center = new THREE.Vector3(
        members.reduce((s, m) => s + m.x, 0) / members.length * SCALE,
        members.reduce((s, m) => s + m.y, 0) / members.length * SCALE,
        members.reduce((s, m) => s + (m.z ?? 0), 0) / members.length * SCALE,
      );
      const radius = Math.max(0.9, ...members.map((m) =>
        center.distanceTo(new THREE.Vector3(m.x * SCALE, m.y * SCALE, (m.z ?? 0) * SCALE)) + 0.7));
      const color = new THREE.Color(colors.get(fo.id) ?? fallback);
      let g = c.folders.get(fo.id);
      if (!g) {
        const group = new THREE.Group();
        group.position.copy(center);
        const shell = new THREE.Mesh(sphereGeo, new THREE.MeshBasicMaterial({
          transparent: true, opacity: 0, depthWrite: false, side: THREE.BackSide }));
        const core = new THREE.Mesh(sphereGeo, new THREE.MeshBasicMaterial({
          transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending }));
        const label = makeLabel("map3d-folder", fo.name);
        group.add(shell, core, label);
        c.scene.add(group);
        g = { group, shell, core, label, target: center, radius, phase: Math.random() * 6 };
        c.folders.set(fo.id, g);
      }
      g.target.copy(center);
      g.radius = radius;
      g.shell.material.color.copy(color);
      g.core.material.color.copy(color);
      g.core.material.blending = night ? THREE.AdditiveBlending : THREE.NormalBlending;
      g.label.position.set(0, radius + 0.45, 0);
      const el = g.label.element as HTMLElement;
      el.textContent = `${fo.name}  ${members.length}`;
      el.style.color = colors.get(fo.id) ?? fallback;
    }
    for (const [id, g] of c.folders) {
      if (live.has(id)) continue;
      c.scene.remove(g.group);
      g.shell.material.dispose();
      g.core.material.dispose();
      g.label.element.remove();
      c.folders.delete(id);
    }

    // edges
    c.edgePairs = graph.edges.filter((e) => seen.has(e.source) && seen.has(e.target)).map((e) => [e.source, e.target]);
    c.edges.geometry.dispose();
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(new Float32Array(c.edgePairs.length * 6), 3));
    c.edges.geometry = geo;
  }, [props.graph, props.colors, props.fallback, props.theme]);

  // ---------- fly to the selected document ----------
  useEffect(() => {
    const c = ctx.current;
    if (!c || props.selected === null) return;
    const n = c.nodes.get(props.selected);
    if (n) c.focusTarget = n.target.clone();
  }, [props.selected]);

  // ---------- reset view ----------
  useEffect(() => {
    const c = ctx.current;
    if (!c || props.resetKey === 0) return;
    c.focusTarget = new THREE.Vector3(0, 0, 0);
    c.camera.position.set(0, 4, 26);
    c.intro = true;
  }, [props.resetKey]);

  return <div ref={host} className="map3d" aria-label="3D semantic map of your documents. Drag to rotate, scroll to zoom." role="img" />;
}
