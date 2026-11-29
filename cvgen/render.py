"""Rendering: every segment becomes a 1080x1920 30fps H.264/AAC file, then all
segments are joined losslessly with the concat demuxer."""
from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from .media import run

W, H, FPS = 1080, 1920, 30
VCODEC = ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
          "-r", str(FPS)]
ACODEC = ["-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2"]


def find_font(bold: bool = True) -> str:
    style = "Bold" if bold else "Regular"
    try:
        path = subprocess.run(
            ["fc-match", "-f", "%{file}", f"Noto Sans CJK KR:style={style}"],
            capture_output=True, text=True, check=True).stdout.strip()
        if path:
            return path
    except (OSError, subprocess.CalledProcessError):
        pass
    raise RuntimeError("한글 폰트를 찾지 못했습니다. Noto Sans CJK(fonts-noto-cjk)를 설치하세요.")


def _font(size: int) -> ImageFont.FreeTypeFont:
    # index 1 of the CJK .ttc is the Korean face (Noto Sans CJK KR)
    path = find_font()
    try:
        return ImageFont.truetype(path, size, index=1)
    except OSError:
        return ImageFont.truetype(path, size)


def _wrap(text: str, width: int) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        lines += textwrap.wrap(para, width=width, break_long_words=True) or [""]
    return lines


def _badge(draw: ImageDraw.ImageDraw, text: str, x: int, y: int, size: int = 34) -> None:
    f = _font(size)
    l, t, r, b = draw.textbbox((0, 0), text, font=f)
    pad = 14
    draw.rounded_rectangle((x, y, x + (r - l) + pad * 2, y + (b - t) + pad * 2),
                           radius=12, fill=(0, 0, 0, 150))
    draw.text((x + pad - l, y + pad - t), text, font=f, fill=(255, 255, 255, 255))


def overlay_png(out: Path, caption: str | None, badges: list[str],
                y_ratio: float = 0.80, size: int = 72) -> Path:
    """Transparent 1080x1920 PNG with a caption pill and corner badges."""
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if caption:
        f = _font(size)
        lines = _wrap(caption, 14)
        line_h = int(size * 1.3)
        total_h = line_h * len(lines)
        y = int(H * y_ratio) - total_h // 2
        for line in lines:
            l, t, r, b = d.textbbox((0, 0), line, font=f)
            tw = r - l
            x = (W - tw) // 2
            d.rounded_rectangle((x - 28, y - 14, x + tw + 28, y + line_h - 2),
                                radius=20, fill=(255, 255, 255, 235))
            d.text((x - l, y - t + (line_h - (b - t)) // 2 - 10), line, font=f,
                   fill=(20, 20, 20, 255))
            y += line_h + 10
    bx = 40
    for text in badges:
        _badge(d, text, bx, 60)
        bx += 40 + int(d.textlength(text, font=_font(34))) + 28
    img.save(out)
    return out


def card_image(out: Path, text: str, background: Path | None, sub: str | None = None,
               badges: list[str] | None = None) -> Path:
    """Full-frame title/CTA card: blurred product frame + big centred text."""
    if background and background.exists():
        bg = Image.open(background).convert("RGB")
        scale = max(W / bg.width, H / bg.height)
        bg = bg.resize((int(bg.width * scale) + 1, int(bg.height * scale) + 1))
        left, top = (bg.width - W) // 2, (bg.height - H) // 2
        bg = bg.crop((left, top, left + W, top + H)).filter(ImageFilter.GaussianBlur(18))
        bg = Image.blend(bg, Image.new("RGB", (W, H), (0, 0, 0)), 0.35)
    else:
        bg = Image.new("RGB", (W, H), (30, 30, 36))
    img = bg.convert("RGBA")
    d = ImageDraw.Draw(img)
    f = _font(104)
    lines = _wrap(text, 9)
    line_h = 132
    y = H // 2 - line_h * len(lines) // 2 - 40
    for line in lines:
        tw = d.textlength(line, font=f)
        d.text(((W - tw) / 2, y), line, font=f, fill=(255, 255, 255, 255),
               stroke_width=6, stroke_fill=(0, 0, 0, 200))
        y += line_h
    if sub:
        fs = _font(56)
        for line in _wrap(sub, 16):
            tw = d.textlength(line, font=fs)
            d.text(((W - tw) / 2, y + 30), line, font=fs, fill=(255, 230, 120, 255),
                   stroke_width=4, stroke_fill=(0, 0, 0, 200))
            y += 76
    for i, b in enumerate(badges or []):
        _badge(d, b, 40 + i * 180, 60)
    img.convert("RGB").save(out, quality=95)
    return out


def render_still(out: Path, image: Path, seconds: float, overlay: Path | None = None) -> Path:
    """Still image -> video with a slow push-in (Ken Burns) and silent audio."""
    frames = max(1, int(round(seconds * FPS)))
    vf = (f"scale={W*2}:{H*2}:force_original_aspect_ratio=increase,crop={W*2}:{H*2},"
          f"zoompan=z='min(zoom+0.0007,1.06)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
          f":d={frames}:s={W}x{H}:fps={FPS}")
    cmd = ["ffmpeg", "-v", "error", "-y", "-loop", "1", "-framerate", str(FPS),
           "-t", f"{seconds:.3f}", "-i", str(image)]
    if overlay:
        cmd += ["-loop", "1", "-t", f"{seconds:.3f}", "-i", str(overlay)]
        fc = f"[0:v]{vf}[base];[base][1:v]overlay=0:0,format=yuv420p[v]"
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
                   overlay: Path, has_audio: bool, audio_gain: float = 1.0) -> Path:
    """Real footage -> 9:16 frame (blurred fill behind), sped up, caption overlaid."""
    out_len = length / speed
    fc = (
        f"[0:v]setpts=(PTS-STARTPTS)/{speed:.4f},fps={FPS},split[a][b];"
        f"[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
        f"boxblur=24:2,eq=brightness=-0.06[bg];"
        f"[b]scale={W}:{H}:force_original_aspect_ratio=decrease[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2[base];"
        f"[base][1:v]overlay=0:0,format=yuv420p[v]"
    )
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
           bgm_volume: float = 0.18) -> Path:
    lst = out.with_suffix(".txt")
    lst.write_text("".join(f"file '{p.resolve()}'\n" for p in segments), encoding="utf-8")
    joined = out if not bgm else out.with_name(out.stem + "_nobgm.mp4")
    run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
         "-c", "copy", "-movflags", "+faststart", str(joined)])
    if bgm:
        run(["ffmpeg", "-v", "error", "-y", "-i", str(joined), "-stream_loop", "-1",
             "-i", str(bgm), "-filter_complex",
             f"[1:a]volume={bgm_volume},afade=t=in:d=0.5[m];"
             f"[0:a][m]amix=inputs=2:duration=first:normalize=0[a]",
             "-map", "0:v", "-map", "[a]", "-c:v", "copy", *ACODEC,
             "-movflags", "+faststart", str(out)])
    return out
