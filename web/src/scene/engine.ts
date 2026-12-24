import { FULL_VS, JOIN_FS, POINT_FS, POINT_VS, RING_FS, RING_VS, SKY_FS } from "./shaders";
import { PACKED, PLACES, build, type Place, type Tone } from "./worlds";

/** Draws the scene behind the page with WebGL 2. The page tells it what is where through three
 *  attributes, read afresh each frame, so the picture follows the scroll exactly:
 *    data-scene="<tone>"  from here down, this place
 *    data-calm            from here down, text: the place above it goes quiet
 *    data-shade           a block of text over the open scene: keep the light down behind it */

export interface Scene {
  setTheme(light: boolean): void;
  /** The chapter changed without scrolling: sweep from the place on show to the new one. */
  jump(tone: Tone): void;
  /** Something opaque covers the whole window, so there is nothing to draw. */
  setCovered(covered: boolean): void;
  /** How far the subject should sit right of centre, as a share of the window. */
  setShift(x: number): void;
  dispose(): void;
}

const FOV = 0.62; // tan of half the height
const WORDS = ["Hackathons", "Internships", "Opportunities"]; // a third of the ring each

type M4 = Float32Array;
type V3 = [number, number, number];
const sub = (a: V3, b: V3): V3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const cross = (a: V3, b: V3): V3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const dot = (a: V3, b: V3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const unit = (a: V3): V3 => { const l = Math.hypot(...a) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };
const clamp = (x: number, a = 0, b = 1) => Math.min(b, Math.max(a, x));
const mix = (a: number, b: number, t: number) => a + (b - a) * t;
const rgb = (s: string): V3 => [1, 3, 5].map((i) => parseInt(s.slice(i, i + 2), 16) / 255) as V3;

export function createScene(canvas: HTMLCanvasElement, light: boolean): Scene | null {
  const context = canvas.getContext("webgl2", { alpha: false, antialias: false, depth: false });
  if (!context) return null;
  const gl = context;

  const program = (vs: string, fs: string) => {
    const p = gl.createProgram()!;
    for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]] as const) {
      const s = gl.createShader(type)!;
      gl.shaderSource(s, src);
      gl.compileShader(s);
      gl.attachShader(p, s);
    }
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) {
      if (!gl.isContextLost()) console.warn("scene:", gl.getProgramInfoLog(p), ...(gl.getAttachedShaders(p) ?? []).map((s) => gl.getShaderInfoLog(s)));
      return null;
    }
    const at = new Map<string, WebGLUniformLocation | null>();
    return { p, u: (name: string) => (at.has(name) ? at.get(name)! : (at.set(name, gl.getUniformLocation(p, name)), at.get(name)!)) };
  };
  type Prog = NonNullable<ReturnType<typeof program>>;

  const phone = Math.min(window.innerWidth, window.innerHeight) < 760;
  const still = window.matchMedia("(prefers-reduced-motion: reduce)");
  const budget = phone ? 70000 : 180000;
  let sky: Prog, points: Prog, ring: Prog, join: Prog;
  let targets: { fb: WebGLFramebuffer; tex: WebGLTexture; depth: WebGLRenderbuffer }[] = [];
  let word: WebGLTexture | null = null;
  let clouds = new Map<Tone, { vao: WebGLVertexArrayObject; buf: WebGLBuffer; n: number; used: number }>();
  let w = 0, h = 0, scale = Math.min(window.devicePixelRatio || 1, phone ? 1.75 : 1.5);
  const full = scale;

  function setup(): boolean {
    const all = [program(FULL_VS, SKY_FS), program(POINT_VS, POINT_FS), program(RING_VS, RING_FS), program(FULL_VS, JOIN_FS)];
    if (all.some((p) => !p)) return false;
    [sky, points, ring, join] = all as Prog[];
    clouds = new Map();
    asked.clear();
    targets = [];
    word = gl.createTexture();
    drawWord();
    w = 0;
    size();
    return true;
  }

  /** The word as a texture. Drawn again once the display face has loaded. */
  function drawWord() {
    const c = document.createElement("canvas");
    c.width = 4096;
    c.height = 250; // the ring unrolled, in its own proportions
    const x = c.getContext("2d");
    if (!x || !word) return;
    x.font = "400 180px 'Schibsted Grotesk Variable', 'Inter Variable', sans-serif";
    x.letterSpacing = "-4px";
    x.textAlign = "center";
    x.textBaseline = "alphabetic";
    x.fillStyle = "#fff";
    const third = c.width / WORDS.length;
    WORDS.forEach((w, i) => x.fillText(w, third * (i + 0.5), 182, third * 0.86));
    gl.bindTexture(gl.TEXTURE_2D, word);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, c);
    gl.generateMipmap(gl.TEXTURE_2D);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.REPEAT);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
    const aniso = gl.getExtension("EXT_texture_filter_anisotropic");
    if (aniso) gl.texParameterf(gl.TEXTURE_2D, aniso.TEXTURE_MAX_ANISOTROPY_EXT, 8);
  }

  function size() {
    const nw = Math.max(1, Math.round(canvas.clientWidth * scale)), nh = Math.max(1, Math.round(canvas.clientHeight * scale));
    if (nw === w && nh === h) return;
    w = nw;
    h = nh;
    canvas.width = w;
    canvas.height = h;
    for (const t of targets) { gl.deleteFramebuffer(t.fb); gl.deleteTexture(t.tex); gl.deleteRenderbuffer(t.depth); }
    targets = [0, 1].map(() => {
      const tex = gl.createTexture()!, fb = gl.createFramebuffer()!, depth = gl.createRenderbuffer()!;
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texStorage2D(gl.TEXTURE_2D, Math.floor(Math.log2(Math.max(w, h))) + 1, gl.RGBA8, w, h);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.MIRRORED_REPEAT);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.MIRRORED_REPEAT);
      gl.bindRenderbuffer(gl.RENDERBUFFER, depth);
      gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_COMPONENT16, w, h);
      gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
      gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
      gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, depth);
      return { fb, tex, depth };
    });
  }

  const asked = new Set<Tone>();
  let maker: Worker | null = null;
  try {
    maker = new Worker(new URL("./build.worker.ts", import.meta.url), { type: "module" });
    maker.onmessage = (e: MessageEvent<{ tone: Tone; data: ArrayBuffer }>) => { if (!gl.isContextLost()) { keep(e.data.tone, e.data.data); poke(); } };
    maker.onerror = () => { maker = null; for (const t of asked) keep(t, build(t, budget)); };
  } catch { /* no workers here: places are built where they are needed */ }

  function keep(tone: Tone, data: ArrayBuffer) {
    asked.delete(tone);
    const vao = gl.createVertexArray()!, buf = gl.createBuffer()!;
    gl.bindVertexArray(vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
    ([[4, gl.SHORT, false, 0], [3, gl.UNSIGNED_BYTE, true, 8], [1, gl.UNSIGNED_BYTE, false, 11]] as const).forEach(([n, type, norm, at], i) => { gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, n, type, norm, PACKED, at); });
    gl.bindVertexArray(null);
    if (!clouds.size) born = time; // the first place gathers itself from here
    clouds.set(tone, { vao, buf, n: data.byteLength / PACKED, used: performance.now() });
    if (clouds.size > 6) {
      const [old, o] = [...clouds.entries()].filter(([t]) => t !== tone).sort((a, b) => a[1].used - b[1].used)[0];
      gl.deleteBuffer(o.buf);
      gl.deleteVertexArray(o.vao);
      clouds.delete(old);
    }
  }
  /** A place's points, or nothing yet if they are still being worked out. */
  function cloud(tone: Tone) {
    const c = clouds.get(tone);
    if (c) c.used = performance.now();
    else if (!maker) keep(tone, build(tone, budget));
    else if (!asked.has(tone)) { asked.add(tone); maker.postMessage({ tone, budget }); }
    return c ?? clouds.get(tone);
  }

  let isLight = light, shift = 0, covered = false;
  let raf = 0, last = 0, time = 40, born = 0, sweep = 0, from: Tone = "welcome", fromQuiet = 2, shown: Tone | null = null, shownQuiet = 2;
  let px = 0, py = 0, tx = 0, ty = 0, felt = 0, thin = 1, slow = 0, settled = 0, wokeAt = 0, lastTop = -1;
  let good = 0, wait = 4000, raisedAt = -1e9;

  /** Turns a place's colours to paper for the light theme. */
  const palette = (p: Place) => {
    const wash = (c: V3, t: number): V3 => (isLight ? (c.map((v) => mix(v, 1, t)) as V3) : c);
    return { sky: wash(p.sky, 0.66), haze: wash(p.haze, 0.6), glow: wash(p.glow, 0.45), earth: wash(p.earth, 0.62) };
  };

  /** One place into one target. `into` runs 0 to 1 as the page scrolls through its title. */
  function drawPlace(tone: Tone, i: number, into: number, share: number, needMips: boolean, lift: number) {
    const p = PLACES[tone], c = palette(p), t = targets[i];
    const aspect = w / h;
    const moving = !still.matches;
    // Pull back on a narrow window until the subject fits; walk in as the page scrolls.
    const base = sub(p.look, p.eye);
    const need = p.span / (FOV * 0.5 * aspect * Math.hypot(...base)) / 1.02;
    const back = Math.max(1, Math.min(2.5, need));
    const walk = moving ? into * 0.26 : 0;
    const sway = moving ? Math.sin(time * 0.11) * 0.035 + px * 0.09 : 0;
    const a = sub(p.eye, p.look).map((v) => v * back * (1 - walk)) as V3;
    const eye: V3 = [p.look[0] + a[0] * Math.cos(sway) + a[2] * Math.sin(sway), p.look[1] + a[1] + py * 0.5, p.look[2] - a[0] * Math.sin(sway) + a[2] * Math.cos(sway)];
    const f = unit(sub(p.look, eye)), s = unit(cross(f, [0, 1, 0])), u = cross(s, f);
    const k = FOV * 0.5;
    const off = tone === "welcome" ? 0 : shift * 2;
    const near = 0.2, far = 80, A = (far + near) / (near - far), B = (2 * far * near) / (near - far);
    // projection times view, written out; `off` and `lift` slide the picture without turning the camera
    const Y = [0, 1, 2].map((j) => u[j] / k + f[j] * lift);
    const X = [s[0] / (k * aspect) + f[0] * off, s[1] / (k * aspect) + f[1] * off, s[2] / (k * aspect) + f[2] * off];
    const vp = new Float32Array([
      X[0], Y[0], -f[0] * A, f[0],
      X[1], Y[1], -f[1] * A, f[1],
      X[2], Y[2], -f[2] * A, f[2],
      -(X[0] * eye[0] + X[1] * eye[1] + X[2] * eye[2]), -(Y[0] * eye[0] + Y[1] * eye[1] + Y[2] * eye[2]), dot(f, eye) * A + B, -dot(f, eye),
    ]) as M4;

    gl.bindFramebuffer(gl.FRAMEBUFFER, t.fb);
    gl.viewport(0, 0, w, h);
    gl.disable(gl.DEPTH_TEST);
    gl.useProgram(sky.p);
    gl.uniform2f(sky.u("uRes"), w, h);
    const r = s.map((v) => v * k * aspect) as V3;
    gl.uniform3fv(sky.u("uRight"), r);
    gl.uniform3fv(sky.u("uUp"), u.map((v) => v * k));
    gl.uniform3fv(sky.u("uFwd"), f.map((v, j) => v - r[j] * off - u[j] * k * lift));
    gl.uniform3fv(sky.u("uSky"), c.sky);
    gl.uniform3fv(sky.u("uHaze"), c.haze);
    gl.uniform3fv(sky.u("uGlow"), c.glow);
    gl.uniform3fv(sky.u("uEarth"), c.earth);
    gl.uniform3fv(sky.u("uSun"), p.sun);
    gl.uniform1f(sky.u("uDip"), eye[1] / (13 + Math.hypot(eye[0], eye[2]))); // where the ground runs out, seen from here
    gl.uniform1f(sky.u("uT"), time);
    gl.uniform1f(sky.u("uLight"), isLight ? 1 : 0);
    gl.uniform1i(sky.u("uAir"), p.air);
    gl.bindVertexArray(null);
    gl.drawArrays(gl.TRIANGLES, 0, 3);

    const cl = cloud(tone);
    const form = still.matches ? 1 : clamp((time - born) / 2.1);
    gl.enable(gl.DEPTH_TEST);
    gl.depthFunc(gl.LEQUAL);
    gl.clear(gl.DEPTH_BUFFER_BIT);
    gl.useProgram(points.p);
    gl.uniformMatrix4fv(points.u("uVP"), false, vp);
    gl.uniform3fv(points.u("uEye"), eye);
    gl.uniform1f(points.u("uBack"), back);
    gl.uniform3fv(points.u("uHaze"), c.haze);
    gl.uniform1f(points.u("uT"), time);
    gl.uniform1f(points.u("uPx"), (h / k) * (phone ? 0.62 : 0.52));
    gl.uniform1f(points.u("uMin"), Math.max(1, scale));
    gl.uniform1f(points.u("uMax"), 6.5 * scale);
    gl.uniform1f(points.u("uOpen"), 0.46 + (moving ? Math.sin(time * 0.45) * 0.03 + into * 0.8 : 0));
    gl.uniform1f(points.u("uForm"), form);
    gl.uniform1f(points.u("uLight"), isLight ? 1 : 0);
    gl.uniform1f(points.u("uAspect"), aspect);
    gl.uniform2f(points.u("uPoint"), felt ? tx * 2 : 9, felt ? -ty * 2 : 9);
    if (cl) {
      gl.bindVertexArray(cl.vao);
      gl.drawArrays(gl.POINTS, 0, Math.round(cl.n * thin * share));
    }

    if (tone === "welcome") {
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      gl.useProgram(ring.p);
      gl.uniformMatrix4fv(ring.u("uVP"), false, vp);
      gl.uniform1f(ring.u("uTurn"), (moving ? -time * 0.24 : 0) + 0.2);
      gl.uniform1f(ring.u("uYaw"), Math.atan2(-f[0], -f[2]));
      gl.uniform1f(ring.u("uTilt"), 0.45);
      gl.uniform1f(ring.u("uR"), 2.7);
      gl.uniform1f(ring.u("uH"), 1.02);
      gl.uniform3f(ring.u("uAt"), 0.1, 6.27, 0);
      gl.uniform3fv(ring.u("uInk"), isLight ? [0.06, 0.05, 0.1] : [1, 1, 1]);
      gl.uniform1f(ring.u("uFade"), clamp(form * 2.4 - 1.4));
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, word);
      gl.uniform1i(ring.u("uTex"), 0);
      gl.bindVertexArray(null);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 242);
      gl.disable(gl.BLEND);
    }
    if (needMips) {
      gl.bindTexture(gl.TEXTURE_2D, t.tex);
      gl.generateMipmap(gl.TEXTURE_2D);
    }
  }

  /** What the page has on screen, in shares of the window's height from its top. */
  function read() {
    const H = canvas.clientHeight || 1, W = canvas.clientWidth || 1;
    const stops: { tone: Tone; top: number; calm: number }[] = [];
    const shades: number[] = [];
    for (const el of document.querySelectorAll<HTMLElement>("[data-scene],[data-calm],[data-shade]")) {
      const tone = el.dataset.scene as Tone | undefined;
      const b = el.getBoundingClientRect();
      if (tone) stops.push({ tone, top: b.top / H, calm: 9 });
      else if ("calm" in el.dataset) { const s = stops[stops.length - 1]; if (s) s.calm = Math.min(s.calm, b.top / H); }
      else if (b.bottom > -80 && b.top < H + 80 && b.width && shades.length < 12) shades.push(b.left / W, b.top / H, b.right / W, b.bottom / H);
    }
    if (!stops.length) return null;
    let i = 0;
    while (i + 1 < stops.length && stops[i + 1].top <= 0) i++;
    const next = stops[i + 1];
    return { a: stops[i], b: next && next.top < 1 ? next : null, soon: next?.tone, shades };
  }

  function paint(now: number) {
    size();
    const at = read();
    if (!at) return;
    let { a, b } = at;
    let edge = b ? b.top : 1.5, streak = 0;
    let bend = 0;
    if (b) {
      bend = still.matches ? 0 : Math.sin(clamp(edge) * Math.PI) * 0.2;
      streak = still.matches ? 0 : Math.pow(clamp(edge), 1.3) * 0.5;
    }
    if (at.soon) cloud(at.soon); // ready before it scrolls into view
    const main = b && edge < 0.5 ? b : a;
    if (sweep) {
      const t = (now - sweep) / 1250;
      if (t >= 1) sweep = 0;
      else {
        const e = t < 0.5 ? 2 * t * t : 1 - Math.pow(2 - 2 * t, 2) / 2;
        b = a;
        a = { tone: from, top: 0, calm: Math.min(fromQuiet, b.calm) }; // quiet wherever the new page has text
        edge = 1.2 - e * 1.45;
        bend = Math.sin(clamp(t * 1.15) * Math.PI) * 0.2;
        streak = Math.pow(1 - t, 1.6) * 0.6;
      }
    }
    if (!sweep) { shown = main.tone; shownQuiet = main.calm; }

    // Quiet pages carry fewer points: most of them would be hidden there anyway.
    const share = (s: { calm: number }) => mix(0.42, 1, clamp(s.calm * 1.4));
    const into = (s: { top: number }) => clamp(-s.top * 0.8, 0, 1);
    // The subject stays near the middle of the part of the window its title has.
    const lift = (s: { tone: Tone; top: number; calm: number }) => (s.tone === "welcome" ? 0 : (0.5 - clamp((Math.max(0, s.top) + Math.min(1, s.calm > 1 ? s.top + 1 : Math.max(s.calm, 0.55))) / 2, 0.3, 0.7)) * 1.1);
    drawPlace(a.tone, 0, into(a), share(a), a.calm < 1.2, lift(a));
    if (b) drawPlace(b.tone, 1, 0, share(b), b.calm < 1.2 || streak > 0, lift(b));

    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, w, h);
    gl.disable(gl.DEPTH_TEST);
    gl.useProgram(join.p);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, targets[0].tex);
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, targets[1].tex);
    gl.uniform1i(join.u("uA"), 0);
    gl.uniform1i(join.u("uB"), 1);
    gl.uniform2f(join.u("uRes"), w, h);
    gl.uniform1f(join.u("uEdge"), edge);
    gl.uniform1f(join.u("uBend"), bend);
    gl.uniform1f(join.u("uStreak"), streak);
    gl.uniform1f(join.u("uT"), time);
    gl.uniform1f(join.u("uTwo"), b ? 1 : 0);
    gl.uniform1f(join.u("uLight"), isLight ? 1 : 0);
    gl.uniform1f(join.u("uAspect"), w / h);
    gl.uniform1f(join.u("uBar"), 50 / (canvas.clientHeight || 1)); // the top bar
    gl.uniform2f(join.u("uQuiet"), a.calm, b ? b.calm : 9);
    const deep = (t: Tone) => rgb(isLight ? PLACES[t].pale : PLACES[t].deep);
    gl.uniform3fv(join.u("uDeepA"), deep(a.tone));
    gl.uniform3fv(join.u("uDeepB"), deep((b ?? a).tone));
    const boxes = new Float32Array(12);
    boxes.set(at.shades.slice(0, 12));
    gl.uniform4fv(join.u("uShade"), boxes);
    gl.bindVertexArray(null);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    settled = !b && a.calm <= 0.02 ? settled + 1 : 0;
  }

  /** If frames keep arriving late, draw fewer pixels, then fewer points. After a run of good frames
   *  take one step back up; a step that proves too much makes the next try wait twice as long. */
  function pace(dt: number, now: number) {
    slow = mix(slow, dt > 24 ? 1 : 0, 0.04);
    if (slow >= 0.55) {
      slow = good = 0;
      wait = now - raisedAt < 10000 ? Math.min(wait * 2, 120000) : 4000;
      if (scale > 0.7) scale = Math.max(0.7, scale * 0.8);
      else thin = Math.max(0.3, thin * 0.7);
      return;
    }
    if (thin >= 1 && scale >= full) return;
    good = slow < 0.1 ? good + dt : 0;
    if (good < wait) return;
    good = 0;
    raisedAt = now;
    if (thin < 1) thin = Math.min(1, thin / 0.7);
    else scale = Math.min(full, scale / 0.8);
  }

  const visible = () => !document.hidden && canvas.clientWidth > 0;
  function loop(now: number) {
    raf = requestAnimationFrame(loop);
    const dt = now - last;
    const scrolling = lastTop !== window.scrollY;
    if (scrolling) wokeAt = now;
    lastTop = window.scrollY;
    // Text fills the window and the page rests: the picture rests too, until poke().
    if (settled > 2 && now - wokeAt > 400 && !sweep && shown && clouds.has(shown) && time - born > 2.2) {
      cancelAnimationFrame(raf);
      raf = 0;
      return;
    }
    if (dt < 12) return;
    last = now;
    if (settled <= 2 && dt < 200) pace(dt, now);
    time += Math.min(0.05, dt / 1000);
    px = mix(px, tx, 0.06);
    py = mix(py, ty, 0.06);
    paint(now);
  }
  let queued = 0;
  /** Something changed: draw one frame if the picture stands still, or set a resting one going. */
  const poke = () => {
    if (still.matches || covered) {
      if (!queued) queued = requestAnimationFrame(() => { queued = 0; if (visible() && !gl.isContextLost()) paint(performance.now()); });
    } else if (!raf && visible() && !gl.isContextLost()) {
      settled = 0;
      last = wokeAt = performance.now();
      raf = requestAnimationFrame(loop);
    }
  };
  const start = () => {
    cancelAnimationFrame(raf);
    raf = 0;
    poke();
  };

  const move = (e: PointerEvent) => { if (e.pointerType === "touch") return; felt = 1; tx = e.clientX / window.innerWidth - 0.5; ty = e.clientY / window.innerHeight - 0.5; };
  const lost = (e: Event) => { e.preventDefault(); cancelAnimationFrame(raf); raf = 0; };
  const back = () => { if (setup()) start(); };

  if (!setup()) return null;
  const watch = new ResizeObserver(poke); // a resting picture is drawn again when its layout changes
  watch.observe(canvas);
  watch.observe(document.body);
  document.addEventListener("visibilitychange", start);
  window.addEventListener("pointermove", move, { passive: true });
  window.addEventListener("scroll", poke, { passive: true });
  still.addEventListener("change", start);
  canvas.addEventListener("webglcontextlost", lost);
  canvas.addEventListener("webglcontextrestored", back);
  document.fonts?.load("400 40px 'Schibsted Grotesk Variable'", WORDS.join(" ")).then(() => { if (!gl.isContextLost()) { drawWord(); poke(); } }).catch(() => {});
  start();

  return {
    setTheme: (v) => { isLight = v; poke(); },
    setCovered: (v) => { if (v !== covered) { covered = v; start(); } },
    setShift: (v) => { shift = v; poke(); },
    jump: (tone) => {
      if (shown && shown !== tone && !still.matches) { from = shown; fromQuiet = shownQuiet; sweep = performance.now(); }
      poke();
    },
    dispose: () => {
      cancelAnimationFrame(raf);
      cancelAnimationFrame(queued);
      maker?.terminate();
      watch.disconnect();
      document.removeEventListener("visibilitychange", start);
      window.removeEventListener("pointermove", move);
      window.removeEventListener("scroll", poke);
      still.removeEventListener("change", start);
      canvas.removeEventListener("webglcontextlost", lost);
      canvas.removeEventListener("webglcontextrestored", back);
      for (const c of clouds.values()) { gl.deleteBuffer(c.buf); gl.deleteVertexArray(c.vao); }
      for (const t of targets) { gl.deleteFramebuffer(t.fb); gl.deleteTexture(t.tex); gl.deleteRenderbuffer(t.depth); }
      gl.deleteTexture(word);
      for (const p of [sky, points, ring, join]) gl.deleteProgram(p.p);
    },
  };
}
