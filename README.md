# BYEOL — 실촬영 + AI 커머스 숏폼 자동 편집기 (`cvgen`)

> **처음이라면 [사용법.md](사용법.md)부터 보세요.** 맥에서 `영상만들기.command` 더블클릭 한 번으로 만들 수 있어요.

휴대폰으로 찍은 제품 사용 영상 여러 개를 넣으면 **세로형(1080×1920) 30초 커머스 영상**을 자동으로 만듭니다.

| 단계 | 하는 일 | AI 필요? |
|---|---|---|
| 1. 분석 | 영상마다 움직임이 가장 많은 구간(손으로 조립하는 장면)을 고르고, 마지막 영상은 완성 장면(끝부분)을 고름 | 아니오 |
| 2. 자막 | 대표 장면을 Claude가 보고 훅·컷별 자막·CTA 작성. 키가 없으면 `product.yaml` 문구로 자동 대체 | 선택 (Claude API) |
| 3. AI 컷 섞기 | 다른 AI 도구로 만든 이미지/영상을 원하는 위치에 끼워 넣고 `AI 생성` 표시 | 선택 |
| 4. 렌더링 | 9:16 화면(full·frame 두 가지 디자인), 조립 장면 배속, 자막·`광고` 표시, 타이틀/CTA 카드, 원본 소리, 내레이션, 자동 배경음악 | 아니오 |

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

## 내레이션 (`narration`)

컷마다 내레이션을 읽어 넣습니다. 내레이션이 나오는 동안 원본 소리는 줄어들고(`duck`),
목소리가 컷보다 길면 마지막 화면을 그만큼 늘려서 말이 잘리지 않습니다.

| `provider` | 비용 | 음질 | 준비 |
|---|---|---|---|
| `say` | 무료 | Premium·Enhanced 음성이면 자연스러운 편 | **맥 전용.** 설치된 한국어 음성 중 Premium > Enhanced > 기본 순으로 자동 선택 (아래 설치 방법) |
| `elevenlabs` | 유료(사용량) | 자연스러움 | `pip install elevenlabs`, `export ELEVENLABS_API_KEY=...`, `narration.voice`에 ElevenLabs voice_id. 모델 기본값 `eleven_multilingual_v2`(공식 문서에 한국어 지원 명시) |
| `espeak` | 무료 | 기계음 | 동작 확인용. `--voice espeak`로 직접 지정할 때만 사용 |
| `auto` | | | ElevenLabs 키+voice_id → 맥 `say` → 없으면 내레이션 생략 |

### 맥 고품질 한국어 음성 설치 (Apple 공식 안내 기준)

1. Apple 메뉴 → 시스템 설정 → **손쉬운 사용** → **읽기 및 말하기**(Read & Speak)
2. **시스템 음성** 옆 ⓘ 버튼 → 왼쪽에서 한국어 선택 → **Yuna (Premium)** 또는 **(Enhanced)** 옆 다운로드 버튼
3. 설치 확인: `say -v '?' | grep ko_KR`
4. 미리 듣기: `python -m cvgen --product examples/igloo/product.yaml --voice say --voice-test "블록 하나씩 끼우면 이글루가 완성돼요"`
   → `out/commerce_voice_test.wav` 생성

메뉴 이름은 macOS 버전에 따라 조금 다를 수 있습니다
(출처: support.apple.com/guide/mac-help/mchlp2290 "Change the voice your Mac uses to speak text").

- 대본: `narration.script`(훅·컷별·CTA)에 직접 쓰거나, 비우면 자막을 읽습니다. Claude를 쓰면 컷 길이에 맞춰 구어체 대본을 따로 씁니다.
- 명령줄에서 바꾸기: `--voice say`, `--voice none`
- OpenAI TTS는 넣지 않았습니다. OpenAI 공식 지원 종료 안내(developers.openai.com/api/docs/deprecations)에 따르면 `tts-1`, `tts-1-hd`, `gpt-4o-mini-tts`가 **2027-01-06 종료** 예정입니다.

## 배경음악 (`bgm`)

아무 설정 없이도 **자동으로 배경음악을 만들어** 넣습니다.

| `source` | 동작 |
|---|---|
| `auto` (기본) | `file` 지정 → 그 곡, `library` 폴더 지정 → 거기서 고름, 둘 다 없으면 **자동 작곡** |
| `generate` | 매번 새로 작곡 (외부 음원·서비스 없이 코드로 합성하므로 다른 사람의 녹음이 들어가지 않음) |
| `library` | 지정 폴더에서 `mood` 이름 하위 폴더(예: `music/playful/`)를 우선해 무작위 선택 |
| `file` | 지정한 곡 사용 |
| `none` | 배경음악 없음 |

- 분위기 `mood`: `bright`(밝음, 112BPM) · `playful`(통통 튐, 124BPM) · `calm`(잔잔함, 84BPM) · `dreamy`(몽글몽글, 96BPM). `--mood calm` 처럼 바꿀 수 있음
- 자동 믹싱: 영상 길이에 맞춰 반복·자르기, 앞뒤 페이드, **내레이션이 나오는 구간만 정확히 `duck_db`(기본 12dB) 줄였다가 다시 올림**, 마지막에 전체 음량을 `loudness`(기본 -14 LUFS) 목표로 맞춤(한 번에 맞추는 방식이라 ±1~2dB 차이가 날 수 있음)
- `library`·`file`에는 사용 권리가 있는 음원만 넣으세요.

## 주의

- **광고 표시**: 협찬·제휴 영상이면 `ad_label: 광고`를 유지하세요. 실제 표시 의무와 위치는 플랫폼 정책과 공정거래위원회 지침으로 확인이 필요합니다.
- **AI 표시**: AI 컷에는 `AI 생성` 배지가 자동으로 붙습니다.
- **아이 등장 영상**: 얼굴이 나오지 않게 찍은 영상이어도 게시 전 보호자 동의·플랫폼 정책을 확인하세요.
- **음성 저작권·초상권**: 실제 사람 목소리를 복제한 음성은 본인 동의가 있을 때만 쓰세요.
- Claude 자막 기능은 기본 모델 `claude-opus-5-5`를 사용하며, API 사용량만큼 요금이 발생합니다.
