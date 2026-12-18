"""Run in the Qwen3-TTS virtual environment. Voices come only from original descriptions."""
import gc
import json
from pathlib import Path
import sys

import numpy as np
from qwen_tts import Qwen3TTSModel
import soundfile as sf
import torch


def model(name):
    return Qwen3TTSModel.from_pretrained(
        str(Path.cwd() / "models" / ("Qwen3-TTS-12Hz-1.7B-" + name)),
        device_map="cuda:0", dtype=torch.bfloat16, attn_implementation="sdpa",
        local_files_only=True)


def save(samples, rate, path):
    if not np.isfinite(samples).all() or np.max(np.abs(samples)) < .001:
        raise ValueError("Invalid speech output")
    tmp = path.with_suffix(".tmp.wav")
    sf.write(tmp, samples, rate)
    tmp.replace(path)


def synthesize(folder):
    report = json.loads((folder / "episode_script.json").read_text(encoding="utf-8"))
    lines = {}
    for i, shot in enumerate(report["shots"], 1):
        text = shot.get("line", "").strip()
        if text:
            speaker = shot.get("speaker", "narrator")
            lines.setdefault(speaker, []).append((text, folder / f"voice-{i:02}.wav"))
    design = None
    for speaker, cues in lines.items():
        text, path = cues[0]
        if path.exists():
            continue
        voice = (report["narrator_voice"] if speaker == "narrator"
                 else report["characters"][speaker]["voice"])
        if design is None:
            design = model("VoiceDesign")
        torch.manual_seed(107)
        waves, rate = design.generate_voice_design(text=text, language="Chinese", instruct=voice)
        save(waves[0], rate, path)
    del design
    gc.collect()
    torch.cuda.empty_cache()
    base = None
    for cues in lines.values():
        text, path = cues[0]
        for line, dest in cues[1:]:
            if dest.exists():
                continue
            if base is None:
                base = model("Base")
            waves, rate = base.generate_voice_clone(
                text=line, language="Chinese", ref_audio=str(path), ref_text=text)
            save(waves[0], rate, dest)


if __name__ == "__main__":
    synthesize(Path(sys.argv[1]))
