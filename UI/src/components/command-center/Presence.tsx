import { useEffect, useRef } from "react";
import type { CoreState } from "@/lib/agents/types";

/** Accent per state, as raw oklch components so canvas can interpolate alpha. */
const TONE: Record<CoreState, { l: number; c: number; h: number }> = {
  idle: { l: 0.84, c: 0.11, h: 226 },
  listening: { l: 0.82, c: 0.16, h: 196 },
  thinking: { l: 0.76, c: 0.19, h: 292 },
  executing: { l: 0.76, c: 0.19, h: 292 },
  complete: { l: 0.84, c: 0.15, h: 165 },
  error: { l: 0.78, c: 0.16, h: 52 },
};

/** How energetic the form is per state. */
const ENERGY: Record<CoreState, number> = {
  idle: 0.3,
  listening: 1,
  thinking: 0.72,
  executing: 0.9,
  complete: 0.45,
  error: 0.5,
};

const BARS = 56;

/**
 * The assistant's presence.
 *
 * Two forms sharing one canvas:
 * - a waveform, when there is speech to represent (listening)
 * - concentric breathing rings otherwise
 *
 * `level` is live mic amplitude 0..1. When the backend reports nothing we fall
 * back to a synthetic envelope so the form still feels alive rather than dead.
 */
export function Presence({
  state,
  level,
  phase,
}: {
  state: CoreState;
  level: number;
  phase: string;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const stateRef = useRef(state);
  const levelRef = useRef(level);

  useEffect(() => {
    stateRef.current = state;
  }, [state]);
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
    let raf = 0;
    let t = 0;
    // Smoothed amplitude so the form eases between frames instead of snapping.
    let amp = 0;

    const resize = () => {
      const rect = canvas.getBoundingClientRect();
      w = rect.width;
      h = rect.height;
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(canvas);

    const draw = () => {
      const st = stateRef.current;
      const tone = TONE[st];
      const energy = ENERGY[st];
      const col = (a: number) => `oklch(${tone.l} ${tone.c} ${tone.h} / ${a})`;

      if (!reduce) t += 0.016;

      // Prefer real mic level; synthesise a plausible envelope when absent.
      const reported = levelRef.current;
      const target =
        reported > 0.001
          ? reported
          : (0.45 + 0.55 * Math.abs(Math.sin(t * 1.7))) * (st === "listening" ? 0.7 : 0.28);
      amp += (target - amp) * 0.12;

      ctx.clearRect(0, 0, w, h);
      const cx = w / 2;
      const cy = h / 2;

      if (st === "listening") {
        // Waveform: a symmetric envelope with per-bar jitter.
        const span = Math.min(w * 0.86, 520);
        const left = cx - span / 2;
        for (let i = 0; i < BARS; i++) {
          const p = i / (BARS - 1);
          const x = left + p * span;
          const envelope = Math.sin(p * Math.PI) ** 0.8;
          const jitter = 0.4 + 0.6 * Math.abs(Math.sin(t * 5.5 + i * 0.5));
          const barH = envelope * jitter * amp * (h * 0.42) + 2;
          ctx.fillStyle = col(0.22 + envelope * 0.62);
          ctx.beginPath();
          ctx.roundRect(x - 1.7, cy - barH, 3.4, barH * 2, 2);
          ctx.fill();
        }
      } else {
        // Breathing rings + core bloom.
        const base = Math.min(w, h) * 0.17;
        for (let r = 0; r < 4; r++) {
          const wobble = Math.sin(t * 1.15 + r * 0.9) * 4 * energy;
          const radius = base + r * base * 0.42 + wobble;
          ctx.beginPath();
          ctx.ellipse(cx, cy, radius * 1.06, radius, 0, 0, Math.PI * 2);
          ctx.strokeStyle = col(Math.max(0, 0.3 - r * 0.065) * (0.5 + energy));
          ctx.lineWidth = r === 0 ? 1.4 : 0.9;
          ctx.stroke();
        }

        const bloom = ctx.createRadialGradient(cx, cy, 0, cx, cy, base * 2.4);
        bloom.addColorStop(0, col(0.34 + energy * 0.3));
        bloom.addColorStop(0.5, col(0.09 * energy));
        bloom.addColorStop(1, col(0));
        ctx.fillStyle = bloom;
        ctx.beginPath();
        ctx.arc(cx, cy, base * 2.4, 0, Math.PI * 2);
        ctx.fill();

        // Solid nucleus.
        ctx.beginPath();
        ctx.arc(cx, cy, base * 0.34 * (1 + amp * 0.16), 0, Math.PI * 2);
        ctx.fillStyle = col(0.9);
        ctx.fill();
      }

      raf = requestAnimationFrame(draw);
    };

    raf = requestAnimationFrame(draw);
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, []);

  return (
    <canvas
      ref={canvasRef}
      className="h-full w-full"
      role="img"
      aria-label={`Assistant ${state}. ${phase}`}
    />
  );
}
