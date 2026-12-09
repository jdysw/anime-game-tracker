import asyncio
from datetime import date
from hashlib import sha256

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from apps.api.db import Base
from apps.api.models import Announcement, AnnouncementRevision, Event, EventProposalReview, Source
from workers.cn_games_review import cn_official_candidates, re1999_weibo_candidates, run_cn_game_review
from workers.collectors.nte import parse_nte_article, parse_nte_index
from workers.collectors.re1999 import parse_re1999_payload
from workers.collectors.re1999_weibo import AUTHOR_CERTIFICATION, AUTHOR_URL, parse_weibo_article, read_official_weibo
from workers.collectors.wuwa import parse_wuwa_article
from workers.tasks import scheduled_collections


def test_sina_partial_redirect_preserves_other_articles(monkeypatch):
    seen = []
    real_client = httpx.AsyncClient
    valid_article = (
        f'<div class="user-meta">{AUTHOR_CERTIFICATION}'
        '<span class="pub-time">26-12-10 01:00</span></div>'
        '<article class="article-content"><p>活动公告</p></article>'
    )

    def handle(request):
        seen.append(request.url)
        path = request.url.path
        if path.startswith("/media/"):
            links = "".join(f'<a href="/news/detail/{i}.html">公告</a>' for i in (1, 2, 3))
            return httpx.Response(200, text=AUTHOR_CERTIFICATION + links)
        if path.endswith("/1.html"):
            return httpx.Response(302, headers={"Location": "https://example.test/login"})
        if path.endswith("/2.html"):
            return httpx.Response(302, headers={"Location": "/news/detail/3.html"})
        return httpx.Response(200, text=valid_article)

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real_client(
        **kwargs, transport=httpx.MockTransport(handle),
    ))
    skipped = []
    items = asyncio.run(read_official_weibo(AUTHOR_URL, AUTHOR_CERTIFICATION, skipped_articles=skipped))
    assert [item.url for item in items] == ["https://www.sina.cn/news/detail/3.html"]
    assert skipped == [{"url": "https://www.sina.cn/news/detail/1.html", "reason": "HTTP 302"}]
    assert {url.host for url in seen} == {"www.sina.cn"}
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(read_official_weibo(
            AUTHOR_URL, AUTHOR_CERTIFICATION, article_url="https://www.sina.cn/news/detail/1.html",
        ))


def test_collectors_parse_official_payloads():
    wuwa = parse_wuwa_article({
        "articleId": 5779,
        "articleTitle": "「旧梦凋零的百合」3.8版本内容说明",
        "articleContent": "<p>维护时间：2026年11月12日 04:00 ~ 2026年11月12日 11:00</p>",
    })
    assert wuwa.external_id == "5779" and "2026年11月12日" in wuwa.body

    re_items = parse_re1999_payload({
        "code": 200,
        "data": {
            "pageData": [{
                "id": 104,
                "title": "4.1「亚特兰蒂斯谋杀案」版本更新维护公告",
                "content": "<p>【维护时间】</p><p>2026/11/5 6:00 - 2026/11/5 10:00</p>",
            }],
        },
    })
    assert len(re_items) == 1 and re_items[0].external_id == "104"

    nte_idx = parse_nte_index('var newsdataObj = {"pc": {"news": [{"title": "《异环》11月26日停服维护公告", "url": "/news/gamebroad/20261125/265226.html", "time": "2026-11-25"}]}};')
    assert nte_idx[0]["external_id"] == "265226"
    nte_item = parse_nte_article(
        "<html><body><h1>《异环》11月26日停服维护公告</h1><p>2026.11.25</p><p>11月26日06:00 - 11:00</p></body></html>",
        external_id="265226", title="《异环》11月26日停服维护公告",
        url="https://yh.wanmei.com/news/gamebroad/20261125/265226.html", pub_time="2026-11-25",
    )
    assert "11月26日06:00 - 11:00" in nte_item.body


