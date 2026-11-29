"""Storyboard text: hook, per-clip captions, CTA.

With an Anthropic credential the captions are written by Claude, which looks at
one keyframe per clip. Without one (or on any API failure) a template built from
the product file is used, so the pipeline always finishes.
"""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass

from .media import Clip

MODEL = "claude-opus-5-5"


@dataclass
class Storyboard:
    hook: str                 # title card / opening line
    captions: list[str]       # one per clip, same order as clips ([키워드] = 강조)
    cta: str                  # closing call to action
    source: str               # "claude" or "template"
    step_labels: list[str] | None = None   # short STEP names, one per clip
    narration_hook: str = ""                # spoken lines (no markup)
    narration: list[str] | None = None      # one per clip
    narration_cta: str = ""


def template_storyboard(product: dict, clips: list[Clip]) -> Storyboard:
    points = list(product.get("selling_points") or [])
    captions = []
    for i, _ in enumerate(clips):
        if i == len(clips) - 1:
            captions.append(product.get("finish_caption") or "완성!")
        elif points:
            captions.append(points[i % len(points)])
        else:
            captions.append(f"STEP {i + 1}")
    return Storyboard(
        hook=product.get("hook") or f"{product.get('name', '이 제품')}, 직접 써봤어요",
        captions=captions,
        cta=product.get("cta") or "프로필 링크에서 확인하세요",
        source="template",
        step_labels=_labels(product.get("step_labels"), len(clips)),
        **_template_narration(product, captions,
                              product.get("hook") or "", product.get("cta") or ""),
    )


def _spoken(text: str) -> str:
    return " ".join(text.replace("[", "").replace("]", "").split())


def _template_narration(product: dict, captions: list[str], hook: str, cta: str) -> dict:
    """narration.script in product.yaml wins; otherwise read the on-screen text."""
    script = (product.get("narration") or {}).get("script") or {} \
        if isinstance(product.get("narration"), dict) else {}
    lines = list(script.get("clips") or [])
    lines = lines + [_spoken(c) for c in captions[len(lines):]]
    return {"narration_hook": script.get("hook", _spoken(hook)),
            "narration": lines[:len(captions)],
            "narration_cta": script.get("cta", _spoken(cta))}


def _labels(raw, n: int) -> list[str]:
    labels = [str(x) for x in (raw or [])][:n]
    return labels + [""] * (n - len(labels))


def _schema(n: int) -> dict:
    return {
        "type": "object",
        "properties": {
            "hook": {"type": "string"},
            "captions": {"type": "array", "items": {"type": "string"},
                         "minItems": n, "maxItems": n},
            "cta": {"type": "string"},
            "step_labels": {"type": "array", "items": {"type": "string"},
                            "minItems": n, "maxItems": n},
            "narration_hook": {"type": "string"},
            "narration": {"type": "array", "items": {"type": "string"},
                          "minItems": n, "maxItems": n},
            "narration_cta": {"type": "string"},
        },
        "required": ["hook", "captions", "cta", "step_labels",
                     "narration_hook", "narration", "narration_cta"],
        "additionalProperties": False,
    }


def claude_storyboard(product: dict, clips: list[Clip], max_chars: int = 16,
                      extra: str = "", screen_secs: list[float] | None = None) -> Storyboard:
    import anthropic  # imported lazily so the offline path needs no SDK

    content: list[dict] = []
    for i, c in enumerate(clips, 1):
        secs = screen_secs[i - 1] if screen_secs else c.end - c.start
        content.append({"type": "text", "text": f"[컷 {i}] 화면에 {secs:.1f}초 동안 나옴 "
                                                f"(내레이션 약 {int(secs * 6)}자 이내)"})
        if c.keyframe:
            data = base64.standard_b64encode(c.keyframe.read_bytes()).decode()
            content.append({"type": "image", "source": {
                "type": "base64", "media_type": "image/jpeg", "data": data}})
    content.append({"type": "text", "text": (
        "위 컷들은 순서대로 이어지는 실제 촬영 영상의 대표 장면입니다.\n"
        f"상품 정보(JSON): {json.dumps(product, ensure_ascii=False)}\n\n"
        "세로형 커머스 숏폼 자막을 써 주세요.\n"
        "- hook: 첫 1.5초 타이틀 카드. 두 줄을 \\n 으로 나눠 쓰기(각 줄 9자 이내). "
        "둘째 줄이 강조색으로 나옵니다. 스크롤을 멈추게 하는 문구\n"
        f"- captions: 컷마다 하나씩 정확히 {len(clips)}개, 각 {max_chars}자 이내, "
        "화면에 실제로 보이는 동작·특징만 언급. 핵심 단어 하나를 [대괄호]로 감싸 강조\n"
        f"- step_labels: 컷마다 하나씩 정확히 {len(clips)}개, 각 2~4자 명사 (예: 바닥, 벽쌓기, 완성)\n"
        f"- cta: 마지막 카드 문구, {max_chars}자 이내. 두 줄이면 \\n 사용\n"
        "- narration_hook / narration / narration_cta: 소리 내어 읽을 내레이션. 자막을 그대로 "
        "반복하지 말고 자연스러운 구어체 한 문장, 컷별 글자 수 안내를 지킬 것. "
        "대괄호·이모지·줄바꿈 없이\n"
        f"{extra}"
        "상품 정보에 없는 효능·수치·인증·가격은 지어내지 마세요. "
        "아이가 등장하면 안전·발달 효과를 단정하지 마세요."
    )})

    client = anthropic.Anthropic()
    resp = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "low",
                       "format": {"type": "json_schema", "schema": _schema(len(clips))}},
        system="당신은 한국 이커머스 숏폼 영상 카피라이터입니다. 짧고 구체적으로 씁니다.",
        messages=[{"role": "user", "content": content}],
    )
    if resp.stop_reason != "end_turn":
        raise RuntimeError(f"unexpected stop_reason: {resp.stop_reason}")
    text = "".join(b.text for b in resp.content if b.type == "text")
    data = json.loads(text)
    return Storyboard(hook=data["hook"], captions=list(data["captions"]),
                      cta=data["cta"], source="claude",
                      step_labels=_labels(data.get("step_labels"), len(clips)),
                      narration_hook=data.get("narration_hook", ""),
                      narration=list(data.get("narration") or []),
                      narration_cta=data.get("narration_cta", ""))


def make_storyboard(product: dict, clips: list[Clip], use_ai: bool,
                    extra: str = "", screen_secs: list[float] | None = None) -> Storyboard:
    if use_ai:
        import anthropic
        try:
            return claude_storyboard(product, clips, extra=extra, screen_secs=screen_secs)
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
            print(f"  ! Claude 인증 실패, 템플릿 자막 사용: {e}")
        except anthropic.RateLimitError:
            print("  ! Claude 요청 한도 초과, 템플릿 자막 사용")
        except anthropic.APIStatusError as e:
            print(f"  ! Claude API 오류({e.status_code}), 템플릿 자막 사용")
        except anthropic.APIConnectionError:
            print("  ! Claude 연결 실패, 템플릿 자막 사용")
        except TypeError as e:  # SDK raises this when no credential is configured
            print(f"  ! Claude 인증 정보 없음(ANTHROPIC_API_KEY), 템플릿 자막 사용: {e}")
        except (RuntimeError, ValueError, KeyError) as e:
            print(f"  ! Claude 응답 처리 실패, 템플릿 자막 사용: {e}")
    return template_storyboard(product, clips)
