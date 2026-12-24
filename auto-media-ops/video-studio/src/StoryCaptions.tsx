/** Standalone transparent layer. Episode JSON supplies text and timing, never JSX or paths. */
import React from "react";
import type { Caption } from "@remotion/captions";
import { AbsoluteFill, Composition, Easing, interpolate, registerRoot, useCurrentFrame } from "remotion";

type Span = { start: number; end: number };
type Bilingual = Span & { en: string; zh: string };
type Cue = Bilingual & { kw?: string; top?: boolean | number };
type Props = {
  duration: number;
  cues: Cue[];
  title?: Bilingual;
  game?: Span & { zh: string; en?: string };
  outro?: Span & { zh: string };
  flashes?: number[];
  indices?: number[];
};

const FPS = 30;
const GOLD = "#ffe19a";
const CREAM = "#fff9e7";
const SHADOW = "0 3px 4px #140912df, 0 1px 13px #140818c9, 0 2px 24px #0e0b1ea1";
const SERIF = '"Georgia","Times New Roman",serif';
const SONG = '"Songti SC","STSong",serif';
const SANS = '"PingFang SC",Arial,sans-serif';
const curve = Easing.bezier(0.14, 0.69, 0.27, 1);
const ramp = (t: number, a: number, b: number) =>
  interpolate(t, [a, b], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
const active = (t: number, span?: Span) => !!span && t >= span.start && t < span.end;

// Keep these motion windows in sync with the Python renderer's static-frame reuse.
const opacity = (t: number, span: Span | undefined, fade: number) => {
  if (!span || !active(t, span)) return 0;
  const d = Math.min(fade, (span.end - span.start) / 2);
  return curve(ramp(t, span.start, span.start + d)) * (1 - ramp(t, span.end - 0.7 * d, span.end));
};

const Star = ({ size = 28, color = GOLD }) => (
  <svg width={size} height={size} viewBox="-20 -20 40 40">
    <path fill={color} d="M0 -20Q1 -2 15 0Q1 2 0 20Q-1 2 -15 0Q-1 -2 0 -20" />
  </svg>
);

// System fonts only. Measure actual glyph widths so wide English words and narrow ones
// keep the same margins. A minimum size lets longer lines wrap instead of shrinking away.
let context: CanvasRenderingContext2D | null = null;
const fit = (text: string, family: string, weight: number, target: number, max: number, min: number, tracking = 0) => {
  context ??= document.createElement("canvas").getContext("2d");
  if (!context) throw new Error("无法测量字幕字宽");
  context.font = `${weight} 100px ${family}`;
  const width = context.measureText(text).width;
  const available = target - Math.max(0, Array.from(text).length - 1) * tracking;
  return Math.max(min, Math.min(max, Math.floor((available * 100) / Math.max(1, width))));
};

const textBox: React.CSSProperties = {
  position: "absolute", left: 64, right: 64, textShadow: SHADOW,
  textWrap: "balance", overflowWrap: "anywhere", whiteSpace: "pre-line",
};

const Dialogue = ({ cue, t, alpha, top }: {
  cue: Cue; t: number; alpha: number; top?: number;
}) => {
  const caption: Caption = {
    text: cue.en, startMs: cue.start * 1000, endMs: cue.end * 1000, timestampMs: null, confidence: null,
  };
  const en = caption.text;
  const keyword = cue.kw?.trim() ?? "";
  const index = keyword ? en.toLowerCase().indexOf(keyword.toLowerCase()) : -1;
  const oneLine = fit(en, SERIF, 700, 930, en.length <= 8 ? 100 : 82, 0);
  const size = oneLine >= 62 ? oneLine : fit(en, SERIF, 700, 1660, 82, 56);
  const shift = (1 - curve(ramp(t * 1000, caption.startMs, caption.startMs + 180))) * (top === undefined ? 10 : -10);
  return (
    <div style={{
      ...textBox, ...(top === undefined ? { bottom: 355 } : { top }),
      opacity: alpha, transform: `translateY(${shift}px)`,
    }}>
      <div style={{ fontFamily: SERIF, fontSize: size, fontWeight: 700, lineHeight: 1.1, letterSpacing: -0.75 }}>
        {index < 0 ? en : <>
          {en.slice(0, index)}<span style={{ color: GOLD }}>{en.slice(index, index + keyword.length)}</span>
          {en.slice(index + keyword.length)}
        </>}
      </div>
      <div style={{ fontSize: fit(cue.zh, SANS, 600, 925, 46, 40, 0.8), fontWeight: 600,
        letterSpacing: 0.8, lineHeight: 1.24, marginTop: 13 }}>{cue.zh}</div>
    </div>
  );
};

const Title = ({ title, alpha }: { title: Bilingual; alpha: number }) => {
  const tracking = title.zh.length <= 5 ? 21 : 7;
  const en = title.en.toUpperCase();
  const rule = <span style={{ height: 1.8, width: alpha * 62, background: GOLD }} />;
  return (
    <div style={{ ...textBox, top: 182, opacity: alpha, transform: `translateY(${(1 - alpha) * 18}px)` }}>
      <div style={{ fontFamily: SONG, fontWeight: 900, fontSize: fit(title.zh, SONG, 900, 895, 145, 76, tracking),
        letterSpacing: tracking, paddingLeft: tracking, lineHeight: 1.16 }}>{title.zh}</div>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "center", gap: 20, color: GOLD,
        marginTop: 10, fontFamily: SERIF, fontWeight: 700, letterSpacing: 5, fontSize: fit(en, SERIF, 700, 660, 33, 26, 5) }}>
        <Star />{rule}<span style={{ maxWidth: 660 }}>{en}</span>{rule}<Star />
      </div>
    </div>
  );
};

