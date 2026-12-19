#!/usr/bin/env python3
"""
Studio-grade offline BGM & cinematic SFX generator for v5 Noir Hybrid videos.
Zero external dependencies (pure Python + math + random + array), 48 kHz stereo WAV.
Replaces the legacy sine-wave beeper with punchy dark-investigative beats,
warm filtered sub-bass, tight percussion, and broadcast transition SFX.

Also honors any user-supplied MP3/WAV placed directly in assets/audio/bgm/ or sfx/.
"""
from __future__ import annotations

import array
import math
import pathlib
import random
import wave

ROOT = pathlib.Path(__file__).resolve().parents[1]
AUDIO_DIR = ROOT / "assets" / "audio"
BGM_DIR = AUDIO_DIR / "bgm"
SFX_DIR = AUDIO_DIR / "sfx"
SR = 48000


def write_stereo_wav(path: pathlib.Path, left: list[float], right: list[float], peak: float = 0.88) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = min(len(left), len(right))
    max_val = max((max(abs(left[i]), abs(right[i])) for i in range(n)), default=1.0)
    scale = (peak / max_val) if max_val > 1e-6 else 1.0
    pcm = array.array("h", [0]) * (n * 2)
    for i in range(n):
        lv = max(-1.0, min(1.0, math.tanh(left[i] * scale * 1.05)))
        rv = max(-1.0, min(1.0, math.tanh(right[i] * scale * 1.05)))
        pcm[2 * i] = int(lv * 32767)
        pcm[2 * i + 1] = int(rv * 32767)
    tmp = path.with_suffix(".tmp.wav")
    with wave.open(str(tmp), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    tmp.replace(path)


def midi_to_hz(note: float) -> float:
    return 440.0 * (2.0 ** ((note - 69.0) / 12.0))


def add_kick(L: list[float], R: list[float], start_sec: float, gain: float = 0.85, pitch_start: float = 148.0, pitch_end: float = 44.0, dur: float = 0.28) -> None:
    s0 = int(start_sec * SR)
    length = int(dur * SR)
    n = len(L)
    phase = 0.0
    for k in range(length):
        idx = s0 + k
        if idx < 0 or idx >= n:
            continue
        t = k / SR
        freq = pitch_end + (pitch_start - pitch_end) * math.exp(-t * 34.0)
        phase += math.tau * freq / SR
        env = min(1.0, t * 450.0) * math.exp(-t * 11.5)
        click = math.sin(math.tau * 1800.0 * t) * math.exp(-t * 240.0) * 0.22
        val = math.tanh((math.sin(phase) * 1.35 + click) * env) * gain
        L[idx] += val
        R[idx] += val


def add_hat(L: list[float], R: list[float], start_sec: float, rng: random.Random, gain: float = 0.16, dur: float = 0.055, pan: float = 0.12) -> None:
    s0 = int(start_sec * SR)
    length = int(dur * SR)
    n = len(L)
    prev = 0.0
    prev2 = 0.0
    lg = gain * (1.0 - max(0.0, pan))
    rg = gain * (1.0 + min(0.0, pan))
    for k in range(length):
        idx = s0 + k
        if idx < 0 or idx >= n:
            continue
        t = k / SR
        w = rng.uniform(-1.0, 1.0)
        # Simple 2nd-order high-pass feel for crisp hi-hat sizzle
        hp = w - 1.45 * prev + 0.55 * prev2
        prev2 = prev
        prev = w
        env = min(1.0, t * 800.0) * math.exp(-t * (1.0 / (dur * 0.28)))
        val = hp * env
        L[idx] += val * lg
        R[idx] += val * rg


def add_rim_snare(L: list[float], R: list[float], start_sec: float, rng: random.Random, gain: float = 0.42) -> None:
    s0 = int(start_sec * SR)
    length = int(0.14 * SR)
    n = len(L)
    prev = 0.0
    for k in range(length):
        idx = s0 + k
        if idx < 0 or idx >= n:
            continue
        t = k / SR
        w = rng.uniform(-1.0, 1.0)
        bp = (w - prev) * 0.7
        prev = w
        body = math.sin(math.tau * (215.0 + 160.0 * math.exp(-t * 60.0)) * t) * math.exp(-t * 36.0)
        crack = bp * math.exp(-t * 28.0) * 0.85
        val = (body * 0.65 + crack) * gain
        L[idx] += val * 0.96
        R[idx] += val * 1.04


def add_filtered_bass(L: list[float], R: list[float], start_sec: float, dur: float, midi: float, gain: float = 0.36) -> None:
    s0 = int(start_sec * SR)
    length = int(dur * SR)
    n = len(L)
    hz = midi_to_hz(midi)
    lp = 0.0
    for k in range(length):
        idx = s0 + k
        if idx < 0 or idx >= n:
            continue
        t = k / SR
        # Rich warm saw+sub blend low-passed to leave vocal midrange crystal clear
        frac = (t * hz) % 1.0
        saw = 2.0 * frac - 1.0
        sub = math.sin(math.tau * hz * t)
        raw = 0.58 * sub + 0.42 * saw
        cutoff = 0.045 + 0.14 * math.exp(-t * 9.0)
        lp += cutoff * (raw - lp)
        env = min(1.0, t * 110.0) * math.exp(-t * 1.9) * min(1.0, max(0.0, (dur - t) * 45.0))
        val = math.tanh(lp * 1.4) * env * gain
        L[idx] += val
        R[idx] += val


def add_dark_pluck(L: list[float], R: list[float], start_sec: float, dur: float, midi: float, gain: float = 0.14, pan: float = 0.0) -> None:
    s0 = int(start_sec * SR)
    length = int(dur * SR)
    n = len(L)
    hz = midi_to_hz(midi)
    lg = gain * (0.5 - 0.38 * pan) * 2.0
    rg = gain * (0.5 + 0.38 * pan) * 2.0
    for k in range(length):
        idx = s0 + k
        if idx < 0 or idx >= n:
            continue
        t = k / SR
        # Muted FM electric-keys pluck (tucked gently in stereo sides)
        mod = math.sin(math.tau * hz * 2.0 * t) * math.exp(-t * 12.0) * 1.3
        tone = math.sin(math.tau * hz * t + mod) + 0.25 * math.sin(math.tau * hz * 0.5 * t)
        env = min(1.0, t * 240.0) * math.exp(-t * 5.2)
        val = tone * env
        L[idx] += val * lg
        R[idx] += val * rg


def add_pad_swell(L: list[float], R: list[float], start_sec: float, dur: float, notes: list[float], gain: float = 0.09) -> None:
    s0 = int(start_sec * SR)
    length = int(dur * SR)
    n = len(L)
    freqs_l = [midi_to_hz(m - 0.04) for m in notes]
    freqs_r = [midi_to_hz(m + 0.04) for m in notes]
    inv = 1.0 / max(1, len(notes))
    for k in range(length):
        idx = s0 + k
        if idx < 0 or idx >= n:
            continue
        t = k / SR
        env = math.sin(math.pi * min(1.0, t / dur)) ** 0.7
        sl = sum(math.sin(math.tau * f * t) for f in freqs_l) * inv
        sr = sum(math.sin(math.tau * f * t) for f in freqs_r) * inv
        L[idx] += sl * env * gain
        R[idx] += sr * env * gain


def build_noir_pulse(path: pathlib.Path, duration_sec: float = 42.0) -> None:
    """124 BPM modern dark-investigative tech beat (D minor)."""
    n = int(duration_sec * SR)
    L = [0.0] * n
    R = [0.0] * n
    rng = random.Random(20261219)
    bpm = 124.0
    beat = 60.0 / bpm
    step = beat / 4.0
    total_steps = int(duration_sec / step)

    # 4-bar minor progression: Dm -> Bb -> F -> C/A
    bass_prog = [38, 38, 38, 38, 34, 34, 34, 34, 41, 41, 41, 41, 36, 36, 33, 33]
    arp_prog = [
        [62, 65, 69, 72],
        [58, 62, 65, 69],
        [60, 65, 69, 72],
        [60, 64, 67, 69],
    ]

    for s in range(total_steps):
        t = s * step
        bar = (s // 16) % 4
        in_bar = s % 16
        # Driving modern syncopated kick pattern
        if in_bar in (0, 6, 8, 14):
            add_kick(L, R, t, gain=0.80 if in_bar in (0, 8) else 0.56)
        # Tight rim/snare on 2 & 4
        if in_bar in (4, 12):
            add_rim_snare(L, R, t, rng, gain=0.36)
        # Crisp 16th hi-hats with velocity groove
        if in_bar % 2 == 0 or in_bar in (7, 15):
            hat_gain = 0.14 if in_bar % 4 == 2 else (0.10 if in_bar % 2 == 0 else 0.07)
            pan = 0.25 if (in_bar % 4 < 2) else -0.22
            add_hat(L, R, t, rng, gain=hat_gain, dur=0.05 if in_bar % 4 != 2 else 0.085, pan=pan)
        # Warm pulsing bassline on eighth/syncopated anchors
        if in_bar in (0, 3, 6, 8, 11, 14):
            midi = bass_prog[bar * 4 + (in_bar // 4)]
            add_filtered_bass(L, R, t, step * 2.6, midi, gain=0.40)
        # Subtle stereo muted synth pulse (never fights vocal clarity)
        if in_bar in (0, 4, 8, 10, 14):
            chord = arp_prog[bar]
            note = chord[(in_bar // 2) % len(chord)]
            pan = -0.55 if (s % 2 == 0) else 0.55
            add_dark_pluck(L, R, t, step * 3.0, note, gain=0.10, pan=pan)
        # Deep moody pad on bar downbeat
        if in_bar == 0:
            add_pad_swell(L, R, t, step * 15.8, [n_m - 12 for n_m in arp_prog[bar][:3]], gain=0.085)

    write_stereo_wav(path, L, R, peak=0.82)


def build_noir_tense(path: pathlib.Path, duration_sec: float = 42.0) -> None:
    """108 BPM investigative tension pulse (C minor / clockwork suspense)."""
    n = int(duration_sec * SR)
    L = [0.0] * n
    R = [0.0] * n
    rng = random.Random(20261220)
    bpm = 108.0
    beat = 60.0 / bpm
    step = beat / 4.0
    total_steps = int(duration_sec / step)

    bass_prog = [36, 36, 32, 32, 31, 31, 34, 31]
    pad_chords = [[48, 55, 63], [44, 51, 60], [43, 50, 58], [46, 53, 62]]

    for s in range(total_steps):
        t = s * step
        bar = (s // 16) % 4
        in_bar = s % 16
        # Heartbeat sub kick
        if in_bar in (0, 2, 8):
            add_kick(L, R, t, gain=0.84 if in_bar == 0 else 0.52, pitch_start=120.0, pitch_end=38.0, dur=0.34)
        # Clockwork investigative ticks on every 8th
        if in_bar % 2 == 0:
            add_hat(L, R, t, rng, gain=0.12 if in_bar % 4 == 0 else 0.06, dur=0.032, pan=0.32 if in_bar % 4 == 0 else -0.32)
        if in_bar == 12:
            add_rim_snare(L, R, t, rng, gain=0.30)
        if in_bar in (0, 6, 8, 12):
            midi = bass_prog[(bar * 2 + (in_bar // 8)) % len(bass_prog)]
            add_filtered_bass(L, R, t, step * 3.5, midi, gain=0.44)
        if in_bar in (2, 6, 10, 14):
            chord = pad_chords[bar]
            note = chord[(in_bar // 4) % len(chord)] + 12
            add_dark_pluck(L, R, t, step * 2.5, note, gain=0.09, pan=-0.6 if in_bar % 4 == 2 else 0.6)
        if in_bar == 0:
            add_pad_swell(L, R, t, step * 15.8, pad_chords[bar], gain=0.11)

    write_stereo_wav(path, L, R, peak=0.82)


def build_sfx_pack() -> None:
    rng = random.Random(9001)

    # 1. impact.wav — Deep cinematic trailer boom + crisp transient
    dur = 0.68
    n = int(dur * SR)
    L, R = [0.0] * n, [0.0] * n
    add_kick(L, R, 0.0, gain=0.95, pitch_start=175.0, pitch_end=32.0, dur=0.62)
    lp_l = lp_r = 0.0
    for i in range(n):
        t = i / SR
        nl = rng.uniform(-1.0, 1.0)
        nr = rng.uniform(-1.0, 1.0)
        cut = 0.25 * math.exp(-t * 6.0) + 0.02
        lp_l += cut * (nl - lp_l)
        lp_r += cut * (nr - lp_r)
        env = min(1.0, t * 500.0) * math.exp(-t * 5.8)
        L[i] += lp_l * env * 0.55
        R[i] += lp_r * env * 0.55
    write_stereo_wav(SFX_DIR / "impact.wav", L, R, peak=0.92)

    # 2. swoosh.wav — Modern stereo whoosh transition
    dur = 0.36
    n = int(dur * SR)
    L, R = [0.0] * n, [0.0] * n
    bp_l = bp_r = prev_l = prev_r = 0.0
    for i in range(n):
        t = i / SR
        u = t / dur
        env = (math.sin(math.pi * u) ** 1.4)
        alpha = 0.03 + 0.35 * (math.sin(math.pi * u) ** 1.8)
        wl, wr = rng.uniform(-1.0, 1.0), rng.uniform(-1.0, 1.0)
        bp_l += alpha * ((wl - prev_l * 0.7) - bp_l)
        bp_r += alpha * ((wr - prev_r * 0.7) - bp_r)
        prev_l, prev_r = wl, wr
        pan_l = 1.0 - 0.45 * u
        pan_r = 0.55 + 0.45 * u
        L[i] = bp_l * env * pan_l * 0.9
        R[i] = bp_r * env * pan_r * 0.9
    write_stereo_wav(SFX_DIR / "swoosh.wav", L, R, peak=0.84)

    # 3. alarm.wav — Crisp investigative double-ping warning (modern, not shrill)
    dur = 0.48
    n = int(dur * SR)
    L, R = [0.0] * n, [0.0] * n
    add_kick(L, R, 0.0, gain=0.55, pitch_start=110.0, pitch_end=45.0, dur=0.18)
    for start_t, f0 in ((0.0, 622.25), (0.15, 587.33)):
        s0 = int(start_t * SR)
        for k in range(int(0.24 * SR)):
            idx = s0 + k
            if idx >= n:
                break
            t = k / SR
            mod = math.sin(math.tau * f0 * 2.5 * t) * math.exp(-t * 25.0) * 1.4
            sig = math.sin(math.tau * f0 * t + mod) * min(1.0, t * 400.0) * math.exp(-t * 14.0)
            L[idx] += sig * 0.60
            R[idx] += sig * 0.65
    write_stereo_wav(SFX_DIR / "alarm.wav", L, R, peak=0.86)

    # 4. ding.wav — Bright positive truth/money-saved shimmer chime
    dur = 0.62
    n = int(dur * SR)
    L, R = [0.0] * n, [0.0] * n
    for start_t, hz, pan in ((0.0, 880.0, -0.25), (0.06, 1318.5, 0.25), (0.12, 1760.0, 0.0)):
        s0 = int(start_t * SR)
        for k in range(int(0.46 * SR)):
            idx = s0 + k
            if idx >= n:
                break
            t = k / SR
            sig = (math.sin(math.tau * hz * t) + 0.28 * math.sin(math.tau * hz * 2.0 * t)) * min(1.0, t * 500.0) * math.exp(-t * 7.2)
            L[idx] += sig * (0.5 - 0.35 * pan)
            R[idx] += sig * (0.5 + 0.35 * pan)
    write_stereo_wav(SFX_DIR / "ding.wav", L, R, peak=0.84)

    # 5. pop.wav — Tactile UI pop for card/bullet entrance
    dur = 0.16
    n = int(dur * SR)
    L, R = [0.0] * n, [0.0] * n
    phase = 0.0
    for i in range(n):
        t = i / SR
        hz = 210.0 + 680.0 * (1.0 - math.exp(-t * 36.0))
        phase += math.tau * hz / SR
        env = min(1.0, t * 650.0) * math.exp(-t * 26.0)
        val = math.sin(phase) * env * 0.9
        L[i] = val
        R[i] = val
    write_stereo_wav(SFX_DIR / "pop.wav", L, R, peak=0.85)

    # 6. tick.wav — Sharp digital counter tick
    dur = 0.07
    n = int(dur * SR)
    L, R = [0.0] * n, [0.0] * n
    for i in range(n):
        t = i / SR
        val = (math.sin(math.tau * 2400.0 * t) * 0.6 + rng.uniform(-0.4, 0.4)) * math.exp(-t * 95.0)
        L[i] = val
        R[i] = val
    write_stereo_wav(SFX_DIR / "tick.wav", L, R, peak=0.78)


def ensure_audio_assets(force: bool = False) -> None:
    BGM_DIR.mkdir(parents=True, exist_ok=True)
    SFX_DIR.mkdir(parents=True, exist_ok=True)
    if force or not (BGM_DIR / "noir_pulse.wav").is_file():
        build_noir_pulse(BGM_DIR / "noir_pulse.wav")
    if force or not (BGM_DIR / "noir_tense.wav").is_file():
        build_noir_tense(BGM_DIR / "noir_tense.wav")
    required_sfx = ("impact.wav", "swoosh.wav", "alarm.wav", "ding.wav", "pop.wav", "tick.wav")
    if force or any(not (SFX_DIR / name).is_file() for name in required_sfx):
        build_sfx_pack()


if __name__ == "__main__":
    ensure_audio_assets(force=True)
    print("Generated studio audio assets in:", AUDIO_DIR)
    for p in sorted(AUDIO_DIR.rglob("*.wav")):
        print(f"  {p.relative_to(ROOT)} ({p.stat().st_size / 1024:.0f} KB)")
