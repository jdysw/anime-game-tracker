import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from apps.api import main
from apps.api.db import make_engine
from apps.api.models import (
    Announcement,
    AnnouncementRevision,
    Event,
    EventProposalBatch,
    EventProposalReview,
    EventRevision,
    Source,
)
from workers.official_review import review_official_source
from workers.publishers.event_history import record as record_event_revision
from workers.publishers.review import ReviewRequest, review_candidate
from workers.review_completion import complete_unreviewed


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_settled_official_candidate_is_not_recreated_when_only_images_change(tmp_path, monkeypatch, decision):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine()
    batch_id = store_batch(engine, "17", source_key="demo-cn-bili")
    review_candidate(engine, batch_id, 1, ReviewRequest(status=decision, reviewer="tester", reason="已核对原文"))
    with Session(engine) as db, db.begin():
        old_batch = db.get(EventProposalBatch, batch_id)
        candidate = old_batch.candidates[0]
        old = db.get(AnnouncementRevision, old_batch.announcement_revision_id)
        changed = AnnouncementRevision(announcement_id=old.announcement_id, digest="added-image", title=old.title,
                                       url=old.url, body=old.body + "\nhttps://i0.hdslb.com/bfs/new_dyn/notice.png",
                                       observed_at=old.observed_at, content_kind="official_media")
        db.add(changed)
        db.flush()
        new_id = changed.id
    result = review_official_source(
        engine, "demo-cn-bili", "tests", "tester", lambda title, body: [candidate],
        include_unrecognized_media=True,
    )
    assert result == {"published": 0, "needs_review": 0}
    with Session(engine) as db, db.begin():
        trace = db.scalar(select(EventProposalBatch).filter_by(announcement_revision_id=new_id))
        assert trace.model == "settled-trace-v1"
        carried = db.scalar(select(EventProposalReview).filter_by(batch_id=trace.id))
        assert carried.status == "carried" and carried.request["original_batch_id"] == batch_id
        rev = db.get(AnnouncementRevision, new_id)
        rev.ocr_status = "done"
        rev.ocr_text = "图片中的新活动证据"
    result = review_official_source(
        engine, "demo-cn-bili", "ocr", "tester",
        lambda title, body: [{**candidate, "title": "OCR新候选", "start": None, "end": None}],
        use_ocr=True,
    )
    assert result["needs_review"] == 1


def store_batch(engine, day, *, source_key="demo", game="样例", region="CN", clock="06:00", title="公开样例"):
    observed_at = "2026-12-01T12:00:00.000000+00:00"
    quote = f"2026年12月{day}日{clock}至12:00"
    with Session(engine) as db, db.begin():
        announcement = db.scalar(select(Announcement).filter_by(source_key=source_key))
        if announcement is None:
            db.add(Source(key=source_key, name="虚构来源", game=game, url="https://example.com", region=region))
            db.flush()
            announcement = Announcement(source_key=source_key, external_id="1", observed_at=observed_at)
            db.add(announcement)
            db.flush()
        revision = AnnouncementRevision(
            announcement_id=announcement.id, digest=day, title=title,
            url=f"https://example.com/news/{source_key}", body="虚构维护\n" + quote,
            observed_at=observed_at, content_kind="official_article",
        )
        db.add(revision)
        db.flush()
        candidate = {
            "kind": "activity", "title": "模型候选", "title_quote": "虚构维护",
            "start": {"day": f"2026-12-{day}", "clock": clock, "year_inferred": False, "quote": quote},
            "end": {"day": f"2026-12-{day}", "clock": "12:00", "year_inferred": False, "quote": quote},
        }
        batch = EventProposalBatch(
            announcement_revision_id=revision.id, extractor="tests", model="tests", created_at=observed_at,
            candidates=[candidate, {**candidate, "start": None, "end": None}, candidate],
        )
        db.add(batch)
        db.flush()
        return batch.id


