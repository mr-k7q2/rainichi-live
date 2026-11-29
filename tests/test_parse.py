import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scraper"))
from common import is_overseas, open_start  # noqa: E402
from geo import locate  # noqa: E402
from sources import find_show  # noqa: E402
from build import merge  # noqa: E402


def test_open_start():
    assert open_start("OPEN 18:00 / START 19:00") == ("18:00", "19:00")
    assert open_start("OPEN 18:00 START 18:40") == ("18:00", "18:40")
    assert open_start("開場：17:00 / 開演：18:00") == ("17:00", "18:00")


def test_overseas_rules():
    # 「来日」「招聘」などはページの前の方にあれば来日公演
    assert is_overseas("2年ぶりとなる来日公演決定！ チケット情報", "QUEENS OF THE STONE AGE")
    # 出身地の記述（名前にかな・漢字が無いとき）
    assert is_overseas("イギリス・ロンドン出身の4人組", "WOLF ALICE")
    # 日本のアーティスト名なら出身地の記述では決めない
    assert not is_overseas("イギリス・ロンドン出身のゲスト", "花冷え。")
    # 「JAPAN TOUR」だけでは決めない（日本のバンドも使う）
    assert not is_overseas("maya ongaku Japan Tour 2026", "maya ongaku")
    # 公演名しか無い情報源では英語表記も数える。ただし名前が日本語なら数えない
    assert is_overseas("CHANYEOL JAPAN TOUR 2026", "CHANYEOL", allow_en=True)
    assert not is_overseas("ayumi hamasaki JAPAN TOUR 2026", "浜崎あゆみ", allow_en=True)
    # ゲストの「来日が中止」は数えない
    assert not is_overseas("※事情によりSandy Bの来日が中止となり", "A Hundred Birds Orchestra")
    # 後ろの方でも「来日公演決定」ははっきりしているので数える
    assert is_overseas("x" * 3000 + "アイアン・メイデン来日公演決定!", "IRON MAIDEN")


def test_locate():
    assert locate("東京", "Zepp Haneda")["region"] == "関東"
    assert locate("愛知", "名古屋CLUB QUATTRO")["city"] == "名古屋"
    assert locate("京都")["city"] == "京都"  # 「京都」を「京」にしない
    assert locate("愛知", "東海市芸術劇場")["city"] == "愛知"  # 都市が分からなければ県名のまま
    assert locate(None, "Yogibo META VALLEY")["city"] == "大阪"
    assert locate(None, "どこかのホール")["region"] is None


def test_find_show():
    lines = ["TICKET INFORMATION", "東京 2026/11/25(水) Zepp Haneda (TOKYO)", "SOLD OUT", "開場・開演",
             "OPEN 18:00 / START 19:00"]
    assert find_show(lines, date(2026, 11, 25)) == ("Zepp Haneda (TOKYO)", "18:00", "19:00")
    lines = ["東京", "2026.", "11.21", "(土)", "SGC HALL ARIAKE", "OPEN 17:00 / START 18:00"]
    assert find_show(lines, date(2026, 11, 21)) == ("SGC HALL ARIAKE", "17:00", "18:00")


def ev(src, d, artist, city, start=None):
    return {"date": d, "artist": artist, "title": None, "venue": None, "city": city, "pref": None, "region": None,
            "code": None, "open": None, "start": start, "status": None, "kind": "単独", "url": "https://x/" + src,
            "tickets": [], "official": None, "sources": [src]}


def test_merge_same_show_from_two_promoters():
    out = merge([ev("A", "2027-01-15", "CONVERGE", "東京", "18:40"), ev("B", "2027-01-15", "Converge", "東京"),
                 ev("B", "2027-01-14", "CONVERGE", "名古屋")])
    assert len(out) == 2
    assert out[1]["sources"] == ["A", "B"]


def test_find_show_consecutive_days():
    lines = ["東京 2026/12.1(火)/12.2(水) 有明アリーナ", "OPEN 18:00 / START 19:00"]
    assert find_show(lines, date(2026, 12, 1))[0] == "有明アリーナ"


def test_cross_check_keeps_only_known_overseas_artists():
    from build import cross_check
    a = ev("キョードー東京", "2026-12-01", "TOMORROW X TOGETHER", "東京")
    b = dict(ev("キョードー西日本", "2026-12-19", "TOMORROW X TOGETHER", "福岡"), needs_xref=True)
    c = dict(ev("キョードー西日本", "2026-12-20", "SUPER BEAVER", "福岡"), needs_xref=True)
    out = cross_check([a, b, c])
    assert [e["artist"] for e in out] == ["TOMORROW X TOGETHER", "TOMORROW X TOGETHER"]
    assert "needs_xref" not in out[1]


def test_page_image_skips_site_defaults():
    from sources import page_image, soup
    s = soup('<meta property="og:image" content="https://x.jp/wp-content/uploads/2020/02/site-logo.jpg">'
             '<img src="/wp-content/uploads/2026/04/1300-4.jpg">')
    assert page_image(s, "https://x.jp/event/a/") == "https://x.jp/wp-content/uploads/2026/04/1300-4.jpg"
    assert page_image(soup('<meta property="og:image" content="/assets/images/common/image_og.jpg">'), "https://x.jp/") is None


def test_shared_image_is_dropped():
    from build import drop_shared_images
    evs = [dict(ev("A", "2027-01-0%d" % i, n, "東京"), image="https://x/og.jpg") for i, n in enumerate(["AAA", "BBB", "CCC"], 1)]
    evs.append(dict(ev("A", "2027-01-05", "DDD", "東京"), image="https://x/ddd.jpg"))
    out = drop_shared_images(evs)
    assert [e["image"] for e in out] == [None, None, None, "https://x/ddd.jpg"]


def test_pm_times_and_title_signal():
    from sources import head_text, soup
    assert open_start("OPEN 5:30pm / START 6:30pm") == ("17:30", "18:30")
    s = soup("<title>Underworld Live in Japan 2027 来日公演公式</title><main><p>2027.03.11 SGC HALL ARIAKE</p></main>")
    assert is_overseas(head_text(s) + " 2027.03.11", "Underworld × Brutalismus3000")
