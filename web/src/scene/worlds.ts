/** The places behind each chapter, made of points: where every point sits, its colour and size, and
 *  the light and camera of the place. Decoration only; nothing here stands for data. Every world is
 *  generated from a fixed seed, so it looks the same on every visit. */

export type Tone = "welcome" | "profile" | "how" | "tinyfish" | "all" | "hired" | "calendar" | "opps" | "mine" | "insights" | "compare" | "evidence";

type V3 = [number, number, number];

export interface Place {
  /** Colours of the air: overhead, at the horizon, the light, and the ground (all 0 to 1). */
  sky: V3;
  haze: V3;
  glow: V3;
  earth: V3;
  /** Where the light comes from, as a direction, and how the air is drawn (see SKY in engine.ts). */
  sun: V3;
  air: 0 | 1 | 2 | 3;
  /** Behind text the place settles into these, one for each theme. */
  deep: string;
  pale: string;
  eye: V3;
  look: V3;
  /** Half the width that must stay in view on a narrow window, in world units. */
  span: number;
}

const hex = (s: string): V3 => [1, 3, 5].map((i) => parseInt(s.slice(i, i + 2), 16) / 255) as V3;
const place = (sky: string, haze: string, glow: string, earth: string, sun: V3, air: Place["air"], deep: string, pale: string, eye: V3, look: V3, span: number): Place => ({ sky: hex(sky), haze: hex(haze), glow: hex(glow), earth: hex(earth), sun, air, deep, pale, eye, look, span });

export const PLACES: Record<Tone, Place> = {
  //               overhead   horizon    light      ground     light from          behind text           camera
  welcome: place("#2b2a52", "#8d83a8", "#ffc4e0", "#0c2a26", [0.12, 0.2, -1], 0, "#1c1530", "#eee6f0", [9, 7.7, 15.2], [0.25, 3.05, 0], 4.7),
  profile: place("#1a1f4a", "#6d5a98", "#ffd9a8", "#1d1836", [0, 0.06, -1], 3, "#1d1734", "#ece8f3", [1.6, 2.6, 11], [0.5, 2.1, -6], 3.6),
  how: place("#0c2f3f", "#4f8f8c", "#e2f5c4", "#0b2a2a", [-0.35, 0.4, -1], 0, "#0d262b", "#e4efec", [-5.4, 4.6, 12], [0.6, 2.2, 0], 4.4),
  tinyfish: place("#04234e", "#1b76a0", "#b6f4ff", "#03203c", [0.2, 0.75, -0.8], 1, "#08243c", "#e2edf4", [0, 2.4, 12.5], [0, 2.7, 0], 4.6),
  all: place("#0a2745", "#2f7f86", "#d6ffe6", "#0a2f2a", [0.45, 0.12, -1], 0, "#0b272d", "#e3eeed", [3.2, 4.4, 11.6], [0.2, 2, -2], 4.6),
  hired: place("#4a2a26", "#c98a5c", "#ffe3a6", "#38241c", [-0.75, 0.18, -1], 0, "#2f1d18", "#f4ebe2", [5.2, 5, 11.6], [0, 1.9, 0], 4.4),
  calendar: place("#160f3e", "#6a4aa8", "#e6c2ff", "#140f33", [0.1, 0.5, -1], 1, "#1f1638", "#ece7f5", [-4.8, 3.4, 12], [0.4, 2.7, 0], 4.4),
  opps: place("#103a78", "#5d9ac4", "#fff0c0", "#143a2c", [0.02, 0.1, -1], 0, "#10263a", "#e5edf3", [0.6, 3.4, 13.5], [0.3, 2.4, -4], 4.6),
  mine: place("#3a1233", "#b0587c", "#ffd3b4", "#30122a", [-0.4, 0.25, -1], 1, "#30152a", "#f3e6ec", [-3.6, 4, 12.4], [0, 2.6, 0], 4.4),
  insights: place("#0d0b3c", "#3d35a6", "#cfd0ff", "#0b0a2c", [0.05, 0.42, -1], 2, "#17173a", "#e8e8f5", [0, 6.8, 11.5], [0, 1.6, -1], 4.8),
  compare: place("#1b2a3a", "#7d93a6", "#f0f4ff", "#1a2530", [0.7, 0.2, -1], 3, "#1b2630", "#e8ecef", [4.4, 3.6, 13], [0, 2.4, 0], 4.6),
  evidence: place("#062a26", "#3b8a62", "#d9ffc0", "#0b2a1c", [-0.2, 0.3, -1], 3, "#0e2822", "#e4eee7", [-4.2, 4.6, 12.6], [0, 2.4, 0], 4.4),
};

/** What moves: 0 drifts, 1 the door on its hinge, 2 a fish in its shoal, 3 a person breathing,
 *  4 a line on a screen, 5 something that turns about the upright axis. */
type Kind = 0 | 1 | 2 | 3 | 4 | 5;

