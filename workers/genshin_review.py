import re
from datetime import date, timedelta

from workers.date_parsing import SLASH_DAY_TIME as DAY_TIME, anchor_version
from workers.official_review import review_official_source
from workers.processors.proposals import Proposals, ground_proposals
from workers.version_evidence import phase_candidates

EXTRACTOR = "genshin-ann-v1"
REVIEWER = "自动审核 · 原神"
RANGE = re.compile(rf"{DAY_TIME}\s*(?:~|～|-|—|至)\s*{DAY_TIME}")
RELATIVE_RANGE = re.compile(rf"(?:(\d+\.\d+)\s*)?版本更新后\s*(?:~|～|-|—|至)\s*{DAY_TIME}")
VERSION_START = re.compile(rf"^{DAY_TIME}(?:\s*开始(?:[，,]预计[^。]+)?)?[。.]?$")


def _anchor_version(version_num, versions):
    return anchor_version(version_num, versions)


def genshin_candidates(title, body, versions=()):
    if (phase := phase_candidates(title, body)) is not None:
        return phase
    if "版本更新说明" in title:
        kind = "version"
    elif any(marker in title for marker in ("活动", "祈愿")):
        kind = "activity"
    else:
        return []

    entry = {
        "kind": kind, "title": title, "title_quote": title, "start": None, "end": None,
        "automation_note": "公告未提供可直接核对的唯一北京时间区间。",
    }
    if re.search(r"延期至|时间调整为|取消本次活动", body):
        return [entry]

    lines = body.splitlines()
    if kind == "version":
        quotes = [
            lines[i + 1] for i, line in enumerate(lines[:-1])
            if line.strip("〓■▌【】 ") in ("更新时间", "更新开始时间", "停服维护时间")
        ]
        if len(quotes) != 1:
            return [entry]
        quote = quotes[0]
        match = RANGE.search(quote) or VERSION_START.fullmatch(quote)
        if not match:
            return [entry]
        groups = match.groups()
        start = {
            "day": date(int(groups[0]), int(groups[1]), int(groups[2])),
            "clock": groups[3], "quote": quote, "year_inferred": False,
        }
        end = None
        if len(groups) == 8:
            end = {
                "day": date(int(groups[4]), int(groups[5]), int(groups[6])),
                "clock": groups[7], "quote": quote, "year_inferred": False,
            }
        try:
            data = {"kind": kind, "title": title, "title_quote": title, "start": start, "end": end}
            return ground_proposals(Proposals.model_validate({"events": [data]}), body, title)
        except ValueError:
            return [entry]

    whole_activity = [
        lines[i + 1] for i, line in enumerate(lines[:-1]) if line.rstrip("：:") == "整体活动时间"
    ]
    timing_text = "\n".join(whole_activity) if whole_activity else body
    exact_matches = list(dict.fromkeys(m.group(0) for m in RANGE.finditer(timing_text)))
    rel_matches = list(dict.fromkeys(m.group(0) for m in RELATIVE_RANGE.finditer(timing_text)))

    try:
        anchored_events = None
        if len(exact_matches) == 1:
            quote = exact_matches[0]
            m = RANGE.search(quote)
            g = m.groups()
            start = {
                "day": date(int(g[0]), int(g[1]), int(g[2])),
                "clock": g[3], "quote": quote, "year_inferred": False,
            }
            end = {
                "day": date(int(g[4]), int(g[5]), int(g[6])),
                "clock": g[7], "quote": quote, "year_inferred": False,
            }
        elif len(exact_matches) == 0 and len(rel_matches) == 1:
            quote = rel_matches[0]
            m = RELATIVE_RANGE.search(quote)
            version = _anchor_version(m.group(1), versions)
            if version is None:
                return [entry]
            g = m.groups()
            start = {
                "day": version.starts_on, "clock": None, "quote": quote,
                "year_inferred": False, "anchored_event_id": version.id,
            }
            end = {
                "day": date(int(g[1]), int(g[2]), int(g[3])),
                "clock": g[4], "quote": quote, "year_inferred": False,
            }
            anchored_events = {version.id: version.starts_on}
        else:
            return [entry]

        if end["day"] - start["day"] > timedelta(days=120):
            return [entry]
        data = {"kind": kind, "title": title, "title_quote": title, "start": start, "end": end}
        return ground_proposals(
            Proposals.model_validate({"events": [data]}), body, title, anchored_events=anchored_events,
        )
    except ValueError:
        return [entry]


def run_genshin_review(engine):
    return review_official_source(
        engine, "genshin-cn", EXTRACTOR, REVIEWER, genshin_candidates, match_version_number=True,
    )
