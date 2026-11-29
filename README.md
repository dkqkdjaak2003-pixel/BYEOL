# BYEOL — 실촬영 + AI 커머스 숏폼 자동 편집기 (`cvgen`)

휴대폰으로 찍은 제품 사용 영상 여러 개를 넣으면 **세로형(1080×1920) 30초 커머스 영상**을 자동으로 만듭니다.

| 단계 | 하는 일 | AI 필요? |
|---|---|---|
| 1. 분석 | 영상마다 움직임이 가장 많은 구간(손으로 조립하는 장면)을 고르고, 마지막 영상은 완성 장면(끝부분)을 고름 | 아니오 |
| 2. 자막 | 대표 장면을 Claude가 보고 훅·컷별 자막·CTA 작성. 키가 없으면 `product.yaml` 문구로 자동 대체 | 선택 (Claude API) |
| 3. AI 컷 섞기 | 다른 AI 도구로 만든 이미지/영상을 원하는 위치에 끼워 넣고 `AI 생성` 표시 | 선택 |
| 4. 렌더링 | 9:16 화면(full·frame 두 가지 디자인), 조립 장면 배속, 자막·`광고` 표시, 타이틀/CTA 카드, 원본 소리, BGM | 아니오 |

## 설치

```bash
# ffmpeg, 한글 폰트(Noto Sans CJK) 필요
#   macOS:  brew install ffmpeg && brew install --cask font-noto-sans-cjk-kr
#   Ubuntu: sudo apt install ffmpeg fonts-noto-cjk fonts-noto-cjk-extra
pip install -r requirements.txt
```

## 사용

```bash
# 영상은 파일명 순서대로 이어집니다 (IMG_7165 → IMG_7172)
python -m cvgen --clips ./clips --product examples/igloo/product.yaml --out out/igloo.mp4

# Claude 자막 사용: 키를 환경 변수로 (코드에 직접 쓰지 마세요)
export ANTHROPIC_API_KEY=...
python -m cvgen --clips ./clips --product examples/igloo/product.yaml --out out/igloo.mp4

# AI 없이 (템플릿 자막)
python -m cvgen ... --no-ai
```

옵션: `--seconds 30`(목표 길이), `--speed 1.6`(조립 장면 배속).
작업 파일(구간 영상, 자막 PNG, `storyboard.json`)은 `out/<이름>_work/`에 남습니다.

## 상품 정보 (`product.yaml`)

`examples/igloo/product.yaml` 참고. 자막에는 **여기 적은 정보만** 쓰도록 Claude에 지시합니다
(없는 효능·수치·가격을 지어내지 않도록). AI 컷은 `ai_inserts`에 파일·위치·길이·자막을 적습니다.

```yaml
ai_inserts:
  - file: ai/igloo_snow_scene.mp4   # 이미지(.jpg/.png)면 천천히 확대되는 컷으로 변환
    after: 5                        # 0 = 맨 앞, n = n번째 실촬영 뒤
    seconds: 2.5
    caption: 눈 내리는 이글루 마을처럼
```

## 디자인 (`style`)

두 가지 화면 구성을 고를 수 있습니다. `product.yaml`의 `style.layout` 또는 `--layout` 옵션.

| `full` (릴스형) | `frame` (카드형) |
|---|---|
| 영상이 화면을 꽉 채움. 왼쪽 STEP 목록, 상단 STEP 배지·`03/06` 카운터, 하단 큰 자막(강조 단어 노란색) | 어두운 배경 위 두 줄 제목(둘째 줄 포인트 색), 둥근 모서리 영상 프레임, 하단 ※ 메모 |

- 자막 표기: `[단어]` = 강조색, `\n` = 줄바꿈(두 줄 제목은 둘째 줄이 포인트 색)
- 폰트: Noto Sans CJK KR **Black**(제목)·Bold·Regular — `fonts-noto-cjk-extra` 필요
- 색: `accent`(STEP·숫자·둘째 줄), `highlight`(강조 단어), `background`(카드 배경)
- 왼쪽 목록(`style.rail` 또는 `--rail`):
  - `steps`: STEP 1~N 목록, 현재 단계가 포인트 색
  - `ranking`: **1위~N위 순위 리스트**. 빈 칸으로 시작해 영상이 나올 때마다 그 영상의 썸네일이 채워지고, 현재 순위에 테두리가 생김. 상단 배지·숫자도 `3위`로 바뀜.
    `ranking_order: countdown`(기본, N위→1위 공개) 또는 `countup`(1위→N위). 예시: `examples/igloo/ranking.yaml`
- 컷 시작마다 짧은 페이드, 자막·배지는 0.2초 동안 나타남, 카드는 천천히 확대

## 주의

- **광고 표시**: 협찬·제휴 영상이면 `ad_label: 광고`를 유지하세요. 실제 표시 의무와 위치는 플랫폼 정책과 공정거래위원회 지침으로 확인이 필요합니다.
- **AI 표시**: AI 컷에는 `AI 생성` 배지가 자동으로 붙습니다.
- **아이 등장 영상**: 얼굴이 나오지 않게 찍은 영상이어도 게시 전 보호자 동의·플랫폼 정책을 확인하세요.
- **BGM**: 사용 권리가 있는 음원만 넣으세요.
- Claude 자막 기능은 기본 모델 `claude-opus-5-5`를 사용하며, API 사용량만큼 요금이 발생합니다.
