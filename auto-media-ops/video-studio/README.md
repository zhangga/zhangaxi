# 小满和蓝豆 · Remotion 字幕与星光合成工程

本目录负责生成透明通道（Alpha）的双语字幕、片名卡、亲子跟读气泡、片尾点播提示与星光粒子层，再与补帧底片和混音母带合成成片。

## 目录结构

```text
src/
├── shared/          # 公共字体、色板、安全区、Canvas 星光原语、字幕/片名/跟读组件
├── templates/       # EP02+ 通用数据驱动模板（StoryTemplate / SparkTemplate）
├── episodes/ep01/   # EP01 专属定制时间轴（独立保留，不被后续剧集覆盖）
├── Root.tsx         # 统一合成注册表（Templates + Episodes）
├── index.ts         # 统一入口（注册 Root.tsx，供 Studio 与通用渲染）
├── XiaomanStory.tsx # EP01 90s 独立兼容入口（供旧脚本 overlay.sh）
└── XiaomanSpark.tsx # EP01 35s 独立兼容入口（供旧脚本 spark35/alpha.sh）
```

## 新剧集（EP02+）怎么用

EP11 起只合成精华版，字幕只交 `short.json`，保留完整魔法开场和跟读停顿。

EP10 及以前按[系列开场原则](../inbox/xiaoman-blue-storybook-v4/series.md#长短版共用完整开场)，从首帧到魔法转场结束只合成一次，长版和精华版复用同一段画面、字幕、特效和混音。精华版从下一镜起使用自己的剪辑和跟读提示。若两版分开渲染，开场段都引用同一份成品，避免不同模板在开场叠加各自的片名或闪光。

从各版时间轴最后一镜的结束时间读取 `durationSeconds`，保留小数秒。模板的 35 秒、90 秒是未传时长时的预览默认值。合成时按实际帧数输出，字幕、配音和跟读停顿随镜头一起移动。

不需要修改 `.tsx` 代码，直接准备该集的 props JSON（字段见 `src/shared/types.ts`），指定 `durationSeconds`、`cues`、`titleCard`/`headline`、`invitation`、`bursts`、`snow`、`flashes` 后，将过程 PNG 序列输出到该集已忽略的过程目录 `content/YYYY-MM-DD/<slug>/video/review/<revision>/`：

```bash
# 仅 EP10 及以前使用的长版模板（自动按 props.durationSeconds 计算帧数；输出到该集过程目录，不入 Git）
npx remotion render src/index.ts StoryTemplate ../content/YYYY-MM-DD/<slug>/video/review/<revision>/story-frames --props=path/to/story-overlay.json --sequence --image-format=png

# 精华版模板（自动按 props.durationSeconds 计算帧数；输出到该集过程目录，不入 Git）
npx remotion render src/index.ts SparkTemplate ../content/YYYY-MM-DD/<slug>/video/review/<revision>/spark-frames --props=path/to/spark-overlay.json --sequence --image-format=png

# 类型检查
npm run typecheck
```

若某一集需要特殊定制动画，在 `src/episodes/epNN/` 下新建独立文件并在 `src/Root.tsx` 注册（`src/index.ts` 只负责注册根组件 `StudioRoot`），不修改已有剧集。
