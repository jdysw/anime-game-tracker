import json
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from apps.api import main
from apps.api.db import Base
from apps.api.ical import calendar_feed
from apps.api.models import Announcement, AnnouncementRevision, Event, EventProposalReview, EventRevision, Source
from workers.collectors.endfield import HOME_URL, article_urls, parse_article
from workers.endfield_review import endfield_candidates, run_endfield_review
from workers.tasks import scheduled_collections


def soup(html):
    return BeautifulSoup(html, "html.parser")


def test_endfield_home_only_uses_canonical_news_paths():
    home = soup("""
        <a href="/news/0042">公告</a><a href="/news/0042">重复</a>
        <a href="//other.example/news/123">站外</a><a href="/news/44?draft=1">带参数</a>
        <a href="/zh-tw/news/88">其他区域</a><a href="/news/001">第二条</a>
    """)
    assert article_urls(home) == [HOME_URL + "news/0042", HOME_URL + "news/001"]
    with pytest.raises(ValueError, match="缺少公告链接"):
        article_urls(soup('<a href="/news">列表</a>'))


def test_endfield_collects_reconstruction_notices_from_embedded_official_list():
    bulletins = [
        {"cid": "7201", "tab": "notices", "title": "「致每一个飘游之愿」重构寻访1与「飘行申领」重构申领1开放"},
        {"cid": "7202", "tab": "notices", "title": "「恣游申领」开放"},
        {"cid": "9999", "tab": "news", "title": "社区重构寻访介绍"},
    ]
    fragment = "6:" + json.dumps(["$", "$L1", None, {"value": {"bulletins": bulletins}}], ensure_ascii=False)
    home = soup(f'<script>self.__next_f.push({json.dumps([1, fragment])})</script><a href="/news/5979">版本</a>')
    assert article_urls(home) == [HOME_URL + "news/7201", HOME_URL + "news/7202", HOME_URL + "news/5979"]


def test_endfield_checks_article_identity_and_extracts_text():
    url = HOME_URL + "news/0042"
    article = soup(f"""
        <meta property="og:url" content="{url}">
        <meta property="og:title" content="版本更新 | 明日方舟：终末地">
        <div class="__20-NoticeDetail_content__dynamic"><p>维护<strong>06:00</strong></p><p>第二段</p></div>
    """)
    item = parse_article(article, url)
    assert (item.title, item.body, item.url, item.content_kind) == (
        "版本更新", "维护06:00\n第二段", url, "official_article",
    )
    with pytest.raises(ValueError, match="原始地址"):
        parse_article(article, HOME_URL + "news/42")


def test_endfield_collection_schedule_can_be_disabled_independently():
    assert list(scheduled_collections(0, 60)) == ["endfield-cn-archive"]
    assert scheduled_collections(60, 1800)["endfield-cn-archive"]["kwargs"]["collector"] == "endfield"
    with pytest.raises(ValueError):
        scheduled_collections(0, 59)


def test_image_only_endfield_article_retains_official_asset_link():
    url = HOME_URL + "news/0312"
    article = soup(f"""
        <meta property="og:url" content="{url}">
        <meta property="og:title" content="图片公告">
        <div class="__20-NoticeDetail_content__example">
          <img src="https://web.hycdn.cn/notice.png"><img src="https://outside.example/test.png">
        </div>
    """)
    item = parse_article(article, url)
    assert (item.body, item.content_kind) == ("https://web.hycdn.cn/notice.png", "official_media")


def test_endfield_exact_maintenance_and_relative_event_dates():
    exact = "■ 更新维护时间\n2026/11/25 06:00 - 2026/11/25 12:00（UTC+8）"
    item, = endfield_candidates("样例版本更新说明", exact)
    assert (item["start"]["day"], item["end"]["clock"]) == ("2026-11-25", "12:00")
    relative = "· 开放时间：版本更新后 - 2026/12/23 11:59（服务器时间）"
    pending, = endfield_candidates("样例特许寻访说明", relative)
    assert pending["start"] is None
    versions = [SimpleNamespace(id=12, title="「穿越甚大蘑境与你相逢」版本更新说明", starts_on=date(2026, 11, 25))]
    anchored, = endfield_candidates(
        "「锻砧、行囊与蜜糖」特许寻访说明",
        "· 开放时间：「穿越甚大蘑境与你相逢」版本更新后 - 2026/12/23 11:59（服务器时间）",
        versions,
    )
    assert anchored["start"]["day"] == "2026-11-25"
    assert anchored["start"]["anchored_event_id"] == 12
    assert anchored["end"]["day"] == "2026-12-23"


