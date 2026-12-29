# MiniMax H3 独立环境部署手册（Windows RTX 4080 SUPER）

本手册建立**独立于旧版 `D:\ai\ComfyUI` 的 MiniMax H3 运行环境**（`D:\ai\ComfyUI-h3`），现已接入正式分层生产与后台同首帧对比：

- **不动**现有 `D:\ai\ComfyUI` 与 Wan 2.2 / Z-Image-Turbo 权重，历史 Wan 2.2 任务仍完全兼容。
- 单个 `start-worker.ps1` 会按任务 `episode_script.json` 里的 `render_engine` 自动路由：`minimax_h3` 走 `D:\ai\ComfyUI-h3`（缓存落 `D:\ai\zhangaxi-cache\<slug>\<revision>\minimax_h3\`），其余走 `D:\ai\ComfyUI` 的 Wan 2.2，单卡串行不抢显存。
- 正式分层策略：开场/魔法转场与高光特写包开启 `upscale: true, upscale_factor: 1.5`（1152×2016），常规镜头包走 768p 20 步标准档（768×1344），禁用 8 步 Turbo；支持可选 `last_frame` 首尾帧控制与精确 24 fps CFR 输出。
- 命令行加 `--engine minimax_h3` 强行覆盖时仍只允许配合 `--sample-dir` 或 `--dry-run`，避免误把旧 Wan 2.2 队列任务改引擎重跑。

## 1. 准备独立 `D:\ai\ComfyUI-h3`（PyTorch cu130 + 原生 H3 节点）

Comfy-Org 官方建议优先使用 `int8_convrot`（需要 PyTorch `cu130` 与 ComfyUI v0.30+ 原生 `nodes_minimax_h3.py` 及 `comfy-kitchen`）。在 PowerShell 中新建独立目录：

```powershell
# 1) 拉取最新 main 代码（含 H3 试片脚本）
git -C C:\work\github\zhangaxi-main pull --ff-only

# 2) 克隆独立的 ComfyUI-h3（不影响 D:\ai\ComfyUI）
git clone https://github.com/Comfy-Org/ComfyUI.git D:\ai\ComfyUI-h3
Set-Location D:\ai\ComfyUI-h3

# 3) 创建独立虚拟环境并安装 PyTorch cu130 + ComfyUI 依赖
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu130
uv pip install --python .venv\Scripts\python.exe -r requirements.txt

# 4) 验证 CUDA 版本与原生 H3 节点就绪
.\.venv\Scripts\python.exe -c "import torch; from pathlib import Path; print('torch:', torch.__version__, 'cuda:', torch.version.cuda, 'avail:', torch.cuda.is_available(), 'h3_node:', Path('comfy_extras/nodes_minimax_h3.py').is_file())"
```

> 若显卡驱动暂不支持 CUDA 13.0，可改装 `cu128` 并在下方下载与运行参数加上 `-Dit fp8`（使用官方 `fp8_scaled` 回退权重）。

## 2. 下载并校验最佳画质原生权重

默认配置按**最佳画质 + 16 GB 显存友好**选取（全部固定 `Comfy-Org/MiniMax-H3` 提交与 SHA-256，支持断点续传）：

| 组件 | 默认文件 | 体积 | 说明 |
| --- | --- | ---: | --- |
| DiT 主模型 | `minimax_h3_fl2va_pruned_int8_convrot.safetensors` | 19.53 GiB | 官方首选剪枝旋转 INT8（接近 BF16 画质） |
| 文本编码器 | `qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors` | 14.61 GiB | 官方模板默认，4080S 可直接运行 |
| 视频 VAE | `minimax_h3_video_vae_fp16.safetensors` | 4.85 GiB | 全精度 FP16，阶段卸载后解码无量化损失 |
| 音频 VAE | `minimax_h3_audio_vae_fp32.safetensors` | 0.56 GiB | 解码原生 32 kHz 立体声供试听对比 |
| 可选加速 LoRA | `minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors` | 1.82 GiB | `--all` 一并下载，用于 8 步速览对照 |
| 可选 3D 超分 | `minimax_h3_latent_upscaler_3d_v1_bf16.safetensors` | 0.64 GiB | `--all` 一并下载，用于 1.5× 潜空间精修对照 |

```powershell
# 核心 4 件 + 8 步 Turbo + 3D Latent Upscaler（合计 42.02 GiB；国内网络可加 --mirror）
python C:\work\github\zhangaxi-main\auto-media-ops\gpu-worker\download_h3_models.py `
  --comfy-dir D:\ai\ComfyUI-h3 `
  --all `
  --mirror
```

