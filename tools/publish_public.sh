#!/usr/bin/env bash
# Đẩy bản mã sạch của Run Insights lên repo công khai, không đổi nhánh và không đụng cây làm việc.
#
#   bash tools/publish_public.sh "<lời commit>"        # đẩy thật
#   DRY_RUN=1 bash tools/publish_public.sh             # chỉ kiểm và in danh sách tệp
#
# Biến: PUBLIC_URL (mặc định repo công khai của đội), HACKATHON_DIR (để lấy mã 29 bài từ docs/task-atlas.md).
# Dừng, không đẩy gì, nếu thấy: tên bài thật, tên thành viên (trừ người đầu tiên trong members.json, chủ repo),
# khóa hay token, đường dẫn thư mục người dùng, hoặc tệp dữ liệu (results/, grader/, nhật ký, profiles/, …).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
PUBLIC_URL="${PUBLIC_URL:-https://github.com/chau1912550/runinsights.git}"
HACK="${HACKATHON_DIR:-$ROOT/../hackathon}"
MSG="${1:-Cập nhật web Run Insights}"

# 1. Tệp sẽ lên: mọi tệp git theo dõi hoặc chưa bị .gitignore, trừ phần chỉ ở trên máy.
EXCLUDE='^(team-harnesses/|profiles/|docs/|agent-cards/|suggestions-cache/|frontend/dist/|frontend/node_modules/)|^(HANDOFF\.md|insights\.json)$|(^|/)__pycache__/'
DATA='(^|/)(results|grader|api-trace|traces)/|\.env($|\.)|\.(key|pem)$|(^|/)(local|vertex)\.env$'
mapfile -t FILES < <(git ls-files -co --exclude-standard | grep -Ev "$EXCLUDE" | sort -u | while IFS= read -r f; do [ -f "$f" ] && printf '%s\n' "$f"; done)
[ "${#FILES[@]}" -gt 0 ] || { echo "không có tệp nào"; exit 1; }
bad=0
if printf '%s\n' "${FILES[@]}" | grep -E "$DATA"; then echo "DỪNG: có tệp dữ liệu ở trên"; bad=1; fi

# 2. Quét nội dung (các tệp văn bản).
scan() {  # $1 = tên phép kiểm, $2 = tệp mẫu (grep -F -f) hoặc rỗng, $3 = biểu thức (grep -E) nếu không có tệp mẫu
  local hits
  if [ -n "$2" ]; then hits=$(grep -I -n -F -f "$2" -- "${FILES[@]}" 2>/dev/null || true)
  else hits=$(grep -I -n -E -- "$3" "${FILES[@]}" 2>/dev/null || true); fi
  if [ -n "$hits" ]; then echo "DỪNG ($1):"; echo "$hits" | cut -c1-200 | head -20; bad=1; fi
}
tmp="$(git rev-parse --git-dir)/publish-tmp.$$"  # inside .git: a path git itself can open on Windows and in WSL alike
mkdir -p "$tmp"
trap 'rm -rf "$tmp"' EXIT
if [ -f "$HACK/docs/task-atlas.md" ]; then
  grep -oE '^\|\s*[A-D]\s*\|\s*`[^`]+`' "$HACK/docs/task-atlas.md" | grep -oE '`[^`]+`' | tr -d '`' | sort -u > "$tmp/ids"
  [ -s "$tmp/ids" ] && scan "tên bài thật" "$tmp/ids" ""
else
  echo "Cảnh báo: không thấy $HACK/docs/task-atlas.md, bỏ qua phép kiểm tên bài"
fi
if [ -f team-harnesses/members.json ]; then
  PYBIN=""  # the Windows "python3" can be a store shortcut that only prints a message: use one that runs
  for c in python3 python; do if "$c" -c 1 >/dev/null 2>&1; then PYBIN="$c"; break; fi; done
  [ -n "$PYBIN" ] || { echo "DỪNG: cần Python để đọc members.json"; exit 1; }
  # the first member is the repo owner, whose name is public anyway
  PYTHONIOENCODING=utf-8 "$PYBIN" -c 'import json,sys; m=json.load(open(sys.argv[1],encoding="utf-8")).get("members") or []; print("\n".join(str(x.get("name") or "") for x in m[1:] if len(str(x.get("name") or ""))>=3))' team-harnesses/members.json > "$tmp/names"
  [ -s "$tmp/names" ] && scan "tên thành viên" "$tmp/names" ""
fi
scan "khóa hay token" "" 'AIza[0-9A-Za-z_-]{20,}|sk-(ant-)?[A-Za-z0-9_-]{20,}|(ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----'
scan "đường dẫn người dùng" "" '[A-Za-z]:\\\\Users\\\\[A-Za-z]|/(mnt/)?c/Users/[A-Za-z]|/home/[a-z]+/'
[ "$bad" = 0 ] || { echo "Không đẩy. Sửa các chỗ trên rồi chạy lại."; exit 2; }
echo "Kiểm xong: ${#FILES[@]} tệp, 0 vi phạm."
if [ -n "${DRY_RUN:-}" ]; then printf '%s\n' "${FILES[@]}"; exit 0; fi

# 3. Dựng commit từ đúng danh sách tệp, nối vào nhánh main của repo công khai (nếu đã có), rồi đẩy.
export GIT_INDEX_FILE="$tmp/index"
git add -f -- "${FILES[@]}"
tree=$(git write-tree)
unset GIT_INDEX_FILE
parent=""
if git ls-remote --exit-code "$PUBLIC_URL" refs/heads/main >/dev/null 2>&1; then
  git fetch -q "$PUBLIC_URL" main
  parent=$(git rev-parse FETCH_HEAD)
  if [ "$(git rev-parse "$parent^{tree}")" = "$tree" ]; then echo "Repo công khai đã giống bản này, không có gì để đẩy."; exit 0; fi
fi
commit=$(printf '%s\n' "$MSG" | git commit-tree "$tree" ${parent:+-p "$parent"})
git push "$PUBLIC_URL" "$commit:refs/heads/main"
echo "Đã đẩy $commit lên $PUBLIC_URL (main)."
