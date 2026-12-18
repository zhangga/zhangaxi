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

export interface ChatCaption {
  startMs: number;
  endMs: number;
  text: string;
}

export interface ChatTurn {
  id: string;
  side: "left" | "right" | "card";
  speakerName: string;
  text: string;
  cardTitle?: string;
  cardBullets?: string[];
  cardTone?: "cocoa" | "green" | "red";
  mascot?: string; // relative path in public/, e.g. "job/mascot-speechless.png"
  audio: string;   // relative path in public/
  startFrame: number;
  durationFrames: number;
  estHeight: number;
  captions: ChatCaption[];
}

export type ChatDramaProps = {
  brandName: string;
  brandIcon: string;
  badge: string;
  hookTitle: string;
  chatRoomTitle: string;
  leftAvatarLabel: string;
  aiLabel: string;
  totalFrames: number;
  turns: ChatTurn[];
};

const PALETTE = {
  bg: "#FFFBF2",
  bgOrb: "#FFF1C7",
  yellow: "#FFE29A",
  frame: "#F0B030",
  ink: "#3B2F2A",
  inkDark: "#2A211D",
  muted: "#7A6A5F",
  accent: "#A85A0D",
  green: "#218358",
  greenSoft: "#E6F4EC",
  red: "#C43C35",
  redSoft: "#FBECEB",
  chatBg: "#F7F3EA",
  captionBg: "rgba(59, 47, 42, 0.94)",
  highlight: "#FFD95A",
};

