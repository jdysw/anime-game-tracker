from workers.collectors.promilia import manjuu_signed_headers, parse_promilia_detail
from workers.collectors.re1999 import parse_xiaomi_re1999_html
from workers.promilia_review import promilia_candidates


def test_promilia_manjuu_sign_and_banner_review():
    h = manjuu_signed_headers({"page": "1", "pageSize": "10", "type": "notice"}, now_ms=1796000000000)
    assert len(h["sign"]) == 32
    assert h["timestamp"] == "1796000000000"

    html_doc = """
    <div>弦定观测「桃笺为契」<br/>
    ✦观测时间✦<br/>
    2026年11月26日开服后 - 2026年12月17日 03:59（UTC+8）<br/>
    ● 活动期间，可通过「桃笺为契」观测获取当期限定五星角色「涂山小玉（猛攻·风&amp;光）」。</div>
    """
    item = parse_promilia_detail("912104344520888320", "弦定观测「桃笺为契」", "https://l1-all-plat-server.manjuu.com/a.html", html_doc)
    assert item is not None
    cands = promilia_candidates(item.title, item.body)
    assert len(cands) == 1
    assert cands[0]["title"] == "弦定观测「桃笺为契」 · 涂山小玉"
    assert (cands[0]["start"]["day"], cands[0]["end"]["day"]) == ("2026-11-26", "2026-12-17")
    assert "涂山小玉" in cands[0]["title_quote"]


def test_re1999_xiaomi_official_viewpoints_parser():
    fake_html = (
        'prefix"official":{"viewpoints":{"infos":['
        '{"viewpointId":"999","title":"【活动征集】限定6星角色概率UP","createTime":1796300000000,'
        '"contentType":1,"positionIndex":0,"content":"征集时间：12月10日 10:00 - 12月31日 04:59"}'
        ']}}suffix'
    )
    items = parse_xiaomi_re1999_html(fake_html)
    assert len(items) == 1
    assert items[0].external_id == "xiaomi-999"
    assert "发布日期：" in items[0].body
    assert "12月10日 10:00" in items[0].body
