import re
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from apps.api.models import Announcement, AnnouncementRevision, Event, EventRevision
from apps.api.title_normalization import normalize_event_title
from workers.date_parsing import ZONE, anchor_version, make_point
from workers.official_review import review_official_source
from workers.processors.proposals import Proposals, ground_proposals
from workers.publishers.event_history import record

EXTRACTOR = "endfield-official-v1"
ARSENAL_EXTRACTOR = "endfield-arsenal-v1"
DAY_TIME = r"(\d{4})/(\d{1,2})/(\d{1,2})\s+((?:[01]\d|2[0-3]):[0-5]\d)"
WINDOW = re.compile(rf"^{DAY_TIME}{ZONE}\s*(?:-|~|～|至)\s*{DAY_TIME}{ZONE}$")
RELATIVE = re.compile(rf"^(?:「([^」]+)」)?版本更新后\s*(?:-|~|～|至)\s*{DAY_TIME}{ZONE}$")
MAINTENANCE_END = re.compile(rf"^{DAY_TIME}{ZONE}\s*(?:-|~|～|至)\s*(?:下次)?版本更新维护前$")
CHARTERED_END_COUNT = re.compile(r"于(\d+)(?:次|期)「?特许寻访」?(?:活动)?后结束")
RELATIVE_CHARTERED_END = re.compile(
    r"^(?:「([^」]+)」)?版本更新后(?:开启)?[，,]\s*于\d+(?:次|期)「?特许寻访」?(?:活动)?后结束(?:[（(][^）)]*[）)])?$"
)
EXPLICIT_CHARTERED_END = re.compile(
    rf"^{DAY_TIME}{ZONE}(?:开启)?[，,]\s*于\d+(?:次|期)「?特许寻访」?(?:活动)?后结束(?:[（(][^）)]*[）)])?$"
)
RECONSTRUCTION = re.compile(r"「([^」]+)」\s*(重构寻访|重构申领)\s*(?:[#＃]\s*)?(\d+)?")
ARSENAL = re.compile(r"「([^」]+)」(?:\s*(武库申领))?")
UP_TARGET = re.compile(
    r"6星(?:干员|武器)\s*(?:为)?[〖【]([^〗】]+)[〗】]\s*获取概率(?:大幅)?提升"
    r"|概率提升的6星(?:干员|武器)\s*为\s*[〖【]([^〗】]+)[〗】]"
)
REVIEWER = "自动审核 · 终末地"
ENDFIELD_UP_LINE = re.compile(r"^.*特许寻访.*6星干员【([^】]+)】.*$", re.MULTILINE)
ENDFIELD_UP_OPERATOR = re.compile(r"6星干员(?:为)?【([^】]+)】")


def _endfield_banner_details(title, body):
    if "特许寻访" not in title:
        return title, title
    names = list(dict.fromkeys(
        part.strip()
        for raw in ENDFIELD_UP_OPERATOR.findall(body)
        for part in re.split(r"[/／、，,]", raw)
        if part.strip()
    ))
    if not names:
        return title, title
    clean_title = re.sub(r"说明$", "", title).strip() or title
    merged_title = f"{clean_title} · {' / '.join(names)}"
    line_match = ENDFIELD_UP_LINE.search(body)
    title_quote = line_match.group(0).strip() if line_match and len(line_match.group(0).strip()) <= 400 else title
    return merged_title, title_quote


def _anchor_version(version_name, versions):
    return anchor_version(version_name, versions, match_substring=True)


def _point(fields, quote):
    return make_point(*fields, quote)


