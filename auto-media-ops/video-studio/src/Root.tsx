import React from "react";
import { CalculateMetadataFunction, Composition } from "remotion";
import { ExplainerProps, ExplainerVideo } from "./ExplainerVideo";

const FPS = 30;

const defaultProps: ExplainerProps = {
  theme: "life_ai",
  orientation: "vertical",
  brandName: "一眼AI生活",
  brandIcon: "",
  badge: "清醒解焦虑",
  seriesTag: "一图看懂",
  title: "别乱充 AI 会员！一图看清 6 款免费额度",
  aiLabel: "一眼AI生活 · AI 辅助制作",
  totalFrames: 150,
  scenes: [],
};

const calcMeta: CalculateMetadataFunction<ExplainerProps> = async ({ props }) => {
  const duration = Math.max(30, props.totalFrames || 150);
  const isHorizontal = props.orientation === "horizontal";
  return {
    durationInFrames: duration,
    fps: FPS,
    width: isHorizontal ? 1920 : 1080,
    height: isHorizontal ? 1080 : 1920,
    props,
  };
};

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="VerticalExplainer"
        component={ExplainerVideo}
        durationInFrames={150}
        fps={FPS}
        width={1080}
        height={1920}
        defaultProps={{ ...defaultProps, orientation: "vertical" }}
        calculateMetadata={calcMeta}
      />
      <Composition
        id="HorizontalExplainer"
        component={ExplainerVideo}
        durationInFrames={150}
        fps={FPS}
        width={1920}
        height={1080}
        defaultProps={{ ...defaultProps, orientation: "horizontal" }}
        calculateMetadata={calcMeta}
      />
    </>
  );
};
