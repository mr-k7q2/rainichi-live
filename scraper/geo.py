"""地域・都市の判定。会場名や「東京」「大阪」などの文字から (都市, 都道府県, 地域) を決める。"""
import re
import unicodedata

REGIONS = ["北海道・東北", "関東", "中部", "近畿", "中国・四国", "九州・沖縄"]

PREF_REGION = {
    "北海道": "北海道・東北", "青森": "北海道・東北", "岩手": "北海道・東北", "宮城": "北海道・東北",
    "秋田": "北海道・東北", "山形": "北海道・東北", "福島": "北海道・東北",
    "茨城": "関東", "栃木": "関東", "群馬": "関東", "埼玉": "関東", "千葉": "関東", "東京": "関東", "神奈川": "関東",
    "新潟": "中部", "富山": "中部", "石川": "中部", "福井": "中部", "山梨": "中部", "長野": "中部",
    "岐阜": "中部", "静岡": "中部", "愛知": "中部",
    "三重": "近畿", "滋賀": "近畿", "京都": "近畿", "大阪": "近畿", "兵庫": "近畿", "奈良": "近畿", "和歌山": "近畿",
    "鳥取": "中国・四国", "島根": "中国・四国", "岡山": "中国・四国", "広島": "中国・四国", "山口": "中国・四国",
    "徳島": "中国・四国", "香川": "中国・四国", "愛媛": "中国・四国", "高知": "中国・四国",
    "福岡": "九州・沖縄", "佐賀": "九州・沖縄", "長崎": "九州・沖縄", "熊本": "九州・沖縄", "大分": "九州・沖縄",
    "宮崎": "九州・沖縄", "鹿児島": "九州・沖縄", "沖縄": "九州・沖縄",
}

# 都市名（表示用）→ 都道府県。プロモーターが「名古屋」「横浜」など都市名で書く場合に使う。
CITY_PREF = {
    "札幌": "北海道", "仙台": "宮城", "盛岡": "岩手", "郡山": "福島",
    "東京": "東京", "横浜": "神奈川", "川崎": "神奈川", "さいたま": "埼玉", "幕張": "千葉", "千葉": "千葉",
    "名古屋": "愛知", "金沢": "石川", "新潟": "新潟", "静岡": "静岡", "浜松": "静岡", "松本": "長野",
    "大阪": "大阪", "京都": "京都", "神戸": "兵庫", "奈良": "奈良",
    "広島": "広島", "岡山": "岡山", "高松": "香川", "松山": "愛媛",
    "福岡": "福岡", "熊本": "熊本", "鹿児島": "鹿児島", "那覇": "沖縄",
}

# 都道府県名だけ分かったときの代表都市（「愛知」→名古屋 など）
PREF_CITY = {"愛知": "名古屋", "神奈川": "横浜", "宮城": "仙台", "北海道": "札幌", "兵庫": "神戸",
             "石川": "金沢", "香川": "高松", "愛媛": "松山", "沖縄": "那覇", "埼玉": "さいたま"}

# 空港コード風の3文字（画面の飾り。都市名を必ず横に添える）
CITY_CODE = {
    "札幌": "SPK", "仙台": "SDJ", "東京": "TYO", "横浜": "YOK", "川崎": "KWS", "さいたま": "SIT", "千葉": "CHB",
    "幕張": "CHB", "名古屋": "NGO", "金沢": "KMQ", "新潟": "KIJ", "静岡": "FSZ", "浜松": "HMT", "大阪": "OSA",
    "京都": "KYO", "神戸": "UKB", "広島": "HIJ", "岡山": "OKJ", "高松": "TAK", "松山": "MYJ", "福岡": "FUK",
    "熊本": "KMJ", "鹿児島": "KOJ", "那覇": "OKA", "松本": "MMJ", "奈良": "NRA", "盛岡": "HNA",
}

