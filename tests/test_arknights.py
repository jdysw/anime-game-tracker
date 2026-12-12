import asyncio
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from alembic import command
from alembic.config import Config
from bs4 import BeautifulSoup
from crawlee import ConcurrencySettings
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db import make_engine
from apps.api.models import Announcement, AnnouncementRevision, Event
from workers.collectors import arknights, official_pages
from workers.collectors.arknights import NEWS_URL, latest_ids, parse_article
from workers.collectors.official_pages import ArchiveUnavailable
from workers.publishers import ingest as publisher


def page(field, value, body=""):
    component = ["$", "$L19", None, {field: value}]
    payload = json.dumps([1, "e:" + json.dumps(component) + "\n"])
    return BeautifulSoup(
        f"<script>self.__next_f.push({payload})</script>{body}", "html.parser",
    )


def article(text):
    return page(
        "articleData", {"cid": "123", "title": "虚构更新", "brief": "列表摘要"},
        f'<div class="_0868052a"><p>维护<strong>{text}</strong></p><p>第二段<br>换行</p></div>',
    )


def test_official_page_uses_ids_and_full_text():
    listing = page("initialData", {"LATEST": {"list": [{"cid": "123"}, {"cid": "123"}]}})
    assert latest_ids(listing) == ["123"]
    assert parse_article(article("17日"), "123").body == "维护17日\n第二段\n换行"
    with pytest.raises(ValueError, match="标识"):
        parse_article(article("17日"), "999")
    with pytest.raises(ValueError, match="正文"):
        parse_article(page("articleData", {"cid": "123", "title": "空"}), "123")


def test_sequential_crawls_get_fresh_request_queues(monkeypatch):
    seen = []
    bodies = {
        "/robots.txt": "User-agent: *\nAllow: /\n",
        "/news": str(page("initialData", {"LATEST": {"list": [{"cid": "123"}]}})),
        "/news/123": str(article("17日")),
    }

    class Fixture(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            self.send_response(200)
            content_type = "text/plain" if self.path == "/robots.txt" else "text/html"
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.end_headers()
            self.wfile.write(bodies[self.path].encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(arknights, "NEWS_URL", f"http://127.0.0.1:{server.server_port}/news")
    monkeypatch.setattr(official_pages, "ConcurrencySettings", lambda **_: ConcurrencySettings(max_concurrency=1))
    try:
        for _ in range(2):
            item, = asyncio.run(arknights.read_arknights_news())
            assert "维护17日" in item.body
        assert seen.count("/news") == seen.count("/news/123") == 2
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_official_revision_and_failed_batch_preserve_history(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    command.upgrade(Config("alembic.ini"), "head")
    engine = make_engine()
    text = "17日"

    async def simulated_crawl():
        if text is None:
            raise ArchiveUnavailable("模拟详情 404")
        return [parse_article(article(text), "123")]

    monkeypatch.setattr("workers.collector_registry.read_arknights_news", simulated_crawl)
    source = dict(collector="arknights", source_key="arknights-cn", source_name="官网",
                  game="明日方舟", source_url=NEWS_URL)

    try:
        assert publisher.ingest(engine, None, **source)["announcements"] == 1
        assert publisher.ingest(engine, None, **source)["announcements"] == 0
        text = "18日"
        assert publisher.ingest(engine, None, **source)["announcements"] == 1
        text = None
        with pytest.raises(ArchiveUnavailable, match="404"):
            publisher.ingest(engine, None, **source)
        with Session(engine) as db:
            assert len(db.scalars(select(Announcement)).all()) == 1
            revisions = db.scalars(select(AnnouncementRevision).order_by(AnnouncementRevision.id)).all()
            assert [revision.body.splitlines()[0] for revision in revisions] == ["维护17日", "维护18日"]
            assert {revision.content_kind for revision in revisions} == {"official_article"}
            assert db.scalars(select(Event)).first() is None
    finally:
        engine.dispose()
