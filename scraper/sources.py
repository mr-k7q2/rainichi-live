"""情報源ごとの読み取り。各関数は common.event() の辞書のリストを返す。

どの情報源も「一覧（カレンダーなど）で日付と公演ページを集める → 公演ページを1回だけ読み、
海外アーティストの来日公演か（is_overseas）を確かめ、会場・時刻・チケットのリンクを取る」の流れ。
"""
import json
import re
import urllib.parse
from datetime import date

from bs4 import BeautifulSoup

from common import event, fetch, is_overseas, months_ahead, norm, open_start

MONTHS = 12  # 何か月先まで見るか

TICKET_HOSTS = [
    ("eplus.jp", "e+"), ("pia.jp", "チケットぴあ"), ("l-tike.com", "ローソンチケット"),
    ("ticket.rakuten.co.jp", "楽天チケット"), ("tixplus.jp", "チケプラ"), ("cnplayguide.com", "CNプレイガイド"),
    ("tickets.kyodotokyo.com", "キョードー東京"), ("ticket.udo.jp", "ウドー"), ("zaiko.io", "ZAIKO"),
    ("ticketdive", "TicketDive"), ("livepocket.jp", "LivePocket"), ("ticketvillage", "チケットヴィレッジ"),
]

_page_cache = {}


def soup(html):
    return BeautifulSoup(html, "lxml")


def page(url, **kw):
    """公演ページは1回の巡回で1度だけ読む（同じページに複数日程が載るため）。"""
    if url not in _page_cache:
        _page_cache[url] = fetch(url, **kw)
    return _page_cache[url]


def try_page(url, host, **kw):
    """許可したサイト内の公演ページだけ読む。1ページの失敗で情報源全体を止めない。"""
    if urllib.parse.urlparse(url).netloc != host:
        return None
    try:
        return soup(page(url, **kw))
    except Exception as e:  # noqa: BLE001
        print(f"   公演ページを読めなかった: {url} {e}", flush=True)
        return None


# サイト共通の画像（ロゴ・SNS用の既定画像・ボタン類）は公演のフライヤーではない
NOT_FLYER = re.compile(r"logo|icon|/assets/|image_og|og_?image|default|no_?image|noimage|dummy|spacer|banner|"
                       r"sns|twitter|facebook|insta|youtube|eplus|pia|lawson|ticket|btn|button|arrow|gopagetop", re.I)


def page_image(s, base):
    """公演ページが自分で載せているフライヤー（キービジュアル）の URL。無ければ None。
    og:image → 本文中の大きめの画像（アップロード・flyer・key と付くもの）の順に探す。"""
    if s is None:
        return None
    cands = []
    for prop in ("og:image", "twitter:image"):
        m = s.find("meta", attrs={"property": prop}) or s.find("meta", attrs={"name": prop})
        if m and m.get("content"):
            cands.append(m["content"])
    for img in s.find_all("img"):
        src = img.get("data-src") or img.get("src") or ""
        if re.search(r"uploads/|flyer|/key|front|visual|/tour/", src, re.I):
            cands.append(src)
    for c in cands:
        u = urllib.parse.urljoin(base, c.strip())
        if u.startswith(("https://", "http://")) and not NOT_FLYER.search(urllib.parse.urlparse(u).path):
            return u
    return None


def head_text(s):
    """ページの題名（<title>・og:title・h1）。特設ページでは「来日公演公式」などがここにだけ書かれていることがある。"""
    parts = [s.title.get_text(" ") if s.title else ""]
    m = s.find("meta", attrs={"property": "og:title"})
    parts.append(m.get("content", "") if m else "")
    h1 = s.find("h1")
    parts.append(h1.get_text(" ") if h1 else "")
    return norm(" ".join(parts))


def text_lines(s):
    for x in s(["script", "style", "noscript"]):
        x.decompose()
    root = s.find("main") or s.body or s
    return [norm(t) for t in root.get_text("\n").split("\n") if norm(t)]


def ticket_links(s, base):
    out, seen = [], set()
    for a in s.select("a[href]"):
        u = urllib.parse.urljoin(base, a["href"].strip())
        host = urllib.parse.urlparse(u).netloc
        for h, label in TICKET_HOSTS:
            if h in host and u not in seen:
                seen.add(u)
                out.append({"label": label, "url": u})
    # 同じ販売サイトは最初の1つだけ
    first, labels = [], set()
    for t in out:
        if t["label"] not in labels:
            labels.add(t["label"])
            first.append(t)
    return first[:4]