def reconstruction_candidates(title, body, versions=()):
    sections = []
    if "版本更新说明" in title:
        for section in re.split(r"(?m)^(?=\s*(?:\d+[.、]|■))", body):
            lines = section.strip().splitlines()
            if not lines or not re.match(r"^\d+[.、]", lines[0]):
                continue
            pool = RECONSTRUCTION.search(lines[0])
            if pool:
                sections.append((pool, lines[1:]))
    else:
        sections = [(pool, body.splitlines()) for pool in RECONSTRUCTION.finditer(title)]
    candidates = []
    for pool, lines in sections:
        name, kind, number = pool.groups()
        named = re.compile(r"「" + re.escape(name) + r"」\s*" + kind)
        targets = {target: line for line in lines if named.search(line) and len(line) <= 400
                   if (match := UP_TARGET.search(line))
                   if (target := (match[1] or match[2]).strip())}
        windows = []
        for index, line in enumerate(lines):
            text = line.lstrip("· \t")
            if text.startswith("开放时间："):
                windows.append(text.removeprefix("开放时间：").strip())
            elif re.fullmatch(r"(?:▼//)?开放时间[：:]?", text) and index + 1 < len(lines):
                windows.append(lines[index + 1].strip())
        if len(targets) != 1 or len(set(windows)) != 1:
            continue
        target, title_quote = next(iter(targets.items()))
        quote = windows[0]
        anchored = None
        try:
            if match := WINDOW.fullmatch(quote):
                start, end = _point(match.groups()[:4], quote), _point(match.groups()[4:], quote)
            elif match := RELATIVE.fullmatch(quote):
                version = _anchor_version(match[1], versions)
                if version is None:
                    continue
                start = {"day": version.starts_on, "clock": None, "quote": quote,
                         "year_inferred": False, "anchored_event_id": version.id}
                end = _point(match.groups()[1:], quote)
                anchored = {version.id: version.starts_on}
            elif match := MAINTENANCE_END.fullmatch(quote):
                start, end = _point(match.groups(), quote), None
            else:
                continue
            if end and end["day"] - start["day"] > timedelta(days=120):
                continue
            candidate = {"kind": "activity", "title": f"「{name}」{kind}{number or ''} · {target}",
                         "title_quote": title_quote, "start": start, "end": end}
            candidates.extend(ground_proposals(
                Proposals.model_validate({"events": [candidate]}), body, title, anchored_events=anchored,
            ))
        except ValueError:
            continue
    return candidates


def _is_arsenal_heading(text, pool):
    if not pool or "重构申领" in text:
        return False
    return bool(pool.group(2) == "武库申领" or "申领" in pool.group(1))


def arsenal_candidates(title, body, versions=()):
    sections = []
    if "版本更新说明" in title:
        for section in re.split(r"(?m)^(?=\s*(?:\d+[.、]|■))", body):
            lines = section.strip().splitlines()
            if not lines or not re.match(r"^\d+[.、]", lines[0]):
                continue
            pool = ARSENAL.search(lines[0])
            if _is_arsenal_heading(lines[0], pool):
                sections.append((pool.group(1), lines[1:]))
    elif "重构申领" not in title:
        for pool in ARSENAL.finditer(title):
            if _is_arsenal_heading(title, pool):
                sections.append((pool.group(1), body.splitlines()))
    candidates = []
    for name, lines in sections:
        named = re.compile(r"「" + re.escape(name) + r"」")
        targets = {target: line for line in lines if named.search(line) and len(line) <= 400
                   if (match := UP_TARGET.search(line))
                   if (target := (match[1] or match[2]).strip())}
        windows = []
        for index, line in enumerate(lines):
            text = line.lstrip("· \t")
            if text.startswith("开放时间："):
                windows.append(text.removeprefix("开放时间：").strip())
            elif re.fullmatch(r"(?:▼//)?开放时间[：:]?", text) and index + 1 < len(lines):
                windows.append(lines[index + 1].strip())
        if len(targets) != 1 or len(set(windows)) != 1:
            continue
        target, title_quote = next(iter(targets.items()))
        quote = windows[0]
        anchored = None
        try:
            if match := WINDOW.fullmatch(quote):
                start, end = _point(match.groups()[:4], quote), _point(match.groups()[4:], quote)
            elif match := RELATIVE.fullmatch(quote):
                version = _anchor_version(match[1], versions)
                if version is None:
                    continue
                start = {"day": version.starts_on, "clock": None, "quote": quote,
                         "year_inferred": False, "anchored_event_id": version.id}
                end = _point(match.groups()[1:], quote)
                anchored = {version.id: version.starts_on}
            elif match := MAINTENANCE_END.fullmatch(quote):
                start, end = _point(match.groups(), quote), None
            elif match := RELATIVE_CHARTERED_END.fullmatch(quote):
                version = _anchor_version(match[1], versions)
                if version is None:
                    continue
                start = {"day": version.starts_on, "clock": None, "quote": quote,
                         "year_inferred": False, "anchored_event_id": version.id}
                end = None
                anchored = {version.id: version.starts_on}
            elif match := EXPLICIT_CHARTERED_END.fullmatch(quote):
                start, end = _point(match.groups(), quote), None
            else:
                continue
            if end and end["day"] - start["day"] > timedelta(days=120):
                continue
            pool_label = f"「{name}」武库申领"
            candidate = {"kind": "activity", "title": f"{pool_label} · {target}",
                         "title_quote": title_quote, "start": start, "end": end}
            candidates.extend(ground_proposals(
                Proposals.model_validate({"events": [candidate]}), body, title, anchored_events=anchored,
            ))
        except ValueError:
            continue
    return candidates


