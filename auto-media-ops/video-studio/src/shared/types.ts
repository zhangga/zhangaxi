export type SubtitlePosition = "bottom" | "middle" | "top";

export type EchoConfig = {
  /** Time (seconds) when it switches from listening to "轮到你啦". */
  promptAt: number;
  /** Label shown before promptAt (e.g. "跟蓝豆问" / "跟小满答"). */
  preLabel?: string;
  /** Label shown after promptAt (default: "轮到你啦"). */
  replyLabel?: string;
  /** "bar" = progress bar + waveform (long story); "stars" = 3-star countdown (35s spark). */
  style?: "bar" | "stars";
};

export type StoryCue = {
  id: number;
  start: number;
  end: number;
  enter?: number;
  exit?: number;
  en: string;
  zh: string;
  kw?: string;
  position?: SubtitlePosition;
  bottomOffset?: number;
  echo?: EchoConfig;
  /** Optional per-word activation timestamps (seconds) for rhythmic counting lines. */
  wordTimes?: number[];
};

export type TitleCardConfig = {
  zh: string;
  en?: string;
  start: number;
  end: number;
  top?: number;
};

export type SparkHeadlineConfig = {
  prefix?: string;
  highlight: string;
  suffix?: string;
  end: number;
  top?: number;
  peakAt?: number;
};

export type InvitationConfig = {
  start: number;
  end?: number;
  prefix?: string;
  highlight?: string;
  top?: number;
  variant?: "story" | "spark";
};

export type BurstEvent = {
  at: number;
  x: number;
  y: number;
  gain?: number;
  hold?: number;
  ring?: boolean;
};

export type SnowRange = {
  start: number;
  end: number;
  mode?: "warp" | "drift";
  count?: number;
};

export type StoryTemplateProps = {
  mode?: "alpha" | "board";
  durationSeconds?: number;
  cues: StoryCue[];
  titleCard?: TitleCardConfig;
  invitation?: InvitationConfig;
  bursts?: BurstEvent[];
  flashes?: number[];
  snow?: SnowRange[];
};

export type SparkTemplateProps = {
  durationSeconds?: number;
  cues: StoryCue[];
  headline?: SparkHeadlineConfig;
  invitation?: InvitationConfig;
  bursts?: BurstEvent[];
  flashes?: number[];
  snow?: SnowRange[];
};
