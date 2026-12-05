"""Public CN in-game notice overview: keep dated facts before the current-card filter."""

import json
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from html import unescape

from bs4 import BeautifulSoup

NOTICE_URL = (
    "https://notice.sl916.com/noticecp/client/query"
    "?gameId=50001&channelId=100&subChannelId=1009&serverType=4"
)
CN = timezone(timedelta(hours=8))
OVERVIEW = re.compile(r"^(\d+\.\d+)[「【].+[」】]版本活动一览$")
SECTION = re.compile(r"^「([^」]{1,80})」\s*([^「」【※：:]{1,24})[：:]?$")
ROTATION_HEADER = re.compile(r"^【温馨提示】.*公布[0-9.]+版本期间的所有【轮换征集】")
ROTATION_DATE = re.compile(r"^(\d{1,2})月(\d{1,2})日更新[：:]\s*(.{1,90})$")
# The overview omits investigation windows. Supplement this edition only
# with the publisher’s dated TapTap notice, not an inferred cadence.
INVESTIGATION_URL = "https://www.taptap.cn/moment/877965472773967137"
INVESTIGATION_TITLE = "【鬃毛邮报·鉴藏者特版】即将开启！"
INVESTIGATIONS_4181 = (
    ("时代遗留物", "12/10 10:00 - 1/21 4:59"),
    ("神话的遗闻", "12/17 5:00 - 1/21 4:59"),
    ("生命的饥馑", "12/24 5:00 - 1/21 4:59"),
)
CN_NUM = dict(zip("一二两三四五六七八九十", (1, 2, 2, 3, 4, 5, 6, 7, 8, 9, 10)))
TIMING = re.compile(
    r"^【([^】]{1,18})】\s*(\d{1,2})/(\d{1,2})\s+(\d{1,2}):(\d{2})"
    r"\s*[-—–~～]\s*(\d{1,2})/(\d{1,2})\s+(\d{1,2}):(\d{2})\s*$"
)


def _clock(ms):
    if type(ms) is not int or not 1_700_000_000_000 <= ms <= 4_102_444_800_000:
        return None
    return datetime.fromtimestamp(ms / 1000, CN)


def _window(groups, published, expires):
    m1, d1, h1, mi1, m2, d2, h2, mi2 = map(int, groups)
    year = published.year
    if (
        expires.year == year + 1
        and (m1, d1) <= (expires.month, expires.day)
        and m1 < published.month
    ):
        year += 1
    try:
        start = datetime(year, m1, d1, h1, mi1, tzinfo=CN)
        end = datetime(year + ((m2, d2) < (m1, d1)), m2, d2, h2, mi2, tzinfo=CN)
    except ValueError:
        return None
    return (start, end) if timedelta(0) < end - start <= timedelta(days=120) else None


def _plain_lines(blocks):
    for block in blocks:
        raw = block.get("content") if isinstance(block, dict) else None
        if isinstance(raw, str) and raw:
            line = unescape(raw)
            if "<" in line:
                line = BeautifulSoup(line, "html.parser").get_text()
            if line := line.strip():
                yield line


def _sections(lines):
    current = None
    for line in lines:
        if match := SECTION.fullmatch(line):
            if current is not None:
                yield current
            name, category = match.groups()
            current = (name, category.strip(), [])
        elif current is not None:
            current[2].append(line)
    if current is not None:
        yield current


def _roles(lines):
    body = "\n".join(lines)
    roles = re.findall(r"6星角色\s*「([^」]+)」", body)
    for names in re.findall(r"5星角色\s*((?:「[^」]+」[、，\s]*)+)", body):
        roles.extend(re.findall(r"「([^」]+)」", names))
    if roles:
        return roles
    if match := re.search(r"选择(?:并锁定)?\s*([1-9一二两三四五六七八九十])\s*位\s*(?:六星|6星)", body):
        return [f"自选 {CN_NUM.get(match[1], match[1])} 位 6★"]
    return ["自选 6★"] if "自选" in body else []


def _rotation_updates(lines, published, expires, now, notice_id, notice_title):
    in_schedule = False
    for line in lines:
        if ROTATION_HEADER.match(line):
            in_schedule = True
            continue
        match = ROTATION_DATE.fullmatch(line) if in_schedule else None
        if not match:
            in_schedule = False
            continue
        month, day = map(int, match.groups()[:2])
        year = published.year + ((month, day) < (published.month, published.day))
        try:
            local_day = datetime(year, month, day, tzinfo=CN).date()
        except ValueError:
            continue
        if not max(published.date(), now.date()) <= local_day <= expires.date():
            continue
        roles = " / ".join(name.strip() for name in re.split("[、，,]", match[3]) if name.strip())
        if roles:
            yield {
                "title": f"轮换征集更新 · {roles}",
                "day": local_day.isoformat(),
                "notice_id": notice_id,
                "notice_key": f"{notice_id}|rotation-update|{local_day}",
                "notice_title": notice_title,
                "start_quote": line,
            }


