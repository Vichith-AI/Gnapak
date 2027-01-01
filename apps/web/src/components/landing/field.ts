/**
 * The landing page's particle field. One cloud of points takes a new shape for each part of the
 * story. Every shape is worked out once on the CPU; the graphics card does all the movement.
 */

export const SCENES = ["mark", "dust", "records", "ask", "handover", "word"] as const;
const ASK = 3;
/** Which record comes forward for each question. The last question has no answer. */
export const RECORDS = ["Hosted in Oslo", "Prices are in cents", "Who can cancel", "Restore a backup", "Double booking"];

type Shape = { pos: Float32Array; col: Uint8Array };
type Dot = { x: number; y: number; r: number; g: number; b: number; a: number };
type RGB = [number, number, number];

const INK: RGB = [245, 246, 245];
const TEAL: RGB = [53, 199, 178];
const GREY: RGB = [134, 141, 143];
const TELUGU = "జ్ఞాపకం";

const VERTEX = `
precision highp float;
attribute vec3 aFrom; attribute vec3 aTo;
attribute vec4 aFromCol; attribute vec4 aToCol;
attribute float aSeed; attribute float aFlow;
uniform float uT, uTime, uDpr, uYaw, uPitch, uUnit, uStill;
uniform vec2 uSize, uCentre, uMouse, uFlowing;
varying vec4 vCol;

vec3 stream(float u) {
  float s = fract(u + uTime * 0.07);
  float lift = sin(s * 3.14159);
  float spread = (fract(aSeed * 91.7) - 0.5) * (0.06 + 0.2 * lift);
  return vec3(mix(-1.05, 1.05, s), 0.12 + lift * 0.5 + spread, spread * 1.5);
}

void main() {
  vec3 a = aFrom; vec3 b = aTo;
  if (aFlow >= 0.0) {
    if (uFlowing.x > 0.5) a = stream(aFlow);
    if (uFlowing.y > 0.5) b = stream(aFlow);
  }
  // Points leave one after another, the lowest first, so a shape crumbles instead of sliding
  float wait = clamp(aSeed * 0.55 + (a.y + 1.0) * 0.2, 0.0, 0.9);
  float t = clamp((uT * 1.9 - wait) / 1.0, 0.0, 1.0);
  t = t * t * (3.0 - 2.0 * t);
  vec3 p = mix(a, b, t);

  float loose = sin(t * 3.14159) * uStill;
  float k = aSeed * 40.0;
  p += loose * 0.34 * vec3(sin(k + p.y * 3.0), cos(k * 1.7 + p.x * 2.0), sin(k * 2.3));
  p += uStill * 0.006 * vec3(sin(uTime * 1.3 + k), cos(uTime * 1.1 + k * 2.0), 0.0);

  float cy = cos(uYaw), sy = sin(uYaw), cx = cos(uPitch), sx = sin(uPitch);
  p = vec3(p.x * cy + p.z * sy, p.y, p.z * cy - p.x * sy);
  p = vec3(p.x, p.y * cx - p.z * sx, p.z * cx + p.y * sx);

  float near = 3.4 / max(3.4 - p.z, 0.6);
  vec2 px = uCentre + p.xy * near * uUnit;

  // The pointer pushes memory aside; it always comes back
  vec2 away = px - uMouse;
  float d = length(away);
  px += uStill * normalize(away + 0.001) * 70.0 * exp(-d * d / 9000.0);

  gl_Position = vec4(px / uSize * 2.0, 0.0, 1.0);
  gl_PointSize = uDpr * (1.5 + aSeed * 1.1) * clamp(near, 0.6, 2.4);
  vCol = mix(aFromCol, aToCol, t);
}`;

const FRAGMENT = `
precision mediump float;
varying vec4 vCol;
void main() {
  float r = length(gl_PointCoord - 0.5);
  float a = vCol.a * smoothstep(0.5, 0.34, r);
  gl_FragColor = vec4(vCol.rgb * a, a);
}`;

