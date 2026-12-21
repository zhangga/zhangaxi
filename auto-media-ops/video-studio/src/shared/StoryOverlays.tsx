import React from "react";
import { AbsoluteFill } from "remotion";
import {
  bellPulse,
  clamp,
  COLORS,
  easeOutCubic,
  FONTS,
  GLINT_PATH,
  measureEnWidth,
  SPARK_SHINE_PATH,
} from "./theme";
import type {
  EchoConfig,
  InvitationConfig,
  SparkHeadlineConfig,
  StoryCue,
  TitleCardConfig,
} from "./types";

export const Scrollwork: React.FC = () => (
  <svg
    width="630"
    height="78"
    viewBox="-315 -39 630 78"
    style={{ display: "block", margin: "0 auto", overflow: "visible" }}
  >
    {[-1, 1].map((r) => (
      <g key={r} transform={`scale(${r},1)`} fill={COLORS.warm}>
        <path d="M40 6 C92 13 145 -3 197 2 C231 5 256 7 301 3 C200 16 139 3 98 11 Q63 15 40 6" />
        <path d="M124 7 Q77 3 65 -12 Q101 -13 124 7 M72 10 Q67 23 45 23 Q56 9 72 10 M198 3 Q174 -10 152 -7 Q170 5 198 3" />
        <circle cx={33} cy={4} r={3.6} />
        <circle cx={311} cy={2} r={2.6} />
      </g>
    ))}
    <path d={GLINT_PATH} transform="scale(32 34)" fill={COLORS.warm} />
  </svg>
);

export const TitleCard: React.FC<{ t: number; config: TitleCardConfig }> = ({ t, config }) => {
  if (t < config.start || t > config.end) return null;
  const p = easeOutCubic((t - config.start) / 0.54);
  const out = clamp((config.end - t) / 0.32);
  return (
    <AbsoluteFill
      style={{
        textAlign: "center",
        opacity: p * out,
        background:
          "linear-gradient(180deg,rgba(15,13,40,.18),rgba(15,16,38,.61) 21%,transparent 43%)",
      }}
    >
      <div
        style={{
          position: "absolute",
          top: config.top ?? 530,
          left: 0,
          right: 0,
          transform: `translateY(${(1 - p) * 27}px)`,
          filter: "drop-shadow(0 5px 10px #110c25)",
        }}
      >
        <Scrollwork />
        <div
          style={{
            color: COLORS.cream,
            fontSize: 113,
            lineHeight: 1.26,
            letterSpacing: 6,
            fontWeight: 900,
            fontFamily: FONTS.zhSong,
            textShadow: "0 4px 0 #753d22, 0 0 19px #461709",
          }}
        >
          {config.zh}
        </div>
        {config.en ? (
          <div
            style={{
              color: COLORS.warm,
              fontFamily: FONTS.enSerif,
              fontStyle: "italic",
              fontSize: 53,
              marginTop: 14,
            }}
          >
            {config.en}
          </div>
        ) : null}
      </div>
    </AbsoluteFill>
  );
};

export const SparkHeadline: React.FC<{ t: number; config: SparkHeadlineConfig }> = ({
  t,
  config,
}) => {
  if (t >= config.end) return null;
  const alpha = clamp((config.end - t) / 0.22);
  const peakAt = config.peakAt ?? 0.66;
  const zoom = 1 + 0.065 * bellPulse(t - peakAt, 0.096) + 0.035 * bellPulse(t - 0.13, 0.1);
  return (
    <AbsoluteFill
      style={{
        opacity: alpha,
        background:
          "linear-gradient(180deg,rgba(21,11,29,.16),rgba(16,10,32,.32) 15%,transparent 33%)",
      }}
    >
      <div
        style={{
          position: "absolute",
          top: config.top ?? 212,
          left: 0,
          width: "100%",
          textAlign: "center",
          fontFamily: FONTS.zhSans,
          fontWeight: 900,
          fontSize: 119,
          letterSpacing: 1,
          color: COLORS.ivory,
          WebkitTextStroke: `14px ${COLORS.titleInk}`,
          paintOrder: "stroke fill",
          textShadow: `0px 9px 0px ${COLORS.titleInk},0px 14px 14px #2e101ce0`,
          transform: `rotate(-3deg) scale(${zoom})`,
          whiteSpace: "nowrap",
        }}
      >
        {config.prefix ?? ""}
        <span style={{ color: "#ffdc6d", fontSize: 137 }}>{config.highlight}</span>
        {config.suffix ? (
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
            {config.suffix}
          </span>
        ) : null}
      </div>
    </AbsoluteFill>
  );
};

