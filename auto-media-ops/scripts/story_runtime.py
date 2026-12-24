"""Offline Mac preflight for the EP04 production toolchain.

`python3 scripts/story_runtime.py check` only inspects local dependencies.
`prepare` is opt-in and stages a private, version-checked copy of the EP04
environments. It never executes the old project's scripts or installs from PyPI.
The model files stay in assets/models and Remotion stays in video-studio.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".venv/story-runtime"
STUDIO = ROOT / "video-studio"
COMPOSITOR = STUDIO / "node_modules/@remotion/compositor-darwin-arm64"
MODELS = ROOT / "assets/models"
PYTHON = Path("/opt/homebrew/opt/python@3.11/bin/python3.11")
LIB = Path("lib/python3.11/site-packages")
ENV = {"PATH": "/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "en_US.UTF-8"}
MODEL_FILES = {
    "rife": ("rife49.pth", "e55fd00f3cc184e3c65961f4bb827a9da022e78eed36b055242c0ac30000d533"),
    "kokoro": ("kokoro-v1.0.onnx", "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5"),
    "voices": ("voices-v1.0.bin", "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"),
}
VOICES = {"af_bella", "af_heart", "am_puck", "af_sarah", "af_nicole", "af_sky", "af_kore"}
FFMPEG_SHA = "591260c945d0eef150e3bf82b0ef988bd36a9cecc18ff05d6679617159f0a95e"
SOURCES_SHA = "d21d299389e08b057138a20ef5bff50476b67b511c61dcbb73357f877965fed3"


def _digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def _verify(path: Path, expected: str) -> None:
    if path.is_symlink() or not path.is_file() or _digest(path) != expected:
        raise ValueError(f"文件缺失或与制作基线不符 {path.name}")


def _samples(folder: Path, output: Path | None = None) -> int:
    manifest = folder / "sources.json"
    _verify(manifest, SOURCES_SHA)
    sources = json.loads(manifest.read_text(encoding="utf-8"))
    if output:
        (output / ".cache").mkdir(parents=True)
        shutil.copyfile(manifest, output / manifest.name)
    for name, meta in sources.items():
        filename = name + Path(meta["url"]).suffix
        path = folder / ".cache" / filename
        _verify(path, meta["sha256"])
        if output:
            shutil.copyfile(path, output / ".cache" / filename)
    return len(sources)


def _run(*args, env=None, cwd=ROOT) -> str:
    result = subprocess.run(args, env={**ENV, **(env or {})}, cwd=cwd, text=True,
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=20, check=True)
    return result.stdout.strip()


def _report(home: Path) -> dict:
    tools = {}
    missing = []
    info = {}
    checks = {}

    def check(name, fn):
        try:
            fn()
            checks[name] = True
        except (OSError, ValueError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
            checks[name] = False
            reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            if isinstance(exc, subprocess.CalledProcessError) and exc.stderr and exc.stderr.strip():
                reason = exc.stderr.strip().splitlines()[-1][:200]
            missing.append(f"{name}（{reason}）")

    def executable(name, path):
        if not path.is_file() or not os.access(path, os.X_OK):
            raise ValueError(f"找不到可执行文件 {path}")
        tools[name] = str(path)
        return path

    def model(key):
        filename, sha = MODEL_FILES[key]
        path = MODELS / filename
        _verify(path, sha)
        if key == "voices":
            with zipfile.ZipFile(path) as bank:
                if not {v + ".npy" for v in VOICES}.issubset(bank.namelist()):
                    raise ValueError("缺少角色音色")
        tools[key] = str(path)

    def remotion():
        node = executable("node", Path("/opt/homebrew/bin/node"))
        executable("chrome", Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))
        executable("remotion", STUDIO / "node_modules/.bin/remotion")
        info["remotion"] = _run(node, "-e", """
for (const name of ['@remotion/cli','react','react-dom','@remotion/renderer','remotion'])
    require.resolve(name)
console.log(require('remotion/package.json').version)
""", cwd=STUDIO)

    def metal():
        xcrun = executable("xcrun", Path("/usr/bin/xcrun"))
        executable("clang", Path(_run(xcrun, "--find", "clang++")))
        sdk = Path(_run(xcrun, "--show-sdk-path"))
        if not (sdk / "System/Library/Frameworks/Metal.framework").is_dir():
            raise ValueError("缺少 Metal SDK")

    def video():
        ffmpeg = home / "ffmpeg"
        _verify(ffmpeg, FFMPEG_SHA)
        executable("ffmpeg", ffmpeg)
        encoders = _run(ffmpeg, "-hide_banner", "-encoders")
        filters = _run(ffmpeg, "-hide_banner", "-filters")
        for key in ("libx264", "aac", "overlay", "scale", "atempo", "loudnorm"):
            if key not in (encoders + filters).split():
                raise ValueError(f"缺少 {key}")

    def probe():
        ffprobe = executable("ffprobe", COMPOSITOR / "ffprobe")
        tools["ffprobe_lib"] = str(COMPOSITOR)
        _run(ffprobe, "-version", env={"DYLD_LIBRARY_PATH": str(COMPOSITOR)})

    def python_libs(role, command):
        python = executable(role + "_python", home / role / "bin/python")
        info[role] = _run(python, "-I", "-B", "-c", command)
        if role == "rife" and not info[role].endswith("mps"):
            raise ValueError("PyTorch 无法使用 Metal 加速")

    def samples():
        info["samples"] = _samples(home / "samples")
        tools["samples"] = str(home / "samples")

    for key in MODEL_FILES:
        check(key, lambda: model(key))
    check("Remotion、Node 与 Chrome", remotion)
    check("Metal 编译环境", metal)
    check("FFprobe", probe)
    check("FFmpeg 视频编码", video)
    check("配乐与拟音采样", samples)
    check("Kokoro 英文配音与混音", lambda: python_libs("audio", """