def test_cn_games_auto_review_rules_and_schedule():
    re_c, = cn_official_candidates(
        "4.1「亚特兰蒂斯谋杀案」版本更新维护公告",
        "【维护时间】\n2026/11/5 6:00 - 2026/11/5 10:00",
    )
    assert (re_c["kind"], re_c["start"]["day"], re_c["start"]["clock"], re_c["end"]["clock"]) == (
        "version", "2026-11-05", "06:00", "10:00",
    )

    nte_c, = cn_official_candidates(
        "《异环》11月26日停服维护公告",
        "《异环》11月26日停服维护公告\n2026.11.25\n为了给各位鉴定师带来更好的游戏体验，《异环》将于\n11月26日06:00 - 11:00\n进行停服维护。",
    )
    assert (nte_c["kind"], nte_c["start"]["day"], nte_c["start"]["year_inferred"], nte_c["end"]["clock"]) == (
        "version", "2026-11-26", True, "11:00",
    )

    sched = scheduled_collections(0, 0, 0, 0, 0, 1800, 1800, 1800)
    assert set(sched) == {"wuwa-cn-archive", "re1999-cn-archive", "nte-cn-archive"}
    wuwa_c, = cn_official_candidates(
        "「旧梦凋零的百合」3.8版本内容说明",
        "✦更新维护时间：\n2026年11月12日04:00 ~ 2026年11月12日11:00（UTC+8）\n"
        "✦活动时间：2026年12月3日10:00 ~ 2026年12月21日03:59（服务器时间）",
    )
    assert wuwa_c["start"]["day"] == "2026-11-12"


def test_re1999_weibo_release_and_website_maintenance_link_to_one_version():
    url = "https://www.sina.cn/news/detail/5372009774582623.html"
    weibo = parse_weibo_article(
        url,
        '<div class="user-meta"><span class="pub-time">26-12-03 12:00</span>'
        '微博认证：重返未来：1999官方微博</div>'
        '<article class="article-content"><p>#重返未来4.2新主线# '
        '《重返未来：1999》4.2版本「荒野或仙境」将于12月10日正式开启！</p></article>',
    )
    assert weibo.external_id == sha256(url.encode()).hexdigest()
    assert weibo.title.startswith("《重返未来：1999》")
    assert not re1999_weibo_candidates(
        "4.2版本「荒野或仙境」即将登场",
        "2026-12-02 12:00\n4.2版本「荒野或仙境」PV将于12月3日12:00发布。",
    )
    schedule = scheduled_collections(0, re1999_weibo_interval=60)
    assert schedule["re1999-cn-weibo-archive"]["kwargs"]["collector"] == "re1999_weibo"

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db, db.begin():
        for key, title, body, evidence_url in (
            ("re1999-cn-weibo", weibo.title, weibo.body, weibo.url),
            ("re1999-cn", "4.2「荒野或仙境」版本更新维护公告", "2026/12/10 06:00 - 10:00",
             "https://re.bluepoch.com/home/detail.html#newsId?106"),
        ):
            db.add(Source(key=key, name=key, game="重返未来：1999", region="CN", url=evidence_url))
            announcement = Announcement(source_key=key, external_id="1", observed_at="2026-12-03T12:00:00")
            db.add(announcement)
            db.flush()
            db.add(AnnouncementRevision(
                announcement_id=announcement.id, digest=key, title=title, body=body,
                url=evidence_url, observed_at=announcement.observed_at, content_kind="official_article",
            ))
    assert run_cn_game_review(engine, "re1999_weibo") == {"published": 1, "needs_review": 0}
    assert run_cn_game_review(engine, "re1999") == {"published": 1, "needs_review": 0}
    with Session(engine) as db:
        event, = db.scalars(select(Event)).all()
        assert event.starts_on == date(2026, 12, 10)
        assert event.starts_at is None
        reviews = db.scalars(select(EventProposalReview).order_by(EventProposalReview.id)).all()
        assert [review.event_id for review in reviews] == [event.id, event.id]
        assert reviews[1].linked_event_revision_id is not None