> 若系统内存充裕（64 GB+）且想额外试 `int8_convrot` 文本编码器（25.28 GiB），可加 `--text-encoder int8`；若想压低解码显存，可加 `--video-vae int8`（2.62 GiB）。

## 3. 生产加速与排查

普通镜头和超分镜头默认都用 Comfy Kitchen INT8 注意力。只有 H3 视频主模型使用这个设置，基础采样和超分精修共用同一个模型。主模型权重量化仍由 `--dit` 单独选择。首帧、提示词、种子和步数相同时，切换注意力仍可能改变表情和动作细节。

每个镜头包会启动新的 `h3_visuals.py` 子进程。已运行的子进程按原设置完成。断点续做会继续使用已有的镜头和采样缓存，需要重新对比时给样片指定未使用的 `-SampleTag`。

在 `D:\ai\zhangaxi-cache\<slug>\<revision>\minimax_h3\minimax_h3.log` 中核查：

- `H3 DiT INT8 attention active` 表示主模型已经调用 INT8 实现。每镜 `base` 和 `upscale` 的 `int8_calls` 分别记录两段采样的调用次数。缺少可用的 INT8 实现或模型接口时，日志会警告并沿用 ComfyUI 的默认注意力。运行期间的计算异常仍会正常上报。
- `H3 timing` 单独记录条件模型加载、Qwen 图文编码、关键帧 VAE、主模型加载和两段采样。时间包含该调用内的权重搬运。显存峰值来自当前进程的 PyTorch 分配器，整卡占用另看 `nvidia-smi`。超分需要两种尺寸各自编码，不能直接复用低分辨率的条件。
- 在 Windows 16 GB 卡上，Qwen 载入权重时默认给计算留出至少 2.5 GiB 预算，另加原来的 `H3_RESERVE_VRAM`（默认 2 GiB）。这只影响 Qwen 的权重放置，不限制采样或 VAE。诊断偶发长耗时时比较同尺寸、同首尾帧数量的 `Qwen` 与 `keyframe VAE`，同时核对整卡显存和功耗。

需要回退时，在**启动制作程序的同一 PowerShell** 里设置 `$env:H3_ATTENTION = 'sdpa'` 可恢复 PyTorch 注意力，设置 `$env:H3_CLIP_WORKSPACE_GIB = '0'` 可关闭额外的 Qwen 工作预算。两项可以独立使用。环境变量由启动时继承，已启动的常驻进程需要在两单之间重启才会读取变更。移除对应变量后重新启动即可恢复默认设置。

## 4. 发起同首帧 AB 试片（两种方式任选）

### 方式 A：直接在 Mac 管理后台一键对比（推荐）

装好上面的 `D:\ai\ComfyUI-h3` 和权重、拉取最新 `main` 后，**不需要停止或改写原 `start-worker.ps1`**（只需重启一次让它加载最新 `worker.py`）。

