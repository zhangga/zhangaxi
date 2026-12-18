import React from "react";
import {
  AbsoluteFill,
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

export interface IpCaption {
  startMs: number;
  endMs: number;
  text: string;
}

export type CameraMotion =
  | "zoom-in"
  | "zoom-out"
  | "pan-left"
  | "pan-right"
  | "gentle-bob"
  | "punch-in";

export interface IpShot {
  id: string;
  speaker: "narrator" | "pupu" | "nuomi";
  speakerLabel: string;
  mediaType: "video" | "image";
  mediaSrc: string; // relative path in public/, e.g. "job/shot-01.mp4" or "job/shot-01.png"
  audioSrc?: string; // optional TTS voiceover path in public/
  keepNativeAudio?: boolean;
  nativeAudioVolume?: number;
  motion?: CameraMotion;
  captionStyle?: "dialogue" | "inner" | "punchline";
  startFrame: number;
  durationFrames: number;
  captions: IpCaption[];
}

export type IpVlogProps = {
  orientation: "vertical" | "horizontal";
  brandName: string;
  brandAvatar: string;
  episodeTag: string; // e.g. "合租小日子 · EP01"
  hookTitle: string; // Shown IMMEDIATELY at Frame 0 for first ~2.5s (no fade-in!)
  hookSubtitle?: string;
  outroPrompt?: string; // Shown on last 2s for comment engagement
  aiLabel: string;
  totalFrames: number;
  shots: IpShot[];
};

const FONT_STACK =
  '"PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif';

const SPEAKER_THEMES = {
  pupu: {
    pillBg: "#6B4E3D",
    pillBorder: "#F5C860",
    pillText: "#FFF8EB",
    dot: "#FFB84D",
    boxBg: "rgba(44, 33, 27, 0.86)",
    accent: "#FFE29A",
  },
  nuomi: {
    pillBg: "#E87A90",
    pillBorder: "#FFD1DC",
    pillText: "#FFFFFF",
    dot: "#FFF0F3",
    boxBg: "rgba(56, 32, 42, 0.86)",
    accent: "#FFD6E0",
  },
  narrator: {
    pillBg: "#3B2F2A",
    pillBorder: "#FFE29A",
    pillText: "#FFE29A",
    dot: "#FFE29A",
    boxBg: "rgba(42, 33, 29, 0.84)",
    accent: "#FFE29A",
  },
} as const;

const ShotVisual: React.FC<{
  shot: IpShot;
  localFrame: number;
}> = ({ shot, localFrame }) => {
  const dur = Math.max(1, shot.durationFrames);
  const progress = interpolate(localFrame, [0, dur], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  if (shot.mediaType === "video") {
    return (
      <AbsoluteFill>
        <OffthreadVideo
          src={staticFile(shot.mediaSrc)}
          muted={!shot.keepNativeAudio}
          volume={shot.nativeAudioVolume ?? 0.22}
          style={{
            width: "100%",
            height: "100%",
            objectFit: "cover",
          }}
        />
      </AbsoluteFill>
    );
  }

  // Smooth Ken Burns cinematic motion for 3D animated keyframe stills
  const motion = shot.motion || "zoom-in";
  let scale = 1.05;
  let tx = 0;
  let ty = 0;

  if (motion === "zoom-in") {
    scale = interpolate(progress, [0, 1], [1.02, 1.12]);
  } else if (motion === "zoom-out") {
    scale = interpolate(progress, [0, 1], [1.13, 1.02]);
  } else if (motion === "pan-left") {
    scale = 1.1;
    tx = interpolate(progress, [0, 1], [28, -28]);
  } else if (motion === "pan-right") {
    scale = 1.1;
    tx = interpolate(progress, [0, 1], [-28, 28]);
  } else if (motion === "punch-in") {
    scale = interpolate(progress, [0, 0.25, 1], [1.0, 1.14, 1.18]);
  } else if (motion === "gentle-bob") {
    scale = interpolate(progress, [0, 1], [1.04, 1.09]);
    ty = Math.sin(progress * Math.PI * 2) * 10;
  }

  return (
    <AbsoluteFill style={{ overflow: "hidden", backgroundColor: "#2A211D" }}>
      <Img
        src={staticFile(shot.mediaSrc)}
        style={{
          width: "100%",
          height: "100%",
          objectFit: "cover",
          transform: `translate3d(${tx}px, ${ty}px, 0) scale(${scale})`,
          transformOrigin: "center center",
        }}
      />
    </AbsoluteFill>
  );
};

const SubtitleBar: React.FC<{
  shot: IpShot;
  localFrame: number;
  fps: number;
  isVertical: boolean;
}> = ({ shot, localFrame, fps, isVertical }) => {
  const localMs = (localFrame / fps) * 1000;
  const active =
    shot.captions.find((c) => localMs >= c.startMs && localMs <= c.endMs) ||
    shot.captions[shot.captions.length - 1];

  if (!active || !active.text.trim()) return null;

  const theme = SPEAKER_THEMES[shot.speaker] || SPEAKER_THEMES.narrator;
  const pop = spring({
    frame: Math.max(0, localFrame - Math.round((active.startMs / 1000) * fps)),
    fps,
    config: { damping: 18, stiffness: 220, mass: 0.6 },
  });
  const scale = interpolate(pop, [0, 1], [0.95, 1.0]);

  return (
    <div
      style={{
        position: "absolute",
        left: isVertical ? 56 : 160,
        right: isVertical ? 56 : 160,
        bottom: isVertical ? 270 : 92, // Clear of Douyin/Shipinhao bottom caption & sidebar UI
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        pointerEvents: "none",
      }}
    >
      <div
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: 10,
          padding: "7px 20px",
          borderRadius: 999,
          background: theme.pillBg,
          border: `2px solid ${theme.pillBorder}`,
          color: theme.pillText,
          fontSize: isVertical ? 28 : 24,
          fontWeight: 800,
          letterSpacing: "0.04em",
          marginBottom: 12,
          boxShadow: "0 6px 18px rgba(0,0,0,0.28)",
        }}
      >
        <span
          style={{
            width: 11,
            height: 11,
            borderRadius: "50%",
            background: theme.dot,
            display: "inline-block",
          }}
        />
        <span>{shot.speakerLabel}</span>
      </div>

      <div
        style={{
          transform: `scale(${scale})`,
          padding: isVertical ? "20px 30px" : "16px 28px",
          borderRadius: 24,
          background: theme.boxBg,
          border: `2.5px solid ${theme.accent}`,
          boxShadow: "0 12px 32px rgba(0, 0, 0, 0.35)",
          textAlign: "center",
          maxWidth: "100%",
        }}
      >
        <span
          style={{
            color: shot.captionStyle === "punchline" ? "#FFE29A" : "#FFFDF8",
            fontSize: isVertical ? 44 : 38,
            fontWeight: 900,
            lineHeight: 1.32,
            letterSpacing: "0.02em",
            textShadow: "0 2px 8px rgba(0,0,0,0.45)",
          }}
        >
          {active.text}
        </span>
      </div>
    </div>
  );
};

