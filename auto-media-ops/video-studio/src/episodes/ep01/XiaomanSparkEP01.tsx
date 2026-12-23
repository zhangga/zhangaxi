import React, { useLayoutEffect, useRef } from "react";
import { AbsoluteFill, interpolate, random, useCurrentFrame, useVideoConfig } from "remotion";
import {
  bellPulse,
  clamp,
  COLORS,
  easeOutCubic,
  FONTS,
  measureEnWidth,
  SPARK_SHINE_PATH,
  VIDEO_HEIGHT,
  VIDEO_WIDTH,
} from "../../shared/theme";

// EP01 35-second bespoke highlight overlay ("Whose Little Red Boot?").
// Kept isolated under src/episodes/ep01/ so EP02+ episodes can use src/templates/ without touching EP01.
export type Ep01SparkCue = { id: number; en: string; zh: string; kw: string; start: number; end: number; accentAt?: number };
export type Ep01SparkProps = { cues: Ep01SparkCue[] };

const stars = Array.from({ length: 330 }, (_, i) =>
  Array.from({ length: 7 }, (_, j) => random("winter-" + i + "-" + j)),
);
const twoPi = Math.PI * 2;
const cueWords = [19.14, 19.93, 20.72];
const skies = new Set([11, 17, 18, 19]);

