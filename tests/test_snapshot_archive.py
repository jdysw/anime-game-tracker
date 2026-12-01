import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from apps.api import main
from apps.api.db import make_engine
from apps.api.models import AnnouncementRevision
from workers.publishers.ingest import ingest
from workers.snapshot_archive import ObjectArchive, archive_pending, archive_status, snapshot_key, snapshot_payload

FIXTURES = Path(__file__).parent / "fixtures"


def test_s3_archiving_backfills_and_retries_without_overwriting(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'tracker.db'}")
    command.upgrade(Config("alembic.ini"), "0006")
    engine = make_engine()
    monkeypatch.setattr(main, "engine", engine)
    with TestClient(main.app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 503
    # Insert snapshots before the archive columns exist to exercise a real upgrade.
    with engine.begin() as db:
        db.exec_driver_sql(
            "INSERT INTO sources (key,name,game,url,region) VALUES ('old','Origin','Game','https://example.com','CN')",
        )
        db.exec_driver_sql(
            "INSERT INTO announcements (source_key,external_id,observed_at) VALUES ('old','original','2026-12-01')",
        )
        db.exec_driver_sql(
            "INSERT INTO announcement_revisions (announcement_id,digest,title,url,body,observed_at) "
            "VALUES (1,'digest','Old','https://example.com/1','old text','2026-12-01')",
        )
    command.upgrade(Config("alembic.ini"), "head")
    with TestClient(main.app) as client:
        assert client.get("/ready").json() == {"status": "ready"}
    ingest(engine, str(FIXTURES / "announcement.xml"), source_key="new", source_name="Source",
           game="Game", source_url="https://example.com")

    objects = {}
    with Session(engine) as db:
        oldest = snapshot_payload(db, 1)
        old_path = "/test-bucket/" + snapshot_key(oldest)
    objects[old_path] = oldest  # A previous process uploaded the object but didn't mark it copied.
    received = []
    deny = True

    class S3Fixture(BaseHTTPRequestHandler):
        def do_PUT(self):
            payload = self.rfile.read(int(self.headers["Content-Length"]))
            received.append((self.path, self.headers["If-None-Match"]))
            if self.path == old_path and deny:
                self.respond(403, b"<Error><Code>AccessDenied</Code></Error>", "application/xml")
            elif self.path in objects:
                self.respond(412, b"<Error><Code>PreconditionFailed</Code></Error>", "application/xml")
            else:
                objects[self.path] = payload
                self.respond(200, b"")

        def do_GET(self):
            self.respond(200, objects[self.path], "application/json")

        def respond(self, status, payload, content_type="application/octet-stream"):
            self.send_response(status)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Content-Type", content_type)
            self.end_headers()
            self.wfile.write(payload)

    server = ThreadingHTTPServer(("127.0.0.1", 0), S3Fixture)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("TRACKER_R2_BUCKET", "test-bucket")
    monkeypatch.setenv("TRACKER_R2_ENDPOINT", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("TRACKER_R2_ACCESS_KEY_ID", "test-key")
    monkeypatch.setenv("TRACKER_R2_SECRET_ACCESS_KEY", "test-secret")
    storage = ObjectArchive.from_env()
    try:
        assert archive_pending(engine, storage) == {"copied": 1, "failed": 1}
        assert archive_pending(engine, storage) == {"copied": 0, "failed": 0}
        with Session(engine) as db:
            assert archive_status(db) == {"total": 2, "copied": 1, "pending": 1, "errors": 1}
            old = db.get(AnnouncementRevision, 1)
            assert old.body == "old text" and old.archive_error == "storage"

        with engine.begin() as db:
            db.execute(update(AnnouncementRevision).where(AnnouncementRevision.id == 1)
                       .values(archive_available_at=None))
        deny = False
        objects[old_path] = b"corrupted"
        assert archive_pending(engine, storage) == {"copied": 0, "failed": 1}
        assert objects[old_path] == b"corrupted"
        with Session(engine) as db:
            assert db.get(AnnouncementRevision, 1).archive_error == "integrity"
        with engine.begin() as db:
            db.execute(update(AnnouncementRevision).where(AnnouncementRevision.id == 1)
                       .values(archive_available_at=None))
        objects[old_path] = oldest
        assert archive_pending(engine, storage) == {"copied": 1, "failed": 0}
        assert objects[old_path] == oldest
        assert len(objects) == 2 and all(condition == "*" for _, condition in received)
        with Session(engine) as db:
            assert archive_status(db) == {"total": 2, "copied": 2, "pending": 0, "errors": 0}
            revisions = list(db.scalars(select(AnnouncementRevision).order_by(AnnouncementRevision.id)))
            assert revisions[0].archive_attempts == 3
            for record in revisions:
                payload = objects["/test-bucket/" + record.archive_key]
                assert json.loads(payload)["revision"]["body"] == record.body
                assert snapshot_key(payload) == record.archive_key
    finally:
        storage.client.close()
        server.shutdown()
        server.server_close()
        thread.join()
        engine.dispose()
