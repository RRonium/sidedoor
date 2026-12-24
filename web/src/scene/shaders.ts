/** GLSL for the scene. Three passes: the air and ground of a place, its points (and, on the welcome
 *  page, the ring of words), then one pass that joins two places along a liquid edge and quietens
 *  whatever has text over it. */

const NOISE = `
float h1(vec2 p){ return fract(sin(dot(p, vec2(41.3, 289.1))) * 43758.5453); }
float vn(vec2 p){ vec2 i = floor(p), f = fract(p); f = f*f*(3.-2.*f);
  return mix(mix(h1(i), h1(i+vec2(1,0)), f.x), mix(h1(i+vec2(0,1)), h1(i+vec2(1,1)), f.x), f.y); }
float fbm(vec2 p){ return .55*vn(p) + .28*vn(p*2.1+7.) + .17*vn(p*4.3+19.); }`;

export const FULL_VS = `#version 300 es
void main(){ vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2); gl_Position = vec4(p * 2. - 1., 0., 1.); }`;

/** The air: a horizon, one soft light, slow cloud, and per place shafts, curtains, a whirl or streaks. */
export const SKY_FS = `#version 300 es
precision highp float;
uniform vec2 uRes; uniform vec3 uRight, uUp, uFwd, uSky, uHaze, uGlow, uEarth, uSun; uniform float uT, uLight, uDip; uniform int uAir;
out vec4 o;
${NOISE}
void main(){
  vec2 q = gl_FragCoord.xy / uRes * 2. - 1.;
  vec3 d = normalize(uFwd + uRight * q.x + uUp * q.y);
  vec3 sun = normalize(uSun);
  float up = d.y + uDip;
  vec2 sp = vec2(atan(d.x, -d.z), up);
  vec2 s0 = vec2(atan(sun.x, -sun.z), sun.y);
  float cloud = fbm(sp * vec2(2.2, 5.) + vec2(uT * .012, 0.)) ;
  float wide = fbm(sp * vec2(1.1, 1.7) - uT * .008);
  vec3 c = mix(uHaze, uSky, smoothstep(-.02, .55, up + (cloud - .5) * .34));
  c = mix(c, uSky * .55, smoothstep(.55, .85, wide) * .5);
  vec2 v = sp - s0; float r = length(v * vec2(1., 1.15));
  float glow = exp(-r * r * 9.) * .95 + exp(-r * 2.4) * .42;
  float a = atan(v.y, v.x); vec2 ray = v / max(r, .001); // noise is read round a circle, so it has no seam
  if (uAir == 0) glow *= .78 + .5 * fbm(ray * 1.5 + vec2(4., 4. + uT * .03));
  if (uAir == 1) { float k = fbm(vec2(sp.x * 5.5 + sin(sp.y * 3. + uT * .1) * .35, sp.y * .5 + uT * .02)); glow = glow * .5 + smoothstep(.42, .8, k) * smoothstep(-.1, .2, up) * smoothstep(.9, .25, up) * .95; }
  if (uAir == 2) { float w = sin(log(r + .02) * 5. - a - uT * .12) * .5 + .5; glow = glow * .55 + w * w * exp(-r * 1.6) * .6; }
  if (uAir == 3) glow *= .55 + 1.1 * smoothstep(.3, .8, vn(ray * 5.5 + vec2(8., 8. + uT * .04)) * .6 + vn(ray * 13. + 20.) * .4);
  c = mix(c, uGlow, clamp(glow, 0., 1.) * (1. - uLight * .25));
  // the ground: it takes the light near the horizon and falls into its own shade below
  float g = smoothstep(.01, -.06, up);
  vec3 e = mix(uHaze * .62, uEarth, smoothstep(0., -.3, up)); e = mix(e, uGlow, exp(-abs(sp.x - s0.x) * 2.2) * smoothstep(-.45, 0., up) * .35);
  c = mix(c, e * (.8 + .4 * wide), g);
  o = vec4(c, 1.);
}`;

