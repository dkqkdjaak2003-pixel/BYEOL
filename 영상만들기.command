#!/bin/bash
# 맥에서 더블클릭하면 실행되는 영상 만들기 도우미.
# 처음 한 번은 필요한 프로그램(Homebrew, ffmpeg, Python, 한글 폰트)을 설치합니다.

cd "$(dirname "$0")" || exit 1
HERE="$(pwd)"

alert() {   # 안내 창
  osascript -e "display dialog \"$1\" buttons {\"확인\"} default button 1 with title \"영상 만들기\"" >/dev/null 2>&1
}
fail() {
  echo; echo "❌ $1"
  alert "문제가 생겼어요: $1\n\n터미널 창의 마지막 메시지를 캡처해서 보내 주세요."
  exit 1
}

echo "=== 영상 만들기 ==="

# ── 1. Homebrew (맥용 프로그램 설치 도구) ─────────────────────────────
for p in /opt/homebrew/bin/brew /usr/local/bin/brew; do
  [ -x "$p" ] && eval "$("$p" shellenv)"
done
if ! command -v brew >/dev/null 2>&1; then
  alert "처음 한 번만 필요한 프로그램을 설치합니다 (10분 정도).\n\n터미널에서 비밀번호를 물으면 맥 로그인 비밀번호를 입력하세요. 입력해도 화면에 글자가 보이지 않는 게 정상입니다."
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)" \
    || fail "Homebrew 설치에 실패했어요."
  for p in /opt/homebrew/bin/brew /usr/local/bin/brew; do
    [ -x "$p" ] && eval "$("$p" shellenv)"
  done
fi
command -v brew >/dev/null 2>&1 || fail "Homebrew를 찾을 수 없어요."

# ── 2. ffmpeg · Python · 한글 폰트 ───────────────────────────────────
command -v ffmpeg >/dev/null 2>&1 || { echo "ffmpeg 설치 중..."; brew install ffmpeg || fail "ffmpeg 설치 실패"; }
[ -x "$(brew --prefix)/bin/python3" ] || { echo "Python 설치 중..."; brew install python || fail "Python 설치 실패"; }
ls "$HOME/Library/Fonts"/NotoSansCJKkr-Black.otf >/dev/null 2>&1 || {
  echo "한글 폰트 설치 중..."; brew install --cask font-noto-sans-cjk-kr || fail "폰트 설치 실패"; }

PY="$(brew --prefix)/bin/python3"
if [ ! -x "$HERE/.venv/bin/python" ]; then
  echo "프로그램 준비 중..."
  "$PY" -m venv "$HERE/.venv" || fail "Python 환경 만들기 실패"
fi
"$HERE/.venv/bin/python" -m pip install -q -r "$HERE/requirements.txt" || fail "부품 설치 실패"

# ── 3. 영상 폴더 고르기 ────────────────────────────────────────────
CLIPS=$(osascript -e 'POSIX path of (choose folder with prompt "촬영한 영상이 들어 있는 폴더를 고르세요 (파일 이름 순서대로 이어 붙여요)")' 2>/dev/null) \
  || { echo "취소했어요."; exit 0; }
CLIPS="${CLIPS%/}"
COUNT=$(find "$CLIPS" -maxdepth 1 -type f \( -iname '*.mov' -o -iname '*.mp4' -o -iname '*.m4v' \) | wc -l | tr -d ' ')
[ "$COUNT" -gt 0 ] || fail "그 폴더에 영상(.mov/.mp4)이 없어요."

# ── 4. 상품 정보 (폴더마다 한 번) ──────────────────────────────────
INFO="$CLIPS/상품정보.yaml"
if [ ! -f "$INFO" ]; then
  cp "$HERE/templates/상품정보.yaml" "$INFO"
  open -e "$INFO"
  alert "방금 열린 '상품정보' 메모에서 상품 이름과 자막 문구를 고치고 저장(⌘S)한 뒤 확인을 누르세요.\n\n다음부터는 이 폴더에 저장된 내용을 그대로 써요."
fi

# ── 5. 스타일 고르기 ───────────────────────────────────────────────
RAIL=$(osascript -e 'choose from list {"STEP 목록 (사용 과정 보여주기)", "순위 리스트 (TOP N 비교)"} with prompt "왼쪽 목록 스타일" default items {"STEP 목록 (사용 과정 보여주기)"}' 2>/dev/null)
[ "$RAIL" = "false" ] || [ -z "$RAIL" ] && { echo "취소했어요."; exit 0; }
case "$RAIL" in 순위*) RAIL=ranking ;; *) RAIL=steps ;; esac

MOOD=$(osascript -e 'choose from list {"playful 통통 튀는", "bright 밝은", "calm 잔잔한", "dreamy 몽글몽글", "none 음악 없음"} with prompt "배경음악 분위기" default items {"playful 통통 튀는"}' 2>/dev/null)
[ "$MOOD" = "false" ] || [ -z "$MOOD" ] && { echo "취소했어요."; exit 0; }
MOOD="${MOOD%% *}"
BGM_ARGS=(--mood "$MOOD"); [ "$MOOD" = "none" ] && BGM_ARGS=(--bgm none)

# ── 6. 만들기 ──────────────────────────────────────────────────────
OUT="$CLIPS/완성영상_$(date +%m%d_%H%M).mp4"
echo; echo "영상 만드는 중... (영상 $COUNT개, 몇 분 걸려요)"
"$HERE/.venv/bin/python" -m cvgen --clips "$CLIPS" --product "$INFO" --out "$OUT" \
  --layout full --rail "$RAIL" "${BGM_ARGS[@]}" \
  || fail "영상 만들기 중 오류가 났어요."

open -R "$OUT"
alert "완성! 영상 폴더에 '$(basename "$OUT")' 파일이 생겼어요."
