"""情報源ごとの読み取り。各関数は common.event() の辞書のリストを返す。

どの情報源も「一覧（カレンダーなど）で日付と公演ページを集める → 公演ページを1回だけ読み、
海外アーティストの来日公演か（is_overseas）を確かめ、会場・時刻・チケットのリンクを取る」の流れ。
"""
import glob
import json
import os
import re
import urllib.parse
from datetime import date

from bs4 import BeautifulSoup

from common import JA_CHARS, event, fetch, is_overseas, months_ahead, norm, open_start
from rules import forced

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


# ---------------------------------------------------------------- 会場（ブルーノート系・ビルボードライブ）
# 会場のページには「来日」と書かれないことが多いので、名前の書き方と出演者の欄も使う。
#  載せない：名前の読み（「〇〇 presents」「featuring」より前）や、出演者欄の先頭（リーダー）に漢字・ひらがながある。
#           出演者の半分より多くが漢字・ひらがなで書かれている（日本の楽団にゲストが加わる公演など）。
#  載せる：ページに「来日」「〇〇出身」などがある（is_overseas）／読みが「チャーリー・ハンター」のように
#          カタカナを・でつないだ形／出演者欄の先頭が英字とカタカナの読みの組（ブルーノートの書き方）。
#  どれでもないもの（英字だけの名前など）は、ほかの情報源が来日公演として載せているときだけ載せる（needs_xref）。
KANJI_KANA = re.compile(r"[぀-ゟ一-鿿々〆]")
KATA_NAME = re.compile(r"[ァ-ヺー]{2,}[・＝=＆&][ァ-ヺー]{2,}")
LEAD_SPLIT = re.compile(r"\s(?:presents|featuring|feat\.|with|plays|×|\+)\s|[『「：:“\"]|\s-\s", re.I)


def strip_roles(t):
    return re.sub(r"[（(][^()（）]*[)）]|\[[^\]]*\]", " ", t or "")


def venue_overseas(reading, members, text, artist):
    """会場の公演を載せるか。'yes'（載せる）・'xref'（ほかの情報源で確認できたら載せる）・'no'。
    members は出演者欄の行のリスト（先頭がリーダー）。"""
    f = forced(artist)
    if f:
        return "yes" if f == "include" else "no"
    lead = LEAD_SPLIT.split(norm(reading))[0]
    if KANJI_KANA.search(lead) or KANJI_KANA.search(norm(artist)):
        return "no"
    ents = [norm(strip_roles(m)) for m in members if norm(strip_roles(m))]
    if ents and KANJI_KANA.search(ents[0]):
        return "no"
    if ents and sum(bool(KANJI_KANA.search(e)) for e in ents) * 2 > len(ents):
        return "no"
    if is_overseas(text, artist) or KATA_NAME.search(lead):
        return "yes"
    if ents and re.search(r"[A-Za-z]", ents[0]) and re.search(r"[ァ-ヺ]{2,}", ents[0]):
        return "yes"
    return "xref"


# 会場の公演名にはツアー名などが付いている（「HOLLY COLE : Swinging Christmas with Strings」）。
# 名前の欄には出演者だけを出し、公演名は副題に回す。
TOUR_TAIL = re.compile(r"\s+(?:(?:billboard live|japan|asia|world|farewell|anniversary)\s+)*tour(?:\s+20\d\d)?\s*$", re.I)