# よく使われる会場（名前の一部 → 都市）。長いものを先に照合する。
VENUE_CITY = [
    ("zepp haneda", "東京"), ("zepp divercity", "東京"), ("zepp shinjuku", "東京"), ("zepp diver", "東京"),
    ("zepp namba", "大阪"), ("zepp osaka", "大阪"), ("zepp nagoya", "名古屋"), ("zepp fukuoka", "福岡"),
    ("zepp sapporo", "札幌"), ("zepp yokohama", "横浜"), ("kt zepp", "横浜"),
    ("nagoya club quattro", "名古屋"), ("名古屋クラブクアトロ", "名古屋"), ("umeda club quattro", "大阪"),
    ("梅田クラブクアトロ", "大阪"), ("shibuya club quattro", "東京"), ("渋谷クラブクアトロ", "東京"),
    ("hiroshima club quattro", "広島"), ("広島クラブクアトロ", "広島"),
    ("liquidroom", "東京"), ("o-east", "東京"), ("o-west", "東京"), ("o-nest", "東京"), ("o-crest", "東京"),
    ("spotify o-", "東京"), ("www x", "東京"), ("wwwx", "東京"), ("shibuya www", "東京"), ("duo music exchange", "東京"),
    ("eggman", "東京"), ("unit", "東京"), ("garden hall", "東京"), ("ガーデンホール", "東京"),
    ("ex theater", "東京"), ("toyosu pit", "東京"), ("豊洲pit", "東京"), ("tokyo dome", "東京"), ("東京ドーム", "東京"),
    ("日本武道館", "東京"), ("武道館", "東京"), ("有明アリーナ", "東京"), ("東京ガーデンシアター", "東京"),
    ("国立代々木", "東京"), ("代々木第一", "東京"), ("両国国技館", "東京"), ("nhkホール", "東京"),
    ("東京国際フォーラム", "東京"), ("サントリーホール", "東京"), ("linecube", "東京"), ("line cube", "東京"),
    ("blue note tokyo", "東京"), ("ブルーノート東京", "東京"), ("billboard live tokyo", "東京"),
    ("ビルボードライブ東京", "東京"), ("ビルボードライブ横浜", "横浜"), ("billboard live yokohama", "横浜"), ("ブルーノート・プレイス", "東京"), ("cotton club", "東京"), ("コットンクラブ", "東京"),
    ("恵比寿ガーデンホール", "東京"), ("新木場studio coast", "東京"), ("harevutai", "東京"), ("kanadevia hall", "東京"),
    ("tokyo dome city hall", "東京"), ("東京ドームシティホール", "東京"), ("中野サンプラザ", "東京"),
    ("東京体育館", "東京"), ("国立競技場", "東京"), ("味の素スタジアム", "東京"), ("ベルーナドーム", "さいたま"),
    ("さいたまスーパーアリーナ", "さいたま"), ("saitama super arena", "さいたま"), ("幕張メッセ", "幕張"),
    ("zozoマリン", "千葉"), ("ぴあアリーナ", "横浜"), ("横浜アリーナ", "横浜"), ("kアリーナ", "横浜"),
    ("k-arena", "横浜"), ("パシフィコ横浜", "横浜"), ("日産スタジアム", "横浜"), ("横浜bay hall", "横浜"),
    ("club citta", "川崎"), ("クラブチッタ", "川崎"),
    ("big cat", "大阪"), ("bigcat", "大阪"), ("なんばhatch", "大阪"), ("namba hatch", "大阪"),
    ("yogibo meta valley", "大阪"), ("yogibo holy mountain", "大阪"), ("umeda trad", "大阪"), ("梅田trad", "大阪"),
    ("shangri-la", "大阪"), ("シャングリラ", "大阪"), ("大阪城ホール", "大阪"), ("京セラドーム大阪", "大阪"),
    ("フェスティバルホール", "大阪"), ("グランキューブ大阪", "大阪"), ("asueアリーナ", "大阪"), ("大阪城野外音楽堂", "大阪"),
    ("billboard live osaka", "大阪"), ("ビルボードライブ大阪", "大阪"), ("gorilla hall", "大阪"),
    ("インテックス大阪", "大阪"), ("ヤンマースタジアム長居", "大阪"), ("舞洲", "大阪"), ("orix theater", "大阪"),
    ("オリックス劇場", "大阪"), ("大阪国際会議場", "大阪"), ("サンケイホールブリーゼ", "大阪"),
    ("ロームシアター京都", "京都"), ("京都劇場", "京都"), ("磔磔", "京都"), ("knave", "京都"),
    ("神戸ワールド記念ホール", "神戸"), ("ジーライオンアリーナ神戸", "神戸"), ("chicken george", "神戸"),
    ("diamond hall", "名古屋"), ("ダイアモンドホール", "名古屋"), ("electric lady land", "名古屋"),
    ("bottom line", "名古屋"), ("ボトムライン", "名古屋"), ("日本ガイシホール", "名古屋"), ("igアリーナ", "名古屋"),
    ("バンテリンドーム", "名古屋"), ("愛知県芸術劇場", "名古屋"), ("名古屋国際会議場", "名古屋"),
    ("drum logos", "福岡"), ("drum be-1", "福岡"), ("drum son", "福岡"), ("福岡サンパレス", "福岡"),
    ("マリンメッセ福岡", "福岡"), ("福岡国際センター", "福岡"), ("みずほpaypayドーム", "福岡"), ("beat station", "福岡"),
    ("ペニーレーン24", "札幌"), ("penny lane 24", "札幌"), ("cube garden", "札幌"), ("北海きたえーる", "札幌"),
    ("仙台rensa", "仙台"), ("rensa", "仙台"), ("仙台pit", "仙台"), ("仙台サンプラザ", "仙台"), ("ゼビオアリーナ仙台", "仙台"),
    ("苗場スキー場", "苗場"), ("naeba", "苗場"),
    ("sgc hall", "東京"), ("sgcホール", "東京"), ("すみだトリフォニー", "東京"), ("東京オペラシティ", "東京"),
    ("紀尾井ホール", "東京"), ("浜離宮朝日ホール", "東京"), ("草月ホール", "東京"), ("lovez", "東京"),
    ("昭和女子大学", "東京"), ("ヒューリックホール東京", "東京"), ("theater milano", "東京"), ("stellar ball", "東京"),
    ("ステラボール", "東京"), ("lala arena", "千葉"), ("ららアリーナ", "千葉"), ("toyota arena tokyo", "東京"),
    ("space odd", "東京"), ("circus tokyo", "東京"), ("circus osaka", "大阪"), ("松下impホール", "大阪"),
    ("サンケイホールブリーゼ", "大阪"), ("京都コンサートホール", "京都"), ("club metro", "京都"),
    ("hakuju hall", "東京"), ("サントリーホール", "東京"), ("first stage", "東京"),
    # 地名が会場名に入っているもの（最後に照合）
    ("渋谷", "東京"), ("新宿", "東京"), ("六本木", "東京"), ("有明", "東京"), ("豊洲", "東京"), ("恵比寿", "東京"),
    ("代官山", "東京"), ("下北沢", "東京"), ("吉祥寺", "東京"), ("お台場", "東京"), ("品川", "東京"), ("池袋", "東京"),
    ("銀座", "東京"), ("日比谷", "東京"), ("原宿", "東京"), ("表参道", "東京"), ("中野", "東京"), ("両国", "東京"),
    ("後楽園", "東京"), ("立川", "東京"), ("八王子", "東京"), ("shibuya", "東京"), ("shinjuku", "東京"),
    ("roppongi", "東京"), ("ariake", "東京"), ("toyosu", "東京"), ("ebisu", "東京"), ("daikanyama", "東京"),
    ("shimokitazawa", "東京"), ("梅田", "大阪"), ("心斎橋", "大阪"), ("難波", "大阪"), ("なんば", "大阪"),
    ("namba", "大阪"), ("umeda", "大阪"), ("天王寺", "大阪"), ("栄", "名古屋"), ("大須", "名古屋"),
    ("みなとみらい", "横浜"), ("みなと", "横浜"), ("大宮", "さいたま"), ("所沢", "埼玉"),
]
CITY_PREF["埼玉"] = "埼玉"
CITY_PREF["苗場"] = "新潟"