/** Draw something, then read back where the ink went. */
function trace(w: number, h: number, draw: (c: CanvasRenderingContext2D) => void, step = 1): Dot[] {
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const c = canvas.getContext("2d", { willReadFrequently: true })!;
  draw(c);
  const { data } = c.getImageData(0, 0, w, h);
  const dots: Dot[] = [];
  const unit = Math.max(w, h) / 2;
  for (let y = 0; y < h; y += step)
    for (let x = 0; x < w; x += step) {
      const i = (y * w + x) * 4;
      if (data[i + 3] > 110)
        dots.push({ x: (x - w / 2) / unit, y: (h / 2 - y) / unit, r: data[i], g: data[i + 1], b: data[i + 2], a: 255 });
    }
  return dots;
}

const pick = <T,>(list: T[]) => list[(Math.random() * list.length) | 0];
const spread = (n: number) => (Math.random() - 0.5) * n;

function shape(n: number, at: (i: number) => [number, number, number, RGB, number]): Shape {
  const pos = new Float32Array(n * 3);
  const col = new Uint8Array(n * 4);
  for (let i = 0; i < n; i++) {
    const [x, y, z, c, a] = at(i);
    pos.set([x, y, z], i * 3);
    col.set([c[0], c[1], c[2], a * 255], i * 4);
  }
  return { pos, col };
}

const SHEET_W = 440;
const SHEET_H = 320;
/** How much of a record shows above the one in front of it: just its title. */
const TAB = 76;

/** One saved record as points: an edge, a title you can read, and lines of text. */
function sheet(title: string): Dot[][] {
  const w = SHEET_W;
  const h = SHEET_H;
  const heading = trace(w, h, (c) => {
    c.fillStyle = "#fff";
    c.font = "700 36px Syne, sans-serif";
    c.fillText(title, 28, 54, w - 56);
  });
  const body = trace(w, h, (c) => {
    c.fillStyle = "#fff";
    for (let y = 104; y < h - 34; y += 32) {
      const end = y > h - 66 ? w * 0.5 : w - 34 - Math.random() * 60;
      for (let x = 28; x < end; ) {
        const word = 18 + Math.random() * 54;
        c.fillRect(x, y, Math.min(word, end - x), 7);
        x += word + 11;
      }
    }
  });
  const edge = trace(w, h, (c) => {
    c.strokeStyle = "#fff";
    c.lineWidth = 2;
    c.beginPath();
    c.roundRect(2, 2, w - 4, h - 4, 26);
    c.stroke();
  });
  return [heading, body, edge];
}

const BUBBLE = "M150 262V215L112 196Q96 188 96 170V112Q96 86 120 96L196 128Q214 136 214 156V232Q214 252 196 262Z";
const STAR = "M152 130Q155 156 180 160Q155 164 152 190Q149 164 124 160Q149 156 152 130Z";

