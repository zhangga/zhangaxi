import React from "react";
import { Composition, Folder } from "remotion";
import { XiaomanSparkEP01, XiaomanSparkExtendedEP01, type Ep01SparkCue } from "./episodes/ep01/XiaomanSparkEP01";
import { XiaomanStoryEP01, type Ep01StoryCue } from "./episodes/ep01/XiaomanStoryEP01";
import { VIDEO_FPS, VIDEO_HEIGHT, VIDEO_WIDTH } from "./shared/theme";
import { DEFAULT_SPARK_PROPS, SparkTemplate } from "./templates/SparkTemplate";
import { DEFAULT_STORY_PROPS, StoryTemplate } from "./templates/StoryTemplate";

export const StudioRoot: React.FC = () => (
  <>
    <Folder name="Templates">
      <Composition
        id="StoryTemplate"
        component={StoryTemplate}
        width={VIDEO_WIDTH}
        height={VIDEO_HEIGHT}
        fps={VIDEO_FPS}
        durationInFrames={90 * VIDEO_FPS}
        defaultProps={DEFAULT_STORY_PROPS}
        calculateMetadata={({ props }) => ({
          durationInFrames: Math.max(1, Math.round((props.durationSeconds ?? 90) * VIDEO_FPS)),
        })}
      />
      <Composition
        id="SparkTemplate"
        component={SparkTemplate}
        width={VIDEO_WIDTH}
        height={VIDEO_HEIGHT}
        fps={VIDEO_FPS}
        durationInFrames={35 * VIDEO_FPS}
        defaultProps={DEFAULT_SPARK_PROPS}
        calculateMetadata={({ props }) => ({
          durationInFrames: Math.max(1, Math.round((props.durationSeconds ?? 35) * VIDEO_FPS)),
        })}
      />
    </Folder>
    <Folder name="Episodes">
      <Composition
        id="XiaomanEP01"
        component={XiaomanStoryEP01}
        width={VIDEO_WIDTH}
        height={VIDEO_HEIGHT}
        fps={VIDEO_FPS}
        durationInFrames={5400}
        defaultProps={{ cues: [] as Ep01StoryCue[], mode: "board" }}
      />
      <Composition
        id="Spark35"
        component={XiaomanSparkEP01}
        width={VIDEO_WIDTH}
        height={VIDEO_HEIGHT}
        fps={VIDEO_FPS}
        durationInFrames={2100}
        defaultProps={{ cues: [] as Ep01SparkCue[] }}
      />
      <Composition
        id="Spark39"
        component={XiaomanSparkExtendedEP01}
        width={VIDEO_WIDTH}
        height={VIDEO_HEIGHT}
        fps={VIDEO_FPS}
        durationInFrames={39 * VIDEO_FPS}
        defaultProps={{ cues: [] as Ep01SparkCue[] }}
      />
    </Folder>
  </>
);
