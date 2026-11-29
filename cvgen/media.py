"""ffmpeg/ffprobe helpers and clip analysis (no AI, runs fully offline)."""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

ANALYSIS_FPS = 4          # frames per second sampled for motion analysis
ANALYSIS_WIDTH = 64       # tiny grayscale frames are enough to measure motion


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    res = subprocess.run(cmd, capture_output=True, **kw)
    if res.returncode != 0:
        err = res.stderr.decode("utf-8", "replace")[-2000:]
        raise RuntimeError(f"command failed: {' '.join(cmd[:6])} ...\n{err}")
    return res


@dataclass
class Clip:
    path: Path
    duration: float
    width: int            # display width (rotation applied)
    height: int           # display height (rotation applied)
    has_audio: bool
    motion: list[float] = field(default_factory=list)   # one value per analysed frame
    keyframe: Path | None = None
    start: float = 0.0    # chosen segment start (s)
    end: float = 0.0      # chosen segment end (s)

    @property
    def name(self) -> str:
        return self.path.stem


def probe(path: Path) -> Clip:
    out = run([
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ]).stdout
    info = json.loads(out)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    w, h = int(v["width"]), int(v["height"])
    rotation = 0
    for sd in v.get("side_data_list", []):
        if "rotation" in sd:
            rotation = int(sd["rotation"])
    if abs(rotation) % 180 == 90:      # phone footage: stored landscape, shown portrait
        w, h = h, w
    has_audio = any(s["codec_type"] == "audio" for s in info["streams"])
    return Clip(path=path, duration=float(info["format"]["duration"]),
                width=w, height=h, has_audio=has_audio)


def analyse_motion(clip: Clip) -> None:
    """Fill clip.motion with mean absolute frame difference per sampled frame."""
    h = int(round(clip.height * ANALYSIS_WIDTH / clip.width / 2)) * 2
    raw = run([
        "ffmpeg", "-v", "error", "-i", str(clip.path),
        "-vf", f"fps={ANALYSIS_FPS},scale={ANALYSIS_WIDTH}:{h},format=gray",
        "-f", "rawvideo", "-",
    ]).stdout
    frames = np.frombuffer(raw, dtype=np.uint8)
    n = frames.size // (ANALYSIS_WIDTH * h)
    frames = frames[: n * ANALYSIS_WIDTH * h].reshape(n, h, ANALYSIS_WIDTH).astype(np.float32)
    if n < 2:
        clip.motion = [0.0] * max(n, 1)
        return
    diff = np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))
    clip.motion = [float(diff[0])] + [float(x) for x in diff]


def pick_window(clip: Clip, length: float, prefer: str = "action") -> None:
    """Choose the [start, end) window of `length` seconds.

    prefer="action": the most active stretch (hands placing pieces).
    prefer="end":    the last stretch (finished product reveal).
    """
    length = min(length, clip.duration)
    if prefer == "end" or not clip.motion:
        clip.start, clip.end = max(0.0, clip.duration - length), clip.duration
        return
    win = max(1, int(length * ANALYSIS_FPS))
    m = np.array(clip.motion)
    if len(m) <= win:
        clip.start, clip.end = 0.0, clip.duration
        return
    scores = np.convolve(m, np.ones(win), mode="valid")
    best = int(scores.argmax())
    clip.start = best / ANALYSIS_FPS
    clip.end = min(clip.duration, clip.start + length)


def extract_keyframe(clip: Clip, out_dir: Path) -> Path:
    """Save one JPEG from the middle of the chosen window (used for AI captions)."""
    out = out_dir / f"{clip.name}_key.jpg"
    t = (clip.start + clip.end) / 2 if clip.end > clip.start else clip.duration / 2
    run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(clip.path),
         "-frames:v", "1", "-vf", "scale=540:-2", "-q:v", "4", str(out)])
    clip.keyframe = out
    return out