export const EchoPrompt: React.FC<{ t: number; cue: StoryCue; echo: EchoConfig }> = ({
  t,
  cue,
  echo,
}) => {
  const reply = t >= echo.promptAt;
  const p = clamp((t - echo.promptAt) / Math.max(0.1, cue.end - echo.promptAt));
  const label = reply ? echo.replyLabel ?? "轮到你啦" : echo.preLabel ?? "一起读";
  const color = reply ? "#ffd76c" : COLORS.cream;

  if (echo.style === "stars") {
    const countdownStart = Math.max(cue.start, echo.promptAt);
    const elapsed = Math.max(0, t - countdownStart);
    const step = Math.max(0.25, (cue.end - countdownStart) / 3);
    return (
      <div
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: 19,
          background: COLORS.tealDeep,
          color: reply ? "#ffd76c" : COLORS.ivory,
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
        {label}
        <svg width={130} height={42} viewBox="0 0 130 42">
          {[0, 1, 2].map((m) => (
            <path
              key={m}
              d={SPARK_SHINE_PATH}
              fill={!reply || elapsed < step * (m + 1) ? "#ffda66" : "#61837b"}
              transform={`translate(${20 + m * 44} 21) scale(16 19)`}
            />
          ))}
        </svg>
      </div>
    );
  }

  return (
    <div
      style={{
        position: "absolute",
        left: 0,
        right: 0,
        bottom: 575,
        display: "flex",
        justifyContent: "center",
        opacity: easeOutCubic((t - cue.start) / 0.16),
      }}
    >
      <div
        style={{
          width: 375,
          height: 100,
          position: "relative",
          borderRadius: 55,
          background: COLORS.tealBg,
          border: "4px solid #ffda88",
          boxShadow: "0 6px 16px #21112ca0",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          gap: 23,
          transform: `scale(${1 + 0.056 * bellPulse(t - echo.promptAt, 0.15)})`,
        }}
      >
        <svg width="59" height="56" viewBox="0 0 59 56">
          {[0, 1, 2, 3, 4].map((i) => {
            const amp = [10, 16, 24, 16, 10][i] * (0.72 + 0.28 * Math.cos(t * 14 + i));
            return (
              <rect
                key={i}
                width={6}
                rx={3}
                x={3 + 11 * i}
                y={28 - amp}
                height={2 * amp}
                fill={color}
              />
            );
          })}
        </svg>
        <div
          style={{
            fontFamily: FONTS.zhSans,
            color,
            fontSize: 42,
            fontWeight: 700,
            letterSpacing: 3,
          }}
        >
          {label}
        </div>
      </div>
      {reply ? (
        <div
          style={{
            position: "absolute",
            top: 340,
            width: 500,
            height: 9,
            borderRadius: 6,
            background: "#fff9e952",
          }}
        >
          <div
            style={{
              width: `${100 * p}%`,
              height: "100%",
              borderRadius: 6,
              background: COLORS.gold,
              position: "relative",
            }}
          >
            <svg
              width="58"
              height="58"
              viewBox="-1 -1 2 2"
              style={{
                position: "absolute",
                right: -29,
                top: -24,
                filter: "drop-shadow(0px 1px 6px #ffb247)",
              }}
            >
              <path d={GLINT_PATH} fill="#fffacb" />
            </svg>
          </div>
        </div>
      ) : null}
    </div>
  );
};