def endfield_candidates(title, body, versions=()):
    lines = body.splitlines()
    if "版本更新说明" in title or "版本更新维护" in title:
        kind = "version"
        windows = [lines[index + 1] for index, line in enumerate(lines[:-1])
                   if line.lstrip("■ ").rstrip("：:") in ("更新维护时间", "维护时间")]
    elif "特许寻访说明" in title:
        kind = "activity"
        windows = [line.lstrip("· ").removeprefix("开放时间：") for line in lines
                   if line.lstrip("· ").startswith("开放时间：")]
    else:
        return []
    entry = {
        "kind": kind, "title": title, "title_quote": title, "start": None, "end": None,
        "automation_note": "公告未给出可直接核对的完整北京时间区间。",
    }
    if len(windows) != 1 or re.search(r"延期至|时间调整为|取消(?:本次|该)活动", body):
        return [entry]
    quote = windows[0]
    match = WINDOW.fullmatch(quote)
    relative = RELATIVE.fullmatch(quote) if (not match and kind == "activity") else None
    if not match and not relative:
        return [entry]
    try:
        anchored_events = None
        if match:
            start, end = _point(match.groups()[:4], quote), _point(match.groups()[4:], quote)
        else:
            version = _anchor_version(relative.group(1), versions)
            if version is None:
                return [entry]
            start = {
                "day": version.starts_on, "clock": None, "year_inferred": False,
                "quote": quote, "anchored_event_id": version.id,
            }
            end = _point(relative.groups()[1:], quote)
            anchored_events = {version.id: version.starts_on}
        if end["day"] - start["day"] > timedelta(days=120):
            return [entry]
        event_title, title_quote = _endfield_banner_details(title, body)
        data = {"kind": kind, "title": event_title, "title_quote": title_quote, "start": start, "end": end}
        return ground_proposals(
            Proposals.model_validate({"events": [data]}), body, title, anchored_events=anchored_events,
        )
    except ValueError:
        return [entry]


def _pool_name(title):
    return normalize_event_title("明日方舟：终末地", "activity", title)


def _guard_reconstruction_update(event, candidate):
    end = candidate.get("end") or {}
    return (event is not None and _pool_name(event.title) == _pool_name(candidate["title"])
            and event.starts_on.isoformat() == candidate["start"]["day"]
            and (event.ends_on is None or (event.ends_on.isoformat(), event.ends_at) == (end.get("day"), end.get("clock"))))


