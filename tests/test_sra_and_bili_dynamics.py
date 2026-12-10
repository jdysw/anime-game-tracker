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
    assert ver_cands[0]["start"]["day"] == "2026-11-05"
    assert ver_cands[0]["end"] is None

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
                                    "pics": [{"url": f"http://i0.hdslb.com/bfs/new_dyn/poster{i}.png@400w.webp"}
                                             for i in range(10)],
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
    assert items[0].content_kind == "official_media"
    assert "发布日期：" in items[0].body
    assert items[1].content_kind == "official_media"
    assert all(f"https://i0.hdslb.com/bfs/new_dyn/poster{i}.png" in items[1].body for i in range(10))
    assert "@400w" not in items[1].body


def test_bilibili_extract_title_keeps_balanced_brackets():
    payload = {
        "code": 0,
        "data": {
            "items": [{
                "id_str": "2001",
                "type": "DYNAMIC_TYPE_DRAW",
                "modules": {
                    "module_author": {"pub_ts": 1796300000},
                    "module_dynamic": {
                        "major": {
                            "opus": {
                                "title": "",
                                "summary": {
                                    "text": "【#鸣潮#3.8版本】[角色/武器活动唤取・第二期]\n2026年12月3日10:00 ~ 2026年12月21日11:59"
                                },
                                "pics": [],
                            }
                        }
                    },
                },
            }],
        },
    }
    items = parse_bilibili_dynamics(payload)
    assert len(items) == 1
    assert items[0].title == "【3.8版本】[角色/武器活动唤取・第二期]"