def _investigations(parent, published, expires, now):
    if parent["notice_id"] != 4181 or parent["category"] != "鉴藏者特版":
        return
    for name, raw_window in INVESTIGATIONS_4181:
        match = TIMING.fullmatch(f"【调查时间】{raw_window}")
        start, end = _window(match.groups()[1:], published, expires)
        start_ms, end_ms = int(start.timestamp() * 1000), int(end.timestamp() * 1000)
        if not parent["startTs"] <= start_ms < end_ms <= parent["endTs"] or end_ms + 59_999 < int(now.timestamp() * 1000):
            continue
        quote = f"「{name}」调查时间：{raw_window}"
        yield {
            "title": f"鬃毛邮报·{name}",
            "category": "调查",
            "startTs": start_ms,
            "endTs": end_ms,
            "notice_id": parent["notice_id"],
            "notice_key": f"{parent['notice_id']}|investigation|{name}",
            "notice_title": INVESTIGATION_TITLE,
            "notice_url": INVESTIGATION_URL,
            "start_quote": quote,
            "end_quote": quote,
        }


def parse_r1999_notice(payload, refreshed_at):
    """Return calendar-only entries. Missing/damaged responses never replace dashboard data."""
    now = _clock(refreshed_at)
    if not now or not isinstance(payload, dict) or payload.get("code") != 200:
        return {}
    if not isinstance(notices := payload.get("data"), list):
        return {}
    overviews = []
    for row in notices:
        if not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] <= 0:
            continue
        contents = row.get("contentMap")
        locale = contents.get("zh-CN") if isinstance(contents, dict) else None
        if not isinstance(locale, dict) or not isinstance(locale.get("title"), str):
            continue
        title = locale["title"].strip()
        published, expires = _clock(row.get("beginTime")), _clock(row.get("endTime"))
        if not OVERVIEW.fullmatch(title) or not published or not expires or not published <= now < expires:
            continue
        try:
            blocks = json.loads(locale.get("content"))
        except (TypeError, ValueError):
            continue
        if isinstance(blocks, list):
            overviews.append((published, row["id"], expires, title, blocks))
    if not overviews:
        return {}

    published, notice_id, expires, notice_title, blocks = max(overviews, key=lambda row: row[:2])
    lines = list(_plain_lines(blocks))
    schedule = {"gacha": [], "events": [],
                "rotation_updates": list(_rotation_updates(lines, published, expires, now, notice_id, notice_title))}
    seen = set()
    occurrences = Counter()
    for name, category, section_lines in _sections(lines):
        is_banner = category.endswith("征集")
        timings = []
        for line in section_lines:
            if not (match := TIMING.fullmatch(line)):
                continue
            label, *fields = match.groups()
            if (is_banner and label != "征集时间") or (
                not is_banner and (label == "征集时间" or not label.endswith(("时间", "模式")))
            ):
                continue
            if window := _window(fields, published, expires):
                timings.append((*window, line))
        if not timings:
            continue
        start = min(row[0] for row in timings)
        end = max(row[1] for row in timings)
        identity = (is_banner, name)
        if (*identity, start, end) in seen:
            continue
        seen.add((*identity, start, end))
        occurrences[identity] += 1
        if end < now.replace(second=0, microsecond=0):
            continue
        entry = {
            "title": f"「{name}」{category}" if is_banner else name,
            "category": category,
            "startTs": int(start.timestamp() * 1000),
            "endTs": int(end.timestamp() * 1000),
            "notice_id": notice_id,
            "notice_key": f"{notice_id}|{name}|{occurrences[identity]}",
            "notice_title": notice_title,
            "start_quote": min(timings, key=lambda row: row[0])[2],
            "end_quote": max(timings, key=lambda row: row[1])[2],
        }
        if is_banner:
            entry["roles"] = _roles(section_lines)
        schedule["gacha" if is_banner else "events"].append(entry)
        if not is_banner and name == "鬃毛邮报":
            schedule["events"].extend(_investigations(entry, published, expires, now))
    return schedule
