import json
import os
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from apps.api import main
from apps.api.db import Base
from apps.api.models import Announcement, AnnouncementRevision, Event, Source
from workers.collectors import gacha_core
from workers.collectors.re1999_notice import CN, INVESTIGATION_URL, NOTICE_URL, parse_r1999_notice
from workers.gacha_core_review import run_gacha_core_review
from workers.publishers.ingest import ingest


def ms(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=CN).timestamp() * 1000)


NOW = ms("2026-12-05 13:30")
# Minimal noticecp fixture: section names and exact public schedule facts
# from notices 4181/4090, not the entire announcement payload.
CURRENT = [
    "「湖的涟漪」限时征集",
    "【征集时间】11/5 10:00 - 12/10 4:59",
    "自主选择1位六星角色",
]
UPCOMING = [
    "「当夜也餍足」活动征集",
    "<p>【征集时间】12/10 10:00 - 12/31 4:59</p>",
    "6星角色「爱丝琳（灵）」、5星角色「夏利（星）」、「恐怖通（岩）」",
    "「千枝绿的洒落」活动征集",
    "【征集时间】12/31 5:00 - 1/21 4:59",
    "「湖的礼遇」限时征集",
    "【征集时间】12/24 5:00 - 1/11 4:59",
    "【温馨提示】为保障司辰的征集体验，本次我们将公布4.2版本期间的所有【轮换征集】，具体内容如下。",
    "12月22日更新：赫多涅、数羊羔、命名日",
    "1月5日更新：纳西索斯、讣告人、空脑袋",
    "1月19日更新：拉莫纳、婴儿蓝、沙丝绒",
    *CURRENT[:1], "【征集时间】12/10 10:00 - 1/21 4:59", CURRENT[-1],
    "「鬃毛邮报」鉴藏者特版", "【活动时间】12/10 10:00 - 1/21 4:59",
    "「时代遗留物」薄弱点：岩、灵",
    "「群星征服战」策略布阵团战玩法", "【活动时间】12/10 10:00 - 1/21 4:59",
    "「白岸的誓约」活动介绍", "【活动时间】12/10 10:00 - 1/21 4:59",
    "「双重谐振」活动介绍", "【活动时间】1/1 5:00 - 1/10 4:59",
    "「吼吼狂欢夜」活动介绍", "【活动时间】1/7 5:00 - 1/20 4:59",
    "「风沙所隐之处」活动介绍", "【活动时间】1/14 5:00 - 1/21 4:59",
]


def fixture():
    def notice(notice_id, title, begin, end, lines):
        return {"id": notice_id, "beginTime": ms(begin), "endTime": ms(end), "contentMap": {
            "zh-CN": {"title": title, "content": json.dumps([{"content": line} for line in lines])},
        }}
    return {"code": 200, "data": [
        notice(4090, "4.1「亚特兰蒂斯谋杀案」版本活动一览", "2026-10-25 12:05", "2026-12-10 05:00", CURRENT),
        notice(4181, "4.2「荒野或仙境」版本活动一览", "2026-12-03 12:05", "2027-01-21 05:00", UPCOMING),
    ]}


def dashboard_entry(title, start, end, **fields):
    return {"title": title, "startTs": ms(start), "endTs": ms(end), **fields}


def test_notice_selects_announced_windows_without_guessing_rotations():
    schedule = parse_r1999_notice(fixture(), NOW)
    assert all(entry["notice_id"] == 4181 for rows in schedule.values() for entry in rows)
    assert [entry["startTs"] for entry in schedule["gacha"]] == [
        ms("2026-12-10 10:00"), ms("2026-12-31 05:00"), ms("2026-12-24 05:00"), ms("2026-12-10 10:00"),
    ]
    assert [entry["startTs"] for entry in schedule["events"][-3:]] == [
        ms("2027-01-01 05:00"), ms("2027-01-07 05:00"), ms("2027-01-14 05:00"),
    ]
    assert [(entry["title"], entry["day"]) for entry in schedule["rotation_updates"]] == [
        ("轮换征集更新 · 赫多涅 / 数羊羔 / 命名日", "2026-12-22"),
        ("轮换征集更新 · 纳西索斯 / 讣告人 / 空脑袋", "2027-01-05"),
        ("轮换征集更新 · 拉莫纳 / 婴儿蓝 / 沙丝绒", "2027-01-19"),
    ]
    assert not any("纳西索斯" in entry["title"] for entry in schedule["gacha"])
    assert [(entry["title"], entry["startTs"], entry["endTs"]) for entry in schedule["events"]
            if entry.get("notice_url") == INVESTIGATION_URL] == [
        (f"鬃毛邮报·{name}", ms(start), ms("2027-01-21 04:59")) for name, start in (
            ("时代遗留物", "2026-12-10 10:00"), ("神话的遗闻", "2026-12-17 05:00"),
            ("生命的饥馑", "2026-12-24 05:00"),
        )
    ]
    assert parse_r1999_notice({"code": 500, "data": fixture()["data"]}, NOW) == {}


