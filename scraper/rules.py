"""人が決めたルール：会場による分類（3つの箱）と、海外アーティスト判定の包含・除外リスト。
自動判定より、ここに書いたものを優先する。"""
import re
import unicodedata

# ---------------------------------------------------------------- 海外アーティスト判定の上書き
# 包含：自動判定で落ちても載せる。除外：自動判定で入っても落とす。アーティスト名（英字・カナ）に単語として含まれれば当てはまる。
INCLUDE = [r"larry carlton", r"ラリー・?カールトン", r"asia", r"エイジア", r"big star quintet", r"ビッグ・?スター・?クインテット"]
EXCLUDE = [r"shen", r"def tech"]


def _rx(words):
    return re.compile(r"(?<![0-9a-z])(?:" + "|".join(words) + r")(?![0-9a-z])", re.I)


_INC, _EXC = _rx(INCLUDE), _rx(EXCLUDE)


def _n(s):
    return unicodedata.normalize("NFKC", s or "").lower()


def forced(artist):
    """'include'・'exclude'・None。除外を優先する。"""
    a = _n(artist)
    if _EXC.search(a):
        return "exclude"
    if _INC.search(a):
        return "include"
    return None


# ---------------------------------------------------------------- 会場による分類
# 判定はジャンルではなく会場で行う。名前は空白・記号を除いた小文字で比べる。
JAZZ = "ジャズクラブ"
NIGHT = "ナイトクラブ"
MAJOR = "大手"
BOXES = [MAJOR, JAZZ, NIGHT]

# 会場名にこの文字列が含まれれば、その箱
JAZZ_CLUBS = [
    "bluenotetokyo", "ブルーノート東京", "bluenoteplace", "ブルーノートプレイス",
    "billboardlive", "ビルボードライブ",  # 東京・大阪・横浜
    "cottonclub", "コットンクラブ",
    "motionblue", "モーションブルー",
]
NIGHT_CLUBS = [
    # 東京
    "womb", "circustokyo", "clubasia", "soundmuseumvision", "zerotokyo", "ageha",
    # 大阪
    "circusosaka", "clubjoule",
    # 京都
    "clubmetro", "metrokyoto",
    # 名古屋
    "clubmago",
]
# 短くてほかの名前に紛れる会場は、名前全体が一致するときだけ
NIGHT_CLUBS_EXACT = ["vent", "ventomotesando"]


def _key(s):
    return re.sub(r"[\s・･\-‐–—_.,'’()（）/]", "", _n(s))


def box_of(venue):
    v = _key(venue)
    if not v:
        return MAJOR
    if any(k in v for k in JAZZ_CLUBS):
        return JAZZ
    if v in NIGHT_CLUBS_EXACT or any(k in v for k in NIGHT_CLUBS):
        return NIGHT
    return MAJOR


# ---------------------------------------------------------------- 会場名の書き方
# 情報源によって英字・日本語で書き分けられている同じ会場。右の書き方にそろえる（空白・記号だけの違いは build.py で自動）
VENUE_ALIAS = {
    "sgchallariake": "SGCホール有明",
    "umedaclubquattro": "梅田 CLUB QUATTRO",
    "nagoyaclubquattro": "名古屋CLUB QUATTRO",
    "diamondhallダイアモンドホール": "DIAMOND HALL",
}


def venue_alias(venue):
    return VENUE_ALIAS.get(_key(venue), venue)
