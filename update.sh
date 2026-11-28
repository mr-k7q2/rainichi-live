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
for i in 1 2 3 4; do git -c push.negotiate=true push -u origin HEAD:main && break || sleep $((2**i)); done
