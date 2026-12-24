import { useEffect, useRef } from "react";

/** The field behind every chapter title: a few thousand points making a floor, loose columns and
 *  an open doorway with light in it. It drifts, leans with the pointer, pulls you through the door
 *  as you scroll, takes a new palette for each chapter and streaks for a moment when you change.
 *  Decoration only; with reduced motion it draws one still frame. */

export type ChapterTone = "welcome" | "all" | "hired" | "calendar" | "opps" | "mine" | "insights" | "compare" | "evidence";

type RGB = [number, number, number];
/** sky (top), haze (behind the door), then three point colours: floor, columns, light */
const TONES: Record<ChapterTone, [RGB, RGB, RGB, RGB, RGB]> = {
  welcome: [[22, 20, 42], [150, 92, 140], [46, 140, 92], [70, 168, 150], [255, 196, 214]],
  all: [[8, 24, 30], [34, 112, 118], [44, 150, 120], [80, 130, 190], [204, 246, 226]],
  hired: [[28, 18, 8], [138, 94, 34], [172, 128, 44], [92, 150, 96], [255, 228, 164]],
  calendar: [[20, 12, 40], [96, 66, 156], [104, 84, 190], [170, 92, 160], [222, 206, 255]],
  opps: [[8, 16, 36], [40, 90, 160], [50, 116, 196], [60, 160, 170], [196, 224, 255]],
  mine: [[34, 10, 22], [142, 56, 94], [176, 68, 108], [196, 128, 76], [255, 206, 214]],
  insights: [[10, 14, 34], [66, 74, 150], [80, 96, 196], [64, 148, 168], [210, 216, 255]],
  compare: [[16, 20, 24], [84, 104, 120], [106, 136, 156], [140, 120, 160], [226, 238, 244]],
  evidence: [[10, 18, 14], [44, 104, 76], [56, 136, 96], [110, 130, 100], [214, 244, 220]],
};

interface Pt {
  x: number;
  y: number;
  z: number;
  k: 0 | 1 | 2; // which of the three point colours
  s: number;
  ph: number;
}

function world(n: number): Pt[] {
  // A fixed seed, so the scene is the same on every visit.
  let seed = 7;
  const r = () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646;
  const g = () => (r() + r() + r() - 1.5) / 1.5;
  const pts: Pt[] = [];
  const add = (x: number, y: number, z: number, k: Pt["k"], s: number) => pts.push({ x, y, z, k, s, ph: r() * 6.283 });
  for (let i = 0; i < n * 0.34; i++) add(g() * 17, 3.1 + g() * 0.35, 3 + r() * 17, 0, 0.6 + r());
  const posts = [-12, -8.6, -5.4, 5.6, 8.8, 12.4];
  for (let i = 0; i < n * 0.28; i++) {
    const c = posts[i % posts.length];
    const y = 3 - r() * 9;
    add(c + g() * (0.45 + Math.max(0, -y - 3) * 0.3), y, 9 + ((i % posts.length) % 3) * 2.4 + g() * 0.6, 1, 0.6 + r() * 1.1);
  }
  // the doorway: two jambs, a lintel and the light that spills from it
  for (let i = 0; i < n * 0.16; i++) {
    const t = r();
    const side = i % 3;
    const x = side === 0 ? -2.1 : side === 1 ? 2.1 : -2.1 + t * 4.2;
    const y = side === 2 ? -3.4 : 3 - t * 6.4;
    add(x + g() * 0.18, y + g() * 0.18, 10 + g() * 0.3, 2, 0.7 + r() * 1.2);
  }
  for (let i = 0; i < n * 0.08; i++) add(g() * 2, -0.2 + g() * 3, 11 + r() * 1.5, 2, 0.5 + r());
  while (pts.length < n) add(g() * 20, g() * 9 - 1, 4 + r() * 16, r() < 0.5 ? 1 : 2, 0.4 + r() * 0.7);
  return pts;
}

const mix = (a: number, b: number, t: number) => a + (b - a) * t;

