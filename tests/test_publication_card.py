from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from apps.api import main
from apps.api.models import Announcement, AnnouncementRevision, Source, Event, EventProposalBatch
from workers.bilibili_dynamics_review import bilibili_dynamic_candidates


def test_publication_card(engine, monkeypatch):
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setenv("TRACKER_ADMIN_TOKEN", "a" * 32)
    monkeypatch.setenv("TRACKER_ADMIN_USER", "editor")
    title = "「她心、炉芯」限时独白开场"
    body = ("限定5星动机「石中流火之谜」限时登场！\n◇【开放时间】\n"
            "◆  服务器开放后 ~ 2027年1月4日 11:59:59（服务器时间）\n"
            "将于2026年12月14日全球同步开启公测")
    card, = bilibili_dynamic_candidates("silverpalace", title, body)
    assert card["title"] == "「她心、炉芯」限时独白 · 石中流火之谜"
    assert card["start"]["day"] == "2026-12-14"
    assert card["end"]["clock"] == "11:59"
    assert not any(c["start"] for c in bilibili_dynamic_candidates("silverpalace", title, body.split("将于")[0]))
    url = "https://t.bilibili.com/123"
    with Session(engine) as db, db.begin():
        db.add(Source(key="silverpalace-cn-bili", game="白银之城", name="官方", region="CN", url=url))
        db.flush()
        db.add(Announcement(id=1, source_key="silverpalace-cn-bili", external_id="123", observed_at="2026-12-12"))
        db.flush()
        db.add(AnnouncementRevision(id=1, announcement_id=1, title=title, url=url, body=body,
                                    digest="a"*64, observed_at="2026-12-12"))
    with TestClient(main.app) as client:
        route = "/admin/publications"
        assert client.post(route, json={}).status_code == 401
        client.headers.update({"Authorization": "Bearer " + "a"*32})
        source = client.get("/admin/publication-source", params={"url": url}).json()
        payload = dict(card, revision_id=source["id"], reason="复核原文")
        assert client.post(route, json=dict(payload, title_quote="伪造")).status_code == 422
        result = client.post(route, json=payload)
        assert result.status_code == 200, result.text
        assert client.post(route, json=payload).json() == result.json()
    with Session(engine) as db:
        assert db.query(EventProposalBatch).count() == 1
        event = db.query(Event).one()
        assert (event.title, event.evidence_id, event.ends_at) == (card["title"], 1, "11:59")

