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
from common import JA_CHARS, key  # noqa: E402
from sources import SOURCES  # noqa: E402
from thumbs import attach  # noqa: E402
from rules import box_of, forced, venue_alias  # noqa: E402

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


DROP_MIN, DROP_RATIO = 10, 0.5  # 前回10件以上あった情報源が半分未満になったら、取得の失敗とみなす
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
                # 公演ページが何件も読めなかったときなど、一部だけ取れた結果で前回分を上書きしない。
                # 比べるのは前回分のうちまだ過ぎていない公演（日が過ぎて減った分は数えない）
                today = datetime.now(JST).date().isoformat()
                prev_live = sum(1 for e in (prev["events"] if prev else []) if str(e.get("date", "")) >= today)
                if prev_live >= DROP_MIN and len(evs) < prev_live * DROP_RATIO:
                    raise RuntimeError(f"{len(evs)}件に急に減った（前回のうちこれからの公演 {prev_live} 件）。"
                                       "一部しか取れなかった可能性")
                now = datetime.now(JST).isoformat(timespec="seconds")
                with open(raw_path, "w", encoding="utf-8") as f:
                    json.dump({"ok": True, "fetched_at": now, "events": evs}, f, ensure_ascii=False, indent=0)
                st.update(ok=True, count=len(evs), fetched_at=now, seconds=secs)
                if src.get("received"):
                    # 人が渡したデータ（手動エントリ）は、毎朝読み直しても中身は受け取った日のまま
                    got = src["received"]()
                    st.update(fetched_at=got, note=f"{got[5:7].lstrip('0')}/{got[8:10].lstrip('0')} に受け取った分（自動では確かめていない）" if got else None)
            except Exception as e:  # noqa: BLE001
                traceback.print_exception(e)
                evs = prev["events"] if prev else []
                st.update(ok=False, count=len(evs), fetched_at=prev.get("fetched_at") if prev else None,
                          error=str(e)[:300], note="取得に失敗。前回分を表示中" if evs else "取得に失敗")
        print(f"{'OK ' if st['ok'] else 'NG '} {sid:14s} {st['count']:4d}件 {st.get('error', '')}", flush=True)
        events += [dict(e, _src=sid) for e in evs]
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
    if len(ka) >= 3 and len(kb) >= 3 and (ka in kb or kb in ka):
        return True
    return same_by_venue(a, b)


def same_by_venue(a, b):
    """「ブルーノ・マーズ」と「Bruno Mars」のように、片方がカタカナ・片方が英字で書かれた同じ公演。
    名前では比べられないので、同じ日・同じ会場で、書き方（かな／英字）が違う単独公演ならまとめる。
    フェスは同じ会場に別のアーティストが出るので対象外。"""
    if a["date"] != b["date"] or "フェス" in (a.get("kind"), b.get("kind")):
        return False
    va, vb = key(a.get("venue") or ""), key(b.get("venue") or "")
    if len(va) < 3 or va != vb:
        return False
    return bool(JA_CHARS.search(a["artist"])) != bool(JA_CHARS.search(b["artist"]))


def merge(events):
    out = []
    for e in events:
        for m in out:
            if same(m, e):
                if JA_CHARS.search(m["artist"]) and not JA_CHARS.search(e["artist"]):
                    # 名前は英字の表記にそろえ（同じアーティストのほかの公演と同じ名前にする）、カタカナは検索用に残す
                    m["artist_kana"], m["artist"] = m["artist"], e["artist"]
                elif JA_CHARS.search(e["artist"]) and not JA_CHARS.search(m["artist"]) and not m.get("artist_kana"):
                    m["artist_kana"] = e["artist"]
                if e.get("_src") and e["_src"] not in m["_srcs"]:
                    m["_srcs"].append(e["_src"])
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
            e = dict(e, tickets=list(e["tickets"]), sources=list(e["sources"]), _srcs=[e["_src"]] if e.get("_src") else [])
            e["links"] = [{"label": e["sources"][0], "url": e["url"]}] if e.get("url") else []
            out.append(e)
    out.sort(key=lambda e: (e["date"], e["start"] or e["open"] or "99:99", key(e["artist"])))
    return out


def unify_venues(events):
    """同じ会場の書き方をそろえる。人が決めた別名（rules.VENUE_ALIAS）→ 空白・記号だけ違う書き方は、いちばん多い書き方に。"""
    for e in events:
        if e.get("venue"):
            e["venue"] = venue_alias(e["venue"])
    spell = {}
    for e in events:
        if e.get("venue"):
            c = spell.setdefault(key(e["venue"]), {})
            c[e["venue"]] = c.get(e["venue"], 0) + 1
    for e in events:
        if e.get("venue"):
            c = spell[key(e["venue"])]
            e["venue"] = max(c, key=lambda v: (c[v], v))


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
    unify_venues(merged)
    # 情報源の表の「掲載」は、実際にページに載った公演の数（判定で落とした分や、前回分の過ぎた公演は数えない）
    shown = {}
    for e in merged:
        for sid in e.pop("_srcs", []):
            shown[sid] = shown.get(sid, 0) + 1
        e.pop("_src", None)
        e["box"] = box_of(e.get("venue"))
    for st in status:
        st["count"] = shown.get(st["id"], 0)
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
