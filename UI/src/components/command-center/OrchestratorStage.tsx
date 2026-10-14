import { useEffect, useMemo, useRef, useState } from "react";
import type { AgentState, AgentStatus, CoreState } from "@/lib/agents/types";
import { RING_ORDER, colorFor } from "./agent-colors";
import { getAgentIcon } from "./agent-icons";
import { STATUS_META, isBusy } from "./status";

/** Orb centre and the ellipse the agents sit on, as fractions of the stage. */
const CX = 0.5;
const CY = 0.47;

/** Below this stage width the labels drop under the hexagons. */
const WIDE = 760;
/** The arcs span ±SPAN around the horizontal axis. */
const SPAN = (56 * Math.PI) / 180;

/**
 * Two arcs flanking the orb — half the agents each side — so the whole stage
 * width is used. Wide stages put labels beside the hexagons (outer side);
 * narrow ones pull the arcs in and put labels underneath.
 */
function layout(w: number, h: number) {
  const cx = w * CX;
  const cy = h * CY;
  const wide = w >= WIDE;
  const rx = Math.max(60, wide ? w / 2 - 158 : w / 2 - 38);
  const ry = Math.max(60, (Math.min(cy, h - cy) - (wide ? 52 : 62)) / Math.sin(SPAN));
  return { cx, cy, rx, ry, wide };
}

function ringPoint(i: number, n: number, w: number, h: number) {
  const { cx, cy, rx, ry, wide } = layout(w, h);
  const half = Math.ceil(n / 2);
  const left = i < half;
  const rows = left ? half : n - half;
  const j = left ? i : i - half;
  const a = rows <= 1 ? 0 : -SPAN + (j * 2 * SPAN) / (rows - 1);
  return {
    x: cx + (left ? -1 : 1) * rx * Math.cos(a),
    y: cy + ry * Math.sin(a),
    left,
    wide,
  };
}

/** Agents on the taller (left) arc; gaps between them set the node size. */
const ARC_ROWS = Math.max(2, Math.ceil(RING_ORDER.length / 2));

/** Nodes shrink so vertically adjacent ones never touch. */
function nodeScale(w: number, h: number) {
  const { ry, wide } = layout(w, h);
  const gap = (2 * ry * Math.sin(SPAN)) / (ARC_ROWS - 1);
  return Math.max(0.62, Math.min(1.08, gap / (wide ? 96 : 100)));
}

/** Agents in ring order; anything the layout doesn't know about is appended. */
function orderAgents(agents: AgentState[]) {
  const known = RING_ORDER.map((id) => agents.find((a) => a.id === id)).filter(
    (a): a is AgentState => !!a,
  );
  const rest = agents.filter((a) => !RING_ORDER.includes(a.id));
  return [...known, ...rest];
}

const ENERGY: Record<CoreState, number> = {
  idle: 0.38,
  listening: 0.7,
  thinking: 0.85,
  executing: 1,
  complete: 0.6,
  error: 0.7,
};

interface Node {
  id: string;
  status: AgentStatus;
  h: number;
  s: number;
  i: number;
  n: number;
}
interface Spark {
  x: number;
  y: number;
  vx: number;
  vy: number;
  age: number;
  life: number;
  h: number;
  s: number;
}
interface Fx {
  prev: AgentStatus;
  glow: number;
  burstAt: number;
  returnAt: number;
  errorAt: number;
}

const rand = (a: number, b: number) => a + Math.random() * (b - a);
const easeOut = (u: number) => 1 - (1 - u) ** 3;

/**
 * The orchestrator: a particle orb at the centre, agents on a ring around it.
 *
 * Everything that moves is drawn on one canvas so the orb, the connection
 * beams and the sparks share a single clock. The agent nodes themselves are
 * real buttons layered on top (clickable, focusable, screen-reader labelled),
 * positioned with the same fractions the canvas uses.
 *
 * "Drive effect": when an agent starts working, the orb fires a shockwave and
 * a fan of streaks toward it, its beam lights in the agent's own colour with
 * energy packets flowing out, and sparks stream along the beam until it
 * finishes — at which point a result pulse travels back into the core.
 */
