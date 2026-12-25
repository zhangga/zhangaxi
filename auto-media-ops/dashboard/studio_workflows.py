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
import studio
import studio_compare

DEFAULT_EPISODE_SHOTS = 36
TIERED_HERO_SHOTS = 6
TIERED_STANDARD_SHOTS = DEFAULT_EPISODE_SHOTS - TIERED_HERO_SHOTS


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

    # Combine measured H3 1.5x upscale (hero/opening) + 768p 20-step (standard) into tiered production metrics.
    best_m = summary["h3-best"]
    up_m = summary["h3-upscale"]
    if best_m["avg_sec_per_shot"] is not None and up_m["avg_sec_per_shot"] is not None:
        tiered_avg = round(
            (TIERED_HERO_SHOTS * up_m["avg_sec_per_shot"] + TIERED_STANDARD_SHOTS * best_m["avg_sec_per_shot"])
            / DEFAULT_EPISODE_SHOTS,
            1,
        )
    elif best_m["avg_sec_per_shot"] is not None:
        tiered_avg = best_m["avg_sec_per_shot"]
    else:
        tiered_avg = up_m["avg_sec_per_shot"]
    tiered_per_shot = buckets["h3-best"]["per_shot"] + buckets["h3-upscale"]["per_shot"]
    tiered_samples = []
    seen_slugs = set()
    for sample in buckets["h3-upscale"]["samples"] + buckets["h3-best"]["samples"]:
        if sample["run_slug"] not in seen_slugs:
            seen_slugs.add(sample["run_slug"])
            tiered_samples.append(sample)
    summary["h3-tiered-prod"] = {
        "measured_packets": best_m["measured_packets"] + up_m["measured_packets"],
        "measured_shots": best_m["measured_shots"] + up_m["measured_shots"],
        "active_runs": best_m["active_runs"] + up_m["active_runs"],
        "avg_sec_per_shot": tiered_avg,
        "median_sec_per_shot": round(statistics.median(tiered_per_shot), 1) if tiered_per_shot else None,
        "est_episode_min": round(tiered_avg * DEFAULT_EPISODE_SHOTS / 60.0, 1) if tiered_avg is not None else None,
        "playable_samples": tiered_samples[:6],
    }
    return summary


def _routing_summary(routing: dict) -> str:
    backends = story_codex.configured_backends(routing)
    if backends == ("codex",):
        return "全流程 Codex CLI（agy 就绪可切换）"
    if backends == ("agy",):
        return "全流程 Antigravity (agy)"
    return "按阶段混合分流（agy + Codex）"