def test_bilibili_dynamics_enforces_banner_spec_and_cross_source_dedup(tmp_path):
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import Session

    from apps.api.db import Base
    from apps.api.models import Announcement, AnnouncementRevision, Event, Source
    from workers.bilibili_dynamics_review import bilibili_dynamic_candidates, run_bilibili_dynamics_review
    from workers.cn_games_review import run_cn_game_review
    from workers.mihoyo_review import run_mihoyo_review

    # 1. Generic banner titles without UP roles must not auto-publish from Bilibili dynamics
    hsr_bare = bilibili_dynamic_candidates(
        "starrail",
        "4.7版本活动跃迁（其二）",
        "发布日期：2026-12-01\n2026/12/02 12:00 - 2026/12/22 15:00",
    )
    assert len(hsr_bare) == 1 and hsr_bare[0]["start"] is None

    wuwa_bare = bilibili_dynamic_candidates(
        "wuwa",
        "【3.8版本】[角色/武器活动唤取・第二期]",
        "发布日期：2026-12-02\n2026年12月3日10:00 ~ 2026年12月21日11:59（服务器时间）",
    )
    assert len(wuwa_bare) == 1 and wuwa_bare[0]["start"] is None

    # 2. Cross-source activity with same leading bracketed name links to official event instead of duplicating
    engine = create_engine(f"sqlite:///{tmp_path / 'bili.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db, db.begin():
        db.add_all([
            Source(key="starrail-cn", name="星穹铁道国服官网", game="崩坏：星穹铁道", url="https://sr.mihoyo.com/news", region="CN"),
            Source(key="starrail-cn-bili", name="B站官方动态 · 崩坏：星穹铁道", game="崩坏：星穹铁道", url="https://space.bilibili.com/1340190821/dynamic", region="CN"),
            Source(key="wuwa-cn", name="鸣潮国服官网", game="鸣潮", url="https://mc.kurogames.com/main/news", region="CN"),
            Source(key="wuwa-cn-bili", name="B站官方动态 · 鸣潮", game="鸣潮", url="https://space.bilibili.com/1955897084/dynamic", region="CN"),
        ])
        for src_key, ext_id, title, body in [
            ("starrail-cn", "sr-1", "「位面分裂」活动：位面饰品限时双倍掉落", "【活动时间】\n2026/11/23 04:00 - 2026/12/07 03:59"),
            ("starrail-cn-bili", "bili-sr-1", "「位面分裂」活动说明", "发布日期：2026-11-22\n【活动时间】\n2026/11/23 04:00 - 2026/12/07 03:59"),
            ("wuwa-cn", "ww-1", "[梦野寻奇]活动", "活动时间：2026年12月3日10:00 ~ 2026年12月21日03:59（服务器时间）"),
            ("wuwa-cn-bili", "bili-ww-1", "[梦野寻奇]战斗活动", "发布日期：2026-12-02\n2026年12月3日10:00 ~ 2026年12月21日03:59（服务器时间）"),
        ]:
            ann = Announcement(source_key=src_key, external_id=ext_id, observed_at="2026-12-05")
            db.add(ann)
            db.flush()
            db.add(AnnouncementRevision(
                announcement_id=ann.id, title=title, body=body, digest=ext_id,
                observed_at="2026-12-05", url=f"https://example.test/{ext_id}", content_kind="official_article",
            ))

    assert run_mihoyo_review(engine, "starrail") == {"published": 1, "needs_review": 0}
    assert run_bilibili_dynamics_review(engine, "starrail") == {"published": 1, "needs_review": 0}
    assert run_cn_game_review(engine, "wuwa") == {"published": 1, "needs_review": 0}
    assert run_bilibili_dynamics_review(engine, "wuwa") == {"published": 1, "needs_review": 0}

    with Session(engine) as db:
        events = db.scalars(select(Event).order_by(Event.id)).all()
        assert len(events) == 2
        assert {e.title for e in events} == {"「位面分裂」 · 位面饰品限时双倍掉落", "「梦野寻奇」"}
    engine.dispose()


def test_wuwa_and_re1999_bili_banner_auto_extraction_without_pub_date():
    from datetime import date

    from workers.bilibili_dynamics_review import bilibili_dynamic_candidates

    # WuWa Bilibili dynamic with [pool]角色活动唤取 format
    wuwa_body = (
        "#鸣潮# #鸣潮3.8版本#\n"
        "【3.8版本】[角色/武器活动唤取・第二期]\n"
        "[牵翎祈万声]、[斟雨祝荷风]、[雪色所映千般未来]角色活动唤取，「天之苍苍」、「栖霞饮露」、「灼霜」武器活动唤取限时开启！\n"
        "✦活动时间：2026年12月3日10:00 ~ 2026年12月21日11:59（服务器时间）"
    )
    wuwa_items = bilibili_dynamic_candidates("wuwa", "【3.8版本】[角色/武器活动唤取・第二期]", wuwa_body)
    assert [item["title"] for item in wuwa_items] == [
        "角色活动唤取 · 「牵翎祈万声」",
        "武器活动唤取 · 「天之苍苍」",
        "角色活动唤取 · 「斟雨祝荷风」",
        "武器活动唤取 · 「栖霞饮露」",
        "角色活动唤取 · 「雪色所映千般未来」",
        "武器活动唤取 · 「灼霜」",
    ]
    assert wuwa_items[0]["start"]["day"] == "2026-12-03"
    assert wuwa_items[0]["end"]["day"] == "2026-12-21"

    from workers.cn_games_review import cn_official_candidates

    wuwa_summary_body = (
        "唤取时间：2026-12-03 10:00 ~ 2026-12-21 11:59\n"
        "角色活动唤取：牵翎祈万声（秧秧·玄翎）、斟雨祝荷风（穗穗）、雪色所映千般未来（绯雪）\n"
        "武器活动唤取：天之苍苍、栖霞饮露、灼霜"
    )
    summary_items = cn_official_candidates("角色活动唤取 · 秧秧·玄翎 / 穗穗 / 绯雪", wuwa_summary_body)
    assert [item["title"] for item in summary_items] == [
        "「牵翎祈万声」角色活动唤取 · 秧秧·玄翎",
        "武器活动唤取 · 天之苍苍",
        "「斟雨祝荷风」角色活动唤取 · 穗穗",
        "武器活动唤取 · 栖霞饮露",
        "「雪色所映千般未来」角色活动唤取 · 绯雪",
        "武器活动唤取 · 灼霜",
    ]

    # RE1999 Bilibili dynamic without 发布日期 line falls back to observed_day
    re1999_body = (
        "#重返未来1999#\n"
        "▶▶轮换征集更新预告◀◀\n"
        "「碎裂品」轮换征集将于「鸿羽若有凌云志」轮换征集结束后开启，六星智灵感角色【阿莱夫】受邀概率UP！\n"
        "▶▶征集开放时间◀◀\n"
        "12/8 5:00 - 12/22 4:59\n"
        "▶▶UP角色◀◀\n"
        "★★★★★★：阿莱夫（智）\n"
        "★★★★★：阿夫西维（木）、X（智）"
    )
    re_items = bilibili_dynamic_candidates(
        "re1999", "▶▶轮换征集更新预告◀◀", re1999_body, observed_day=date(2026, 12, 6),
    )
    assert len(re_items) == 1
    assert re_items[0]["title"] == "「碎裂品」轮换征集 · 阿莱夫 / 阿夫西维 / X"
    assert re_items[0]["start"]["day"] == "2026-12-08"
    assert re_items[0]["end"]["day"] == "2026-12-22"


def test_collector_silent_failures_trigger_retry_and_alerts(tmp_path, monkeypatch):
    import asyncio

    import httpx
    import pytest
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from apps.api.db import make_engine
    from apps.api.models import CollectionRun
    from workers import collection_runs
    from workers.collection_status import collection_status
    from workers.collectors import bilibili_dynamics, bilibili_livestreams, sra
    from workers.collectors.bilibili_dynamics import BILIBILI_DYNAMIC_SOURCES
    from workers.collectors.official_pages import ArchiveUnavailable

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'runs.db'}")
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine()

    def _patch_client(module, handler):
        real_async_client = httpx.AsyncClient

        async def noop_sleep(_):
            return None

        monkeypatch.setattr(module.asyncio, "sleep", noop_sleep)

        def fake_client(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(handler)
            return real_async_client(*args, **kwargs)

        monkeypatch.setattr(module.httpx, "AsyncClient", fake_client)

    try:
        source = BILIBILI_DYNAMIC_SOURCES["wuwa"]
        scenario = {"mode": "empty_ok"}

        def bili_dyn_handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if path.endswith("/spi"):
                return httpx.Response(200, json={"code": 0, "data": {"b_3": "b3", "b_4": "b4"}})
            if path.endswith("/nav"):
                if scenario["mode"] == "missing_wbi":
                    return httpx.Response(200, json={"code": -101, "data": {"wbi_img": {}}})
                # Unauthenticated /nav legitimately returns code=-101 with valid wbi_img
                return httpx.Response(200, json={
                    "code": -101,
                    "data": {
                        "wbi_img": {
                            "img_url": "https://i0.hdslb.com/bfs/wbi/" + ("a" * 32) + ".png",
                            "sub_url": "https://i0.hdslb.com/bfs/wbi/" + ("b" * 32) + ".png",
                        }
                    },
                })
            if scenario["mode"] == "empty_ok":
                return httpx.Response(200, json={"code": 0, "data": {"items": []}})
            if scenario["mode"] == "biz_err":
                return httpx.Response(200, json={"code": -352, "message": "风控校验失败"})
            return httpx.Response(200, json={"code": 0, "data": {"items": None}})

        _patch_client(bilibili_dynamics, bili_dyn_handler)

        # 1. Valid empty feed (even with nav code=-101) -> succeeded with 0 announcements, no alert
        run1 = collection_runs.start_run(engine, source["source_key"], "dyn-1", 1, "manual")
        counts = collection_runs.collect(engine, run1, None, source, can_retry=True)
        assert counts == {"announcements": 0, "events": 0, "rejected": 0}
        with Session(engine) as db:
            assert collection_status(db)["alerts"] == []

        # 2. API business error (-352) -> retryable source_unavailable, then failed with active alert
        scenario["mode"] = "biz_err"
        run2 = collection_runs.start_run(engine, source["source_key"], "dyn-2", 1, "scheduled")
        with pytest.raises(collection_runs.CollectionFailed) as exc2:
            collection_runs.collect(engine, run2, None, source, can_retry=True)
        assert (exc2.value.code, exc2.value.retryable) == ("source_unavailable", True)

        run3 = collection_runs.start_run(engine, source["source_key"], "dyn-2", 4, "scheduled")
        with pytest.raises(collection_runs.CollectionFailed) as exc3:
            collection_runs.collect(engine, run3, None, source, can_retry=False)
        assert exc3.value.code == "source_unavailable"
        with Session(engine) as db:
            alerts = collection_status(db)["alerts"]
            assert len(alerts) == 1 and alerts[0]["error_code"] == "source_unavailable"

        # 3. Missing WBI signing params -> fails as source_unavailable and preserves existing alert
        scenario["mode"] = "missing_wbi"
        run4 = collection_runs.start_run(engine, source["source_key"], "dyn-3", 1, "scheduled")
        with pytest.raises(collection_runs.CollectionFailed) as exc4:
            collection_runs.collect(engine, run4, None, source, can_retry=False)
        assert exc4.value.code == "source_unavailable"
        with Session(engine) as db:
            assert len(collection_status(db)["alerts"]) == 1

        # 4. Malformed response structure (items is None) -> fails as source_unavailable
        scenario["mode"] = "bad_shape"
        run5 = collection_runs.start_run(engine, source["source_key"], "dyn-4", 1, "scheduled")
        with pytest.raises(collection_runs.CollectionFailed) as exc5:
            collection_runs.collect(engine, run5, None, source, can_retry=False)
        assert exc5.value.code == "source_unavailable"
        with Session(engine) as db:
            statuses = [r.status for r in db.scalars(select(CollectionRun).order_by(CollectionRun.id)).all()]
            assert statuses == ["succeeded", "retrying", "failed", "failed", "failed"]

        # 5. Bilibili livestreams & SRA silent failure guards
        assert bilibili_livestreams.parse_bilibili_reservations("原神", 401742377, {"code": 0, "data": None}) == []
        with pytest.raises(ArchiveUnavailable):
            bilibili_livestreams.parse_bilibili_reservations("原神", 401742377, {"code": -400, "message": "err"})

        _patch_client(
            bilibili_livestreams,
            lambda _req: httpx.Response(200, json={"code": -412, "message": "request rejected"}),
        )
        with pytest.raises(ArchiveUnavailable):
            asyncio.run(bilibili_livestreams.read_bilibili_livestreams())

        with pytest.raises(ArchiveUnavailable):
            sra.parse_sra_payload("nte", {"unexpected": True})
    finally:
        engine.dispose()
def test_bilibili_login_cookie_is_not_forwarded_on_redirect(monkeypatch):
    import asyncio

    import httpx
    import pytest

    from workers.collectors import bilibili_dynamics

    requests = []
    real_client = httpx.AsyncClient

    def handler(request):
        requests.append(request)
        if request.url.path.endswith("/nav"):
            return httpx.Response(200, json={"code": 0, "data": {"wbi_img": {
                "img_url": "https://i0.hdslb.com/bfs/wbi/" + "a" * 32 + ".png",
                "sub_url": "https://i0.hdslb.com/bfs/wbi/" + "b" * 32 + ".png",
            }}})
        return httpx.Response(302, headers={"Location": "https://example.test/other"})

    def client(**kwargs):
        return real_client(**{**kwargs, "transport": httpx.MockTransport(handler)})

    monkeypatch.setenv("TRACKER_BILIBILI_DYNAMIC_COOKIE", "SESSDATA=test; buvid3=test-device")
    monkeypatch.setattr(bilibili_dynamics.httpx, "AsyncClient", client)
    with pytest.raises(httpx.HTTPStatusError) as error:
        asyncio.run(bilibili_dynamics.read_bilibili_dynamics("wuwa"))
    assert error.value.response.status_code == 302
    assert [request.url.host for request in requests] == ["api.bilibili.com", "api.bilibili.com"]
    assert all(request.headers["cookie"] == "SESSDATA=test; buvid3=test-device" for request in requests)
