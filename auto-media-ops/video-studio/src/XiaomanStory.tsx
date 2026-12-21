import React from "react";
import { Composition, registerRoot } from "remotion";
import { XiaomanStoryEP01, type Ep01StoryCue } from "./episodes/ep01/XiaomanStoryEP01";
import { VIDEO_FPS, VIDEO_HEIGHT, VIDEO_WIDTH } from "./shared/theme";

// Backwards-compatible standalone entry for EP01 90s rendering scripts (overlay.sh).
const StoryRoot: React.FC = () => (
  <Composition
    id="XiaomanEP01"
    component={XiaomanStoryEP01}
    durationInFrames={5400}
    height={VIDEO_HEIGHT}
    width={VIDEO_WIDTH}
    fps={VIDEO_FPS}
    defaultProps={{ cues: [] as Ep01StoryCue[], mode: "board" }}
  />
);

registerRoot(StoryRoot);
