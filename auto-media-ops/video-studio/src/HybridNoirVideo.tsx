import React from "react";
import {
  AbsoluteFill,
  Easing,
  Img,
  OffthreadVideo,
  Sequence,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { Audio } from "@remotion/media";

export interface NoirCaption {
  startMs: number;
  endMs: number;
  text: string;
}

export type NoirBeatMode =
  | "hook_slam"
  | "broll_callout"
  | "metric_boom"
  | "versus_clash"
  | "evidence_spotlight"
  | "checklist_outro";

export type NoirAccent = "gold" | "crimson" | "emerald";

export interface EvidenceRow {
  label: string;
  value: string;
  highlight?: boolean;
}

export interface NoirBeat {
  id: string;
  mode: NoirBeatMode;
  accent?: NoirAccent;
  kicker?: string;
  headline: string;
  highlightLine?: string;
  subline?: string;
  stampText?: string;
  // Metric boom
  metricPrefix?: string;
  metricValue?: number;
  metricSuffix?: string;
  metricLabel?: string;
  // Versus clash
  badTitle?: string;
  badItems?: string[];
  goodTitle?: string;
  goodItems?: string[];
  // Evidence spotlight
  sourceTitle?: string;
  evidenceRows?: EvidenceRow[];
  highlightQuote?: string;
  // Checklist outro
  bullets?: string[];
  ctaText?: string;
  // Media layer (4080S cinematic dark B-roll or still image)
  mediaType?: "video" | "image" | "none";
  mediaSrc?: string;
  mediaStartSec?: number;
  mediaMotion?: "zoom-in" | "zoom-out" | "pan-left" | "pan-right";
  // Audio + timing
  audio?: string;
  sfx?: string;
  sfxVolume?: number;
  highlightWords?: string[];
  startFrame: number;
  durationFrames: number;
  captions: NoirCaption[];
}

export type HybridNoirProps = {
  brandName: string;
  dossierTag: string; // e.g. "消费调查档案" / "AI 钱包决策"
  aiLabel: string; // e.g. "AI 辅助生成"
  fps: number;
  totalFrames: number;
  bgmSrc?: string;
  bgmVolume?: number;
  beats: NoirBeat[];
};

const FONT_SANS =
  '"PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", -apple-system, sans-serif';
const FONT_MONO =
  '"SF Mono", "DIN Alternate", "JetBrains Mono", ui-monospace, Menlo, monospace';

const ACCENT_MAP: Record<
  NoirAccent,
  { main: string; bright: string; glow: string; softBg: string; border: string; pillText: string }
> = {
  gold: {
    main: "#FFB800",
    bright: "#FFD84D",
    glow: "rgba(255, 184, 0, 0.42)",
    softBg: "rgba(255, 184, 0, 0.16)",
    border: "rgba(255, 184, 0, 0.55)",
    pillText: "#0B0D12",
  },
  crimson: {
    main: "#FF3B30",
    bright: "#FF6B63",
    glow: "rgba(255, 59, 48, 0.48)",
    softBg: "rgba(255, 59, 48, 0.20)",
    border: "rgba(255, 59, 48, 0.65)",
    pillText: "#FFFFFF",
  },
  emerald: {
    main: "#00D084",
    bright: "#4FF2B0",
    glow: "rgba(0, 208, 132, 0.42)",
    softBg: "rgba(0, 208, 132, 0.18)",
    border: "rgba(0, 208, 132, 0.58)",
    pillText: "#051B11",
  },
};

const AUTO_HIGHLIGHT_RE =
  /(¥?\d+(?:\.\d+)?(?:万|亿|元|块|年|天|个月|小时|%|倍)?|永久免费|免费|诈骗|判刑|十五年|一亿一|手调|通风|焦虑税|假粉|拉黑|别急着|全不准|退一赔三|中消协|法院)/g;

const renderHighlightedCaption = (
  text: string,
  highlightWords: string[] | undefined,
  accentColor: string
) => {
  const custom = (highlightWords || []).filter(Boolean);
  let pattern = AUTO_HIGHLIGHT_RE;
  if (custom.length > 0) {
    const escaped = custom
      .map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
      .join("|");
    pattern = new RegExp(`(${escaped}|${AUTO_HIGHLIGHT_RE.source.slice(1, -1)})`, "g");
  }
  const parts = text.split(pattern);
  return parts.map((part, idx) => {
    if (!part) return null;
    const isHit = pattern.test(part);
    pattern.lastIndex = 0;
    if (!isHit) {
      return <span key={idx}>{part}</span>;
    }
    return (
      <span
        key={idx}
        style={{
          color: accentColor,
          fontSize: "1.08em",
          fontWeight: 900,
          textShadow: `0 0 22px ${accentColor}88, 0 4px 10px rgba(0,0,0,0.95)`,
        }}
      >
        {part}
      </span>
    );
  });
};

const BackgroundMediaLayer: React.FC<{
  beat: NoirBeat;
  localFrame: number;
  fps: number;
  dimLevel: number;
  blurPx?: number;
}> = ({ beat, localFrame, fps, dimLevel, blurPx = 0 }) => {
  const dur = Math.max(1, beat.durationFrames);
  const progress = interpolate(localFrame, [0, dur], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  // Subtle continuous cinematic camera motion
  const motion = beat.mediaMotion || "zoom-in";
  let scale = 1.05;
  let tx = 0;
  if (motion === "zoom-in") {
    scale = interpolate(progress, [0, 1], [1.03, 1.13]);
  } else if (motion === "zoom-out") {
    scale = interpolate(progress, [0, 1], [1.14, 1.03]);
  } else if (motion === "pan-left") {
    scale = 1.10;
    tx = interpolate(progress, [0, 1], [24, -24]);
  } else if (motion === "pan-right") {
    scale = 1.10;
    tx = interpolate(progress, [0, 1], [-24, 24]);
  }

  // Punchy micro camera shake on impact beats (first 10 frames @ 60fps)
  const isImpact = beat.mode === "hook_slam" || beat.mode === "metric_boom";
  const shakeEnv = isImpact
    ? interpolate(localFrame, [0, Math.round(fps * 0.18)], [1, 0], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      })
    : 0;
  const shakeX = shakeEnv * Math.sin(localFrame * 2.7) * 9;
  const shakeY = shakeEnv * Math.cos(localFrame * 3.1) * 7;

  const transformStyle = `translate3d(${tx + shakeX}px, ${shakeY}px, 0) scale(${scale})`;

  return (
    <AbsoluteFill style={{ backgroundColor: "#090B10", overflow: "hidden" }}>
      {beat.mediaType === "video" && beat.mediaSrc ? (
        <div
          style={{
            position: "absolute",
            inset: 0,
            transform: transformStyle,
            filter: blurPx > 0 ? `blur(${blurPx}px) contrast(1.08) saturate(1.08)` : "contrast(1.08) saturate(1.06)",
          }}
        >
          <OffthreadVideo
            src={staticFile(beat.mediaSrc)}
            startFrom={Math.max(0, Math.round((beat.mediaStartSec || 0) * fps))}
            muted
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
          />
        </div>
      ) : beat.mediaType === "image" && beat.mediaSrc ? (
        <div
          style={{
            position: "absolute",
            inset: 0,
            transform: transformStyle,
            filter: blurPx > 0 ? `blur(${blurPx}px) contrast(1.08)` : "contrast(1.08)",
          }}
        >
          <Img
            src={staticFile(beat.mediaSrc)}
            style={{ width: "100%", height: "100%", objectFit: "cover" }}
          />
        </div>
      ) : (
        <AbsoluteFill
          style={{
            background:
              "radial-gradient(circle at 50% 34%, #1A2133 0%, #0D1018 55%, #07080C 100%)",
          }}
        />
      )}

      {/* Subtle Noir editorial grid & scanline texture */}
      <AbsoluteFill
        style={{
          backgroundImage:
            "linear-gradient(rgba(255,255,255,0.035) 1px, transparent 1px), linear-gradient(90deg, rgba(255,255,255,0.035) 1px, transparent 1px)",
          backgroundSize: "48px 48px",
          opacity: 0.55,
        }}
      />

      {/* Cinematic vignette & gradient scrim for 12:1 typography legibility */}
      <AbsoluteFill
        style={{
          background: `linear-gradient(180deg, rgba(7,9,14,${Math.min(0.92, dimLevel + 0.25)}) 0%, rgba(7,9,14,${dimLevel}) 34%, rgba(7,9,14,${dimLevel}) 64%, rgba(7,9,14,${Math.min(0.95, dimLevel + 0.34)}) 100%)`,
        }}
      />
    </AbsoluteFill>
  );
};

const BeatForeground: React.FC<{
  beat: NoirBeat;
  localFrame: number;
  fps: number;
}> = ({ beat, localFrame, fps }) => {
  const accentKey: NoirAccent = beat.accent || (beat.mode === "hook_slam" ? "crimson" : "gold");
  const ac = ACCENT_MAP[accentKey];

  // Frame 0 of hook_slam is ALREADY visible (no dark fade-in!), with snappy spring punch
  const enter = spring({
    frame: beat.mode === "hook_slam" ? localFrame + 3 : localFrame,
    fps,
    config: { damping: 14, stiffness: 220, mass: 0.75 },
  });
  const slideY = interpolate(enter, [0, 1], [beat.mode === "hook_slam" ? 18 : 42, 0]);
  const fade =
    beat.mode === "hook_slam"
      ? 1
      : interpolate(localFrame, [0, Math.max(4, Math.round(fps * 0.12))], [0, 1], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        });

  // Safe inner canvas: keeps right edge clear of Douyin icons & bottom clear of subtitles/UI
  const safeBoxStyle: React.CSSProperties = {
    position: "absolute",
    top: 276,
    left: 56,
    right: 112,
    bottom: 455,
    display: "flex",
    flexDirection: "column",
    justifyContent: "center",
    opacity: fade,
    transform: `translateY(${slideY}px)`,
  };

  if (beat.mode === "hook_slam") {
    const stampPop = spring({
      frame: Math.max(0, localFrame - Math.round(fps * 0.06)),
      fps,
      config: { damping: 11, stiffness: 260, mass: 0.65 },
    });
    const stampScale = interpolate(stampPop, [0, 1], [2.2, 1]);
    const stampOpacity = interpolate(stampPop, [0, 0.35, 1], [0, 1, 1]);

    return (
      <div style={{ ...safeBoxStyle, justifyContent: "flex-start", top: 288 }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 16,
            marginBottom: 24,
            minHeight: 74,
          }}
        >
          {beat.kicker ? (
            <div
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 10,
                backgroundColor: ac.main,
                color: ac.pillText,
                padding: "10px 24px",
                borderRadius: 10,
                fontSize: 34,
                fontWeight: 900,
                letterSpacing: "0.05em",
                boxShadow: `0 10px 30px ${ac.glow}`,
              }}
            >
              <span>▲</span>
              <span>{beat.kicker}</span>
            </div>
          ) : (
            <div />
          )}

          {beat.stampText && (
            <div
              style={{
                transform: `rotate(-8deg) scale(${stampScale})`,
                opacity: stampOpacity,
                border: `5px solid ${ac.main}`,
                backgroundColor: "rgba(9, 11, 16, 0.82)",
                color: ac.bright,
                padding: "8px 22px",
                borderRadius: 12,
                fontSize: 36,
                fontWeight: 900,
                letterSpacing: "0.08em",
                boxShadow: `0 0 28px ${ac.glow}`,
                flexShrink: 0,
              }}
            >
              {beat.stampText}
            </div>
          )}
        </div>

        <div
          style={{
            fontSize: beat.headline.length > 10 ? 78 : 88,
            fontWeight: 900,
            lineHeight: 1.16,
            color: "#FFFFFF",
            letterSpacing: "-0.01em",
            whiteSpace: "pre-line",
            textWrap: "balance",
            textShadow: "0 8px 28px rgba(0,0,0,0.92), 0 2px 6px rgba(0,0,0,0.98)",
          }}
        >
          {beat.headline}
        </div>

        {beat.highlightLine && (
          <div
            style={{
              marginTop: 22,
              alignSelf: "flex-start",
              backgroundColor: "rgba(9, 11, 16, 0.86)",
              borderLeft: `10px solid ${ac.main}`,
              padding: "16px 26px",
              borderRadius: "0 14px 14px 0",
              fontSize: 62,
              fontWeight: 900,
              color: ac.bright,
              lineHeight: 1.16,
              textShadow: `0 0 24px ${ac.glow}`,
              boxShadow: "0 12px 32px rgba(0,0,0,0.55)",
            }}
          >
            {beat.highlightLine}
          </div>
        )}

        {beat.subline && (
          <div
            style={{
              marginTop: 22,
              fontSize: 36,
              fontWeight: 700,
              color: "#E2E8F0",
              lineHeight: 1.38,
              textShadow: "0 4px 14px rgba(0,0,0,0.95)",
            }}
          >
            {beat.subline}
          </div>
        )}
      </div>
    );
  }

  if (beat.mode === "broll_callout") {
    return (
      <div style={{ ...safeBoxStyle, justifyContent: "flex-start", top: 295 }}>
        <div
          style={{
            backgroundColor: "rgba(11, 14, 22, 0.80)",
            border: `1.5px solid ${ac.border}`,
            borderLeft: `9px solid ${ac.main}`,
            borderRadius: 18,
            padding: "24px 28px",
            boxShadow: `0 18px 42px rgba(0,0,0,0.6), 0 0 24px ${ac.softBg}`,
          }}
        >
          {beat.kicker && (
            <div
              style={{
                fontSize: 28,
                fontWeight: 800,
                color: ac.bright,
                letterSpacing: "0.08em",
                marginBottom: 10,
                textTransform: "uppercase",
              }}
            >
              ● {beat.kicker}
            </div>
          )}
          <div
            style={{
              fontSize: 56,
              fontWeight: 900,
              color: "#FFFFFF",
              lineHeight: 1.2,
            }}
          >
            {beat.headline}
          </div>
          {beat.subline && (
            <div
              style={{
                marginTop: 12,
                fontSize: 32,
                fontWeight: 600,
                color: "#CBD5E1",
                lineHeight: 1.35,
              }}
            >
              {beat.subline}
            </div>
          )}
        </div>
      </div>
    );
  }

  if (beat.mode === "metric_boom") {
    const countProgress = interpolate(
      localFrame,
      [0, Math.round(fps * 0.45)],
      [0, 1],
      {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
        easing: Easing.out(Easing.cubic),
      }
    );
    const targetVal = beat.metricValue ?? 0;
    const isFloat = !Number.isInteger(targetVal);
    const currentNum = targetVal * countProgress;
    const formatted = isFloat ? currentNum.toFixed(1) : String(Math.round(currentNum));

    return (
      <div style={{ ...safeBoxStyle, alignItems: "flex-start" }}>
        {beat.kicker && (
          <div
            style={{
              backgroundColor: ac.softBg,
              border: `1.5px solid ${ac.border}`,
              color: ac.bright,
              padding: "8px 20px",
              borderRadius: 999,
              fontSize: 30,
              fontWeight: 800,
              marginBottom: 20,
            }}
          >
            {beat.kicker}
          </div>
        )}

        <div
          style={{
            width: "100%",
            backgroundColor: "rgba(11, 14, 22, 0.86)",
            border: `2px solid ${ac.border}`,
            borderRadius: 26,
            padding: "36px 34px",
            boxShadow: `0 24px 60px rgba(0,0,0,0.72), 0 0 40px ${ac.softBg}`,
          }}
        >
          <div
            style={{
              fontFamily: FONT_MONO,
              fontSize: 148,
              fontWeight: 900,
              lineHeight: 1.02,
              color: ac.bright,
              fontVariantNumeric: "tabular-nums",
              textShadow: `0 0 36px ${ac.glow}, 0 8px 20px rgba(0,0,0,0.85)`,
              letterSpacing: "-0.02em",
            }}
          >
            {beat.metricPrefix || ""}
            {formatted}
            <span style={{ fontSize: 64, marginLeft: 8, color: "#FFFFFF" }}>
              {beat.metricSuffix || ""}
            </span>
          </div>

          {beat.metricLabel && (
            <div
              style={{
                marginTop: 14,
                fontSize: 38,
                fontWeight: 800,
                color: "#F8FAFC",
                lineHeight: 1.3,
              }}
            >
              {beat.metricLabel}
            </div>
          )}

          <div
            style={{
              marginTop: 22,
              paddingTop: 20,
              borderTop: "1px solid rgba(255,255,255,0.14)",
              fontSize: 44,
              fontWeight: 900,
              color: "#FFFFFF",
              lineHeight: 1.25,
            }}
          >
            {beat.headline}
          </div>

          {beat.subline && (
            <div style={{ marginTop: 10, fontSize: 30, color: "#CBD5E1", fontWeight: 600 }}>
              {beat.subline}
            </div>
          )}
        </div>
      </div>
    );
  }

  if (beat.mode === "versus_clash") {
    const leftIn = spring({
      frame: localFrame,
      fps,
      config: { damping: 16, stiffness: 200 },
    });
    const rightIn = spring({
      frame: Math.max(0, localFrame - Math.round(fps * 0.22)),
      fps,
      config: { damping: 16, stiffness: 200 },
    });
    const badX = interpolate(leftIn, [0, 1], [-80, 0]);
    const goodX = interpolate(rightIn, [0, 1], [80, 0]);

    return (
      <div style={{ ...safeBoxStyle, gap: 22 }}>
        <div
          style={{
            fontSize: 52,
            fontWeight: 900,
            color: "#FFFFFF",
            lineHeight: 1.18,
            textShadow: "0 4px 18px rgba(0,0,0,0.9)",
          }}
        >
          {beat.headline}
        </div>

        {/* Red Trap Card */}
        <div
          style={{
            transform: `translateX(${badX}px)`,
            opacity: leftIn,
            backgroundColor: "rgba(38, 13, 16, 0.90)",
            border: "2px solid rgba(255, 59, 48, 0.7)",
            borderRadius: 22,
            padding: "24px 26px",
            boxShadow: "0 14px 36px rgba(0,0,0,0.55)",
          }}
        >
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 10,
              backgroundColor: "#FF3B30",
              color: "#FFFFFF",
              padding: "6px 18px",
              borderRadius: 8,
              fontSize: 30,
              fontWeight: 900,
              marginBottom: 14,
            }}
          >
            <span>✕</span>
            <span>{beat.badTitle || "套路 / 冤枉钱"}</span>
          </div>
          {(beat.badItems || []).map((item, i) => (
            <div
              key={i}
              style={{
                fontSize: 36,
                fontWeight: 700,
                color: "#FFE4E2",
                lineHeight: 1.38,
                marginTop: i > 0 ? 10 : 0,
              }}
            >
              • {item}
            </div>
          ))}
        </div>

        {/* Green Truth Card */}
        <div
          style={{
            transform: `translateX(${goodX}px)`,
            opacity: rightIn,
            backgroundColor: "rgba(9, 34, 24, 0.92)",
            border: "2px solid rgba(0, 208, 132, 0.75)",
            borderRadius: 22,
            padding: "24px 26px",
            boxShadow: "0 14px 36px rgba(0,0,0,0.55)",
          }}
        >
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 10,
              backgroundColor: "#00D084",
              color: "#051B11",
              padding: "6px 18px",
              borderRadius: 8,
              fontSize: 30,
              fontWeight: 900,
              marginBottom: 14,
            }}
          >
            <span>✓</span>
            <span>{beat.goodTitle || "真相 / 清醒省钱"}</span>
          </div>
          {(beat.goodItems || []).map((item, i) => (
            <div
              key={i}
              style={{
                fontSize: 36,
                fontWeight: 800,
                color: "#E8FFF5",
                lineHeight: 1.38,
                marginTop: i > 0 ? 10 : 0,
              }}
            >
              • {item}
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (beat.mode === "evidence_spotlight") {
    const sweepPct = interpolate(
      localFrame,
      [Math.round(fps * 0.25), Math.round(fps * 0.95)],
      [0, 100],
      { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: Easing.out(Easing.cubic) }
    );

    return (
      <div style={{ ...safeBoxStyle }}>
        <div
          style={{
            backgroundColor: "rgba(14, 18, 28, 0.92)",
            border: `2px solid ${ac.border}`,
            borderRadius: 24,
            padding: "28px 30px",
            boxShadow: "0 24px 60px rgba(0,0,0,0.72)",
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              paddingBottom: 16,
              marginBottom: 18,
              borderBottom: "1px dashed rgba(255,255,255,0.2)",
            }}
          >
            <div style={{ fontSize: 30, fontWeight: 900, color: ac.bright }}>
              📄 {beat.sourceTitle || "权威实查档案"}
            </div>
            <div
              style={{
                fontSize: 24,
                fontWeight: 800,
                color: "#0B0D12",
                backgroundColor: ac.main,
                padding: "4px 14px",
                borderRadius: 6,
              }}
            >
              已核验
            </div>
          </div>

          <div
            style={{
              fontSize: 48,
              fontWeight: 900,
              color: "#FFFFFF",
              lineHeight: 1.24,
              marginBottom: 20,
            }}
          >
            {beat.headline}
          </div>

          {(beat.evidenceRows || []).map((row, idx) => (
            <div
              key={idx}
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 16,
                padding: "16px 20px",
                marginBottom: 12,
                borderRadius: 14,
                backgroundColor: row.highlight ? ac.softBg : "rgba(255,255,255,0.05)",
                border: row.highlight
                  ? `1.5px solid ${ac.border}`
                  : "1px solid rgba(255,255,255,0.09)",
              }}
            >
              <span style={{ fontSize: 33, fontWeight: 700, color: "#CBD5E1" }}>
                {row.label}
              </span>
              <span
                style={{
                  fontSize: 38,
                  fontWeight: 900,
                  color: row.highlight ? ac.bright : "#FFFFFF",
                  fontFamily: FONT_MONO,
                  flexShrink: 0,
                  whiteSpace: "nowrap",
                }}
              >
                {row.value}
              </span>
            </div>
          ))}

          {beat.highlightQuote && (
            <div
              style={{
                position: "relative",
                marginTop: 18,
                padding: "18px 22px",
                borderRadius: 14,
                backgroundColor: "rgba(255,255,255,0.06)",
                overflow: "hidden",
              }}
            >
              <div
                style={{
                  position: "absolute",
                  left: 0,
                  top: 0,
                  bottom: 0,
                  width: `${sweepPct}%`,
                  background: `linear-gradient(90deg, ${ac.softBg} 0%, ${ac.main}44 100%)`,
                }}
              />
              <div
                style={{
                  position: "relative",
                  fontSize: 36,
                  fontWeight: 900,
                  color: "#FFFFFF",
                  lineHeight: 1.35,
                }}
              >
                👉 {beat.highlightQuote}
              </div>
            </div>
          )}
        </div>
      </div>
    );
  }

  // checklist_outro
  const items = beat.bullets || [];
  return (
    <div style={{ ...safeBoxStyle, gap: 18 }}>
      <div
        style={{
          fontSize: 54,
          fontWeight: 900,
          color: ac.bright,
          lineHeight: 1.2,
          textShadow: `0 0 24px ${ac.glow}`,
        }}
      >
        {beat.headline}
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
        {items.map((item, idx) => {
          const itemPop = spring({
            frame: Math.max(0, localFrame - Math.round(fps * (0.1 + idx * 0.22))),
            fps,
            config: { damping: 16, stiffness: 200 },
          });
          return (
            <div
              key={idx}
              style={{
                opacity: itemPop,
                transform: `translateY(${interpolate(itemPop, [0, 1], [24, 0])}px)`,
                display: "flex",
                alignItems: "center",
                gap: 18,
                backgroundColor: "rgba(15, 20, 30, 0.90)",
                border: `1.5px solid ${ac.border}`,
                borderRadius: 18,
                padding: "20px 24px",
                boxShadow: "0 10px 26px rgba(0,0,0,0.45)",
              }}
            >
              <div
                style={{
                  width: 52,
                  height: 52,
                  borderRadius: 12,
                  backgroundColor: ac.main,
                  color: ac.pillText,
                  fontFamily: FONT_MONO,
                  fontWeight: 900,
                  fontSize: 30,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  flexShrink: 0,
                }}
              >
                0{idx + 1}
              </div>
              <div style={{ fontSize: 34, fontWeight: 800, color: "#FFFFFF", lineHeight: 1.32 }}>
                {item}
              </div>
            </div>
          );
        })}
      </div>

      {beat.ctaText && (
        <div
          style={{
            marginTop: 10,
            background: `linear-gradient(90deg, ${ac.main} 0%, ${ac.bright} 100%)`,
            color: ac.pillText,
            borderRadius: 16,
            padding: "18px 26px",
            fontSize: 36,
            fontWeight: 900,
            textAlign: "center",
            boxShadow: `0 12px 32px ${ac.glow}`,
          }}
        >
          {beat.ctaText}
        </div>
      )}
    </div>
  );
};