def _shared_nodes_before(routing: dict) -> list[dict]:
    draft_b, draft_m = story_codex.resolve_target("draft", routing)
    movie_b, movie_m = story_codex.resolve_target("movie", routing)
    if draft_b == movie_b:
        plan_engine = f"{story_codex.backend_label(draft_b)} 策划与导演 + 飞书交互卡"
    else:
        plan_engine = f"{story_codex.backend_label(draft_b)} 策划 / {story_codex.backend_label(movie_b)} 导演"
    if movie_b == "agy":
        kf_engine = "Nano Banana (image-generator) · 角色 V4 参考"
        kf_model = {
            "role": "首帧插画生成",
            "file": "原生 image-generator 子代理 (Nano Banana · 引用 V4 原图)",
            "precision": "Antigravity",
            "size_gib": None,
        }
    else:
        kf_engine = "ImageGen · 角色 V4 参考"
        kf_model = {
            "role": "首帧插画生成",
            "file": "内置 ImageGen (引用 V4 原图)",
            "precision": "Codex",
            "size_gib": None,
        }
    return [
        {
            "id": "plan",
            "step": 1,
            "title": "选题策划与确认",
            "runner": "mac",
            "runner_label": "Mac · 飞书确认",
            "engine_name": plan_engine,
            "summary": "本人点题或点播生成候选卡，点击「确认制作」后原子分配集号并开工。",
            "io": {"in": "飞书私聊选题 / 灵感池", "out": "主分镜 episode_script.json + script.md"},
            "models": [
                {
                    "role": "选题策划 (draft)",
                    "file": story_codex.display_target(draft_b, draft_m),
                    "precision": story_codex.backend_label(draft_b),
                    "size_gib": None,
                },
                {
                    "role": "导演与后期会话 (movie)",
                    "file": story_codex.display_target(movie_b, movie_m),
                    "precision": story_codex.backend_label(movie_b),
                    "size_gib": None,
                },
            ],
            "params": {
                "系列范围": "kids_sci / kids_story",
                "后端策略": _routing_summary(routing),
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
            "engine_name": kf_engine,
            "summary": "基于 V4 小满与蓝豆双人设定原图生成逐镜高清首帧（及可选尾帧 last_frame），写入 SHA-256 清单。",
            "io": {"in": "角色 V4 原图 + 分镜画面提示", "out": "keyframes/*.png (≤32MP，支持首尾帧) + v3 清单"},
            "models": [
                kf_model,
                {"role": "备用本机文生图", "file": "z_image_turbo_bf16.safetensors + qwen_3_4b", "precision": "BF16/FP8", "size_gib": None},
            ],
            "params": {
                "角色基准": "inbox/xiaoman-blue-storybook-v4",
                "生图通道": "Antigravity image-generator" if movie_b == "agy" else "Codex 内置 ImageGen",
                "校验机制": "v3 manifest + 首尾帧 SHA-256 回执防篡改",
                "画面约束": "画面内不生成文字、水印或字母",
            },
            "scripts": ["scripts/story_production.py", "scripts/handoff.py", "scripts/story_codex.py"],
            "migration": "",
        },
    ]


def _shared_nodes_after(routing: dict) -> list[dict]:
    kokoro_file, kokoro_sha = story_runtime.MODEL_FILES["kokoro"]
    voices_file, voices_sha = story_runtime.MODEL_FILES["voices"]
    audit_b, audit_m = story_codex.resolve_target("audit", routing)
    audit_tag = story_codex.model_tag(audit_b, audit_m)
    listen_mode = "read_file 原生音频直读（24kHz WAV）" if audit_b == "agy" else "audio/emitAudio 原生输入（24kHz WAV）"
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
            "engine_name": f"{story_codex.backend_label(audit_b)} · {audit_m} + 实播/听审校验",
            "summary": "逐版原速播放器实播核验掉帧，独立会话听全长音频并按十项量表复评返修。",
            "io": {"in": "deliverables-staging 双版视频 + SRT + 封面", "out": "creative-review.json + 实播/听审凭证"},
            "models": [
                {
                    "role": "独立盲审模型（原生音频）",
                    "file": audit_tag,
                    "precision": f"{story_codex.backend_label(audit_b)} · 无记忆独立会话",
                    "size_gib": None,
                },
            ],
            "params": {
                "抽帧核查": "前 3 秒 4fps + 全片 1fps + 字幕中点",
                "听审要求": listen_mode,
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
    routing: dict,
) -> dict:
    i2v = dict(i2v_node, metrics=metrics)
    nodes = [*_shared_nodes_before(routing), i2v, retime_node, *_shared_nodes_after(routing)]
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
    routing = studio.read_routing(root=root)
    compare_snap = studio_compare.snapshot(root=root)
    metrics_by_wf = _aggregate_metrics(compare_snap)
    rife_file, rife_sha = story_runtime.MODEL_FILES["rife"]

    h3_retime = {
        "id": "retime",
        "step": 4,
        "title": "逐镜光流补帧与切片",
        "runner": "mac",
        "runner_label": "Mac · MPS GPU",
        "engine_name": "RIFE 4.9 · 24 → 48 fps",
        "summary": "按精确帧边界切分 H3 24 fps 洁净底片并独立 2× 光流补帧至 48 fps，供 30 fps 终版无顿挫采样（向下兼容 16→32 fps 旧包）。",
        "io": {"in": "24 fps H3 收片底片 (1080×1920 精确帧率)", "out": "逐镜 48 fps 无损 RGB 缓存 + index.json"},
        "models": [
            {"role": "光流补帧模型", "file": rife_file, "precision": "FP16 (MPS)", "size_gib": None, "sha256_short": rife_sha[:12]},
        ],
        "params": {
            "输入帧率": "24 fps（17k+5 精确帧网格）",
            "输出帧率": "48 fps (2× 逐镜补帧，再采样至 30 fps)",
            "切帧方式": "trim=start_frame 帧精确切片（零累积漂移）",
            "队列看门狗": "连续 12h 无新进展才暂停（支持隔夜渲染）",
        },
        "scripts": ["scripts/story_retime.py", "scripts/story_worker.py"],
        "migration": "",
    }

    h3_tiered_i2v = {
        "id": "i2v",
        "step": 3,
        "title": "图生视频渲染",
        "runner": "windows",
        "runner_label": "Windows RTX 4080S",
        "engine_name": "MiniMax H3 分层正式 · 开场/特写 1.5× + 其余 20步",
        "summary": "开场、魔法转场与高光特写包启用 1.5× 3D 潜空间精修（1152×2016），其余常规镜头包走 768p 20 步标准档（768×1344），兼顾画质上限与隔夜整集出片。",
        "io": {"in": "keyframes/*.png (+可选 last_frame) + 每包 2–3 镜", "out": "768×1344 / 1152×2016 · 24fps 洁净静音底片"},
        "models": _h3_model_entries(with_turbo=False, with_upscale=True),
        "params": {
            "运行环境": "D:\\ai\\ComfyUI-h3 (PyTorch cu130 原生节点)",
            "生成画幅": f"1152×2016 ({TIERED_HERO_SHOTS}镜) + 768×1344 ({TIERED_STANDARD_SHOTS}镜)",
            "原生帧率": "24 fps (精确 CFR 封装)",
            "采样步数": "20 步标准 / 重点包 20+10 步超分",
            "采样器": "res_multistep / simple · BasicGuider / SplitSigmas",
            "帧网格": "17k + 5（常用 90/107/124 帧）",
            "首尾帧控制": "支持可选 last_frame 首尾帧锚定 + SHA-256 校验",
            "原生音频": "默认静音底片（Mac Kokoro 统一英文配音）",
        },
        "scripts": ["gpu-worker/h3_visuals.py", "gpu-worker/mastering.py", "templates/shot_pack_h3.json"],
        "migration": "",
    }

    wan_i2v = {
        "id": "i2v",
        "step": 3,
        "title": "图生视频渲染",
        "runner": "windows",
        "runner_label": "Windows RTX 4080S",
        "engine_name": "Wan 2.2 I2V A14B · Q4 + 4步 LoRA",
        "summary": "历史生产基线（ComfyUI-GGUF 高低噪 4 步采样）。速度最快，队列仍完全保留兼容，供回看与对照。",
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
        "summary": "历史 16 fps 底片 2× 光流补帧至 32 fps 无损 RGB，story_retime.py 已完整保留向下兼容。",
        "io": {"in": "16 fps 收片底片 (1080×1920)", "out": "逐镜 32 fps 无损 RGB 缓存 + index.json"},
        "models": [
            {"role": "光流补帧模型", "file": rife_file, "precision": "FP16 (MPS)", "size_gib": None, "sha256_short": rife_sha[:12]},
        ],
        "params": {
            "输入帧率": "16 fps（4n+1 帧网格）",
            "输出帧率": "32 fps (2× 逐镜补帧)",
            "光流尺度": "544×960 四尺度光流 → 1080×1920 Warp",
        },
        "scripts": ["scripts/story_retime.py"],
        "migration": "",
    }

    h3_best_i2v = {
        "id": "i2v",
        "step": 3,
        "title": "图生视频渲染",
        "runner": "windows",
        "runner_label": "Windows RTX 4080S",
        "engine_name": "MiniMax H3 FL2VA · 全集 768p 20步",
        "summary": "独立 ComfyUI-h3 原生 int8_convrot + 全精度 FP16 Video VAE，角色五官与材质锁定大幅领先，现为分层生产流的常规镜头档。",
        "io": {"in": "keyframes/*.png (+可选 last_frame) + 结构化提示词", "out": "768×1344 · 24fps 洁净底片"},
        "models": _h3_model_entries(with_turbo=False, with_upscale=False),
        "params": {
            "运行环境": "D:\\ai\\ComfyUI-h3 (PyTorch cu130 原生节点)",
            "生成画幅": "768×1344 (原生 768p)",
            "原生帧率": "24 fps",
            "采样步数": "20 步标准采样（无 Turbo 损失）",
            "采样器": "res_multistep / simple · BasicGuider",
            "帧网格": "17k + 5（常用 90/107 帧）",
            "原生音频": "默认静音底片（对比模式可勾选 32 kHz 原声）",
        },
        "scripts": ["gpu-worker/h3_visuals.py", "gpu-worker/download_h3_models.py", "gpu-worker/SETUP_H3_TRIAL.md"],
        "migration": "",
    }

    h3_upscale_i2v = {
        "id": "i2v",
        "step": 3,
        "title": "图生视频渲染",
        "runner": "windows",
        "runner_label": "Windows RTX 4080S",
        "engine_name": "MiniMax H3 FL2VA · 全集 1.5× 超分精修",
        "summary": "768p 20 步基础采样后追加 3D 潜空间 1.5× 放大与 10 步精修，细节最锐但耗时翻倍，正式生产仅用于开场/特写包。",
        "io": {"in": "keyframes/*.png (+可选 last_frame) + 结构化提示词", "out": "1152×2016 · 24fps 洁净底片"},
        "models": _h3_model_entries(with_turbo=False, with_upscale=True),
        "params": {
            "运行环境": "D:\\ai\\ComfyUI-h3 (PyTorch cu130 原生节点)",
            "生成画幅": "1152×2016 (768p → 1.5× 潜空间超分)",
            "原生帧率": "24 fps",
            "采样步数": "20 步一阶段 + 10 步超分精修",
            "采样器": "res_multistep / simple · SplitSigmas",
            "帧网格": "17k + 5（常用 90/107 帧）",
            "原生音频": "默认静音底片（二阶段音频不变）",
        },
        "scripts": ["gpu-worker/h3_visuals.py", "gpu-worker/download_h3_models.py"],
        "migration": "全集 36 镜均开超分耗时约 13.6 小时，生产默认按「H3 分层正式流」仅对开场与特写包开启。",
    }

    h3_turbo_i2v = {
        "id": "i2v",
        "step": 3,
        "title": "图生视频渲染",
        "runner": "windows",
        "runner_label": "Windows RTX 4080S",
        "engine_name": "MiniMax H3 FL2VA · 8步 Turbo（已淘汰）",
        "summary": "挂载官方 LightX2V 8 步加速 LoRA。实片对比画质与动态不如 20 步标准档，仅留作对比档不入正式生产。",
        "io": {"in": "keyframes/*.png + 结构化提示词", "out": "768×1344 · 24fps 试片"},
        "models": _h3_model_entries(with_turbo=True, with_upscale=False),
        "params": {
            "运行环境": "D:\\ai\\ComfyUI-h3 (PyTorch cu130 原生节点)",
            "生成画幅": "768×1344 (原生 768p)",
            "原生帧率": "24 fps",
            "采样步数": "8 步 (FL2V Turbo 8-step LoRA)",
            "采样器": "res_multistep / simple · BasicGuider",
            "帧网格": "17k + 5（常用 107 帧 ≈ 4.46s）",
            "原生音频": "对比测试可选保留",
        },
        "scripts": ["gpu-worker/h3_visuals.py", "gpu-worker/download_h3_models.py"],
        "migration": "实片画质未达正式标准，已在导演提示词中禁用（turbo=false），仅保留用于对比回归。",
    }

    workflows = [
        _build_workflow(
            wf_id="h3-tiered-prod",
            name="MiniMax H3 分层生产流",
            short_name="H3 分层正式",
            status="active",
            badge="当前正式",
            tagline="开场/特写 1.5× 超分 + 其余 768p 20步 · 24→48fps",
            i2v_node=h3_tiered_i2v,
            retime_node=h3_retime,
            metrics=metrics_by_wf["h3-tiered-prod"],
            routing=routing,
        ),
        _build_workflow(
            wf_id="wan22-prod",
            name="Wan 2.2 历史生产流",
            short_name="Wan 2.2 历史",
            status="legacy",
            badge="历史基线",
            tagline="4 步极速出片 · 544×960 16fps → RIFE 32fps（保留兼容）",
            i2v_node=wan_i2v,
            retime_node=wan_retime,
            metrics=metrics_by_wf["wan22-prod"],
            routing=routing,
        ),
        _build_workflow(
            wf_id="h3-best",
            name="MiniMax H3 全集 20步档",
            short_name="H3 20步",
            status="trial",
            badge="常规镜头档",
            tagline="全集 768p 24fps 20 步 · 约 6.6 小时/集",
            i2v_node=h3_best_i2v,
            retime_node=h3_retime,
            metrics=metrics_by_wf["h3-best"],
            routing=routing,
        ),
        _build_workflow(
            wf_id="h3-upscale",
            name="MiniMax H3 1.5× 超分档",
            short_name="H3 1.5× 超分",
            status="trial",
            badge="开场特写档",
            tagline="1152×2016 潜空间二阶段精修 · 专供开场与高光特写",
            i2v_node=h3_upscale_i2v,
            retime_node=h3_retime,
            metrics=metrics_by_wf["h3-upscale"],
            routing=routing,
        ),
        _build_workflow(
            wf_id="h3-turbo",
            name="MiniMax H3 8步 Turbo",
            short_name="H3 8步 Turbo",
            status="legacy",
            badge="对比淘汰",
            tagline="768p 8 步 LoRA · 画质不如 20 步，仅保留对照",
            i2v_node=h3_turbo_i2v,
            retime_node=h3_retime,
            metrics=metrics_by_wf["h3-turbo"],
            routing=routing,
        ),
    ]

    return {
        "episode_shot_baseline": DEFAULT_EPISODE_SHOTS,
        "default_workflow": "h3-tiered-prod",
        "default_compare": ["h3-tiered-prod", "wan22-prod"],
        "model_routing": routing,
        "telemetry": studio.read_telemetry_summary(root=root),
        "workflows": workflows,
    }