const TurnBubble: React.FC<{
  turn: ChatTurn;
  localFrame: number;
  fps: number;
  leftAvatarLabel: string;
  brandIcon: string;
  isCurrent: boolean;
}> = ({ turn, localFrame, fps, leftAvatarLabel, brandIcon, isCurrent }) => {
  const pop = spring({
    frame: Math.max(0, localFrame),
    fps,
    config: { damping: 16, stiffness: 180, mass: 0.8 },
  });
  const opacity = interpolate(localFrame, [0, 6], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const translateY = interpolate(pop, [0, 1], [28, 0]);
  const scale = interpolate(pop, [0, 1], [0.92, 1]);

  if (turn.side === "card") {
    const isGreen = turn.cardTone === "green";
    const isRed = turn.cardTone === "red";
    const cardBg = isGreen
      ? PALETTE.greenSoft
      : isRed
      ? PALETTE.redSoft
      : PALETTE.inkDark;
    const cardBorder = isGreen
      ? PALETTE.green
      : isRed
      ? PALETTE.red
      : PALETTE.frame;
    const titleColor = isGreen
      ? PALETTE.green
      : isRed
      ? PALETTE.red
      : PALETTE.highlight;
    const bodyColor = isGreen || isRed ? PALETTE.ink : "#FFFBF2";

    return (
      <div
        style={{
          opacity,
          transform: `translateY(${translateY}px) scale(${scale})`,
          marginBottom: 22,
          padding: "24px 28px",
          borderRadius: 24,
          background: cardBg,
          border: `3px solid ${cardBorder}`,
          boxShadow: isCurrent
            ? "0 14px 36px rgba(59, 47, 42, 0.22)"
            : "0 6px 18px rgba(59, 47, 42, 0.10)",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            marginBottom: 12,
          }}
        >
          <span
            style={{
              fontSize: 28,
              fontWeight: 900,
              color: titleColor,
              letterSpacing: 0.4,
            }}
          >
            {turn.cardTitle || "划重点"}
          </span>
          {turn.mascot && (
            <Img
              src={staticFile(turn.mascot)}
              style={{ width: 62, height: 62, objectFit: "contain" }}
            />
          )}
        </div>
        <div
          style={{
            fontSize: 31,
            lineHeight: 1.45,
            fontWeight: 800,
            color: bodyColor,
          }}
        >
          {turn.text}
        </div>
        {turn.cardBullets && turn.cardBullets.length > 0 && (
          <div style={{ marginTop: 14, display: "flex", flexDirection: "column", gap: 10 }}>
            {turn.cardBullets.map((b, idx) => (
              <div
                key={idx}
                style={{
                  fontSize: 27,
                  lineHeight: 1.4,
                  fontWeight: 700,
                  color: bodyColor,
                  background: isGreen || isRed ? "#FFFFFF" : "rgba(255,255,255,0.08)",
                  padding: "10px 16px",
                  borderRadius: 14,
                }}
              >
                {b}
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  const isRight = turn.side === "right";
  return (
    <div
      style={{
        opacity,
        transform: `translateY(${translateY}px) scale(${scale})`,
        display: "flex",
        flexDirection: isRight ? "row-reverse" : "row",
        alignItems: "flex-start",
        gap: 16,
        marginBottom: 22,
      }}
    >
      {/* Avatar */}
      {isRight ? (
        <div
          style={{
            width: 78,
            height: 78,
            borderRadius: "50%",
            background: PALETTE.yellow,
            border: `3px solid ${PALETTE.ink}`,
            overflow: "hidden",
            flexShrink: 0,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          <Img
            src={staticFile(turn.mascot || brandIcon)}
            style={{ width: 72, height: 72, objectFit: "contain" }}
          />
        </div>
      ) : (
        <div
          style={{
            width: 78,
            height: 78,
            borderRadius: "50%",
            background: "#E8DFD3",
            border: `3px solid ${PALETTE.muted}`,
            flexShrink: 0,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            fontSize: 30,
            fontWeight: 900,
            color: PALETTE.ink,
          }}
        >
          {leftAvatarLabel}
        </div>
      )}

      {/* Name + Bubble */}
      <div
        style={{
          maxWidth: "77%",
          display: "flex",
          flexDirection: "column",
          alignItems: isRight ? "flex-end" : "flex-start",
          gap: 6,
        }}
      >
        <div
          style={{
            fontSize: 22,
            fontWeight: 700,
            color: PALETTE.muted,
            paddingLeft: isRight ? 0 : 6,
            paddingRight: isRight ? 6 : 0,
          }}
        >
          {turn.speakerName}
        </div>
        <div
          style={{
            background: isRight ? PALETTE.yellow : "#FFFFFF",
            color: PALETTE.ink,
            border: `2.5px solid ${isRight ? PALETTE.frame : "#DFD5C5"}`,
            borderRadius: isRight ? "24px 6px 24px 24px" : "6px 24px 24px 24px",
            padding: "18px 24px",
            fontSize: 32,
            lineHeight: 1.44,
            fontWeight: 800,
            boxShadow: isCurrent
              ? "0 10px 26px rgba(168, 90, 13, 0.18)"
              : "0 4px 12px rgba(59, 47, 42, 0.06)",
          }}
        >
          {turn.text}
        </div>
      </div>
    </div>
  );
};

export const ChatDramaVideo: React.FC<ChatDramaProps> = (props) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const progress = Math.min(1, frame / Math.max(1, props.totalFrames - 1));

  // Visible turns up to current frame
  const visibleTurns = props.turns.filter((t) => frame >= t.startFrame);
  const activeTurn =
    props.turns.find(
      (t) => frame >= t.startFrame && frame < t.startFrame + t.durationFrames
    ) ?? props.turns[props.turns.length - 1];

  // Smooth deterministic chat auto-scroll when cumulative height exceeds viewport
  const CHAT_VIEWPORT_H = 1040;
  let smoothContentHeight = 0;
  for (const t of visibleTurns) {
    const lf = frame - t.startFrame;
    const grow = spring({
      frame: Math.max(0, lf),
      fps,
      config: { damping: 20, stiffness: 140 },
    });
    smoothContentHeight += t.estHeight * grow;
  }
  const scrollOffset = Math.max(0, smoothContentHeight - CHAT_VIEWPORT_H + 50);

  // Active subtitle chunk
  const activeLocalMs = activeTurn
    ? ((frame - activeTurn.startFrame) / fps) * 1000
    : 0;
  const activeCaption = activeTurn?.captions.find(
    (c) => activeLocalMs >= c.startMs && activeLocalMs <= c.endMs + 120
  );

  // Top hook banner spring
  const hookPop = spring({
    frame,
    fps,
    config: { damping: 16, stiffness: 150 },
  });

  return (
    <AbsoluteFill
      style={{
        background: PALETTE.bg,
        fontFamily:
          '"PingFang SC", "Hiragino Sans GB", "Noto Sans SC", -apple-system, sans-serif',
        color: PALETTE.ink,
        overflow: "hidden",
      }}
    >
      {/* Ambient background circles */}
      <div
        style={{
          position: "absolute",
          top: -110,
          right: -90,
          width: 440,
          height: 440,
          borderRadius: "50%",
          background: PALETTE.bgOrb,
          opacity: 0.8,
        }}
      />
      <div
        style={{
          position: "absolute",
          bottom: -140,
          left: -120,
          width: 460,
          height: 460,
          borderRadius: "50%",
          background: PALETTE.yellow,
          opacity: 0.45,
        }}
      />

      {/* Top Brand + Hook Header */}
      <div
        style={{
          position: "absolute",
          top: 66,
          left: 52,
          right: 52,
          zIndex: 10,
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
                  width: 50,
                  height: 50,
                  borderRadius: "50%",
                  border: `2.5px solid ${PALETTE.accent}`,
                }}
              />
            )}
            <span style={{ fontSize: 30, fontWeight: 900, color: PALETTE.accent }}>
              {props.brandName}
            </span>
            <span
              style={{
                background: PALETTE.accent,
                color: "#FFFFFF",
                fontSize: 23,
                fontWeight: 800,
                padding: "6px 18px",
                borderRadius: 999,
              }}
            >
              {props.badge}
            </span>
          </div>
          <span style={{ fontSize: 24, fontWeight: 800, color: PALETTE.muted }}>
            对话剧场
          </span>
        </div>

        {/* High-impact persistent top hook title */}
        <div
          style={{
            background: PALETTE.inkDark,
            color: "#FFFFFF",
            borderRadius: 20,
            padding: "16px 26px",
            fontSize: 36,
            fontWeight: 900,
            lineHeight: 1.28,
            textAlign: "center",
            borderBottom: `5px solid ${PALETTE.highlight}`,
            transform: `scale(${interpolate(hookPop, [0, 1], [0.94, 1])})`,
            boxShadow: "0 12px 28px rgba(42, 33, 29, 0.22)",
          }}
        >
          {props.hookTitle}
        </div>

        {/* Progress Bar */}
        <div
          style={{
            width: "100%",
            height: 7,
            borderRadius: 999,
            background: "rgba(59, 47, 42, 0.12)",
            overflow: "hidden",
          }}
        >
          <div
            style={{
              width: `${progress * 100}%`,
              height: "100%",
              background: PALETTE.accent,
              borderRadius: 999,
            }}
          />
        </div>
      </div>

      {/* Center Phone Chat Stage */}
      <div
        style={{
          position: "absolute",
          top: 286,
          left: 48,
          right: 48,
          bottom: 350,
          borderRadius: 36,
          border: `3.5px solid ${PALETTE.ink}`,
          background: PALETTE.chatBg,
          boxShadow: "0 22px 54px rgba(42, 33, 29, 0.16)",
          overflow: "hidden",
          display: "flex",
          flexDirection: "column",
        }}
      >
        {/* Chat room top bar */}
        <div
          style={{
            height: 78,
            background: "#FFFFFF",
            borderBottom: "2px solid #EAE0CF",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            padding: "0 28px",
            flexShrink: 0,
          }}
        >
          <span style={{ fontSize: 28, fontWeight: 900, color: PALETTE.ink }}>
            {props.chatRoomTitle}
          </span>
          <span
            style={{
              fontSize: 22,
              fontWeight: 700,
              color: PALETTE.green,
              background: PALETTE.greenSoft,
              padding: "5px 14px",
              borderRadius: 999,
            }}
          >
            {activeTurn?.speakerName ? `${activeTurn.speakerName} 正在说话…` : "群聊中"}
          </span>
        </div>

        {/* Scrolling Chat Stream */}
        <div
          style={{
            flex: 1,
            overflow: "hidden",
            padding: "24px 26px",
            position: "relative",
          }}
        >
          <div
            style={{
              transform: `translateY(${-scrollOffset}px)`,
            }}
          >
            {visibleTurns.map((t) => (
              <TurnBubble
                key={t.id}
                turn={t}
                localFrame={frame - t.startFrame}
                fps={fps}
                leftAvatarLabel={props.leftAvatarLabel}
                brandIcon={props.brandIcon}
                isCurrent={activeTurn?.id === t.id}
              />
            ))}
          </div>
        </div>
      </div>

      {/* Synchronized Audio for every turn */}
      {props.turns.map((turn) => (
        <Sequence
          key={turn.id}
          from={turn.startFrame}
          durationInFrames={turn.durationFrames}
        >
          <Audio src={staticFile(turn.audio)} />
        </Sequence>
      ))}

      {/* Bottom Synchronized Subtitle Pill (safe above Douyin/Shipinhao UI) */}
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
              background: PALETTE.captionBg,
              color: "#FFFFFF",
              fontSize: 40,
              lineHeight: 1.35,
              fontWeight: 800,
              textAlign: "center",
              padding: "14px 28px",
              borderRadius: 20,
              borderBottom: `4px solid ${PALETTE.highlight}`,
              boxShadow: "0 12px 30px rgba(0,0,0,0.25)",
              maxWidth: "96%",
            }}
          >
            {activeCaption.text}
          </div>
        </div>
      )}

      {/* Compliance Watermark */}
      <div
        style={{
          position: "absolute",
          bottom: 112,
          right: 54,
          fontSize: 22,
          fontWeight: 600,
          color: "rgba(82, 91, 103, 0.72)",
        }}
      >
        {props.aiLabel || "一眼AI生活 · AI 辅助制作"}
      </div>
    </AbsoluteFill>
  );
};
