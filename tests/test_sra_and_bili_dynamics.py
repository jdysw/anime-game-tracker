from workers.collectors.bilibili_dynamics import parse_bilibili_dynamics, sign_wbi
from workers.collectors.sra import parse_sra_payload
from workers.sra_review import sra_candidates


def test_sra_payload_parses_version_pools_and_activities():
    payload = {
        "version": "1.5",
        "versionName": "致电，空想迷数",
        "startTime": "2026-11-05T06:00:00",
        "endTime": "2026-12-17T05:59:59",
        "pools": [
            {
                "name": "锻砧、行囊与蜜糖",
                "type": "特许寻访",
                "startTime": "2026-11-25T07:00:00",
                "endTime": "2026-12-23T11:59:59",
                "upCharacters": ["小刻"],
            }
        ],
        "activities": [
            {
                "name": "环期赠礼",
                "kind": "登录活动",
                "description": "累计登录领取奖励",
                "startTime": "2026-11-05T11:00:00",
                "endTime": "2026-12-17T05:59:59",
            }
        ],
    }
    items = parse_sra_payload("nte", payload)
    assert len(items) == 3
    ver_cands = sra_candidates(items[0].title, items[0].body)
    assert ver_cands[0]["kind"] == "version"
    assert (ver_cands[0]["start"]["day"], ver_cands[0]["end"]["day"]) == ("2026-11-05", "2026-12-17")

    pool_cands = sra_candidates(items[1].title, items[1].body)
    assert pool_cands[0]["kind"] == "activity"
    assert "小刻" in pool_cands[0]["title"]
    assert pool_cands[0]["title_quote"] == "UP角色：小刻"

    act_cands = sra_candidates(items[2].title, items[2].body)
    assert act_cands[0]["kind"] == "activity"
    assert (act_cands[0]["start"]["day"], act_cands[0]["end"]["day"]) == ("2026-11-05", "2026-12-17")


def test_bilibili_dynamics_parser_and_wbi_sign():
    signed = sign_wbi({"host_mid": 1197454103, "features": "itemOpusStyle"}, "a" * 32, "b" * 32, now=1796300000)
    assert signed["wts"] == "1796300000"
    assert len(signed["w_rid"]) == 32

    payload = {
        "code": 0,
        "data": {
            "items": [
                {
                    "id_str": "1001",
                    "type": "DYNAMIC_TYPE_DRAW",
                    "modules": {
                        "module_author": {"pub_ts": 1796300000},
                        "module_dynamic": {
                            "major": {
                                "opus": {
                                    "title": "",
                                    "summary": {"text": "#重返未来1999#\n【活动征集】限定6星角色概率提升\n开启时间：12月10日 10:00 - 12月24日 04:59"},
                                    "pics": [{"url": "https://i0.hdslb.com/bfs/new_dyn/demo.jpg"}],
                                }
                            }
                        },
                    },
                },
                {
                    "id_str": "1002",
                    "type": "DYNAMIC_TYPE_DRAW",
                    "modules": {
                        "module_author": {"pub_ts": 1796300000},
                        "module_dynamic": {
                            "major": {
                                "opus": {
                                    "title": "",
                                    "summary": {"text": "#重返未来1999#\n4.2版本限时活动长图预告"},
                                    "pics": [{"url": "https://i0.hdslb.com/bfs/new_dyn/poster.png"}],
                                }
                            }
                        },
                    },
                },
                {
                    "id_str": "1003",
                    "type": "DYNAMIC_TYPE_DRAW",
                    "modules": {
                        "module_author": {"pub_ts": 1796300000},
                        "module_dynamic": {
                            "major": {
                                "opus": {
                                    "title": "",
                                    "summary": {"text": "转发抽奖送周边立牌！"},
                                    "pics": [],
                                }
                            }
                        },
                    },
                },
            ]
        },
    }
    items = parse_bilibili_dynamics(payload)
    assert len(items) == 2
    assert items[0].content_kind == "official_article"
    assert "发布日期：" in items[0].body
    assert items[1].content_kind == "official_media"
    assert "https://i0.hdslb.com/bfs/new_dyn/poster.png" in items[1].body