const Spark: React.FC<{ time: number; softOpening?: boolean }> = ({ time: t, softOpening = false }) => {
  const ref = useRef<HTMLCanvasElement>(null);
  useLayoutEffect(() => {
    const c = ref.current!.getContext("2d")!;
    c.clearRect(0, 0, VIDEO_WIDTH, VIDEO_HEIGHT);
    const amber = "255,174,51";
    const mint = "104,242,253";
    const hot = "255,249,207";
    const starshape = new Path2D(SPARK_SHINE_PATH);
    function haze(x: number, y: number, r: number, o: number, col = amber, asp = 1) {
      if (r < 0.3 || o < 0.005 || x < -r || x > 1080 + r || y < -r * asp || y > 1920 + r * asp) return;
      c.save();
      c.translate(x, y);
      c.scale(1, asp);
      const g = c.createRadialGradient(0, 0, 0, 0, 0, r);
      for (const [u, w] of [
        [0, 1],
        [0.15, 0.71],
        [0.35, 0.3],
        [0.74, 0.048],
        [1, 0],
      ]) {
        g.addColorStop(u, "rgba(" + col + "," + clamp(w * o) + ")");
      }
      c.fillStyle = g;
      c.fillRect(-r, -r, 2 * r, 2 * r);
      c.restore();
    }
    function sparkle(x: number, y: number, size: number, o: number, tilt: number, col = amber) {
      if (o < 0.015 || size < 0.2) return;
      haze(x, y, 3.34 * size, o * 0.91, col);
      c.save();
      c.translate(x, y);
      c.rotate(tilt);
      c.scale(size * 0.91, size * 1.22);
      c.globalAlpha = clamp(o);
      c.fillStyle = col === mint ? "#e1fcff" : "#fff9cf";
      c.fill(starshape);
      c.restore();
    }
    function streak(x: number, y: number, u: number, v: number, r: number, opacity: number, col: string) {
      if (opacity < 0.015 || r <= 0) return;
      if (x < -110 || x > 1190 || y < -150 || y > 2070) return;
      c.lineCap = "round";
      c.beginPath();
      c.moveTo(u, v);
      c.lineTo(x, y);
      c.strokeStyle = "rgba(" + col + "," + clamp(opacity * 0.35) + ")";
      c.lineWidth = r * 3.4;
      c.stroke();
      c.strokeStyle = "rgba(" + hot + "," + clamp(opacity) + ")";
      c.lineWidth = r;
      c.stroke();
    }
    function pop(x: number, y: number, at: number, energy: number, hold: number, ring = false) {
      const dt = t - at;
      if (dt < -0.14 || dt > hold) return;
      const f = clamp(dt / hold);
      const a = bellPulse(dt, 0.072);
      haze(x, y, 596 * energy, a * 0.84);
      haze(x, y, 900 * energy, a * 0.94, hot, 0.034);
      sparkle(x, y, 92 * energy * a, a, 0.11 + dt * 1.8);
      if (dt < 0) return;
      if (ring) {
        const u = clamp(dt / 0.32);
        const r = 35 + 515 * (1 - (1 - u) ** 2.5);
        c.save();
        c.translate(x, y);
        c.rotate(-0.181);
        c.scale(1, 0.66);
        for (let j = 0; j < 3; j++) {
          c.beginPath();
          c.arc(0, 0, r * (1 - j * 0.044), 0, twoPi);
          c.strokeStyle =
            "rgba(" + (j === 0 ? hot : j === 1 ? amber : mint) + "," + (1 - u) ** 2 * (j === 0 ? 0.89 : 0.6) + ")";
          c.lineWidth = (j === 0 ? 9 : j === 1 ? 24 : 8) * (1.01 - u);
          c.stroke();
        }
        c.restore();
      }
      for (let j = 0; j < Math.floor(177 * energy); j++) {
        const [theta, vel, w, delay, s, xi, r] = stars[j];
        const p = clamp((f - 0.105 * delay) / 0.895);
        if (p <= 0) continue;
        const speed = (136 + vel * vel * 1294) * energy;
        const dist = (q: number) => speed * (1 - (1 - q) ** (2.7 + 0.75 * w));
        const rad = theta * twoPi + xi * 0.12 * f;
        const dx = Math.cos(rad);
        const dy = Math.sin(rad);
        const d = dist(p);
        const d0 = dist(clamp(p - 0.012 - 0.035 * r));
        const xx = x + d * dx;
        const yy = y + d * dy + 419 * p * p * energy - 108 * p;
        const o = clamp((1 - p) * 1.8) * (0.7 + 0.3 * Math.cos(delay * 6 + 24 * p));
        if (w > 0.817) sparkle(xx, yy, (6 + 23 * r) * (1 - p * 0.74), o, s + p, xi < 0.23 ? mint : amber);
        else {
          streak(xx, yy, xx - (d - d0) * dx, yy - (d - d0) * dy - 6 * p, 1.3 + 4 * s, o, xi < 0.19 ? mint : amber);
          if (s > 0.53) haze(xx, yy, 15 + 7 * s, 0.8 * o, xi < 0.19 ? mint : amber);
        }
      }
    }
    function wind(x: number, y: number, phase: number, scale: number, fade: number) {
      for (let band = 0; band < 3; band++) {
        const col = band === 1 ? mint : amber;
        const turn = phase * 5.52 + 0.056 + band * 2.39;
        const bead = (u: number) => {
          const a = turn - u * 4.91;
          const z = Math.sin(a);
          const p = 1210 / (1210 - z * 139 * scale);
          const r = scale * (278 + 154 * u);
          const xx = r * Math.cos(a);
          const yy = (z * (127 + 51 * u) + 302 * u - 154) * scale;
          return { x: x + p * (xx * 0.934 + yy * 0.357), y: y + p * (yy * 0.934 - xx * 0.357), z };
        };
        for (let j = 0; j < 93; j++) {
          const u = j / 93;
          const b = bead(u);
          const d = bead(u + 0.011);
          const o = fade * (1 - u) ** 0.8 * clamp((b.z + 0.72) * 2.2);
          const width = (band === 0 ? 6.7 : 3.5) * (1 - u * 0.77);
          if (o <= 0.02) continue;
          haze(b.x, b.y, 38 * scale, 0.21 * o, col);
          streak(b.x, b.y, d.x, d.y, width, o, col);
          if (!j) sparkle(b.x, b.y, 32, o, phase * 0.78, col);
          if (j % 3 === 0) {
            const [a, m, r] = stars[88 * band + j];
            sparkle(b.x + (a - 0.5) * 107, b.y + (m - 0.5) * 114, 3 + r * 11, o * (0.7 + 0.3 * Math.cos(phase * 29 + a * 6)), a, col);
          }
        }
      }
    }
    const launch = t < 0.65 ? t : t >= 18.4 && t < 19.05 ? t - 18.4 : undefined;
    if (launch !== undefined) {
      const isStart = t < 1;
      const p = launch / 0.65;
      if (isStart) {
        const x = 810 + 70 * p - 169 * easeOutCubic((p - 0.82) / 0.18);
        const y = 1105 + 47 * p;
        haze(288, 726, 352, bellPulse(p - 0.05, 0.47) * 0.53);
        wind(x, y, p, 1 + 0.32 * p, clamp((1 - p) * 4));
        sparkle(854 + 35 * p, 1116 - 31 * p, 17 + 51 * bellPulse(p - 0.22, 0.11), clamp(1.35 - p * 1.7), -0.25 + p);
      } else wind(677, 660, p, 0.86, clamp((1 - p) * 5) * easeOutCubic(p * 5));
      for (let j = 0; j < 215; j++) {
        const [v, w, z, b, r, h, rr] = stars[j];
        const f = (z + p * (0.91 + 0.37 * w)) % 1;
        const m = f * f;
        const ang = v * twoPi;
        const dx = 873 * Math.cos(ang);
        const dy = 1220 * Math.sin(ang);
        const sx = 523 + m * dx;
        const sy = 961 + m * dy;
        const o = clamp((f - 0.31) * 3) * clamp(8 * (1 - f));
        const l = (0.014 + 0.148 * r + 0.102 * p) * f;
        if (b > 0.8) sparkle(sx, sy, 3 + 15 * m, o, h + p, rr > 0.7 ? mint : amber);
        else streak(sx, sy, sx - l * dx, sy - l * dy, 1.6 + 4.2 * m * rr, o * 0.81, rr > 0.76 ? mint : amber);
      }
    }
    if (t < 1.64) {
      pop(654, 827, 0.658, softOpening ? 0.78 : 1.02, 0.91, true);
      if (t > 0.74 && t < 1.55) {
        const p = (t - 0.74) / 0.81;
        sparkle(666 - 33 * p, 817 + 17 * p, 43 * bellPulse(p - 0.455, 0.15), 0.99, -0.4 + p);
      }
    }
    if (t > 2.3 && t < 3.15) {
      const p = (t - 2.3) / 0.85;
      c.save();
      c.translate(519, 1171);
      c.rotate(-0.85);
      for (const a of [-0.39, 0, 0.39]) {
        const f = clamp(p * 4);
        const r = 174 + 42 * p;
        const gap = 63 * easeOutCubic(f) * clamp((1 - p) * 2.2);
        c.rotate(a);
        streak(0, -r, 0, -r - gap, 11, clamp((1 - p) * 2), amber);
        c.rotate(-a);
      }
      c.restore();
    }
    if ((t > 4.06 && t < 5.4) || (t > 27.53 && t < 29.16)) {
      const open = t < 8;
      for (const [x, y, z, v, w] of stars.slice(0, open ? 157 : 88)) {
        const f = open ? (z + (t - 4.0) * (0.66 + w * 0.49)) % 1 : z;
        const a = open ? 548 + (x - 0.5) * 2477 * f * f : 1150 * x - 56 + 43 * Math.sin(w * 20 + t);
        const b = open ? 1050 + (y - 0.5) * 3690 * f * f : ((2300 * y + t * (124 + v * 166)) % 2300) - 95;
        const al = open ? clamp(f * 3) * clamp((1 - f) * 6) : 0.84;
        haze(a, b, 5 + 25 * f * v, al * 0.84, "224,249,255");
        if (w < 0.77) {
          streak(a, b, open ? a - (a - 548) * 0.04 : a + 1, open ? b - (b - 1050) * 0.04 : b - 3, 1 + 6.3 * f * v, al, "234,247,255");
        }
      }
    }
    if (t > 19.05 && t < 21.6) {
      cueWords.forEach((instant, i) => {
        const d = t - instant;
        const x = [161, 549, 904][i];
        const y = [1273, 1233, 1254][i];
        const al = bellPulse(d - 0.117, 0.143);
        haze(x, y, 183, al * 0.77);
        sparkle(x, y, 72 * al, al, -0.32 + 2.8 * d);
        for (let j = 0; j < 11 && d >= 0 && d < 0.49; j++) {
          const a = j * 2.401;
          const r = (53 + stars[j][1] * 77) * easeOutCubic(d * 2.5);
          sparkle(x + r * Math.cos(a), y + r * Math.sin(a), 12 * clamp(1 - d / 0.5), 0.93, a);
        }
      });
    }
    for (const [at, x, y, e, d] of [
      [4.18, 546, 1543, 0.91, 0.46],
      [5.36, 625, 1071, 0.42, 0.36],
      [17.35, 802, 682, 0.48, 0.49],
      [19.042, 537, 869, 0.68, 0.48],
      [25.55, 565, 1498, 0.82, 0.73],
      [26.19, 534, 1272, 0.55, 0.53],
      [29.13, 485, 1109, 0.55, 0.43],
      [32.56, 518, 980, 0.47, 0.46],
      [34.95, 505, 1512, 0.64, 0.51],
    ]) {
      pop(x, y, at, e, d);
    }
    const edge = [0.64, 4.19, 5.34, 19.04, 26.2, 29.15, 34.99].reduce((v, x) => Math.max(v, bellPulse(t - x, 0.055)), 0);
    if (edge > 0.003) {
      c.fillStyle = "rgba(255,225,160," + edge * (softOpening ? 0.14 : 0.37) + ")";
      c.fillRect(0, 0, VIDEO_WIDTH, VIDEO_HEIGHT);
    }
    if (t > 34.48) {
      const f = (t - 34.48) / 0.52;
      wind(580 + 217 * f, 1460 - 354 * f, f - 1, 1.24 - f * 0.24, easeOutCubic(f));
    }
  }, [t, softOpening]);
  return <canvas ref={ref} width={VIDEO_WIDTH} height={VIDEO_HEIGHT} style={{ position: "absolute", inset: 0 }} />;
};