def test_endfield_reconstruction_publishes_all_four_and_links_the_dedicated_notice(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'endfield.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    version_title = "「穿越甚大蘑境与你相逢」版本更新说明"
    initial = "「穿越甚大蘑境与你相逢」版本更新后 - 2026/12/16 11:59（服务器时间）"
    later = "2026/12/16 12:00（服务器时间） - 版本更新维护前"
    operator = "「致每一个飘游之愿」重构寻访1中，6星干员〖洁尔佩塔〗获取概率提升。"
    weapon = "「飘行申领」重构申领1中，概率提升的6星武器为〖使命必达（施术单元）〗。"
    version_body = "\n".join([
        "■ 更新维护时间", "2026/11/25 06:00 - 2026/11/25 12:00（UTC+8）",
        "■ 全新寻访及申领",
        "3.「致每一个飘游之愿」重构寻访1", "· 开放时间：" + initial, operator,
        "4.「飘行申领」重构申领1开放", "· 开放时间：" + initial, weapon,
        "5.「绯红瑰宝」重构寻访1", "· 开放时间：" + later,
        "「绯红瑰宝」重构寻访1中，6星干员〖洛茜〗获取概率提升。",
        "6.「赤獠申领」重构申领1开放", "· 开放时间：" + later,
        "「赤獠申领」重构申领1中，概率提升的6星武器为〖狼之绯（单手剑）〗。",
    ])
    with Session(engine) as db, db.begin():
        db.add(Source(key="endfield-cn", name="终末地官网", game="明日方舟：终末地", url=HOME_URL, region="CN"))
        db.flush()
        for key, title, body in (
            ("5979", version_title, version_body),
            ("7201", "「致每一个飘游之愿」重构寻访1与「飘行申领」重构申领1开放",
             f"{operator}\n{weapon}\n▼//开放时间\n{initial}\n▼//开放条件"),
        ):
            announcement = Announcement(source_key="endfield-cn", external_id=key, observed_at="2026-11-24")
            db.add(announcement)
            db.flush()
            db.add(AnnouncementRevision(announcement_id=announcement.id, title=title, body=body,
                                        digest=key, url=HOME_URL + "news/" + key, observed_at="2026-11-24",
                                        content_kind="official_article"))
    assert run_endfield_review(engine) == {"published": 7, "needs_review": 0}
    assert run_endfield_review(engine) == {"published": 0, "needs_review": 0}
    with Session(engine) as db:
        assert len(db.scalars(select(Event).where(Event.kind == "activity")).all()) == 4
        assert len(db.scalars(select(EventProposalReview).where(EventProposalReview.linked_event_revision_id.is_not(None))).all()) == 2
    with TestClient(main.app) as client:
        first = client.get("/events", params={"start": "2026-12-10", "end": "2026-12-17", "kind": "banner"}).json()
        assert len(first) == 4
        second = client.get("/events", params={"start": "2026-12-17", "end": "2026-12-20", "kind": "banner"}).json()
        assert len(second) == 2
        assert all(row["end_hint"] == "版本更新维护前" and row["ends_on"] is None for row in second)

        pool_id = next(row["id"] for row in second if "洛茜" in row["title"])
        original_url = next(row["evidence"]["url"] for row in second if row["id"] == pool_id)

        def append_notice(external_id, title, body, date_time):
            with Session(engine) as db, db.begin():
                announcement = db.scalar(select(Announcement).filter_by(
                    source_key="endfield-cn", external_id=external_id,
                ))
                if announcement is None:
                    announcement = Announcement(source_key="endfield-cn", external_id=external_id, observed_at=date_time)
                    db.add(announcement)
                    db.flush()
                db.add(AnnouncementRevision(announcement_id=announcement.id, title=title, body=body,
                                            digest=external_id + date_time, url=HOME_URL + "news/" + external_id,
                                            observed_at=date_time, content_kind="official_article"))

        def maintenance(clock, observation):
            append_notice("8000", "「下一版本」版本更新说明",
                          f"■ 更新维护时间\n2026/12/24 {clock} - 2026/12/24 12:00（UTC+8）", observation)

        def detail():
            return client.get(f"/events/{pool_id}/detail").json()

        maintenance("06:00", "2026-12-20T08:00:00+08:00")
        assert run_endfield_review(engine)["deadlines_updated"] == 2
        initial_fill = detail()
        assert initial_fill["schedule"]["ends_at"] == "06:00"
        assert initial_fill["schedule"]["evidence"]["url"] == original_url
        assert initial_fill["changes"][0]["evidence"]["url"] == HOME_URL + "news/8000"
        assert run_endfield_review(engine).get("deadlines_updated", 0) == 0

        maintenance("07:00", "2026-12-21T08:00:00+08:00")
        assert run_endfield_review(engine)["deadlines_updated"] == 2
        assert detail()["schedule"]["ends_at"] == "07:00"

        append_notice("9000", "「绯红瑰宝」重构寻访1说明", "\n".join([
            "开放时间：2026/12/16 12:00 - 2026/12/23 23:59（服务器时间）",
            "「绯红瑰宝」重构寻访1中，6星干员〖洛茜〗获取概率提升。",
        ]), "2026-12-22T08:00:00+08:00")
        assert run_endfield_review(engine)["deadlines_updated"] == 1
        maintenance("08:00", "2026-12-22T08:15:00+08:00")
        assert run_endfield_review(engine)["deadlines_updated"] == 1
        final = detail()
        assert (final["schedule"]["ends_on"], final["schedule"]["ends_at"]) == ("2026-12-23", "23:59")
        assert final["schedule"]["id"] == pool_id and final["schedule"]["evidence"]["url"] == original_url
        assert final["changes"][0]["evidence"]["url"] == HOME_URL + "news/9000"
        with Session(engine) as db:
            latest = db.scalar(select(EventRevision).where(EventRevision.event_id == pool_id)
                               .order_by(EventRevision.id.desc()).limit(1))
            ics = calendar_feed(
                [{**final["schedule"], "starts_on": date(2026, 12, 16), "ends_on": date(2026, 12, 23)}],
                [], datetime(2026, 12, 22, tzinfo=timezone.utc), {pool_id: (latest.id, "2026-12-22T08:00:00+08:00")},
            )
        assert f"UID:event-{pool_id}@games.zhixia.uk" in ics
        assert "DTEND:20261223T155900Z" in ics
        assert "LAST-MODIFIED:20261222T000000Z" in ics


def test_endfield_arsenal_publishes_with_chartered_banner_and_fills_deadline(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'endfield_arsenal.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    version_title = "「穿越甚大蘑境与你相逢」版本更新说明"
    chartered_time = "「穿越甚大蘑境与你相逢」版本更新后 - 2026/12/23 11:59（服务器时间）"
    arsenal_time = "「穿越甚大蘑境与你相逢」版本更新后开启，于3次「特许寻访」后结束（从「锻砧、行囊与蜜糖」起计算）"
    arsenal_quote = "· 申领说明：「恣游申领」中，概率提升的6星武器为【甜美交易（长柄武器）】。"
    version_body = "\n".join([
        "■ 更新维护时间",
        "2026/11/25 06:00 - 2026/11/25 12:00（UTC+8）",
        "■ 全新寻访及申领",
        "1.「锻砧、行囊与蜜糖」特许寻访",
        "· 开放时间：" + chartered_time,
        "· 寻访说明：「锻砧、行囊与蜜糖」特许寻访中，6星干员【小刻】获取概率提升。",
        "2.「恣游申领」开放",
        "· 开放时间：" + arsenal_time,
        arsenal_quote,
    ])
    chartered_body = "\n".join([
        "「锻砧、行囊与蜜糖」特许寻访开放期间，6星干员【小刻】获取概率提升！",
        "· 开放时间：" + chartered_time,
    ])

    with Session(engine) as db, db.begin():
        db.add(Source(key="endfield-cn", name="终末地官网", game="明日方舟：终末地", url=HOME_URL, region="CN"))
        db.flush()
        for key, title, body in (
            ("5979", version_title, version_body),
            ("5980", "「锻砧、行囊与蜜糖」特许寻访说明", chartered_body),
        ):
            announcement = Announcement(source_key="endfield-cn", external_id=key, observed_at="2026-11-24")
            db.add(announcement)
            db.flush()
            db.add(AnnouncementRevision(
                announcement_id=announcement.id, title=title, body=body, digest=key,
                url=HOME_URL + "news/" + key, observed_at="2026-11-24", content_kind="official_article",
            ))

    assert run_endfield_review(engine) == {"published": 3, "needs_review": 0}
    assert run_endfield_review(engine) == {"published": 0, "needs_review": 0}

    with TestClient(main.app) as client:
        banners = client.get("/events", params={"start": "2026-12-10", "end": "2026-12-20", "kind": "banner"}).json()
        assert len(banners) == 2
        arsenal = next(row for row in banners if "武库申领" in row["title"])
        assert arsenal["title"] == "「恣游申领」武库申领 · 甜美交易（长柄武器）"
        assert arsenal["starts_on"] == "2026-11-25"
        assert arsenal["ends_on"] is None
        assert arsenal["end_hint"] == "3次特许寻访后结束"

        # Dedicated standalone arsenal notice links cleanly instead of duplicating
        with Session(engine) as db, db.begin():
            notice = Announcement(source_key="endfield-cn", external_id="7202", observed_at="2026-11-25")
            db.add(notice)
            db.flush()
            db.add(AnnouncementRevision(
                announcement_id=notice.id, title="「恣游申领」开放",
                body=f"▼//开放时间\n{arsenal_time}\n{arsenal_quote}",
                digest="7202", url=HOME_URL + "news/7202", observed_at="2026-11-25", content_kind="official_article",
            ))
        assert run_endfield_review(engine) == {"published": 1, "needs_review": 0}
        assert len(client.get("/events", params={"start": "2026-12-10", "end": "2026-12-20", "kind": "banner"}).json()) == 2

        # Once 2nd and 3rd chartered banners are published, arsenal deadline fills automatically
        with Session(engine) as db, db.begin():
            for key, title, window in (
                ("6100", "「第二期」特许寻访说明", "2026/12/23 12:00 - 2027/01/13 11:59（服务器时间）"),
                ("6200", "「第三期」特许寻访说明", "2027/01/13 12:00 - 2027/02/03 11:59（服务器时间）"),
            ):
                announcement = Announcement(source_key="endfield-cn", external_id=key, observed_at="2026-12-20")
                db.add(announcement)
                db.flush()
                db.add(AnnouncementRevision(
                    announcement_id=announcement.id, title=title,
                    body=f"· 开放时间：{window}\n{title}中，6星干员【测试干员】获取概率提升。",
                    digest=key, url=HOME_URL + "news/" + key, observed_at="2026-12-20",
                    content_kind="official_article",
                ))
        review_after = run_endfield_review(engine)
        assert review_after["published"] == 2
        assert review_after["deadlines_updated"] == 1

        detail = client.get(f"/events/{arsenal['id']}/detail").json()
        assert (detail["schedule"]["ends_on"], detail["schedule"]["ends_at"]) == ("2027-02-03", "11:59")
        assert detail["changes"][0]["evidence"]["url"] == HOME_URL + "news/6200"
    engine.dispose()
def test_version_activity_extracts_multiple_windows_without_guessing_ends():
    from workers.endfield_review import version_activity_candidates

    text = (
        "■ 全新活动\n1.「理智补给」限时活动\n· 活动时间：\n"
        "2026/12/09 04:00 - 2026/12/16 04:00（服务器时间）\n"
        "2026/12/31 04:00 - 2027/01/07 04:00（服务器时间）\n"
        "2.「行军者的报到」馈赠活动\n· 活动时间：2026/12/16 12:00（服务器时间） - 版本更新维护前\n"
        "■ 活动及玩法更新\n"
    )
    items = version_activity_candidates("「穿越甚大蘑境与你相逢」版本更新说明", text)
    assert [row["start"]["day"] for row in items] == ["2026-12-09", "2026-12-31"]


def test_endfield_gameplay_section_can_contain_a_separate_timed_challenge():
    from workers.endfield_review import version_activity_candidates

    text = ("■ 活动及玩法更新\n「影拓丰碑」挑战玩法更新\n"
            "同时，玩法更新后还将同步开放「丰碑揭示·暴虐」限时挑战活动\n"
            "· 活动时间：2026/12/02 12:00 - 2026/12/23 04:00（服务器时间）\n"
            "· 活动内容更新时间：2026/12/09 04:00（服务器时间）")
    item, = version_activity_candidates("版本更新说明", text)
    assert item["title"] == "「丰碑揭示·暴虐」限时挑战活动"
    assert item["start"]["day"] == "2026-12-02"
    assert item["end"]["clock"] == "04:00"
