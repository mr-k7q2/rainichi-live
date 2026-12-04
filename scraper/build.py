"""全情報源を巡回して docs/data/events.json を作る。

使い方: python3 scraper/build.py [--only creativeman,smash]
- 情報源ごとの結果は state/raw/<id>.json に残す。
- ある情報源が失敗した（または急に0件になった）ときは、前回の結果をそのまま使い、
  画面に「前回分を表示中」と出す。
"""
import argparse
import json
import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(__file__))
from common import key  # noqa: E402
from sources import SOURCES  # noqa: E402
from thumbs import attach  # noqa: E402
from rules import box_of, forced  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
DATA = os.path.join(ROOT, "docs", "data")
RAW = os.path.join(ROOT, "state", "raw")
JST = timezone(timedelta(hours=9))


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


SOURCE_DEADLINE = 9 * 60  # 取得に使う時間の上限（画像は thumbs.BUDGET_SEC で別に4分。全体を15分に収める）
TIMED_OUT = False


def _timed(fn):
    t0 = time.time()
    try:
        return fn(), None, round(time.time() - t0)
    except Exception as e:  # noqa: BLE001
        return None, e, round(time.time() - t0)


def run_sources(only=None):
    os.makedirs(RAW, exist_ok=True)
    status, events = [], []
    # 情報源はサイトが別々なので並行して取る（順番に取ると15分の制限を超えるため）。
    # 同じサイトへの間隔（common.DELAY_SEC）はサイトごとに守られる。結果は SOURCES の順に処理する。
    todo = [src for src in SOURCES if not (only and src["id"] not in only)]
    # 1つのサイトが遅くても全体を止めないよう、SOURCE_DEADLINE 秒で打ち切り、その情報源は前回分を使う
    results = {}
    pool = ThreadPoolExecutor(max_workers=len(todo) or 1)
    futs = {src["id"]: pool.submit(_timed, src["fn"]) for src in todo}
    end = time.time() + SOURCE_DEADLINE
    for sid, fut in futs.items():
        try:
            results[sid] = fut.result(timeout=max(1, end - time.time()))
        except FutureTimeout:
            global TIMED_OUT
            TIMED_OUT = True
            results[sid] = (None, TimeoutError(f"{SOURCE_DEADLINE // 60}分で終わらなかったので打ち切り"), SOURCE_DEADLINE)
    pool.shutdown(wait=False, cancel_futures=True)
    for src in SOURCES:
        sid = src["id"]
        raw_path = os.path.join(RAW, f"{sid}.json")
        prev = load(raw_path, None)
        st = {"id": sid, "name": src["name"], "url": src["url"]}
        if only and sid not in only:
            evs = prev["events"] if prev else []
            st.update(ok=prev.get("ok", False) if prev else False, count=len(evs),
                      fetched_at=prev.get("fetched_at") if prev else None, note=prev.get("note") if prev else None)
        else:
            evs, err, secs = results[sid]
            try:
                if err:
                    raise err
                prev_n = len(prev["events"]) if prev else 0
                if len(evs) == 0 and prev_n >= 5:
                    raise RuntimeError(f"0件になった（前回 {prev_n} 件）。サイトの作りが変わった可能性")
                now = datetime.now(JST).isoformat(timespec="seconds")
                with open(raw_path, "w", encoding="utf-8") as f:
                    json.dump({"ok": True, "fetched_at": now, "events": evs}, f, ensure_ascii=False, indent=0)
                st.update(ok=True, count=len(evs), fetched_at=now, seconds=secs)
            except Exception as e:  # noqa: BLE001
                traceback.print_exception(e)
                evs = prev["events"] if prev else []
                st.update(ok=False, count=len(evs), fetched_at=prev.get("fetched_at") if prev else None,
                          error=str(e)[:300], note="取得に失敗。前回分を表示中" if evs else "取得に失敗")
        print(f"{'OK ' if st['ok'] else 'NG '} {sid:14s} {st['count']:4d}件 {st.get('error', '')}", flush=True)
        events += evs
        if not st["ok"] and prev is None:
            continue  # 一度も取れていない情報源（許可待ちのサイトなど）は一覧に出さない
        status.append(st)
    return events, status


def cross_check(events):
    """ページに来日の記述が無い公演（needs_xref）は、ほかの情報源が来日公演として載せている
    アーティストと名前が一致するときだけ残す。"""
    known = {key(e["artist"]) for e in events if not e.get("needs_xref")}
    out = []
    for e in events:
        f = forced(e["artist"])  # 人が決めた包含・除外リストを優先
        if e.pop("needs_xref", False) and key(e["artist"]) not in known and f != "include":
            continue
        if f == "exclude":
            continue
        out.append(e)
    return out


def drop_shared_images(events):
    """3組以上のアーティストで同じ画像になっているものは、サイト共通の画像とみなして外す。"""
    who = {}
    for e in events:
        if e.get("image"):
            who.setdefault(e["image"], set()).add(key(e["artist"]))
    for e in events:
        if e.get("image") and len(who[e["image"]]) >= 3:
            e["image"] = None
    return events


def same(a, b):
    """同じ日・同じ都市で、アーティスト名が同じ（片方がもう片方を含む）なら同じ公演。"""
    if a["date"] != b["date"]:
        return False
    if a.get("city") and b.get("city") and a["city"] != b["city"]:
        return False
    ka, kb = key(a["artist"]), key(b["artist"])
    return len(ka) >= 3 and len(kb) >= 3 and (ka in kb or kb in ka)


def merge(events):
    out = []
    for e in events:
        for m in out:
            if same(m, e):
                for f in ("venue", "city", "pref", "region", "code", "open", "start", "title", "official", "image"):
                    if not m.get(f) and e.get(f):
                        m[f] = e[f]
                if e.get("status") and (not m.get("status") or "中止" in e["status"]):
                    m["status"] = e["status"]
                for t in e["tickets"]:
                    if t["url"] not in {x["url"] for x in m["tickets"]}:
                        m["tickets"].append(t)
                for s in e["sources"]:
                    if s not in m["sources"]:
                        m["sources"].append(s)
                        m["links"].append({"label": s, "url": e["url"]})
                if e["kind"] == "フェス":
                    m["kind"] = "フェス"
                break
        else:
            e = dict(e, tickets=list(e["tickets"]), sources=list(e["sources"]))
            e["links"] = [{"label": e["sources"][0], "url": e["url"]}] if e.get("url") else []
            out.append(e)
    out.sort(key=lambda e: (e["date"], e["start"] or e["open"] or "99:99", key(e["artist"])))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="カンマ区切りの情報源id。ほかは前回分を使う")
    args = ap.parse_args()
    only = set(args.only.split(",")) if args.only else None

    events, status = run_sources(only)
    today = datetime.now(JST).date().isoformat()
    events = [e for e in events if e["date"] >= today and e.get("artist")]
    events = cross_check(events)
    merged = merge(drop_shared_images(events))
    for e in merged:
        e["box"] = box_of(e.get("venue"))
    attach(merged)
    os.makedirs(DATA, exist_ok=True)
    out = {"generated_at": datetime.now(JST).isoformat(timespec="seconds"), "sources": status, "events": merged}
    with open(os.path.join(DATA, "events.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    ok = sum(1 for s in status if s["ok"])
    print(f"\n{len(merged)} 公演（{ok}/{len(status)} の情報源が成功） -> docs/data/events.json")
    if TIMED_OUT:
        sys.stdout.flush()
        os._exit(0)  # 打ち切った取得の処理がまだ動いていても待たずに終える


if __name__ == "__main__":
    main()