const Headline: React.FC<{ t: number }> = ({ t }) => {
  const al = clamp((1.87 - t) / 0.22);
  const zoom = 1 + 0.065 * bellPulse(t - 0.664, 0.096) + 0.035 * bellPulse(t - 0.13, 0.1);
  return (
    <AbsoluteFill
      style={{
        opacity: al,
        background:
          "linear-gradient(180deg,rgba(21,11,29,.16),rgba(16,10,32,.32) 15%,transparent 33%)",
      }}
    >
      <div
        style={{
          position: "absolute",
          top: 212,
          left: 0,
          width: "100%",
          textAlign: "center",
          fontFamily: FONTS.zhSans,
          fontWeight: 900,
          fontSize: 119,
          letterSpacing: 1,
          color: COLORS.ivory,
          WebkitTextStroke: "14px " + COLORS.titleInk,
          paintOrder: "stroke fill",
          textShadow: "0px 9px 0px " + COLORS.titleInk + ",0px 14px 14px #2e101ce0",
          transform: "rotate(-3deg) scale(" + zoom + ")",
          whiteSpace: "nowrap",
        }}
      >
        谁的<span style={{ color: "#ffdc6d", fontSize: 137 }}>小红靴</span>
        <span
          style={{
            fontFamily: FONTS.enRound,
            fontWeight: 500,
            fontSize: 146,
            display: "inline-block",
            marginLeft: 9,
            transform: "rotate(9deg)",
          }}
        >
          ?
        </span>
      </div>
    </AbsoluteFill>
  );
};