const Game = ({ game, t, alpha }: { game: NonNullable<Props["game"]>; t: number; alpha: number }) => {
  // Three beats leave room for the child's answer before revealing the line.
  const phase = (t - game.start) / (game.end - game.start);
  const reveal = !!game.en && phase >= 0.69;
  const answer = reveal ? game.en! : "···";
  return (
    <div style={{ ...textBox, bottom: 356, opacity: alpha }}>
      <div style={{ display: "flex", justifyContent: "center", gap: 17, alignItems: "center", height: 68 }}>
        {[0, 1, 2].map((i) => {
          const dt = phase * 3 - 0.08 - i;
          const scale = 1 + 0.38 * Math.exp(-25 * (dt - 0.13) ** 2);
          return <div key={i} style={{ height: 54, transform: `scale(${scale})`,
            filter: dt < 0 ? "none" : "drop-shadow(0 1px 10px #ffc03c)" }}>
            <Star size={52} color={dt >= 0 ? "#ffe590" : "#ffffff93"} />
          </div>;
        })}
      </div>
      <div style={{ fontSize: fit(game.zh, SANS, 650, 920, 46, 40, 3), fontWeight: 650,
        marginTop: 2, letterSpacing: 3 }}>{game.zh}</div>
      <div style={{ fontFamily: SERIF, fontSize: fit(answer, SERIF, 700, 920, 96, 56), fontWeight: 700,
        lineHeight: 1.14, marginTop: 6, color: GOLD, opacity: reveal ? curve(ramp(phase, 0.69, 0.75)) : 0.9 }}>
        {answer}
      </div>
    </div>
  );
};

const Shade = ({ up, alpha }: { up: boolean; alpha: number }) => alpha > 0 ? (
  <AbsoluteFill style={{ opacity: alpha,
    background: `linear-gradient(${up ? 180 : 0}deg,rgba(8,12,32,.61),rgba(7,8,28,.35) 19%,transparent 36%)` }} />
) : null;

const Overlay: React.FC<Props> = ({ cues, title, game, outro, flashes = [], indices }) => {
  const frame = useCurrentFrame();
  const t = (indices?.[frame] ?? frame) / FPS;
  const cue = cues.find((c) => active(t, c));
  const dialogue = opacity(t, cue, 0.126);
  const heading = opacity(t, title, 0.43);
  const beats = opacity(t, game, 0.19);
  const tail = opacity(t, outro, 0.34);
  // Numeric positions are absolute top edges in the 1080×1920 canvas.
  const top = typeof cue?.top === "number" ? cue.top :
    (active(t, game) || (cue?.top && !active(t, title) && !active(t, outro))) ? 193 : undefined;
  const upper = top !== undefined && top < 960;
  return (
    <AbsoluteFill style={{ fontFamily: SANS, color: CREAM, textAlign: "center" }}>
      <Shade up={false} alpha={Math.max(beats, upper ? 0 : dialogue)} />
      <Shade up alpha={Math.max(heading, tail * 0.65, upper ? dialogue : 0)} />
      {flashes.map((at, i) => {
        const distance = Math.abs(t - at);
        return distance < 0.28 ? <AbsoluteFill key={i} style={{
          opacity: 0.36 * (1 - distance / 0.28) ** 2,
          background: "radial-gradient(ellipse at 50% 54%,#ffffe6 0%,#ffecab 44%,#fece7800 88%)",
        }} /> : null;
      })}
      {title && heading > 0 && <Title title={title} alpha={heading} />}
      {cue && dialogue > 0 && <Dialogue cue={cue} t={t} alpha={dialogue} top={top} />}
      {game && beats > 0 && <Game game={game} t={t} alpha={beats} />}
      {outro && tail > 0 && <div style={{ ...textBox, top: 192, color: GOLD, opacity: tail,
        fontWeight: 650, letterSpacing: 7, fontSize: fit(outro.zh, SANS, 650, 920, 45, 38, 7) }}>
        {outro.zh}
      </div>}
      <div style={{ position: "absolute", top: 89, left: 57, color: "#fffef3e6",
        fontWeight: 500, fontSize: 26, letterSpacing: 1.4, textShadow: "0 1px 5px #10202c,0 1px 10px #10202c" }}>
        AI 辅助生成
      </div>
    </AbsoluteFill>
  );
};

const defaults: Props = { duration: 1, cues: [] };
const Root = () => (
  <Composition
    id="StoryCaptions" component={Overlay} width={1080} height={1920} fps={FPS}
    durationInFrames={FPS} defaultProps={defaults}
    calculateMetadata={({ props }) => ({
      durationInFrames: props.indices?.length ?? Math.ceil(props.duration * FPS),
      defaultVideoImageFormat: "png",
    })}
  />
);

registerRoot(Root);