def test_re1999_weibo_uses_activity_section_and_resolves_named_stages_across_years():
    title = "「荒野或仙境」签到活动即将开启！"
    parts = re1999_weibo_candidates(
        title,
        "2026-12-03 12:00\n" + title + "\n"
        "▶▶活动时间◀◀\n【荒野或仙境·上篇】12/10 10:00 - 12/31 4:59\n"
        "【荒野或仙境·下篇】12/31 5:00 - 1/21 4:59\n"
        "▶▶另一个安排◀◀\n1/28 5:00 - 1/29 4:59",
    )
    assert [(part["start"]["day"], part["end"]["day"]) for part in parts] == [
        ("2026-12-10", "2026-12-31"), ("2026-12-31", "2027-01-21"),
    ]


def test_shanghai_observed_day_and_date_inference_edge_cases():
    from datetime import datetime, timezone
    from workers.cn_games_review import re1999_official_candidates
    from workers.official_review import shanghai_observed_day

    # 1. Beijing midnight & year-end rollover from UTC observed_at
    assert shanghai_observed_day("2026-12-05T16:30:00+00:00") == date(2026, 12, 6)
    assert shanghai_observed_day("2026-12-31T16:30:00+00:00") == date(2027, 1, 1)
    assert shanghai_observed_day("2026-12-31T16:30:00Z") == date(2027, 1, 1)
    assert shanghai_observed_day("2026-12-31T16:30:00") == date(2027, 1, 1)
    assert shanghai_observed_day(datetime(2026, 12, 31, 16, 30, tzinfo=timezone.utc)) == date(2027, 1, 1)
    assert shanghai_observed_day("2026-12-05") == date(2026, 12, 5)

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db, db.begin():
        db.add_all([
            Source(key="re1999-cn-weibo", name="weibo", game="重返未来：1999", region="CN", url="https://weibo.com"),
            Source(key="re1999-cn", name="site", game="重返未来：1999", region="CN", url="https://re.bluepoch.com"),
        ])
        # UTC 2026-12-31 16:30 -> Shanghai 2027-01-01; 1/2 - 1/20 resolves to 2027
        a1 = Announcement(source_key="re1999-cn-weibo", external_id="utc-ny-1", observed_at="2026-12-31T16:30:00+00:00")
        # UTC 2026-12-31 16:30 -> Shanghai 2027-01-01; 12/30 - 1/20 crosses year boundary cleanly
        a2 = Announcement(source_key="re1999-cn", external_id="utc-ny-2", observed_at="2026-12-31T16:30:00+00:00")
        db.add_all([a1, a2])
        db.flush()
        db.add_all([
            AnnouncementRevision(
                announcement_id=a1.id, digest="d1", title="「新年好」活动即将开启！",
                body="▶▶活动时间◀◀\n1/2 5:00 - 1/20 4:59",
                url="https://example.test/1", observed_at=a1.observed_at, content_kind="official_article",
            ),
            AnnouncementRevision(
                announcement_id=a2.id, digest="d2", title="「跨年好」活动即将开启！",
                body="▶▶活动时间◀◀\n12/30 5:00 - 1/20 4:59",
                url="https://example.test/2", observed_at=a2.observed_at, content_kind="official_article",
            ),
        ])
    assert run_cn_game_review(engine, "re1999_weibo") == {"published": 1, "needs_review": 0}
    assert run_cn_game_review(engine, "re1999") == {"published": 1, "needs_review": 0}
    with Session(engine) as db:
        e1, e2 = db.scalars(select(Event).order_by(Event.id)).all()
        assert (e1.starts_on, e1.ends_on) == (date(2027, 1, 2), date(2027, 1, 20))
        assert (e2.starts_on, e2.ends_on) == (date(2026, 12, 30), date(2027, 1, 20))

    # 2. Cross-year range > 90 days from ref when anchored from start_day (<= 90 days duration)
    cross, = cn_official_candidates(
        "「长跨年」活动即将开启！",
        "12/20 10:00 - 3/15 4:59",
        observed_day=date(2026, 12, 6),
    )
    assert (cross["start"]["day"], cross["end"]["day"], cross["start"]["year_inferred"], cross["end"]["year_inferred"]) == (
        "2026-12-20", "2027-03-15", True, True,
    )

    # 3. Evidence priority: prose date in first 8 lines is ignored; explicit schedule keeps year_inferred=False
    prose_ignored, = cn_official_candidates(
        "「周年回馈」活动即将开启！",
        "自2024年11月1日公测以来感谢各位司辰的支持。\n▶▶活动时间◀◀\n12/10 10:00 - 12/31 4:59",
        observed_day=date(2026, 12, 6),
    )
    assert (prose_ignored["start"]["day"], prose_ignored["end"]["day"], prose_ignored["start"]["year_inferred"]) == (
        "2026-12-10", "2026-12-31", True,
    )
    explicit_full, = cn_official_candidates(
        "「明示年份」活动即将开启！",
        "发布日期：2025-11-26\n2026年12月10日10:00~2027年1月21日04:59",
        observed_day=date(2026, 12, 6),
    )
    assert (explicit_full["start"]["day"], explicit_full["end"]["day"], explicit_full["start"]["year_inferred"]) == (
        "2026-12-10", "2027-01-21", False,
    )

    # 4. Historical notice protection: explicit pub header beats observed_day; stale undated range is rejected
    hist_header, = cn_official_candidates(
        "「历史活动」活动即将开启！",
        "发布日期：2025-11-26\n12/8 5:00 - 12/22 4:59",
        observed_day=date(2026, 12, 6),
    )
    assert (hist_header["start"]["day"], hist_header["end"]["day"], hist_header["start"]["year_inferred"]) == (
        "2025-12-08", "2025-12-22", True,
    )
    stale_undated, = cn_official_candidates(
        "「陈旧无日期」活动即将开启！",
        "11/10 5:00 - 11/24 4:59",
        observed_day=date(2026, 12, 6),
    )
    assert stale_undated["start"] is None

    # 5. Time-adjustment notices: ORIGINAL_WINDOW anchors yearless adjusted range; observed_day passes end-to-end
    hist_adj, = re1999_official_candidates(
        "「历史改期」活动时间调整公告",
        "原定：2025年12月10日10:00~2025年12月31日04:59\n活动时间调整为：12/18 12:00 - 1/20 4:59",
        observed_day=date(2026, 12, 6),
    )
    assert (hist_adj["start"]["day"], hist_adj["end"]["day"], hist_adj["start"]["year_inferred"]) == (
        "2025-12-18", "2026-01-20", True,
    )

    engine2 = create_engine("sqlite://")
    Base.metadata.create_all(engine2)
    with Session(engine2) as db, db.begin():
        db.add_all([
            Source(key="re1999-cn-weibo", name="weibo", game="重返未来：1999", region="CN", url="https://weibo.com"),
            Source(key="re1999-cn", name="site", game="重返未来：1999", region="CN", url="https://re.bluepoch.com"),
        ])
        adj_wb = Announcement(source_key="re1999-cn-weibo", external_id="adj-wb", observed_at="2026-12-06T16:30:00+00:00")
        adj_site = Announcement(source_key="re1999-cn", external_id="adj-site", observed_at="2026-12-06T16:30:00+00:00")
        db.add_all([adj_wb, adj_site])
        db.flush()
        db.add_all([
            AnnouncementRevision(
                announcement_id=adj_wb.id, digest="dw", title="「微博改期」活动时间调整公告",
                body="活动时间调整为：12/18 12:00 - 1/20 4:59",
                url="https://example.test/dw", observed_at=adj_wb.observed_at, content_kind="official_article",
            ),
            AnnouncementRevision(
                announcement_id=adj_site.id, digest="ds", title="「官网改期」活动时间调整公告",
                body="活动时间调整为：12/19 12:00 - 1/21 4:59",
                url="https://example.test/ds", observed_at=adj_site.observed_at, content_kind="official_article",
            ),
        ])
    assert run_cn_game_review(engine2, "re1999_weibo") == {"published": 1, "needs_review": 0}
    assert run_cn_game_review(engine2, "re1999") == {"published": 1, "needs_review": 0}
    with Session(engine2) as db:
        ew, es = db.scalars(select(Event).order_by(Event.id)).all()
        assert (ew.starts_on, ew.ends_on) == (date(2026, 12, 18), date(2027, 1, 20))
        assert (es.starts_on, es.ends_on) == (date(2026, 12, 19), date(2027, 1, 21))