export function OrchestratorStage({
  agents,
  core,
  level,
  phase,
  selectedId,
  onSelect,
}: {
  agents: AgentState[];
  core: CoreState;
  level: number;
  phase: string;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const boxRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  const k = nodeScale(size.w || 700, size.h || 560);
  const ordered = useMemo(() => orderAgents(agents), [agents]);

  const nodesRef = useRef<Node[]>([]);
  const coreRef = useRef(core);
  const levelRef = useRef(level);

  useEffect(() => {
    nodesRef.current = ordered.map((a, i) => {
      const c = colorFor(a.id);
      return { id: a.id, status: a.status, h: c.h, s: c.s, i, n: ordered.length };
    });
  }, [ordered]);
  useEffect(() => {
    const el = boxRef.current;
    if (!el) return;
    const measure = () => {
      const r = el.getBoundingClientRect();
      const w = Math.round(r.width);
      const h = Math.round(r.height);
      setSize((prev) => (prev.w === w && prev.h === h ? prev : { w, h }));
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  useEffect(() => {
    coreRef.current = core;
  }, [core]);
  useEffect(() => {
    levelRef.current = level;
  }, [level]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    let w = 0;
    let h = 0;

    const resize = () => {
      const r = canvas.getBoundingClientRect();
      w = r.width;
      h = r.height;
      canvas.width = Math.max(1, Math.round(w * dpr));
      canvas.height = Math.max(1, Math.round(h * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(canvas);

    // ---- static geometry ---------------------------------------------------
    // Shell: Fibonacci sphere so points are evenly spread, not clumped at poles.
    const SHELL = 1500;
    const shell: { x: number; y: number; z: number; s: number }[] = [];
    for (let i = 0; i < SHELL; i++) {
      const y = 1 - (i / (SHELL - 1)) * 2;
      const r = Math.sqrt(1 - y * y);
      const th = i * 2.399963;
      shell.push({ x: Math.cos(th) * r, y, z: Math.sin(th) * r, s: rand(0.5, 1.5) });
    }
    // Core: a dense, bright cloud biased toward the centre.
    const cloud: { x: number; y: number; z: number; p: number }[] = [];
    for (let i = 0; i < 520; i++) {
      const th = rand(0, Math.PI * 2);
      const ph = Math.acos(rand(-1, 1));
      const rr = 0.5 * Math.random() ** 1.6;
      cloud.push({
        x: rr * Math.sin(ph) * Math.cos(th),
        y: rr * Math.cos(ph),
        z: rr * Math.sin(ph) * Math.sin(th),
        p: rand(0, 6.28),
      });
    }
    // Spokes: the fine filaments that give the orb its dandelion rim.
    const spokes: { x: number; y: number; z: number; len: number; a: number }[] = [];
    for (let i = 0; i < 130; i++) {
      const th = rand(0, Math.PI * 2);
      const ph = Math.acos(rand(-1, 1));
      spokes.push({
        x: Math.sin(ph) * Math.cos(th),
        y: Math.cos(ph),
        z: Math.sin(ph) * Math.sin(th),
        len: rand(0.06, 0.34),
        a: rand(0.12, 0.42),
      });
    }
    const rings = [
      { r: 1.5, tx: 1.18, rz: 0.35, sp: 0.55, n: 7 },
      { r: 1.78, tx: 0.5, rz: -0.95, sp: -0.42, n: 6 },
      { r: 2.06, tx: 1.36, rz: 1.75, sp: 0.32, n: 5 },
    ];

    // ---- dynamic state -----------------------------------------------------
    let t = 0;
    let last = performance.now();
    let raf = 0;
    let amp = 0;
    let hue = 214;
    const sparks: Spark[] = [];
    const fx = new Map<string, Fx>();

    const draw = (now: number) => {
      const dt = reduce ? 0 : Math.min(0.05, (now - last) / 1000);
      last = now;
      t += dt;

      const st = coreRef.current;
      const energy = ENERGY[st];
      const nodes = nodesRef.current;

      const targetHue = st === "error" ? 28 : st === "complete" ? 158 : 214;
      hue += (targetHue - hue) * Math.min(1, dt * 3);

      const reported = levelRef.current;
      const targetAmp =
        reported > 0.001
          ? reported
          : (0.4 + 0.6 * Math.abs(Math.sin(t * 1.6))) * (st === "listening" ? 0.7 : 0.18 * energy);
      amp += (targetAmp - amp) * Math.min(1, dt * 7);

      ctx.clearRect(0, 0, w, h);
      const { cx, cy, rx: armX, wide } = layout(w, h);
      const nodeR = 36 * nodeScale(w, h);
      // Leave a real stretch of beam between orb and agents.
      const baseR = Math.max(34, Math.min(Math.min(w, h) * 0.22, (armX - nodeR - (wide ? 120 : 62)) * 0.95));
      const R = baseR * (1 + amp * 0.05 + Math.sin(t * 1.4) * 0.012);
      const coreH = hue - 22;
      const col = (l: number, a: number, dh = 0, s = 100) => `hsla(${hue + dh} ${s}% ${l}% / ${a})`;

      // per-agent effect bookkeeping ---------------------------------------
      let anyBusy = false;
      nodes.forEach((n, i) => {
        let f = fx.get(n.id);
        if (!f) {
          f = { prev: n.status, glow: 0, burstAt: -9, returnAt: -9, errorAt: -9 };
          fx.set(n.id, f);
        }
        const busy = isBusy(n.status);
        if (busy && !isBusy(f.prev)) f.burstAt = t;
        if (n.status === "complete" && f.prev !== "complete") f.returnAt = t;
        if (n.status === "error" && f.prev !== "error") f.errorAt = t;
        f.prev = n.status;
        f.glow += ((busy ? 1 : 0) - f.glow) * Math.min(1, dt * 5);
        if (busy) anyBusy = true;
        void i;
      });

      const proj = (x: number, y: number, z: number, scale = R) => {
        const f = 1 / (1 - z * 0.16);
        return { px: cx + x * scale * f, py: cy + y * scale * f, f, z };
      };

      // ---- sphere volume (opaque-ish so the beam reads as behind it) -------
      ctx.globalCompositeOperation = "source-over";
      {
        const g = ctx.createRadialGradient(cx, cy, R * 0.1, cx, cy, R);
        g.addColorStop(0, "hsla(225 70% 5% / 0.78)");
        g.addColorStop(0.75, "hsla(225 70% 6% / 0.55)");
        g.addColorStop(1, col(46, 0.22));
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(cx, cy, R, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.globalCompositeOperation = "lighter";
      {
        // Outer halo.
        const g = ctx.createRadialGradient(cx, cy, R * 0.85, cx, cy, R * 1.75);
        g.addColorStop(0, col(55, 0.22 * (0.4 + energy * 0.6)));
        g.addColorStop(1, col(50, 0));
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(cx, cy, R * 1.75, 0, Math.PI * 2);
        ctx.fill();
      }

      // ---- connection beams ------------------------------------------------
      nodes.forEach((n, i) => {
        const f = fx.get(n.id);
        if (!f) return;
        const np = ringPoint(n.i, n.n, w, h);
        const nx = np.x;
        const ny = np.y;
        const dx = nx - cx;
        const dy = ny - cy;
        const len = Math.hypot(dx, dy) || 1;
        const ux = dx / len;
        const uy = dy / len;
        const sx = cx + ux * R * 0.93;
        const sy = cy + uy * R * 0.93;
        const off = 36 * nodeScale(w, h);
        const ex = nx - ux * off;
        const ey = ny - uy * off;
        const bend = (i % 2 ? 1 : -1) * len * 0.09;
        const qx = (sx + ex) / 2 - uy * bend;
        const qy = (sy + ey) / 2 + ux * bend;
        const at = (u: number) => {
          const v = 1 - u;
          return {
            x: v * v * sx + 2 * v * u * qx + u * u * ex,
            y: v * v * sy + 2 * v * u * qy + u * u * ey,
          };
        };

        const nh = n.h;
        const ns = n.s;
        const ac = (l: number, a: number) => `hsla(${nh} ${ns}% ${l}% / ${a})`;

        // Base link: always faintly alive so the network reads as connected.
        ctx.beginPath();
        ctx.moveTo(sx, sy);
        ctx.quadraticCurveTo(qx, qy, ex, ey);
        ctx.lineWidth = 1;
        ctx.strokeStyle = col(62, 0.2);
        ctx.setLineDash([2, 7]);
        ctx.lineDashOffset = -t * 10;
        ctx.stroke();
        ctx.setLineDash([]);

        // Endpoint dot where the beam meets the orb.
        ctx.fillStyle = col(75, 0.55);
        ctx.beginPath();
        ctx.arc(sx, sy, 1.8, 0, Math.PI * 2);
        ctx.fill();

        const g = f.glow;
        if (g > 0.02) {
          // Under-glow + bright core line in the agent's colour.
          ctx.beginPath();
          ctx.moveTo(sx, sy);
          ctx.quadraticCurveTo(qx, qy, ex, ey);
          ctx.lineWidth = 7;
          ctx.strokeStyle = ac(58, 0.1 * g);
          ctx.stroke();
          ctx.lineWidth = 1.7;
          ctx.strokeStyle = ac(68, 0.85 * g);
          ctx.shadowColor = `hsl(${nh} ${ns}% 60%)`;
          ctx.shadowBlur = 14;
          ctx.stroke();
          ctx.shadowBlur = 0;

          // Packets streaming outward, with short trails.
          for (let k = 0; k < 4; k++) {
            const u = (t * 0.62 + k / 4) % 1;
            for (let tr = 0; tr < 6; tr++) {
              const uu = Math.max(0, u - tr * 0.014);
              const p = at(uu);
              ctx.fillStyle = ac(tr === 0 ? 92 : 68, (1 - tr / 6) * 0.9 * g);
              ctx.beginPath();
              ctx.arc(p.x, p.y, (tr === 0 ? 3.2 : 2.2) * (1 - tr * 0.1), 0, Math.PI * 2);
              ctx.fill();
            }
          }

          // Sparks thrown off along the beam.
          if (!reduce && sparks.length < 320 && Math.random() < dt * 55 * g) {
            const sp = rand(120, 260);
            const jitter = rand(-0.28, 0.28);
            const c = Math.cos(jitter);
            const s = Math.sin(jitter);
            sparks.push({
              x: sx + rand(-4, 4),
              y: sy + rand(-4, 4),
              vx: (ux * c - uy * s) * sp,
              vy: (ux * s + uy * c) * sp,
              age: 0,
              life: rand(0.45, 0.9),
              h: nh,
              s: ns,
            });
          }
        }

        // Result pulse: a bright packet racing back into the core.
        const ru = (t - f.returnAt) / 1.1;
        if (ru >= 0 && ru < 1) {
          for (let tr = 0; tr < 9; tr++) {
            const p = at(Math.max(0, 1 - ru - tr * 0.02));
            ctx.fillStyle = `hsla(150 90% ${tr === 0 ? 88 : 66}% / ${(1 - tr / 9) * (1 - ru * 0.6)})`;
            ctx.beginPath();
            ctx.arc(p.x, p.y, tr === 0 ? 4 : 2.6, 0, Math.PI * 2);
            ctx.fill();
          }
        }

        // Fault: the beam stutters in orange.
        const eu = (t - f.errorAt) / 1.4;
        if (eu >= 0 && eu < 1) {
          ctx.beginPath();
          ctx.moveTo(sx, sy);
          ctx.quadraticCurveTo(qx, qy, ex, ey);
          ctx.lineWidth = 2;
          ctx.strokeStyle = `hsla(22 100% 60% / ${(1 - eu) * (0.5 + 0.5 * Math.sin(eu * 40))})`;
          ctx.stroke();
        }

        // Activation: everything points at THIS agent — an arc on the orb
        // facing it, a short fan of streaks, and a bolt that races down the beam.
        const base = Math.atan2(dy, dx);
        const bu = (t - f.burstAt) / 1.2;
        if (bu >= 0 && bu < 1) {
          const e = easeOut(bu);
          ctx.beginPath();
          ctx.arc(cx, cy, R * (1.02 + e * 0.22), base - 0.75, base + 0.75);
          ctx.lineWidth = 3 * (1 - bu) + 0.6;
          ctx.strokeStyle = ac(72, (1 - bu) * 0.85);
          ctx.shadowColor = `hsl(${nh} ${ns}% 60%)`;
          ctx.shadowBlur = 16;
          ctx.stroke();
          ctx.shadowBlur = 0;

          for (let k = 0; k < 9; k++) {
            const a = base + Math.sin(k * 12.9898 + i * 4.1) * 0.2;
            const lmax = R * (0.3 + (((k * 37) % 10) / 10) * 0.5);
            const head = R * 0.97 + lmax * e;
            const tail = R * 0.97 + lmax * easeOut(Math.max(0, bu - 0.4));
            const gx0 = cx + Math.cos(a) * tail;
            const gy0 = cy + Math.sin(a) * tail;
            const gx1 = cx + Math.cos(a) * head;
            const gy1 = cy + Math.sin(a) * head;
            const lg = ctx.createLinearGradient(gx0, gy0, gx1, gy1);
            lg.addColorStop(0, ac(70, 0));
            lg.addColorStop(1, ac(90, (1 - bu) * 0.95));
            ctx.strokeStyle = lg;
            ctx.lineWidth = 1.6;
            ctx.beginPath();
            ctx.moveTo(gx0, gy0);
            ctx.lineTo(gx1, gy1);
            ctx.stroke();
          }
          // The bolt: a bright head with a tail, reaching the agent at bu = 1.
          const bolt = easeOut(Math.min(1, bu * 1.25));
          for (let tr = 0; tr < 12; tr++) {
            const p = at(Math.max(0, bolt - tr * 0.02));
            ctx.fillStyle = ac(tr === 0 ? 96 : 75, (1 - tr / 12) * 0.95);
            ctx.beginPath();
            ctx.arc(p.x, p.y, tr === 0 ? 5 : 3.4 * (1 - tr / 14), 0, Math.PI * 2);
            ctx.fill();
          }
        }

        // Lock-on: while the agent works, its end of the beam rings like a
        // sonar ping and the orb end glows, so the link reads as connected.
        if (g > 0.02) {
          const ks = nodeScale(w, h);
          for (let m = 0; m < 2; m++) {
            const u = (t * 0.85 + m * 0.5) % 1;
            ctx.beginPath();
            ctx.arc(nx, ny, (34 + u * 26) * ks, 0, Math.PI * 2);
            ctx.lineWidth = 1.6;
            ctx.strokeStyle = ac(72, (1 - u) * 0.75 * g);
            ctx.stroke();
          }
          ctx.fillStyle = ac(90, 0.95 * g);
          ctx.shadowColor = `hsl(${nh} ${ns}% 60%)`;
          ctx.shadowBlur = 12;
          ctx.beginPath();
          ctx.arc(ex, ey, 3.4, 0, Math.PI * 2);
          ctx.fill();
          ctx.shadowBlur = 0;

          ctx.beginPath();
          ctx.arc(cx, cy, R * 1.02, base - 0.32, base + 0.32);
          ctx.lineWidth = 3.2;
          ctx.strokeStyle = ac(74, 0.85 * g);
          ctx.shadowColor = `hsl(${nh} ${ns}% 60%)`;
          ctx.shadowBlur = 14;
          ctx.stroke();
          ctx.shadowBlur = 0;
        }
      });

      // ---- spokes ----------------------------------------------------------
      const yaw = t * (0.16 + energy * 0.34);
      const tilt = 0.32;
      const cyw = Math.cos(yaw);
      const syw = Math.sin(yaw);
      const ct = Math.cos(tilt);
      const stl = Math.sin(tilt);
      const rot = (x: number, y: number, z: number) => {
        const x1 = x * cyw + z * syw;
        const z1 = -x * syw + z * cyw;
        return { x: x1, y: y * ct - z1 * stl, z: y * stl + z1 * ct };
      };
      ctx.lineWidth = 0.8;
      for (const sp of spokes) {
        const p = rot(sp.x, sp.y, sp.z);
        const a = proj(p.x, p.y, p.z);
        const b = proj(p.x * (1 + sp.len * (0.7 + amp)), p.y * (1 + sp.len * (0.7 + amp)), p.z);
        ctx.strokeStyle = col(72, sp.a * (0.35 + (p.z + 1) * 0.35));
        ctx.beginPath();
        ctx.moveTo(a.px, a.py);
        ctx.lineTo(b.px, b.py);
        ctx.stroke();
      }

      // ---- shell particles, bucketed by depth (one fill per bucket) --------
      const BUCKETS = 6;
      const paths: Path2D[] = Array.from({ length: BUCKETS }, () => new Path2D());
      for (const q of shell) {
        const p = rot(q.x, q.y, q.z);
        const a = proj(p.x, p.y, p.z);
        const d = (p.z + 1) / 2;
        const b = Math.min(BUCKETS - 1, Math.floor(d * BUCKETS));
        const sz = q.s * (0.7 + d * 0.9) * a.f;
        paths[b]?.rect(a.px - sz / 2, a.py - sz / 2, sz, sz);
      }
      paths.forEach((p, b) => {
        const d = (b + 0.5) / BUCKETS;
        ctx.fillStyle = col(52 + d * 32, 0.14 + d * 0.72);
        ctx.fill(p);
      });

      // ---- core -------------------------------------------------------------
      {
        const pulse = 0.85 + Math.sin(t * 2.2) * 0.08 + amp * 0.35;
        const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, R * 0.72);
        g.addColorStop(0, `hsla(${coreH} 100% 86% / ${0.95 * pulse})`);
        g.addColorStop(0.28, `hsla(${coreH} 100% 62% / ${0.55 * pulse})`);
        g.addColorStop(1, `hsla(${coreH} 100% 50% / 0)`);
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.arc(cx, cy, R * 0.72, 0, Math.PI * 2);
        ctx.fill();
        const cp = new Path2D();
        for (const q of cloud) {
          const p = rot(q.x, q.y, q.z);
          const a = proj(p.x, p.y, p.z);
          const j = 1 + Math.sin(t * 3 + q.p) * 0.08;
          cp.rect(cx + (a.px - cx) * j, cy + (a.py - cy) * j, 1.5, 1.5);
        }
        ctx.fillStyle = `hsla(${coreH} 100% 88% / 0.85)`;
        ctx.fill(cp);
      }

      // ---- orbit rings with comet-tailed nodes ------------------------------
      const speedUp = 1 + (anyBusy ? 1.1 : 0) + (st === "thinking" ? 0.6 : 0);
      const fit = Math.min(1, (baseR + (armX - nodeR - baseR) * 0.38) / (2.06 * baseR));
      rings.forEach((rg, ri) => {
        const rr = rg.r * fit;
        // Flat circles centred on the core: every comet keeps the same
        // distance from the orb all the way round (no tilt / perspective skew).
        const at = (th: number) => ({ x: Math.cos(th + rg.rz) * rr, y: Math.sin(th + rg.rz) * rr, z: 0 });
        // Faint orbit path.
        ctx.beginPath();
        for (let k = 0; k <= 120; k++) {
          const p = at((k / 120) * Math.PI * 2);
          const q = proj(p.x, p.y, p.z / rr);
          if (k === 0) ctx.moveTo(q.px, q.py);
          else ctx.lineTo(q.px, q.py);
        }
        ctx.lineWidth = 0.9;
        ctx.strokeStyle = col(60, 0.13);
        ctx.stroke();

        const dir = Math.sign(rg.sp);
        for (let k = 0; k < rg.n; k++) {
          const head = t * rg.sp * speedUp + (k / rg.n) * Math.PI * 2 + ri;
          // Some heads borrow the colour of whichever agent is working.
          const nc = (l: number, a: number) => col(l, a, -6);
          const TR = 16;
          let prev = proj(...pt3(at(head), rr));
          for (let s = 1; s <= TR; s++) {
            const cur = proj(...pt3(at(head - dir * s * 0.05), rr));
            const u = 1 - s / TR;
            ctx.beginPath();
            ctx.moveTo(prev.px, prev.py);
            ctx.lineTo(cur.px, cur.py);
            ctx.lineWidth = 0.4 + 2.1 * u;
            ctx.strokeStyle = nc(70, u * u * (0.35 + (prev.z + 1) * 0.35));
            ctx.stroke();
            prev = cur;
          }
          const hp = proj(...pt3(at(head), rr));
          const depth = 0.4 + (hp.z + 1) * 0.3;
          ctx.fillStyle = nc(94, depth);
          ctx.shadowColor = col(65, 1);
          ctx.shadowBlur = 10;
          ctx.beginPath();
          ctx.arc(hp.px, hp.py, 2.3 * hp.f, 0, Math.PI * 2);
          ctx.fill();
          ctx.shadowBlur = 0;
        }
      });

      // ---- sparks -----------------------------------------------------------
      for (let i = sparks.length - 1; i >= 0; i--) {
        const s = sparks[i];
        if (!s) continue;
        s.age += dt;
        if (s.age >= s.life) {
          sparks.splice(i, 1);
          continue;
        }
        s.x += s.vx * dt;
        s.y += s.vy * dt;
        const u = 1 - s.age / s.life;
        ctx.strokeStyle = `hsla(${s.h} ${s.s}% 80% / ${u * 0.9})`;
        ctx.lineWidth = 1.3;
        ctx.beginPath();
        ctx.moveTo(s.x, s.y);
        ctx.lineTo(s.x - s.vx * 0.045, s.y - s.vy * 0.045);
        ctx.stroke();
      }

      ctx.globalCompositeOperation = "source-over";
      raf = requestAnimationFrame(draw);
    };

    raf = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, []);

  return (
    <div ref={boxRef} className="relative h-full w-full min-h-[30rem]">
      <canvas
        ref={canvasRef}
        className="absolute inset-0 h-full w-full"
        role="img"
        aria-label={`Veronica core ${core}. ${phase}`}
      />
      {ordered.map((a, i) => {
        const p = ringPoint(i, ordered.length, size.w || 700, size.h || 560);
        const c = colorFor(a.id);
        const Icon = getAgentIcon(a.id);
        const live = isBusy(a.status);
        const meta = STATUS_META[a.status];
        const sub = live
          ? (a.actions.at(-1) ?? a.task ?? meta.label.toLowerCase())
          : a.status === "complete"
            ? `done${a.durationMs != null ? ` · ${(a.durationMs / 1000).toFixed(1)}s` : ""}`
            : a.status === "error"
              ? "failed"
              : a.status === "queued"
                ? "queued"
                : "standby";
        return (
          <button
            key={a.id}
            type="button"
            onClick={() => onSelect(a.id)}
            aria-label={`${a.name} agent, ${meta.label.toLowerCase()}`}
            aria-pressed={selectedId === a.id}
            className="agent-node"
            data-live={live}
            data-state={a.status}
            data-selected={selectedId === a.id}
            data-wide={p.wide}
            data-side={p.left ? "left" : "right"}
            style={{
              left: p.x,
              top: p.y,
              ["--c" as string]: c.hex,
              ["--k" as string]: k,
            }}
          >
            <span className="agent-hex">
              <span className="ping" aria-hidden />
              <i className="hex-clip hex-edge" aria-hidden />
              <i className="hex-clip hex-fill" aria-hidden />
              <span className="hex-icon">
                <Icon aria-hidden />
              </span>
            </span>
            <span className="agent-text">
              <span className="agent-name">{a.name}</span>
              <span className="agent-sub">{sub}</span>
            </span>
          </button>
        );
      })}
    </div>
  );
}

/** Spread a 3D point into proj()'s (x, y, z-in-unit-radius) argument list. */
function pt3(p: { x: number; y: number; z: number }, r: number): [number, number, number] {
  return [p.x, p.y, p.z / r];
}
