"""Rendering: every segment becomes a 1080x1920 30fps H.264/AAC file, then all
segments are joined losslessly with the concat demuxer."""
from __future__ import annotations

from pathlib import Path

from .design import H, W, Theme, frame_box_for
from .media import run

FPS = 30
VCODEC = ["-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
          "-r", str(FPS)]
ACODEC = ["-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2"]
FADE_IN = 0.12        # quick fade at each cut
OVERLAY_POP = 0.22    # caption/badge fade-in (full layout)


def render_still(out: Path, image: Path, seconds: float, overlay: Path | None = None) -> Path:
    """Still image -> video with a slow push-in (Ken Burns) and silent audio."""
    frames = max(1, int(round(seconds * FPS)))
    vf = (f"scale={W*2}:{H*2}:force_original_aspect_ratio=increase,crop={W*2}:{H*2},"
          f"zoompan=z='min(zoom+0.0006,1.05)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
          f":d={frames}:s={W}x{H}:fps={FPS},fade=in:st=0:d={FADE_IN}")
    cmd = ["ffmpeg", "-v", "error", "-y", "-loop", "1", "-framerate", str(FPS),
           "-t", f"{seconds:.3f}", "-i", str(image)]
    if overlay:
        cmd += ["-loop", "1", "-t", f"{seconds:.3f}", "-i", str(overlay)]
        fc = (f"[0:v]{vf}[base];[1:v]format=rgba,fade=in:st=0:d={OVERLAY_POP}:alpha=1[ov];"
              f"[base][ov]overlay=0:0,format=yuv420p[v]")
    else:
        fc = f"[0:v]{vf},format=yuv420p[v]"
    cmd += ["-f", "lavfi", "-t", f"{seconds:.3f}", "-i", "anullsrc=r=44100:cl=stereo",
            "-filter_complex", fc, "-map", "[v]", "-map", f"{2 if overlay else 1}:a",
            "-t", f"{seconds:.3f}", *VCODEC, *ACODEC, str(out)]
    run(cmd)
    return out


def _atempo(speed: float) -> str:
    parts, s = [], speed
    while s > 2.0:
        parts.append("atempo=2.0"); s /= 2.0
    while s < 0.5:
        parts.append("atempo=0.5"); s /= 0.5
    parts.append(f"atempo={s:.4f}")
    return ",".join(parts)


def render_footage(out: Path, src: Path, start: float, length: float, speed: float,
                   overlay: Path, has_audio: bool, theme: Theme, aspect: float,
                   audio_gain: float = 1.0, focus_x: float = 0.5) -> Path:
    """Real footage -> 1080x1920 in the theme's layout, sped up, overlay on top."""
    out_len = length / speed
    head = f"[0:v]setpts=(PTS-STARTPTS)/{speed:.4f},fps={FPS}"
    if theme.layout == "frame":
        x, y, w, h = frame_box_for(aspect)
        fc = (f"color=c={theme.background}:s={W}x{H}:r={FPS}:d={out_len:.3f}[bg];"
              f"{head},scale={w}:{h}[fg];[bg][fg]overlay={x}:{y}:shortest=1[base];"
              f"[base][1:v]overlay=0:0,fade=in:st=0:d={FADE_IN},format=yuv420p[v]")
    else:   # full-bleed: crop to fill 9:16, horizontal focus point adjustable
        fc = (f"{head},scale={W}:{H}:force_original_aspect_ratio=increase,"
              f"crop={W}:{H}:(iw-{W})*{focus_x:.3f}:(ih-{H})/2,fade=in:st=0:d={FADE_IN}[base];"
              f"[1:v]format=rgba,fade=in:st=0:d={OVERLAY_POP}:alpha=1[ov];"
              f"[base][ov]overlay=0:0,format=yuv420p[v]")
    cmd = ["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{length:.3f}",
           "-i", str(src), "-loop", "1", "-t", f"{out_len:.3f}", "-i", str(overlay)]
    if has_audio:
        fc += (f";[0:a]asetpts=PTS-STARTPTS,{_atempo(speed)},volume={audio_gain:.2f},"
               f"aresample=44100,aformat=channel_layouts=stereo[aout]")
        amap = "[aout]"
    else:
        cmd += ["-f", "lavfi", "-t", f"{out_len:.3f}", "-i", "anullsrc=r=44100:cl=stereo"]
        amap = "2:a"
    cmd += ["-filter_complex", fc, "-map", "[v]", "-map", amap,
            "-t", f"{out_len:.3f}", *VCODEC, *ACODEC, str(out)]
    run(cmd)
    return out


def concat(segments: list[Path], out: Path, bgm: Path | None = None,
           loudness: float | None = -14.0) -> Path:
    """Join segments, mix an already-prepared music bed (see music.prepare) and
    normalise loudness."""
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{p.resolve()}'\n" for p in segments), encoding="utf-8")
    finish = bool(bgm) or loudness is not None
    joined = out.with_name(out.stem + "_joined.mp4") if finish else out
    run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
         "-c", "copy", "-movflags", "+faststart", str(joined)])
    if not finish:
        return out
    dur = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                     "-of", "csv=p=0", str(joined)]).stdout.strip())
    norm = f",loudnorm=I={loudness}:TP=-1.5:LRA=11" if loudness is not None else ""
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(joined)]
    if bgm:
        cmd += ["-i", str(bgm)]
        fc = (f"[0:a][1:a]amix=inputs=2:normalize=0:duration=first{norm},"
              f"aresample=44100[a]")
    else:
        fc = f"[0:a]anull{norm},aresample=44100[a]"
    cmd += ["-filter_complex", fc, "-map", "0:v", "-map", "[a]", "-c:v", "copy", *ACODEC,
            "-t", f"{dur:.3f}", "-movflags", "+faststart", str(out)]
    run(cmd)
    return out


def add_voice(seg: Path, voice_wav: Path, out: Path, *, duck: float = 0.25,
              gain: float = 1.0, lead: float = 0.15, tail: float = 0.25) -> Path:
    """Mix narration into a rendered segment. Footage audio is ducked under the voice;
    if the voice is longer than the segment, the last frame is held (tpad)."""
    def dur(p: Path) -> float:
        return float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(p)]).stdout.strip())
    d, v = dur(seg), dur(voice_wav)
    total = max(d, lead + v + tail)
    ms = int(lead * 1000)
    fa = (f"[0:a]volume={duck:.2f},apad=whole_dur={total:.3f}[a0];"
          f"[1:a]adelay={ms}:all=1,volume={gain:.2f},apad=whole_dur={total:.3f}[a1];"
          f"[a0][a1]amix=inputs=2:normalize=0:duration=longest,atrim=0:{total:.3f}[a]")
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(seg), "-i", str(voice_wav)]
    if total > d + 0.02:
        fc = f"[0:v]tpad=stop_mode=clone:stop_duration={total - d:.3f}[v];" + fa
        cmd += ["-filter_complex", fc, "-map", "[v]", "-map", "[a]", *VCODEC]
    else:
        cmd += ["-filter_complex", fa, "-map", "0:v", "-map", "[a]", "-c:v", "copy"]
    cmd += [*ACODEC, "-t", f"{total:.3f}", str(out)]
    run(cmd)
    return out
