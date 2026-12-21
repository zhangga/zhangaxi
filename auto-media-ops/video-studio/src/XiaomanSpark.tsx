import React from "react";
import { Composition, registerRoot } from "remotion";
import { XiaomanSparkEP01, type Ep01SparkCue } from "./episodes/ep01/XiaomanSparkEP01";
import { VIDEO_FPS, VIDEO_HEIGHT, VIDEO_WIDTH } from "./shared/theme";

// Backwards-compatible standalone entry for EP01 35s rendering scripts (spark35/alpha.sh).
const SparkRoot: React.FC = () => (
  <Composition
    id="Spark35"
    component={XiaomanSparkEP01}
    width={VIDEO_WIDTH}
    height={VIDEO_HEIGHT}
    fps={VIDEO_FPS}
    durationInFrames={2100}
    defaultProps={{ cues: [] as Ep01SparkCue[] }}
  />
);

registerRoot(SparkRoot);
