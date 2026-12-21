export const VIDEO_WIDTH = 1080;
export const VIDEO_HEIGHT = 1920;
export const VIDEO_FPS = 60;

export const FONTS = {
  enRound: '"Arial Rounded MT Bold", "Trebuchet MS", Arial, sans-serif',
  zhSong: '"Songti SC", "STSong", serif',
  zhSans: '"PingFang SC", "Hiragino Sans GB", sans-serif',
  enSerif: 'Georgia, serif',
} as const;

export const COLORS = {
  warm: "#ffe28a",
  cream: "#fff9e9",
  ivory: "#fffaf0",
  gold: "#ffcd61",
  yellow: "#ffdb58",
  highlight: "#ffdc65",
  ink: "#17142a",
  sparkInk: "#17152b",
  titleInk: "#412323",
  tealBg: "#143f40f5",
  tealDeep: "#0d3e3ef2",
} as const;

export const GLINT_PATH =
  "M0 -1 Q.07 -.10 .77 0 Q.07 .08 0 1 Q-.08 .08 -.77 0 Q-.07 -.08 0 -1";

export const SPARK_SHINE_PATH =
  "M0 -1 Q.08 -.09 .82 0 Q.086 .066 0 1 Q-.077 .066 -.82 0 Q-.081 -.09 0 -1 Z";

export const clamp = (x: number): number => Math.min(1, Math.max(0, x));

export const easeOutCubic = (x: number): number => 1 - (1 - clamp(x)) ** 3;

export const bellPulse = (x: number, sigma: number): number =>
  Math.exp(-((x / sigma) ** 2));

let measureCanvas: HTMLCanvasElement | null = null;

export function measureEnWidth(line: string, fontFamily: string = FONTS.enRound): number {
  if (!measureCanvas) {
    measureCanvas = document.createElement("canvas");
  }
  const ctx = measureCanvas.getContext("2d");
  if (!ctx) return Math.max(1, line.length * 0.55);
  ctx.font = `100px ${fontFamily}`;
  return Math.max(0.1, ctx.measureText(line).width / 100);
}