async function shapes(n: number): Promise<{ scenes: Shape[]; asks: Shape[]; flow: Float32Array }> {
  const logo = new Image();
  logo.src = "/logo.png";
  await Promise.all([
    logo.decode(),
    document.fonts.load("700 44px Syne").catch(() => null),
    document.fonts.load("400 200px Ramabhadra", TELUGU).catch(() => null),
  ]);

  const markDots = trace(300, 300, (c) => c.drawImage(logo, 0, 0, 300, 300));
  const mark = shape(n, () => {
    const d = pick(markDots);
    const lift = (v: number) => Math.min(255, v * 1.15 + 34);
    // The left bubble sits in front, the right one behind
    return [d.x * 1.05, d.y * 1.05, -d.x * 0.5 + spread(0.1), [lift(d.r), lift(d.g), lift(d.b)], 0.95];
  });

  const dust = shape(n, () => {
    const x = spread(7);
    const z = -2 + Math.random() * 3;
    const ridge = 0.05 * Math.sin(x * 2.1) + 0.03 * Math.sin(x * 5.3 + z * 3);
    const drifting = Math.random() < 0.05;
    return [x, drifting ? -0.8 + Math.random() * 1.5 : -0.86 + ridge + Math.random() ** 3 * 0.12, z, GREY, drifting ? 0.5 : 0.45 + Math.random() * 0.45];
  });

  // A drawer of records: every title shows above the one in front of it, and the answer stands at the front
  const sheets = RECORDS.map(sheet);
  const unit = SHEET_W / 2;
  const top = SHEET_H / 2 / unit;
  const visible = top - TAB / unit;
  const drawer = (chosen: number, dim: number) => {
    const order = [...RECORDS.keys()].filter((r) => r !== chosen);
    if (chosen < 0) order.pop();
    return shape(n, (i) => {
      const roll = (i % 97) / 97;
      const front = i % 9 < 4;
      const place = front ? order.length : i % order.length;
      const record = front ? chosen : order[place];
      let part = roll < 0.5 ? 0 : roll < 0.86 ? 1 : 2;
      if (record < 0) part = 2; // nothing saved: the front sheet is blank
      if (!front && part === 1) part = 0;
      let d = pick(sheets[Math.max(record, 0)][part]);
      while (!front && d.y < visible) d = pick(sheets[record][part]);
      const back = order.length - place;
      const c: RGB = part === 0 ? (front ? TEAL : INK) : part === 1 ? [190, 194, 195] : front ? [150, 157, 159] : [96, 103, 105];
      const a = front ? (part === 1 ? 0.75 : 1) : dim * (1 - back * 0.1);
      return [d.x, d.y - 0.68 + back * (TAB / unit) * 1.04 + (front ? -0.05 : 0), -back * 0.16 + (front ? 0.14 : 0), c, a];
    });
  };
  const records = drawer(RECORDS.length - 1, 0.95);
  const asks = [...RECORDS.keys(), -1].map((chosen) => drawer(chosen, 0.5));

  const bubble = new Path2D(BUBBLE);
  const star = new Path2D(STAR);
  const inBox = (c: CanvasRenderingContext2D) => {
    c.scale(1.6, 1.6);
    c.translate(-65, -84);
    c.lineWidth = 2.5;
    c.strokeStyle = c.fillStyle = "#fff";
  };
  const hollow = trace(300, 300, (c) => (inBox(c), c.stroke(bubble)));
  const full = trace(300, 300, (c) => {
    inBox(c);
    c.fill(bubble);
    c.globalCompositeOperation = "destination-out";
    c.fill(star);
  });
  const spark = trace(300, 300, (c) => (inBox(c), c.fill(star)));
  const flow = new Float32Array(n).fill(-1);
  for (let i = 0; i < n; i++) if (i % 5 === 0) flow[i] = Math.random();
  const handover = shape(n, (i) => {
    if (flow[i] >= 0) return [0, 0, 0, TEAL, 0.9];
    if (i % 5 === 1) {
      const d = pick(hollow);
      return [d.x * 0.8 - 1.55, d.y * 0.8, spread(0.08), GREY, 0.8];
    }
    const lit = i % 5 === 2 && i % 2 === 0;
    const d = pick(lit ? spark : full);
    return [d.x * 0.8 + 1.55, d.y * 0.8, lit ? 0.12 : spread(0.14), lit ? INK : TEAL, lit ? 1 : 0.62];
  });

  const letters = trace(900, 420, (c) => {
    c.fillStyle = "#fff";
    c.textAlign = "center";
    c.textBaseline = "middle";
    c.font = '400 250px Ramabhadra, "Noto Sans Telugu", "Nirmala UI", "Telugu Sangam MN", sans-serif';
    c.fillText(TELUGU, 450, 210, 860);
  }, 2);
  const word = shape(n, () => {
    const d = pick(letters);
    return [d.x * 1.05, d.y * 1.05, spread(0.12), Math.random() < 0.16 ? TEAL : INK, 0.9];
  });

  return { scenes: [mark, dust, records, asks[0], handover, word], asks, flow };
}

