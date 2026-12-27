"use strict";
/* Everything painted: the grainy sunset glows and the effort fire.

   The glows are one small shader. It only runs while something moves (a message going out or coming in, a
   change of screen); after that the last picture simply stays, so it costs nothing while a model works. */
const Art = (() => {
  // heat -> colour. Transparent where it's cold, blue where it's hottest.
  const SKY = [
    [0.00, 62, 17, 54, 0], [0.20, 62, 17, 54, 0], [0.38, 74, 19, 60, .74], [0.49, 152, 28, 80, 1],
    [0.58, 236, 72, 66, 1], [0.68, 255, 132, 58, 1], [0.77, 255, 196, 104, 1], [0.835, 250, 226, 196, 1],
    [0.885, 150, 194, 255, 1], [0.95, 62, 122, 250, 1], [1.00, 30, 78, 214, 1],
  ];
  const FLAME = [
    [0.00, 62, 17, 54, 0], [0.05, 70, 18, 58, 0], [0.17, 128, 24, 74, .62], [0.30, 226, 58, 68, .95],
    [0.45, 255, 122, 56, 1], [0.60, 255, 190, 98, 1], [0.72, 250, 226, 196, 1], [0.82, 150, 194, 255, 1],
    [1.00, 52, 112, 246, 1],
  ];
  // x, y, radius x, radius y, heat. "open" is the start screen; "work" keeps the middle dark for reading.
  const OPEN = [
    [1.04, 0.08, 0.24, 0.30, 0.99], [0.74, -0.08, 0.20, 0.15, 0.62], [1.05, 0.82, 0.15, 0.27, 0.84],
    [0.06, 1.06, 0.27, 0.23, 1.00], [0.50, 1.14, 0.25, 0.18, 0.80], [-0.02, 0.24, 0.12, 0.20, 0.78],
  ];
  const WORK = [
    [1.06, 0.16, 0.08, 0.23, 0.99], [0.84, -0.14, 0.18, 0.10, 0.52], [1.07, 0.72, 0.08, 0.25, 0.74],
    [0.04, 1.03, 0.19, 0.21, 1.02], [0.46, 1.17, 0.27, 0.14, 0.72], [-0.02, 0.26, 0.10, 0.19, 0.74],
  ];
  function table(stops) {
    const lut = new Uint8ClampedArray(1024 * 4);
    for (let i = 0; i < 1024; i++) {
      const v = i / 1023;
      let k = 1;
      while (k < stops.length - 1 && stops[k][0] < v) k++;
      const a = stops[k - 1], b = stops[k];
      let t = Math.min(1, Math.max(0, (v - a[0]) / (b[0] - a[0])));
      t = t * t * (3 - 2 * t);                  // hold each colour for a moment, then melt into the next
      for (let c = 0; c < 4; c++) lut[i * 4 + c] = (a[c + 1] + (b[c + 1] - a[c + 1]) * t) * (c === 3 ? 255 : 1);
    }
    return lut;
  }
  const flame = table(FLAME);

  let moving = true;                            // the "moving glows and flames" setting
  const still = () => !moving || matchMedia("(prefers-reduced-motion: reduce)").matches;
  const ease = t => t * t * (3 - 2 * t);
  const step01 = (a, b, x) => ease(Math.min(1, Math.max(0, (x - a) / (b - a))));

  /* ---------------------------------------------------------------- glows */
  const SHADER = `
    precision highp float;
    uniform vec2 size; uniform float dpr, flow, seed, lift;
    uniform vec4 blob[6]; uniform float hot[6];
    uniform vec4 wave[2];                       // x, y, how far it has travelled, strength
    uniform sampler2D sky;
    float hash(vec2 p) { vec3 q = fract(vec3(p.xyx) * .1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
    float soft(vec2 p) {                        // the same noise with rounded clumps instead of square dots
      vec2 i = floor(p), f = fract(p); f = f * f * (3. - 2. * f);
      return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y);
    }
    void main() {
      vec2 px = vec2(gl_FragCoord.x, size.y - gl_FragCoord.y), uv = px / size;
      float ratio = size.x / size.y, ring = 0.;
      for (int i = 0; i < 2; i++) {
        float d = distance(uv * vec2(ratio, 1.), wave[i].xy * vec2(ratio, 1.)) / ratio - wave[i].z;
        ring += wave[i].w * exp(-d * d / (d > 0. ? .006 : .032));       // sharp in front, long glow behind
      }
      // bend the coordinates so round blobs become coastlines
      float a = uv.x * 7.1 + flow * .9, b = uv.y * 5.3 - flow * .6;
      vec2 w = uv + vec2(.050 * sin(b * 1.7 + 1.3 * sin(a * .9)) + .018 * sin(b * 4.3 + a * 2.1),
                         .062 * sin(a * 1.3 + 1.1 * sin(b * 1.2)) + .022 * sin(a * 3.7 - b * 1.9));
      float heat = 0.;
      for (int i = 0; i < 6; i++) { vec2 d = (w - blob[i].xy) / blob[i].zw; heat += hot[i] * exp(-dot(d, d) * .9); }
      heat *= 1. + .035 * sin(a * 2.3 + b * 3.1) + lift + .5 * ring;
      heat += .30 * ring * smoothstep(.0, .22, heat);                   // lights up near the glows, not over the text
      // film grain: fine and rounded, two sizes mixed. It shifts the heat, so colours dissolve into each other
      // in speckles, and then lightens and darkens the result a little.
      vec2 g = px / max(1., dpr * .92) + seed;
      float fine = hash(floor(px) + seed) + hash(floor(px) + seed + 71.7) - 1.;
      float clump = soft(g * .83) + soft(g * .83 + 37.3) - 1.;
      float grain = fine * .5 + clump * .85;
      vec4 c = texture2D(sky, vec2(clamp(heat + grain * (.018 + .062 * smoothstep(.12, .5, heat) * (1. - .55 * smoothstep(.75, 1., heat))), 0., 1.), .5));
      float lum = dot(c.rgb, vec3(.3, .59, .11));
      c.rgb = clamp(c.rgb + grain * .17 * (lum * (1.35 - lum)) , 0., 1.);
      gl_FragColor = vec4(c.rgb * c.a, c.a);
    }`;
  let canvas, gl, at = {}, frame = 0, last = 0;
  const now = { work: 0 }, goal = { work: 0 };
  const glow = { flow: 0, seed: 3, waves: [] };

  function setup() {
    gl = canvas.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: false, powerPreference: "low-power" });
    if (!gl) { canvas.classList.add("plain"); return; }               // no graphics driver: a plain CSS gradient
    const prog = gl.createProgram();
    for (const [kind, src] of [[gl.VERTEX_SHADER, "attribute vec2 p; void main() { gl_Position = vec4(p, 0, 1); }"], [gl.FRAGMENT_SHADER, SHADER]]) {
      const s = gl.createShader(kind); gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS) && !gl.isContextLost()) console.error(gl.getShaderInfoLog(s));
      gl.attachShader(prog, s);
    }
    gl.linkProgram(prog); gl.useProgram(prog);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0); gl.bindAttribLocation(prog, 0, "p"); gl.vertexAttribPointer(gl.getAttribLocation(prog, "p"), 2, gl.FLOAT, false, 0, 0);
    gl.bindTexture(gl.TEXTURE_2D, gl.createTexture());
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1024, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(table(SKY).buffer));
    for (const k of [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER]) gl.texParameteri(gl.TEXTURE_2D, k, gl.LINEAR);
    for (const k of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, k, gl.CLAMP_TO_EDGE);
    at = {};
    for (const u of ["size", "dpr", "flow", "seed", "lift", "blob", "hot", "wave"]) at[u] = gl.getUniformLocation(prog, u);
  }

  function draw() {
    if (!gl || gl.isContextLost()) return;
    const mix = OPEN.map((o, i) => o.map((v, j) => v + (WORK[i][j] - v) * now.work)), waves = new Float32Array(8);
    let lift = 0;
    glow.waves.forEach((w, i) => {
      const p = w.age / w.life, power = step01(0, .08, p) * (1 - step01(.35, 1, p)) * w.power;
      waves.set([w.x, w.y, 1.25 * (1 - Math.pow(1 - p, 1.7)), power], i * 4); lift += .07 * power;
    });
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.uniform2f(at.size, canvas.width, canvas.height); gl.uniform1f(at.dpr, devicePixelRatio);
    gl.uniform1f(at.flow, glow.flow); gl.uniform1f(at.seed, glow.seed); gl.uniform1f(at.lift, lift);
    gl.uniform4fv(at.blob, mix.flatMap(b => b.slice(0, 4))); gl.uniform1fv(at.hot, mix.map(b => b[4])); gl.uniform4fv(at.wave, waves);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }

  function tick(t) {
    const dt = Math.min(.05, (t - last) / 1000 || .016); last = t;
    let busy = false;
    for (const k in goal) {
      const d = goal[k] - now[k];
      if (Math.abs(d) > .002) { now[k] += d * (1 - Math.exp(-dt * 3.6)); busy = true; } else now[k] = goal[k];
    }
    let push = Math.abs(goal.work - now.work) * .5;
    for (const w of glow.waves) { w.age += dt; const p = Math.min(1, w.age / w.life); push += w.power * step01(0, .12, p) * (1 - step01(.2, 1, p)); }
    glow.waves = glow.waves.filter(w => w.age < w.life);
    glow.flow += dt * .62 * push;                                       // the glows drift while a wave passes, and come to rest
    if (t - (glow.grained || 0) > 70) { glow.grained = t; glow.seed = Math.random() * 400; }    // about 14 grains a second, like film
    draw();
    frame = busy || glow.waves.length ? requestAnimationFrame(tick) : 0;
  }
  function run() { if (!frame) { last = performance.now(); frame = requestAnimationFrame(tick); } }

  function fit() {
    const k = Math.min(devicePixelRatio, 2), w = Math.round(canvas.clientWidth * k), h = Math.round(canvas.clientHeight * k);
    if (!w || !h || (canvas.width === w && canvas.height === h)) return;
    canvas.width = w; canvas.height = h; draw();
  }

  /* ----------------------------------------------------------- effort fire */
  let grainTile = null;
  function grain() {
    if (grainTile) return grainTile;
    const c = document.createElement("canvas"); c.width = c.height = 256;
    const x = c.getContext("2d"), d = x.createImageData(256, 256);
    for (let i = 0; i < d.data.length; i += 4) {
      const n = Math.random() + Math.random() - 1;                      // mostly faint, a few strong: finer than plain noise
      d.data[i] = d.data[i + 1] = d.data[i + 2] = n > 0 ? 255 : 0;
      d.data[i + 3] = Math.abs(n) * 84;
    }
    x.putImageData(d, 0, 0);
    return grainTile = c;
  }

  /* smooth random bumps, the raw material of the flames */
  const rnd = Float32Array.from({ length: 4096 }, Math.random);
  function noise(x, y) {
    const xi = Math.floor(x), yi = Math.floor(y);
    let a = x - xi, b = y - yi;
    a = a * a * (3 - 2 * a); b = b * b * (3 - 2 * b);
    const v = (i, j) => rnd[((i & 63) + (j & 63) * 64)];
    const top = v(xi, yi) + (v(xi + 1, yi) - v(xi, yi)) * a, low = v(xi, yi + 1) + (v(xi + 1, yi + 1) - v(xi, yi + 1)) * a;
    return top + (low - top) * b;
  }

  /* A pill on fire. Heat falls off with distance from the pill's edge: quickly to the sides and below,
     slowly upwards, with noise rising through it to split the flames into tongues. The hottest part,
     right at the edge, burns blue. Drawn at half size; one frame takes about a millisecond.

     `now` is how strongly it burns. It chases `goal`: the slider's position while that is held, then nothing. */
  class PillFire {
    constructor(canvas, pill) {
      this.canvas = canvas; this.pill = pill; this.held = false;
      this.goal = this.now = this.puff = this.t = this.frame = this.until = 0;
      this.small = document.createElement("canvas"); this.g = this.small.getContext("2d");
    }
    /* burn at a level (0 to 1). from: the level it comes from, so that turning it down shows the big fire sinking */
    set(level, from = 0) {
      if (still()) return;
      if (level > this.goal) this.puff = Math.min(1, this.puff + (level - this.goal) * 1.6);
      if (from > level && this.now < from * .7) { this.sink = level; this.goal = from; this.sinkAt = this.t + .2; }
      else { this.goal = level; if (this.sinkAt) this.sinkAt = 0; }
      this.until = this.t + .75;
      if (!this.frame) { this.last = performance.now(); this.frame = requestAnimationFrame(t => this.step(t)); }
    }
    hold(on) { this.held = on; if (!on) this.until = this.t + .45; }
    step(time) {
      const dt = Math.min(.05, Math.max(0, (time - this.last) / 1000)); this.last = time;
      this.t += dt; this.puff *= Math.exp(-dt * 2.2);
      if (this.sinkAt && this.t > this.sinkAt) { this.goal = this.sink; this.sinkAt = 0; }
      const goal = this.held || this.t < this.until ? this.goal : 0;
      const rate = goal > this.now ? 7 : this.held || goal ? 3.4 : 1.9;                 // catches quickly, dies slowly
      this.now += (goal - this.now) * (1 - Math.exp(-dt * rate));
      if (!goal) this.now = Math.max(0, this.now - dt * .035);                          // so the very end arrives too
      const alive = this.held || goal > 0 || this.now > .002;
      if (!alive) this.now = 0;
      this.draw();
      this.frame = alive ? requestAnimationFrame(t => this.step(t)) : 0;
    }
    draw() {
      const c = this.canvas, cw = c.clientWidth, ch = c.clientHeight, t = this.t, g = c.getContext("2d");
      if (!cw) return;
      if (c.width !== cw || c.height !== ch) { c.width = cw; c.height = ch; }
      g.globalCompositeOperation = "source-over";
      g.clearRect(0, 0, cw, ch);
      if (this.now <= .002) return;
      const w = cw >> 1, h = ch >> 1;
      if (this.small.width !== w || this.small.height !== h || !this.img) { this.small.width = w; this.small.height = h; this.img = this.g.createImageData(w, h); }
      const px = this.img.data, box = this.pill.getBoundingClientRect(), pos = c.getBoundingClientRect();
      const rad = box.height / 2, left = box.left - pos.left + rad, right = box.right - pos.left - rad, mid = box.top - pos.top + rad;
      // Heat, height and reach all go to nothing together, so the last of it cools through red and plum and is gone.
      const life = Math.sqrt(step01(0, .3, this.now)), tall = 27 * this.now * (1 + this.puff * 1.2) + 3 * life;
      const hot = (.36 + .72 * this.now) * life;
      for (let y = 0, p = 0; y < h; y++) for (let x = 0; x < w; x++, p += 4) {
        const Y = y * 2 + 1, rise = Math.max(0, mid - rad - Y);
        const X = x * 2 + 1 + (noise(x * .09 + 7, Y * .05 + t * 2.6) - .5) * Math.min(16, rise * .9);
        const dx = X < left ? left - X : X > right ? X - right : 0, dy = Y - mid, len = Math.hypot(dx, dy) || 1;
        const up = dy < 0 ? Math.pow(-dy / len, 1.4) : 0;
        const lick = .25 + 1.25 * Math.pow(noise(X * .085, t * 1.5), 1.6) + .35 * noise(X * .21 + 31, t * 2.7);
        const reach = 1.5 + 1.5 * life + 5 * this.now + up * tall * lick;
        const tear = (noise(X * .13 + 11, Y * .085 + t * 5) - .42) * .8 * Math.min(1, rise / (tall * .5 + 1));
        const heat = Math.min(1, Math.max(0, (1 - Math.max(0, len - rad) / reach - tear) * hot)) * Math.min(1, Y / 12, x / 7, (w - x) / 7);
        const i = ((heat * 1023) | 0) * 4;
        px[p] = flame[i]; px[p + 1] = flame[i + 1]; px[p + 2] = flame[i + 2]; px[p + 3] = flame[i + 3];
      }
      this.g.putImageData(this.img, 0, 0);
      g.imageSmoothingEnabled = true; g.imageSmoothingQuality = "high";
      g.drawImage(this.small, 0, 0, cw, ch);
      g.globalCompositeOperation = "source-atop";                                       // grain only where there is fire
      g.fillStyle = g.createPattern(grain(), "repeat");
      g.fillRect(0, 0, cw, ch);
    }
  }

  return {
    PillFire,
    start() {
      canvas = document.querySelector("#art");
      canvas.addEventListener("webglcontextlost", e => e.preventDefault());             // happens when the graphics driver restarts
      canvas.addEventListener("webglcontextrestored", () => { setup(); draw(); });
      setup(); fit();
      new ResizeObserver(fit).observe(canvas);
    },
    motion(on) { moving = on; },
    /* work: 0 on the start screen, 1 in a session */
    set(changes) {
      Object.assign(goal, changes);
      if (still()) { Object.assign(now, goal); draw(); } else run();
    },
    /* a wave of light through the glows, starting at an element */
    wave(from, power = 1) {
      if (still() || glow.waves.length > 1) return;
      const r = from.getBoundingClientRect();
      glow.waves.push({ x: (r.left + r.width / 2) / innerWidth, y: (r.top + r.height / 2) / innerHeight, age: 0, life: 2.6, power });
      run();
    },
  };
})();
