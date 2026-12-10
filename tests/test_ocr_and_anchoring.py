from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO

import httpx
import pytest

from alembic import command
from alembic.config import Config
from sqlalchemy import select
from sqlalchemy.orm import Session

from apps.api.db import make_engine
from apps.api.models import Announcement, AnnouncementRevision, Event, EventProposalBatch, Source
from workers.endfield_review import run_endfield_review
from workers.bilibili_dynamics_review import run_bilibili_dynamics_review
from workers.mihoyo_review import run_mihoyo_review
from workers import ocr
from workers.ocr import is_allowed_media_url, ocr_pending_revisions
from workers.publishers.review import ReviewRequest, ReviewedSchedule, review_candidate


def _make_db(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    return make_engine()


def _seed(engine, *, source_key, source_name, game, source_url, items):
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")
    with Session(engine) as db, db.begin():
        if db.get(Source, source_key) is None:
            db.add(Source(key=source_key, name=source_name, game=game, url=source_url, region="CN"))
            db.flush()
        for ext_id, title, url, body, kind in items:
            ann = Announcement(source_key=source_key, external_id=ext_id, observed_at=now)
            db.add(ann)
            db.flush()
            db.add(AnnouncementRevision(
                announcement_id=ann.id,
                digest=sha256(f"{title}\n{body}".encode()).hexdigest(),
                title=title,
                url=url,
                body=body,
                content_kind=kind,
                observed_at=now,
            ))


def test_ocr_url_allowlist_and_end_to_end_review(tmp_path, monkeypatch):
    assert is_allowed_media_url("https://web.hycdn.cn/upload/image/20261128/poster.png")
    assert not is_allowed_media_url("http://web.hycdn.cn/upload/image/poster.png")
    assert not is_allowed_media_url("https://evil.example/poster.png")
    assert not is_allowed_media_url("https://web.hycdn.cn/notice.html")

    engine = _make_db(tmp_path, monkeypatch)
    try:
        _seed(
            engine,
            source_key="endfield-cn",
            source_name="明日方舟：终末地国服官网",
            game="明日方舟：终末地",
            source_url="https://endfield.hypergryph.com/",
            items=[(
                "0312",
                "2027终末回响 售票现已开启",
                "https://endfield.hypergryph.com/news/0312",
                "https://web.hycdn.cn/upload/image/20261128/poster.png",
                "official_media",
            )],
        )
        counts = ocr_pending_revisions(
            engine,
            fetcher=lambda _url: b"fake-png",
            recognizer=lambda _raw: "完整演出将于北京时间2027年1月10日19:30全球同步播出",
        )
        assert counts == {"processed": 1, "done": 1, "empty": 0, "failed": 0}
        with Session(engine) as db:
            rev = db.scalar(select(AnnouncementRevision))
            assert rev.ocr_status == "done"
            assert "2027年1月10日19:30" in rev.ocr_text
            batch = db.scalar(select(EventProposalBatch))
            assert batch.extractor == "media-ocr-v1"

        review_id, event_id = review_candidate(
            engine,
            batch.id,
            1,
            ReviewRequest(
                status="approved",
                reviewer="测试审核员",
                schedule=ReviewedSchedule(
                    start={
                        "day": date(2027, 1, 10),
                        "clock": "19:30",
                        "year_inferred": False,
                        "quote": "完整演出将于北京时间2027年1月10日19:30全球同步播出",
                    },
                    end=None,
                ),
            ),
        )
        assert review_id > 0 and event_id > 0
    finally:
        engine.dispose()


def test_ocr_checks_redirect_before_fetch_and_limits_streamed_body(monkeypatch):
    client = httpx.Client
    requests = []
    blocked_host = "https://unexpected.example/image.png"

    class Chunks(httpx.SyncByteStream):
        def __iter__(self):
            yield b"x" * 65536
            pytest.fail("download continued past the byte limit")

    def respond(request):
        requests.append(request)
        assert request.headers["Host"] == "web.hycdn.cn"
        assert request.extensions["sni_hostname"] == "web.hycdn.cn"
        if request.url.path == "/redirect.png":
            return httpx.Response(302, headers={"Location": blocked_host})
        return httpx.Response(200, stream=Chunks())

    monkeypatch.setattr(ocr, "_public_media_address", lambda _host: "93.184.216.34")
    monkeypatch.setattr(ocr.httpx, "Client", lambda **kwargs: client(transport=httpx.MockTransport(respond), **kwargs))
    monkeypatch.setattr(ocr, "MAX_IMAGE_BYTES", 3)
    with pytest.raises(ocr.InvalidMedia, match="来源"):
        ocr._fetch_image("https://web.hycdn.cn/redirect.png")
    with pytest.raises(ocr.InvalidMedia, match="体积"):
        ocr._fetch_image("https://web.hycdn.cn/oversize.png")
    assert len(requests) == 2


def test_ocr_retries_only_images_without_results(tmp_path, monkeypatch):
    engine = _make_db(tmp_path, monkeypatch)
    first = "https://web.hycdn.cn/first.png"
    second = "https://web.hycdn.cn/second.png"
    _seed(engine, source_key="endfield-cn", source_name="官网", game="明日方舟：终末地",
          source_url="https://endfield.hypergryph.com/", items=[
              ("1", "公告", "https://endfield.hypergryph.com/news/1", f"{first}\n{second}", "official_media"),
          ])
    calls = []

    def fetch(url):
        calls.append(url)
        if url == second and calls.count(second) == 1:
            raise httpx.ReadTimeout("temporary")
        return url.encode()

    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    options = dict(fetcher=fetch, recognizer=bytes.decode, now=lambda: now)
    assert ocr_pending_revisions(engine, **options)["failed"] == 1
    with Session(engine) as db:
        revision = db.scalar(select(AnnouncementRevision))
        assert revision.ocr_status == "retry" and revision.ocr_text is None
        assert db.scalar(select(EventProposalBatch)) is None
    assert ocr_pending_revisions(engine, **options)["processed"] == 0
    now += timedelta(minutes=5)
    assert ocr_pending_revisions(engine, **options)["done"] == 1
    assert calls == [first, second, second]
    with Session(engine) as db:
        assert db.scalar(select(AnnouncementRevision)).ocr_text == f"{first}\n{second}"
    engine.dispose()


def test_last_images_are_recognized_without_spending_retry_budget(tmp_path, monkeypatch):
    engine = _make_db(tmp_path, monkeypatch)
    urls = [f"https://i0.hdslb.com/announcement-{i}.png" for i in range(8)]
    _seed(engine, source_key="starrail-cn-bili", source_name="B站官方动态", game="崩坏：星穹铁道",
          source_url="https://space.bilibili.com/1340190821/dynamic", items=[
              ("photo", "「位面分裂」活动说明", "https://t.bilibili.com/123", "\n".join(urls), "official_media"),
          ])
    window = "活动时间：2026/12/03 04:00 - 2026/12/09 03:59"
    calls = []

    def fetch(url):
        calls.append(url)
        if url == urls[0] and calls.count(url) == 1:
            raise httpx.ReadTimeout("temporary")
        return (window if url == urls[-1] else "").encode()

    now = datetime(2026, 12, 1, tzinfo=timezone.utc)
    options = dict(fetcher=fetch, recognizer=bytes.decode, now=lambda: now)
    assert ocr_pending_revisions(engine, **options)["queued"] == 1
    with Session(engine) as db:
        assert db.scalar(select(AnnouncementRevision)).ocr_attempts == 0
    assert ocr_pending_revisions(engine, **options)["failed"] == 1
    assert calls == urls
    now += timedelta(minutes=5)
    assert ocr_pending_revisions(engine, **options)["done"] == 1
    assert calls == [*urls, urls[0]]
    run_bilibili_dynamics_review(engine, "starrail")
    with Session(engine) as db:
        event = db.scalar(select(Event))
        assert event is not None
        assert event.starts_on == date(2026, 12, 3) and event.ends_on == date(2026, 12, 9)
        assert window.removeprefix("活动时间：") in event.evidence_excerpt
        assert all(batch.extractor != "media-ocr-v1" for batch in db.scalars(select(EventProposalBatch)))
    assert run_bilibili_dynamics_review(engine, "starrail")["published"] == 0


def test_ocr_tiles_use_overlap_without_repeating_lines():
    from PIL import Image

    calls = []

    def engine(tile):
        calls.append(tile.size)
        def line(y, text):
            return [[(0, y), (10, y), (10, y + 2), (0, y + 2)], text, 0.9]
        if len(calls) == 1:
            return [line(40, "顶部"), line(1200, "交界")], None
        return [line(112, "交界"), line(300, "底部")], None

    assert ocr.recognize_image_tiles(Image.new("RGB", (300, 1800)), engine) == "顶部\n交界\n底部"
    assert calls == [(300, 1280), (300, 712)]


def test_ocr_rejects_pixel_limit_before_decoding(monkeypatch):
    from PIL import Image

    with BytesIO() as data:
        Image.new("RGB", (20, 20)).save(data, format="PNG")
        raw = data.getvalue()
    monkeypatch.setattr(ocr, "MAX_IMAGE_PIXELS", 399)

    def unexpected_decode(*args, **kwargs):
        pytest.fail("image data decoded before enforcing the pixel limit")

    monkeypatch.setattr("PIL.PngImagePlugin.PngImageFile.load", unexpected_decode)
    with pytest.raises(ocr.InvalidMedia, match="像素"):
        ocr._decode_image(raw)


def test_end_to_end_version_anchored_and_multi_banner_auto_review(tmp_path, monkeypatch):
    engine = _make_db(tmp_path, monkeypatch)
    try:
        _seed(
            engine,
            source_key="zzz-cn",
            source_name="绝区零国服官网",
            game="绝区零",
            source_url="https://zzz.mihoyo.com/news",
            items=[
                (
                    "100",
                    "3.4版本「长日终尽」更新公告",
                    "https://zzz.mihoyo.com/news/100",
                    "■更新时间\n2026/12/02 06:00开始，预计5个小时完成。",
                    "official_article",
                ),
                (
                    "101",
                    "「点映返礼」活动说明",
                    "https://zzz.mihoyo.com/news/101",
                    "【活动时间】\n3.4版本更新后 ~ 2027/01/13 05:59",
                    "official_article",
                ),
                (
                    "102",
                    "3.4版本限时频段",
                    "https://zzz.mihoyo.com/news/102",
                    "亲爱的绳匠：\n本期代理人与音擎调频活动时间为：3.4版本更新后 ~ 2027/01/12 14:59，包含如下内容：\n"
                    "活动期间，限定S级代理人[挽昼(燎源·锋御)]的调频获取概率将大幅提升！",
                    "official_article",
                ),
            ],
        )
        res = run_mihoyo_review(engine, "zzz")
        assert res == {"published": 3, "needs_review": 0}

        _seed(
            engine,
            source_key="endfield-cn",
            source_name="明日方舟：终末地国服官网",
            game="明日方舟：终末地",
            source_url="https://endfield.hypergryph.com/",
            items=[
                (
                    "0010",
                    "「穿越甚大蘑境与你相逢」版本更新说明",
                    "https://endfield.hypergryph.com/news/0010",
                    "■ 更新维护时间\n2026/11/25 06:00 - 2026/11/25 12:00（UTC+8）",
                    "official_article",
                ),
                (
                    "0011",
                    "「锻砧、行囊与蜜糖」特许寻访说明",
                    "https://endfield.hypergryph.com/news/0011",
                    "· 开放时间：「穿越甚大蘑境与你相逢」版本更新后 - 2026/12/23 11:59（服务器时间）",
                    "official_article",
                ),
            ],
        )
        ef_res = run_endfield_review(engine)
        assert ef_res == {"published": 2, "needs_review": 0}

        with Session(engine) as db:
            events = list(db.scalars(select(Event).order_by(Event.id)))
            assert len(events) == 5
    finally:
        engine.dispose()
def test_poster_time_reread_rejects_reversed_periods_and_conflicting_results():
    from PIL import Image

    image = Image.new("RGB", (240, 40))
    box = [(12, 8), (220, 8), (220, 23), (12, 23)]
    bad = "TIME 1月7日更新维护后-1月2日05:59"
    good = "TIME 1月7日更新维护后-1月28日05:59"
    def recognize(values):
        readings = iter(values)
        return lambda image, **kwargs: ([(next(readings), 0.94)], None)

    assert ocr.reread_poster_time(image, box, 0, recognize([bad, good, good, bad])) == good.replace(" ", "")
    assert ocr.reread_poster_time(image, box, 0, recognize([
        bad, good, "TIME 1月7日更新维护后-1月29日05:59", bad,
    ])) is None
