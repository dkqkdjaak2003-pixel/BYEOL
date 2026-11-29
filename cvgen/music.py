"""Background music: generate an original royalty-free loop, or pick from a library.

The generator is plain numpy synthesis (no samples, no external service), so the
result is original audio made on the spot — there is no third-party recording in it.
Moods set key, tempo and instrument mix.
"""
from __future__ import annotations

import random
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SR = 44100
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}

# mood -> (root MIDI note, bpm, progression as scale degrees, arp density, drums)
MOODS = {
    "bright":   (60, 112, [0, 4, 5, 3], 2, True),    # C major  I–V–vi–IV
    "playful":  (67, 124, [0, 3, 4, 0], 4, True),    # G major  I–IV–V–I, busy bells
    "calm":     (65, 84,  [0, 5, 3, 4], 1, False),   # F major  I–vi–IV–V, soft
    "dreamy":   (62, 96,  [5, 3, 0, 4], 2, False),   # D major  vi–IV–I–V
}
MAJOR = [0, 2, 4, 5, 7, 9, 11]


@dataclass
class BgmConfig:
    source: str = "auto"      # auto | generate | library | file | none
    file: str = ""
    library: str = ""         # folder; files may sit in mood-named subfolders
    mood: str = "bright"
    volume: float = 0.22      # music level before ducking
    duck_db: float = 12.0     # how far music drops while narration is speaking
    loudness: float = -14.0   # final integrated loudness target (LUFS)
    seed: int | None = None

    @classmethod
    def from_product(cls, product: dict, base: Path) -> "BgmConfig":
        raw = product.get("bgm")
        if raw is None:
            return cls()
        if raw is False:
            return cls(source="none")
        if isinstance(raw, str):                       # old style: bgm: music.mp3
            return cls(source="file", file=str(base / raw))
        cfg = cls(**{k: v for k, v in dict(raw).items() if k in cls.__dataclass_fields__})
        for attr in ("file", "library"):
            val = getattr(cfg, attr)
            if val and not Path(val).is_absolute():
                setattr(cfg, attr, str(base / val))
        return cfg


def _midi_hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69) / 12)


def _env(n: int, attack: float, decay: float) -> np.ndarray:
    t = np.arange(n) / SR
    a = np.clip(t / max(attack, 1e-4), 0, 1)
    return a * np.exp(-t / max(decay, 1e-4))


def _tone(freq: float, n: int, harmonics=(1.0, 0.3, 0.12)) -> np.ndarray:
    t = np.arange(n) / SR
    return sum(a * np.sin(2 * np.pi * freq * (k + 1) * t) for k, a in enumerate(harmonics))


def _place(buf: np.ndarray, sig: np.ndarray, start: int) -> None:
    end = min(len(buf), start + len(sig))
    if start < end:
        buf[start:end] += sig[: end - start]


def _reverb(x: np.ndarray, seconds: float = 1.4, mix: float = 0.22, rng=None) -> np.ndarray:
    rng = rng or np.random.default_rng(0)
    n = int(seconds * SR)
    ir = rng.standard_normal(n) * np.exp(-np.arange(n) / (SR * seconds / 5))
    ir /= np.abs(ir).sum() / 4
    size = 1 << int(np.ceil(np.log2(len(x) + n)))
    wet = np.fft.irfft(np.fft.rfft(x, size) * np.fft.rfft(ir, size), size)[: len(x)]
    return (1 - mix) * x + mix * wet