/** Where each shape sits, in pixels from the middle of the screen, and how big one unit is. */
function layout(scene: number, w: number, h: number): [number, number, number] {
  const wide = w >= 768;
  const above = Math.min(w * 0.3, h * 0.095); // on a phone the drawer stands right above the questions, which need 536 pixels
  switch (scene) {
    case 0: return wide ? [w * 0.26, h * 0.06, Math.min(h * 0.45, w * 0.27)] : [0, h * 0.2, Math.min(w * 0.46, h * 0.25)];
    case 1: return [0, 0, h * 0.5];
    case 2: return wide ? [w * 0.25, 0, Math.min(h * 0.31, w * 0.2)] : [0, h * 0.19, Math.min(w * 0.4, h * 0.17)];
    case ASK: return wide ? [w * 0.25, 0, Math.min(h * 0.31, w * 0.2)] : [0, 536 - h / 2 + above * 1.55, above];
    case 4: return wide ? [0, h * 0.2, Math.min(h * 0.24, w * 0.17)] : [0, h * 0.24, w * 0.185];
    default: return wide ? [0, h * 0.14, Math.min(h * 0.62, w * 0.36)] : [0, h * 0.17, w * 0.46];
  }
}
const SWAY = [0.3, 0.12, 0.16, 0.1, 0.12, 0.14];

export type Field = { scroll: (p: number) => void; ask: (record: number) => void; run: (on: boolean) => void; stop: () => void };

