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


def test_venue_overseas_rule():
    from sources import venue_overseas as v
    # 読みがカタカナを・でつないだ形 → 載せる
    assert v("チャーリー・ハンター", ["Charlie Hunter（Hybrid Guitar）", "Nate Clark（Sax）"], "", "Charlie Hunter Trio") == "yes"
    # ブルーノートの出演者欄（英字とカタカナの読みの組）。日本人の共演者が1人いても載せる
    assert v("インコグニート", ["Jean-Paul Maunick(vo) ジャン＝ポール・モニック（ヴォーカル）"], "", "INCOGNITO") == "yes"
    assert v("Christmas Evening with エメット・コーエン", ["Emmet Cohen(p) エメット・コーエン（ピアノ）",
             "Yasushi Nakamura(b) 中村恭士（ベース）", "Joe Farnsworth(ds)"], "", "EMMET COHEN") == "yes"
    # リーダーや読みが漢字 → 載せない（海外の共演者がいても）
    assert v("上原ひろみ ザ・トリオ・プロジェクト", [], "", "HIROMI") == "no"
    assert v("アイルス", ["Shigetaka Ikemoto(tb) 池本茂貴（トロンボーン）", "David Negrete(as) デイビッド・ネグレテ"], "", "isles") == "no"
    # 出演者の半分より多くが漢字 → 載せない
    assert v("ソエジマトシキ", ["Toshiki Soejima(g) ソエジマトシキ（ギター）", "A 山田", "B 田中", "C 佐藤", "D(b) ディー"], "", "TOSHIKI SOEJIMA") == "no"
    # 英字だけで決め手が無い → ほかの情報源で確かめる
    assert v("ソナーポケット", ["ko-dai(Vo)", "eyeron(Vo)"], "", "Sonar Pocket") == "xref"
    # 「〇〇在住」「〇〇出身」があれば載せる
    assert v("", [], "オーストラリア在住のシンガー", "Che'Nelle") == "yes"


def test_billboard_show_page():
    from sources import bb_show, soup
    html = """<main><hgroup><h1 aria-label="Charlie Hunter Trio">Charlie Hunter Trio</h1><p>チャーリー・ハンター</p></hgroup>
    <div class="LiveDetailOverview_inner__x">紹介文<p class="LiveDetailOverview_memberText__y"><span>Charlie Hunter（Hybrid Guitar）</span><br><span>Nate Clark（Sax）</span></p>
    <div class="LiveDetailOverview_scheduleList__z"><div class="LiveDetailOverview_scheduleDate__a"><span>1.13</span><span> (Wed)</span></div>
    <div class="LiveDetailOverview_scheduleItem__b"><div><span>1st Stage / </span><span>Open 16:30</span><span> / </span><span>Start 17:30</span></div></div></div></div></main>"""
    reading, members, text, times = bb_show(soup(html))
    assert reading == "チャーリー・ハンター"
    assert members == ["Charlie Hunter(Hybrid Guitar)", "Nate Clark(Sax)"]
    assert times[(1, 13)] == ("16:30", "17:30")


def test_bluenote_members():
    from sources import bn_members, soup
    bn = soup('<div class="clearfix infoSection"><h5><img alt="MEMBER"></h5><div class="right"><table><tr><td>kiefer(key,p)</td><td>キーファー（キーボード）</td></tr></table></div></div>')
    assert bn_members(bn) == ["kiefer(key,p) キーファー(キーボード)"]
    cc = soup('<div class="member"><h4>MEMBER</h4><div class="member_list">Jason Moran (p)</div></div>')
    assert bn_members(cc) == ["Jason Moran (p)"]
    cc2 = soup('<div class="member_list">PLATINA JAZZ<br> Niklas Gabrielsson (vo)<br></div>')
    assert bn_members(cc2) == ["PLATINA JAZZ", "Niklas Gabrielsson (vo)"]


