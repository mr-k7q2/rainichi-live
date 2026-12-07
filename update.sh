#!/usr/bin/env bash
# 毎日の更新：テスト → 取得 → 件数チェック → 変化があればコミットして push（GitHub Pages が自動で表示を更新）
set -euo pipefail
cd "$(dirname "$0")"
python3 -m pip install -q beautifulsoup4 lxml pytest pillow >/dev/null 2>&1 || true
python3 -m pytest -q tests
python3 scraper/build.py
python3 - <<'PY'
import json, sys
d = json.load(open("docs/data/events.json", encoding="utf-8"))
ok = sum(s["ok"] for s in d["sources"])
print(f"events={len(d['events'])} sources_ok={ok}/{len(d['sources'])}")
for s in d["sources"]:
    if not s["ok"]:
        print(f"  NG {s['name']}: {s.get('error', '')[:200]}")
if len(d["events"]) < 20:
    sys.exit("公演が20件未満。異常とみなして送らない")
PY
git add -A docs/data docs/thumbs state
if git diff --cached --quiet; then
  echo "変化なし"
  exit 0
fi
git -c user.name="rainichi-live-bot" -c user.email="noreply@anthropic.com" commit -qm "データ更新 $(TZ=Asia/Tokyo date '+%Y-%m-%d %H:%M')"
# 4回まで送り直す。main が先に進んでいたら（手で入れた変更など）その上に載せ直してから送る。
# 全部失敗したら失敗として終える（以前は失敗しても「成功」で終わり、サイトが古いままでも気づけなかった）
pushed=0
for i in 1 2 3 4; do
  if git -c push.negotiate=true push -u origin HEAD:main; then pushed=1; break; fi
  sleep $((2**i))
  git fetch -q origin main && git -c user.name="rainichi-live-bot" -c user.email="noreply@anthropic.com" rebase -q origin/main || git rebase --abort 2>/dev/null || true
done
if [ "$pushed" != 1 ]; then
  echo "push に4回失敗。サイトは更新されていない" >&2
  exit 1
fi