WEEKDAY = r"[（(]\s*[月火水木金土日祝・振休/\s]+\s*[)）]|\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\.?\b|[月火水木金土日]曜日?"
STOP = re.compile(r"\s*(OPEN|開場|開演|START|当日券|SOLD|完売|発売|受付|※|一般|チケット|公演の|\d{1,2}:\d{2}|〒|大阪府|東京都|愛知県)", re.I)


def find_show(lines, d):
    """公演ページの文から、その日付の会場と開場・開演を探す。見つからなければ (None, None, None)。"""
    joined = " | ".join(lines)
    pat = re.compile(rf"{d.year}\s*[./年]\s*(?:\|\s*)?0?{d.month}\s*[./月]\s*0?{d.day}(?!\d)\s*日?")
    best = None
    for m in pat.finditer(joined):
        rest = joined[m.end():m.end() + 500]
        o, s = open_start(rest[:350])
        score = 2 if (o or s) else 0
        if best is None or score > best[0]:
            best = (score, rest, o, s)
        if score == 2:
            break
    if not best:
        return None, None, None
    _, rest, o, s = best
    r = rest
    for _ in range(4):  # 曜日や「/12.2(水)」のような続きの日付を前から取り除く
        r = re.sub(r"^[\s|]*(" + WEEKDAY + r"|[/・,、～~-]\s*\d{1,2}[./月]\d{1,2}日?)?[\s|]*", "", r)
    venue = r.split("|")[0]
    venue = STOP.split(venue)[0].strip(" -–:：|")
    if len(venue) < 2 or len(venue) > 60:
        venue = None
    return venue, o, s


STATUS_RX = [(re.compile(r"中止"), "公演中止"), (re.compile(r"延期"), "公演延期"),
             (re.compile(r"sold\s*out|完売", re.I), "SOLD OUT")]


def status_of(text):
    for rx, label in STATUS_RX:
        if rx.search(text or ""):
            return label
    return None


FES_RX = re.compile(r"\bfes\b|fest\b|festival|フェス|\bsonic\b|ソニック|rock in japan", re.I)


# ---------------------------------------------------------------- クリエイティブマン
def creativeman():
    base = "https://www.creativeman.co.jp"
    rows = []
    for y, m in months_ahead(MONTHS):
        s = soup(fetch(f"{base}/event/?cmy={y}&cmm={m}"))
        cur = s.select_one(".p-calendarNav__monthNum")
        if cur and norm(cur.get_text()) != f"{y}.{m:02d}" and norm(cur.get_text()) != f"{y}.{m}":
            continue  # その月のページが無く、別の月が出た
        for td in s.select("td.p-calendar__cell"):
            lab = td.select_one(".p-calendar__label")
            if not lab or not lab.get_text(strip=True).isdigit():
                continue
            day = int(lab.get_text(strip=True))
            for live in td.select(".p-calendar__live"):
                a = live.find("a", href=True)
                if not a:
                    continue
                area = a.select_one(".p-calendar__areaLabel")
                label = norm(area.get_text()) if area else None
                if area:
                    area.extract()
                artist = norm(a.get_text(" "))
                st = live.select_one(".p-text-label")
                rows.append((date(y, m, day), label, artist, urllib.parse.urljoin(base, a["href"]),
                             norm(st.get_text()) if st else ""))
    out = []
    for d, label, artist, url, st in rows:
        s = try_page(url, "www.creativeman.co.jp")  # 外部のフェスサイトなどは読まない
        if s is None:
            continue
        tickets = ticket_links(s, url)
        image = page_image(s, url)
        head = head_text(s)
        lines = text_lines(s)
        body = head + " " + " ".join(lines)
        if not is_overseas(body, artist):
            continue
        venue, o, stt = find_show(lines, d)
        h1 = s.select_one(".p-jumbotron__title")
        title = norm(h1.get_text(" ")) if h1 else ""
        if title.lower().startswith(artist.lower()):
            title = title[len(artist):].strip(" -–:：")  # 見出しの先頭のアーティスト名は繰り返さない
        title = title or None
        kind = "フェス" if FES_RX.search(artist) else "単独"
        out.append(event("クリエイティブマン", d, artist, venue=venue, label=label, title=title,
                         open_=o, start=stt, status=status_of(st), url=url, tickets=tickets, kind=kind,
                         image=image))
    # 会場が読めなかった日は、同じ公演ページ・同じ都市の別の日の会場で埋める（連日公演の2日目など）
    for e in out:
        if not e["venue"]:
            sib = next((x for x in out if x["url"] == e["url"] and x["city"] == e["city"] and x["venue"]), None)
            if sib:
                e["venue"] = sib["venue"]
    return out