def split_show_name(name):
    """会場の公演名「HOLLY COLE : Swinging Christmas…」から、アーティスト名と公演タイトルを分ける。
    分けられないときは (name, None)。featuring / with special guest は出演者なので残す。"""
    n = name.strip()
    # 「Christmas Evening with EMMET COHEN」「"Be My Valentine" An Evening of Love Songs with BRENNA WHITAKER」
    m = re.match(r"^(?:[\"“].+?[\"”]\s*)?(?:(?:special|a)\s+)?(?:\w+\s+){0,6}?(?:evening|night|christmas)\s+(?:\w+\s+){0,4}?with\s+(.+)$", n, re.I)
    if m and not re.search(r"[a-z]", m.group(1)):
        return m.group(1).strip(), n
    # 「X : 公演名」「X:公演名」「X "公演名"」「X – 公演名」「X presents 公演名」
    m = re.match(r"^(.+?)\s*(?::|：|\s[–—-]\s|\s(?=[\"“])|\spresents\s)\s*(.+)$", n)
    if m and len(m.group(1)) >= 2:
        return m.group(1).strip(), n
    m = TOUR_TAIL.search(n)
    if m and m.start() >= 2:
        return n[:m.start()].strip(), n
    return n, None


def clean_title(t):
    t = re.sub(r"<br\s*/?>", " ", t or "", flags=re.I)
    return norm(BeautifulSoup(t, "lxml").get_text(" ")) if "<" in t or "&" in t else norm(t)


BN_VENUES = {"bluenote-tokyo": "ブルーノート東京", "cotton-club": "コットンクラブ", "bluenote-place": "ブルーノート・プレイス"}
BN_STATUS = {"sold_out": "SOLD OUT"}


def bn_members(s):
    """ブルーノート系の公演ページの出演者欄を行のリストで返す（ブルーノート東京は表、コットンクラブは .member_list）。"""
    box = s.select_one(".member_list")
    if box:
        parts = (norm(BeautifulSoup(x, "lxml").get_text(" ")) for x in re.split(r"<br\s*/?>", box.decode_contents(), flags=re.I))
        return [x for x in parts if x]
    for img in s.select("img[alt]"):
        if img["alt"].strip().upper() == "MEMBER":
            sec = img.find_parent(class_="infoSection")
            if sec:
                return [norm(tr.get_text(" ")) for tr in sec.select("tr") if norm(tr.get_text(" "))]
    return []


def bluenote_group(reserve, host, default_venue):
    """ブルーノート東京・コットンクラブの予約サイト。月のカレンダーから公演番号を集め、
    公演ごとの JSON（日程・時刻・売り切れ）と公演ページ（紹介文・出演者）を読む。"""
    base = f"https://{reserve}/reserve/schedule/"
    ids = []
    for y, m in months_ahead(MONTHS):
        for i in re.findall(r"exec/(\d+)", fetch(f"{base}move/{y}{m:02d}")):
            if i not in ids:
                ids.append(i)
    today = date.today().isoformat()
    out = []
    for i in ids:
        try:
            j = json.loads(fetch(f"{base}read_event_info/{i}"))
        except Exception as e:  # noqa: BLE001
            print(f"   公演情報を読めなかった: {i} {e}", flush=True)
            continue
        days = [d for d in j.get("schedule_list") or [] if d.get("date_iso", "") >= today]
        if not days:
            continue
        t = (j.get("basic_info") or {}).get("titles") or {}
        en, jp = clean_title(t.get("en_title")), clean_title(t.get("jp_title"))
        # 英語名と日本語名が入れ替わっている公演がある（「高岡早紀」が英語名の欄にあるなど）
        if KANJI_KANA.search(en) and not KANJI_KANA.search(jp):
            en, jp = jp, en
        artist = en or jp
        url = (j.get("links") or {}).get("detail_page_url") or None
        ps = try_page(url, host) if url else None
        text = " ".join(text_lines(ps)) if ps is not None else ""
        catch = norm((j.get("basic_info") or {}).get("catchphrase") or "")
        members = bn_members(ps) if ps is not None else []
        verdict = venue_overseas(jp, members, catch + " " + text, artist)
        if verdict == "no":
            continue
        thumb = (j.get("basic_info") or {}).get("thumbnail_url")
        image = urllib.parse.urljoin(f"https://{reserve}/", thumb) if thumb else None
        venue = BN_VENUES.get(j.get("venue_id"), default_venue)
        name, show = split_show_name(artist)
        for d in days:
            stages = d.get("stages") or []
            st0 = stages[0] if stages else {}
            o, s_ = open_start(f"open {st0.get('open_time', '')} start {st0.get('start_time', '')}")
            sold = stages and all(x.get("status") == "sold_out" for x in stages)
            out.append(event(default_venue, date.fromisoformat(d["date_iso"]), name, venue=venue,
                             title=show or (jp if jp and jp != artist else None), open_=o, start=s_,
                             status="SOLD OUT" if sold else None, url=url or f"{base}exec/{i}",
                             tickets=[{"label": "予約", "url": f"{base}exec/{i}"}], image=image))
            out[-1]["needs_xref"] = verdict == "xref"
            if show and jp:
                out[-1]["artist_kana"] = jp  # カタカナの読みでも検索できるように
    return out