def test_current_and_forward_do_not_replace_distinct_editions_or_duplicate_same_window():
    notices = fixture()
    old = dashboard_entry("「湖的涟漪」限时征集：自选 1 位 6★", "2026-11-05 10:00", "2026-12-10 04:59")
    feb = dashboard_entry("「湖的涟漪」限时征集", "2027-02-05 10:00", "2027-02-10 04:59")
    payload = {"r1999Notice": notices, "refreshedAt": NOW, "games": {"r1999": {"gacha": [old]}}}
    initial = gacha_core.parse_gacha_core_result(payload)
    lake = [row for row in initial if "湖的涟漪" in row.title]
    assert len(lake) == 2
    assert sum(row.url == NOTICE_URL for row in lake) == 1

    later_items = [
        dashboard_entry("「湖的涟漪」限时征集：自选 1 位 6★", "2027-12-10 10:00", "2028-01-21 04:59"),
        dashboard_entry("「湖的礼遇」限时征集：自选 6★", "2026-12-24 05:00", "2027-01-11 04:59"),
        feb,
    ]
    payload["refreshedAt"] = ms("2027-01-05 16:00")
    payload["games"]["r1999"]["gacha"] = later_items
    later = gacha_core.parse_gacha_core_result(payload)
    assert not any("2027-12-10" in row.body for row in later)
    assert sum("湖的礼遇" in row.title for row in later) == 1
    assert sum("湖的涟漪" in row.title for row in later) == 2
    future_lake = next(row for row in later if "湖的涟漪" in row.title and row.url == NOTICE_URL)
    assert future_lake.external_id == next(row.external_id for row in lake if row.url == NOTICE_URL)

    payload.pop("r1999Notice")
    assert all(row.url != NOTICE_URL for row in gacha_core.parse_gacha_core_result(payload))


