from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db import make_engine
from apps.api.models import Announcement, AnnouncementRevision, Event, EventProposalBatch, EventRevision, Source
from workers.arknights_auto import official_candidates, run_auto_review, section_candidates, story_version_candidates


def test_story_versions_use_content_opening_and_label_reruns():
    footer = "\n【明日方舟】运营组\n2026年11月27日"
    for heading, time_line, expected in [
        ("全新SideStory「冬日例子」开启", "活动时间：12月02日 12:00 - 12月23日 03:59", "SideStory「冬日例子」"),
        ("故事集「冬日例子」限时开启", "关卡开放时间：12月02日 12:00 - 12月09日 03:59", "故事集「冬日例子」"),
        ("主题曲「相变临界」开放", "活动说明：12月02日 12:00 - 12月16日 03:59期间，主题曲EP17〖相变临界〗关卡门槛将限时降低",
         "主线 EP17「相变临界」"),
    ]:
        body = f"一、{heading}\n{time_line}\n二、限时商店\n开放时间：12月03日 04:00" + footer
        item, = story_version_candidates("官方活动公告", body)
        assert item["kind"] == "version" and item["title"] == expected
        assert item["start"]["day"] == "2026-12-02" and item["start"]["clock"] == "12:00"
        assert item["end"]["day"] > item["start"]["day"]
    for kind in ("SideStory", "故事集", "主题曲"):
        row, = story_version_candidates("官方活动公告",
            f"一、{kind}「旧活动」复刻开启\n活动时间：12月02日 12:00" + footer)
        assert row["kind"] == "version" and row["title"].endswith("（复刻）")


def test_historical_arknights_notice_uses_signature_year():
    from workers.processors.proposals import announcement_reference_day

    text = "一、故事集「十字路口」限时开启\n关卡开放时间：03月10日 12:00\n〖明日方舟〗运营组\n2026年3月5日"
    assert announcement_reference_day(text, "2026-12-11T12:54:17+00:00").isoformat() == "2026-03-05"


def test_main_story_uses_premiere_end_before_later_shop_window():
    body = ("一、主题曲「相变临界」开放\n"
            "活动说明：05月01日 12:00 - 05月15日 03:59期间，主题曲EP17〖相变临界〗关卡门槛将限时降低\n"
            "开放时间：05月01日 12:00 - 05月22日 03:59\n【明日方舟】运营组\n2026年04月25日")
    row, = story_version_candidates("周年庆活动预告", body)
    assert row["end"]["day"] == "2026-05-15"


def test_official_activity_year_and_ambiguity():
    title = "[活动预告]SideStory「冬日例子」限时活动即将开启"
    body = "一、SideStory「冬日例子」开启\n活动时间：12月31日 12:00 - 01月02日 03:59\n【明日方舟】运营组\n2026年12月20日"
    candidate, = official_candidates(title, body)
    assert (candidate["start"]["day"], candidate["end"]["day"]) == ("2026-12-31", "2027-01-02")
    assert official_candidates(title, body.rsplit("\n", 2)[0])[0]["start"] is None
    assert official_candidates(title, body + "\n该活动取消，本次取消该活动。")[0]["start"] is None
    assert official_candidates("12月02日停机维护结束公告", body) == []


def test_distinct_sections_share_times_without_borrowing_a_window():
    title = "[活动预告]SideStory「冬日例子」限时活动即将开启"
    body = "\n".join((
        "一、SideStory「冬日例子」开启", "活动时间：12月02日 12:00 - 12月23日 03:59",
        "【夜市】", "开放时间：12月02日 12:00 - 12月23日 03:59",
        "二、寻访限时上架", "活动时间：12月02日 12:00 - 12月16日 03:59",
        "三、复刻时装限时上架",
        "四、采购中心可兑换内容追加", "更新时间：12月02日 12:00",
        "【明日方舟】运营组", "2026年11月27日",
    ))
    candidates = section_candidates(title, body)
    assert [item["title"] for item in candidates] == ["【夜市】", "寻访限时上架"]
    assert [item["end"]["day"] for item in candidates] == ["2026-12-23", "2026-12-16"]


def test_auto_review_updates_the_same_event_and_keeps_unknown_dates_pending(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine()
    observed_at = "2026-12-01T10:00:00.000000+00:00"
    try:
        with Session(engine) as db, db.begin():
            db.add(Source(key="arknights-cn", name="官网", game="明日方舟", region="CN", url="https://example.com"))
            db.flush()
            main, uncertain = [Announcement(source_key="arknights-cn", external_id=key, observed_at=observed_at)
                               for key in ("maintenance", "newsletter")]
            db.add_all([main, uncertain])
            db.flush()
            main_id = main.id
            db.add(AnnouncementRevision(
                announcement_id=uncertain.id, digest="news", title="制作组通讯", url="https://example.com/2",
                body="限时活动将在上旬开放", observed_at=observed_at, content_kind="official_article",
            ))

        for day in ("02", "03"):
            with Session(engine) as db, db.begin():
                db.add(AnnouncementRevision(
                    announcement_id=main_id, digest=day, title="版本更新停机维护公告", url="https://example.com/1",
                    body=f"维护时间：\n2026年12月{day}日06:00 ~ 12:00",
                    observed_at=observed_at, content_kind="official_article",
                ))
            assert run_auto_review(engine) == {"published": 1, "needs_review": 1, "ignored": 0, "duplicates_closed": 0}
            assert run_auto_review(engine)["published"] == 0
        with Session(engine) as db:
            event, = db.scalars(select(Event)).all()
            assert event.starts_on.isoformat() == "2026-12-03"
            assert [version.starts_on.day for version in db.scalars(select(EventRevision).order_by(EventRevision.id))] == [2, 3]
            assert len(db.scalars(select(EventProposalBatch)).all()) == 3
    finally:
        engine.dispose()
