from datetime import date

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from apps.api import main
from apps.api.db import Base
from apps.api.models import Event
from workers.collectors import ffxiv
from workers.ffxiv_review import ffxiv_candidates, run_ffxiv_review
from workers.publishers.ingest import ingest


def test_official_ffxiv_api_to_public_calendar(monkeypatch):
    articles = {
        1: ("第94期制作人来信转播 12月4日上演！",
            "<p>直播时间</p><p>北京时间 2026年12月4日 19:00~</p>"),
        2: ("12月1日全区全服更新维护公告",
            "<p>预计维护时间：2026年12月1日13:00-12月3日13:00</p>"
            "<p>-更新客户端版本至2026.11.25.0000.0000（7.59版本）</p>"),
        3: ("莫古莫古★大收集 第2阶段 限时开启！",
            "<p><span>活动时间：2026年12月1</span><span>日16:00～2027年1月12日15:59</span></p>"),
        4: ("粉丝节官方转播", "<p>转播节目单</p><p>※以下时间均为北京时间。</p>"
            "<p>· 12月4日</p><table>"
            "<tr><td>20:00～21:00</td><td>　</td><td>主题演讲</td><td>〇</td></tr>"
            "<tr><td>23:30～00:30</td><td>开发者座谈会</td></tr></table>"
            "<p>20:00～21:00 主题演讲</p>"),
        5: ("7.59版本更新笔记公开", "<p>2026年11月25日更新此公告。</p>"),
        6: ("最终幻想XIV 制作人来信 关于冒险准备活动", "<p>2026年11月25日公布。</p>"),
        7: ("bilibili特别活动-光之战士激励计划启动！", "<p>活动时间：2026年12月1日–12月5日</p>"),
        8: ("抖音特别活动-抖音创作者激励第十五期！", "<p>活动时间：2026年12月1日–12月5日</p>"),
    }

    def article_row(article_id):
        return {"Id": article_id, "Title": articles[article_id][0], "PublishDate": "2026/11/25 16:30:00"}

    details_requested = []

    def handle(request):
        assert request.url.host == "cqnews.web.sdo.com"
        assert request.url.params["gameCode"] == "ff"
        if request.url.path.endswith("/newsList"):
            assert "8324" in request.url.params["CategoryCode"]
            ids = list(articles) if request.url.params["pageIndex"] == "0" else [1, 4]
            return httpx.Response(200, json={"Code": "0", "Data": [article_row(item) for item in ids]})
        assert request.url.path.endswith("/newsDetail")
        article_id = int(request.url.params["id"])
        details_requested.append(article_id)
        return httpx.Response(200, json={"Code": "0", "Data": {
            **article_row(article_id), "Content": articles[article_id][1],
        }})

    async_client = httpx.AsyncClient
    monkeypatch.setattr(ffxiv.httpx, "AsyncClient",
                        lambda **kwargs: async_client(transport=httpx.MockTransport(handle), **kwargs))
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)
    assert ingest(engine, None, **ffxiv.FFXIV_SOURCE)["announcements"] == 5
    assert sorted(details_requested) == [1, 2, 3, 4, 6]
    assert run_ffxiv_review(engine) == {"published": 5, "needs_review": 1}
    assert run_ffxiv_review(engine)["published"] == 0
    with Session(engine) as db, db.begin():
        original = db.scalar(select(Event).where(Event.kind == "activity"))
        archived_creator_event = Event(
            announcement_id=original.announcement_id, evidence_id=original.evidence_id, event_key="old-creator",
            kind="activity", title=articles[7][0], starts_on=date(2026, 12, 1), active=True,
        )
        db.add(archived_creator_event)
        db.flush()
        archived_creator_id = archived_creator_event.id

    with TestClient(main.app) as client:
        assert client.get("/games").json() == ["最终幻想14"]
        params = {"start": "2026-12-01", "end": "2027-01-14"}
        events = sorted(client.get("/events", params=params).json(),
                        key=lambda event: (event["starts_on"], event["starts_at"]))
        assert [(item["kind"], item["starts_on"], item["starts_at"]) for item in events] == [
            ("activity", "2026-12-01", "16:00"),
            ("version", "2026-12-03", "13:00"),
            ("livestream", "2026-12-04", "19:00"),
            ("livestream", "2026-12-04", "20:00"),
            ("livestream", "2026-12-04", "23:30"),
        ]
        assert events[0]["ends_on"] == "2027-01-12"
        assert events[1]["title"] == "7.59版本更新（预计）"
        assert events[3]["ends_at"] == "21:00"
        assert events[4]["ends_at"] is None
        assert events[2]["evidence"]["url"].endswith("/newscont/1")
        assert "2026年12月4日 19:00" in events[2]["evidence"]["excerpt"]
        for endpoint in ("relations", "history"):
            assert client.get(f"/events/{archived_creator_id}/{endpoint}",
                              params={"hide_other_activities": False}).status_code == 404
    engine.dispose()


def test_ffxiv_does_not_use_registration_or_publication_as_schedule():
    startless, = ffxiv_candidates("粉丝节主题演讲官方转播！",
                                  "发布日期：2026/11/25 16:30:00\n抽选登记时间：2026年11月28日 14:00")
    assert startless["start"] is None
    postponed, = ffxiv_candidates("特别直播",
                                  "直播时间：2026年12月4日 19:00\n直播时间调整至另行通知")
    assert postponed["start"] is None
    release, = ffxiv_candidates("7.58版本 11月10日正式上线",
                                "发布日期：2026/11/03 18:29:39\n7.58版本将于11月10日正式上线，敬请期待！")
    assert release["start"]["day"] == "2026-11-10"
    assert release["start"]["clock"] is None


def test_ffxiv_special_site_version_release_and_undated_teaser():
    title = "8.0版本「银海之天舟」专题站新情报公开"
    assert ffxiv.announcement_kind(title) == "version"

    dated, = ffxiv_candidates(
        title,
        "发布日期：2026/10/31 17:48:14\n8.0版本「银海之天舟」将于2027年2月23日上线，抢先体验计划于2027年2月19日开始。",
    )
    assert dated["kind"] == "version"
    assert dated["title"] == "8.0版本「银海之天舟」"
    assert dated["start"]["day"] == "2027-02-23"

    assert ffxiv_candidates(title, "发布日期：2026/07/26 00:01:54\n公开了新截图与原画。") == []
