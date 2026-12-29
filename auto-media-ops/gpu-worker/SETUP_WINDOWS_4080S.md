# Windows 制作端部署与恢复

## 工作区

本机的 `C:\work\github\zhangaxi` 是独立队列，`C:\work\github\zhangaxi-main` 是程序。制作时保持两边各自的分支，切换或合并会中断交接。运营端另见 [分镜交接](../runbooks/06_video_handoff.md)。

新装机器先准备 Git、Python 3.10+、FFmpeg（含 libx264、libass）、FFprobe、微软雅黑字体和仓库推送权限。已有工作区只需更新，无须重复克隆。

```powershell
Set-Location C:\work\github
git clone --branch render-queue https://github.com/zhangga/zhangaxi.git zhangaxi
git -C zhangaxi worktree add ..\zhangaxi-main main
```

## 模型及环境

默认根目录 `D:\ai`，可用 `-AiRoot` 指向另一处。模型和中间结果都留在制作机。主程序使用标准库，通过子进程调用两个已安装的 Python 环境。各阶段退出后再加载下一组模型。不需要启动常驻的 ComfyUI 网页服务，FFmpeg 直接编码帧。

| 环节 | 制作端文件 |
| --- | --- |
| 关键帧 | `ComfyUI\.venv\Scripts\python.exe` 和 `ComfyUI\models` 下的 `diffusion_models/z_image_turbo_bf16.safetensors`、`text_encoders/qwen_3_4b.safetensors`、`vae/ae.safetensors` |
| 正式图生视频 | 独立 `D:\ai\ComfyUI-h3` 原生 MiniMax H3 FL2VA（`int8_convrot` + `nvfp4_awq` + `fp16` Video VAE + 3D Latent Upscaler），按任务 `render_engine: "minimax_h3"` 自动路由。普通与超分均默认启用 Comfy Kitchen INT8 注意力，日志和回退方式见 [MiniMax H3 部署手册](SETUP_H3_TRIAL.md#3-生产加速与排查) |
| 历史兼容引擎 | `D:\ai\ComfyUI`（ComfyUI-GGUF + Wan 2.2 I2V A14B Q4 + 4 步 LoRA），未指定 `render_engine` 的历史任务自动继续走此路径 |
| 可选对照 | `echomimic_v3\models\Wan2.1-Fun-V1.1-1.3B-InP` 内的扩散模型与图像编码器，复用上面的 UMT5 和 VAE |
| 配音 | `qwen3-tts\.venv\Scripts\python.exe` 和 `qwen3-tts\models\Qwen3-TTS-12Hz-1.7B-{VoiceDesign,Base}` 两个目录。以角色描述设计合成声，同一集复用首句音色 |
| 后期 | FFmpeg、FFprobe、字幕字体（可用环境变量 `VIDEO_FONT` 指定）。本地生成配乐和短音效，混音、烧录字幕、叠加 AI 标注 |

本机已具备 ComfyUI 和 Qwen3-TTS。首次补齐 Wan 2.2 时，在制作机执行以下命令。若 GGUF 已安装，跳过前两条。模型下载器固定了六个文件的版本和 SHA-256，合计约 26.8 GiB，支持续传和重复校验。保留原有模型文件，遇到同名文件校验不符，先检查它的来源。

```powershell
git clone https://github.com/city96/ComfyUI-GGUF.git D:\ai\ComfyUI\custom_nodes\ComfyUI-GGUF
uv pip install --python D:\ai\ComfyUI\.venv\Scripts\python.exe -r D:\ai\ComfyUI\custom_nodes\ComfyUI-GGUF\requirements.txt
python C:\work\github\zhangaxi-main\auto-media-ops\gpu-worker\download_models.py --comfy-dir D:\ai\ComfyUI
```

## 带首帧的任务

接单程序只同步队列。首次启用传图时，等旧进程空闲后按 Ctrl+C，更新 `zhangaxi-main` 再启动。未更新的进程会跳过 v3 清单。带图和纯文字任务都沿用 v2 分镜格式。

制作端核验清单里的图片，再将原文件复制到该版本缓存的 `keyframes/`。已带图的镜头直接进入 Wan，纯文字镜头继续生成关键帧。每镜在成功渲染后记录所读图片的 SHA-256。旧缓存缺少对应记录或校验不符时重算这一镜。图片错误则退回，不会临时改用文生图。

## 接单与试片

2026 年 12 月 18 日在本机用 EP01 第 3 镜进行对照。相同关键帧、动作词、负面词和种子，480×832、16 fps、81 帧。Wan 2.2 Q4 配合 4 步 LoRA 在调好显存后单次用时 148 秒，保留了橙子位置和缓慢放杯的动作。Wan 2.1 Fun 1.3B 用 24 步耗时 390 秒，角色大幅低头。两次的采样设置与系统负载有差异，时间只用于本机排期参考，实际出片仍需逐镜审核。

```powershell
Set-Location C:\work\github\zhangaxi
git -C ..\zhangaxi-main pull --ff-only
git pull --ff-only
.\start-worker.ps1 -DryRun
```

- `-DryRun` 仅读本地分镜并检查版本，不接单、不渲染、不提交。旧版 `i2v_only` 任务需要运营机补交 v2 原稿。
- `.\start-worker.ps1 -Slug magic-shelf-red-boot -SampleDir D:\ai\zhangaxi-samples` 仅在本地生成样片，要求本机已有此任务。加 `-Engine wan21` 生成对照版。样片和正式缓存隔离。
- `.\start-worker.ps1 -Once` 同步队列并处理一轮，可指定 `-Slug`。省略 `-Once` 时，启动后立即检查队列，每轮处理结束后默认等待 60 秒再检查（可用 `--poll-sec` 覆盖）。更新制作代码时，先等手头任务结束，停止进程、拉取两个工作区后重启。
- 一台机器只运行一个正式进程。中断后同机重启可接续 `rendering`。若手动执行 `worker.py --no-push`，仍会修改本地 Git，只能在隔离克隆使用。
- 缓存和日志在 `D:\ai\zhangaxi-cache\<slug>\<revision>\<engine>\`（`minimax_h3` 或 `wan22`）。任务失败先看 `minimax_h3.log`、`wan22.log`、`images.log` 或 `speech.log`。同一版本重试复用已完成的关键帧、首尾帧回执、声音和镜头，分镜修改后另建版本目录。
- 交付只有完整的 `vertical.mp4` 或 `horizontal.mp4`、`preview.png`、`subtitles.srt` 和状态校验值。输出画布为 1080×1920 或 1920×1080；MiniMax H3 源视频按 768×1344（或 1.5× 超分 1152×2016）、精确 24 fps CFR 封装（默认静音底片，2–3 镜/包），历史 Wan 2.2 按 544×960 / 480×832、16 fps 生成。单文件达到 95 MiB 时拆集。回收后由运营端完成质量检查，无自动发布。

## 回归测试

在 `main` 的 `auto-media-ops/` 运行 `python -m unittest discover -s tests -v`。默认用临时 Git 远端和 FFmpeg，跳过 GPU。额外设置 `$env:VIDEO_AI_ROOT = 'D:\ai'` 可运行真实两镜集成测试。若要留存样片，在测试前设置 `$env:VIDEO_TEST_CACHE` 为队列外的本地目录。

> 如需在不影响现有 Wan 2.2 生产环境的前提下单独试片评估 MiniMax H3，另见 [MiniMax H3 隔离试片部署手册](SETUP_H3_TRIAL.md)。
