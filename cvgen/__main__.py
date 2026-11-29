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

from . import render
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
    ap.add_argument("--clips", required=True, type=Path, help="실촬영 영상 폴더 (파일명 순서 = 영상 순서)")
    ap.add_argument("--product", required=True, type=Path, help="상품 정보 YAML")
    ap.add_argument("--out", type=Path, default=Path("out/commerce.mp4"))
    ap.add_argument("--seconds", type=float, default=30.0, help="목표 길이(초)")
    ap.add_argument("--speed", type=float, default=1.6, help="조립 장면 배속")
    ap.add_argument("--no-ai", action="store_true", help="Claude 자막 생성 끄기 (템플릿 사용)")
    args = ap.parse_args(argv)

    product = yaml.safe_load(args.product.read_text(encoding="utf-8")) or {}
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
    sb = make_storyboard(product, clips, use_ai=not args.no_ai)
    (work / "storyboard.json").write_text(json.dumps(sb.__dict__, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
    print(f"  hook: {sb.hook}\n  cta : {sb.cta}")
    for c, cap in zip(clips, sb.captions):
        print(f"  {c.name}: {cap}")

    # 3) render segments
    print("[3/4] 구간 렌더링")
    ad = [product["ad_label"]] if product.get("ad_label") else []
    hero = clips[-1].keyframe
    segs: list[Path] = []

    img = render.card_image(work / "hook.jpg", sb.hook, hero, sub=product.get("name"), badges=ad)
    segs.append(render.render_still(work / "seg_00_hook.mp4", img, hook_s))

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
            ov = render.overlay_png(work / f"ai_{slot}_{j}.png", x.get("caption"), badges)
            out = work / f"seg_{slot:02d}_ai{j}.mp4"
            if src.suffix.lower() in IMAGE_EXT:
                segs.append(render.render_still(out, src, secs, overlay=ov))
            else:
                p = probe(src)
                segs.append(render.render_footage(out, src, 0.0, min(secs, p.duration), 1.0,
                                                  ov, p.has_audio, audio_gain=0.0))
            print(f"  + AI 컷 삽입: {src.name} ({secs:.1f}s)")

    add_inserts(0)
    for i, (c, cap, (out_s, spd)) in enumerate(zip(clips, sb.captions, plan), 1):
        ov = render.overlay_png(work / f"cap_{i:02d}.png", cap, ad)
        segs.append(render.render_footage(work / f"seg_{i:02d}.mp4", c.path, c.start,
                                          c.end - c.start, spd, ov, c.has_audio,
                                          audio_gain=float(product.get("original_audio", 0.8))))
        add_inserts(i)

    img = render.card_image(work / "cta.jpg", sb.cta, hero, sub=product.get("price_text"),
                            badges=ad)
    segs.append(render.render_still(work / "seg_99_cta.mp4", img, cta_s))

    # 4) join
    print("[4/4] 합치기")
    bgm = product.get("bgm")
    render.concat(segs, args.out, bgm=(base / bgm) if bgm else None)
    print(f"완료: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
