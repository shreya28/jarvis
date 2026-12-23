"use client";

import { useEffect, useRef } from "react";
import { useReducedMotion } from "@/lib/motion-prefs";
import { cn } from "@/lib/cn";

export const ORB_STATES = ["idle", "listening", "processing", "speaking", "executing", "completed", "error"] as const;
export type OrbState = (typeof ORB_STATES)[number];

export const ORB_LABELS: Record<OrbState, string> = {
  idle: "Idle",
  listening: "Listening",
  processing: "Processing",
  speaking: "Speaking",
  executing: "Executing",
  completed: "Completed",
  error: "Error",
};

/** Visual parameters per state. The renderer eases between them so transitions are continuous. */
type Params = {
  hue: [number, number, number]; // rgb of the core
  glow: number; // 0..1
  ringSpeed: number; // radians / second
  arcSpan: number; // fraction of the circle covered by the active arc
  wave: number; // amplitude of the radial waveform 0..1
  waveFreq: number;
  pulse: number; // breathing amplitude 0..1
  satellites: number; // orbiting dots (executing)
  coreScale: number;
};

const CYAN: [number, number, number] = [56, 214, 245];
const BLUE: [number, number, number] = [79, 140, 255];
const GREEN: [number, number, number] = [61, 220, 151];
const RED: [number, number, number] = [255, 107, 122];

const PARAMS: Record<OrbState, Params> = {
  idle: { hue: CYAN, glow: 0.35, ringSpeed: 0.15, arcSpan: 0.22, wave: 0, waveFreq: 3, pulse: 0.35, satellites: 0, coreScale: 0.9 },
  listening: { hue: CYAN, glow: 0.75, ringSpeed: 0.35, arcSpan: 0.5, wave: 0.55, waveFreq: 7, pulse: 0.15, satellites: 0, coreScale: 1.05 },
  processing: { hue: BLUE, glow: 0.6, ringSpeed: 2.2, arcSpan: 0.3, wave: 0.1, waveFreq: 5, pulse: 0.1, satellites: 0, coreScale: 0.95 },
  speaking: { hue: CYAN, glow: 0.85, ringSpeed: 0.5, arcSpan: 0.7, wave: 0.9, waveFreq: 11, pulse: 0.25, satellites: 0, coreScale: 1.1 },
  executing: { hue: BLUE, glow: 0.7, ringSpeed: 1.1, arcSpan: 0.4, wave: 0.15, waveFreq: 6, pulse: 0.1, satellites: 3, coreScale: 1 },
  completed: { hue: GREEN, glow: 0.65, ringSpeed: 0.2, arcSpan: 1, wave: 0, waveFreq: 3, pulse: 0.2, satellites: 0, coreScale: 1 },
  error: { hue: RED, glow: 0.6, ringSpeed: 0.05, arcSpan: 0.12, wave: 0.05, waveFreq: 18, pulse: 0.5, satellites: 0, coreScale: 0.9 },
};

function lerp(a: number, b: number, t: number) {
  return a + (b - a) * t;
}

function mix(a: Params, b: Params, t: number): Params {
  return {
    hue: [lerp(a.hue[0], b.hue[0], t), lerp(a.hue[1], b.hue[1], t), lerp(a.hue[2], b.hue[2], t)],
    glow: lerp(a.glow, b.glow, t),
    ringSpeed: lerp(a.ringSpeed, b.ringSpeed, t),
    arcSpan: lerp(a.arcSpan, b.arcSpan, t),
    wave: lerp(a.wave, b.wave, t),
    waveFreq: lerp(a.waveFreq, b.waveFreq, t),
    pulse: lerp(a.pulse, b.pulse, t),
    satellites: lerp(a.satellites, b.satellites, t),
    coreScale: lerp(a.coreScale, b.coreScale, t),
  };
}

const rgba = (c: [number, number, number], a: number) =>
  `rgba(${Math.round(c[0])}, ${Math.round(c[1])}, ${Math.round(c[2])}, ${a})`;

