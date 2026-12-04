import React from "react";
import {
  AbsoluteFill,
  Easing,
  Img,
  Sequence,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { Audio } from "@remotion/media";

export interface CaptionChunk {
  startMs: number;
  endMs: number;
  text: string;
}

export interface VideoScene {
  id: string;
  chapter: string;
  image: string; // relative path inside public/, e.g. "job/01-cover.png"
  audio: string; // relative path inside public/, e.g. "job/scene-01.mp3"
  startFrame: number;
  durationFrames: number;
  hookBanner?: string;
  bullets?: string[];
  wideImage?: boolean;
  captions: CaptionChunk[];
}

export type ExplainerProps = {
  theme: "life_ai" | "aip" | "sci_viz" | "kids_sci";
  orientation: "vertical" | "horizontal";
  brandName?: string;
  brandIcon?: string;
  badge: string;
  seriesTag?: string;
  title: string;
  aiLabel: string;
  totalFrames: number;
  scenes: VideoScene[];
};

const THEMES = {
  life_ai: {
    // 一眼喵 IP 色：奶油黄 + 奶白 + 可可棕 + 焦糖（与 config/brand.yaml 同步）
    bg: "#FFFBF2",
    bgAccent: "#FFF1C7",
    ink: "#3B2F2A",
    muted: "#7A6A5F",
    accent: "#A85A0D",
    accentSoft: "#FFE29A",
    hookBg: "#3B2F2A",
    captionBg: "rgba(59, 47, 42, 0.93)",
    highlight: "#FFD95A",
  },
  aip: {
    bg: "#F7F4EE",
    bgAccent: "#E8EEFF",
    ink: "#1F242B",
    muted: "#525B67",
    accent: "#2F5BEA",
    accentSoft: "#DCE5FF",
    hookBg: "#2F5BEA",
    captionBg: "rgba(22, 27, 34, 0.92)",
    highlight: "#FFD166",
  },
  sci_viz: {
    bg: "#F4F6F9",
    bgAccent: "#E3EFFA",
    ink: "#141D2B",
    muted: "#4B596B",
    accent: "#0F4C81",
    accentSoft: "#D6E8F8",
    hookBg: "#0F4C81",
    captionBg: "rgba(18, 28, 42, 0.92)",
    highlight: "#7DD3FC",
  },
  kids_sci: {
    bg: "#FDF8F0",
    bgAccent: "#FCEEE8",
    ink: "#2B2520",
    muted: "#62584E",
    accent: "#E86F51",
    accentSoft: "#FADBD0",
    hookBg: "#E86F51",
    captionBg: "rgba(43, 37, 32, 0.90)",
    highlight: "#FDE047",
  },
};

const SceneVisual: React.FC<{
  scene: VideoScene;
  themeKey: ExplainerProps["theme"];
  orientation: ExplainerProps["orientation"];
}> = ({ scene, themeKey, orientation }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const t = THEMES[themeKey] ?? THEMES.life_ai;

  const enter = spring({
    frame,
    fps,
    config: { damping: 18, stiffness: 130, mass: 0.9 },
  });

  const translateY = interpolate(enter, [0, 1], [48, 0]);
  const cardOpacity = interpolate(frame, [0, 10], [0, 1], {
    extrapolateRight: "clamp",
  });
  const exitOpacity = interpolate(
    frame,
    [Math.max(0, scene.durationFrames - 8), scene.durationFrames],
    [1, 0],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
  );
  const kenBurns = interpolate(frame, [0, scene.durationFrames], [1.0, 1.032], {
    extrapolateRight: "clamp",
    easing: Easing.out(Easing.quad),
  });

  const currentMs = (frame / fps) * 1000;
  const activeCaption = scene.captions.find(
    (c) => currentMs >= c.startMs && currentMs <= c.endMs + 120
  );

  // Hook banner only shows in first ~2.8s when provided
  const hookVisible = Boolean(scene.hookBanner && frame < Math.min(scene.durationFrames, Math.round(2.8 * fps)));
  const hookScale = spring({
    frame,
    fps,
    config: { damping: 14, stiffness: 160 },
  });

  if (orientation === "vertical") {
    return (
      <AbsoluteFill style={{ opacity: cardOpacity * exitOpacity }}>
        {/* Center stage card (leaves safe top ~210px and bottom ~340px for platform UI + captions) */}
        <div
          style={{
            position: "absolute",
            top: 220,
            left: 58,
            right: 58,
            bottom: 360,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            transform: `translateY(${translateY}px)`,
          }}
        >
          <div
            style={{
              width: "100%",
              height: "100%",
              borderRadius: 34,
              overflow: "hidden",
              boxShadow: "0 24px 60px rgba(20, 26, 36, 0.16)",
              border: `3px solid ${t.ink}`,
              background: "#FFFFFF",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            <Img
              src={staticFile(scene.image)}
              style={{
                width: "100%",
                height: "100%",
                objectFit: "contain",
                transform: `scale(${kenBurns})`,
              }}
            />
          </div>
        </div>

        {/* Golden 3-second impact hook banner */}
        {hookVisible && (
          <div
            style={{
              position: "absolute",
              top: 168,
              left: 0,
              right: 0,
              display: "flex",
              justifyContent: "center",
              transform: `scale(${interpolate(hookScale, [0, 1], [0.85, 1])})`,
            }}
          >
            <div
              style={{
                background: t.hookBg,
                color: "#FFFFFF",
                fontSize: 34,
                fontWeight: 900,
                padding: "12px 30px",
                borderRadius: 999,
                boxShadow: "0 10px 26px rgba(20, 42, 34, 0.28)",
                letterSpacing: 0.5,
              }}
            >
              {scene.hookBanner}
            </div>
          </div>
        )}

        {/* Synchronized high-contrast caption pill (above Douyin/Shipinhao bottom safe zone) */}
        {activeCaption && (
          <div
            style={{
              position: "absolute",
              bottom: 195,
              left: 48,
              right: 48,
              display: "flex",
              justifyContent: "center",
            }}
          >
            <div
              style={{
                background: t.captionBg,
                color: "#FFFFFF",
                fontSize: 42,
                lineHeight: 1.38,
                fontWeight: 800,
                textAlign: "center",
                padding: "16px 30px",
                borderRadius: 20,
                borderBottom: `4px solid ${t.highlight}`,
                boxShadow: "0 12px 32px rgba(0, 0, 0, 0.24)",
                maxWidth: "96%",
              }}
            >
              {activeCaption.text}
            </div>
          </div>
        )}
      </AbsoluteFill>
    );
  }

  // Horizontal 1920x1080 (Bilibili / YouTube)
  const isWide = Boolean(scene.wideImage);
  return (
    <AbsoluteFill style={{ opacity: cardOpacity * exitOpacity }}>
      <div
        style={{
          position: "absolute",
          top: 118,
          left: 72,
          right: 72,
          bottom: 165,
          display: "flex",
          gap: 44,
          alignItems: "center",
          justifyContent: "center",
          transform: `translateY(${translateY * 0.6}px)`,
        }}
      >
        <div
          style={{
            flex: isWide ? 1 : "0 0 600px",
            height: "100%",
            borderRadius: 24,
            overflow: "hidden",
            boxShadow: "0 18px 46px rgba(20, 26, 36, 0.14)",
            border: `2.5px solid ${t.ink}`,
            background: "#FFFFFF",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          <Img
            src={staticFile(scene.image)}
            style={{
              width: "100%",
              height: "100%",
              objectFit: "contain",
              transform: `scale(${kenBurns})`,
            }}
          />
        </div>

        {!isWide && (
          <div
            style={{
              flex: 1,
              display: "flex",
              flexDirection: "column",
              gap: 24,
              justifyContent: "center",
            }}
          >
            <div
              style={{
                display: "inline-flex",
                alignSelf: "flex-start",
                background: t.accentSoft,
                color: t.accent,
                fontSize: 28,
                fontWeight: 800,
                padding: "8px 22px",
                borderRadius: 12,
              }}
            >
              {scene.chapter}
            </div>
            {scene.hookBanner && (
              <div style={{ fontSize: 46, fontWeight: 900, lineHeight: 1.25, color: t.ink }}>
                {scene.hookBanner}
              </div>
            )}
            {scene.bullets && scene.bullets.length > 0 && (
              <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
                {scene.bullets.map((b, i) => (
                  <div
                    key={i}
                    style={{
                      display: "flex",
                      alignItems: "flex-start",
                      gap: 14,
                      background: "#FFFFFF",
                      border: "1.8px solid #D8D3C8",
                      borderRadius: 16,
                      padding: "16px 22px",
                      fontSize: 30,
                      lineHeight: 1.45,
                      fontWeight: 700,
                      color: t.ink,
                    }}
                  >
                    <span
                      style={{
                        width: 14,
                        height: 14,
                        borderRadius: "50%",
                        background: t.accent,
                        marginTop: 14,
                        flexShrink: 0,
                      }}
                    />
                    <span>{b}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {activeCaption && (
        <div
          style={{
            position: "absolute",
            bottom: 44,
            left: 90,
            right: 90,
            display: "flex",
            justifyContent: "center",
          }}
        >
          <div
            style={{
              background: t.captionBg,
              color: "#FFFFFF",
              fontSize: 38,
              lineHeight: 1.35,
              fontWeight: 800,
              textAlign: "center",
              padding: "14px 32px",
              borderRadius: 16,
              borderBottom: `4px solid ${t.highlight}`,
            }}
          >
            {activeCaption.text}
          </div>
        </div>
      )}
    </AbsoluteFill>
  );
};

export const ExplainerVideo: React.FC<ExplainerProps> = (props) => {
  const frame = useCurrentFrame();
  const { width, height } = useVideoConfig();
  const t = THEMES[props.theme] ?? THEMES.life_ai;
  const progress = Math.min(1, frame / Math.max(1, props.totalFrames - 1));

  const currentScene =
    props.scenes.find(
      (s) => frame >= s.startFrame && frame < s.startFrame + s.durationFrames
    ) ?? props.scenes[props.scenes.length - 1];

  const isVertical = props.orientation === "vertical";
  const orbShift = interpolate(frame, [0, props.totalFrames], [0, 90]);

  return (
    <AbsoluteFill
      style={{
        background: t.bg,
        fontFamily:
          '"PingFang SC", "Hiragino Sans GB", "Noto Sans SC", -apple-system, sans-serif',
        color: t.ink,
        overflow: "hidden",
      }}
    >
      {/* Subtle animated ambient background accents */}
      <div
        style={{
          position: "absolute",
          top: -120 + orbShift,
          right: -120,
          width: isVertical ? 520 : 640,
          height: isVertical ? 520 : 640,
          borderRadius: "50%",
          background: t.bgAccent,
          opacity: 0.75,
        }}
      />
      <div
        style={{
          position: "absolute",
          bottom: -140 - orbShift * 0.5,
          left: -140,
          width: isVertical ? 480 : 560,
          height: isVertical ? 480 : 560,
          borderRadius: "50%",
          background: t.accentSoft,
          opacity: 0.5,
        }}
      />

      {/* Top status bar: badge + current chapter + progress bar */}
      <div
        style={{
          position: "absolute",
          top: isVertical ? 76 : 36,
          left: isVertical ? 58 : 72,
          right: isVertical ? 58 : 72,
          display: "flex",
          flexDirection: "column",
          gap: 14,
          zIndex: 10,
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
                  width: isVertical ? 52 : 44,
                  height: isVertical ? 52 : 44,
                  borderRadius: "50%",
                  border: `2.5px solid ${t.accent}`,
                  objectFit: "cover",
                }}
              />
            )}
            {props.brandName && (
              <span
                style={{
                  color: t.accent,
                  fontSize: isVertical ? 30 : 25,
                  fontWeight: 900,
                  letterSpacing: 0.4,
                }}
              >
                {props.brandName}
              </span>
            )}
            <span
              style={{
                background: t.accent,
                color: "#FFFFFF",
                fontSize: isVertical ? 25 : 22,
                fontWeight: 800,
                padding: "7px 20px",
                borderRadius: 999,
              }}
            >
              {props.badge}
            </span>
            {props.seriesTag && (
              <span
                style={{
                  color: t.muted,
                  fontSize: isVertical ? 24 : 20,
                  fontWeight: 700,
                }}
              >
                {props.seriesTag}
              </span>
            )}
          </div>
          {currentScene && (
            <div
              style={{
                color: t.ink,
                fontSize: isVertical ? 28 : 24,
                fontWeight: 800,
              }}
            >
              {currentScene.chapter}
            </div>
          )}
        </div>
        {/* Progress bar */}
        <div
          style={{
            width: "100%",
            height: 8,
            borderRadius: 999,
            background: "rgba(31, 36, 43, 0.10)",
            overflow: "hidden",
          }}
        >
          <div
            style={{
              width: `${progress * 100}%`,
              height: "100%",
              background: t.accent,
              borderRadius: 999,
            }}
          />
        </div>
      </div>

      {/* Render each scene with its own synchronized audio + visual */}
      {props.scenes.map((scene) => (
        <Sequence
          key={scene.id}
          from={scene.startFrame}
          durationInFrames={scene.durationFrames}
        >
          <SceneVisual
            scene={scene}
            themeKey={props.theme}
            orientation={props.orientation}
          />
          <Audio src={staticFile(scene.audio)} />
        </Sequence>
      ))}

      {/* Compliance AI disclosure watermark (GB 45438-2025) */}
      <div
        style={{
          position: "absolute",
          bottom: isVertical ? 115 : 22,
          right: isVertical ? 58 : 72,
          fontSize: isVertical ? 22 : 18,
          fontWeight: 600,
          color: "rgba(82, 91, 103, 0.72)",
          zIndex: 10,
        }}
      >
        {props.aiLabel || "一眼AI生活 · AI 辅助制作"}
      </div>

      {/* Hidden dimensions safeguard comment: renders cleanly at width x height */}
      <div style={{ display: "none" }}>{`${width}x${height}`}</div>
    </AbsoluteFill>
  );
};