def fill_reconstruction_deadlines(engine):
    source_key = "endfield-cn"
    with Session(engine) as db, db.begin():
        if engine.dialect.name == "sqlite":
            db.execute(text("BEGIN IMMEDIATE"))
        pools = db.scalars(select(Event).join(Announcement).where(
            Announcement.source_key == source_key, Event.active.is_(True), Event.kind == "activity",
            or_(Event.title.contains("重构寻访"), Event.title.contains("重构申领")),
            Event.evidence_excerpt.contains("版本更新维护前"),
        ).order_by(Event.id).with_for_update(of=Event)).all()
        if not pools:
            return 0

        versions = db.execute(select(Event, AnnouncementRevision).select_from(Event)
            .join(Announcement, Event.announcement_id == Announcement.id)
            .join(AnnouncementRevision, Event.evidence_id == AnnouncementRevision.id)
            .where(Announcement.source_key == source_key, Event.active.is_(True), Event.kind == "version")
            .order_by(Event.starts_on, Event.id)).all()
        maintenance_evidence = set(db.scalars(select(EventRevision.evidence_id)
            .join(Event).join(Announcement).where(Announcement.source_key == source_key, Event.kind == "version")))

        latest = select(func.max(AnnouncementRevision.id)).join(Announcement).where(
            Announcement.source_key == source_key,
        ).group_by(AnnouncementRevision.announcement_id)
        notices = db.scalars(select(AnnouncementRevision).where(
            AnnouncementRevision.id.in_(latest),
            or_(AnnouncementRevision.title.contains("重构"), AnnouncementRevision.title.contains("版本更新说明")),
        ).order_by(AnnouncementRevision.id.desc()))
        explicit = defaultdict(list)
        version_events = [event for event, _ in versions]
        for revision in notices:
            for candidate in reconstruction_candidates(revision.title, revision.body, version_events):
                end = candidate.get("end")
                if end and end.get("clock"):
                    start = candidate["start"]
                    explicit[_pool_name(candidate["title"]), start["day"]].append((revision, start, end))

        updated = 0
        for pool in pools:
            previous = db.scalar(select(EventRevision).where(EventRevision.event_id == pool.id)
                                 .order_by(EventRevision.id.desc()).limit(1))
            inferred = (previous is not None and previous.evidence_id != pool.evidence_id
                        and previous.evidence_id in maintenance_evidence
                        and (previous.ends_on, previous.ends_at) == (pool.ends_on, pool.ends_at))
            if pool.ends_on is not None and not inferred:
                continue
            matches = [item for item in explicit[_pool_name(pool.title), pool.starts_on.isoformat()]
                       if not (pool.starts_at and item[1].get("clock") and pool.starts_at != item[1]["clock"])]
            if matches:
                if len({(end["day"], end["clock"]) for _, _, end in matches}) != 1:
                    continue
                revision, _, end = matches[0]
                day, clock, quote = date.fromisoformat(end["day"]), end["clock"], end["quote"]
            else:
                following = [(event, revision) for event, revision in versions if event.starts_on > pool.starts_on]
                if not following:
                    continue
                day = following[0][0].starts_on
                confirmed = {}
                for version, revision in following:
                    if version.starts_on != day:
                        break
                    maintenance = endfield_candidates(revision.title, revision.body)
                    start = maintenance[0].get("start") if len(maintenance) == 1 and maintenance[0]["kind"] == "version" else None
                    if start and start["clock"] and (start["day"], start["clock"]) == (
                        version.starts_on.isoformat(), version.starts_at,
                    ):
                        confirmed.setdefault(version.starts_at, (revision, start["quote"]))
                if len(confirmed) != 1:
                    continue
                clock, (revision, quote) = next(iter(confirmed.items()))
            if day < pool.starts_on or (day == pool.starts_on and pool.starts_at and clock <= pool.starts_at):
                continue
            if (pool.ends_on, pool.ends_at) == (day, clock) and (not matches or not inferred):
                continue
            pool.ends_on, pool.ends_at = day, clock
            record(db, pool, revision.id, active=True, replace_primary=False, excerpt=quote)
            updated += 1
        return updated


def fill_arsenal_deadlines(engine):
    source_key = "endfield-cn"
    with Session(engine) as db, db.begin():
        if engine.dialect.name == "sqlite":
            db.execute(text("BEGIN IMMEDIATE"))
        pools = db.scalars(select(Event).join(Announcement).where(
            Announcement.source_key == source_key, Event.active.is_(True), Event.kind == "activity",
            Event.title.contains("武库申领"),
            Event.evidence_excerpt.contains("特许寻访"),
        ).order_by(Event.id).with_for_update(of=Event)).all()
        if not pools:
            return 0

        versions = list(db.scalars(select(Event).join(Announcement).where(
            Announcement.source_key == source_key, Event.active.is_(True), Event.kind == "version",
        ).order_by(Event.starts_on, Event.id)))

        latest = select(func.max(AnnouncementRevision.id)).join(Announcement).where(
            Announcement.source_key == source_key,
        ).group_by(AnnouncementRevision.announcement_id)
        notices = db.scalars(select(AnnouncementRevision).where(
            AnnouncementRevision.id.in_(latest),
            or_(AnnouncementRevision.title.contains("申领"), AnnouncementRevision.title.contains("版本更新说明")),
        ).order_by(AnnouncementRevision.id.desc()))
        explicit = defaultdict(list)
        for revision in notices:
            for candidate in arsenal_candidates(revision.title, revision.body, versions):
                end = candidate.get("end")
                if end and end.get("clock"):
                    start = candidate["start"]
                    explicit[_pool_name(candidate["title"]), start["day"]].append((revision, start, end))

        chartered_all = db.scalars(select(Event).join(Announcement).where(
            Announcement.source_key == source_key, Event.active.is_(True), Event.kind == "activity",
            Event.title.contains("特许寻访"),
        ).order_by(Event.starts_on, Event.id)).all()

        updated = 0
        for pool in pools:
            count_match = CHARTERED_END_COUNT.search(pool.evidence_excerpt or "")
            if not count_match:
                continue
            count = int(count_match.group(1))
            if count < 1:
                continue
            previous = db.scalar(select(EventRevision).where(EventRevision.event_id == pool.id)
                                 .order_by(EventRevision.id.desc()).limit(1))
            inferred = (previous is not None and previous.evidence_id != pool.evidence_id
                        and (previous.ends_on, previous.ends_at) == (pool.ends_on, pool.ends_at))
            if pool.ends_on is not None and not inferred:
                continue

            matches = [item for item in explicit[_pool_name(pool.title), pool.starts_on.isoformat()]
                       if not (pool.starts_at and item[1].get("clock") and pool.starts_at != item[1]["clock"])]
            if matches:
                if len({(end["day"], end["clock"]) for _, _, end in matches}) != 1:
                    continue
                revision, _, end = matches[0]
                day, clock, evidence_id, quote = (
                    date.fromisoformat(end["day"]), end["clock"], revision.id, end["quote"],
                )
            else:
                cycles = []
                seen_starts = set()
                for event in chartered_all:
                    if event.starts_on < pool.starts_on:
                        continue
                    cycle_key = (event.starts_on, event.starts_at)
                    if cycle_key not in seen_starts:
                        seen_starts.add(cycle_key)
                        cycles.append(event)
                if len(cycles) < count or cycles[count - 1].ends_on is None:
                    continue
                nth = cycles[count - 1]
                day, clock, evidence_id, quote = (
                    nth.ends_on, nth.ends_at, nth.evidence_id, nth.evidence_excerpt or nth.title,
                )

            if day < pool.starts_on or (day == pool.starts_on and pool.starts_at and clock and clock <= pool.starts_at):
                continue
            if (pool.ends_on, pool.ends_at) == (day, clock) and (not matches or not inferred):
                continue
            pool.ends_on, pool.ends_at = day, clock
            record(db, pool, evidence_id, active=True, replace_primary=False, excerpt=quote)
            updated += 1
        return updated


