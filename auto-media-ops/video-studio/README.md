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

不需要修改 `.tsx` 代码，直接准备该集的 props JSON（字段见 `src/shared/types.ts`），指定 `durationSeconds`、`cues`、`titleCard`/`headline`、`invitation`、`bursts`、`snow`、`flashes` 后渲染：

```bash
# 长版模板（自动按 props.durationSeconds 计算帧数）
npx remotion render src/index.ts StoryTemplate out/story --props=path/to/story-overlay.json --sequence --image-format=png

# 精华版模板（自动按 props.durationSeconds 计算帧数）
npx remotion render src/index.ts SparkTemplate out/spark --props=path/to/spark-overlay.json --sequence --image-format=png

# 类型检查
npm run typecheck
```

若某一集需要特殊定制动画，在 `src/episodes/epNN/` 下新建独立文件并在 `src/index.ts` 注册，不修改已有剧集。
