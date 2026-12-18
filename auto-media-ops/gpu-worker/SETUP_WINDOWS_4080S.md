# HP Z2 Tower G9（RTX 4080 SUPER 16GB）24h 渲染算力机一键部署手册

> 架构：**Mac（运营大脑）⇄ GitHub 独立分支 `render-queue` ⇄ RTX 4080 SUPER（本地免费渲染农场）**
> 硬件要求：RTX 4080 SUPER 16GB GDDR6X + 建议系统内存 ≥ 32GB + 空余硬盘 ≥ 45GB（模型约 25GB）
> 预期速度：Wan 2.2 I2V 14B (`Q4_K_M` GGUF) + LightX2V 4 步 LoRA，`480×832` 81 帧（5 秒 3D 动画）约 **45–90 秒/镜**，整集 7 镜 **~10 分钟**，**费用 ¥0**。

---

## 第 1 步：安装 ComfyUI + 2 个必备自定义节点（一次性，约 5 分钟）

在算力机上打开 PowerShell（以普通用户即可，假设装在 `C:\ai`）：

```powershell
mkdir C:\ai -Force
cd C:\ai

# 1. 下载或克隆 ComfyUI（如果已有 ComfyUI 便携包/整合包，直接跳到安装节点）
git clone https://github.com/comfyanonymous/ComfyUI.git
cd C:\ai\ComfyUI
python -m venv venv
.\venv\Scripts\activate
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu124
pip install -r requirements.txt

# 2. 安装 2 个核心节点：ComfyUI-GGUF（加载 Q4 量化）+ VideoHelperSuite（输出 MP4）
cd C:\ai\ComfyUI\custom_nodes
git clone https://github.com/city96/ComfyUI-GGUF.git
git clone https://github.com/Kosinkadink/ComfyUI-VideoHelperSuite.git
pip install -r ComfyUI-GGUF\requirements.txt
pip install -r ComfyUI-VideoHelperSuite\requirements.txt
```

> 建议同时安装 `ffmpeg`（PowerShell 运行 `winget install Gyan.FFmpeg`），用于把输出镜头统一压成 1.5–2.5 MB 的标准 H.264 MP4，让 Git 推送秒传。

---

## 第 2 步：拉取仓库与独立 `render-queue` 分支

```powershell
cd C:\ai
# 1. 克隆主代码（只需要其中的 gpu-worker/ 脚本）
git clone https://github.com/zhangga/zhangaxi.git

# 2. 单独克隆隔离队列分支 render-queue（永不与 main 冲突）
git clone -b render-queue --single-branch https://github.com/zhangga/zhangaxi.git C:\ai\render-queue
```

*(确保这台电脑已配置 GitHub 推送权限，如 `gh auth login` 或 SSH Key。)*

---

## 第 3 步：一键下载 Wan 2.2 I2V 14B Q4 + LightX2V 4 步模型（约 25 GB，支持断点续传）

```powershell
python C:\ai\zhangaxi\auto-media-ops\gpu-worker\download_models.py --comfy-dir C:\ai\ComfyUI --mirror
```

*(加 `--mirror` 自动走国内 `hf-mirror.com` 满速下载；如果海外网络直连快，去掉 `--mirror` 即可。)*

下载完会得到 6 个文件：
- `ComfyUI\models\unet\Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf`
- `ComfyUI\models\unet\Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf`
- `ComfyUI\models\loras\wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors`
- `ComfyUI\models\loras\wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors`
- `ComfyUI\models\text_encoders\umt5_xxl_fp8_e4m3fn_scaled.safetensors`
- `ComfyUI\models\vae\wan_2.1_vae.safetensors`

---

## 第 4 步：启动 ComfyUI + 24h 渲染守护进程

**窗口 1 — 启动 ComfyUI（16GB 显存稳态参数）**：
```powershell
cd C:\ai\ComfyUI
.\venv\Scripts\python.exe main.py --listen 127.0.0.1 --port 8188 --normalvram
```
*(若两台显示器占了一点显存导致高峰 OOM，把 `--normalvram` 换成 `--lowvram` 即可稳跑，速度仅慢约 15%。)*

**窗口 2 — 启动 24h Git 渲染 Worker**：
```powershell
python C:\ai\zhangaxi\auto-media-ops\gpu-worker\worker.py --queue-dir C:\ai\render-queue --comfy-url http://127.0.0.1:8188
```

> **一键开机自启（可选）**：把上面两条命令写进一个 `.bat` 放进 Windows 启动目录（`Win+R` 输入 `shell:startup`），以后开机自动挂起，全天候无人值守接单渲染。

---

## 第 5 步：验证联调

1. 在 **Mac** 上推送 EP01 样片任务包：
   ```bash
   cd /Users/jossyzhang/work/GitHub/zhangaxi/auto-media-ops
   python3 scripts/render_queue.py init-branch --push
   python3 scripts/render_queue.py submit content/2026-12-17/pupu-nuomi-ep01-air-fryer --push
   ```
2. **4080 SUPER** 约 45 秒内自动拉到 `pupu-nuomi-ep01-air-fryer`，约 8–12 分钟渲染完 7 段真 3D 动画并 `git push` 回 `origin/render-queue`。
3. **Mac** 自动（或手动）拉回成片并合成配音/字幕/封面：
   ```bash
   python3 scripts/render_queue.py pull --assemble
   ```
   输出直接覆盖升级为真动态 3D 动画版 [vertical.mp4](../content/2026-12-17/pupu-nuomi-ep01-air-fryer/video/vertical.mp4)！