def generate(out: Path, seconds: float, mood: str = "bright", seed: int | None = None) -> Path:
    if mood not in MOODS:
        raise ValueError(f"bgm.mood must be one of {sorted(MOODS)}, got {mood!r}")
    root, bpm, prog, density, drums = MOODS[mood]
    rnd = random.Random(seed)
    rng = np.random.default_rng(seed)
    beat = 60.0 / bpm
    n = int((seconds + 2.0) * SR)
    pad, bass, bell, drum = (np.zeros(n) for _ in range(4))
    bell_r = np.zeros(n)

    bar = 4 * beat
    t, i = 0.0, 0
    while t < seconds + 2.0:
        deg = prog[i % len(prog)]
        chord = [root + MAJOR[(deg + k) % 7] + 12 * ((deg + k) // 7) for k in (0, 2, 4)]
        s, ln = int(t * SR), int(bar * SR)
        # soft pad: whole bar, slow attack
        p = sum(_tone(_midi_hz(m - 12), ln, (1.0, 0.18, 0.05)) for m in chord)
        _place(pad, p * _env(ln, 0.35, bar * 1.4) * 0.10, s)
        # bass: beats 1 and 3
        for b in (0, 2):
            ln_b = int(beat * 1.6 * SR)
            _place(bass, _tone(_midi_hz(chord[0] - 24), ln_b, (1.0, 0.4)) *
                   _env(ln_b, 0.005, 0.45) * 0.22, s + int(b * beat * SR))
        # bells / arpeggio
        steps = 4 * density
        for k in range(steps):
            if density <= 2 and rnd.random() < 0.2:
                continue
            m = chord[(k + rnd.choice((0, 0, 1))) % 3] + 12
            ln_n = int(beat * 1.2 * SR)
            note = _tone(_midi_hz(m), ln_n, (1.0, 0.45, 0.2, 0.08)) * _env(ln_n, 0.003, 0.28)
            pos = s + int(k * bar / steps * SR)
            g = 0.13 if density < 4 else 0.10
            _place(bell if k % 2 == 0 else bell_r, note * g, pos)
        # light drums
        if drums:
            for b in range(4):
                pos = s + int(b * beat * SR)
                if b in (0, 2):   # kick: pitch sweep
                    ln_k = int(0.25 * SR)
                    tt = np.arange(ln_k) / SR
                    f = 50 + 70 * np.exp(-tt * 30)
                    _place(drum, np.sin(2 * np.pi * np.cumsum(f) / SR) *
                           np.exp(-tt * 14) * 0.45, pos)
                else:             # soft clap
                    ln_c = int(0.12 * SR)
                    _place(drum, rng.standard_normal(ln_c) * np.exp(-np.arange(ln_c) / SR * 40)
                           * 0.06, pos)
                ln_h = int(0.05 * SR)   # off-beat hat
                hat = np.diff(rng.standard_normal(ln_h + 1)) * np.exp(-np.arange(ln_h) / SR * 90)
                _place(drum, hat * 0.035, pos + int(beat / 2 * SR))
        t += bar
        i += 1

    left = _reverb(pad + bell * 0.9 + bell_r * 0.5, rng=rng) + bass + drum
    right = _reverb(pad + bell * 0.5 + bell_r * 0.9, rng=rng) + bass + drum
    st = np.stack([left, right], axis=1)[: int(seconds * SR)]
    fade = int(min(1.5, seconds / 4) * SR)
    st[-fade:] *= np.linspace(1, 0, fade)[:, None]
    st /= max(1e-6, np.abs(st).max()) / 0.8
    pcm = (st * 32767).astype("<i2")
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return out


def pick_from_library(folder: Path, mood: str, seed: int | None = None) -> Path | None:
    """Prefer files in <folder>/<mood>/, else any audio file in the folder tree."""
    if not folder.is_dir():
        return None
    mood_dir = folder / mood
    pool = [p for p in (mood_dir.rglob("*") if mood_dir.is_dir() else folder.rglob("*"))
            if p.suffix.lower() in AUDIO_EXT]
    return random.Random(seed).choice(sorted(pool)) if pool else None


def resolve(cfg: BgmConfig, seconds: float, work: Path) -> tuple[Path | None, str]:
    """Return (music file, description) according to cfg.source."""
    src = cfg.source
    if src == "none":
        return None, "없음"
    if src in ("file", "auto") and cfg.file:
        p = Path(cfg.file)
        if p.exists():
            return p, f"파일 {p.name}"
        if src == "file":
            raise FileNotFoundError(f"bgm.file 없음: {p}")
    if src in ("library", "auto") and cfg.library:
        p = pick_from_library(Path(cfg.library), cfg.mood, cfg.seed)
        if p:
            return p, f"라이브러리에서 선택 {p.name}"
        if src == "library":
            raise FileNotFoundError(f"bgm.library 에 음원이 없습니다: {cfg.library}")
    out = generate(work / f"bgm_{cfg.mood}.wav", seconds, cfg.mood, cfg.seed)
    return out, f"자동 생성 ({cfg.mood})"


def prepare(src: Path, out: Path, seconds: float, *, volume: float, duck_db: float,
            spans: list[tuple[float, float]], ramp: float = 0.25,
            fade_in: float = 0.6, fade_out: float = 1.5) -> Path:
    """Loop/trim music to `seconds`, apply volume, fades and a ducking envelope that
    drops `duck_db` during each (start, end) narration span. Deterministic: the spans
    come from the narration timeline, not from level detection."""
    from .media import run
    raw = run(["ffmpeg", "-v", "error", "-stream_loop", "-1", "-i", str(src),
               "-t", f"{seconds:.3f}", "-f", "s16le", "-ac", "2", "-ar", str(SR), "-"]).stdout
    x = np.frombuffer(raw, dtype="<i2").reshape(-1, 2).astype(np.float32) / 32768
    n = len(x)
    t = np.arange(n) / SR
    env = np.ones(n, dtype=np.float32)
    low = 10 ** (-duck_db / 20)
    for a, b in spans:          # smooth ramps down/up around each span
        a0, b1 = a - ramp, b + ramp
        g = np.ones(n, dtype=np.float32)
        g = np.where((t >= a) & (t <= b), low, g)
        down = (t > a0) & (t < a)
        g[down] = 1 - (1 - low) * (t[down] - a0) / ramp
        up = (t > b) & (t < b1)
        g[up] = low + (1 - low) * (t[up] - b) / ramp
        env = np.minimum(env, g)
    fi, fo = int(fade_in * SR), int(min(fade_out, seconds / 4) * SR)
    env[:fi] *= np.linspace(0, 1, fi)
    if fo:
        env[-fo:] *= np.linspace(1, 0, fo)
    y = np.clip(x * env[:, None] * volume, -1, 1)
    with wave.open(str(out), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((y * 32767).astype("<i2").tobytes())
    return out
