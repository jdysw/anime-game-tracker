import re
from datetime import date

from workers.cn_games_review import _infer_date, _pub_reference
from workers.official_review import review_official_source
from workers.processors.proposals import Proposals, ground_proposals

POINT = (
    r"(?:(?P<year>20\d{2})\s*[年/-]\s*)?(?P<month>\d{1,2})\s*[月/-]\s*"
    r"(?P<day>\d{1,2})\s*日?(?:\s*(?:上午|早上)?\s*(?P<hour>[01]?\d|2[0-3])[:：](?P<minute>[0-5]\d))?"
)
SCOPE = r"(?:国服|全球|全平台|多平台)"
ACTION = r"(?:开启|上线|开服|开放)"
CORRECTION = re.compile(r"延期|推迟|提前|改期|调整(?:为|至)")
BLOCKED = re.compile(r"删档|限量测试|资格测试|需要测试资格|仅限海外|海外服")
OTHER_ZONE = re.compile(r"UTC\s*[+-]\s*(?!8\b)\d+|GMT\s*[+-]\s*(?!8\b)\d+|美西|日本时间")


def launch_candidates(game: str, title: str, body: str):
    subject = re.escape("《" + game + "》")
    patterns = (
        re.compile(rf"{subject}\s*(?:{SCOPE}\s*)?公测\s*(?:正式)?(?:定档|将于|于|提前至|延期至|调整至)\s*{POINT}"
                   rf"(?:\s*[（(](?:UTC\s*\+\s*8|北京时间)[）)])?(?:\s*{SCOPE})?(?:\s*同步)?(?:\s*正式)?(?:\s*{ACTION})?"),
        re.compile(rf"{subject}\s*(?:将于|于|提前至|延期至|调整至)\s*{POINT}"
                   rf"\s*(?:{SCOPE}\s*)?(?:正式\s*)?(?:公测(?:{ACTION})?|全平台上线|正式上线|正式开服|开服)"),
    )
    entry = {"kind": "launch", "title": game + "公测开服", "title_quote": "《" + game + "》", "start": None, "end": None}
    points = {}
    ref = _pub_reference(body)
    for line in body.splitlines():
        for pattern in patterns:
            for match in pattern.finditer(line):
                if (BLOCKED.search(line) or OTHER_ZONE.search(line)
                        or re.match(r"\s*(?:直播|前瞻|预约|预下载|招募|活动|抽奖|福利|公布|发布)", line[match.end():])):
                    continue
                try:
                    month, day = int(match["month"]), int(match["day"])
                    starts_on = date(int(match["year"]), month, day) if match["year"] else _infer_date(month, day, ref)
                except (TypeError, ValueError):
                    continue
                clock = f'{int(match["hour"]):02d}:{match["minute"]}' if match["hour"] else None
                key = (starts_on, clock)
                year_inferred = match["year"] is None
                if key not in points or (points[key][1] and not year_inferred):
                    points[key] = (match[0], year_inferred)
    if not points:
        return []
    # One source may state the day in its headline and the time in its FAQ.
    days = {day for day, _ in points}
    clocks = {clock for _, clock in points if clock}
    if len(days) != 1 or len(clocks) > 1:
        return [{**entry, "automation_note": "同一公告存在不同开服时间，请核对原文。"}]
    day = next(iter(days))
    clock = next(iter(clocks), None)
    quote, year_inferred = points[day, clock]
    entry["start"] = {"day": day, "clock": clock, "quote": quote, "year_inferred": year_inferred}
    try:
        return ground_proposals(Proposals.model_validate({"events": [entry]}), body, title)
    except ValueError:
        return [{**entry, "start": None}]


def allow_launch_update(event, candidate):
    start = candidate["start"]
    changed = event.starts_on.isoformat() != start["day"] or (
        event.starts_at is not None and event.starts_at != start["clock"]
    )
    return not changed or bool(CORRECTION.search(start["quote"]))


def review_launch_source(engine, source):
    def extract(title, body):
        return launch_candidates(source["game"], title, body)

    return review_official_source(
        engine, source["source_key"], "official-launch-v1", "自动审核 · 国服开服", extract,
        guard_update=allow_launch_update,
    )