const Caption: React.FC<{ s: Ep01SparkCue; t: number }> = ({ s, t }) => {
  const n = s.id;
  const p = t - s.start;
  const high = skies.has(n) || (t >= 27.55 && t < 29.15);
  const a = clamp((p + 0.045) * 22) * clamp((s.end - t + 0.013) * 16);
  const line = s.en.split("\n");
  const words = s.kw.toLowerCase().split(" ");
  const fontSize = Math.floor(
    Math.min(
      n === 25 || n === 22 || n === 23 ? 106 : line.length === 1 ? 94 : 79,
      900 / Math.max(...line.map((l) => measureEnWidth(l))),
    ),
  );
  const bg = high
    ? "linear-gradient(180deg,rgba(15,11,30,.54), transparent 38%)"
    : n === 15
      ? "linear-gradient(180deg,transparent 37%,rgba(26,18,30,.44) 55%,transparent 68%)"
      : "linear-gradient(0deg,rgba(21,17,31,.43),rgba(28,10,29,.49) 22%,transparent 42%)";
  return (
    <AbsoluteFill style={{ opacity: a, background: bg }}>
      <div
        style={{
          position: "absolute",
          bottom: high ? 1493 : n === 15 ? 718 : 342,
          left: 8,
          right: 22,
          textAlign: "center",
          transform: "translateY(" + 13 * (1 - easeOutCubic(p / 0.15)) + "px)",
        }}
      >
        {n === 25 ? (
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 19,
              background: COLORS.tealDeep,
              color: COLORS.ivory,
              fontFamily: FONTS.zhSans,
              fontSize: 42,
              fontWeight: 700,
              letterSpacing: 2,
              borderRadius: 80,
              border: "4px solid #ffd880",
              marginBottom: 30,
              padding: "11px 36px",
              boxShadow: "0 5px 13px #171029",
            }}
          >
            轮到你啦
            <svg width={130} height={42} viewBox="0 0 130 42">
              {[0, 1, 2].map((m) => (
                <path
                  key={m}
                  d={SPARK_SHINE_PATH}
                  fill={p < 0.51 * (m + 1) ? "#ffda66" : "#61837b"}
                  transform={"translate(" + (20 + m * 44) + " 21) scale(16 19)"}
                />
              ))}
            </svg>
          </div>
        ) : null}
        {line.map((l, i) => (
          <div
            key={i}
            style={{
              fontFamily: FONTS.enRound,
              fontSize,
              lineHeight: 1.17,
              fontWeight: 400,
              whiteSpace: "nowrap",
              WebkitTextStroke: "11px " + COLORS.sparkInk,
              paintOrder: "stroke fill",
              textShadow: "0 7px 0 " + COLORS.sparkInk + ",0 9px 14px #140d21",
            }}
          >
            {l.split(" ").map((word, j) => {
              const text = word.toLowerCase().replace(/[.,!?…]/g, "");
              const emph = n === 16 ? t >= cueWords[j] : words.includes(text) || word.includes("___");
              const at = s.accentAt ?? (n === 16 ? cueWords[j] : n === 23 ? 33.6 : n === 2 ? 2.985 : n === 1 ? 1.79 : -9);
              const scale = emph ? 1 + 0.081 * bellPulse(t - at - 0.058, 0.105) : 1;
              return (
                <React.Fragment key={j}>
                  {j ? " " : ""}
                  <span style={{ display: "inline-block", color: emph ? COLORS.yellow : COLORS.ivory, transform: "scale(" + scale + ")" }}>
                    {word}
                  </span>
                </React.Fragment>
              );
            })}
          </div>
        ))}
        <div
          style={{
            fontFamily: FONTS.zhSans,
            fontSize: 49,
            fontWeight: 650,
            lineHeight: 1.31,
            letterSpacing: 1.4,
            color: COLORS.ivory,
            whiteSpace: "nowrap",
            marginTop: 16,
            WebkitTextStroke: "7px " + COLORS.sparkInk,
            paintOrder: "stroke fill",
            textShadow: "0 5px 0 " + COLORS.sparkInk + ",0 6px 8px #181025",
          }}
        >
          {s.zh}
        </div>
      </div>
    </AbsoluteFill>
  );
};