export const IpVlogVideo: React.FC<IpVlogProps> = ({
  orientation,
  brandName,
  brandAvatar,
  episodeTag,
  hookTitle,
  hookSubtitle,
  outroPrompt,
  aiLabel,
  totalFrames,
  shots,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const isVertical = orientation !== "horizontal";

  // Frame-0 INSTANT hook banner (100% opaque at frame 0 — eliminates white fade-in bounce!)
  const hookEndFrame = Math.min(Math.round(fps * 2.8), Math.max(45, totalFrames - 30));
  const hookOpacity = interpolate(
    frame,
    [0, hookEndFrame - 10, hookEndFrame],
    [1, 1, 0],
    { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
  );

  // Subtle outro engagement prompt on final 2.5 seconds
  const outroStartFrame = Math.max(hookEndFrame + 10, totalFrames - Math.round(fps * 2.6));
  const outroOpacity = outroPrompt
    ? interpolate(frame, [outroStartFrame, outroStartFrame + 10], [0, 1], {
        extrapolateLeft: "clamp",
        extrapolateRight: "clamp",
      })
    : 0;

  return (
    <AbsoluteFill
      style={{
        backgroundColor: "#2A211D",
        fontFamily: FONT_STACK,
        overflow: "hidden",
      }}
    >
      {/* Video / Keyframe shots layer */}
      {shots.map((shot) => (
        <Sequence
          key={shot.id}
          from={shot.startFrame}
          durationInFrames={shot.durationFrames}
        >
          <ShotLayer shot={shot} fps={fps} isVertical={isVertical} />
        </Sequence>
      ))}

      {/* Subtle warm top & bottom gradient scrims for guaranteed text readability */}
      <div
        style={{
          position: "absolute",
          top: 0,
          left: 0,
          right: 0,
          height: isVertical ? 320 : 180,
          background:
            "linear-gradient(180deg, rgba(28,20,16,0.62) 0%, rgba(28,20,16,0.18) 55%, rgba(28,20,16,0) 100%)",
          pointerEvents: "none",
        }}
      />
      <div
        style={{
          position: "absolute",
          bottom: 0,
          left: 0,
          right: 0,
          height: isVertical ? 520 : 240,
          background:
            "linear-gradient(0deg, rgba(28,20,16,0.72) 0%, rgba(28,20,16,0.28) 55%, rgba(28,20,16,0) 100%)",
          pointerEvents: "none",
        }}
      />

      {/* Persistent Brand Pill (top-left) + AI Disclosure Pill (top-right) */}
      <div
        style={{
          position: "absolute",
          top: isVertical ? 76 : 36,
          left: isVertical ? 44 : 48,
          right: isVertical ? 44 : 48,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          pointerEvents: "none",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 14,
            padding: "10px 22px 10px 12px",
            borderRadius: 999,
            background: "rgba(42, 33, 29, 0.72)",
            border: "2px solid rgba(255, 226, 154, 0.7)",
            backdropFilter: "blur(8px)",
          }}
        >
          {brandAvatar ? (
            <Img
              src={staticFile(brandAvatar)}
              style={{
                width: 48,
                height: 48,
                borderRadius: "50%",
                objectFit: "cover",
                border: "2px solid #FFE29A",
              }}
            />
          ) : null}
          <div style={{ display: "flex", flexDirection: "column" }}>
            <span
              style={{
                color: "#FFFBF2",
                fontSize: 24,
                fontWeight: 800,
                lineHeight: 1.15,
              }}
            >
              {brandName}
            </span>
            <span
              style={{
                color: "#FFE29A",
                fontSize: 18,
                fontWeight: 700,
                lineHeight: 1.2,
              }}
            >
              {episodeTag}
            </span>
          </div>
        </div>

        <div
          style={{
            padding: "8px 16px",
            borderRadius: 999,
            background: "rgba(0, 0, 0, 0.45)",
            border: "1px solid rgba(255, 255, 255, 0.28)",
            color: "rgba(255, 251, 242, 0.88)",
            fontSize: 18,
            fontWeight: 600,
          }}
        >
          {aiLabel}
        </div>
      </div>

      {/* Frame-0 Bold Hook Banner (0s ~ 2.8s, ZERO fade-in delay!) */}
      {hookTitle && hookOpacity > 0.01 ? (
        <div
          style={{
            position: "absolute",
            top: isVertical ? 196 : 124,
            left: isVertical ? 44 : 140,
            right: isVertical ? 44 : 140,
            opacity: hookOpacity,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            pointerEvents: "none",
          }}
        >
          <div
            style={{
              padding: isVertical ? "22px 32px" : "18px 34px",
              borderRadius: 28,
              background: "linear-gradient(135deg, #FFE29A 0%, #FFD066 100%)",
              border: "4px solid #3B2F2A",
              boxShadow: "0 14px 34px rgba(0, 0, 0, 0.42)",
              textAlign: "center",
            }}
          >
            <div
              style={{
                color: "#2A211D",
                fontSize: isVertical ? 48 : 42,
                fontWeight: 900,
                lineHeight: 1.24,
                letterSpacing: "0.01em",
              }}
            >
              {hookTitle}
            </div>
            {hookSubtitle ? (
              <div
                style={{
                  marginTop: 8,
                  color: "#85460A",
                  fontSize: isVertical ? 26 : 22,
                  fontWeight: 800,
                }}
              >
                {hookSubtitle}
              </div>
            ) : null}
          </div>
        </div>
      ) : null}

      {/* Outro Comment Prompt Pill */}
      {outroPrompt && outroOpacity > 0.01 ? (
        <div
          style={{
            position: "absolute",
            bottom: isVertical ? 150 : 28,
            left: 56,
            right: 56,
            opacity: outroOpacity,
            display: "flex",
            justifyContent: "center",
            pointerEvents: "none",
          }}
        >
          <div
            style={{
              padding: "14px 28px",
              borderRadius: 999,
              background: "#FFE29A",
              border: "3px solid #3B2F2A",
              color: "#2A211D",
              fontSize: isVertical ? 28 : 24,
              fontWeight: 900,
              boxShadow: "0 8px 24px rgba(0,0,0,0.35)",
            }}
          >
            {outroPrompt}
          </div>
        </div>
      ) : null}

      {/* Crisp thin progress bar at very bottom */}
      <div
        style={{
          position: "absolute",
          bottom: 0,
          left: 0,
          right: 0,
          height: 8,
          background: "rgba(255,255,255,0.18)",
        }}
      >
        <div
          style={{
            height: "100%",
            width: `${Math.min(100, (frame / Math.max(1, totalFrames)) * 100)}%`,
            background: "linear-gradient(90deg, #FFE29A, #FF9EAA)",
          }}
        />
      </div>
    </AbsoluteFill>
  );
};

const ShotLayer: React.FC<{
  shot: IpShot;
  fps: number;
  isVertical: boolean;
}> = ({ shot, fps, isVertical }) => {
  const localFrame = useCurrentFrame();
  return (
    <AbsoluteFill>
      <ShotVisual shot={shot} localFrame={localFrame} />
      {shot.audioSrc ? <Audio src={staticFile(shot.audioSrc)} volume={1.0} /> : null}
      <SubtitleBar shot={shot} localFrame={localFrame} fps={fps} isVertical={isVertical} />
    </AbsoluteFill>
  );
};