def test_venue_sources_end_to_end(monkeypatch):
    """会場の情報源を、観察した形のページで通して動かす（ネットには出ない）。"""
    import json as _json
    import sources
    future = date.today().replace(year=date.today().year + 1).isoformat()
    bn_json = {"venue_id": "cotton-club", "basic_info": {"titles": {"en_title": "JASON MORAN plays DUKE ELLINGTON",
               "jp_title": "ジェイソン・モラン plays デューク・エリントン"}, "catchphrase": "", "thumbnail_url": "/reserve/img/event/5767.jpg"},
               "schedule_list": [{"date_iso": future, "stages": [{"open_time": "5:00pm", "start_time": "6:00pm", "status": "few"}]}],
               "links": {"detail_page_url": "https://www.cottonclubjapan.co.jp/jp/sp/artists/jason-moran/"}}
    bb_list = ('<a href="/tokyo/show?event_id=ev-1&amp;date=%s"><img src="https://www.billboard-live.com/public/event_img/ev-1/top/a.jpg">'
               '<hgroup><h3 aria-label="Charlie Hunter Trio">Charlie Hunter Trio</h3></hgroup></a>'
               '<a href="/tokyo/show?event_id=ev-2&amp;date=%s"><hgroup><h3 aria-label="岸谷香">岸谷香</h3></hgroup></a>') % (future, future)
    bb_show = ('<main><hgroup><h1>Charlie Hunter Trio</h1><p>チャーリー・ハンター</p></hgroup><div class="LiveDetailOverview_inner__x">'
               '<p class="LiveDetailOverview_memberText__y"><span aria-label="Charlie Hunter（Gt）">x</span></p></div></main>')

    def fake(url, **kw):
        if "read_event_info" in url:
            return _json.dumps(bn_json)
        if "/schedule/move/" in url:
            return '<a href="/reserve/schedule/exec/5767/">x</a>'
        if "cottonclubjapan.co.jp/jp/" in url:
            return '<div class="member"><div class="member_list">Jason Moran (p)</div></div>'
        if "schedules?month=" in url:
            return bb_list if "tokyo" in url else ""
        if "show?event_id=ev-1" in url:
            return bb_show
        raise AssertionError("読むはずのないページ: " + url)

    monkeypatch.setattr(sources, "fetch", fake)
    sources._page_cache.clear()
    cc = sources.cotton_club()
    assert len(cc) == 1 and cc[0]["venue"] == "コットンクラブ" and cc[0]["start"] == "18:00" and cc[0]["city"] == "東京"
    assert cc[0]["image"].endswith("/reserve/img/event/5767.jpg") and not cc[0]["needs_xref"]
    bb = sources.billboard()
    assert [e["artist"] for e in bb] == ["Charlie Hunter Trio"] and bb[0]["venue"] == "ビルボードライブ東京"


def test_livenation_hip(monkeypatch):
    import json as _json
    import sources
    y = date.today().year + 1

    def doc(head, name, desc, d, venue="東京ドーム", addr="東京都文京区後楽1-3-61"):
        return {"eventDate": f"{y}-{d}T00:00:00Z", "lineup": [{"name": head, "isPrimary": True}],
                "localizations": [{"name": name, "description": desc, "url": "/all-events/x-ae1"}],
                "venue": {"name": venue, "address": addr}, "image": "https://example.com/a.jpg",
                "tickets": [{"isVisible": True, "localizations": [{"type": "公演特設サイト", "url": "https://example.com/t"}]}]}
    docs = [
        doc("Maroon 5", "Maroon 5 Asia 2027", f"<p>{y}年1月30日（土）・31日（日） 東京ドーム</p>", "01-30"),
        doc("Number_i", "Number_i - Number_i LIVE TOUR No.III", f"{y}年1月9日（土） 開場 15:00 / 開演 17:00", "01-09"),
        doc("coldrain", "OPTIMIZE = OPTDEMISE JAPAN TOUR 2026", "<p>open 18:00 / start 19:00</p><p>(問)キョードー</p>", "02-01"),
        doc("超特急", "BULLET TRAIN", "(問)xx", "02-02"),
    ]
    monkeypatch.setattr(sources, "fetch", lambda url, **kw: _json.dumps({"total": len(docs), "documents": docs}))
    ev = sources.livenation_hip()
    m5 = [e for e in ev if e["artist"] == "Maroon 5"]
    assert [e["date"][5:] for e in m5] == ["01-30", "01-31"] and not m5[0]["needs_xref"] and m5[0]["city"] == "東京"
    assert all(e["needs_xref"] for e in ev if e["artist"] in ("Number_i", "coldrain"))
    assert not [e for e in ev if e["artist"] == "超特急"]