1. 在 Mac 打开管理后台 `http://127.0.0.1:8787/#review`，切到 **「流程对比」** 标签页（或在任意镜头包旁点击 **「跑 H3 对照」**）。
2. 选择档位（默认 **最佳画质 768p · 20 步** / **1.5× 超分精修** / **8 步快速预览**）以及是否勾选 **保留 H3 原生音轨试听**，点击提交。
3. 后台会自动复用同一批原始首帧、提示词与种子生成 `review_only: true` 对比单并推送到 `render-queue`。Windows 上常驻的单个 `start-worker.ps1` 会在下次轮询自动把该单路由到 `D:\ai\ComfyUI-h3` 渲染并推回（普通单仍走原 `D:\ai\ComfyUI` 的 Wan 2.2，单卡串行不抢显存）。
4. 渲染完成后，在后台点击 **「同步队列并收片」**，即可直接点 **「同屏对比」** 左右同步播放 Wan 2.2 与 MiniMax H3（支持 0.5× 慢放、按比例/按秒数同步拖动与 H3 原声开关）。

> 若想在集中对比测试期间让渲染机响应更快，启动 `start-worker.ps1` 时可以临时调短轮询间隔，或在手动窗口直接运行 `python -u C:\work\github\zhangaxi-main\auto-media-ops\gpu-worker\worker.py --queue-dir C:\work\github\zhangaxi --poll-sec 60`。

### 方式 B：在渲染机本地直接跑隔离样片（不经队列）

1. 先等原 `start-worker.ps1` 窗口空闲后按 `Ctrl+C` 暂停（避免单卡双进程抢占 16 GB 显存和队列锁）。
2. 挑一个本机 `C:\work\github\zhangaxi\jobs\` 里已跑过 Wan 2.2 的镜头包（如 EP04 的 `xm-ep04-hush-01-gifts`，或最新的 EP05/EP06 镜头包）运行最佳画质试片（默认 768p：`768×1344` 竖屏 / `1344×768` 横屏，24 fps，20 步标准采样，不套 Turbo LoRA）：

```powershell
# 最佳画质标准档（768p · 24fps · 20步 · FP16 Video VAE）
C:\work\github\zhangaxi-main\auto-media-ops\gpu-worker\run_h3_sample.ps1 `
  -Slug xm-ep04-hush-01-gifts

# 可选对比 1：打开 1.5× 3D 潜空间二阶段超分精修（单独存目录，不覆盖标准档）
C:\work\github\zhangaxi-main\auto-media-ops\gpu-worker\run_h3_sample.ps1 `
  -Slug xm-ep04-hush-01-gifts `
  -Upscale -SampleTag upscale

# 可选对比 2：8 步 Turbo LoRA 快速预览档
C:\work\github\zhangaxi-main\auto-media-ops\gpu-worker\run_h3_sample.ps1 `
  -Slug xm-ep04-hush-01-gifts `
  -Turbo -SampleTag turbo
```

如果 768p 下单镜遇到显存吃紧，可加 `-ContextWindows`（启用官方 Context Windows）或先切 `-Resolution 640p` / `-VideoVae int8`。

## 5. 对比输出与恢复生产

试片结果保存在 `D:\ai\zhangaxi-samples\<slug>\<revision>\minimax_h3\`（与 `D:\ai\zhangaxi-cache\<slug>\<revision>\wan22\` 完全隔离）：

- `vertical.mp4` / `horizontal.mp4`：拼好的静音洁净合集，直接和同任务 `wan22\vertical.mp4` 并排对比。
- `shot-01.mp4` …：每镜 24 fps 洁净无声底片（CRF 16）。
- `shot-01.native.mp4` …：仅在传入 `-KeepNativeAudio`（或对比单勾选「保留原生音轨」）时生成，带 H3 原生 32 kHz 立体声音轨；正式静音单默认跳过音频 VAE 解码与二次编码以节省显存和时间。
- `minimax_h3.log`：每阶段显存余量与采样耗时日志。

试片结束后，回到 `C:\work\github\zhangaxi` 拉取最新 `main` 并照常运行 `.\start-worker.ps1` 即可自动同时承接 MiniMax H3 正式分层任务、对比任务与历史 Wan 2.2 任务。