export const POINT_VS = `#version 300 es
precision highp float;
layout(location=0) in vec4 aPS; layout(location=1) in vec3 aCol; layout(location=2) in float aKind;
uniform mat4 uVP; uniform vec3 uEye, uHaze; uniform float uT, uPx, uOpen, uForm, uLight, uAspect, uMin, uMax, uBack; uniform vec2 uPoint;
out vec3 vCol;
float h(float n){ return fract(sin(n) * 43758.5453); }
vec3 spin(vec3 p, float a){ float c = cos(a), s = sin(a); return vec3(p.x * c + p.z * s, p.y, -p.x * s + p.z * c); }
void main(){
  float id = float(gl_VertexID), a = h(id * .137 + 1.), b = h(id * .731 + 2.), c = h(id * .377 + 3.);
  vec3 aPos = aPS.xyz * .001, p = aPos; float k = aKind; vec3 col = aCol;
  if (k > .5 && k < 1.5) { p = spin(p - vec3(-1.15, 0., 0.), -uOpen) + vec3(-1.15, 0., 0.); }
  else if (k < 2.5 && k > 1.5) { p = spin(p, uT * .11); p.y += sin(uT * .6 + aPos.x + aPos.z) * .12; }
  else if (k < 3.5 && k > 2.5) { p.y += sin(uT * 1.3) * .012 * aPos.y; p.x += sin(uT * .8) * .008 * aPos.y; }
  else if (k < 4.5 && k > 3.5) { col *= .84 + .24 * sin(uT * 1.6 + floor(aPos.y * 7.) * 1.7); }
  else if (k > 4.5) { p = spin(p, -uT * .07); }
  float loose = k < .5 ? 1. : .25;
  p += vec3(sin(uT * .5 + a * 6.28), cos(uT * .43 + b * 6.28), sin(uT * .37 + c * 6.28)) * .026 * loose;
  // on arrival every point travels out from one small cluster
  if (uForm < 1.) {
    float w = clamp(uForm * 1.7 - a * .7, 0., 1.); w = 1. - pow(1. - w, 3.);
    float q = b * 6.28 + uForm * 2.; vec3 seed = vec3(cos(q) * sin(c * 3.1), cos(c * 3.1), sin(q) * sin(c * 3.1)) * 1.15 + vec3(.35, 3., 0.);
    p = mix(seed, p, w); col = mix(vec3(uLight > .5 ? .2 : .95), col, w);
  }
  vec4 clip = uVP * vec4(p, 1.);
  vec2 n = clip.xy / max(clip.w, .01); vec2 away = (n - uPoint) * vec2(uAspect, 1.); float near = length(away);
  clip.xy += normalize(away + 1e-4) / vec2(uAspect, 1.) * .035 * exp(-near * near * 34.) * clip.w; // the pointer parts them
  gl_Position = clip;
  float far = distance(p, uEye) / uBack;
  col = mix(col, uHaze, smoothstep(13., 34., far) * .72);
  vCol = mix(col, col * .92, uLight);
  float size = aPS.w * 1e-5 * uPx / max(clip.w, .3) * (uForm < 1. ? mix(.7, 1., uForm) : 1.);
  if (clip.w < .5) gl_Position = vec4(2., 2., 2., 1.);
  gl_PointSize = clamp(size * smoothstep(.5, 5., clip.w), uMin, uMax);
}`;

export const POINT_FS = `#version 300 es
precision mediump float; in vec3 vCol; out vec4 o;
void main(){ vec2 p = gl_PointCoord - .5; if (dot(p, p) > .25) discard; o = vec4(vCol, 1.); }`;

/** The word, three times round a tilted hoop, standing in the place itself. */
export const RING_VS = `#version 300 es
precision highp float;
uniform mat4 uVP; uniform float uYaw, uTurn, uTilt, uR, uH; uniform vec3 uAt; out vec2 vUv; out float vFront;
void main(){
  float i = float(gl_VertexID / 2) / 120., side = float(gl_VertexID % 2);
  float a = i * 6.28318 + uTurn;
  vec3 p = vec3(sin(a) * uR, (side - .5) * uH, cos(a) * uR);
  float c = cos(uTilt), s = sin(uTilt);
  vFront = cos(a);
  p = vec3(p.x, p.y * c + p.z * s, -p.y * s + p.z * c);
  p = vec3(p.x * cos(uYaw) + p.z * sin(uYaw), p.y, -p.x * sin(uYaw) + p.z * cos(uYaw)); // tilted towards the viewer
  vUv = vec2(i * 3., 1. - side);
  gl_Position = uVP * vec4(p + uAt, 1.);
}`;
export const RING_FS = `#version 300 es
precision mediump float; in vec2 vUv; in float vFront; uniform sampler2D uTex; uniform vec3 uInk; uniform float uFade; out vec4 o;
void main(){ float a = texture(uTex, vUv).a * uFade * mix(.72, 1., smoothstep(-.2, .2, vFront)); if (a < .01) discard; o = vec4(uInk, a); }`;

/** Joins the two places. `uEdge` is where the second begins, as a share of the window from the top;
 *  the edge bends, both sides are drawn into it, and the arriving side streaks until it settles.
 *  Below `uQuiet` a place is sunk into its own deep colour and its brightness is held to a limit
 *  that the text colours in app.css are chosen against, so words stay readable over any of it. */