def version_activity_candidates(title, body, versions=()):
    if "版本更新说明" not in title:
        return []
    section = re.search(r"(?ms)^■\s*全新活动\s*$\n(.*?)(?=^■|\Z)", body)
    gameplay = re.findall(r"(?m)^(?:同时，[^\n]*?同步开放)(「[^」]+」限时挑战活动)\s*\n"
                          r"(·\s*活动时间[：:][^\n]+)", body)
    candidates = []
    sections = (re.split(r"(?m)^(?=\d+[.、])", section[1]) if section else [])
    for activity, timing in gameplay:
        sections.append(f"1.{activity}\n{timing}")
    for block in sections:
        heading = re.match(r"^\d+[.、]\s*(「[^」]+」[^\n]*活动)\s*\n", block)
        if not heading:
            continue
        timing = re.search(r"(?m)^\s*·?\s*活动时间[：:]\s*(.*(?:\n(?=\d{4}/)[^\n]*)*)", block)
        if not timing:
            continue
        for quote in timing[1].splitlines():
            quote = quote.strip()
            anchors = None
            try:
                if match := WINDOW.fullmatch(quote):
                    start, end = _point(match.groups()[:4], quote), _point(match.groups()[4:], quote)
                elif match := RELATIVE.fullmatch(quote):
                    version = _anchor_version(match[1], versions)
                    if version is None:
                        continue
                    start = {"day": version.starts_on, "clock": None, "quote": quote,
                             "year_inferred": False, "anchored_event_id": version.id}
                    end = _point(match.groups()[1:], quote)
                    anchors = {version.id: version.starts_on}
                else:
                    continue
                if end["day"] - start["day"] > timedelta(days=120):
                    continue
                activity = heading[1]
                candidate = {"kind": "activity", "title": activity, "title_quote": activity, "start": start, "end": end}
                candidates.extend(ground_proposals(
                    Proposals.model_validate({"events": [candidate]}), body, title, anchored_events=anchors,
                ))
            except ValueError:
                continue
    return candidates


def run_endfield_review(engine):
    ordinary = review_official_source(engine, "endfield-cn", EXTRACTOR, REVIEWER, endfield_candidates)
    reconstruction = review_official_source(
        engine, "endfield-cn", "endfield-reconstruction-v1", REVIEWER, reconstruction_candidates,
        guard_update=_guard_reconstruction_update,
    )
    arsenal = review_official_source(
        engine, "endfield-cn", ARSENAL_EXTRACTOR, REVIEWER, arsenal_candidates,
        guard_update=_guard_reconstruction_update,
    )
    activities = review_official_source(
        engine, "endfield-cn", "endfield-version-activity-v1", REVIEWER, version_activity_candidates,
        skip_confirmed=True,
    )
    result = {key: ordinary[key] + reconstruction[key] + arsenal[key] + activities[key] for key in ordinary}
    filled = fill_reconstruction_deadlines(engine) + fill_arsenal_deadlines(engine)
    if filled:
        result["deadlines_updated"] = filled
    return result
