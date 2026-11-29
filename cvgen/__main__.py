"""실촬영 영상 + AI 자막/카드/AI 컷을 섞어 세로형 커머스 영상을 만듭니다.

사용 예:
    python -m cvgen --clips ./clips --product product.yaml --out out/igloo.mp4
    python -m cvgen --clips ./clips --product product.yaml --no-ai   # 오프라인 템플릿 자막
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

from . import design, music, render, voice
from .media import analyse_motion, extract_keyframe, pick_window, probe
from .script import make_storyboard

VIDEO_EXT = {".mov", ".mp4", ".m4v", ".mkv", ".webm"}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}


def plan_times(clips, budget: float, speed: float, min_out: float = 2.0) -> list[tuple[float, float]]:
    """Return (output_seconds, speed) per clip so the clips fill `budget` seconds."""
    total_src = sum(c.duration for c in clips)
    plan = []
    for i, c in enumerate(clips):
        out = max(min_out, budget * c.duration / total_src)
        is_last = i == len(clips) - 1
        s = 1.0 if is_last else speed               # finished-product reveal at real speed
        if out * s > c.duration:                    # clip too short for that much screen time
            s = max(0.75, c.duration / out) if not is_last else 1.0
            out = min(out, c.duration / s)
        plan.append((out, s))
    return plan


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="cvgen", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clips", required=False, type=Path, help="실촬영 영상 폴더 (파일명 순서 = 영상 순서)")
    ap.add_argument("--product", required=True, type=Path, help="상품 정보 YAML")
    ap.add_argument("--out", type=Path, default=Path("out/commerce.mp4"))
    ap.add_argument("--seconds", type=float, default=30.0, help="목표 길이(초)")
    ap.add_argument("--speed", type=float, default=1.6, help="조립 장면 배속")
    ap.add_argument("--no-ai", action="store_true", help="Claude 자막 생성 끄기 (템플릿 사용)")
    ap.add_argument("--layout", choices=["full", "frame"], help="화면 구성 (product.yaml style.layout 덮어쓰기)")
    ap.add_argument("--voice", choices=["auto", "elevenlabs", "say", "espeak", "none"],
                    help="내레이션 음성 엔진 (narration.provider 덮어쓰기)")
    ap.add_argument("--bgm", choices=["auto", "generate", "library", "file", "none"],
                    help="배경음악 (bgm.source 덮어쓰기)")
    ap.add_argument("--mood", choices=sorted(music.MOODS), help="배경음악 분위기")
    ap.add_argument("--rail", choices=["steps", "ranking"], help="왼쪽 목록: STEP 또는 순위 (style.rail 덮어쓰기)")
    ap.add_argument("--voice-test", metavar="문장", help="이 문장만 내레이션 음성으로 만들어 저장하고 종료")
    args = ap.parse_args(argv)
    if args.voice_test:
        product = yaml.safe_load(args.product.read_text(encoding="utf-8")) or {}
        vcfg = voice.VoiceConfig.from_product(product)
        if args.voice:
            vcfg.provider = args.voice
        provider = voice.resolve_provider(vcfg)
        if provider == "say":
            vcfg.voice = voice.say_voice_for(vcfg)
        out = args.out.with_name(args.out.stem + "_voice_test.wav")
        out.parent.mkdir(parents=True, exist_ok=True)
        print(f"{provider} {vcfg.voice} -> {voice.synth(args.voice_test, out, vcfg, provider)}")
        return 0
    if not args.clips:
        ap.error("--clips 가 필요합니다")

    product = yaml.safe_load(args.product.read_text(encoding="utf-8")) or {}
    theme = design.Theme.from_product(product)
    if args.layout:
        theme.layout = args.layout
    if args.rail:
        theme.rail = args.rail
    base = args.product.parent
    work = args.out.parent / (args.out.stem + "_work")
    work.mkdir(parents=True, exist_ok=True)

    files = sorted(p for p in args.clips.iterdir() if p.suffix.lower() in VIDEO_EXT)
    if not files:
        print(f"영상이 없습니다: {args.clips}", file=sys.stderr)
        return 1

    # 1) analyse real footage
    print(f"[1/4] 실촬영 {len(files)}개 분석")
    clips = [probe(p) for p in files]
    for c in clips:
        analyse_motion(c)

    inserts = product.get("ai_inserts") or []
    hook_s, cta_s = float(product.get("hook_seconds", 1.6)), float(product.get("cta_seconds", 2.4))
    ai_s = sum(float(x.get("seconds", 2.5)) for x in inserts)
    budget = max(len(clips) * 2.0, args.seconds - hook_s - cta_s - ai_s)
    plan = plan_times(clips, budget, args.speed)
    for i, (c, (out_s, spd)) in enumerate(zip(clips, plan)):
        pick_window(c, out_s * spd, prefer="end" if i == len(clips) - 1 else "action")
        extract_keyframe(c, work)
        print(f"  - {c.path.name}: {c.duration:.1f}s 중 {c.start:.1f}~{c.end:.1f}s 사용, x{spd:.2f}")

    # 2) storyboard text
    print("[2/4] 자막 작성" + (" (템플릿)" if args.no_ai else " (Claude)"))
    extra = ""
    if theme.rail == "ranking":
        n = len(clips)
        order = (f"첫 컷이 {n}위, 마지막 컷이 1위" if theme.ranking_order == "countdown"
                 else f"첫 컷이 1위, 마지막 컷이 {n}위")
        extra = (f"이 영상은 TOP{n} 순위 형식입니다({order}). step_labels에는 각 순위 항목의 "
                 "짧은 이름을, captions에는 그 항목을 소개하는 문구를 쓰세요. "
                 "순위의 근거(판매량·평점 등)는 상품 정보에 있을 때만 언급하세요.\n")
    sb = make_storyboard(product, clips, use_ai=not args.no_ai, extra=extra,
                         screen_secs=[o for o, _ in plan])
    (work / "storyboard.json").write_text(json.dumps(sb.__dict__, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
    print(f"  hook: {sb.hook}\n  cta : {sb.cta}")
    for c, cap in zip(clips, sb.captions):
        print(f"  {c.name}: {cap}")

    vcfg = voice.VoiceConfig.from_product(product)
    if args.voice:
        vcfg.provider = args.voice
    provider = voice.resolve_provider(vcfg)
    if provider == "say":
        vname = voice.say_voice_for(vcfg)
        print(f"  내레이션: 맥 음성 '{vname}'")
        if not any(k in vname.lower() for k in ("premium", "enhanced")):
            print("    (기본 음질 음성입니다. 더 자연스러운 Premium/Enhanced 음성은 "
                  "시스템 설정 → 손쉬운 사용 → 읽기 및 말하기에서 내려받을 수 있어요)")
        vcfg.voice = vname
    else:
        print(f"  내레이션: {provider}")
    if provider != "none":
        print(f"    훅: {sb.narration_hook}")
        for c, line in zip(clips, sb.narration or []):
            print(f"    {c.name}: {line}")
        print(f"    CTA: {sb.narration_cta}")

    voice_at: dict[Path, tuple[float, float]] = {}   # segment -> (start, end) of voice in it

    def narrate(seg: Path, text: str) -> Path:
        """Return the segment with narration mixed in (or unchanged)."""
        wav = voice.synth(text, seg.with_name(seg.stem + "_voice.wav"), vcfg, provider)
        if not wav:
            return seg
        out = render.add_voice(seg, wav, seg.with_name(seg.stem + "_vo.mp4"),
                               duck=vcfg.duck, gain=vcfg.gain)
        voice_at[out] = (0.15, 0.15 + voice.duration(wav))   # 0.15 s lead, see add_voice
        return out

    # 3) render segments
    print("[3/4] 구간 렌더링")
    ad = [product["ad_label"]] if product.get("ad_label") else []
    hero = clips[-1].keyframe
    segs: list[Path] = []

    total = len(clips)
    labels = sb.step_labels or [""] * total
    ranking = theme.rail == "ranking"
    tag = product.get("hook_tag") or (f"TOP {total}" if ranking else None)
    img = design.card(work / "hook.jpg", theme, headline=sb.hook, sub=product.get("name"),
                      hero=hero, badges=ad, kind="hook", tag=tag)
    segs.append(narrate(render.render_still(work / "seg_00_hook.mp4", img, hook_s),
                        sb.narration_hook))

    def rank_of(i: int) -> int:   # i = 1-based position in the video
        return total - i + 1 if theme.ranking_order == "countdown" else i

    def rank_rows(shown: int, active: int | None) -> list[design.RankRow] | None:
        if not ranking:
            return None
        return [design.RankRow(rank=rank_of(j), thumb=clips[j - 1].keyframe,
                               revealed=j <= shown, active=j == active)
                for j in range(1, total + 1)]

    by_slot: dict[int, list[dict]] = {}
    for x in inserts:
        by_slot.setdefault(int(x.get("after", len(clips))), []).append(x)

    def add_inserts(slot: int) -> None:
        for j, x in enumerate(by_slot.get(slot, [])):
            src = (base / x["file"]).resolve()
            if not src.exists():
                print(f"  ! AI 컷 파일 없음, 건너뜀: {src}")
                continue
            secs = float(x.get("seconds", 2.5))
            badges = ad + [product.get("ai_label", "AI 생성")]
            out = work / f"seg_{slot:02d}_ai{j}.mp4"
            if src.suffix.lower() in IMAGE_EXT:
                from PIL import Image
                with Image.open(src) as im:
                    aspect = im.width / im.height
            else:
                p = probe(src)
                aspect = p.width / p.height
            ov = design.footage_overlay(work / f"ai_{slot}_{j}.png", theme,
                                        caption=x.get("caption") or "", step=max(1, min(slot, total)),
                                        total=total, step_labels=labels, badges=badges,
                                        aspect=aspect, rank_rows=rank_rows(slot, None))
            if src.suffix.lower() in IMAGE_EXT and theme.layout == "full":
                segs.append(render.render_still(out, src, secs, overlay=ov))
            elif src.suffix.lower() in IMAGE_EXT:   # frame layout: still -> short clip first
                tmp = render.render_still(work / f"ai_{slot}_{j}_still.mp4", src, secs)
                segs.append(render.render_footage(out, tmp, 0.0, secs, 1.0, ov, False,
                                                  theme, aspect))
            else:
                segs.append(render.render_footage(out, src, 0.0, min(secs, p.duration), 1.0,
                                                  ov, p.has_audio, theme, aspect,
                                                  audio_gain=0.0))
            print(f"  + AI 컷 삽입: {src.name} ({secs:.1f}s)")

    add_inserts(0)
    for i, (c, cap, (out_s, spd)) in enumerate(zip(clips, sb.captions, plan), 1):
        ov = design.footage_overlay(work / f"cap_{i:02d}.png", theme, caption=cap, step=i,
                                    total=total, step_labels=labels, badges=ad,
                                    aspect=c.width / c.height,
                                    note=spd > 1.05 and f"{spd:.1f}배속" or None,
                                    rank=rank_of(i) if ranking else None,
                                    rank_rows=rank_rows(i, i))
        seg = render.render_footage(work / f"seg_{i:02d}.mp4", c.path, c.start,
                                    c.end - c.start, spd, ov, c.has_audio, theme,
                                    c.width / c.height,
                                    audio_gain=float(product.get("original_audio", 0.8)),
                                    focus_x=float(product.get("focus_x", 0.5)))
        lines = sb.narration or []
        segs.append(narrate(seg, lines[i - 1] if i - 1 < len(lines) else ""))
        add_inserts(i)

    img = design.card(work / "cta.jpg", theme, headline=sb.cta, sub=product.get("price_text"),
                      hero=hero, badges=ad, kind="cta")
    segs.append(narrate(render.render_still(work / "seg_99_cta.mp4", img, cta_s),
                        sb.narration_cta))

    # 4) join
    print("[4/4] 합치기")
    bcfg = music.BgmConfig.from_product(product, base)
    if args.bgm:
        bcfg.source = args.bgm
    if args.mood:
        bcfg.mood = args.mood
    spans, t = [], 0.0
    for p in segs:
        if p in voice_at:
            a, b = voice_at[p]
            spans.append((t + a, t + b))
        t += voice.duration(p)
    bgm_src, how = music.resolve(bcfg, t, work)
    bed = None
    if bgm_src:
        bed = music.prepare(bgm_src, work / "bgm_bed.wav", t, volume=bcfg.volume,
                            duck_db=bcfg.duck_db, spans=spans)
    print(f"  배경음악: {how}" + (f", 내레이션 {len(spans)}구간에서 {bcfg.duck_db:.0f}dB 줄임"
                                 if bed and spans else ""))
    render.concat(segs, args.out, bgm=bed, loudness=bcfg.loudness)
    print(f"완료: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