def bluenote_tokyo():
    return bluenote_group("reserve.bluenote.co.jp", "www.bluenote.co.jp", "ブルーノート東京")


def cotton_club():
    return bluenote_group("reserve.cottonclubjapan.co.jp", "www.cottonclubjapan.co.jp", "コットンクラブ")


BB_VENUES = {"tokyo": "ビルボードライブ東京", "osaka": "ビルボードライブ大阪", "yokohama": "ビルボードライブ横浜"}


def bb_show(s):
    """ビルボードライブの公演ページから、読み・紹介文・出演者・日ごとの開場/開演を取る。"""
    h = s.select_one("hgroup")
    reading = norm(h.select_one("p").get_text(" ")) if h and h.select_one("p") else ""
    mem = s.select_one("[class*=memberText]")
    times = {}
    for dd in s.select("[class*=scheduleDate]"):
        m = re.match(r"\s*(\d{1,2})\.(\d{1,2})", dd.get_text(" "))
        item = dd.find_next_sibling()
        if m and item:
            times[(int(m.group(1)), int(m.group(2)))] = open_start(item.get_text(" "))
    ov = s.select_one("[class*=LiveDetailOverview_inner]") or s
    members = [norm(x.get("aria-label") or x.get_text(" ")) for x in mem.find_all("span", recursive=False)] if mem else []
    return reading, members, norm(ov.get_text(" "))[:3000], times


def billboard():
    base = "https://www.billboard-live.com"
    shows = {}
    for city in BB_VENUES:
        for y, m in months_ahead(MONTHS):
            try:
                s = soup(fetch(f"{base}/{city}/schedules?month={y}-{m:02d}-01"))
            except Exception as e:  # noqa: BLE001
                if not shows:
                    raise  # 最初の一覧から読めないときはサイトに届いていない。残りの月は試さない
                print(f"   一覧を読めなかった: {city} {y}-{m} {e}", flush=True)
                continue
            for a in s.select('a[href*="show?event_id="]'):
                q = urllib.parse.parse_qs(urllib.parse.urlparse(a["href"]).query)
                ev, d = q.get("event_id", [""])[0], q.get("date", [""])[0]
                if not (ev and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d)):
                    continue
                h3 = a.select_one("h3")
                name = norm(h3.get("aria-label") or h3.get_text(" ")) if h3 else ""
                img = a.select_one("img[src]")
                sub = a.select_one("hgroup p")
                info = shows.setdefault((city, ev), {"name": name, "dates": set(), "image": img["src"] if img else None,
                                                     "sub": norm(sub.get_text(" ")) if sub else "",
                                                     "url": urllib.parse.urljoin(base, a["href"])})
                info["dates"].add(d)
    today = date.today().isoformat()
    out = []
    for (city, ev), info in shows.items():
        dates = sorted(x for x in info["dates"] if x >= today)
        # 名前に漢字・ひらがなが入る公演（日本のアーティストがほとんど）は公演ページを読まない
        if not dates or not info["name"] or KANJI_KANA.search(info["name"]):
            continue
        ps = try_page(info["url"], "www.billboard-live.com")
        if ps is None:
            continue
        reading, members, text, times = bb_show(ps)
        verdict = venue_overseas(reading, members, info["sub"] + " " + text, info["name"])
        if verdict == "no":
            continue
        for d in dates:
            dd = date.fromisoformat(d)
            o, s_ = times.get((dd.month, dd.day), (None, None))
            name, show = split_show_name(info["name"])
            out.append(event("ビルボードライブ", dd, name, venue=BB_VENUES[city],
                             title=show or info["sub"] or None, open_=o, start=s_, status=status_of(info["sub"]),
                             url=f"{base}/{city}/show?event_id={ev}&date={d}",
                             tickets=[{"label": "予約", "url": f"{base}/{city}/show?event_id={ev}&date={d}"}],
                             image=info["image"]))
            out[-1]["needs_xref"] = verdict == "xref"
            if show and info["sub"]:
                out[-1]["artist_kana"] = info["sub"]
    return out


