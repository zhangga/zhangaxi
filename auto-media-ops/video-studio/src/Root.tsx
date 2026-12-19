import React from "react";
import { CalculateMetadataFunction, Composition } from "remotion";
import { ExplainerProps, ExplainerVideo } from "./ExplainerVideo";
import { ChatDramaProps, ChatDramaVideo } from "./ChatDramaVideo";
import { KineticDebunkProps, KineticDebunkVideo } from "./KineticDebunkVideo";
import { IpVlogProps, IpVlogVideo } from "./IpVlogVideo";
import { HybridNoirProps, HybridNoirVideo } from "./HybridNoirVideo";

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

const defaultChatProps: ChatDramaProps = {
  brandName: "一眼AI生活",
  brandIcon: "",
  badge: "热点对话剧场",
  hookTitle: "看完新模型想花1999买AI课？先听劝！",
  chatRoomTitle: "清醒打工群 (3)",
  leftAvatarLabel: "阿强",
  aiLabel: "一眼AI生活 · AI 辅助制作",
  totalFrames: 150,
  turns: [],
};

const defaultDebunkProps: KineticDebunkProps = {
  brandName: "一眼AI生活",
  brandIcon: "",
  badge: "热点快拆",
  aiLabel: "一眼AI生活 · AI 辅助制作",
  totalFrames: 150,
  beats: [],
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

const calcChatMeta: CalculateMetadataFunction<ChatDramaProps> = async ({ props }) => ({
  durationInFrames: Math.max(30, props.totalFrames || 150),
  fps: FPS,
  width: 1080,
  height: 1920,
  props,
});

const calcDebunkMeta: CalculateMetadataFunction<KineticDebunkProps> = async ({ props }) => ({
  durationInFrames: Math.max(30, props.totalFrames || 150),
  fps: FPS,
  width: 1080,
  height: 1920,
  props,
});

const defaultIpVlogProps: IpVlogProps = {
  orientation: "vertical",
  brandName: "噗噗和糯米",
  brandAvatar: "",
  episodeTag: "合租小日子 · EP01",
  hookTitle: "糯米花599买了三个空气炸锅",
  hookSubtitle: "噗噗看完沉默了",
  outroPrompt: "下集想看噗噗和糯米干嘛？评论区点菜 👇",
  aiLabel: "AI 辅助生成 · 虚拟IP",
  totalFrames: 150,
  shots: [],
};

const calcIpVlogMeta: CalculateMetadataFunction<IpVlogProps> = async ({ props }) => ({
  durationInFrames: Math.max(30, props.totalFrames || 150),
  fps: FPS,
  width: props.orientation === "horizontal" ? 1920 : 1080,
  height: props.orientation === "horizontal" ? 1080 : 1920,
  props,
});

const defaultHybridNoirProps: HybridNoirProps = {
  brandName: "一眼AI生活",
  dossierTag: "黑金调查档案",
  aiLabel: "AI 辅助生成",
  fps: 60,
  totalFrames: 300,
  bgmSrc: "",
  bgmVolume: 0.22,
  beats: [],
};

const calcHybridNoirMeta: CalculateMetadataFunction<HybridNoirProps> = async ({ props }) => ({
  durationInFrames: Math.max(60, props.totalFrames || 300),
  fps: props.fps || 60,
  width: 1080,
  height: 1920,
  props,
});

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <Composition
        id="HybridNoirVertical"
        component={HybridNoirVideo}
        durationInFrames={300}
        fps={60}
        width={1080}
        height={1920}
        defaultProps={defaultHybridNoirProps}
        calculateMetadata={calcHybridNoirMeta}
      />
      <Composition
        id="IpVlogVertical"
        component={IpVlogVideo}
        durationInFrames={150}
        fps={FPS}
        width={1080}
        height={1920}
        defaultProps={{ ...defaultIpVlogProps, orientation: "vertical" }}
        calculateMetadata={calcIpVlogMeta}
      />
      <Composition
        id="IpVlogHorizontal"
        component={IpVlogVideo}
        durationInFrames={150}
        fps={FPS}
        width={1920}
        height={1080}
        defaultProps={{ ...defaultIpVlogProps, orientation: "horizontal" }}
        calculateMetadata={calcIpVlogMeta}
      />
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
      <Composition
        id="ChatDramaVertical"
        component={ChatDramaVideo}
        durationInFrames={150}
        fps={FPS}
        width={1080}
        height={1920}
        defaultProps={defaultChatProps}
        calculateMetadata={calcChatMeta}
      />
      <Composition
        id="KineticDebunkVertical"
        component={KineticDebunkVideo}
        durationInFrames={150}
        fps={FPS}
        width={1080}
        height={1920}
        defaultProps={defaultDebunkProps}
        calculateMetadata={calcDebunkMeta}
      />
    </>
  );
};
