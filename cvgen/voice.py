"""Narration (text-to-speech) backends.

provider (product.yaml `narration.provider`):
  auto        ELEVENLABS_API_KEY 있으면 elevenlabs → macOS면 say → espeak-ng → 없음
  elevenlabs  ElevenLabs API (유료, 자연스러운 한국어). voice = ElevenLabs voice_id 필수
  say         macOS 내장 음성 (무료). voice 기본값 "Yuna" (한국어)
  espeak      espeak-ng (무료, 기계음 — 동작 확인용)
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
    if shutil.which("espeak-ng"):
        return "espeak"
    return "none"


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
        cmd = ["say", "-v", cfg.voice or "Yuna", "-o", str(tmp.with_suffix(".aiff"))]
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