import numpy, onnxruntime, soundfile, pyloudnorm, imageio_ffmpeg, scipy.signal, scipy.ndimage
from kokoro_onnx.config import DEFAULT_VOCAB
assert DEFAULT_VOCAB and 'CPUExecutionProvider' in onnxruntime.get_available_providers()
assert 'WAV' in soundfile.available_formats()
print(onnxruntime.__version__)
"""))
    check("RIFE 补帧与 MPS", lambda: python_libs("rife", """
import numpy, torch
from PIL import Image, ImageDraw, ImageFont
print(torch.__version__, 'mps' if torch.backends.mps.is_available() else 'cpu')
"""))
    return {"ok": not missing, "missing": missing, "tools": tools, "checks": checks, "info": info}


def runtime_report() -> dict:
    """Report installed local tools only, without starting a production job."""
    return _report(RUNTIME)


# One-time import from this Mac's known EP04 sources. No queue path or shell command
# can be supplied by a job. Other machines can use the checked layout directly.
DAY = ROOT / "content/2026-12-21"
AUDIO_ENV = DAY / "xiaoman-blue-ep02-dumpling-earmuffs/video/review/solstice/audio/.work/env"
SAMPLES = DAY / "xiaoman-blue-ep04-christmas-eve/video/review/work/audio3"
RIFE_ENV = Path("/private/tmp/astra-third.iRL5eZOx/mps")
VIDEO_FF = Path("/private/tmp/astra-movie.uwOwpS/env") / LIB / "imageio_ffmpeg/binaries/ffmpeg-macos-aarch64-v9.0"
AUDIO = """
_cffi_backend.cpython-311-darwin.so _soundfile.py _soundfile_data attr attrs cffi
cloudpickle dlinfo espeakng_loader flatbuffers google imageio_ffmpeg joblib kokoro_onnx
numpy onnxruntime packaging phonemizer pycparser pyloudnorm scipy soundfile.py typing_extensions.py
""".split()
RIFE = """
torch functorch torchgen numpy PIL filelock typing_extensions.py jinja2 markupsafe
fsspec networkx sympy mpmath packaging
""".split()


def _copy_packages(src: Path, dest: Path, names: list[str], expected: str) -> None:
    packages = {Path(name).stem for name in names} | {"pillow", "protobuf"}
    sha = hashlib.sha256()
    for item in sorted(src.iterdir()):
        if item.name not in names and not (item.name.endswith(".dist-info") and item.name.split("-")[0] in packages):
            continue
        if item.is_symlink():
            raise ValueError(f"依赖不能是符号链接 {item.name}")
        for path in sorted(item.rglob("*")) if item.is_dir() else [item]:
            if path.is_symlink():
                raise ValueError(f"依赖不能是符号链接 {path.name}")
            if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc" or path.name == ".DS_Store":
                continue
            relative = path.relative_to(src)
            target = dest / relative
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copy(path, target)
            sha.update(str(relative).encode() + b"\0" + bytes.fromhex(_digest(target)))
    if sha.hexdigest() != expected:
        raise ValueError(f"本地依赖与 EP04 基线不符 {src}")


def prepare() -> dict:
    """Stage only the media libraries, then publish the directory if all checks pass."""
    if RUNTIME.is_symlink() or RUNTIME.parent.is_symlink():
        raise ValueError("运行目录不能是符号链接")
    if RUNTIME.exists():
        return runtime_report()
    RUNTIME.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=RUNTIME.parent) as tmp:
        stage = Path(tmp) / "story-runtime"
        stage.mkdir()
        shutil.copy(VIDEO_FF, stage / "ffmpeg")
        _verify(stage / "ffmpeg", FFMPEG_SHA)
        _samples(SAMPLES, stage / "samples")
        for role, src, names, digest in (
            ("audio", AUDIO_ENV, AUDIO, "ba047c475d91be87e1967f5b98f579af7d679714ca2298df3ff208cd4b0f5ac0"),
            ("rife", RIFE_ENV, RIFE, "2dc9b0fb7f2c58f37a78398841f2b8144d12a0a51265339cc01a5baa22d49ff0"),
        ):
            _run(PYTHON, "-I", "-B", "-m", "venv", "--without-pip", stage / role)
            _copy_packages(src / LIB, stage / role / LIB, names, digest)
        report = _report(stage)
        if not report["ok"]:
            raise ValueError("、".join(report["missing"]))
        stage.rename(RUNTIME)
    return runtime_report()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="本机英语故事出片依赖检查，默认只读。prepare 离线复制已验证的 EP04 依赖。")
    parser.add_argument("action", nargs="?", choices=("check", "prepare"), default="check")
    mode = parser.parse_args(argv).action
    try:
        result = prepare() if mode == "prepare" else runtime_report()
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        result = {"ok": False, "missing": [str(exc)], "tools": {}}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