# ---------------------------------------------------------------- スマッシュ
def smash():
    base = "https://smash-jpn.com"
    rows = []
    for y, m in months_ahead(MONTHS):
        s = soup(fetch(f"{base}/calendar/?year={y}&month={m}"))
        for td in s.select(".cal td"):
            dp = td.select_one("p.day")
            if not dp:
                continue
            day = re.search(r"(\d+)\s*$", dp.get_text(" ", strip=True))
            if not day:
                continue
            for li in td.select("li"):
                a = li.find("a", href=True)
                sp = li.find("span")
                if not a or not sp:
                    continue
                info = sp.get_text("\n")
                venue = re.search(r"会場[:：]\s*(.+)", info)
                o, st = open_start(info.replace("開場:", "OPEN ").replace("開演:", "START "))
                rows.append(dict(d=date(y, m, int(day.group(1))), artist=norm(a.get_text()),
                                 url=urllib.parse.urljoin(base + "/calendar/", a["href"]),
                                 venue=norm(venue.group(1)) if venue else None, open=o, start=st,
                                 status=status_of(info)))
    out = []
    for r in rows:
        s = try_page(r["url"], "smash-jpn.com")
        if s is None:
            continue
        image = page_image(s, r["url"])
        head = head_text(s)
        lines = text_lines(s)
        if not is_overseas(head + " " + " ".join(lines), r["artist"]):
            continue
        # 公演ページの「大阪 / 2027/01/13 (Wed) 会場」から都市の札を取る
        label = None
        ds = f"{r['d'].year}/{r['d'].month:02d}/{r['d'].day:02d}"
        for i, ln in enumerate(lines):
            if ln.startswith(ds) and i > 0 and len(lines[i - 1]) <= 6:
                label = lines[i - 1]
                break
        out.append(event("スマッシュ", r["d"], r["artist"], venue=r["venue"], label=label,
                         open_=r["open"], start=r["start"], status=r["status"], url=r["url"],
                         tickets=ticket_links(s, r["url"]), kind="フェス" if FES_RX.search(r["artist"]) else "単独",
                         image=image))
    return out


# ---------------------------------------------------------------- キョードー東京
def kyodo_tokyo():
    data = json.loads(fetch("https://kyodotokyo.com/data/ticketData.asp"))
    out = []
    for a in data.get("articles", []):
        if a.get("categoryId") not in ("concert", "classic"):
            continue
        artist = norm(a.get("titleCompact") or a.get("title"))
        title = norm(a.get("title"))
        if not is_overseas(f"{title} {' '.join(a.get('keyword') or [])}", artist, allow_en=True):
            continue
        start, end = (a.get("eventStartAt") or "")[:10], (a.get("eventEndAt") or "")[:10]
        if not start:
            continue
        if start != end and a.get("isPeriodEvent"):
            continue  # 期間開催の催し（展示など）は日ごとの公演にできない
        st = {"sold-out": "SOLD OUT"}.get(a.get("statusId")) or status_of(title)
        link = a.get("linkUrl")
        image = next((urllib.parse.urljoin("https://kyodotokyo.com/", v) for k, v in a.items()
                      if isinstance(v, str) and re.search(r"image|img|thumb|visual|photo", k, re.I)
                      and re.search(r"\.(jpe?g|png|webp|gif)(\?|$)", v, re.I) and not NOT_FLYER.search(v)), None)
        out.append(event("キョードー東京", start, artist, venue=a.get("venue"), title=title, status=st,
                         url=link, tickets=[{"label": "キョードー東京", "url": link}] if link else [],
                         kind="フェス" if FES_RX.search(title) else "単独", image=image))
    return out


