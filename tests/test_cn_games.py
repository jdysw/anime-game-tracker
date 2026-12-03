from datetime import date
from hashlib import sha256

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from apps.api.db import Base
from apps.api.models import Announcement, AnnouncementRevision, Event, EventProposalReview, Source
from workers.cn_games_review import cn_official_candidates, re1999_weibo_candidates, run_cn_game_review
from workers.collectors.nte import parse_nte_article, parse_nte_index
from workers.collectors.re1999 import parse_re1999_payload
from workers.collectors.re1999_weibo import parse_weibo_article
from workers.collectors.wuwa import parse_wuwa_article
from workers.tasks import scheduled_collections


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