export function Backdrop({ tone, theme }: { tone: ChapterTone; theme: "dark" | "light" }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const live = useRef({ tone, theme, warp: 0, draw: () => {} });

  useEffect(() => {
    const changed = live.current.tone !== tone;
    live.current.tone = tone;
    live.current.theme = theme;
    if (changed) live.current.warp = 1;
    live.current.draw();
  }, [tone, theme]);

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)");
    const pts = world(window.innerWidth < 760 ? 1900 : 4200);
    const colour = TONES[live.current.tone].map((c) => [...c] as RGB);
    let w = 0, h = 0, raf = 0, last = 0, px = 0, py = 0, tx = 0, ty = 0;

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
      w = window.innerWidth;
      h = window.innerHeight;
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      paint(performance.now(), true);
    };

    const paint = (now: number, force = false) => {
      const dt = Math.min(0.05, (now - last) / 1000 || 0.016);
      last = now;
      const st = live.current;
      const light = st.theme === "light";
      const goal = TONES[st.tone];
      const k = force && still.matches ? 1 : Math.min(1, dt * 3.2);
      for (let i = 0; i < colour.length; i++) for (let j = 0; j < 3; j++) colour[i][j] = mix(colour[i][j], goal[i][j], k);
      st.warp = still.matches ? 0 : Math.max(0, st.warp - dt * 1.35);
      px = mix(px, tx, 0.04);
      py = mix(py, ty, 0.04);
      const scroll = still.matches ? 0 : Math.min(1.2, window.scrollY / Math.max(1, h));
      const t = still.matches ? 0 : now / 1000;
      const rgb = (c: RGB, a = 1) => {
        const d = light ? 0.62 : 1; // on paper the points are darker than their glow
        return `rgba(${(c[0] * d) | 0},${(c[1] * d) | 0},${(c[2] * d) | 0},${a})`;
      };

      const sky = ctx.createLinearGradient(0, 0, 0, h);
      if (light) {
        sky.addColorStop(0, "#f4f4f2");
        sky.addColorStop(1, "#e8e8e4");
      } else {
        sky.addColorStop(0, `rgb(${colour[0].map((v) => v | 0).join(",")})`);
        sky.addColorStop(1, "#090909");
      }
      ctx.fillStyle = sky;
      ctx.fillRect(0, 0, w, h);
      const haze = ctx.createRadialGradient(w / 2, h * 0.46, 0, w / 2, h * 0.46, Math.max(w, h) * 0.55);
      haze.addColorStop(0, `rgba(${colour[1].map((v) => v | 0).join(",")},${light ? 0.28 : 0.75})`);
      haze.addColorStop(1, `rgba(${colour[1].map((v) => v | 0).join(",")},0)`);
      ctx.fillStyle = haze;
      ctx.fillRect(0, 0, w, h);

      const f = Math.max(w * 0.52, h * 0.85);
      const camZ = scroll * 5.5; // scrolling walks towards the door
      const sway = Math.sin(t * 0.13) * 0.09 + px * 0.12;
      const cos = Math.cos(sway), sin = Math.sin(sway);
      const fill = [rgb(colour[2]), rgb(colour[3]), rgb(colour[4])];
      const warp = st.warp * st.warp;
      for (const p of pts) {
        const wob = Math.sin(t * 0.7 + p.ph) * 0.09;
        const dz = p.z - 10;
        const x = p.x * cos - dz * sin + wob;
        const z = p.x * sin + dz * cos + 10 - camZ;
        if (z < 0.8) continue;
        const sx = w / 2 + (x * f) / z;
        const sy = h * 0.5 + ((p.y + Math.cos(t * 0.5 + p.ph) * 0.07 + py * 0.35) * f) / z;
        if (sx < -20 || sx > w + 20 || sy < -20 || sy > h + 20) continue;
        const size = Math.max(0.6, (p.s * f) / z / 46);
        ctx.globalAlpha = Math.min(0.95, Math.max(0.12, 1.25 - z / 19)) * (light ? 0.8 : 1);
        if (warp > 0.02) {
          const reach = warp * 0.22;
          ctx.strokeStyle = fill[p.k];
          ctx.lineWidth = size;
          ctx.beginPath();
          ctx.moveTo(sx, sy);
          ctx.lineTo(sx + (sx - w / 2) * reach, sy + (sy - h / 2) * reach);
          ctx.stroke();
        }
        ctx.fillStyle = fill[p.k];
        ctx.fillRect(sx - size / 2, sy - size / 2, size, size);
      }
      ctx.globalAlpha = 1;
    };

    const loop = (now: number) => {
      raf = requestAnimationFrame(loop);
      // Once the page below covers the field there is nothing to draw.
      if (document.hidden || window.scrollY > window.innerHeight * 1.1) return;
      if (now - last < 30) return;
      paint(now);
    };
    const start = () => {
      cancelAnimationFrame(raf);
      if (still.matches) paint(performance.now(), true);
      else raf = requestAnimationFrame(loop);
    };
    const move = (e: PointerEvent) => {
      tx = e.clientX / w - 0.5;
      ty = e.clientY / h - 0.5;
    };
    live.current.draw = () => still.matches && paint(performance.now(), true);
    resize();
    start();
    window.addEventListener("resize", resize);
    window.addEventListener("pointermove", move, { passive: true });
    still.addEventListener("change", start);
    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener("resize", resize);
      window.removeEventListener("pointermove", move);
      still.removeEventListener("change", start);
    };
  }, []);

  return <canvas ref={ref} className="backdrop" aria-hidden />;
}