const Ending: React.FC<{ t: number }> = ({ t }) => {
  const entry = easeOutCubic((t - 32.84) / 0.25);
  return (
    <div
      style={{
        position: "absolute",
        top: 210,
        left: 120,
        right: 120,
        textAlign: "center",
        opacity: entry * clamp((34.98 - t) / 0.16),
        transform: "translateY(" + (entry - 1) * 33 + "px)",
        background: "#0d3938f5",
        boxShadow: "0 6px 18px #21162d94",
        borderRadius: 75,
        border: "4px solid #fdd387",
        padding: "17px 15px",
        fontFamily: FONTS.zhSans,
        fontSize: 45,
        letterSpacing: 1.2,
        fontWeight: 700,
        color: COLORS.ivory,
      }}
    >
      评论区留书名，<span style={{ color: "#ffdc74" }}>随机抽下一本</span>
    </div>
  );
};

export const XiaomanSparkEP01: React.FC<Ep01SparkProps> = ({ cues }) => {
  const t = useCurrentFrame() / useVideoConfig().fps;
  return <SparkScene t={t} cues={cues} />;
};

const SparkScene: React.FC<Ep01SparkProps & { t: number }> = ({ t, cues }) => {
  const s = cues.find((q) => q.start <= t && t < q.end);
  const fx = t < 5.95 || (t >= 17 && t < 21.61) || (t > 25.38 && t < 30) || t > 32.36;
  return (
    <AbsoluteFill>
      {fx ? <Spark time={t} /> : null}
      {t < 1.87 ? <Headline t={t} /> : null}
      {s ? <Caption s={s} t={t} /> : null}
      {t >= 32.84 ? <Ending t={t} /> : null}
    </AbsoluteFill>
  );
};

