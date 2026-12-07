import json
from datetime import date

import httpx
import openai
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db import make_engine
from apps.api.models import Announcement, AnnouncementRevision, Event, EventProposalBatch, Source
from workers.extract_cli import extract_revision
from workers.processors.proposals import Proposals, ground_proposals

BODY = "虚构更新维护\n2026年12月02日06:00 ~ 12:00\n冬季竞赛\n12月02日12:00 - 12月23日03:59"

DATA = {"events": [
    {"kind": "version", "title": "版本维护", "title_quote": "虚构更新维护",
     "start": {"day": "2026-12-02", "clock": "06:00", "year_inferred": False,
               "quote": "2026年12月02日06:00 ~ 12:00"},
     "end": {"day": "2026-12-02", "clock": "12:00", "year_inferred": False,
             "quote": "2026年12月02日06:00 ~ 12:00"}},
    {"kind": "activity", "title": "冬季竞赛", "title_quote": "冬季竞赛",
     "start": {"day": "2026-12-02", "clock": "12:00", "year_inferred": True, "quote": "12月02日12:00"},
     "end": {"day": "2026-12-23", "clock": "03:59", "year_inferred": True, "quote": "12月23日03:59"}},
]}


def test_instructor_proposals_are_stored_without_publishing(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    monkeypatch.setenv("TRACKER_LLM_BASE_URL", "https://provider.example/v1")
    monkeypatch.setenv("TRACKER_LLM_API_KEY", "offline-test")
    monkeypatch.setenv("TRACKER_LLM_OUTPUT_MODE", "json_schema")
    monkeypatch.setenv("TRACKER_LLM_REASONING_EFFORT", "none")
    calls = []

    def fake_completion(request):
        body = json.loads(request.content)
        calls.append(body)
        assert request.url.path == "/v1/chat/completions"
        assert body["response_format"]["type"] == "json_schema"
        assert body["reasoning_effort"] == "none"
        return httpx.Response(200, json={
            "id": "test", "object": "chat.completion", "created": 1, "model": "offline",
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": json.dumps(DATA)}}],
        })

    class MockOpenAI(openai.OpenAI):
        def __init__(self, **kwargs):
            http_client = httpx.Client(transport=httpx.MockTransport(fake_completion))
            super().__init__(http_client=http_client, **kwargs)

    monkeypatch.setattr(openai, "OpenAI", MockOpenAI)
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine()
    observed_at = "2026-12-01T12:00:00.000000+00:00"
    try:
        with Session(engine) as db, db.begin():
            db.add(Source(key="demo", name="虚构来源", game="样例", url="https://example.com", region="CN"))
            db.flush()
            announcement = Announcement(source_key="demo", external_id="1", observed_at=observed_at)
            db.add(announcement)
            db.flush()
            revision = AnnouncementRevision(
                announcement_id=announcement.id, digest="first", title="虚构日程",
                url="https://example.com/news", body=BODY, observed_at=observed_at,
                content_kind="official_article",
            )
            db.add(revision)
            db.flush()
            revision_id = revision.id

        batch_id = extract_revision(engine, revision_id, "offline")
        assert extract_revision(engine, revision_id, "offline") == batch_id
        assert len(calls) == 1
        with Session(engine) as db:
            batch = db.get(EventProposalBatch, batch_id)
            version, activity = batch.candidates
            start = version["start"]
            offset = start["evidence"]["offset"]
            assert BODY[offset:offset + start["evidence"]["length"]] == start["quote"]
            assert activity["end"]["year_inferred"] is True
            assert db.scalars(select(Event)).first() is None
    finally:
        engine.dispose()


def test_evidence_rejects_mismatched_date_even_when_quote_exists():
    proposals = Proposals.model_validate(DATA)
    proposals.events[0].start = proposals.events[0].start.model_copy(update={
        "quote": "12月23日03:59",
    })
    with pytest.raises(ValueError, match="日期"):
        ground_proposals(proposals, BODY, "虚构公告")


def test_repeated_schedule_is_located_near_its_own_section():
    body = "前一期 12月02日12:00\n" + BODY
    _, activity = ground_proposals(Proposals.model_validate(DATA), body, "虚构公告")
    assert activity["start"]["evidence"]["offset"] == body.rindex("12月02日12:00")


def test_date_clock_cannot_be_borrowed_and_inferred_year_must_match_reference():
    proposals = Proposals.model_validate(DATA)
    activity = proposals.events[1]
    activity.start = activity.start.model_copy(update={
        "clock": "03:59", "quote": "12月02日12:00 - 12月23日03:59",
    })
    with pytest.raises(ValueError, match="时刻"):
        ground_proposals(proposals, BODY, "虚构公告", reference_day=date(2026, 12, 1))
    proposals = Proposals.model_validate(DATA)
    proposals.events[1].start = proposals.events[1].start.model_copy(update={"day": date(2032, 12, 2)})
    with pytest.raises(ValueError, match="年份"):
        ground_proposals(proposals, BODY, "虚构公告", reference_day=date(2026, 12, 1))
