"""Narration (text-to-speech) backends.

provider (product.yaml `narration.provider`):
  auto        ELEVENLABS_API_KEY+voice 있으면 elevenlabs → macOS면 say → 없음
              (espeak 기계음은 auto에서 고르지 않음)
  elevenlabs  ElevenLabs API (유료, 자연스러운 한국어). voice = ElevenLabs voice_id 필수
  say         macOS 내장 음성 (무료). voice 비우면 설치된 한국어 음성 중
              Premium > Enhanced > 기본 순으로 가장 좋은 것을 자동 선택
  espeak      espeak-ng (무료, 기계음 — 동작 확인용으로만 명시해서 사용)
  none        내레이션 끔

Notes from the providers' own sources (checked 2026-11-29):
- ElevenLabs: model `eleven_multilingual_v2` lists Korean (ko) on
  https://elevenlabs.io/docs/overview/models ; SDK call
  `ElevenLabs().text_to_speech.convert(voice_id, text=, model_id=, output_format=)`.
- OpenAI TTS is not offered: OpenAI's deprecations page lists tts-1, tts-1-hd and
  gpt-4o-mini-tts for shutdown on 2027-01-06.
"""
from __future__ import annotations

import os
import re
import platform
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .media import run


@dataclass
class VoiceConfig:
    provider: str = "auto"
    voice: str = ""                     # say: voice name / elevenlabs: voice_id
    model: str = "eleven_multilingual_v2"
    rate: float = 1.0                   # 1.0 = normal speed (say / espeak)
    duck: float = 0.25                  # original footage volume while narrating
    gain: float = 1.0                   # narration volume

    @classmethod
    def from_product(cls, product: dict) -> "VoiceConfig":
        raw = product.get("narration")
        if raw is False or raw is None:
            return cls(provider="none")
        raw = dict(raw) if isinstance(raw, dict) else {}
        return cls(**{k: v for k, v in raw.items() if k in cls.__dataclass_fields__})


def resolve_provider(cfg: VoiceConfig) -> str:
    p = cfg.provider
    if p != "auto":
        return p
    if os.environ.get("ELEVENLABS_API_KEY") and cfg.voice:
        return "elevenlabs"
    if platform.system() == "Darwin" and shutil.which("say"):
        return "say"
    return "none"


_SAY_LINE = re.compile(r"^(?P<name>.+?)\s{2,}(?P<locale>[a-z]{2,3}_[A-Z]{2})\s+#")


def parse_say_voices(listing: str, locale: str = "ko_KR") -> list[str]:
    """Voice names for `locale` from `say -v '?'` output, best quality first."""
    names = []
    for line in listing.splitlines():
        m = _SAY_LINE.match(line.rstrip())
        if m and m["locale"] == locale:
            names.append(m["name"].strip())

    def score(n: str) -> tuple[int, int, str]:
        low = n.lower()
        q = 2 if ("premium" in low or "프리미엄" in n) else \
            1 if ("enhanced" in low or "향상" in n) else 0
        return (-q, 0 if n.startswith("Yuna") else 1, n)
    return sorted(names, key=score)


def best_say_voice(locale: str = "ko_KR") -> str | None:
    try:
        out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True,
                             check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return None
    voices = parse_say_voices(out, locale)
    return voices[0] if voices else None


def say_voice_for(cfg: VoiceConfig) -> str:
    if cfg.voice:
        return cfg.voice
    v = best_say_voice()
    if not v:
        raise RuntimeError(
            "맥에 한국어 음성이 없습니다. 시스템 설정 → 손쉬운 사용 → 읽기 및 말하기 → "
            "'시스템 음성' 옆 ⓘ → 한국어 → Yuna(Premium 또는 Enhanced)를 내려받으세요.")
    return v


def _to_wav(src: Path, out: Path) -> Path:
    run(["ffmpeg", "-v", "error", "-y", "-i", str(src), "-ar", "44100", "-ac", "2", str(out)])
    return out


def synth(text: str, out: Path, cfg: VoiceConfig, provider: str) -> Path | None:
    """Write `out` (44.1 kHz stereo WAV). Returns None when narration is off/empty."""
    text = text.replace("[", "").replace("]", "").replace("\n", " ").strip()
    if not text or provider == "none":
        return None
    tmp = out.with_name(out.stem + "_raw.src")   # never the same path as `out`
    if provider == "say":
        cmd = ["say", "-v", say_voice_for(cfg), "-o", str(tmp.with_suffix(".aiff"))]
        if cfg.rate != 1.0:
            cmd += ["-r", str(int(180 * cfg.rate))]
        subprocess.run(cmd + [text], check=True)
        return _to_wav(tmp.with_suffix(".aiff"), out)
    if provider == "espeak":
        subprocess.run(["espeak-ng", "-v", "ko", "-s", str(int(165 * cfg.rate)),
                        "-w", str(tmp.with_suffix(".wav")), text], check=True)
        return _to_wav(tmp.with_suffix(".wav"), out)
    if provider == "elevenlabs":
        if not cfg.voice:
            raise RuntimeError("ElevenLabs는 narration.voice 에 voice_id 가 필요합니다.")
        from elevenlabs.client import ElevenLabs   # official SDK; reads ELEVENLABS_API_KEY
        client = ElevenLabs(api_key=os.environ.get("ELEVENLABS_API_KEY"))
        audio = client.text_to_speech.convert(
            cfg.voice, text=text, model_id=cfg.model, output_format="mp3_44100_128")
        mp3 = tmp.with_suffix(".mp3")
        with open(mp3, "wb") as f:
            for chunk in audio:
                f.write(chunk)
        return _to_wav(mp3, out)
    raise ValueError(f"unknown narration provider: {provider}")


def duration(path: Path) -> float:
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "csv=p=0", str(path)]).stdout
    return float(out.strip() or 0)
