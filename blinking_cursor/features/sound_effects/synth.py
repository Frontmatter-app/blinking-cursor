"""Procedural physical book foley WAV synthesizer (zero external dependencies)."""

from __future__ import annotations

import math
import random
import struct
import wave
from pathlib import Path

SAMPLE_RATE = 22050


def _write_wav(path: Path, samples: list[float]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Normalize softly to prevent clipping
    peak = max((abs(s) for s in samples), default=1.0)
    scale = (0.82 / peak) if peak > 0.82 else 1.0
    pcm = bytearray()
    for s in samples:
        v = max(-1.0, min(1.0, s * scale))
        pcm.extend(struct.pack("<h", int(v * 32767.0)))

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(bytes(pcm))
    return path


def _one_pole_lp(samples: list[float], cutoff_hz: float) -> list[float]:
    rc = 1.0 / (2.0 * math.pi * max(20.0, cutoff_hz))
    dt = 1.0 / SAMPLE_RATE
    alpha = dt / (rc + dt)
    out: list[float] = []
    y = 0.0
    for x in samples:
        y += alpha * (x - y)
        out.append(y)
    return out


def _one_pole_hp(samples: list[float], cutoff_hz: float) -> list[float]:
    rc = 1.0 / (2.0 * math.pi * max(20.0, cutoff_hz))
    dt = 1.0 / SAMPLE_RATE
    alpha = rc / (rc + dt)
    out: list[float] = []
    y = 0.0
    prev_x = 0.0
    for x in samples:
        y = alpha * (y + x - prev_x)
        prev_x = x
        out.append(y)
    return out


def synth_book_drag() -> list[float]:
    """Soft cloth-on-wood friction slide when lifting/dragging a book off the shelf."""
    rng = random.Random(101)
    n = int(SAMPLE_RATE * 0.13)
    noise = [rng.uniform(-1.0, 1.0) for _ in range(n)]
    shaped = _one_pole_hp(_one_pole_lp(noise, 1400.0), 260.0)
    out: list[float] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        u = i / max(1, n - 1)
        env = math.sin(math.pi * u) ** 1.3 * 0.55
        wood = math.sin(2.0 * math.pi * 165.0 * t) * math.exp(-t * 28.0) * 0.18
        out.append((shaped[i] * 0.9 + wood) * env)
    return out


def synth_book_hit() -> list[float]:
    """Crisp, hollow cloth-bound hardcover tap when brushing/hitting neighboring books."""
    rng = random.Random(202)
    n = int(SAMPLE_RATE * 0.075)
    noise = [rng.uniform(-1.0, 1.0) for _ in range(n)]
    rustle = _one_pole_hp(_one_pole_lp(noise, 2400.0), 500.0)
    out: list[float] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        attack = min(1.0, i / 40.0)
        body = (
            math.sin(2.0 * math.pi * 225.0 * t) * math.exp(-t * 58.0) * 0.52
            + math.sin(2.0 * math.pi * 380.0 * t) * math.exp(-t * 82.0) * 0.24
        )
        tap = rustle[i] * math.exp(-t * 75.0) * 0.35
        out.append((body + tap) * attack)
    return out


def synth_book_drop() -> list[float]:
    """Warm, solid wooden-plank thud when dropping or setting a book back on the shelf."""
    rng = random.Random(303)
    n = int(SAMPLE_RATE * 0.16)
    noise = [rng.uniform(-1.0, 1.0) for _ in range(n)]
    knock = _one_pole_lp(noise, 950.0)
    out: list[float] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        attack = min(1.0, i / 28.0)
        thud = (
            math.sin(2.0 * math.pi * 112.0 * t) * math.exp(-t * 26.0) * 0.65
            + math.sin(2.0 * math.pi * 238.0 * t) * math.exp(-t * 46.0) * 0.30
            + math.sin(2.0 * math.pi * 410.0 * t) * math.exp(-t * 80.0) * 0.12
        )
        impact = knock[i] * math.exp(-t * 55.0) * 0.38
        out.append((thud + impact) * attack)
    return out


def synth_book_open() -> list[float]:
    """Soft hardcover spine creak and airy paper-fan swell as a book swings open."""
    rng = random.Random(404)
    n = int(SAMPLE_RATE * 0.28)
    noise = [rng.uniform(-1.0, 1.0) for _ in range(n)]
    air = _one_pole_hp(_one_pole_lp(noise, 3400.0), 650.0)
    out: list[float] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        u = i / max(1, n - 1)
        swell = (math.sin(math.pi * u) ** 1.1) * 0.62
        creak = math.sin(2.0 * math.pi * (140.0 + 45.0 * u) * t) * math.exp(-t * 14.0) * 0.16
        settle = math.sin(2.0 * math.pi * 190.0 * t) * math.exp(-((u - 0.78) ** 2) * 80.0) * 0.14
        out.append(air[i] * swell + creak + settle)
    return out


def synth_page_flip() -> list[float]:
    """Crisp, papery page turn with airy flutter and gentle midpoint snap."""
    rng = random.Random(505)
    n = int(SAMPLE_RATE * 0.18)
    noise = [rng.uniform(-1.0, 1.0) for _ in range(n)]
    paper = _one_pole_hp(_one_pole_lp(noise, 5200.0), 900.0)
    warm = _one_pole_lp(noise, 1100.0)
    out: list[float] = []
    for i in range(n):
        u = i / max(1, n - 1)
        # Rising flutter -> crisp midpoint fold -> soft landing
        flutter = (math.sin(math.pi * u) ** 1.25) * 0.68
        snap = math.exp(-((u - 0.52) ** 2) * 65.0) * 0.42
        land = math.exp(-((u - 0.86) ** 2) * 110.0) * 0.22
        out.append(paper[i] * (flutter + snap) + warm[i] * land)
    return out


def synth_keystroke() -> list[float]:
    """Subtle, warm mechanical key / nib tap for optional typing foley."""
    rng = random.Random(606)
    n = int(SAMPLE_RATE * 0.035)
    noise = [rng.uniform(-1.0, 1.0) for _ in range(n)]
    click = _one_pole_hp(_one_pole_lp(noise, 3600.0), 900.0)
    out: list[float] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        attack = min(1.0, i / 14.0)
        body = math.sin(2.0 * math.pi * 310.0 * t) * math.exp(-t * 145.0) * 0.38
        out.append((click[i] * math.exp(-t * 130.0) * 0.55 + body) * attack)
    return out


def synth_sprint_chime() -> list[float]:
    """Gentle warm desk-bell harmonic chime when a writing sprint finishes."""
    n = int(SAMPLE_RATE * 0.75)
    out: list[float] = []
    for i in range(n):
        t = i / SAMPLE_RATE
        attack = min(1.0, i / 90.0)
        tone = (
            math.sin(2.0 * math.pi * 528.0 * t) * math.exp(-t * 3.6) * 0.45
            + math.sin(2.0 * math.pi * 1056.0 * t) * math.exp(-t * 5.8) * 0.18
            + math.sin(2.0 * math.pi * 1584.0 * t) * math.exp(-t * 8.2) * 0.08
        )
        out.append(tone * attack)
    return out


def _crossfade_loop(samples: list[float], fade_samples: int = 2205) -> list[float]:
    n = len(samples)
    f = min(fade_samples, n // 4)
    if f <= 0:
        return samples
    out = list(samples)
    for i in range(f):
        w = i / float(f)
        out[i] = out[i] * w + out[n - f + i] * (1.0 - w)
    return out[: n - f]


def synth_ambient_rain() -> list[float]:
    """Seamless gentle rainfall loop for focused writing sessions."""
    rng = random.Random(707)
    n = int(SAMPLE_RATE * 3.2)
    noise = [rng.uniform(-1.0, 1.0) for _ in range(n)]
    bed = _one_pole_hp(_one_pole_lp(noise, 1800.0), 220.0)
    out = [s * 0.28 for s in bed]
    return _crossfade_loop(out)


def synth_ambient_fireplace() -> list[float]:
    """Seamless warm low fireplace rumble with soft distant crackles."""
    rng = random.Random(808)
    n = int(SAMPLE_RATE * 3.2)
    noise = [rng.uniform(-1.0, 1.0) for _ in range(n)]
    rumble = _one_pole_lp(noise, 240.0)
    out = [r * 0.42 for r in rumble]
    for _ in range(18):
        pos = rng.randint(100, n - 300)
        for k in range(180):
            t = k / SAMPLE_RATE
            out[pos + k] += rng.uniform(-1.0, 1.0) * math.exp(-t * 140.0) * 0.22
    return _crossfade_loop(out)


def synth_ambient_library() -> list[float]:
    """Seamless ultra-soft warm room tone for quiet library ambiance."""
    rng = random.Random(909)
    n = int(SAMPLE_RATE * 3.2)
    noise = [rng.uniform(-1.0, 1.0) for _ in range(n)]
    room = _one_pole_lp(_one_pole_lp(noise, 420.0), 320.0)
    out = [s * 0.24 for s in room]
    return _crossfade_loop(out)


SOUND_GENERATORS = {
    "book_drag": synth_book_drag,
    "book_hit": synth_book_hit,
    "book_drop": synth_book_drop,
    "book_open": synth_book_open,
    "page_flip": synth_page_flip,
}

EXTRA_SOUND_GENERATORS = {
    "keystroke": synth_keystroke,
    "sprint_chime": synth_sprint_chime,
    "ambient_rain": synth_ambient_rain,
    "ambient_fireplace": synth_ambient_fireplace,
    "ambient_library": synth_ambient_library,
}


def ensure_extra_sound_file(cache_dir: Path, name: str) -> Path | None:
    """Lazily generate and cache an optional keystroke/chime/ambient WAV on demand."""
    fn = EXTRA_SOUND_GENERATORS.get(name)
    if fn is None:
        return None
    cache_dir.mkdir(parents=True, exist_ok=True)
    wav_path = cache_dir / f"{name}.wav"
    if not wav_path.is_file() or wav_path.stat().st_size == 0:
        _write_wav(wav_path, fn())
    return wav_path


def ensure_sound_files(cache_dir: Path) -> dict[str, Path]:
    """Generate and cache all physical book foley WAV files if not already present."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for name, fn in SOUND_GENERATORS.items():
        wav_path = cache_dir / f"{name}.wav"
        if not wav_path.is_file() or wav_path.stat().st_size == 0:
            _write_wav(wav_path, fn())
        paths[name] = wav_path
    return paths
