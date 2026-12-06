import re
from datetime import date, timedelta

from workers.collectors.mihoyo import MIHOYO_SOURCES
from workers.official_review import review_official_source
from workers.processors.proposals import Proposals, ground_proposals
from workers.version_evidence import phase_candidates, version_phase

DAY_TIME = r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})\s+((?:[01]\d|2[0-3]):[0-5]\d)"
DAY_ONLY = r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})"
ZONE = r"(?:\s*[（(](?:UTC\s*\+\s*8|北京时间|服务器时间)[）)])?"
RANGE = re.compile(rf"^{DAY_TIME}{ZONE}\s*(?:-|~|～|—|至)\s*{DAY_TIME}{ZONE}[。.]?$")
START = re.compile(rf"^{DAY_TIME}{ZONE}(?:\s*开始(?:[，,]预计[^。]+)?)?[。.]?$")
RELATIVE_RANGE = re.compile(
    rf"^(?:(\d+\.\d+)\s*)?版本更新后\s*(?:-|~|～|—|至)\s*{DAY_TIME}{ZONE}[。.]?$"
)
INLINE_TIME = re.compile(
    rf"(?:活动时间|开放时间)为[：:]\s*([^\n，,。]+)"
)
WARP_TIME = re.compile(
    rf"跃迁时间为\s*(?:{DAY_TIME}|({DAY_ONLY}\s+\d+\.\d+版本更新后)){ZONE}\s*(?:-|~|～|—|至)\s*{DAY_TIME}{ZONE}"
)
FIVE_STAR = re.compile(r"限定5星角色((?:「[^」]+」)+)")
ZZZ_BANNER_AGENTS = re.compile(
    r"限定S级代理人\s*((?:\[[^\]]+\]\s*[、，,]?\s*)+)"
)
ZZZ_BANNER_BLOCK = re.compile(
    r"活动期间，限定S级代理人[\s\S]{1,220}?限定S级音擎[\s\S]{1,160}?概率将大幅提升[！!。.]"
    r"|活动期间，限定S级代理人[\s\S]{1,220}?概率将大幅提升[！!。.]"
)
ZZZ_BRACKET_NAME = re.compile(r"\[([^\]()（）]+)")


def _zzz_banner_details(title, body):
    if "限时频段" not in title:
        return title, title
    agents_match = ZZZ_BANNER_AGENTS.search(body)
    if not agents_match:
        return title, title
    names = [name.strip() for name in ZZZ_BRACKET_NAME.findall(agents_match.group(1)) if name.strip()]
    if not names:
        return title, title
    merged_title = f"{title} · {' / '.join(dict.fromkeys(names))}"
    block_match = ZZZ_BANNER_BLOCK.search(body)
    title_quote = block_match.group(0).strip() if block_match and len(block_match.group(0).strip()) <= 400 else title
    return merged_title, title_quote


def time_quotes(body, headings, *, inline=True):
    lines = body.splitlines()
    quotes = []
    for index, line in enumerate(lines):
        label = line.strip("■▌【】·● ")
        if label.rstrip("：:") in headings and index + 1 < len(lines):
            quotes.append(lines[index + 1])
        elif inline and label.partition("：")[0] in headings and "：" in label:
            quotes.append(label.partition("：")[2].strip())
        elif inline and (match := INLINE_TIME.search(line)):
            quotes.append(match.group(1).strip())
    return list(dict.fromkeys(quotes))


def _anchor_version(version_num, versions):
    versions = [version for version in versions if not version_phase(version.title)]
    if not versions:
        return None
    if version_num:
        matches = [event for event in versions if f"{version_num}版本" in event.title]
        return matches[0] if len(matches) == 1 else None
    return versions[0] if len(versions) == 1 else None