def test_bridge_ingest_and_public_calendar(tmp_path, monkeypatch):
    assert shutil.which("node"), "the gacha core bridge requires Node.js"
    path = tmp_path / "notice.json"
    path.write_text(json.dumps(fixture()), encoding="utf-8")
    preloader = tmp_path / "fixture.mjs"
    preloader.write_text(
        f'''import {{readFileSync}} from "node:fs";
Date.now = () => {NOW};
let calls = 0;
globalThis.fetch = async url => {{
  if (url !== {json.dumps(NOTICE_URL)} || ++calls > 1) throw Error("unexpected request");
  return new Response(readFileSync({json.dumps(str(path))}, "utf8"), {{status: 200}});
}};
process.on("exit", () => {{ if (calls !== 1) process.exitCode = 21; }});
''',
        encoding="utf-8",
    )
    proc = subprocess.run(
        ["node", "--import", preloader.as_uri(), str(gacha_core.BRIDGE_SCRIPT), "refresh", "--games", "r1999"],
        env={**os.environ, "TZ": "UTC"}, check=True, capture_output=True, encoding="utf-8", timeout=15,
    )
    payload = json.loads(proc.stdout)
    assert payload["r1999Notice"]["data"][1]["id"] == 4181
    assert all("当夜也餍足" not in row["title"] for row in payload["games"]["r1999"]["gacha"])
    monkeypatch.setattr(gacha_core, "run_gacha_core_bridge", lambda *args, **kwargs: payload)
    monkeypatch.setattr(gacha_core, "DATA_DIR", tmp_path)
    monkeypatch.setattr(gacha_core, "HEALTH_FILE", tmp_path / "health.json")
    engine = create_engine(f"sqlite:///{tmp_path / 'calendar.db'}")
    Base.metadata.create_all(engine)
    monkeypatch.setattr(main, "engine", engine)

    with Session(engine) as db, db.begin():
        source = Source(key="re1999-cn-weibo", name="认证官方微博", game="重返未来：1999",
                        url="https://example.com/", region="CN")
        db.add(source)
        db.flush()
        announcement = Announcement(source_key=source.key, external_id="fixture", observed_at="2026-12-04")
        db.add(announcement)
        db.flush()
        revision = AnnouncementRevision(
            announcement_id=announcement.id, digest="fixture", title="「白岸的誓约」活动即将开启！",
            body="", url="https://example.com/notice", observed_at="2026-12-04",
        )
        db.add(revision)
        db.flush()
        event = Event(
            announcement_id=announcement.id, event_key="fixture", evidence_id=revision.id,
            title=revision.title, kind="activity", active=True,
            starts_on=datetime(2026, 12, 10).date(), starts_at="10:00",
            ends_on=datetime(2027, 1, 21).date(), ends_at="04:59",
        )
        db.add(event)
        from workers.publishers.event_history import record
        record(db, event, revision.id, active=True)
    with TestClient(main.app) as client:
        assert ingest(engine, None, **gacha_core.GACHA_CORE_SOURCE)["announcements"] == 17
        assert run_gacha_core_review(engine) == {"published": 17, "needs_review": 0}
        assert ingest(engine, None, **gacha_core.GACHA_CORE_SOURCE)["announcements"] == 0
        assert run_gacha_core_review(engine)["published"] == 0
        args = {"start": "2026-12-10", "end": "2027-01-22", "kind": "banner"}
        banners = client.get("/events", params=args).json()
        updates = [row for row in banners if row["title"].startswith("轮换征集更新 · ")]
        assert [(row["starts_on"], row["starts_at"], row["ends_on"], row["ends_at"]) for row in updates] == [
            ("2026-12-22", None, None, None), ("2027-01-05", None, None, None), ("2027-01-19", None, None, None),
        ]
        assert all("日更新" in row["evidence"]["excerpt"] for row in updates)
        future = [row for row in banners if row["starts_on"] >= "2026-12-10" and row not in updates]
        assert len(future) == 4
        assert all(item["evidence"]["url"] == NOTICE_URL for item in future)
        assert all(item["game"] == "重返未来：1999" for item in future)
        assert "12/10" in next(item for item in future if "当夜也餍足" in item["title"])["evidence"]["excerpt"]
        params = {"start": "2027-01-01", "end": "2027-01-22", "hide_other_activities": False}
        activities = client.get("/events", params=params).json()
        assert sum(row["evidence"]["url"] == INVESTIGATION_URL for row in activities) == 3
        assert sum(row["title"] == "鬃毛邮报" for row in activities) == 1
        assert sum("白岸的誓约" in row["title"] for row in activities) == 1
        event, = [row for row in activities if "白岸的誓约" in row["title"]]
        history = client.get(f"/events/{event['id']}/history", params={"hide_other_activities": False}).json()
        assert history[0]["related_sources"][0]["url"] == NOTICE_URL
        assert [row["title"] for row in activities if "群星征服战" in row["title"]] == ["群星征服战"]
        assert [(row["title"], row["starts_on"]) for row in activities if row["kind"] == "activity" and row["starts_on"] >= "2027-01-01"] == [
            ("双重谐振", "2027-01-01"), ("吼吼狂欢夜", "2027-01-07"), ("风沙所隐之处", "2027-01-14"),
        ]
    engine.dispose()


def test_supplement_is_scoped_to_edition_and_rotation_to_named_block():
    payload = fixture()
    notice = payload["data"][1]
    notice["id"] += 1
    localized = notice["contentMap"]["zh-CN"]
    blocks = json.loads(localized["content"])
    blocks.extend([{"content": "12月29日更新：不属于轮换征集"}])
    localized["content"] = json.dumps(blocks)
    schedule = parse_r1999_notice(payload, NOW)
    assert len(schedule["rotation_updates"]) == 3
    assert all("notice_url" not in row for row in schedule["events"])
