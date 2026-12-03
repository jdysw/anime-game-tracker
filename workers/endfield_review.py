import re
from datetime import date, timedelta

from workers.official_review import review_official_source
from workers.processors.proposals import Proposals, ground_proposals

EXTRACTOR = "endfield-official-v1"
DAY_TIME = r"(\d{4})/(\d{1,2})/(\d{1,2})\s+((?:[01]\d|2[0-3]):[0-5]\d)"
ZONE = r"(?:\s*[（(](?:UTC\s*\+\s*8|北京时间|服务器时间)[）)])?"
WINDOW = re.compile(rf"^{DAY_TIME}{ZONE}\s*(?:-|~|～|至)\s*{DAY_TIME}{ZONE}$")
RELATIVE = re.compile(rf"^(?:「([^」]+)」)?版本更新后\s*(?:-|~|～|至)\s*{DAY_TIME}{ZONE}$")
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
    if not versions:
        return None
    if version_name:
        matches = [event for event in versions if version_name in event.title]
        return matches[0] if len(matches) == 1 else None
    return versions[0] if len(versions) == 1 else None


def endfield_candidates(title, body, versions=()):
    lines = body.splitlines()
    if "版本更新说明" in title:
        kind = "version"
        windows = [lines[index + 1] for index, line in enumerate(lines[:-1])
                   if line.lstrip("■ ").rstrip("：:") == "更新维护时间"]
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
        def point(fields):
            year, month, day, clock = fields
            return {"day": date(int(year), int(month), int(day)), "clock": clock,
                    "year_inferred": False, "quote": quote}

        anchored_events = None
        if match:
            start, end = point(match.groups()[:4]), point(match.groups()[4:])
        else:
            version = _anchor_version(relative.group(1), versions)
            if version is None:
                return [entry]
            start = {
                "day": version.starts_on, "clock": None, "year_inferred": False,
                "quote": quote, "anchored_event_id": version.id,
            }
            end = point(relative.groups()[1:])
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


def run_endfield_review(engine):
    return review_official_source(engine, "endfield-cn", EXTRACTOR, REVIEWER, endfield_candidates)