def _warp_candidates(title, body):
    candidates = []
    seen_titles = set()
    version_prefix = re.match(r"^(\d+\.\d+版本活动跃迁)", title)
    base_title = version_prefix.group(1) if version_prefix else title
    for line in body.splitlines():
        if line.startswith("▌"):
            break
        match = WARP_TIME.search(line)
        if not match:
            continue
        quote = match.group(0)
        if match.group(1):
            start = {
                "day": date(int(match.group(1)), int(match.group(2)), int(match.group(3))),
                "clock": match.group(4),
                "quote": quote,
                "year_inferred": False,
            }
        else:
            start = {
                "day": date(int(match.group(6)), int(match.group(7)), int(match.group(8))),
                "clock": None,
                "quote": quote,
                "year_inferred": False,
            }
        end = {
            "day": date(int(match.group(9)), int(match.group(10)), int(match.group(11))),
            "clock": match.group(12),
            "quote": quote,
            "year_inferred": False,
        }
        if end["day"] - start["day"] > timedelta(days=120):
            continue
        chars_match = FIVE_STAR.search(line)
        if not chars_match:
            continue
        names = list(dict.fromkeys(
            re.sub(r"[（(][^）)]*[）)]", "", raw).strip()
            for raw in re.findall(r"「([^」]+)」", chars_match.group(1))
            if raw.strip()
        ))
        if not names:
            continue
        lead = " / ".join(names)
        suffix = " 返场" if "返场" in line else ""
        item_title = f"{base_title} · {lead}{suffix}"
        if item_title in seen_titles:
            continue
        seen_titles.add(item_title)
        try:
            data = {
                "kind": "activity", "title": item_title, "title_quote": line[:400],
                "start": start, "end": end,
            }
            candidates.extend(ground_proposals(Proposals.model_validate({"events": [data]}), body, title))
        except ValueError:
            continue
    return candidates


def official_candidates(title, body, versions=()):
    if (phase := phase_candidates(title, body)) is not None:
        return phase
    if "版本更新说明" in title or ("版本" in title and title.endswith("更新公告")):
        kind = "version"
        headings = {"更新时间", "更新开始时间", "更新维护时间"}
        quotes = time_quotes(body, headings, inline=False) or time_quotes(body, headings)
    elif "活动跃迁" in title:
        kind = "activity"
        if not re.search(r"延期至|时间调整为|取消本次活动", body):
            warps = _warp_candidates(title, body)
            if warps:
                return warps
        return [{
            "kind": kind, "title": title, "title_quote": title, "start": None, "end": None,
            "automation_note": "活动跃迁公告未提取到具体 UP 5星角色与跃迁时间，转人工复核。",
        }]
    elif any(marker in title for marker in ("活动说明", "活动：", "活动:", "限时频段")):
        kind = "activity"
        quotes = time_quotes(body, {"活动时间", "开放时间"})
    else:
        return []
    entry = {
        "kind": kind, "title": title, "title_quote": title, "start": None, "end": None,
        "automation_note": "公告的时间依赖其他日程，或没有唯一的明确时间证据。",
    }
    if len(quotes) != 1 or re.search(r"延期至|时间调整为|取消本次活动", body):
        return [entry]
    quote = quotes[0]
    interval = RANGE.fullmatch(quote)
    start_only = START.fullmatch(quote) if kind == "version" else None
    relative = RELATIVE_RANGE.fullmatch(quote) if (not interval and kind == "activity") else None
    if not interval and not start_only and not relative:
        return [entry]

    def point(fields):
        year, month, day, clock = fields
        return {"day": date(int(year), int(month), int(day)), "clock": clock,
                "quote": quote, "year_inferred": False}

    try:
        anchored_events = None
        if relative:
            version = _anchor_version(relative.group(1), versions)
            if version is None:
                return [entry]
            start = {
                "day": version.starts_on, "clock": None, "quote": quote,
                "year_inferred": False, "anchored_event_id": version.id,
            }
            end = point(relative.groups()[1:])
            anchored_events = {version.id: version.starts_on}
        else:
            start = point((interval or start_only).groups()[:4])
            end = point(interval.groups()[4:]) if interval else None
        if end and end["day"] - start["day"] > timedelta(days=120):
            return [entry]
        event_title, title_quote = _zzz_banner_details(title, body)
        data = {"kind": kind, "title": event_title, "title_quote": title_quote, "start": start, "end": end}
        return ground_proposals(
            Proposals.model_validate({"events": [data]}), body, title, anchored_events=anchored_events,
        )
    except ValueError:
        return [entry]


def run_mihoyo_review(engine, game):
    source = MIHOYO_SOURCES[game]
    return review_official_source(
        engine, source["source_key"], "mihoyo-cn-official-v1",
        "自动审核 · " + source["game"], official_candidates, match_version_number=True,
    )