# ---------------------------------------------------------------- ライブ・ネイション H.I.P.
# サイトの一覧は JavaScript で描かれるが、その元の JSON（/__api/search/events）を直接読む。
# 公演の説明文には「来日」と書かれない。海外アーティストの公演は世界共通の形で登録され、
# 説明が「日付と会場」だけになっている（日本の公演は開場・開演や問い合わせ先、主催・企画が書かれる）。
#  載せる：出演者名に漢字・かなが無く、説明に開場/開演・問い合わせ・主催・企画の記述が無い、または来日の記述がある。
#  英字だけの名前でそれ以外のもの：ほかの情報源に来日公演として載っているときだけ（needs_xref）。
LN_LOCAL = re.compile(r"問[)）]|問い合わせ|企画|主催|開場|開演|open\s*\d|start\s*\d", re.I)


def ln_dates(d, desc):
    """1件に複数日がまとまっている（「1月30日（土）・31日（日）」）ことがあるので、説明文から日を足す。"""
    first = date.fromisoformat(d["eventDate"][:10])
    days = {first}
    m = re.search(rf"{first.month}月0?{first.day}日[^0-9]{{0,8}}((?:[・、,]\s*\d{{1,2}}日[^0-9・、,]{{0,8}})+)", desc)
    if m:
        for x in re.findall(r"(\d{1,2})日", m.group(1)):
            try:
                days.add(first.replace(day=int(x)))
            except ValueError:
                pass
    return sorted(days)


def livenation_hip():
    base = "https://www.livenationhip.co.jp"
    docs, page_no = [], 1
    while True:
        j = json.loads(fetch(f"{base}/__api/search/events?IncludePostponed=true&IncludeCancelled=true"
                             f"&Url=%2Fevent%2Fallevents&PageSize=100&Page={page_no}&culture=ja-JP"))
        docs += j.get("documents") or []
        if not j.get("documents") or len(docs) >= (j.get("total") or 0) or page_no >= 10:
            break
        page_no += 1
    today = date.today()
    out = []
    for d in docs:
        loc = (d.get("localizations") or [{}])[0]
        head = next((x for x in d.get("lineup") or [] if x.get("isPrimary")), (d.get("lineup") or [{}])[0])
        artist = norm(head.get("name") or loc.get("name") or "")
        title = norm(loc.get("name") or "")
        desc = norm(BeautifulSoup(loc.get("description") or "", "lxml").get_text(" "))
        if not artist or JA_CHARS.search(artist):
            if not is_overseas(title + " " + desc, artist):
                continue
            verdict = "yes"
        elif is_overseas(title + " " + desc, artist) or not LN_LOCAL.search(desc):
            verdict = "yes"
        else:
            verdict = "xref"
        v = d.get("venue") or {}
        venue = norm(re.sub(r"[（(][^（）()]*[)）]\s*$", "", v.get("name") or "")) or None
        o, st = open_start(desc)
        tickets = []
        for t in d.get("tickets") or []:
            tl = (t.get("localizations") or [{}])[0]
            u = tl.get("url") or t.get("ticketUrl")
            if t.get("isVisible", True) and u and u.startswith("http") and len(tickets) < 3:
                tickets.append({"label": norm(tl.get("type") or t.get("type") or "チケット"), "url": u})
        url = urllib.parse.urljoin(base, loc.get("url") or "/event/allevents")
        status = status_of(title + " " + (loc.get("alertText") or ""))
        for day in ln_dates(d, desc):
            if day < today:
                continue
            out.append(event("ライブ・ネイション H.I.P.", day, artist, venue=venue, label=v.get("address"),
                             title=title, open_=o, start=st, status=status, url=url, tickets=tickets,
                             kind="フェス" if FES_RX.search(title) else "単独", image=d.get("image") or None))
            out[-1]["needs_xref"] = verdict == "xref"
    return out