export const BookInvitation: React.FC<{ t: number; config: InvitationConfig }> = ({ t, config }) => {
  if (t < config.start) return null;
  if (config.end !== undefined && t > config.end) return null;
  const prefix = config.prefix ?? "评论区留书名，";
  const highlight = config.highlight ?? "随机抽下一本";
  const fadeOut = config.end !== undefined ? clamp((config.end - t) / 0.16) : 1;

  if (config.variant === "spark") {
    const entry = easeOutCubic((t - config.start) / 0.25);
    return (
      <div
        style={{
          position: "absolute",
          top: config.top ?? 210,
          left: 120,
          right: 120,
          textAlign: "center",
          opacity: entry * fadeOut,
          transform: `translateY(${(entry - 1) * 33}px)`,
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
        {prefix}
        <span style={{ color: "#ffdc74" }}>{highlight}</span>
      </div>
    );
  }

  const u = easeOutCubic((t - config.start) / 0.43);
  return (
    <div
      style={{
        position: "absolute",
        top: config.top ?? 223,
        left: 148,
        right: 148,
        height: 105,
        display: "flex",
        justifyContent: "center",
        alignItems: "center",
        borderRadius: 60,
        border: "4px solid #fbd298",
        background: "#123e3df2",
        boxShadow: "0 6px 15px #18111ed0",
        opacity: u * fadeOut,
        transform: `translateY(${-45 + u * 45}px)`,
        color: COLORS.cream,
        fontFamily: FONTS.zhSans,
        fontSize: 44,
        fontWeight: 650,
        letterSpacing: 2,
      }}
    >
      <svg width="78" height="54" viewBox="0 0 78 54">
        <path
          d="M32 48C24 40 16 41 4 41V6Q25 5 32 13Q42 5 60 6V41Q41 41 32 48Z M32 13V47"
          fill="none"
          stroke={COLORS.warm}
          strokeWidth="4"
          strokeLinejoin="round"
        />
      </svg>
      <span>
        {prefix}
        <span style={{ color: COLORS.warm }}>{highlight}</span>
      </span>
    </div>
  );
};

export const BilingualSubtitle: React.FC<{ t: number; cue: StoryCue }> = ({ t, cue }) => {
  const enter = cue.enter ?? cue.start;
  const exit = cue.exit ?? cue.end;
  if (!cue.en || t < enter || t >= exit) return null;

  const alpha = clamp((t - enter + 0.02) / 0.08) * clamp((exit - t) / 0.082);
  const lines = cue.en.split("\n");
  const isEcho = Boolean(cue.echo);
  const maxWidth = Math.max(...lines.map((l) => measureEnWidth(l)));
  const size = Math.min(isEcho ? 105 : lines.length === 1 ? 91 : 77, Math.floor(900 / maxWidth));
  const accentWords = (cue.kw ?? "")
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean);

  const pos = cue.position ?? "bottom";
  const scrim =
    pos === "middle"
      ? "linear-gradient(180deg,transparent 37%,rgba(25,16,24,.4) 55%,transparent 68%)"
      : pos === "top"
        ? "linear-gradient(180deg,rgba(14,10,25,.5),transparent 42%)"
        : "linear-gradient(0deg,rgba(19,14,32,.33),rgba(21,14,30,.48) 22%, transparent 43%)";

  const bottom =
    cue.bottomOffset ?? (pos === "top" ? 1500 : pos === "middle" ? 716 : isEcho ? 339 : 354);

  return (
    <AbsoluteFill style={{ opacity: alpha }}>
      <div style={{ position: "absolute", inset: 0, background: scrim }} />
      <div
        style={{
          position: "absolute",
          bottom,
          left: 8,
          right: 20,
          transform: `translateY(${14 * (1 - easeOutCubic((t - enter) / 0.21))}px)`,
          textAlign: "center",
        }}
      >
        {cue.echo?.style === "stars" ? <EchoPrompt t={t} cue={cue} echo={cue.echo} /> : null}
        {lines.map((line, i) => (
          <div
            key={`${i}-${line}`}
            style={{
              fontFamily: FONTS.enRound,
              fontSize: size,
              lineHeight: 1.15,
              whiteSpace: "nowrap",
              fontWeight: 400,
              letterSpacing: 0,
              WebkitTextStroke: `10px ${COLORS.ink}`,
              paintOrder: "stroke fill",
              textShadow: `0 7px 0 ${COLORS.ink},0 9px 12px #17132aac`,
            }}
          >
            {line.split(" ").map((word, j) => {
              const normalized = word.toLowerCase().replace(/[,.!?…]/g, "");
              const timedAt = cue.wordTimes?.[j];
              const isTimed = timedAt !== undefined;
              const hit = isTimed ? t - timedAt : -1;
              const highlighted = isTimed
                ? hit >= 0
                : accentWords.includes(normalized) || word.includes("___");
              const pop = isTimed && hit >= 0 ? 0.12 * bellPulse(hit - 0.078, 0.117) : 0;
              return (
                <React.Fragment key={j}>
                  {j ? " " : null}
                  <span
                    style={{
                      display: "inline-block",
                      color: highlighted ? COLORS.highlight : COLORS.cream,
                      transform: `scale(${1 + pop})`,
                    }}
                  >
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
            letterSpacing: 2,
            color: "#fffdf5",
            fontWeight: 650,
            lineHeight: 1.3,
            marginTop: 19,
            WebkitTextStroke: `7px ${COLORS.ink}`,
            paintOrder: "stroke fill",
            textShadow: `0 4px 0 ${COLORS.ink},0 6px 8px #100e19`,
          }}
        >
          {cue.zh}
        </div>
      </div>
      {cue.echo && cue.echo.style !== "stars" ? (
        <EchoPrompt t={t} cue={cue} echo={cue.echo} />
      ) : null}
    </AbsoluteFill>
  );
};