// Match the original particle choreography to the new cuts, independently of speech.
// After the shoemaker close-up, resume the original edit at its first "Shh".
const oldCut = [0, 0.5, 0.65, 1.64, 2.3, 3.15, 4.01, 4.2, 4.6, 5.2, 5.35, 5.95];
const newCut = [0, 1.4, 1.65, 2.82, 4, 5, 6.3, 6.5, 6.92, 8.84, 9.05, 9.95];
const shift = newCut[newCut.length - 1] - oldCut[oldCut.length - 1];

export const XiaomanSparkExtendedEP01: React.FC<Ep01SparkProps> = ({ cues }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = frame / fps;
  if (t >= newCut[newCut.length - 1]) {
    // Use integer frames for exact onsets, notably the 3 counting accents.
    const tail = cues.filter((s) => s.start >= newCut[newCut.length - 1]).map((s) => ({
      ...s,
      start: Math.round((s.start - shift) * 1000) / 1000,
      end: Math.round((s.end - shift) * 1000) / 1000,
    }));
    return <SparkScene t={(frame - Math.round(shift * fps)) / fps} cues={tail} />;
  }
  const fxTime = interpolate(t, newCut, oldCut);
  const titleTime = interpolate(t, [0, 1.26, 1.68, 2], [0, 0.73, 1.65, 1.87]);
  const cue = cues.find((s) => s.start <= t && t < s.end);
  return (
    <AbsoluteFill>
      <Spark time={fxTime} softOpening />
      {t < 2 ? <Headline t={titleTime} /> : null}
      {cue ? <Caption s={cue} t={t} /> : null}
    </AbsoluteFill>
  );
};