export async function createField(canvas: HTMLCanvasElement, calm: boolean): Promise<Field | null> {
  const gl = canvas.getContext("webgl", { alpha: true, antialias: false, powerPreference: "low-power" });
  if (!gl) return null;
  const small = Math.min(window.innerWidth, window.innerHeight) < 700;
  const n = small ? 16000 : 36000;
  const { scenes, asks, flow } = await shapes(n);

  const program = gl.createProgram()!;
  for (const [type, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]] as const) {
    const s = gl.createShader(type)!;
    gl.shaderSource(s, source);
    gl.compileShader(s);
    gl.attachShader(program, s);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return null;
  gl.useProgram(program);
  gl.enable(gl.BLEND);
  gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);

  const upload = (data: Float32Array | Uint8Array) => {
    const buffer = gl.createBuffer()!;
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW);
    return buffer;
  };
  const load = (s: Shape) => ({ pos: upload(s.pos), col: upload(s.col) });
  const loaded = scenes.map(load);
  const loadedAsks = asks.map(load);
  const seeds = upload(Float32Array.from({ length: n }, () => Math.random()));
  const flows = upload(flow);
  const bind = (name: string, buffer: WebGLBuffer, size: number, type: number = gl.FLOAT) => {
    const at = gl.getAttribLocation(program, name);
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.enableVertexAttribArray(at);
    gl.vertexAttribPointer(at, size, type, type === gl.UNSIGNED_BYTE, 0, 0);
  };
  bind("aSeed", seeds, 1);
  bind("aFlow", flows, 1);
  const u = Object.fromEntries(
    ["uT", "uTime", "uDpr", "uYaw", "uPitch", "uUnit", "uStill", "uSize", "uCentre", "uMouse", "uFlowing"].map((k) => [k, gl.getUniformLocation(program, k)])
  );

  let progress = 0;
  let current = 0;
  let previous = 0;
  let swap = 1;
  let arrival = calm ? 1 : 0;
  let running = true;
  let frame = 0;
  let last = performance.now();
  let clock = 0;
  const mouse = { x: 1e5, y: 1e5, tx: 1e5, ty: 1e5 };
  let size = [0, 0, 1];

  const resize = () => {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    size = [canvas.clientWidth, canvas.clientHeight, dpr];
    canvas.width = size[0] * dpr;
    canvas.height = size[1] * dpr;
    gl.viewport(0, 0, canvas.width, canvas.height);
    draw(); // a new size wipes the canvas
  };
  const onMove = (e: PointerEvent) => {
    if (e.pointerType !== "mouse") return;
    mouse.tx = e.clientX - size[0] / 2;
    mouse.ty = size[1] / 2 - e.clientY;
    if (mouse.x > 1e4) [mouse.x, mouse.y] = [mouse.tx, mouse.ty];
  };

  function draw() {
    let scene = Math.min(Math.floor(progress), SCENES.length - 1);
    let t = progress - scene;
    if (calm) {
      scene = Math.round(progress);
      t = 0;
    }
    let next = Math.min(scene + 1, SCENES.length - 1);
    let from = scene === ASK ? loadedAsks[current] : loaded[scene];
    let to = next === ASK ? loadedAsks[current] : loaded[next];
    if (arrival < 1 && scene === 0) {
      // The page opens with the mark rising out of the dust
      [from, to, t, next] = [loaded[1], loaded[0], arrival, 0];
    } else if (scene === ASK && t === 0 && swap < 1) {
      [from, to, t, next] = [loadedAsks[previous], loadedAsks[current], swap, ASK];
    }
    bind("aFrom", from.pos, 3);
    bind("aFromCol", from.col, 4, gl!.UNSIGNED_BYTE);
    bind("aTo", to.pos, 3);
    bind("aToCol", to.col, 4, gl!.UNSIGNED_BYTE);

    const [w, h, dpr] = size;
    const ease = t * t * (3 - 2 * t);
    const a = layout(scene, w, h);
    const b = layout(next, w, h);
    const at = a.map((v, i) => v + (b[i] - v) * ease);
    const sway = calm ? 0 : SWAY[scene] + (SWAY[next] - SWAY[scene]) * ease;
    const lean = calm || mouse.x > 1e4 ? [0, 0] : [mouse.x / w, mouse.y / h];
    gl!.uniform1f(u.uT, t);
    gl!.uniform1f(u.uTime, clock);
    gl!.uniform1f(u.uDpr, dpr);
    gl!.uniform1f(u.uYaw, Math.sin(clock * 0.35) * sway + lean[0] * sway);
    gl!.uniform1f(u.uPitch, Math.cos(clock * 0.27) * sway * 0.3 - lean[1] * sway * 0.6);
    gl!.uniform1f(u.uUnit, at[2]);
    gl!.uniform1f(u.uStill, calm ? 0 : 1);
    gl!.uniform2f(u.uSize, w, h);
    gl!.uniform2f(u.uCentre, at[0], at[1]);
    gl!.uniform2f(u.uMouse, mouse.x, mouse.y);
    gl!.uniform2f(u.uFlowing, scene === 4 ? 1 : 0, next === 4 ? 1 : 0);
    gl!.clearColor(0, 0, 0, 0);
    gl!.clear(gl!.COLOR_BUFFER_BIT);
    gl!.drawArrays(gl!.POINTS, 0, n);
  }

  function tick(now: number) {
    frame = 0;
    const step = Math.min((now - last) / 1000, 0.05);
    last = now;
    clock += step;
    arrival = Math.min(1, arrival + step / 2.4);
    swap = Math.min(1, swap + step / 1.1);
    mouse.x += (mouse.tx - mouse.x) * 0.14;
    mouse.y += (mouse.ty - mouse.y) * 0.14;
    draw();
    if (running) frame = requestAnimationFrame(tick);
  }

  const watch = new ResizeObserver(resize);
  watch.observe(canvas);
  resize();
  if (!calm) {
    window.addEventListener("pointermove", onMove, { passive: true });
    frame = requestAnimationFrame(tick);
  }

  return {
    scroll(p) {
      progress = Math.max(0, Math.min(p, SCENES.length - 1));
      if (calm) draw();
    },
    ask(record) {
      const chosen = record < 0 ? asks.length - 1 : record;
      if (chosen === current) return;
      previous = current;
      current = chosen;
      swap = 0;
      if (calm) draw();
    },
    run(on) {
      if (calm || on === running) return;
      running = on;
      last = performance.now();
      if (on && !frame) frame = requestAnimationFrame(tick);
    },
    stop() {
      running = false;
      cancelAnimationFrame(frame);
      watch.disconnect();
      window.removeEventListener("pointermove", onMove);
    },
  };
}