PREFS = sorted(PREF_REGION, key=len, reverse=True)
CITIES = sorted(CITY_PREF, key=len, reverse=True)


def _n(s):
    return unicodedata.normalize("NFKC", s or "").lower()


def from_label(label):
    """「東京」「愛知」「名古屋」「大阪府」など、都市や県の短い札から (city, pref)。"""
    t = unicodedata.normalize("NFKC", label or "").strip()
    t = "東京" if t == "東京都" else re.sub(r"(府|県|市)$", "", t) if len(t) > 2 else t
    for c in CITIES:
        if t.startswith(c):
            return c, CITY_PREF[c]
    for p in PREFS:
        if t.startswith(p):
            return p, p  # 県名だけ分かったときは、県名をそのまま都市の欄に出す（推測で都市を決めない）
    return None, None


def norm_label(label):
    return re.sub(r"(都|府|県|市)$", "", unicodedata.normalize("NFKC", label or "").strip())


def from_venue(venue):
    v = _n(venue)
    for k, c in VENUE_CITY:
        if k in v:
            return c, CITY_PREF[c]
    # 会場名に都市名が入っている（「仙台GIGS」「広島CLUB QUATTRO」）
    for c in CITIES:
        if c in (venue or ""):
            return c, CITY_PREF[c]
    m = re.search(r"\b(tokyo|osaka|nagoya|fukuoka|sapporo|sendai|yokohama|kyoto|kobe|hiroshima)\b", v)
    if m:
        en = {"tokyo": "東京", "osaka": "大阪", "nagoya": "名古屋", "fukuoka": "福岡", "sapporo": "札幌",
              "sendai": "仙台", "yokohama": "横浜", "kyoto": "京都", "kobe": "神戸", "hiroshima": "広島"}
        c = en[m.group(1)]
        return c, CITY_PREF[c]
    return None, None


def locate(label=None, venue=None, text=None):
    """札 → 会場名 → 住所などの文の順に試し、{city, pref, region, code} を返す。"""
    city = pref = None
    if label:
        city, pref = from_label(label)
    if venue and (not city or (city == pref and city not in CITY_PREF)):
        # 札が県名だけ（「愛知」）のときは、会場から都市が分かればそちらを使う
        vc, vp = from_venue(venue)
        if vc and (not pref or vp == pref):
            city, pref = vc, vp
    if not city and text:
        t = unicodedata.normalize("NFKC", text)
        m = re.search("(" + "|".join(PREFS) + r")(都|道|府|県)", t)
        if m:
            pref = m.group(1)
            city = pref
    if not pref:
        return {"city": None, "pref": None, "region": None, "code": None}
    return {"city": city, "pref": pref, "region": PREF_REGION[pref], "code": CITY_CODE.get(city)}