function draw(ctx: CanvasRenderingContext2D, size: number, p: Params, t: number, phase: number) {
  const c = size / 2;
  const R = size * 0.34;
  ctx.clearRect(0, 0, size, size);

  // Halo
  const breathe = 1 + Math.sin(t * 1.6) * 0.04 * p.pulse;
  const halo = ctx.createRadialGradient(c, c, R * 0.2, c, c, R * 1.45 * breathe);
  halo.addColorStop(0, rgba(p.hue, 0.32 * p.glow));
  halo.addColorStop(0.55, rgba(p.hue, 0.1 * p.glow));
  halo.addColorStop(1, rgba(p.hue, 0));
  ctx.fillStyle = halo;
  ctx.beginPath();
  ctx.arc(c, c, R * 1.5, 0, Math.PI * 2);
  ctx.fill();

  // Outer hairline ring
  ctx.lineWidth = 1;
  ctx.strokeStyle = rgba(p.hue, 0.18);
  ctx.beginPath();
  ctx.arc(c, c, R * 1.18, 0, Math.PI * 2);
  ctx.stroke();

  // Tick marks
  ctx.strokeStyle = rgba(p.hue, 0.22);
  for (let i = 0; i < 72; i++) {
    const a = (i / 72) * Math.PI * 2 + phase * 0.15;
    const long = i % 6 === 0;
    const r1 = R * 1.24;
    const r2 = R * (long ? 1.31 : 1.27);
    ctx.beginPath();
    ctx.moveTo(c + Math.cos(a) * r1, c + Math.sin(a) * r1);
    ctx.lineTo(c + Math.cos(a) * r2, c + Math.sin(a) * r2);
    ctx.stroke();
  }

  // Active arcs (two, counter-rotating)
  ctx.lineCap = "round";
  ctx.lineWidth = Math.max(2, size * 0.008);
  ctx.strokeStyle = rgba(p.hue, 0.9);
  const span = Math.PI * 2 * Math.min(p.arcSpan, 0.999);
  ctx.beginPath();
  ctx.arc(c, c, R * 1.06, phase, phase + span);
  ctx.stroke();
  ctx.lineWidth = Math.max(1, size * 0.004);
  ctx.strokeStyle = rgba(p.hue, 0.45);
  ctx.beginPath();
  ctx.arc(c, c, R * 0.97, -phase * 0.7 + Math.PI, -phase * 0.7 + Math.PI + span * 0.6);
  ctx.stroke();

  // Radial waveform
  if (p.wave > 0.01) {
    ctx.lineWidth = 1.5;
    ctx.strokeStyle = rgba(p.hue, 0.55 * Math.min(1, p.wave + 0.2));
    ctx.beginPath();
    const steps = 160;
    for (let i = 0; i <= steps; i++) {
      const a = (i / steps) * Math.PI * 2;
      const n =
        Math.sin(a * p.waveFreq + t * 4.2) * 0.5 +
        Math.sin(a * (p.waveFreq * 0.5 + 1) - t * 2.7) * 0.35 +
        Math.sin(a * 2 + t * 1.3) * 0.15;
      const r = R * (0.84 + n * 0.07 * p.wave);
      const x = c + Math.cos(a) * r;
      const y = c + Math.sin(a) * r;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.closePath();
    ctx.stroke();
  }

  // Core
  const coreR = R * 0.56 * p.coreScale * (1 + Math.sin(t * 2) * 0.03 * p.pulse);
  const core = ctx.createRadialGradient(c - coreR * 0.25, c - coreR * 0.3, coreR * 0.05, c, c, coreR);
  core.addColorStop(0, "rgba(255,255,255,0.95)");
  core.addColorStop(0.18, rgba(p.hue, 0.95));
  core.addColorStop(0.65, rgba(BLUE, 0.35 + 0.25 * p.glow));
  core.addColorStop(1, rgba(BLUE, 0.04));
  ctx.fillStyle = core;
  ctx.beginPath();
  ctx.arc(c, c, coreR, 0, Math.PI * 2);
  ctx.fill();

  // Satellites (executing)
  const sats = Math.round(p.satellites);
  for (let i = 0; i < sats; i++) {
    const a = phase * 1.6 + (i / Math.max(1, sats)) * Math.PI * 2;
    const x = c + Math.cos(a) * R * 1.06;
    const y = c + Math.sin(a) * R * 1.06;
    ctx.fillStyle = rgba(p.hue, 0.95);
    ctx.beginPath();
    ctx.arc(x, y, Math.max(2, size * 0.011), 0, Math.PI * 2);
    ctx.fill();
  }
}

type Props = { state: OrbState; size?: number; className?: string; label?: string };

export function JarvisOrb({ state, size = 280, className, label }: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const reduced = useReducedMotion();
  const target = useRef<Params>(PARAMS[state]);
  const current = useRef<Params>(PARAMS[state]);

  useEffect(() => {
    target.current = PARAMS[state];
  }, [state]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = size * dpr;
    canvas.height = size * dpr;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    if (reduced) {
      current.current = target.current;
      draw(ctx, size, target.current, 0, -Math.PI / 2);
      return;
    }

    let raf = 0;
    let last = performance.now();
    let phase = -Math.PI / 2;
    const start = last;
    const frame = (now: number) => {
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      // Exponential easing toward the target state (~250 ms time constant).
      current.current = mix(current.current, target.current, 1 - Math.exp(-dt / 0.25));
      phase += current.current.ringSpeed * dt;
      draw(ctx, size, current.current, (now - start) / 1000, phase);
      raf = requestAnimationFrame(frame);
    };
    raf = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(raf);
  }, [size, reduced]);

  // With reduced motion, redraw a still frame whenever the state changes.
  useEffect(() => {
    if (!reduced) return;
    const ctx = canvasRef.current?.getContext("2d");
    if (ctx) draw(ctx, size, PARAMS[state], 0, -Math.PI / 2);
  }, [state, reduced, size]);

  return (
    <canvas
      ref={canvasRef}
      role="img"
      aria-label={label ?? `JARVIS status: ${ORB_LABELS[state]}`}
      data-state={state}
      style={{ width: size, height: size }}
      className={cn("select-none", className)}
    />
  );
}