/** While building: x y z, r g b, size, kind. */
const STRIDE = 8;
/** As sent to the graphics card, in bytes: x y z in thousandths and the size in hundred-thousandths
 *  (four 16-bit numbers), then r g b and the kind (four bytes). */
export const PACKED = 12;

export function build(tone: Tone, budget: number): ArrayBuffer {
  let seed = 7 + tone.length * 131 + tone.charCodeAt(0);
  const r = () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646;
  const g = () => (r() + r() + r() + r() - 2) / 1.15; // roughly normal, never far out
  const out = new Float32Array(budget * STRIDE);
  let n = 0;
  const lamp = PLACES[tone].sun;
  const len = Math.hypot(...lamp);
  const L: V3 = [lamp[0] / len, lamp[1] / len + 0.45, 0.55]; // the light, plus a little from the viewer's side

  /** One point. `lit` is 0 in shade and 1 in full light; colours vary a little, as pigment does. */
  const put = (x: number, y: number, z: number, c: V3, lit: number, size: number, k: Kind = 0) => {
    if (n >= budget) return;
    const o = n++ * STRIDE;
    const v = (0.34 + lit * 0.82) * (0.78 + r() * 0.44);
    out[o] = x; out[o + 1] = y; out[o + 2] = z;
    for (let i = 0; i < 3; i++) out[o + 3 + i] = Math.min(1, Math.max(0, c[i] * v + (r() - 0.5) * 0.09));
    out[o + 6] = size * (0.6 + r() * 0.9);
    out[o + 7] = k;
  };
  const shade = (nx: number, ny: number, nz: number) => Math.max(0, nx * L[0] + ny * L[1] + nz * L[2]);
  const pick = (cs: V3[]) => cs[(r() * cs.length) | 0];
  const count = (share: number) => Math.round(budget * share);

  /** The skin of a box, turned about its centre by `turn`. */
  const box = (share: number, [cx, cy, cz]: V3, [sx, sy, sz]: V3, c: V3 | V3[], o: { turn?: number; rough?: number; size?: number; k?: Kind; glow?: number } = {}) => {
    const { turn = 0, rough = 0.02, size = 0.03, k = 0, glow } = o;
    const cs = Array.isArray(c[0]) ? (c as V3[]) : [c as V3];
    const area = [sy * sz, sx * sz, sx * sy];
    const all = area[0] + area[1] + area[2];
    const cos = Math.cos(turn), sin = Math.sin(turn);
    for (let i = count(share); i > 0; i--) {
      let a = r() * all, f = 0;
      while (f < 2 && a > area[f]) a -= area[f++];
      const s = r() < 0.5 ? -1 : 1;
      const p: V3 = [(r() - 0.5) * sx, (r() - 0.5) * sy, (r() - 0.5) * sz];
      const m: V3 = [0, 0, 0];
      p[f] = (s * [sx, sy, sz][f]) / 2;
      m[f] = s;
      const x = p[0] * cos + p[2] * sin, z = -p[0] * sin + p[2] * cos;
      put(cx + x + g() * rough, cy + p[1] + g() * rough, cz + z + g() * rough, pick(cs), glow ?? shade(m[0] * cos + m[2] * sin, m[1], -m[0] * sin + m[2] * cos), size, k);
    }
  };
  /** A limb, trunk or post: a tapering tube between two places. */
  const tube = (share: number, a: V3, b: V3, r0: number, r1: number, c: V3 | V3[], o: { rough?: number; size?: number; k?: Kind; glow?: number } = {}) => {
    const { rough = 0.015, size = 0.03, k = 0, glow } = o;
    const cs = Array.isArray(c[0]) ? (c as V3[]) : [c as V3];
    const d: V3 = [b[0] - a[0], b[1] - a[1], b[2] - a[2]];
    const l = Math.hypot(...d) || 1;
    const u: V3 = Math.abs(d[1]) / l > 0.9 ? [1, 0, 0] : [0, 1, 0];
    let e: V3 = [d[1] * u[2] - d[2] * u[1], d[2] * u[0] - d[0] * u[2], d[0] * u[1] - d[1] * u[0]];
    const el = Math.hypot(...e) || 1;
    e = [e[0] / el, e[1] / el, e[2] / el];
    const f: V3 = [(d[1] * e[2] - d[2] * e[1]) / l, (d[2] * e[0] - d[0] * e[2]) / l, (d[0] * e[1] - d[1] * e[0]) / l];
    for (let i = count(share); i > 0; i--) {
      const t = r(), q = r() * 6.2832, w = r0 + (r1 - r0) * t;
      const m: V3 = [0, 1, 2].map((j) => e[j] * Math.cos(q) + f[j] * Math.sin(q)) as V3;
      put(a[0] + d[0] * t + m[0] * w + g() * rough, a[1] + d[1] * t + m[1] * w + g() * rough, a[2] + d[2] * t + m[2] * w + g() * rough, pick(cs), glow ?? shade(...m), size, k);
    }
  };
  /** A round thing; `fill` above 0 scatters points through it, as leaves in a crown. */
  const ball = (share: number, [cx, cy, cz]: V3, [rx, ry, rz]: V3, c: V3 | V3[], o: { fill?: number; size?: number; k?: Kind; glow?: number } = {}) => {
    const { fill = 0, size = 0.03, k = 0, glow } = o;
    const cs = Array.isArray(c[0]) ? (c as V3[]) : [c as V3];
    for (let i = count(share); i > 0; i--) {
      const h = r() * 2 - 1, q = r() * 6.2832, s = Math.sqrt(1 - h * h);
      const m: V3 = [s * Math.cos(q), h, s * Math.sin(q)];
      const w = fill ? 1 + g() * fill : 1;
      put(cx + m[0] * rx * w, cy + m[1] * ry * w, cz + m[2] * rz * w, pick(cs), glow ?? shade(...m), size, k);
    }
  };
  /** Rolling ground, denser near the middle, coloured by a rule. */
  const ground = (share: number, reach: number, height: (x: number, z: number) => number, colour: (x: number, z: number) => [V3, number], size = 0.045) => {
    for (let i = count(share); i > 0; i--) {
      const q = r() * 6.2832, d = reach * Math.pow(r(), 0.62);
      const x = Math.cos(q) * d, z = Math.sin(q) * d * 0.85 - 1;
      const [c, lit] = colour(x, z);
      put(x, height(x, z) + Math.abs(g()) * 0.09, z, c, lit, size);
    }
  };
  const tree = (share: number, x: number, z: number, h: number, wide: number, bark: V3[], leaf: V3[]) => {
    // the trunk in three lengths, spreading at the root and leaning a little as it climbs
    let px = x, w = 0.34 * wide;
    [0, 0.12, 0.42, 0.8].reduce((a, b) => { const nx = px + g() * 0.28, nw = w * (a ? 0.76 : 0.6); tube(share * 0.12, [px, h * a, z], [nx, h * b, z], w, nw, bark, { rough: 0.08, size: 0.04 }); px = nx; w = nw; return b; });
    for (let i = 0; i < 5; i++) ball(share * 0.128, [px + g() * 1.5 * wide, h * (0.72 + i * 0.075), z + g() * 1.3 * wide], [(1.25 - i * 0.1) * wide, 0.9 * wide, 1.1 * wide], leaf, { fill: 0.8, size: 0.046 });
  };
  /** A doorway: two posts and a lintel, with an optional leaf hung on its left post. */
  const frame = (share: number, x: number, z: number, w: number, h: number, c: V3 | V3[], glow?: number, turn = 0, y = 0) => {
    const t = 0.2 * Math.min(1, w / 2), cos = Math.cos(turn), sin = Math.sin(turn);
    const at = (dx: number, dy: number): V3 => [x + dx * cos, y + dy, z - dx * sin];
    const o = { turn, glow, rough: 0.025, size: 0.034 };
    box(share * 0.38, at(-w / 2 - t / 2, h / 2), [t, h, t * 1.4], c, o);
    box(share * 0.38, at(w / 2 + t / 2, h / 2), [t, h, t * 1.4], c, o);
    box(share * 0.24, at(0, h + t / 2), [w + t * 2, t, t * 1.4], c, o);
  };
  /** A student with a backpack, mid-step, walking towards +x. */
  const person = (share: number, x: number, z: number, s: number, turn: number, coat: V3[], cloth: V3[], skin: V3) => {
    const cos = Math.cos(turn), sin = Math.sin(turn);
    const at = (a: number, b: number, c: number): V3 => [x + (a * cos + c * sin) * s, b * s, z + (-a * sin + c * cos) * s];
    const k: Kind = 3;
    const o = { k, rough: 0.012, size: 0.026 };
    tube(share * 0.09, at(0.02, 0.92, 0.1), at(0.2, 0.5, 0.1), 0.1 * s, 0.075 * s, cloth, o); // front leg
    tube(share * 0.07, at(0.2, 0.5, 0.1), at(0.24, 0.05, 0.1), 0.075 * s, 0.05 * s, cloth, o);
    tube(share * 0.09, at(-0.02, 0.92, -0.1), at(-0.12, 0.5, -0.1), 0.1 * s, 0.075 * s, cloth, o); // back leg
    tube(share * 0.07, at(-0.12, 0.5, -0.1), at(-0.36, 0.12, -0.1), 0.075 * s, 0.05 * s, cloth, o);
    box(share * 0.03, at(0.3, 0.03, 0.1), [0.26 * s, 0.07 * s, 0.1 * s], [0.95, 0.95, 0.95], { ...o, turn });
    box(share * 0.03, at(-0.33, 0.06, -0.1), [0.22 * s, 0.07 * s, 0.1 * s], [0.95, 0.95, 0.95], { ...o, turn });
    tube(share * 0.22, at(0, 0.9, 0), at(0.05, 1.42, 0), 0.17 * s, 0.2 * s, coat, o); // body
    ball(share * 0.05, at(0.05, 1.42, 0), [0.19 * s, 0.09 * s, 0.22 * s], coat, { k, size: 0.026 });
    tube(share * 0.05, at(0.05, 1.4, 0.23), at(0.22, 1.14, 0.27), 0.055 * s, 0.05 * s, coat, o); // near arm, reaching
    tube(share * 0.05, at(0.22, 1.14, 0.27), at(0.48, 1.24, 0.22), 0.05 * s, 0.035 * s, [coat[0], skin], o);
    tube(share * 0.06, at(0.05, 1.4, -0.23), at(-0.1, 0.98, -0.26), 0.055 * s, 0.04 * s, coat, o);
    box(share * 0.13, at(-0.24, 1.2, 0), [0.2 * s, 0.46 * s, 0.32 * s], [[1, 0.72, 0.3], [0.95, 0.55, 0.25]], { ...o, turn });
    ball(share * 0.08, at(0.09, 1.68, 0), [0.115 * s, 0.135 * s, 0.105 * s], skin, { k, size: 0.024 });
    ball(share * 0.05, at(0.05, 1.74, 0), [0.13 * s, 0.11 * s, 0.12 * s], [0.13, 0.09, 0.12], { k, size: 0.026 });
  };
  /** A desk with a lit screen, a chair pushed back and a briefcase by its side. */
  const desk = (share: number, x: number, z: number, turn: number, wood: V3[], s = 1) => {
    const cos = Math.cos(turn), sin = Math.sin(turn);
    const at = (a: number, b: number, c: number): V3 => [x + (a * cos + c * sin) * s, b * s, z + (-a * sin + c * cos) * s];
    const B = (sh: number, p: V3, d: V3, c: V3 | V3[], o = {}) => box(share * sh, p, [d[0] * s, d[1] * s, d[2] * s], c, { turn, rough: 0.012, size: 0.027, ...o });
    B(0.2, at(0, 1.42, 0), [2.7, 0.1, 1.25], wood);
    for (const [a, c] of [[-1.2, -0.5], [1.2, -0.5], [-1.2, 0.5], [1.2, 0.5]]) tube(share * 0.025, at(a, 0, c), at(a, 1.4, c), 0.05 * s, 0.05 * s, wood);
    B(0.05, at(0.95, 1.05, 0), [0.6, 0.62, 1], wood);
    // the screen: a dark sheet and lines of light, some of them ticked
    B(0.09, at(-0.2, 2.25, -0.22), [1.62, 1.02, 0.07], [0.16, 0.2, 0.32]);
    B(0.02, at(-0.2, 1.6, -0.25), [0.16, 0.32, 0.08], [0.6, 0.62, 0.7]);
    for (let i = 0; i < 6; i++) {
      const w = [1.0, 0.72, 0.92, 0.6, 0.84, 0.5][i], y = 2.62 - i * 0.145;
      B(0.022, at(-0.6 + w / 2, y, -0.17), [w, 0.05, 0.01], [0.8, 0.96, 1], { glow: 1.25, k: 4, rough: 0.004, size: 0.024 });
      B(0.007, at(-0.8, y, -0.17), [0.07, 0.07, 0.01], i % 2 ? [1, 0.8, 0.4] : [0.5, 1, 0.7], { glow: 1.3, k: 4, rough: 0.004, size: 0.024 });
    }
    B(0.035, at(-0.2, 1.5, 0.28), [1.0, 0.04, 0.3], [0.85, 0.87, 0.95]);
    tube(share * 0.015, at(0.85, 1.47, 0.2), at(0.85, 1.68, 0.2), 0.08 * s, 0.09 * s, [1, 0.5, 0.42]);
    // the chair
    B(0.05, at(-0.3, 0.92, 1.35), [0.8, 0.1, 0.75], [[0.95, 0.5, 0.42], [0.8, 0.36, 0.4]]);
    B(0.06, at(-0.3, 1.5, 1.72), [0.78, 0.8, 0.09], [[0.95, 0.5, 0.42], [0.8, 0.36, 0.4]]);
    tube(share * 0.02, at(-0.3, 0.1, 1.35), at(-0.3, 0.9, 1.35), 0.05 * s, 0.05 * s, [0.7, 0.72, 0.8]);
    for (let i = 0; i < 4; i++) tube(share * 0.006, at(-0.3, 0.1, 1.35), at(-0.3 + Math.cos(i * 1.57) * 0.42, 0.05, 1.35 + Math.sin(i * 1.57) * 0.42), 0.03, 0.03, [0.7, 0.72, 0.8]);
    // the briefcase
    B(0.1, at(1.75, 0.38, 0.75), [0.95, 0.66, 0.28], [[0.86, 0.52, 0.3], [0.7, 0.38, 0.24]]);
    B(0.012, at(1.75, 0.42, 0.9), [0.16, 0.1, 0.03], [1, 0.9, 0.6], { glow: 1.2 });
    tube(share * 0.012, at(1.57, 0.72, 0.75), at(1.57, 0.86, 0.75), 0.03, 0.03, [0.7, 0.4, 0.26]);
    tube(share * 0.012, at(1.93, 0.72, 0.75), at(1.93, 0.86, 0.75), 0.03, 0.03, [0.7, 0.4, 0.26]);
    tube(share * 0.012, at(1.57, 0.86, 0.75), at(1.93, 0.86, 0.75), 0.03, 0.03, [0.7, 0.4, 0.26]);
  };
  const dust = (cs: V3[], reach = 13) => {
    while (n < budget) put(g() * reach, r() * r() * 9 + 0.1, g() * reach * 0.8 - 1, pick(cs), 0.5 + r() * 0.7, 0.016 + r() * 0.022);
  };
  const roll = (x: number, z: number) => Math.sin(x * 0.42 + 1) * 0.16 + Math.cos(z * 0.5) * 0.14 - Math.max(0, Math.hypot(x, z) - 8) * 0.06;
  const grass: V3[] = [[0.16, 0.5, 0.3], [0.1, 0.36, 0.27], [0.36, 0.56, 0.22], [0.2, 0.62, 0.44]];

  switch (tone) {
    case "welcome": {
      // Light leaves the gap and lies on the ground in a widening wedge.
      const beam = (x: number, z: number) => (z > 0 && z < 7 ? Math.max(0, 1 - Math.abs(x - (0.5 + z * 0.3)) / (0.55 + z * 0.34)) * (1 - z / 7) : 0);
      ground(0.34, 13, roll, (x, z) => {
        const b = beam(x, z);
        if (r() < b * 1.5) return [[1, 0.82, 0.72], 0.75 + b * 0.5];
        // shade under the student, the desk and the back of the door; light and flowers in drifts
        const under = Math.min(1, Math.hypot((x + 3.7) / 1.1, (z - 1.4) / 0.6), Math.hypot((x - 3.6) / 1.9, (z - 0.6) / 1.3), z < 0 ? Math.hypot((x + 0.8) / 1.8, (z + 1) / 1.2) : 9);
        const drift = Math.sin(x * 0.9 + 2) * Math.cos(z * 0.8 - 1) + Math.sin(x * 0.37 - z * 0.5);
        const lit = (0.16 + r() * 0.42 + Math.max(0, drift) * 0.42 + Math.max(0, x) * 0.022) * (0.25 + under * 0.75) + b * 0.4;
        return [r() < 0.03 + Math.max(0, -drift - 0.5) * 0.3 ? pick([[1, 0.5, 0.8], [1, 0.78, 0.9], [0.95, 0.85, 0.55]]) : drift > 0.9 && r() < 0.5 ? [0.6, 0.78, 0.36] : pick(grass), lit];
      });
      frame(0.085, 0, 0, 2.3, 4.3, [[1, 0.8, 0.88], [0.9, 0.62, 0.8], [1, 0.93, 0.94]]);
      // the leaf, hinged at x = -1.15: a slab with two raised panels and a handle
      box(0.075, [0, 2.12, 0.04], [2.2, 4.16, 0.12], [[0.72, 0.38, 0.62], [0.58, 0.3, 0.58], [0.86, 0.5, 0.66]], { k: 1, size: 0.034 });
      for (const y of [1.15, 3.05]) for (const s of [0.12, -0.04]) box(0.009, [0, y, s], [1.5, 1.35, 0.02], [1, 0.74, 0.82], { k: 1, rough: 0.01 });
      ball(0.004, [0.88, 2.05, 0.2], [0.09, 0.09, 0.09], [1, 0.95, 0.7], { k: 1, glow: 1.2 });
      box(0.05, [0, 2.15, -0.28], [2.2, 4.2, 0.05], [[1, 0.9, 0.76], [1, 0.78, 0.7], [1, 0.97, 0.9]], { glow: 1.15, rough: 0.05, size: 0.05 });
      for (let i = count(0.03); i > 0; i--) { const z = r() * 5.5; put(0.5 + z * 0.3 + g() * (0.4 + z * 0.22), r() * (3.8 - z * 0.45), z, [1, 0.86, 0.76], 0.9, 0.018); }
      person(0.085, -3.35, 1.5, 1.72, 0.34, [[0.32, 0.62, 0.95], [0.22, 0.46, 0.86], [0.5, 0.8, 1]], [[0.2, 0.22, 0.42], [0.28, 0.3, 0.54]], [0.86, 0.6, 0.48]);
      desk(0.115, 3.75, 0.7, 0.42, [[0.78, 0.6, 0.5], [0.62, 0.45, 0.42], [0.9, 0.74, 0.6]], 1.02);
      const bark: V3[] = [[0.24, 0.14, 0.24], [0.14, 0.2, 0.26], [0.34, 0.16, 0.24]];
      for (const [x, z, h] of [[-8.6, -3.2, 6.6], [-5.2, -7.5, 7], [6.6, -7, 7], [8.6, -1.6, 6.8], [1.2, -10.5, 7.6], [-11, -7, 7.4], [12, -7.5, 7.6]] as V3[]) tree(0.021, x, z, h, 1.25, bark, [[0.24, 0.56, 0.38], [0.92, 0.7, 0.86], [0.5, 0.7, 0.4], [0.16, 0.38, 0.32]]);
      dust([[1, 0.86, 0.94], [0.7, 0.9, 0.8], [0.95, 0.6, 0.85], [0.95, 0.95, 1]]);
      break;
    }
    case "profile": // one doorway after another, each a little further in
      for (let i = 0; i < 9; i++) frame(0.052, Math.sin(i * 0.5) * 0.5, 3.5 - i * 2.5, 3 + (i % 2) * 0.12, 4.7, [[0.96, 0.7, 0.62], [0.66, 0.5, 0.86], [0.44, 0.42, 0.82]], 0.35 + i * 0.09);
      ground(0.3, 13, () => 0, (x) => [Math.abs(x) < 1.5 ? pick([[1, 0.78, 0.62], [0.86, 0.6, 0.74]]) : pick([[0.34, 0.28, 0.6], [0.24, 0.24, 0.5]]), Math.abs(x) < 1.5 ? 0.75 : 0.35]);
      box(0.03, [2, 2.2, -19.5], [3.4, 5, 0.1], [1, 0.92, 0.76], { glow: 1.2, rough: 0.12, size: 0.07 });
      dust([[1, 0.85, 0.74], [0.75, 0.7, 1]]);
      break;
    case "how": // four steps up to a door
      for (let i = 0; i < 4; i++) box(0.1, [-3 + i * 1.95, 0.42 * (i + 1), -i * 0.55], [1.9, 0.84 * (i + 1), 2.5], [[0.42, 0.78, 0.7], [0.3, 0.6, 0.6], [0.72, 0.9, 0.72]], { size: 0.034 });
      frame(0.07, 2.85, -2.1, 1.35, 2.5, [[1, 0.96, 0.76], [0.9, 0.86, 0.6]], 0.95, 0, 3.36);
      box(0.03, [2.85, 4.6, -2.3], [1.3, 2.4, 0.04], [1, 0.98, 0.84], { glow: 1.2, size: 0.045 });
      person(0.06, -4.6, 0.6, 1.25, 0.1, [[1, 0.6, 0.42], [0.92, 0.46, 0.4]], [[0.16, 0.26, 0.36], [0.2, 0.34, 0.44]], [0.7, 0.46, 0.36]);
      ground(0.3, 12, roll, () => [pick([[0.12, 0.44, 0.42], [0.2, 0.56, 0.44], [0.1, 0.32, 0.38]]), 0.15 + r() * 0.6]);
      dust([[0.9, 1, 0.8], [0.6, 0.95, 0.9]]);
      break;
    case "tinyfish": {
      // A shoal of small fish turning through the light.
      const fish: V3[] = [[0.7, 0.95, 1], [0.4, 0.8, 0.95], [1, 0.72, 0.42], [0.92, 1, 1]];
      const shoal = 74, each = Math.floor(count(0.62) / shoal);
      for (let f = 0; f < shoal; f++) {
        const q = r() * 6.2832, d = 2 + Math.pow(r(), 0.7) * 4.4, y = 2.8 + g() * 1.9, s = 0.34 + r() * 0.42;
        const c = pick(fish), cos = -Math.sin(q), sin = Math.cos(q);
        for (let i = 0; i < each; i++) {
          let a: number, b: number, w: number;
          if (i % 5) { a = r() * 2 - 1; const m = Math.sqrt(1 - a * a) * 0.36, h = r() * 6.2832; b = Math.cos(h) * m; w = Math.sin(h) * m * 0.5; }
          else { a = -1 - r() * 0.55; b = (r() - 0.5) * (-a - 0.86) * 1.35; w = 0; } // the tail
          put(Math.cos(q) * d + (a * cos - w * sin) * s, y + b * s, Math.sin(q) * d * 0.8 + (a * sin + w * cos) * s, c, 0.4 + (b > 0 ? 0.55 : 0.1) + r() * 0.2, 0.021, 2);
        }
      }
      ground(0.2, 13, (x, z) => roll(x, z) - 0.5, () => [pick([[0.08, 0.4, 0.55], [0.12, 0.5, 0.58], [0.2, 0.62, 0.62]]), 0.15 + r() * 0.5]);
      dust([[0.75, 0.96, 1], [0.45, 0.8, 0.95]]);
      break;
    }
    case "all": // a field of doors, each at its own angle, some with a light behind them
      ground(0.33, 14, roll, () => [pick([[0.12, 0.46, 0.36], [0.16, 0.56, 0.46], [0.1, 0.34, 0.38], [0.5, 0.62, 0.3]]), 0.15 + r() * 0.6]);
      for (let i = 0; i < 17; i++) {
        const q = i * 2.4, d = 1.2 + Math.sqrt(i) * 1.9, x = Math.cos(q) * d * 1.25, z = Math.sin(q) * d - 1.4, s = 0.62 + r() * 0.34, turn = g() * 0.5;
        frame(0.021, x, z, 1.7 * s, 3.4 * s, [[0.86, 1, 0.94], [0.5, 0.86, 0.86], [1, 0.98, 0.84]], undefined, turn, roll(x, z));
        if (i % 3 !== 1) box(0.012, [x, 1.7 * s + roll(x, z), z - 0.1], [1.6 * s, 3.3 * s, 0.04], i % 2 ? [1, 0.86, 0.6] : [0.76, 1, 0.9], { turn, glow: 1.05, rough: 0.05, size: 0.042 });
      }
      dust([[0.85, 1, 0.94], [0.6, 0.9, 1]], 14);
      break;
    case "hired": // the desk, close to, under a wall of lit windows
      desk(0.36, 1.2, 1.6, 0.3, [[0.9, 0.62, 0.42], [0.76, 0.48, 0.36], [1, 0.78, 0.54]], 1.5);
      for (let i = 0; i < 26; i++) { const x = -8 + (i % 9) * 2.1, y = 1.3 + Math.floor(i / 9) * 2.2; box(0.0095, [x, y, -5.5], [1.25, 1.45, 0.05], r() < 0.62 ? [1, 0.86, 0.56] : [0.6, 0.36, 0.34], { glow: r() < 0.62 ? 1.1 : 0.4, rough: 0.05, size: 0.045 }); }
      ground(0.26, 12, () => 0, () => [pick([[0.66, 0.4, 0.3], [0.5, 0.3, 0.28], [0.86, 0.58, 0.4]]), 0.2 + r() * 0.55]);
      dust([[1, 0.88, 0.66], [1, 0.7, 0.5]]);
      break;
    case "calendar": // days as tiles on a curved wall
      for (let row = 0; row < 5; row++) for (let col = 0; col < 7; col++) {
        const a = (col - 3) * 0.24, lit = (row * 7 + col * 3) % 11 === 0;
        box(0.0158, [Math.sin(a) * 7.4, 5.6 - row * 1.2, 4 - Math.cos(a) * 7.4 + 3], [1.42, 0.98, 0.13], lit ? [1, 0.84, 0.66] : [[0.62, 0.48, 0.92], [0.46, 0.36, 0.8], [0.8, 0.62, 0.95]], { turn: -a, glow: lit ? 1.15 : undefined, rough: 0.018, size: 0.032 });
      }
      ground(0.24, 12, () => -0.3, () => [pick([[0.34, 0.24, 0.66], [0.24, 0.18, 0.52], [0.56, 0.32, 0.66]]), 0.2 + r() * 0.5]);
      dust([[0.92, 0.82, 1], [0.7, 0.62, 1]]);
      break;
    case "opps": { // a path between trees towards the light
      const bend = (z: number) => Math.sin(z * 0.28) * 1.3;
      ground(0.4, 14, roll, (x, z) => (Math.abs(x - bend(z)) < 0.95 ? [pick([[1, 0.76, 0.5], [0.9, 0.62, 0.42]]), 0.45 + r() * 0.5] : [pick([[0.3, 0.6, 0.24], [0.16, 0.46, 0.26], [0.52, 0.66, 0.26]]), 0.15 + r() * 0.7]));
      for (let i = 0; i < 12; i++) { const z = 3.5 - i * 1.7, s = i % 2 ? 1 : -1; tree(0.036, bend(z) + s * (2.9 + r() * 1.6), z, 4.2 + r() * 2.2, 0.95, [[0.34, 0.24, 0.2], [0.22, 0.2, 0.26]], [[0.62, 0.72, 0.28], [0.86, 0.72, 0.36], [0.3, 0.58, 0.32], [0.96, 0.86, 0.56]]); }
      dust([[1, 0.95, 0.72], [0.8, 0.95, 1]]);
      break;
    }
    case "mine": // pennants on a line, one for each place you have been
      for (let i = 0; i < 9; i++) {
        const x = -6 + i * 1.5, top = 5.2 - Math.sin((i / 8) * 3.1416) * 0.7, c: V3 = [[1, 0.52, 0.5], [1, 0.76, 0.5], [0.92, 0.42, 0.66], [0.98, 0.9, 0.82]][i % 4] as V3, long = 1.7 + (i % 3) * 0.45;
        for (let p = count(0.043); p > 0; p--) { const v = r(), w = 0.5 * (1 - Math.max(0, v - 0.62) * 2.4), u = (r() * 2 - 1) * w; put(x + u, top - v * long, Math.sin(v * 3 + i + u * 2) * 0.24, c, 0.4 + Math.cos(v * 3 + i + u * 2) * 0.5, 0.032); }
      }
      tube(0.02, [-7.5, 5.15, 0], [0, 4.55, 0], 0.03, 0.03, [1, 0.9, 0.86]);
      tube(0.02, [0, 4.55, 0], [7.5, 5.15, 0], 0.03, 0.03, [1, 0.9, 0.86]);
      ground(0.32, 12, roll, () => [pick([[0.6, 0.24, 0.42], [0.42, 0.16, 0.38], [0.86, 0.44, 0.42]]), 0.15 + r() * 0.6]);
      dust([[1, 0.84, 0.86], [1, 0.76, 0.6]]);
      break;
    case "insights": // a slow whirl of points: the whole search, seen from above
      for (let i = count(0.74); i > 0; i--) {
        const d = 0.5 + Math.pow(r(), 0.8) * 7.4, arm = ((r() * 3) | 0) * 2.0944, q = arm + d * 0.62 + g() * (0.34 + 0.5 / d);
        put(Math.cos(q) * d, 1.5 + g() * (0.55 - d * 0.05), Math.sin(q) * d, d < 2.2 ? pick([[1, 0.92, 0.86], [0.9, 0.86, 1]]) : pick([[0.5, 0.52, 1], [0.42, 0.76, 1], [0.8, 0.52, 1], [0.32, 0.34, 0.86]]), 0.45 + r() * 0.6, 0.036, 5);
      }
      dust([[0.82, 0.84, 1], [0.6, 0.62, 1]], 14);
      break;
    case "compare": // two of the same thing, side by side
      for (const x of [-2.1, 2.1]) {
        box(0.2, [x, 2.5, 0], [2.5, 5, 1], [[0.72, 0.8, 0.9], [0.52, 0.62, 0.76], [0.92, 0.94, 0.98]], { rough: 0.03, size: 0.036 });
        for (let i = 0; i < 5; i++) box(0.007, [x, 4.2 - i * 0.8, 0.53], [1.7, 0.09, 0.02], [1, 0.96, 0.86], { glow: 1.2 });
      }
      ground(0.3, 12, roll, () => [pick([[0.36, 0.46, 0.56], [0.5, 0.56, 0.68], [0.28, 0.36, 0.48]]), 0.15 + r() * 0.6]);
      dust([[0.94, 0.96, 1], [0.76, 0.84, 1]]);
      break;
    case "evidence": // rings spreading from one bright place, and a sweep turning over them
      for (let i = 0; i < 9; i++) for (let p = count(0.034 + i * 0.004); p > 0; p--) { const q = r() * 6.2832, d = 0.9 + i * 0.92; put(Math.cos(q) * d + g() * 0.03, 0.25 + Math.sin(i * 0.9) * 0.16 + g() * 0.03, Math.sin(q) * d + g() * 0.03, pick([[0.46, 0.94, 0.64], [0.3, 0.72, 0.52], [0.8, 1, 0.66]]), 0.5 + r() * 0.5, 0.034); }
      for (let p = count(0.13); p > 0; p--) { const d = Math.sqrt(r()) * 8, q = Math.pow(r(), 2.4) * 1.5; put(Math.cos(q) * d, 0.35 + r() * 0.2, Math.sin(q) * d, [0.84, 1, 0.7], 1.05 - q * 0.6, 0.03, 5); }
      tube(0.08, [0, 0.2, 0], [0, 4.4, 0], 0.32, 0.13, [[0.86, 1, 0.8], [0.6, 0.86, 0.7]]);
      ball(0.03, [0, 4.75, 0], [0.42, 0.42, 0.42], [1, 1, 0.8], { glow: 1.2 });
      ground(0.16, 12, (x, z) => roll(x, z) - 0.25, () => [pick([[0.1, 0.4, 0.28], [0.08, 0.3, 0.26]]), 0.2 + r() * 0.5]);
      dust([[0.86, 1, 0.8], [0.6, 0.95, 0.75]]);
      break;
  }

  // Shuffled, so that drawing the first half of the buffer thins the whole place evenly.
  const row = new Float32Array(STRIDE);
  for (let i = n - 1; i > 0; i--) {
    const j = (r() * (i + 1)) | 0;
    row.set(out.subarray(i * STRIDE, (i + 1) * STRIDE));
    out.copyWithin(i * STRIDE, j * STRIDE, (j + 1) * STRIDE);
    out.set(row, j * STRIDE);
  }
  const packed = new ArrayBuffer(n * PACKED), short = new Int16Array(packed), byte = new Uint8Array(packed);
  for (let i = 0; i < n; i++) {
    const o = i * STRIDE;
    for (let j = 0; j < 3; j++) short[i * 6 + j] = Math.max(-32767, Math.min(32767, out[o + j] * 1000));
    short[i * 6 + 3] = Math.min(32767, out[o + 6] * 1e5);
    for (let j = 0; j < 3; j++) byte[i * 12 + 8 + j] = out[o + 3 + j] * 255;
    byte[i * 12 + 11] = out[o + 7];
  }
  return packed;
}
