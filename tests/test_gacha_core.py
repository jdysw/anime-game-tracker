from workers.collectors.gacha_core import parse_gacha_core_result
from workers.gacha_core_review import gacha_core_candidates


def test_gacha_core_parser_and_reviewer():
    payload = {
        "version": "0.15.2",
        "refreshedAt": 1796322987294,
        "games": {
            "nte": {
                "name": "异环",
                "gacha": [
                    {
                        "key": "nte:gacha:0",
                        "title": "限定棋盘 & 返场限定棋盘",
                        "roles": ["Exe", "卡厄斯"],
                        "startTs": 1795662000000,
                        "endTs": 1797458340000,
                        "source": "primary",
                    },
                    {
                        "key": "nte:gacha:1",
                        "title": "限定棋盘",
                        "roles": [],
                        "startTs": 1795662000000,
                        "endTs": 1797458340000,
                        "source": "hover",
                    },
                ],
                "events": [
                    {
                        "key": "nte:event:0",
                        "title": "淘方斯记",
                        "startTs": 1795986000000,
                        "endTs": 1796590740000,
                    }
                ],
            },
            "r1999": {
                "name": "重返未来：1999",
                "banner": "「证据列队舞」活动征集",
                "roles": "伊芙琳（兽）、帕米埃（兽）、玛丽莲（兽）",
                "bannerDates": "11-26 05:00 ~ 12-10 04:59",
            },
        },
    }
    items = parse_gacha_core_result(payload)
    assert len(items) == 3

    nte_cands = gacha_core_candidates(items[0].title, items[0].body)
    assert len(nte_cands) == 1
    assert nte_cands[0]["title"] == "限定棋盘 & 返场限定棋盘 · Exe / 卡厄斯"
    assert nte_cands[0]["title_quote"] == "UP角色：Exe / 卡厄斯"

    nte_ev_cands = gacha_core_candidates(items[1].title, items[1].body)
    assert len(nte_ev_cands) == 1
    assert nte_ev_cands[0]["title"] == "淘方斯记"

    r99_cands = gacha_core_candidates(items[2].title, items[2].body)
    assert len(r99_cands) == 1
    assert r99_cands[0]["title"] == "「证据列队舞」活动征集 · 伊芙琳 / 帕米埃 / 玛丽莲"
    assert (r99_cands[0]["start"]["day"], r99_cands[0]["end"]["day"]) == ("2026-11-26", "2026-12-10")
