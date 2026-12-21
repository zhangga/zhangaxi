import React, { useLayoutEffect, useRef } from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { createMagicPainter } from "../shared/effects";
import { BilingualSubtitle, BookInvitation, SparkHeadline } from "../shared/StoryOverlays";
import { VIDEO_HEIGHT, VIDEO_WIDTH } from "../shared/theme";
import type { BurstEvent, SnowRange, SparkTemplateProps } from "../shared/types";

const SparkFxCanvas: React.FC<{
  t: number;
  bursts: BurstEvent[];
  snow: SnowRange[];
  flashes: number[];
}> = ({ t, bursts, snow, flashes }) => {
  const ref = useRef<HTMLCanvasElement>(null);
  useLayoutEffect(() => {
    const ctx = ref.current?.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, VIDEO_WIDTH, VIDEO_HEIGHT);
    const painter = createMagicPainter(ctx, "spark");
    for (const s of snow) painter.snow(t, s);
    for (const b of bursts) painter.burst(t, b);
    if (flashes.length) painter.flash(t, flashes, 0.37);
  }, [t, bursts, snow, flashes]);
  return (
    <canvas
      ref={ref}
      width={VIDEO_WIDTH}
      height={VIDEO_HEIGHT}
      style={{ position: "absolute", inset: 0 }}
    />
  );
};

export const SparkTemplate: React.FC<SparkTemplateProps> = ({
  cues = [],
  headline,
  invitation,
  bursts = [],
  flashes = [],
  snow = [],
}) => {
  const { fps } = useVideoConfig();
  const t = useCurrentFrame() / fps;
  const activeCue = cues.find((c) => t >= c.start && t < c.end);
  const hasFx =
    snow.some((s) => t >= s.start && t <= s.end) ||
    bursts.some((b) => t >= b.at - 0.3 && t <= b.at + (b.hold ?? 0.95) + 0.15) ||
    flashes.some((f) => Math.abs(t - f) < 0.35);

  return (
    <AbsoluteFill>
      {hasFx ? <SparkFxCanvas t={t} bursts={bursts} snow={snow} flashes={flashes} /> : null}
      {headline ? <SparkHeadline t={t} config={headline} /> : null}
      {activeCue ? <BilingualSubtitle t={t} cue={activeCue} /> : null}
      {invitation ? <BookInvitation t={t} config={{ variant: "spark", ...invitation }} /> : null}
    </AbsoluteFill>
  );
};

export const DEFAULT_SPARK_PROPS: SparkTemplateProps = {
  durationSeconds: 35,
  cues: [],
  bursts: [],
  flashes: [],
  snow: [],
};