const KineticCaptionBar: React.FC<{
  beat: NoirBeat;
  localFrame: number;
  fps: number;
}> = ({ beat, localFrame, fps }) => {
  const localMs = (localFrame / fps) * 1000;
  const active =
    beat.captions.find((c) => localMs >= c.startMs && localMs <= c.endMs) ||
    beat.captions[beat.captions.length - 1];
  if (!active || !active.text) return null;

  const captionStartFrame = (active.startMs / 1000) * fps;
  const pop = spring({
    frame: Math.max(0, localFrame - captionStartFrame),
    fps,
    config: { damping: 18, stiffness: 280, mass: 0.6 },
  });
  const scale = interpolate(pop, [0, 1], [0.92, 1]);
  const accentColor = beat.accent === "crimson" ? "#FF6B63" : "#FFD84D";

  return (
    <div
      style={{
        position: "absolute",
        left: 48,
        right: 112,
        bottom: 295,
        display: "flex",
        justifyContent: "center",
        pointerEvents: "none",
      }}
    >
      <div
        style={{
          transform: `scale(${scale})`,
          backgroundColor: "rgba(9, 11, 16, 0.84)",
          border: "1.5px solid rgba(255, 255, 255, 0.16)",
          borderRadius: 16,
          padding: "14px 26px",
          maxWidth: "100%",
          textAlign: "center",
          fontSize: 54,
          fontWeight: 900,
          lineHeight: 1.28,
          color: "#FFFFFF",
          textShadow: "0 4px 12px rgba(0,0,0,0.95)",
          boxShadow: "0 12px 32px rgba(0,0,0,0.65)",
        }}
      >
        {renderHighlightedCaption(active.text, beat.highlightWords, accentColor)}
      </div>
    </div>
  );
};

