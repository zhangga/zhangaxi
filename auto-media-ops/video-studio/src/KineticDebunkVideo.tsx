import React from "react";
import {
  AbsoluteFill,
  Img,
  Sequence,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { Audio } from "@remotion/media";

export interface DebunkCaption {
  startMs: number;
  endMs: number;
  text: string;
}

export interface DebunkBeat {
  id: string;
  mode: "stamp" | "versus" | "metric" | "checklist" | "outro";
  tone: "dark" | "cream" | "red" | "green";
  kicker: string;
  headline: string;
  subline?: string;
  stampText?: string;
  metricValue?: number;
  metricSuffix?: string;
  metricLabel?: string;
  badTitle?: string;
  badItems?: string[];
  goodTitle?: string;
  goodItems?: string[];
  bullets?: string[];
  mascot?: string;
  audio: string;
  startFrame: number;
  durationFrames: number;
  captions: DebunkCaption[];
}

export type KineticDebunkProps = {
  brandName: string;
  brandIcon: string;
  badge: string;
  aiLabel: string;
  totalFrames: number;
  beats: DebunkBeat[];
};

const TONES = {
  dark: {
    bg: "#2A211D",
    cardBg: "#3B2F2A",
    ink: "#FFFBF2",
    muted: "#D9C9B8",
    accent: "#FFD95A",
    pillBg: "#FFE29A",
    pillInk: "#3B2F2A",
  },
  cream: {
    bg: "#FFFBF2",
    cardBg: "#FFFFFF",
    ink: "#3B2F2A",
    muted: "#7A6A5F",
    accent: "#A85A0D",
    pillBg: "#FFE29A",
    pillInk: "#3B2F2A",
  },
  red: {
    bg: "#FBECEB",
    cardBg: "#FFFFFF",
    ink: "#3B2F2A",
    muted: "#7A504C",
    accent: "#C43C35",
    pillBg: "#C43C35",
    pillInk: "#FFFFFF",
  },
  green: {
    bg: "#E6F4EC",
    cardBg: "#FFFFFF",
    ink: "#233B2E",
    muted: "#4F6D5D",
    accent: "#218358",
    pillBg: "#218358",
    pillInk: "#FFFFFF",
  },
};

const BeatStage: React.FC<{ beat: DebunkBeat }> = ({ beat }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = TONES[beat.tone] ?? TONES.cream;

  const enter = spring({
    frame,
    fps,
    config: { damping: 16, stiffness: 170, mass: 0.85 },
  });
  const fadeOut = interpolate(
    frame,
    [Math.max(0, beat.durationFrames - 6), beat.durationFrames],
    [1, 0],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
  );

  // Stamp slam animation (fires at frame 14)
  const stampFrame = Math.max(0, frame - 14);
  const stampPop = spring({
    frame: stampFrame,
    fps,
    config: { damping: 11, stiffness: 260, mass: 0.7 },
  });
  const stampVisible = frame >= 14;
  const stampScale = interpolate(stampPop, [0, 1], [2.4, 1]);
  const shakeX =
    frame >= 14 && frame <= 22
      ? Math.sin((frame - 14) * 2.6) * interpolate(frame, [14, 22], [12, 0])
      : 0;

  // Count-up number animation
  const countProgress = interpolate(frame, [4, 28], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const displayMetric =
    beat.metricValue !== undefined
      ? Number.isInteger(beat.metricValue)
        ? Math.round(beat.metricValue * countProgress).toString()
        : (beat.metricValue * countProgress).toFixed(1)
      : "";

  const currentMs = (frame / fps) * 1000;
  const activeCaption = beat.captions.find(
    (c) => currentMs >= c.startMs && currentMs <= c.endMs + 120
  );

  return (
    <AbsoluteFill
      style={{
        background: t.bg,
        opacity: fadeOut,
        transform: `translateX(${shakeX}px)`,
      }}
    >
      {/* Main Kinetic Stage */}
      <div
        style={{
          position: "absolute",
          top: 210,
          left: 60,
          right: 60,
          bottom: 355,
          display: "flex",
          flexDirection: "column",
          justifyContent: "center",
          gap: 28,
          transform: `translateY(${interpolate(enter, [0, 1], [44, 0])}px)`,
        }}
      >
        {/* Kicker Pill */}
        <div
          style={{
            alignSelf: "flex-start",
            background: t.pillBg,
            color: t.pillInk,
            fontSize: 30,
            fontWeight: 900,
            padding: "10px 26px",
            borderRadius: 999,
            letterSpacing: 0.5,
          }}
        >
          {beat.kicker}
        </div>

        {/* Mode 1: STAMP */}
        {beat.mode === "stamp" && (
          <div
            style={{
              position: "relative",
              background: t.cardBg,
              borderRadius: 34,
              padding: "46px 40px 88px",
              border: `4px solid ${t.accent}`,
              boxShadow: "0 24px 60px rgba(0,0,0,0.22)",
            }}
          >
            <div
              style={{
                fontSize: 64,
                fontWeight: 900,
                lineHeight: 1.24,
                color: t.ink,
                whiteSpace: "pre-line",
              }}
            >
              {beat.headline}
            </div>
            {beat.subline && (
              <div
                style={{
                  marginTop: 24,
                  fontSize: 36,
                  fontWeight: 700,
                  lineHeight: 1.45,
                  color: t.muted,
                }}
              >
                {beat.subline}
              </div>
            )}

            {stampVisible && beat.stampText && (
              <div
                style={{
                  position: "absolute",
                  right: 34,
                  bottom: -36,
                  transform: `rotate(-11deg) scale(${stampScale})`,
                  border: "8px solid #C43C35",
                  background: "rgba(255, 251, 242, 0.96)",
                  color: "#C43C35",
                  fontSize: 54,
                  fontWeight: 900,
                  padding: "14px 34px",
                  borderRadius: 18,
                  boxShadow: "0 14px 36px rgba(196, 60, 53, 0.35)",
                  letterSpacing: 2,
                }}
              >
                {beat.stampText}
              </div>
            )}
          </div>
        )}

        {/* Mode 2: VERSUS */}
        {beat.mode === "versus" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 24 }}>
            <div
              style={{
                fontSize: 52,
                fontWeight: 900,
                lineHeight: 1.24,
                color: t.ink,
              }}
            >
              {beat.headline}
            </div>

            {/* Bad box */}
            <div
              style={{
                background: "#FBECEB",
                border: "3.5px solid #C43C35",
                borderRadius: 26,
                padding: "26px 30px",
              }}
            >
              <div
                style={{
                  fontSize: 32,
                  fontWeight: 900,
                  color: "#C43C35",
                  marginBottom: 14,
                }}
              >
                ❌ {beat.badTitle || "你以为的"}
              </div>
              {(beat.badItems || []).map((item, i) => (
                <div
                  key={i}
                  style={{
                    fontSize: 31,
                    fontWeight: 700,
                    lineHeight: 1.45,
                    color: "#3B2F2A",
                    marginBottom: 8,
                  }}
                >
                  • {item}
                </div>
              ))}
            </div>

            {/* Good box (pops slightly after bad box) */}
            <div
              style={{
                background: "#E6F4EC",
                border: "3.5px solid #218358",
                borderRadius: 26,
                padding: "26px 30px",
                transform: `scale(${interpolate(
                  spring({
                    frame: Math.max(0, frame - 10),
                    fps,
                    config: { damping: 15, stiffness: 180 },
                  }),
                  [0, 1],
                  [0.9, 1]
                )})`,
              }}
            >
              <div
                style={{
                  fontSize: 32,
                  fontWeight: 900,
                  color: "#218358",
                  marginBottom: 14,
                }}
              >
                ✅ {beat.goodTitle || "真实拆解"}
              </div>
              {(beat.goodItems || []).map((item, i) => (
                <div
                  key={i}
                  style={{
                    fontSize: 31,
                    fontWeight: 800,
                    lineHeight: 1.45,
                    color: "#233B2E",
                    marginBottom: 8,
                  }}
                >
                  • {item}
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Mode 3: METRIC */}
        {beat.mode === "metric" && (
          <div
            style={{
              background: t.cardBg,
              borderRadius: 34,
              padding: "46px 40px",
              border: `4px solid ${t.accent}`,
              textAlign: "center",
              boxShadow: "0 20px 54px rgba(0,0,0,0.18)",
            }}
          >
            <div
              style={{
                fontSize: 138,
                fontWeight: 900,
                lineHeight: 1.05,
                color: t.accent,
                letterSpacing: -2,
              }}
            >
              {displayMetric}
              <span style={{ fontSize: 66 }}>{beat.metricSuffix || ""}</span>
            </div>
            <div
              style={{
                marginTop: 18,
                fontSize: 44,
                fontWeight: 900,
                lineHeight: 1.3,
                color: t.ink,
              }}
            >
              {beat.headline}
            </div>
            {beat.subline && (
              <div
                style={{
                  marginTop: 18,
                  fontSize: 32,
                  fontWeight: 700,
                  lineHeight: 1.45,
                  color: t.muted,
                }}
              >
                {beat.subline}
              </div>
            )}
          </div>
        )}

        {/* Mode 4: CHECKLIST */}
        {beat.mode === "checklist" && (
          <div style={{ display: "flex", flexDirection: "column", gap: 22 }}>
            <div
              style={{
                fontSize: 52,
                fontWeight: 900,
                lineHeight: 1.25,
                color: t.ink,
              }}
            >
              {beat.headline}
            </div>
            {(beat.bullets || []).map((b, i) => {
              const itemPop = spring({
                frame: Math.max(0, frame - i * 8),
                fps,
                config: { damping: 16, stiffness: 170 },
              });
              return (
                <div
                  key={i}
                  style={{
                    background: "#FFFFFF",
                    border: `3px solid ${t.accent}`,
                    borderRadius: 22,
                    padding: "24px 28px",
                    display: "flex",
                    alignItems: "center",
                    gap: 18,
                    transform: `translateX(${interpolate(itemPop, [0, 1], [60, 0])}px)`,
                    opacity: interpolate(itemPop, [0, 0.3], [0, 1], {
                      extrapolateRight: "clamp",
                    }),
                  }}
                >
                  <div
                    style={{
                      width: 52,
                      height: 52,
                      borderRadius: "50%",
                      background: t.accent,
                      color: "#FFFFFF",
                      fontSize: 30,
                      fontWeight: 900,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      flexShrink: 0,
                    }}
                  >
                    {i + 1}
                  </div>
                  <div
                    style={{
                      fontSize: 33,
                      fontWeight: 800,
                      lineHeight: 1.38,
                      color: "#3B2F2A",
                    }}
                  >
                    {b}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {/* Mode 5: OUTRO */}
        {beat.mode === "outro" && (
          <div
            style={{
              background: "#FFFBF2",
              border: "4px solid #F0B030",
              borderRadius: 34,
              padding: "46px 38px",
              textAlign: "center",
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              gap: 22,
            }}
          >
            {beat.mascot && (
              <Img
                src={staticFile(beat.mascot)}
                style={{ width: 220, height: 220, objectFit: "contain" }}
              />
            )}
            <div
              style={{
                fontSize: 50,
                fontWeight: 900,
                lineHeight: 1.28,
                color: "#3B2F2A",
              }}
            >
              {beat.headline}
            </div>
            {beat.subline && (
              <div
                style={{
                  fontSize: 33,
                  fontWeight: 800,
                  lineHeight: 1.45,
                  color: "#A85A0D",
                  background: "#FFF1C7",
                  padding: "16px 26px",
                  borderRadius: 18,
                }}
              >
                {beat.subline}
              </div>
            )}
          </div>
        )}

        {/* Mascot sticker for non-outro modes */}
        {beat.mode !== "outro" && beat.mascot && (
          <div
            style={{
              display: "flex",
              justifyContent: "flex-end",
              marginTop: -10,
            }}
          >
            <Img
              src={staticFile(beat.mascot)}
              style={{
                width: 156,
                height: 156,
                objectFit: "contain",
                transform: `scale(${interpolate(enter, [0, 1], [0.75, 1])})`,
              }}
            />
          </div>
        )}
      </div>

      {/* Synchronized Caption Pill */}
      {activeCaption && (
        <div
          style={{
            position: "absolute",
            bottom: 185,
            left: 48,
            right: 48,
            display: "flex",
            justifyContent: "center",
            zIndex: 15,
          }}
        >
          <div
            style={{
              background: "rgba(42, 33, 29, 0.94)",
              color: "#FFFFFF",
              fontSize: 42,
              lineHeight: 1.35,
              fontWeight: 900,
              textAlign: "center",
              padding: "16px 30px",
              borderRadius: 20,
              borderBottom: "5px solid #FFD95A",
              boxShadow: "0 12px 32px rgba(0,0,0,0.28)",
              maxWidth: "96%",
            }}
          >
            {activeCaption.text}
          </div>
        </div>
      )}
    </AbsoluteFill>
  );
};

export const KineticDebunkVideo: React.FC<KineticDebunkProps> = (props) => {
  const frame = useCurrentFrame();
  const progress = Math.min(1, frame / Math.max(1, props.totalFrames - 1));
  const currentBeat =
    props.beats.find(
      (b) => frame >= b.startFrame && frame < b.startFrame + b.durationFrames
    ) ?? props.beats[props.beats.length - 1];
  const isDark = currentBeat?.tone === "dark";

  return (
    <AbsoluteFill
      style={{
        fontFamily:
          '"PingFang SC", "Hiragino Sans GB", "Noto Sans SC", -apple-system, sans-serif',
        overflow: "hidden",
      }}
    >
      {props.beats.map((beat) => (
        <Sequence
          key={beat.id}
          from={beat.startFrame}
          durationInFrames={beat.durationFrames}
        >
          <BeatStage beat={beat} />
          <Audio src={staticFile(beat.audio)} />
        </Sequence>
      ))}

      {/* Persistent Brand Header */}
      <div
        style={{
          position: "absolute",
          top: 72,
          left: 56,
          right: 56,
          zIndex: 20,
          display: "flex",
          flexDirection: "column",
          gap: 14,
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
            {props.brandIcon && (
              <Img
                src={staticFile(props.brandIcon)}
                style={{
                  width: 52,
                  height: 52,
                  borderRadius: "50%",
                  border: "2.5px solid #F0B030",
                }}
              />
            )}
            <span
              style={{
                fontSize: 30,
                fontWeight: 900,
                color: isDark ? "#FFE29A" : "#A85A0D",
              }}
            >
              {props.brandName}
            </span>
            <span
              style={{
                background: isDark ? "#FFD95A" : "#A85A0D",
                color: isDark ? "#2A211D" : "#FFFFFF",
                fontSize: 24,
                fontWeight: 900,
                padding: "6px 20px",
                borderRadius: 999,
              }}
            >
              {props.badge}
            </span>
          </div>
          <span
            style={{
              fontSize: 24,
              fontWeight: 800,
              color: isDark ? "#D9C9B8" : "#7A6A5F",
            }}
          >
            30秒拆真相
          </span>
        </div>

        <div
          style={{
            width: "100%",
            height: 8,
            borderRadius: 999,
            background: isDark
              ? "rgba(255, 255, 255, 0.16)"
              : "rgba(59, 47, 42, 0.12)",
            overflow: "hidden",
          }}
        >
          <div
            style={{
              width: `${progress * 100}%`,
              height: "100%",
              background: isDark ? "#FFD95A" : "#A85A0D",
              borderRadius: 999,
            }}
          />
        </div>
      </div>

      {/* Compliance Watermark */}
      <div
        style={{
          position: "absolute",
          bottom: 112,
          right: 54,
          fontSize: 22,
          fontWeight: 600,
          color: isDark ? "rgba(255,251,242,0.65)" : "rgba(82, 91, 103, 0.72)",
          zIndex: 20,
        }}
      >
        {props.aiLabel || "一眼AI生活 · AI 辅助制作"}
      </div>
    </AbsoluteFill>
  );
};
