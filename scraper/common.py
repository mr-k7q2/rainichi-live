"""取得・正規化の共通処理。"""
import html
import re
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import date

from rules import forced


UA = "rainichi-live/0.1 (concert listing for overseas artists in Japan; once a day, low frequency)"
DELAY_SEC = 2.0  # 同じサイトへの連続アクセスの間隔
_last_access = {}


class FetchError(Exception):
    pass


def fetch(url, data=None, encoding=None, retries=3, timeout=30):
    """1件取得。同じホストへは DELAY_SEC 以上あけ、失敗は3回まで聞き直す。"""
    host = urllib.parse.urlparse(url).netloc
    body = urllib.parse.urlencode(data).encode() if data else None
    last = None
    for attempt in range(retries):
        wait = DELAY_SEC - (time.time() - _last_access.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        _last_access[host] = time.time()
        try:
            req = urllib.request.Request(url, data=body, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                enc = encoding or r.headers.get_content_charset() or "utf-8"
                return raw.decode(enc, "replace")
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 * (attempt + 1))
    raise FetchError(f"{url}: {last}")


def fetch_bytes(url, retries=2, timeout=30, max_bytes=8_000_000):
    """画像など、文字にしないで取る。間隔のルールは fetch() と同じ。"""
    url = urllib.parse.quote(url, safe=":/?&=%#~+,;@!$'()*")  # 日本語のファイル名もそのまま取れるように
    host = urllib.parse.urlparse(url).netloc
    last = None
    for attempt in range(retries):
        wait = DELAY_SEC - (time.time() - _last_access.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        _last_access[host] = time.time()
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(max_bytes + 1)[:max_bytes]
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(3 * (attempt + 1))
    raise FetchError(f"{url}: {last}")


def norm(s):
    s = unicodedata.normalize("NFKC", s or "")
    s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


def key(s):
    """比較用：記号と空白を除いて小文字に。"""
    s = norm(s).lower().replace("’", "'")
    return re.sub(r"[\s\-‐―–—・/／「」『』\"'“”()（）\[\]【】!！?？:：.,、。~〜]+", "", s)


TIME_RE = re.compile(r"(\d{1,2})[:：](\d{2})")


def hhmm(s):
    m = TIME_RE.search(norm(s or ""))
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else None


def open_start(text):
    """「OPEN 17:00 / START 17:30」「17:00開場 17:30開演」などから (open, start)。"""
    t = norm(text)
    # 「5:30pm」のような12時間表記は24時間に直す
    t = re.sub(r"(\d{1,2})[:：](\d{2})\s*([ap])\.?m\b\.?",
               lambda m: f"{int(m.group(1)) % 12 + (12 if m.group(3).lower() == 'p' else 0)}:{m.group(2)}", t, flags=re.I)
    m = re.search(r"open\s*/\s*start\D{0,4}(\d{1,2}[:：]\d{2})\s*/\s*(\d{1,2}[:：]\d{2})", t, re.I)
    if m:
        return hhmm(m.group(1)), hhmm(m.group(2))
    o = s = None
    # 「16:30open 17:00start」のように時刻の直後にラベルが付く書き方
    if re.search(r"\d{1,2}[:：]\d{2}(?:open|start)", t, re.I):
        t = re.sub(r"(\d{1,2}[:：]\d{2})\s*open", r"\1開場", t, flags=re.I)
        t = re.sub(r"(\d{1,2}[:：]\d{2})\s*start", r"\1開演", t, flags=re.I)
    # 日本式「17:00開場」を先に、英語式「OPEN 17:00」「開場：17:00」を後に見る
    m = re.search(r"(\d{1,2}[:：]\d{2})\s*開場", t)
    if m:
        o = hhmm(m.group(1))
    m = re.search(r"(\d{1,2}[:：]\d{2})\s*開演", t)
    if m:
        s = hhmm(m.group(1))
    if not o:
        m = re.search(r"(?:open|開場)[\s:：]*(\d{1,2}[:：]\d{2})", t, re.I)
        o = hhmm(m.group(1)) if m else None
    if not s:
        m = re.search(r"(?:start|stat|開演)[\s:：]*(\d{1,2}[:：]\d{2})", t, re.I)
        s = hhmm(m.group(1)) if m else None
    return o, s


def infer_year(month, day, today=None):
    """年が書かれていない「11月29日」を、今日に近い未来の日付として解釈する。"""
    today = today or date.today()
    y = today.year
    d = date(y, month, day)
    if (today - d).days > 120:  # 4か月以上前なら来年の公演
        d = date(y + 1, month, day)
    return d


def months_ahead(n, today=None):
    today = today or date.today()
    y, m = today.year, today.month
    out = []
    for _ in range(n):
        out.append((y, m))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out



# 海外アーティストの来日公演かどうか：プロモーターのページに書かれた言葉だけで決める（国籍を推測しない）
# 強い言葉：これがあれば海外アーティストの来日とみなす
OVERSEAS_JA = re.compile(r"来日|招聘|日本襲来|日本上陸|初の日本公演|ジャパン・?ツアー|ジャパン・?ショーケース|再び日本へ")
# 英語の「日本向け」表記：日本のアーティストも使うので、名前にかな・漢字が無いときだけ数える
OVERSEAS_EN = re.compile(r"japan tour|in japan|japan showcase|japan debut|japan 1st|live in japan|japan live", re.I)
JA_CHARS = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")


# 出身・拠点の記述（「イギリス・ロンドン出身」「UKロック」）。これも名前にかな・漢字が無いときだけ数える
OVERSEAS_ORIGIN = re.compile(
    r"(UK|US|英国|イギリス|米国|アメリカ|ロンドン|マンチェスター|ニューヨーク|ロサンゼルス|カリフォルニア|シカゴ|"
    r"カナダ|オーストラリア|アイルランド|スコットランド|ドイツ|フランス|スウェーデン|ノルウェー|フィンランド|デンマーク|"
    r"アイスランド|オランダ|ベルギー|イタリア|スペイン|ブラジル|韓国|台湾|ニュージーランド|メキシコ|南アフリカ)"
    r"(・\S{1,8})?(出身|発の|発!|を拠点|在住|に生まれ|生まれの|ロック|インディ|を代表する|が生んだ|が誇る)")


OVERSEAS_DECIDED = re.compile(r"来日(公演|ツアー)?(が|の)?(決定|開催)|初来日|単独来日")
LEAD = 1500  # 「来日」などはページの前の方（見出し・告知文）にあるものだけ数える。注意書きの「ゲストの来日中止」などを拾わないため


def is_overseas(text, artist="", allow_en=False):
    """プロモーターの文から、海外アーティストの来日公演かを決める。
    allow_en=True は公演名しか無い情報源用（「JAPAN TOUR」などの英語表記も数える）。"""
    f = forced(artist)  # 人が決めた包含・除外リストを優先
    if f:
        return f == "include"
    t = norm(text)
    # 「ゲストの来日が中止」のような注意書きは数えない
    t2 = re.sub(r"来日(が|は)?(中止|キャンセル|見送)", "", t)
    if OVERSEAS_JA.search(t2[:LEAD]) or OVERSEAS_DECIDED.search(t2):
        return True
    if JA_CHARS.search(norm(artist)):
        return False
    if OVERSEAS_ORIGIN.search(t):
        return True
    return allow_en and bool(OVERSEAS_EN.search(t))


def event(source, date_, artist, venue=None, label=None, title=None, open_=None, start=None, status=None,
          url=None, tickets=None, official=None, kind="単独", text_for_place=None, image=None):
    """1公演のデータ。label は「東京」「愛知」のような札（あれば）。"""
    from geo import locate
    loc = locate(label, venue, text_for_place)
    return {
        "date": date_.isoformat() if hasattr(date_, "isoformat") else date_,
        "artist": norm(artist),
        "title": norm(title) if title and norm(title) != norm(artist) else None,
        "venue": norm(venue) if venue else None,
        "city": loc["city"], "pref": loc["pref"], "region": loc["region"], "code": loc["code"],
        "open": open_, "start": start,
        "status": status,
        "kind": kind,
        "url": url,
        "tickets": tickets or [],
        "official": official,
        "image": image,
        "sources": [source],
    }
