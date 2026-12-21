import { random } from "remotion";
import {
  bellPulse,
  clamp,
  GLINT_PATH,
  SPARK_SHINE_PATH,
  VIDEO_HEIGHT,
  VIDEO_WIDTH,
} from "./theme";
import type { BurstEvent, SnowRange } from "./types";

const TWO_PI = Math.PI * 2;

export function makeSeededParticles(count: number, prefix: string, dims: number): number[][] {
  return Array.from({ length: count }, (_, i) =>
    Array.from({ length: dims }, (_, j) => random(`${prefix}-${i}-${j}`)),
  );
}

export const SHARED_PARTICLES = makeSeededParticles(220, "magic-shelf-v1", 7);

export type MagicPainter = {
  haze: (x: number, y: number, r: number, alpha: number, rgb?: string, aspect?: number) => void;
  sparkle: (x: number, y: number, size: number, alpha: number, angle: number, rgb?: string) => void;
  streak: (x: number, y: number, u: number, v: number, r: number, alpha: number, rgb: string) => void;
  burst: (t: number, event: BurstEvent) => void;
  snow: (t: number, range: SnowRange) => void;
  flash: (t: number, cuts: number[], strength?: number) => void;
};

export function createMagicPainter(
  ctx: CanvasRenderingContext2D,
  style: "story" | "spark" = "story",
): MagicPainter {
  const starPath = new Path2D(style === "spark" ? SPARK_SHINE_PATH : GLINT_PATH);
  const amber = style === "spark" ? "255,174,51" : "255,188,65";
  const mint = "104,242,253";
  const hot = "255,249,207";

  const haze: MagicPainter["haze"] = (x, y, r, alpha, rgb = amber, aspect = 1) => {
    if (alpha < 0.004 || r < 0.2) return;
    if (x < -r || x > VIDEO_WIDTH + r || y < -r * aspect || y > VIDEO_HEIGHT + r * aspect) return;
    ctx.save();
    ctx.translate(x, y);
    if (aspect !== 1) ctx.scale(1, aspect);
    const g = ctx.createRadialGradient(0, 0, 0, 0, 0, r);
    g.addColorStop(0, `rgba(${rgb},${clamp(alpha)})`);
    g.addColorStop(0.28, `rgba(${rgb},${clamp(0.45 * alpha)})`);
    g.addColorStop(1, `rgba(${rgb},0)`);
    ctx.fillStyle = g;
    ctx.fillRect(-r, -r, r * 2, r * 2);
    ctx.restore();
  };

  const sparkle: MagicPainter["sparkle"] = (x, y, size, alpha, angle, rgb = amber) => {
    if (alpha < 0.015 || size < 0.25) return;
    haze(x, y, size * 2.6, alpha * 0.68, rgb);
    ctx.save();
    ctx.translate(x, y);
    ctx.rotate(angle);
    ctx.scale(size * 0.88, size * 1.24);
    ctx.globalAlpha = clamp(alpha);
    ctx.fillStyle = rgb === mint ? "#e1fcff" : "#fff7c6";
    ctx.fill(starPath);
    ctx.restore();
  };

  const streak: MagicPainter["streak"] = (x, y, u, v, r, alpha, rgb) => {
    if (alpha < 0.015 || r <= 0) return;
    if (x < -110 || x > VIDEO_WIDTH + 110 || y < -150 || y > VIDEO_HEIGHT + 150) return;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(u, v);
    ctx.lineTo(x, y);
    ctx.strokeStyle = `rgba(${rgb},${clamp(alpha * 0.35)})`;
    ctx.lineWidth = r * 3.2;
    ctx.stroke();
    ctx.strokeStyle = `rgba(${hot},${clamp(alpha)})`;
    ctx.lineWidth = r;
    ctx.stroke();
  };

  const burst: MagicPainter["burst"] = (t, event) => {
    const gain = event.gain ?? 0.8;
    const hold = event.hold ?? 0.95;
    const dt = t - event.at;
    if (dt < -0.25 || dt > hold + 0.1) return;
    const f = clamp(dt / hold);
    const a = clamp((1 - f) * 1.65) * gain;
    haze(event.x, event.y, 620 * gain, bellPulse(dt, 0.12) * 0.65);
    sparkle(event.x, event.y, (45 + 140 * bellPulse(dt, 0.075)) * gain, bellPulse(dt, 0.2), dt * 1.2);
    if (dt < 0) return;

    if (event.ring) {
      const u = clamp(dt / 0.32);
      const r = 35 + 480 * (1 - (1 - u) ** 2.5);
      ctx.save();
      ctx.translate(event.x, event.y);
      ctx.rotate(-0.18);
      ctx.scale(1, 0.66);
      for (let j = 0; j < 3; j++) {
        ctx.beginPath();
        ctx.arc(0, 0, r * (1 - j * 0.044), 0, TWO_PI);
        ctx.strokeStyle = `rgba(${j === 0 ? hot : j === 1 ? amber : mint},${(1 - u) ** 2 * (j === 0 ? 0.85 : 0.55)})`;
        ctx.lineWidth = (j === 0 ? 8 : j === 1 ? 22 : 7) * (1.01 - u);
        ctx.stroke();
      }
      ctx.restore();
    }

    const particleCount = Math.min(SHARED_PARTICLES.length, Math.floor(gain * 150));
    for (let i = 0; i < particleCount; i++) {
      const [u, v, w, r, b, h, xi] = SHARED_PARTICLES[i];
      const angle = u * TWO_PI;
      const d = 18 + (200 + 1100 * v * v) * gain * (1 - (1 - f) ** (1.5 + 1.8 * r));
      const xx = event.x + d * Math.cos(angle) + 38 * Math.sin(f * 6 + w * 7) * f;
      const yy = event.y + d * Math.sin(angle) + f * f * 220 - 90 * f;
      if (xx < -35 || yy < -35 || xx > VIDEO_WIDTH + 35 || yy > VIDEO_HEIGHT + 35) continue;
      const brightness = a * (0.58 + 0.42 * Math.cos(f * 17 + h * 5));
      const col = style === "spark" && xi < 0.22 ? mint : amber;
      if (w > 0.8) {
        sparkle(xx, yy, (6 + 22 * h) * a, brightness, r + f, col);
      } else {
        haze(xx, yy, 6 + b * 14, brightness, col);
        ctx.fillStyle = `rgba(255,245,195,${clamp(brightness)})`;
        ctx.beginPath();
        ctx.arc(xx, yy, 1 + 4 * r, 0, TWO_PI);
        ctx.fill();
      }
    }
  };

  const snow: MagicPainter["snow"] = (t, range) => {
    if (t < range.start || t > range.end) return;
    const isWarp = range.mode === "warp";
    const count = Math.min(SHARED_PARTICLES.length, range.count ?? (isWarp ? 115 : 64));
    for (let i = 0; i < count; i++) {
      const [x, y, z, u, v] = SHARED_PARTICLES[i];
      const f = isWarp ? 0.05 + ((z + (t - range.start) * (0.4 + u * 0.2)) % 1) ** 2 : z;
      const dx = isWarp ? (x - 0.5) * 2300 * f : (x - 0.5) * 1320 + 55 * Math.sin(t * 1.9 + u * 30);
      const dy = isWarp ? (y - 0.5) * 3400 * f : ((y * 2350 + t * (60 + z * 165)) % 2350) - 1175;
      const size = (1 + 5 * v) * (0.7 + f);
      const al = isWarp ? clamp(f * 4) * clamp((1.05 - f) * 4) : 0.9;
      haze(540 + dx, 912 + dy, size * 2.4, al * 0.76, "247,252,255");
      if (z < 0.7) {
        ctx.beginPath();
        ctx.arc(540 + dx, 912 + dy, size * 0.6, 0, TWO_PI);
        ctx.fillStyle = `rgba(255,255,255,${0.7 * al})`;
        ctx.fill();
      }
    }
  };

  const flash: MagicPainter["flash"] = (t, cuts, strength = 0.45) => {
    const peak = cuts.reduce((acc, cut) => Math.max(acc, bellPulse(t - cut, 0.075)), 0);
    if (peak > 0.004) {
      ctx.fillStyle = `rgba(255,234,181,${peak * strength})`;
      ctx.fillRect(0, 0, VIDEO_WIDTH, VIDEO_HEIGHT);
    }
  };

  return { haze, sparkle, streak, burst, snow, flash };
}