# ---------------------------------------------------------------- キョードー西日本
def kyodo_west():
    base = "https://www.kyodo-west.co.jp/"
    today = date.today()
    rows = []
    for y, m in months_ahead(MONTHS):
        s = soup(fetch(f"{base}schedule.php?type=L&m={m}", encoding="cp932"))
        for dd in s.select("dd._big_image"):
            dt = dd.find_previous_sibling("dt")
            place, title = dd.select_one(".place"), dd.select_one(".title")
            if not (dt and place and title):
                continue
            day = re.match(r"\d+", dt.get_text(strip=True))
            if not day:
                continue
            yy = y if (y, m) >= (today.year, today.month) else y + 1
            o, st = open_start(dd.select_one(".opening").get_text() if dd.select_one(".opening") else "")
            a = dd.select_one("a[href]")
            href = urllib.parse.urljoin(base, a["href"]) if a and "artist_page" in a.get("href", "") else None
            rel = norm(dd.select_one(".release").get_text(" ")) if dd.select_one(".release") else ""
            im = dd.select_one("img[src]")
            img = urllib.parse.urljoin(base, im.get("data-src") or im["src"]) if im else None
            if img and NOT_FLYER.search(urllib.parse.urlparse(img).path):
                img = None
            rows.append(dict(d=date(yy, m, int(day.group())), artist=norm(title.get_text()),
                             venue=norm(place.get_text()), open=o, start=st, url=href, status=status_of(rel), image=img))
    out = []
    for r in rows:
        text = r["artist"]
        if r["url"]:
            # 読む回数を減らすため、ひらがな・漢字の入った公演名（日本のアーティストがほとんど）は読まない。
            # 「ブルーノ・マーズ」のようにカタカナだけの名前は海外アーティストのことが多いので読む。
            if re.search(r"[぀-ゟ一-鿿]", r["artist"]) and not is_overseas(r["artist"]):
                continue
            ps = try_page(r["url"], "www.kyodo-west.co.jp", encoding="cp932")
            if ps is not None:
                r["image"] = r["image"] or page_image(ps, r["url"])
                text = " ".join(text_lines(ps))
        xref = not is_overseas(text, r["artist"])
        if xref and re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", r["artist"]):
            continue  # 日本語の名前で、ページにも来日の記述が無いものは載せない
        out.append(event("キョードー西日本", r["d"], r["artist"], venue=r["venue"], open_=r["open"], start=r["start"],
                         status=r["status"], url=r["url"] or base + "schedule.php", text_for_place=text,
                         kind="フェス" if FES_RX.search(r["artist"]) else "単独", image=r["image"]))
        # ページに「来日」などの記述が無いものは、ほかのプロモーターが来日公演として載せている
        # アーティストのときだけ載せる（build.py で照合）
        out[-1]["needs_xref"] = xref
    return out


# ---------------------------------------------------------------- プランクトン
def plankton():
    base = "https://www.plankton.co.jp/"
    s = soup(fetch(base + "schedule.html", encoding="utf-8"))
    out = []
    today = date.today()
    for sec in s.select("section.content"):
        h = sec.select_one("h3")
        if not h or "来日" not in h.get_text():
            continue
        y = int(re.search(r"(20\d\d)", h.get_text()).group(1))
        for a in sec.find_all("a", href=True):
            name = norm(a.get_text(" "))
            if not name:
                continue
            artist = re.sub(r"\s*(来日公演)?\s*20\d\d\b", "", name).strip() or name
            url = urllib.parse.urljoin(base, a["href"])
            # a の後ろ、次の a までの文を日程として読む
            buf = []
            for sib in a.next_siblings:
                if getattr(sib, "name", None) == "a":
                    break
                buf.append(sib.get_text("\n") if hasattr(sib, "get_text") else str(sib))
            text = "\n".join(buf)
            perf = re.search(r"出演[:：]\s*(.+)", text)
            image = None
            for ln in text.split("\n"):
                if "関連企画" in ln:
                    break
                m = re.match(r"\s*(\d{1,2})/(\d{1,2})\s*[（(][^)）]*[)）]\s*(\S+?)[・\s　]+(.+)", norm(ln))
                if not m:
                    continue
                d = date(y, int(m.group(1)), int(m.group(2)))
                if d < today:
                    continue
                if image is None:
                    image = page_image(try_page(url, "www.plankton.co.jp", encoding="utf-8"), url) or ""
                out.append(event("プランクトン", d, artist, venue=m.group(4).strip(), label=m.group(3),
                                 title=("出演：" + norm(perf.group(1))) if perf else None, url=url,
                                 kind="フェス" if perf and "、" in perf.group(1) else "単独", image=image or None))
    return out


SOURCES = [
    {"id": "creativeman", "name": "クリエイティブマン", "url": "https://www.creativeman.co.jp/event/", "fn": creativeman},
    {"id": "smash", "name": "スマッシュ", "url": "https://smash-jpn.com/calendar/", "fn": smash},
    {"id": "kyodo-tokyo", "name": "キョードー東京", "url": "https://kyodotokyo.com/schedule/", "fn": kyodo_tokyo},
    {"id": "kyodo-west", "name": "キョードー西日本", "url": "https://www.kyodo-west.co.jp/schedule.php", "fn": kyodo_west},
    {"id": "plankton", "name": "プランクトン", "url": "https://www.plankton.co.jp/schedule.html", "fn": plankton},
]