export const JOIN_FS = `#version 300 es
precision highp float;
uniform sampler2D uA, uB; uniform vec2 uRes; uniform float uEdge, uBend, uStreak, uT, uLight, uTwo, uAspect, uBar; uniform vec2 uQuiet; uniform vec3 uDeepA, uDeepB; uniform vec4 uShade[3];
out vec4 o;
${NOISE}
float wave(float x, float t){ return sin(x * 3.1 + 1.2 + t * .21) * .62 + sin(x * 6.7 - t * .17) * .2 + (vn(vec2(x * 2.4 + t * .06, t * .05)) - .5) * .7; }
float lum(vec3 c){ return dot(pow(c, vec3(2.2)), vec3(.2126, .7152, .0722)); }
/** Holds brightness under a ceiling, or over a floor on paper. */
vec3 limit(vec3 c, float at){
  c = max(c, 0.); float l = lum(c);
  if (uLight < .5) return l > at ? c * pow(at / l, 1. / 2.2) : c;
  return l < at ? pow(mix(pow(c, vec3(2.2)), vec3(1.), (at - l) / max(1. - l, .001)), vec3(1. / 2.2)) : c;
}
vec3 quiet(sampler2D s, vec2 uv, vec3 deep){
  vec2 e = 9. / uRes * (uRes.y / 900.);
  vec3 b = (textureLod(s, uv + e, 4.6).rgb + textureLod(s, uv - e, 4.6).rgb + textureLod(s, uv + vec2(e.x, -e.y), 4.6).rgb + textureLod(s, uv + vec2(-e.x, e.y), 4.6).rgb) * .25;
  vec3 p = textureLod(s, uv, 0.).rgb - b; // what is left of the points themselves
  float l = dot(b, vec3(.3, .55, .15));
  return uLight > .5 ? mix(deep, b, .3) + (l - .6) * .1 + p * .16 : deep * (.5 + l * 1.3) + b * b * .3 + p * .34;
}
float hold(float y, float at){ return smoothstep(-.2, 0., y - at + .035 + .035 * clamp(wave(gl_FragCoord.x / uRes.x, uT), -1., 1.)); }
void main(){
  vec2 uv = gl_FragCoord.xy / uRes; float y = 1. - uv.y;
  float edge = uEdge + uBend * wave(uv.x * min(uAspect, 1.4), uT);
  float d = y - edge;
  float m = uTwo > .5 ? smoothstep(-.012, .012, d) : 0.;
  vec3 c = vec3(0.);
  if (m < 1.) {
    vec2 q = uv; float pull = uBend * exp(d / .13);
    if (uTwo > .5) { q.y -= pull * .75; q.x += pull * .35 * (uv.x - .5) + pull * .22 * cos(uv.x * 7. + uT * .3); }
    float k = hold(y, uQuiet.x);
    vec3 v = textureLod(uA, q, 0.).rgb;
    if (k > 0.) v = mix(v, quiet(uA, q, uDeepA), k);
    c = v;
  }
  if (m > 0.) {
    vec2 q = uv; float pull = uBend * exp(-d / .3);
    q.y += pull * .4;
    vec3 v;
    if (uStreak > .004) {
      vec2 mid = vec2(.52, .5); float j = h1(gl_FragCoord.xy); v = vec3(0.);
      for (int i = 0; i < 14; i++) v += textureLod(uB, mid + (q - mid) * (1. - uStreak * (float(i) + j) / 14.), uStreak * 2.4).rgb;
      v /= 14.;
    } else v = textureLod(uB, q, 0.).rgb;
    float k = hold(y, uQuiet.y);
    if (k > 0.) v = mix(v, quiet(uB, q, uDeepB), k);
    c = mix(c, v, m);
  }
  if (uTwo > .5) c += (uLight > .5 ? -.1 : .2) * uBend * 3. * exp(-abs(d) * 70.);
  c += (h1(gl_FragCoord.xy + fract(uT)) - .5) / 160.;
  // the limit under text: tight where the page is quiet, looser under a chapter's title
  float calm = max(hold(y, uQuiet.x) * (1. - m), hold(y, uQuiet.y) * m);
  float shade = 0.;
  for (int i = 0; i < 3; i++) { vec4 s = uShade[i]; if (s.z <= s.x) continue;
    vec2 e = max(max(s.xy - vec2(uv.x, y), vec2(uv.x, y) - s.zw), 0.) * vec2(uAspect, 1.); shade = max(shade, 1. - smoothstep(-.02, .22, length(e))); }
  c = mix(c, mix(uDeepA, uDeepB, m) * (uLight > .5 ? 1. : 1.5), shade * .42 * (1. - calm));
  float side = .5 - 400. * uBar / (50. * uAspect); // clear only in the middle, past the 400 px that hold the links
  shade = max(shade, (1. - smoothstep(uBar, uBar + .07, y)) * (side > .15 ? smoothstep(side - .1, side, abs(uv.x - .5)) : 1.));
  c = mix(c, limit(c, uLight > .5 ? .42 : .15), shade);
  c = mix(c, limit(c, uLight > .5 ? .8 : .019), calm);
  o = vec4(c, 1.);
}`;