export const HybridNoirVideo: React.FC<HybridNoirProps> = ({
  brandName,
  dossierTag,
  aiLabel,
  totalFrames,
  bgmSrc,
  bgmVolume = 0.22,
  beats,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const progressPct = Math.min(100, Math.max(0, (frame / Math.max(1, totalFrames)) * 100));
  const activeIdx = Math.max(
    0,
    beats.findIndex((b) => frame >= b.startFrame && frame < b.startFrame + b.durationFrames)
  );
  const pulseOpacity = 0.55 + 0.45 * Math.sin((frame / fps) * Math.PI * 2.2);

  return (
    <AbsoluteFill
      style={{
        backgroundColor: "#090B10",
        fontFamily: FONT_SANS,
        overflow: "hidden",
      }}
    >
      {/* Master Modern Rhythmic BGM with smooth tail fade-out */}
      {bgmSrc && (
        <Audio
          src={staticFile(bgmSrc)}
          loop
          volume={(f) => {
            const fadeOut = interpolate(
              f,
              [Math.max(0, totalFrames - Math.round(fps * 0.7)), totalFrames],
              [1, 0],
              { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
            );
            return bgmVolume * fadeOut;
          }}
        />
      )}

      {/* Beat Sequences */}
      {beats.map((beat) => {
        const isCardHeavy =
          beat.mode === "versus_clash" ||
          beat.mode === "evidence_spotlight" ||
          beat.mode === "metric_boom" ||
          beat.mode === "checklist_outro";
        const dimLevel = beat.mode === "broll_callout" ? 0.22 : isCardHeavy ? 0.62 : 0.36;
        const blurPx = isCardHeavy ? 5 : 0;

        return (
          <Sequence
            key={beat.id}
            from={beat.startFrame}
            durationInFrames={beat.durationFrames}
          >
            <BeatSceneWrapper
              beat={beat}
              fps={fps}
              dimLevel={dimLevel}
              blurPx={blurPx}
            />
          </Sequence>
        );
      })}

      {/* Top Reading Progress Bar */}
      <div
        style={{
          position: "absolute",
          top: 0,
          left: 0,
          right: 0,
          height: 8,
          backgroundColor: "rgba(255,255,255,0.12)",
        }}
      >
        <div
          style={{
            width: `${progressPct}%`,
            height: "100%",
            background: "linear-gradient(90deg, #FFB800 0%, #FF3B30 100%)",
            boxShadow: "0 0 14px rgba(255, 184, 0, 0.75)",
          }}
        />
      </div>

      {/* Top Editorial Broadcast Masthead */}
      <div
        style={{
          position: "absolute",
          top: 176,
          left: 52,
          right: 52,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          pointerEvents: "none",
        }}
      >
        <div
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 12,
            backgroundColor: "rgba(9, 11, 16, 0.76)",
            border: "1.5px solid rgba(255, 184, 0, 0.45)",
            borderRadius: 999,
            padding: "9px 22px",
            boxShadow: "0 8px 24px rgba(0,0,0,0.45)",
          }}
        >
          <span
            style={{
              width: 14,
              height: 14,
              borderRadius: "50%",
              backgroundColor: "#FF3B30",
              opacity: pulseOpacity,
              boxShadow: "0 0 12px #FF3B30",
            }}
          />
          <span style={{ fontSize: 28, fontWeight: 900, color: "#FFD84D", letterSpacing: "0.04em" }}>
            {brandName}
          </span>
          <span style={{ fontSize: 24, color: "rgba(255,255,255,0.4)" }}>|</span>
          <span style={{ fontSize: 26, fontWeight: 700, color: "#F8FAFC" }}>{dossierTag}</span>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <div
            style={{
              fontFamily: FONT_MONO,
              fontSize: 24,
              fontWeight: 800,
              color: "#FFD84D",
              backgroundColor: "rgba(9, 11, 16, 0.72)",
              border: "1px solid rgba(255,255,255,0.18)",
              padding: "7px 14px",
              borderRadius: 10,
            }}
          >
            {String(activeIdx + 1).padStart(2, "0")}/{String(beats.length).padStart(2, "0")}
          </div>
          <div
            style={{
              fontSize: 22,
              fontWeight: 700,
              color: "rgba(248, 250, 252, 0.78)",
              backgroundColor: "rgba(9, 11, 16, 0.68)",
              border: "1px solid rgba(255,255,255,0.16)",
              padding: "7px 14px",
              borderRadius: 10,
            }}
          >
            {aiLabel}
          </div>
        </div>
      </div>
    </AbsoluteFill>
  );
};

const BeatSceneWrapper: React.FC<{
  beat: NoirBeat;
  fps: number;
  dimLevel: number;
  blurPx: number;
}> = ({ beat, fps, dimLevel, blurPx }) => {
  const localFrame = useCurrentFrame();

  return (
    <AbsoluteFill>
      <BackgroundMediaLayer
        beat={beat}
        localFrame={localFrame}
        fps={fps}
        dimLevel={dimLevel}
        blurPx={blurPx}
      />
      <BeatForeground beat={beat} localFrame={localFrame} fps={fps} />
      <KineticCaptionBar beat={beat} localFrame={localFrame} fps={fps} />
      {beat.audio && <Audio src={staticFile(beat.audio)} volume={1.0} />}
      {beat.sfx && <Audio src={staticFile(beat.sfx)} volume={beat.sfxVolume ?? 0.52} />}
    </AbsoluteFill>
  );
};
