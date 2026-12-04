"""公演の画像（会場・プロモーターの公式ページが使っているもの）から小さいサムネイルを作る。

- 元画像は数百KB〜数MBあることがあるので、スマホで重くならないよう幅240pxまでの WebP にして
  docs/thumbs/ に置く。一度作ったものは作り直さない（同じ画像URLなら同じファイル名）。
- 取れなかった画像は付けない。使われなくなったサムネイルは消す。
"""
import hashlib
import io
import os
import time

from PIL import Image

from common import fetch_bytes

ROOT = os.path.join(os.path.dirname(__file__), "..")
DIR = os.path.join(ROOT, "docs", "thumbs")
SIZE = (240, 320)  # 表示は最大120px幅。2倍の画面でもにじまない大きさ
BUDGET_SEC = 4 * 60  # 1回の更新で画像取得に使う時間の上限（残りは次回）。更新全体を15分に収めるため


def name_for(url):
    return hashlib.sha1(url.encode()).hexdigest()[:16] + ".webp"


def make(url, path):
    raw = fetch_bytes(url)
    im = Image.open(io.BytesIO(raw))
    im.draft("RGB", (SIZE[0] * 2, SIZE[1] * 2))  # 大きいJPEGは読み込み時に縮める
    im = im.convert("RGB")
    im.thumbnail(SIZE, Image.LANCZOS)
    im.save(path, "WEBP", quality=72, method=6)


def attach(events):
    """各公演に thumb（docs からの相対パス）を付け、image（元URL）は外す。件数の内訳を返す。"""
    os.makedirs(DIR, exist_ok=True)
    t0 = time.time()
    used, made, failed = set(), 0, 0
    for e in events:
        url = e.pop("image", None)
        if not url:
            continue
        fn = name_for(url)
        path = os.path.join(DIR, fn)
        if not os.path.exists(path):
            if time.time() - t0 > BUDGET_SEC:
                continue
            try:
                make(url, path)
                made += 1
            except Exception as ex:  # noqa: BLE001
                failed += 1
                print(f"画像NG {url[:90]} {str(ex)[:80]}", flush=True)
                if os.path.exists(path):
                    os.remove(path)
                continue
        used.add(fn)
        e["thumb"] = "thumbs/" + fn
    for fn in os.listdir(DIR):
        if fn.endswith(".webp") and fn not in used:
            os.remove(os.path.join(DIR, fn))
    print(f"サムネイル：{len(used)}件（新しく作った {made}、失敗 {failed}）", flush=True)