def test_review_publication_rejects_stale_items_and_preserves_event_identity(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine()
    monkeypatch.setattr(main, "engine", engine)
    review = ReviewRequest(status="approved", reviewer="tester", kind="version", title="已审核维护")
    rejection = ReviewRequest(status="rejected", reviewer="tester", reason="没有日期")
    month = {"start": "2026-12-01", "end": "2027-01-01"}

    try:
        batch1 = store_batch(engine, "17")
        with TestClient(main.app) as client:
            assert client.get("/events", params=month).json() == []
            with pytest.raises(ValueError, match="缺少.*开始日期"):
                review_candidate(engine, batch1, 2, review)
            rejected = review_candidate(engine, batch1, 2, rejection)
            assert rejected[1] is None
            with pytest.raises(ValueError, match="已有审核决定"):
                review_candidate(engine, batch1, 2, review)
            first = review_candidate(engine, batch1, 1, review)
            assert review_candidate(engine, batch1, 1, review) == first
            event_id = first[1]
            row, = client.get("/events", params=month).json()
            assert (row["id"], row["title"], row["kind"], row["starts_on"], row["starts_at"]) == (
                event_id, "已审核维护", "version", "2026-12-17", "06:00",
            )

            batch2 = store_batch(engine, "18")
            with pytest.raises(ValueError, match="公告已修订"):
                review_candidate(engine, batch1, 3, review)
            row, = client.get("/events", params=month).json()
            assert row["starts_on"] == "2026-12-17"
            replacement = review.model_copy(update={"event_id": event_id})
            assert review_candidate(engine, batch2, 1, replacement)[1] == event_id
            with pytest.raises(ValueError, match="当前公告版本审核发布"):
                review_candidate(engine, batch2, 3, replacement)
            row, = client.get("/events", params=month).json()
            assert (row["id"], row["starts_on"], row["ends_at"]) == (event_id, "2026-12-18", "12:00")
            history = client.get(f"/events/{event_id}/history").json()
            assert [item["starts_on"] for item in history] == ["2026-12-18", "2026-12-17"]
            assert "12月17日" in history[1]["evidence"]["excerpt"]
            assert "12月18日" in history[0]["evidence"]["excerpt"]
        with Session(engine) as db:
            assert db.scalar(select(func.count()).select_from(EventProposalReview)) == 3
            assert db.scalar(select(func.count()).select_from(Event)) == 1
    finally:
        engine.dispose()


def test_link_preserves_one_event_and_keeps_each_versions_sources(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine()
    monkeypatch.setattr(main, "engine", engine)
    review = ReviewRequest(status="approved", reviewer="tester", kind="activity")
    show_all = {"hide_other_activities": "false"}
    month = {"start": "2026-12-01", "end": "2027-01-01", **show_all}

    try:
        primary = store_batch(engine, "17")
        support = store_batch(engine, "17", source_key="support", title="另一篇公告")
        other_game = store_batch(engine, "17", source_key="other-game", game="另一个游戏")
        other_region = store_batch(engine, "17", source_key="other-region", region="JP")
        different_time = store_batch(engine, "17", source_key="different-time", clock="07:00")
        _, event_id = review_candidate(engine, primary, 1, review)
        link = review.model_copy(update={"link_event_id": event_id})

        with pytest.raises(ValueError, match="可能重复"):
            review_candidate(engine, support, 1, review)
        with pytest.raises(ValueError, match="时间与现有事件不一致"):
            review_candidate(engine, different_time, 1, link)
        for unrelated in (other_game, other_region):
            with pytest.raises(ValueError, match="同一游戏和地区"):
                review_candidate(engine, unrelated, 1, link)

        decision = review_candidate(engine, support, 1, link)
        assert decision[1] == event_id
        assert review_candidate(engine, support, 1, link) == decision
        with TestClient(main.app) as client:
            row, = client.get("/events", params=month).json()
            assert row["id"] == event_id
            history = client.get(f"/events/{event_id}/history", params=show_all).json()
            source, = history[0]["related_sources"]
            assert source["title"] == "另一篇公告"
            assert "12月17日" in source["excerpt"]

            support2 = store_batch(engine, "17", source_key="support", title="另一篇公告的新版本")
            review_candidate(engine, support2, 1, link)
            history = client.get(f"/events/{event_id}/history", params=show_all).json()
            assert [entry["title"] for entry in history[0]["related_sources"]] == ["另一篇公告的新版本"]

            revised = store_batch(engine, "18")
            review_candidate(engine, revised, 1, review.model_copy(update={"event_id": event_id}))
            history = client.get(f"/events/{event_id}/history", params=show_all).json()
            assert [row["starts_on"] for row in history] == ["2026-12-18", "2026-12-17"]
            assert history[0]["related_sources"] == []
            assert history[1]["related_sources"][0]["title"] == "另一篇公告的新版本"

            sibling = store_batch(engine, "18", source_key="sibling")
            with pytest.raises(ValueError, match="可能重复"):
                review_candidate(engine, sibling, 1, review)
            separate = ReviewRequest(status="approved", reviewer="tester", distinct=True, reason="不同的活动")
            assert review_candidate(engine, sibling, 1, separate)[1] != event_id
            assert len(client.get("/events", params=month).json()) == 2
    finally:
        engine.dispose()


def test_admin_api_shows_automatic_decisions_and_preserves_terminal_reviews(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    monkeypatch.delenv("TRACKER_ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("TRACKER_ADMIN_USER", "operator")
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine()
    monkeypatch.setattr(main, "engine", engine)

    try:
        original = store_batch(engine, "17")
        current = store_batch(engine, "18")
        assert complete_unreviewed(engine) == {"withheld": 3}
        assert complete_unreviewed(engine) == {"withheld": 0}
        review_candidate(engine, current, 1, ReviewRequest(status="approved", reviewer="自动审核"))
        base = f"/admin/batches/{current}"
        decision = base + "/candidates/1/decision"
        with TestClient(main.app) as client:
            assert client.get("/admin/batches").status_code == 503
            token = "test-only-admin-token-012345"
            monkeypatch.setenv("TRACKER_ADMIN_TOKEN", token)
            assert client.get("/admin/batches").status_code == 401
            assert client.get(base, headers={"Authorization": "Bearer wrong"}).status_code == 401
            headers = {"Authorization": f"Bearer {token}"}
            response = client.get("/admin/batches", headers=headers)
            assert response.headers["cache-control"] == "no-store"
            assert [batch["id"] for batch in response.json()["batches"]] == [current, original]
            assert client.get("/admin/batches?pending=true", headers=headers).json()["batches"] == []
            assert client.get("/admin/batches?withheld=true", headers=headers).json()["batches"][0]["withheld"] == 2
            history = client.get("/admin/batches?pending=false", headers=headers).json()["batches"]
            assert [(batch["id"], batch["current"]) for batch in history] == [(current, True), (original, False)]
            assert client.post(decision, json={"status": "rejected", "reason": "越权测试"}).status_code == 401
            assert client.post(decision, headers=headers,
                               json={"status": "rejected", "reason": "已结案记录不可覆盖"}).status_code == 422
            detail = client.get(base, headers=headers).json()
            assert detail["candidates"][0]["review"]["reviewer"] == "自动审核"
            assert detail["candidates"][0]["review"]["status"] == "approved"
            assert detail["candidates"][1]["review"]["status"] == "withheld"
            target = base + "/candidates/2/decision"
            payload = {"status": "rejected", "reason": "旧页面", "fingerprint": detail["candidates"][1]["fingerprint"]}
            with Session(engine) as db, db.begin():
                batch = db.get(EventProposalBatch, current)
                batch.candidates = list(reversed(batch.candidates[:2])) + batch.candidates[2:]
            assert client.post(target, headers=headers, json=payload).status_code == 409
            payload["fingerprint"] = client.get(base, headers=headers).json()["candidates"][1]["fingerprint"]
            assert client.post(target, headers=headers, json=payload).status_code == 200
    finally:
        engine.dispose()


def test_event_history_deduplicates_cosmetic_revisions_and_avoids_redundant_writes(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine()
    monkeypatch.setattr(main, "engine", engine)

    try:
        batch_id = store_batch(engine, "17")
        _, event_id = review_candidate(engine, batch_id, 1, ReviewRequest(status="approved", reviewer="自动审核"))

        # Write-side guard: recording same evidence & schedule with enriched title/excerpt updates latest row in place.
        with Session(engine) as db, db.begin():
            ev = db.get(Event, event_id)
            ev.title = "规范化卡池标题 · 角色"
            record_event_revision(db, ev, ev.evidence_id, active=True, replace_primary=False, excerpt="补充后的摘要")
            revs = db.scalars(select(EventRevision).where(EventRevision.event_id == event_id)).all()
            assert len(revs) == 1
            assert revs[0].title == "规范化卡池标题 · 角色"
            assert revs[0].evidence_excerpt == "补充后的摘要"

            # Legacy older row + newer normalized row with identical schedule & announcement.
            revs[0].title = "旧公告标题"
            revs[0].evidence_excerpt = "旧摘要"
            db.add(EventRevision(
                event_id=event_id,
                evidence_id=ev.evidence_id,
                active=True,
                title="规范化卡池标题 · 角色",
                kind=ev.kind,
                starts_on=ev.starts_on,
                ends_on=ev.ends_on,
                starts_at=ev.starts_at,
                ends_at=ev.ends_at,
                evidence_excerpt="补充后的摘要",
            ))

        with TestClient(main.app) as client:
            history = client.get(f"/events/{event_id}/history", params={"hide_other_activities": "false"}).json()
            assert len(history) == 1
            assert history[0]["title"] == "规范化卡池标题 · 角色"
            assert history[0]["evidence"]["excerpt"] == "补充后的摘要"

            # Real schedule change from a new revision still shows both entries.
            revised_batch = store_batch(engine, "18")
            review_candidate(
                engine, revised_batch, 1,
                ReviewRequest(status="approved", reviewer="自动审核", event_id=event_id),
            )
            updated_history = client.get(f"/events/{event_id}/history", params={"hide_other_activities": "false"}).json()
            assert len(updated_history) == 2
            assert [row["starts_on"] for row in updated_history] == ["2026-12-18", "2026-12-17"]
    finally:
        engine.dispose()


@pytest.mark.parametrize("day,expected", [("17", "carried"), ("copy", "carried"), ("18", "withheld")])
def test_rejection_survives_extractor_and_copy_changes(tmp_path, monkeypatch, day, expected):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine()
    first = store_batch(engine, "17")
    review_candidate(engine, first, 1, ReviewRequest(status="rejected", reviewer="operator", reason="非日程"))
    latest = store_batch(engine, day) if day == "18" else first
    with Session(engine) as db, db.begin():
        batch = db.get(EventProposalBatch, latest)
        candidate = batch.candidates[0]
        if day == "copy":
            old = db.get(AnnouncementRevision, batch.announcement_revision_id)
            db.add(AnnouncementRevision(announcement_id=old.announcement_id, digest="copy", title=old.title,
                                        body=old.body + " 欢迎参加", url=old.url, observed_at=old.observed_at,
                                        content_kind=old.content_kind))
    review_official_source(engine, "demo", "other", "auto", lambda title, body: [candidate])
    with Session(engine) as db:
        assert not db.scalar(select(Event.id))
        assert db.scalar(select(EventProposalReview.status).join(EventProposalBatch)
                         .where(EventProposalBatch.extractor == "other")) == expected
    engine.dispose()


def test_single_remaining_pool_never_overwrites_its_sibling(tmp_path, monkeypatch):
    from datetime import UTC, datetime

    from workers.gacha_core_review import run_gacha_core_review
    from workers.quality import quality_issues

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine()
    for day, title in [("17", "星海 & 远山 · 甲 / 乙"), ("18", "星海 · 甲")]:
        batch_id = store_batch(engine, day, source_key="gacha-core-cn", game="异环", title=title)
        with Session(engine) as db, db.begin():
            rev = db.get(AnnouncementRevision, db.get(EventProposalBatch, batch_id).announcement_revision_id)
            rev.body = "游戏：异环\n卡池时间：2026-12-17 10:00 ~ 2026-12-23 10:00\nUP角色：甲 / 乙"
        run_gacha_core_review(engine)
    with Session(engine) as db:
        assert list(db.scalars(select(Event.title).order_by(Event.id))) == ["星海 · 甲", "远山 · 乙"]
        assert ("events", "verify_removed:2") in quality_issues(db, datetime.now(UTC))
    engine.dispose()


def test_publish_actions_and_revision_evidence(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine()
    for day, expected in [("17", "created"), ("18", "updated")]:
        batch_id = store_batch(engine, day)
        with Session(engine) as db:
            candidate = db.get(EventProposalBatch, batch_id).candidates[0]
        stats = {}
        for action in (expected, "unchanged"):
            review_official_source(engine, "demo", "structured", "auto", lambda title, body, *, item=candidate: [item],
                                   stats=stats)
            assert stats[action] == 1
            assert stats["failed"] == stats["needs_review"] == 0
    with Session(engine) as db:
        latest = db.scalar(select(EventProposalReview).order_by(EventProposalReview.id.desc()))
        audit = latest.request["audit"]
        assert audit["action"] == "updated"
        assert audit["before"]["starts_on"] == "2026-12-17"
        assert audit["after"]["starts_on"] == "2026-12-18"
    engine.dispose()
