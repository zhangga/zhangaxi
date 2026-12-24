"""Data-driven end-to-end production workflow graphs and live timing aggregation.

Reads actual model specifications from gpu-worker / scripts and combines them
with live measurements from the local render queue so workflow comparisons in
the dashboard never drift from real code or real GPU timings.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
for sub in ("scripts", "gpu-worker", "dashboard"):
    p = str(ROOT / sub)
    if p not in sys.path:
        sys.path.insert(0, p)

import download_h3_models as h3_models
import download_models as wan_models
import story_codex
import story_runtime
import studio_compare

DEFAULT_EPISODE_SHOTS = 36


def _gib(size_bytes: int) -> float:
    return round(size_bytes / (1024 ** 3), 2)


def _node_fingerprint(node: dict) -> str:
    payload = {
        "engine_name": node["engine_name"],
        "runner": node["runner"],
        "io": node["io"],
        "models": node["models"],
        "params": node["params"],
        "migration": node.get("migration", ""),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _wan_model_entries() -> list[dict]:
    roles = {
        "unet": "视频扩散主模型 (GGUF)",
        "text_encoders": "文本编码器",
        "loras": "4 步加速 LoRA",
        "vae": "视频 VAE",
    }
    entries = []
    for folder, remote, size, digest in wan_models.FILES:
        name = Path(remote).name
        precision = "Q4_K_M" if name.endswith(".gguf") else ("FP8" if "fp8" in name.lower() else "BF16/FP16")
        entries.append({
            "role": roles.get(folder, folder),
            "file": name,
            "precision": precision,
            "size_gib": _gib(size),
            "sha256_short": digest[:12],
        })
    return entries


def _h3_model_entries(*, with_turbo: bool = False, with_upscale: bool = False) -> list[dict]:
    roles = {
        "diffusion_models": "音视频联合扩散主模型 (FL2VA)",
        "text_encoders": "多模态文本视觉编码器",
        "vae": "编解码 VAE",
        "loras": "8 步加速 LoRA",
        "latent_upscale_models": "3D 潜空间超分器",
    }
    entries = []
    for folder, remote, size, digest in h3_models.selected_files(
        dit="int8", text_encoder="nvfp4", video_vae="fp16",
        with_turbo=with_turbo, with_upscale=with_upscale,
    ):
        name = Path(remote).name
        role = roles.get(folder, folder)
        if folder == "vae":
            role = "音频 VAE (32kHz 立体声)" if "audio" in name else "视频 VAE"
        if "int8_convrot" in name:
            precision = "INT8 ConvRot"
        elif "nvfp4_awq" in name:
            precision = "NVFP4 AWQ"
        elif "fp32" in name:
            precision = "FP32"
        elif "fp16" in name:
            precision = "FP16"
        else:
            precision = "BF16"
        entries.append({
            "role": role,
            "file": name,
            "precision": precision,
            "size_gib": _gib(size),
            "sha256_short": digest[:12],
        })
    return entries


def _aggregate_metrics(compare_snap: dict) -> dict[str, dict]:
    buckets: dict[str, dict] = {
        key: {"per_shot": [], "shots": 0, "packets": 0, "active": 0, "samples": []}
        for key in ("wan22-prod", "h3-best", "h3-upscale", "h3-turbo")
    }
    bases_by_slug = {p["slug"]: p for p in compare_snap.get("pairs", [])}

    for p in compare_snap.get("pairs", []):
        b = buckets["wan22-prod"]
        if p["state"] in ("pending", "rendering"):
            b["active"] += 1
        elif p["state"] == "done" and p.get("sec_per_shot"):
            b["per_shot"].append(float(p["sec_per_shot"]))
            b["shots"] += int(p.get("total") or 0)
            b["packets"] += 1

    preset_to_wf = {"best": "h3-best", "upscale": "h3-upscale", "turbo": "h3-turbo"}
    for r in compare_snap.get("runs", []):
        wf_id = preset_to_wf.get(r.get("preset") or "best", "h3-best")
        b = buckets[wf_id]
        if r["state"] in ("pending", "rendering"):
            b["active"] += 1
        elif r["state"] == "done" and r.get("sec_per_shot"):
            b["per_shot"].append(float(r["sec_per_shot"]))
            b["shots"] += int(r.get("total") or 0)
            b["packets"] += 1
        if r.get("playable"):
            base = bases_by_slug.get(r.get("compare_of") or "")
            sample = {
                "run_slug": r["slug"],
                "base_slug": base["slug"] if base and base.get("playable") else (r.get("compare_of") or ""),
                "episode": r["episode"],
                "title": r["title"],
                "run_sec_per_shot": r.get("sec_per_shot"),
                "base_sec_per_shot": base.get("sec_per_shot") if base else None,
                "can_side_by_side": bool(base and base.get("playable")),
                "keep_native_audio": bool(r.get("keep_native_audio")),
            }
            b["samples"].append(sample)
            if sample["can_side_by_side"]:
                buckets["wan22-prod"]["samples"].append(sample)

    summary: dict[str, dict] = {}
    for wf_id, b in buckets.items():
        avg = round(sum(b["per_shot"]) / len(b["per_shot"]), 1) if b["per_shot"] else None
        med = round(statistics.median(b["per_shot"]), 1) if b["per_shot"] else None
        est_min = round(avg * DEFAULT_EPISODE_SHOTS / 60.0, 1) if avg is not None else None
        summary[wf_id] = {
            "measured_packets": b["packets"],
            "measured_shots": b["shots"],
            "active_runs": b["active"],
            "avg_sec_per_shot": avg,
            "median_sec_per_shot": med,
            "est_episode_min": est_min,
            "playable_samples": b["samples"][:6],
        }
    return summary


def _shared_nodes_before() -> list[dict]:
    return [
        {
            "id": "plan",
            "step": 1,
            "title": "选题策划与确认",
            "runner": "mac",
            "runner_label": "Mac · 飞书确认",
            "engine_name": "Codex 策划 + 飞书交互卡",
            "summary": "本人点题或点播生成候选卡，点击「确认制作」后原子分配集号并开工。",
            "io": {"in": "飞书私聊选题 / 灵感池", "out": "主分镜 episode_script.json + script.md"},
            "models": [
                {"role": "选题策划与导演会话", "file": "Codex CLI (本机配置)", "precision": "Cloud", "size_gib": None},
            ],
            "params": {
                "系列范围": "kids_sci / kids_story",
                "人工门禁": "飞书原卡「确认制作」后开工",
                "开场规则": "长短版共用完整开场至魔法转场结束",
            },
            "scripts": ["scripts/story_feishu.py", "scripts/story_jobs.py", "scripts/story_codex.py"],
            "migration": "",
        },
        {
            "id": "keyframes",
            "step": 2,
            "title": "角色首帧与参考绘制",
            "runner": "mac",
            "runner_label": "Mac 运营端",
            "engine_name": "ImageGen · 角色 V4 参考",
            "summary": "基于 V4 小满与蓝豆双人设定原图生成逐镜高清静态首帧，并写入 SHA-256 清单。",
            "io": {"in": "角色 V4 原图 + 分镜画面提示", "out": "keyframes/*.png (≤32MP) + v3 清单"},
            "models": [
                {"role": "首帧插画生成", "file": "内置 ImageGen (引用 V4 原图)", "precision": "Cloud", "size_gib": None},
                {"role": "备用本机文生图", "file": "z_image_turbo_bf16.safetensors + qwen_3_4b", "precision": "BF16/FP8", "size_gib": None},
            ],
            "params": {
                "角色基准": "inbox/xiaoman-blue-storybook-v4",
                "校验机制": "v3 manifest + 首帧 SHA-256 回执防篡改",
                "画面约束": "画面内不生成文字、水印或字母",
            },
            "scripts": ["scripts/story_production.py", "scripts/handoff.py"],
            "migration": "",
        },
    ]


def _shared_nodes_after() -> list[dict]:
    kokoro_file, kokoro_sha = story_runtime.MODEL_FILES["kokoro"]
    voices_file, voices_sha = story_runtime.MODEL_FILES["voices"]
    return [
        {
            "id": "audio",
            "step": 5,
            "title": "英文配音与原创混音",
            "runner": "mac",
            "runner_label": "Mac 运营端",
            "engine_name": "Kokoro v1.0 ONNX + 原创室内乐",
            "summary": "本机离线合成儿童慢速清晰英文对白，叠加原创配乐、环境音与跟读留白。",
            "io": {"in": "英文台词 + 补帧后镜头时间轴", "out": "48kHz 分轨与终混音轨"},
            "models": [
                {"role": "离线英文 TTS", "file": kokoro_file, "precision": "ONNX", "size_gib": None, "sha256_short": kokoro_sha[:12]},
                {"role": "声线音色包", "file": voices_file, "precision": "BIN", "size_gib": None, "sha256_short": voices_sha[:12]},
            ],
            "params": {
                "可用声线": ", ".join(sorted(story_runtime.VOICES)),
                "跟读设计": "三颗星倒数留白 + 孩子复述时间",
                "响度标准": "EBU R128 规范化 + 限幅防爆音",
            },
            "scripts": ["scripts/story_runtime.py", "scripts/story_codex.py"],
            "migration": "",
        },
        {
            "id": "captions",
            "step": 6,
            "title": "双语字幕与 Remotion 合成",
            "runner": "mac",
            "runner_label": "Mac 运营端",
            "engine_name": "Remotion 4 · StoryCaptions (30fps)",
            "summary": "将英中双语字幕、重点词高亮、三颗星互动与 AI 标识渲染为透明 PNG 序列合成。",
            "io": {"in": "short.json / long.json 时间轴", "out": "1080×1920 30fps 高清 + 手机压缩双版"},
            "models": [
                {"role": "固定字幕模板", "file": "video-studio/src/StoryCaptions.tsx", "precision": "React/PNG", "size_gib": None},
            ],
            "params": {
                "输出规格": "1080×1920 · 30 fps · H.264 yuv420p",
                "版本配比": "精华版 35–48s + B站长版 70–100s",
                "内嵌标识": "左上角常驻「AI 辅助生成」",
            },
            "scripts": ["scripts/story_captions.py", "scripts/story_post.py", "video-studio/src/StoryCaptions.tsx"],
            "migration": "",
        },
        {
            "id": "review",
            "step": 7,
            "title": "原速实播、听审与独立盲审",
            "runner": "mac",
            "runner_label": "Mac · 独立盲审",
            "engine_name": f"{story_codex.AUDIT_MODEL} + 实播/听审校验",
            "summary": "逐版原速播放器实播核验掉帧，独立会话听全长音频并按十项量表复评返修。",
            "io": {"in": "deliverables-staging 双版视频 + SRT + 封面", "out": "creative-review.json + 实播/听审凭证"},
            "models": [
                {"role": "独立盲审模型", "file": story_codex.AUDIT_MODEL, "precision": "无记忆独立会话", "size_gib": None},
            ],
            "params": {
                "抽帧核查": "前 3 秒 4fps + 全片 1fps + 字幕中点",
                "听审要求": "24kHz WAV 分段全长实听",
                "隔离规则": "独立会话禁止读取历史得分或创作上下文",
            },
            "scripts": ["scripts/story_playback.py", "scripts/story_listen.py", "scripts/story_review.py"],
            "migration": "",
        },
        {
            "id": "deliver",
            "step": 8,
            "title": "本人审看、放行与手动交付",
            "runner": "human",
            "runner_label": "飞书 · 本人放行",
            "engine_name": "人工终审 · 零自动发布",
            "summary": "飞书回传双版手机审看稿，仅真人确认后归档至正式发布目录并手动发四平台。",
            "io": {"in": "双版视频 + 3 封面 (3:4/4:3/16:9) + 4 平台文案", "out": "桌面正式发布快捷目录"},
            "models": [
                {"role": "放行决策", "file": "真人本人手动确认（AI 严禁代为 approve）", "precision": "Human", "size_gib": None},
            ],
            "params": {
                "发布平台": "抖音 / 快手 / 微信视频号 / B站",
                "封面标配": "3:4 竖 + 4:3 横 + 16:9 横",
                "安全边界": "不触发平台代发、定时、审批或自动记账",
            },
            "scripts": ["scripts/deliverables.py", "scripts/story_feishu.py"],
            "migration": "",
        },
    ]


def _build_workflow(
    *,
    wf_id: str,
    name: str,
    short_name: str,
    status: str,
    badge: str,
    tagline: str,
    i2v_node: dict,
    retime_node: dict,
    metrics: dict,
) -> dict:
    i2v = dict(i2v_node, metrics=metrics)
    nodes = [*_shared_nodes_before(), i2v, retime_node, *_shared_nodes_after()]
    for node in nodes:
        node.setdefault("metrics", None)
        node["fingerprint"] = _node_fingerprint(node)
    total_gpu_gib = round(sum(m["size_gib"] or 0.0 for m in i2v["models"]), 2)
    return {
        "id": wf_id,
        "name": name,
        "short_name": short_name,
        "status": status,
        "badge": badge,
        "tagline": tagline,
        "summary": {
            "gpu_weights_gib": total_gpu_gib,
            "resolution": i2v["params"].get("生成画幅", ""),
            "fps": i2v["params"].get("原生帧率", ""),
            "steps": i2v["params"].get("采样步数", ""),
            "avg_sec_per_shot": metrics["avg_sec_per_shot"],
            "est_episode_min": metrics["est_episode_min"],
            "measured_packets": metrics["measured_packets"],
            "measured_shots": metrics["measured_shots"],
            "active_runs": metrics["active_runs"],
            "playable_samples": metrics["playable_samples"],
            "migration_count": sum(1 for n in nodes if n.get("migration")),
        },
        "nodes": nodes,
    }


def snapshot(root: Path = ROOT) -> dict:
    root = Path(root).resolve()
    compare_snap = studio_compare.snapshot(root=root)
    metrics_by_wf = _aggregate_metrics(compare_snap)
    rife_file, rife_sha = story_runtime.MODEL_FILES["rife"]

    wan_i2v = {
        "id": "i2v",
        "step": 3,
        "title": "图生视频渲染",
        "runner": "windows",
        "runner_label": "Windows RTX 4080S",
        "engine_name": "Wan 2.2 I2V A14B · Q4 + 4步 LoRA",
        "summary": "ComfyUI + ComfyUI-GGUF 高低噪双阶段采样，速度极快，但需较强负面词抑制形变。",
        "io": {"in": "keyframes/*.png + 中文动作词 + 负面词", "out": "544×960 · 16fps 静音底片 (4n+1 帧)"},
        "models": _wan_model_entries(),
        "params": {
            "运行环境": "D:\\ai\\ComfyUI (ComfyUI-GGUF)",
            "生成画幅": "544×960 (noir_hd) / 480×832",
            "原生帧率": "16 fps",
            "采样步数": "4 步 (LightX2V 高低噪各 2 步)",
            "采样器": "euler / simple · CFG 1.0 · shift 5.0",
            "帧网格": "4n + 1（常用 61 帧 ≈ 3.81s）",
            "原生音频": "无（静音底片）",
        },
        "scripts": ["gpu-worker/visuals.py", "gpu-worker/workflows/wan22_i2v_4080s_api.json", "gpu-worker/download_models.py"],
        "migration": "",
    }
    wan_retime = {
        "id": "retime",
        "step": 4,
        "title": "逐镜光流补帧与切片",
        "runner": "mac",
        "runner_label": "Mac · MPS GPU",
        "engine_name": "RIFE 4.9 · 16 → 32 fps",
        "summary": "校验收片指纹后按镜头独立 2× 光流补帧为 32 fps 无损 RGB，不跨切点补帧。",
        "io": {"in": "16 fps 收片底片 (1080×1920)", "out": "逐镜 32 fps 无损 RGB 缓存 + index.json"},
        "models": [
            {"role": "光流补帧模型", "file": rife_file, "precision": "FP16 (MPS)", "size_gib": None, "sha256_short": rife_sha[:12]},
        ],
        "params": {
            "输入帧率": "16 fps（硬编码校验）",
            "输出帧率": "32 fps (2× 逐镜补帧)",
            "光流尺度": "544×960 四尺度光流 → 1080×1920 Warp",
        },
        "scripts": ["scripts/story_retime.py"],
        "migration": "",
    }

    def h3_retime(extra_note: str = "") -> dict:
        note = "正式切换前需升级 story_retime.py：解除 16fps/wan_frames 硬校验，改为 24→48fps RIFE 补帧（或统一 24fps 终版）。"
        if extra_note:
            note += " " + extra_note
        return {
            "id": "retime",
            "step": 4,
            "title": "逐镜光流补帧与切片",
            "runner": "mac",
            "runner_label": "Mac · MPS GPU",
            "engine_name": "RIFE 4.9 · 24 → 48 fps（待适配）",
            "summary": "H3 底片已原生 24 fps，正式切换时需把补帧校验从 16→32fps 升级为 24→48fps（或直出 24fps）。",
            "io": {"in": "24 fps H3 收片底片", "out": "逐镜 48 fps 无损 RGB 缓存（适配 30fps 终版）"},
            "models": [
                {"role": "光流补帧模型", "file": rife_file, "precision": "FP16 (MPS)", "size_gib": None, "sha256_short": rife_sha[:12]},
            ],
            "params": {
                "输入帧率": "24 fps（需适配 17k+5 帧网格）",
                "输出帧率": "48 fps（推荐，再无顿挫采样至 30fps）",
                "缓存空间": "每集约 4–6 GB 无损缓存",
            },
            "scripts": ["scripts/story_retime.py"],
            "migration": note,
        }

    h3_best_i2v = {
        "id": "i2v",
        "step": 3,
        "title": "图生视频渲染",
        "runner": "windows",
        "runner_label": "Windows RTX 4080S",
        "engine_name": "MiniMax H3 FL2VA · 768p 20步",
        "summary": "独立 ComfyUI-h3 原生 int8_convrot + 全精度 FP16 Video VAE，角色五官与材质锁定大幅领先。",
        "io": {"in": "keyframes/*.png (+可选 last_frame) + 结构化提示词", "out": "768×1344 · 24fps MP4 (+32kHz 原生立体声)"},
        "models": _h3_model_entries(with_turbo=False, with_upscale=False),
        "params": {
            "运行环境": "D:\\ai\\ComfyUI-h3 (PyTorch cu130 原生节点)",
            "生成画幅": "768×1344 (原生 768p)",
            "原生帧率": "24 fps",
            "采样步数": "20 步标准采样（无 Turbo 损失）",
            "采样器": "res_multistep / simple · BasicGuider",
            "帧网格": "17k + 5（常用 107 帧 ≈ 4.46s）",
            "原生音频": "32 kHz 立体声（可选保留或静音闭嘴）",
        },
        "scripts": ["gpu-worker/h3_visuals.py", "gpu-worker/download_h3_models.py", "gpu-worker/SETUP_H3_TRIAL.md"],
        "migration": "正式切换需更新 story_codex.py 提示词与 story_worker.py 等待超时策略，每包建议控在 2–3 镜。",
    }

    h3_upscale_i2v = {
        "id": "i2v",
        "step": 3,
        "title": "图生视频渲染",
        "runner": "windows",
        "runner_label": "Windows RTX 4080S",
        "engine_name": "MiniMax H3 FL2VA · 1.5× 超分精修",
        "summary": "768p 20 步基础采样后，追加 3D 潜空间 1.5× 放大与 10 步精修，细节最锐但耗时翻倍。",
        "io": {"in": "keyframes/*.png + 结构化提示词", "out": "1152×2016 · 24fps MP4 (+32kHz 原生立体声)"},
        "models": _h3_model_entries(with_turbo=False, with_upscale=True),
        "params": {
            "运行环境": "D:\\ai\\ComfyUI-h3 (PyTorch cu130 原生节点)",
            "生成画幅": "1152×2016 (768p → 1.5× 潜空间超分)",
            "原生帧率": "24 fps",
            "采样步数": "20 步一阶段 + 10 步超分精修",
            "采样器": "res_multistep / simple · SplitSigmas",
            "帧网格": "17k + 5（常用 107 帧 ≈ 4.46s）",
            "原生音频": "32 kHz 立体声（二阶段保持不变）",
        },
        "scripts": ["gpu-worker/h3_visuals.py", "gpu-worker/download_h3_models.py"],
        "migration": "整集 36 镜耗时超 12 小时红线，更适合作为重点开场/特写镜头的分层精修档，不建议全集无差别开启。",
    }

    h3_turbo_i2v = {
        "id": "i2v",
        "step": 3,
        "title": "图生视频渲染",
        "runner": "windows",
        "runner_label": "Windows RTX 4080S",
        "engine_name": "MiniMax H3 FL2VA · 8步 Turbo",
        "summary": "挂载官方 LightX2V 8 步加速 LoRA，保留 768p 24fps 原生画幅，力求在画质与整集耗时间取甜点。",
        "io": {"in": "keyframes/*.png + 结构化提示词", "out": "768×1344 · 24fps MP4 (+32kHz 原生立体声)"},
        "models": _h3_model_entries(with_turbo=True, with_upscale=False),
        "params": {
            "运行环境": "D:\\ai\\ComfyUI-h3 (PyTorch cu130 原生节点)",
            "生成画幅": "768×1344 (原生 768p)",
            "原生帧率": "24 fps",
            "采样步数": "8 步 (FL2V Turbo 8-step LoRA)",
            "采样器": "res_multistep / simple · BasicGuider",
            "帧网格": "17k + 5（常用 107 帧 ≈ 4.46s）",
            "原生音频": "32 kHz 立体声（可选保留或静音闭嘴）",
        },
        "scripts": ["gpu-worker/h3_visuals.py", "gpu-worker/download_h3_models.py"],
        "migration": "正式切换需同步适配 story_retime.py 与 story_codex.py；若画质达标，整集渲染时间最均衡。",
    }

    workflows = [
        _build_workflow(
            wf_id="wan22-prod",
            name="Wan 2.2 现行生产流",
            short_name="Wan 2.2 现行",
            status="active",
            badge="当前正式",
            tagline="4 步极速出片 · 544×960 16fps → RIFE 32fps",
            i2v_node=wan_i2v,
            retime_node=wan_retime,
            metrics=metrics_by_wf["wan22-prod"],
        ),
        _build_workflow(
            wf_id="h3-best",
            name="MiniMax H3 最佳画质流 (20步)",
            short_name="H3 最佳画质",
            status="trial",
            badge="对比测试",
            tagline="768p 24fps 原生无损感 · 角色保真明显提升",
            i2v_node=h3_best_i2v,
            retime_node=h3_retime(),
            metrics=metrics_by_wf["h3-best"],
        ),
        _build_workflow(
            wf_id="h3-upscale",
            name="MiniMax H3 1.5× 超分精修流",
            short_name="H3 1.5× 超分",
            status="trial",
            badge="对比测试",
            tagline="1152×2016 潜空间二阶段精修 · 适合关键特写/开场",
            i2v_node=h3_upscale_i2v,
            retime_node=h3_retime("另需调整 story_worker.py 12h 总等待阈值。"),
            metrics=metrics_by_wf["h3-upscale"],
        ),
        _build_workflow(
            wf_id="h3-turbo",
            name="MiniMax H3 8步快速预览流",
            short_name="H3 8步 Turbo",
            status="trial",
            badge="对比测试",
            tagline="768p 24fps + 8 步 Turbo LoRA · 速度与画质平衡候选",
            i2v_node=h3_turbo_i2v,
            retime_node=h3_retime(),
            metrics=metrics_by_wf["h3-turbo"],
        ),
    ]

    return {
        "episode_shot_baseline": DEFAULT_EPISODE_SHOTS,
        "default_workflow": "wan22-prod",
        "default_compare": ["wan22-prod", "h3-best"],
        "workflows": workflows,
    }
