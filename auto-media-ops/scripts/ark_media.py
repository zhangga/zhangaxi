#!/usr/bin/env python3
"""
Volcengine Ark (Seedream 5.5 + Seedance 2.0/2.5) Zero-Dependency Media Client.
Supports:
  - Text-to-Image & Multi-Reference Image-to-Image (Seedream 5.5 / 5.0-flash)
  - Multimodal Image-to-Video (Seedance 2.0-mini / 2.5-flash / 2.0-fast)
  - Hard CNY budget tracking & cap (<= 50 CNY / episode guardrail)
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import pathlib
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

DEFAULT_BASE_URL = "https://ark.cn-beijing.volces.com/api/v3"
DEFAULT_IMAGE_MODEL = "doubao-seedream-5-5-261028"
DEFAULT_VIDEO_MODEL = "doubao-seedance-2-0-mini-260615"

# Conservative CNY cost rates based on Volcengine Ark published pricing (used for budget guard)
IMAGE_OUTPUT_COST_CNY = {
    "doubao-seedream-5-5-261028": 0.15,        # ~0.13 CNY <=2.61MP, 0.23 CNY >2.61MP
    "doubao-seedream-5-0-flash-260915": 0.10,
    "doubao-seedream-5-0-pro-260628": 0.20,
}
IMAGE_REF_COST_CNY = 0.05  # per input reference image

# Video cost rates: CNY per 1M tokens (primary when Ark returns usage.total_tokens) & fallback per-sec (720p)
VIDEO_TOKEN_RATE_CNY_PER_M = {
    "doubao-seedance-2-0-mini-260615": 24.0,   # ~0.50 CNY/sec at 720p
    "doubao-seedance-2-0-fast-260128": 38.0,
    "doubao-seedance-2-5-flash-261115": 46.0,  # ~0.99 CNY/sec at 720p (text/image -> video)
    "doubao-seedance-2-5-260628": 70.0,
    "doubao-seedance-2-0-260128": 50.0,
}
VIDEO_FALLBACK_CNY_PER_SEC = {
    "doubao-seedance-2-0-mini-260615": 0.55,
    "doubao-seedance-2-0-fast-260128": 0.85,
    "doubao-seedance-2-5-flash-261115": 1.05,
    "doubao-seedance-2-5-260628": 1.55,
    "doubao-seedance-2-0-260128": 1.10,
}


class BudgetExceededError(RuntimeError):
    """Raised when an operation would exceed the episode CNY budget cap."""


def get_api_key() -> str:
    key = os.environ.get("ARK_API_KEY", "").strip()
    if not key:
        raise RuntimeError("ARK_API_KEY environment variable is not set.")
    return key


def get_base_url() -> str:
    return os.environ.get("SEEDREAM_BASE_URL", DEFAULT_BASE_URL).strip().rstrip("/")


def file_to_data_url(path: pathlib.Path) -> str:
    mime, _ = mimetypes.guess_type(str(path))
    if not mime:
        mime = "image/png"
    raw = path.read_bytes()
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:{mime};base64,{b64}"


def http_json(
    method: str,
    url: str,
    payload: dict[str, Any] | None = None,
    timeout: int = 120,
    retries: int = 3,
) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {get_api_key()}",
        "Content-Type": "application/json",
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                return json.loads(body)
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            last_err = RuntimeError(f"HTTP {exc.code} {url}: {err_body[:800]}")
            if exc.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(2.5 * attempt)
                continue
            raise last_err from exc
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(2.0 * attempt)
                continue
            raise
    assert last_err is not None
    raise last_err


def download_file(url: str, dest: pathlib.Path, timeout: int = 180) -> pathlib.Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "auto-media-ops/4.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        tmp = dest.with_suffix(dest.suffix + ".tmp")
        with open(tmp, "wb") as f:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                f.write(chunk)
        tmp.replace(dest)
    return dest


@dataclass
class BudgetTracker:
    max_cost_cny: float = 50.0
    spent_cny: float = 0.0
    events: list[dict[str, Any]] = field(default_factory=list)

    def check_projected(self, projected_cny: float, label: str) -> None:
        if self.spent_cny + projected_cny > self.max_cost_cny:
            raise BudgetExceededError(
                f"Budget cap exceeded before '{label}': spent=¥{self.spent_cny:.2f} "
                f"+ projected=¥{projected_cny:.2f} > cap=¥{self.max_cost_cny:.2f}"
            )

    def record(self, kind: str, label: str, model: str, cost_cny: float, meta: dict[str, Any] | None = None) -> None:
        self.spent_cny += cost_cny
        self.events.append({
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            "kind": kind,
            "label": label,
            "model": model,
            "cost_cny": round(cost_cny, 4),
            "cumulative_cny": round(self.spent_cny, 4),
            "meta": meta or {},
        })

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_cost_cny": self.max_cost_cny,
            "spent_cny": round(self.spent_cny, 3),
            "remaining_cny": round(max(0.0, self.max_cost_cny - self.spent_cny), 3),
            "event_count": len(self.events),
            "events": self.events,
        }

    def save(self, path: pathlib.Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")


def estimate_image_cost(model: str, ref_count: int = 0) -> float:
    base = IMAGE_OUTPUT_COST_CNY.get(model, 0.20)
    return base + ref_count * IMAGE_REF_COST_CNY


def estimate_video_cost(model: str, duration_sec: int, usage: dict[str, Any] | None = None) -> float:
    if usage:
        tokens = usage.get("total_tokens") or usage.get("completion_tokens") or 0
        if tokens and tokens > 0:
            rate = VIDEO_TOKEN_RATE_CNY_PER_M.get(model, 46.0)
            return (float(tokens) / 1_000_000.0) * rate
    return duration_sec * VIDEO_FALLBACK_CNY_PER_SEC.get(model, 1.0)


def generate_image(
    prompt: str,
    out_path: pathlib.Path,
    *,
    ref_images: list[pathlib.Path] | None = None,
    size: str = "2K",
    model: str = DEFAULT_IMAGE_MODEL,
    tracker: BudgetTracker | None = None,
    label: str = "image",
) -> dict[str, Any]:
    refs = [p for p in (ref_images or []) if p.exists()]
    proj = estimate_image_cost(model, len(refs))
    if tracker:
        tracker.check_projected(proj, label)

    payload: dict[str, Any] = {
        "model": model,
        "prompt": prompt,
        "size": size,
        "response_format": "url",
        "watermark": False,
    }
    if refs:
        encoded = [file_to_data_url(p) for p in refs]
        payload["image"] = encoded[0] if len(encoded) == 1 else encoded

    resp = http_json("POST", f"{get_base_url()}/images/generations", payload, timeout=120)
    items = resp.get("data") or []
    if not items:
        raise RuntimeError(f"Seedream returned empty data: {resp}")
    item = items[0]
    if item.get("error"):
        raise RuntimeError(f"Seedream item error: {item['error']}")

    if item.get("url"):
        download_file(item["url"], out_path)
    elif item.get("b64_json"):
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(base64.b64decode(item["b64_json"]))
    else:
        raise RuntimeError(f"Seedream returned neither url nor b64_json: {item}")

    actual_size = item.get("size", size)
    usage = resp.get("usage") or {}
    # Adjust slightly if > 2.61MP
    cost = proj
    if "x" in str(actual_size):
        try:
            w, h = [int(x) for x in str(actual_size).lower().split("x")]
            if w * h > 2_610_000:
                cost = 0.23 + len(refs) * IMAGE_REF_COST_CNY
        except ValueError:
            pass
    if tracker:
        tracker.record("image", label, model, cost, {"size": actual_size, "refs": len(refs), "usage": usage})
    return {
        "path": str(out_path),
        "size": actual_size,
        "model": model,
        "cost_cny": round(cost, 4),
        "usage": usage,
    }


def submit_video_task(
    prompt: str,
    *,
    first_frame: pathlib.Path | None = None,
    last_frame: pathlib.Path | None = None,
    ref_images: list[pathlib.Path] | None = None,
    duration: int = 5,
    ratio: str = "9:16",
    resolution: str = "720p",
    generate_audio: bool = True,
    watermark: bool = False,
    camera_fixed: bool = False,
    seed: int | None = None,
    model: str = DEFAULT_VIDEO_MODEL,
    tracker: BudgetTracker | None = None,
    label: str = "video",
) -> str:
    proj = estimate_video_cost(model, duration)
    if tracker:
        tracker.check_projected(proj, label)

    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    if first_frame and first_frame.exists():
        content.append({
            "type": "image_url",
            "image_url": {"url": file_to_data_url(first_frame)},
            "role": "first_frame",
        })
    if last_frame and last_frame.exists():
        content.append({
            "type": "image_url",
            "image_url": {"url": file_to_data_url(last_frame)},
            "role": "last_frame",
        })
    for ref in (ref_images or []):
        if ref.exists():
            content.append({
                "type": "image_url",
                "image_url": {"url": file_to_data_url(ref)},
                "role": "reference_image",
            })

    payload: dict[str, Any] = {
        "model": model,
        "content": content,
        "duration": int(duration),
        "ratio": ratio,
        "resolution": resolution,
        "watermark": watermark,
        "generate_audio": generate_audio,
    }
    if camera_fixed:
        payload["camera_fixed"] = True
    if seed is not None:
        payload["seed"] = int(seed)

    resp = http_json("POST", f"{get_base_url()}/contents/generations/tasks", payload, timeout=120)
    task_id = resp.get("id")
    if not task_id:
        raise RuntimeError(f"Seedance did not return task id: {resp}")
    return str(task_id)


def poll_video_task(
    task_id: str,
    out_path: pathlib.Path,
    *,
    model: str = DEFAULT_VIDEO_MODEL,
    duration: int = 5,
    poll_interval: float = 6.0,
    max_wait_sec: float = 420.0,
    tracker: BudgetTracker | None = None,
    label: str = "video",
) -> dict[str, Any]:
    start = time.time()
    url = f"{get_base_url()}/contents/generations/tasks/{task_id}"
    while True:
        resp = http_json("GET", url, None, timeout=60)
        status = str(resp.get("status", "")).lower()
        if status == "succeeded":
            content = resp.get("content") or {}
            video_url = content.get("video_url") or resp.get("video_url")
            if not video_url:
                raise RuntimeError(f"Task {task_id} succeeded but video_url missing: {resp}")
            download_file(video_url, out_path, timeout=240)
            usage = resp.get("usage") or {}
            actual_dur = resp.get("duration") or duration
            cost = estimate_video_cost(model, int(actual_dur), usage)
            if tracker:
                tracker.record(
                    "video",
                    label,
                    model,
                    cost,
                    {
                        "task_id": task_id,
                        "duration": actual_dur,
                        "resolution": resp.get("resolution"),
                        "ratio": resp.get("ratio"),
                        "usage": usage,
                        "elapsed_sec": round(time.time() - start, 1),
                    },
                )
            return {
                "task_id": task_id,
                "path": str(out_path),
                "duration": actual_dur,
                "resolution": resp.get("resolution"),
                "ratio": resp.get("ratio"),
                "usage": usage,
                "cost_cny": round(cost, 4),
                "elapsed_sec": round(time.time() - start, 1),
            }
        if status in ("failed", "cancelled", "expired"):
            raise RuntimeError(f"Task {task_id} {status}: {resp.get('error') or resp}")
        if time.time() - start > max_wait_sec:
            raise TimeoutError(f"Task {task_id} timed out after {max_wait_sec}s (last status={status})")
        time.sleep(poll_interval)