def test_rules_override_and_boxes():
    from rules import box_of, forced
    assert forced("Larry Carlton") == "include" and forced("エイジア ASIA") == "include"
    assert forced("THE BIG STAR QUINTET") == "include"
    assert forced("SHEN") == "exclude" and forced("Def Tech") == "exclude"
    assert forced("Shenseea") is None and forced("Asian Kung-Fu") is None
    assert is_overseas("", "Larry Carlton") and not is_overseas("来日公演決定", "SHEN")
    assert box_of("ブルーノート東京") == "ジャズクラブ" and box_of("Billboard Live OSAKA") == "ジャズクラブ"
    assert box_of("ビルボードライブ横浜") == "ジャズクラブ" and box_of("Motion Blue YOKOHAMA") == "ジャズクラブ"
    assert box_of("WOMB") == "ナイトクラブ" and box_of("CIRCUS Osaka") == "ナイトクラブ" and box_of("clubasia") == "ナイトクラブ"
    assert box_of("Club METRO") == "ナイトクラブ"
    assert box_of("渋谷CLUB QUATTRO") == "大手" and box_of("Zepp Haneda(TOKYO)") == "大手" and box_of(None) == "大手"
    assert box_of("EVENT SPACE") == "大手"


def test_merge_kana_and_latin_name_at_same_venue():
    a = dict(ev("キョードー西日本", "2027-01-23", "ブルーノ・マーズ", "福岡"), venue="みずほPayPayドーム福岡")
    b = dict(ev("H.I.P.", "2027-01-23", "Bruno Mars", "福岡"), venue="みずほPayPayドーム福岡")
    c = dict(ev("H.I.P.", "2027-01-23", "Other Band", "福岡"), venue="別の会場")
    out = merge([a, b, c])
    assert len(out) == 2
    bm = next(e for e in out if e["venue"] == "みずほPayPayドーム福岡")
    assert bm["artist"] == "Bruno Mars" and bm["artist_kana"] == "ブルーノ・マーズ"
    assert bm["sources"] == ["キョードー西日本", "H.I.P."]
    # フェスは同じ会場に別のアーティストが出るのでまとめない
    f1 = dict(ev("A", "2027-03-01", "サマー・バンド", "東京"), venue="幕張メッセ", kind="フェス")
    f2 = dict(ev("B", "2027-03-01", "Winter Band", "東京"), venue="幕張メッセ")
    assert len(merge([f1, f2])) == 2


def test_split_show_name():
    from sources import split_show_name
    assert split_show_name("HOLLY COLE : Swinging Christmas with Strings")[0] == "HOLLY COLE"
    assert split_show_name("TANK AND THE BANGAS:The Last Balloon Tour")[0] == "TANK AND THE BANGAS"
    assert split_show_name("Che'Nelle Billboard Live Tour 2026")[0] == "Che'Nelle"
    assert split_show_name('NATHAN EAST "Ultimate Songbook Tour"')[0] == "NATHAN EAST"
    assert split_show_name("Christmas Evening with EMMET COHEN")[0] == "EMMET COHEN"
    assert split_show_name("JOSE JAMES presents Facing East")[0] == "JOSE JAMES"
    assert split_show_name("THREE VISITORS featuring EDWARD SIMON") == ("THREE VISITORS featuring EDWARD SIMON", None)
    assert split_show_name("Gregory Porter") == ("Gregory Porter", None)


def test_unify_venues():
    from build import unify_venues
    evs = [{"venue": "代官山UNIT"}, {"venue": "代官山UNIT"}, {"venue": "代官山 UNIT"}, {"venue": "SGC HALL ARIAKE"}]
    unify_venues(evs)
    assert [e["venue"] for e in evs] == ["代官山UNIT"] * 3 + ["SGCホール有明"]


def test_partial_fetch_keeps_previous(monkeypatch, tmp_path):
    import json
    import build
    monkeypatch.setattr(build, "RAW", str(tmp_path))
    prev = [{"date": "2099-01-%02d" % (i + 1), "artist": f"A{i}"} for i in range(20)]
    (tmp_path / "x.json").write_text(json.dumps({"ok": True, "fetched_at": "t", "events": prev}))
    monkeypatch.setattr(build, "SOURCES", [{"id": "x", "name": "X", "url": None, "fn": lambda: prev[:5]}])
    events, status = build.run_sources()
    assert not status[0]["ok"] and len(events) == 20 and "急に減った" in status[0]["error"]