# ---------------------------------------------------------------- 手動エントリ
# 自動の巡回では取れない情報源（ウドー・ビートインク・キョードー大阪など）の公演を、人が公式サイトから読み取って
# manual/*.json に置いたもの。毎朝の更新でも消えない。過ぎた日付は build.py で自動的に外れる。
MANUAL_DIR = os.path.join(os.path.dirname(__file__), "..", "manual")


def manual():
    out = []
    for fn in sorted(glob.glob(os.path.join(MANUAL_DIR, "*.json"))):
        with open(fn, encoding="utf-8") as f:
            doc = json.load(f)
        for m in doc.get("events") or []:
            url = m.get("url") or None
            tickets = m.get("tickets") or ([{"label": m["promoter"], "url": url}] if url else [])
            title = m.get("title")
            out.append(event(m["promoter"], m["date"], m["artist"], venue=m.get("venue"), label=m.get("city"),
                             title=title, open_=m.get("open"), start=m.get("start"), status=m.get("status"),
                             url=url, tickets=tickets, kind="フェス" if FES_RX.search(title or "") else "単独",
                             image=m.get("image")))
            out[-1]["manual"] = True
    return out


def manual_received():
    """手動エントリを受け取った最後の日（manual/*.json の received）。画面の「取得」欄にはこれを出す。"""
    days = []
    for fn in glob.glob(os.path.join(MANUAL_DIR, "*.json")):
        with open(fn, encoding="utf-8") as f:
            r = json.load(f).get("received")
        if r:
            days.append(r)
    return max(days) if days else None


SOURCES = [
    {"id": "creativeman", "name": "クリエイティブマン", "url": "https://www.creativeman.co.jp/event/", "fn": creativeman},
    {"id": "smash", "name": "スマッシュ", "url": "https://smash-jpn.com/calendar/", "fn": smash},
    {"id": "kyodo-tokyo", "name": "キョードー東京", "url": "https://kyodotokyo.com/schedule/", "fn": kyodo_tokyo},
    {"id": "kyodo-west", "name": "キョードー西日本", "url": "https://www.kyodo-west.co.jp/schedule.php", "fn": kyodo_west},
    {"id": "plankton", "name": "プランクトン", "url": "https://www.plankton.co.jp/schedule.html", "fn": plankton},
    {"id": "bluenote-tokyo", "name": "ブルーノート東京", "url": "https://www.bluenote.co.jp/jp/schedule/", "fn": bluenote_tokyo},
    {"id": "cotton-club", "name": "コットンクラブ", "url": "https://www.cottonclubjapan.co.jp/jp/schedule/", "fn": cotton_club},
    {"id": "billboard", "name": "ビルボードライブ", "url": "https://www.billboard-live.com/", "fn": billboard},
    {"id": "livenation-hip", "name": "ライブ・ネイション H.I.P.", "url": "https://www.livenationhip.co.jp/event/allevents", "fn": livenation_hip},
    {"id": "manual", "name": "手動エントリ（ウドー・ビートインク・キョードー大阪）", "url": None, "fn": manual,
     "received": manual_received},
]
