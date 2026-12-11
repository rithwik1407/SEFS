// Entropy made visible: particles coloured by folder. At entropy 0 every colour
// sits in its own tight cluster; as entropy rises they drift into a mixed cloud.
// The value animates whenever the workspace changes, so organizing files is
// something you can watch happen.

import { useEffect, useRef } from "react";
import * as THREE from "three";
import type { Theme } from "../theme";
import { prefersReducedMotion } from "../util";

type Props = { entropy: number; colors: string[]; theme: Theme };

const N = 1600;

function dotTexture(): THREE.Texture {
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d")!;
  const grd = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  grd.addColorStop(0, "rgba(255,255,255,1)");
  grd.addColorStop(0.4, "rgba(255,255,255,0.85)");
  grd.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = grd;
  g.fillRect(0, 0, 64, 64);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

function fibonacci(i: number, n: number, r: number): THREE.Vector3 {
  if (n === 1) return new THREE.Vector3();
  const y = 1 - (i / (n - 1)) * 2;
  const rad = Math.sqrt(1 - y * y);
  const th = Math.PI * (3 - Math.sqrt(5)) * i;
  return new THREE.Vector3(Math.cos(th) * rad * r, y * r, Math.sin(th) * rad * r);
}

export default function EntropyOrb({ entropy, colors, theme }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const state = useRef({ target: entropy, shown: 1, colors, theme, rebuild: () => {}, pointer: new THREE.Vector2() });
  state.current.target = entropy;

  useEffect(() => {
    const el = host.current!;
    const reduce = prefersReducedMotion();
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100);
    camera.position.set(0, 0, 9);

    const ordered = new Float32Array(N * 3);
    const chaos = new Float32Array(N * 3);
    const phase = new Float32Array(N);
    const pos = new Float32Array(N * 3);
    const col = new Float32Array(N * 3);
    const geo = new THREE.BufferGeometry();
    geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
    geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
    const tex = dotTexture();
    const mat = new THREE.PointsMaterial({ size: 0.13, map: tex, vertexColors: true, transparent: true, depthWrite: false });
    const points = new THREE.Points(geo, mat);
    const group = new THREE.Group();
    group.add(points);
    scene.add(group);

    const rebuild = () => {
      const palette = state.current.colors.length ? state.current.colors : ["#7FA2FF"];
      const k = palette.length;
      const centres = palette.map((_, i) => fibonacci(i, k, k > 1 ? 2.3 : 0));
      const c = new THREE.Color();
      for (let i = 0; i < N; i++) {
        const g = i % k;
        const r = 0.55 * Math.cbrt(Math.random());
        const v = new THREE.Vector3().randomDirection().multiplyScalar(r).add(centres[g]);
        ordered.set([v.x, v.y, v.z], i * 3);
        const w = new THREE.Vector3().randomDirection().multiplyScalar(3.3 * Math.cbrt(Math.random()));
        chaos.set([w.x, w.y, w.z], i * 3);
        phase[i] = Math.random() * Math.PI * 2;
        c.set(palette[g]);
        col.set([c.r, c.g, c.b], i * 3);
      }
      geo.getAttribute("color").needsUpdate = true;
    };
    state.current.rebuild = rebuild;
    rebuild();

    const resize = () => {
      const w = el.clientWidth, h = el.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    };
    const ro = new ResizeObserver(resize);
    ro.observe(el);
    resize();

    const onMove = (e: PointerEvent) => {
      const r = el.getBoundingClientRect();
      state.current.pointer.set(((e.clientX - r.left) / r.width) * 2 - 1, ((e.clientY - r.top) / r.height) * 2 - 1);
    };
    const onLeave = () => state.current.pointer.set(0, 0);
    el.addEventListener("pointermove", onMove);
    el.addEventListener("pointerleave", onLeave);

    const clock = new THREE.Clock();
    let raf = 0;
    const loop = () => {
      raf = requestAnimationFrame(loop);
      const dt = Math.min(clock.getDelta(), 0.05);
      const t = clock.elapsedTime;
      const s = state.current;
      s.shown += (s.target - s.shown) * (reduce ? 1 : 1 - Math.pow(0.2, dt));
      const e = Math.min(1, Math.max(0, s.shown));
      const jitter = reduce ? 0 : 0.25 + 0.6 * e;
      for (let i = 0; i < N; i++) {
        const j = i * 3, p = phase[i];
        pos[j] = ordered[j] + (chaos[j] - ordered[j]) * e + Math.sin(t * 0.9 + p) * 0.06 * jitter;
        pos[j + 1] = ordered[j + 1] + (chaos[j + 1] - ordered[j + 1]) * e + Math.cos(t * 1.1 + p) * 0.06 * jitter;
        pos[j + 2] = ordered[j + 2] + (chaos[j + 2] - ordered[j + 2]) * e + Math.sin(t * 0.7 + p * 2) * 0.06 * jitter;
      }
      geo.getAttribute("position").needsUpdate = true;
      if (!reduce) {
        group.rotation.y += dt * 0.12;
        group.rotation.x += (s.pointer.y * 0.35 - group.rotation.x) * 0.05;
        group.rotation.z += (-s.pointer.x * 0.2 - group.rotation.z) * 0.05;
      }
      mat.blending = s.theme === "night" ? THREE.AdditiveBlending : THREE.NormalBlending;
      mat.opacity = s.theme === "night" ? 0.9 : 0.85;
      renderer.render(scene, camera);
    };
    loop();

    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      el.removeEventListener("pointermove", onMove);
      el.removeEventListener("pointerleave", onLeave);
      geo.dispose();
      mat.dispose();
      tex.dispose();
      renderer.dispose();
      el.removeChild(renderer.domElement);
    };
  }, []);

  const key = colors.join(",");
  useEffect(() => {
    state.current.colors = colors;
    state.current.rebuild();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  useEffect(() => {
    state.current.theme = theme;
  }, [theme]);

  return <div ref={host} className="orb" role="img"
    aria-label={`Entropy ${entropy.toFixed(2)}: coloured particles cluster when files are in order and scatter when they are not`} />;
}
