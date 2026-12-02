import re
from datetime import date, timedelta

from workers.official_review import review_official_source
from workers.processors.proposals import Proposals, ground_proposals

FULL_DT = r"(\d{4})[/-年](\d{1,2})[/-月](\d{1,2})日?\s*(\d{1,2})[:：]([0-5]\d)"
SHORT_DT = r"(\d{1,2})月(\d{1,2})日\s*(\d{1,2})[:：]([0-5]\d)"
CLOCK_ONLY = r"(\d{1,2})[:：]([0-5]\d)"
ZONE = r"(?:\s*[（(](?:UTC\s*\+\s*8|北京时间|服务器时间)[）)])?"

FULL_RANGE = re.compile(rf"{FULL_DT}{ZONE}\s*(?:~|～|-|—|至)\s*(?:{FULL_DT}|{CLOCK_ONLY}){ZONE}")
SHORT_RANGE = re.compile(rf"{SHORT_DT}{ZONE}\s*(?:~|～|-|—|至)\s*(?:{SHORT_DT}|{CLOCK_ONLY}){ZONE}")
REL_RANGE = re.compile(rf"(?:(\d+\.\d+)\s*)?版本更新后\s*(?:~|～|-|—|至)\s*{FULL_DT}{ZONE}")
PUB_DATE = re.compile(r"(20\d{2})[.\-/年](\d{1,2})[.\-/月](\d{1,2})日?")
CANCEL = re.compile(r"延期至|时间调整为|取消(?:本次|该)活动")


def _pad_clock(hour: str, minute: str) -> str:
    return f"{int(hour):02d}:{minute}"


def _pub_reference(body: str) -> date | None:
    for line in body.splitlines()[:8]:
        m = PUB_DATE.search(line)
        if m:
            try:
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                continue
    return None


def _infer_date(month: int, day: int, ref: date) -> date:
    options = []
    for y in (ref.year - 1, ref.year, ref.year + 1):
        try:
            options.append(date(y, month, day))
        except ValueError:
            continue
    best = min(options, key=lambda d: abs(d - ref))
    if not ref - timedelta(days=2) <= best <= ref + timedelta(days=90):
        raise ValueError("推断日期与发布日期相隔过远")
    return best


def _anchor_version(version_num, versions):
    if not versions:
        return None
    if version_num:
        matches = [ev for ev in versions if f"{version_num}版本" in ev.title or ev.title.startswith(version_num)]
        return matches[0] if len(matches) == 1 else None
    return versions[0] if len(versions) == 1 else None


def _classify(title: str) -> str | None:
    if any(k in title for k in ("封禁公示", "答谢", "PV", "展示", "前瞻节目回顾", "制作组播报")):
        return None
    if any(k in title for k in ("公测开启", "正式开服", "全平台公测")):
        return "launch"
    if any(k in title for k in ("版本更新", "停服维护", "停机维护", "不停服更新", "版本内容说明", "维护公告")):
        return "version"
    if any(k in title for k in ("活动", "唤取", "征集", "祈愿", "限定")):
        return "activity"
    return None


def cn_official_candidates(title: str, body: str, versions=()):
    kind = _classify(title)
    if kind is None:
        return []
    entry = {
        "kind": kind, "title": title, "title_quote": title, "start": None, "end": None,
        "automation_note": "公告未找到可直接核对的唯一北京时间区间，请对照原文复核。",
    }
    if CANCEL.search(body):
        return [entry]

    lines = body.splitlines()
    # 1. Prefer explicit full-year ranges
    full_matches = list(dict.fromkeys(m.group(0) for line in lines if (m := FULL_RANGE.search(line))))
    if len(full_matches) == 1:
        quote = full_matches[0]
        m = FULL_RANGE.search(quote)
        g = m.groups()
        try:
            start = {
                "day": date(int(g[0]), int(g[1]), int(g[2])),
                "clock": _pad_clock(g[3], g[4]),
                "quote": quote, "year_inferred": False,
            }
            if g[5]:
                end = {
                    "day": date(int(g[5]), int(g[6]), int(g[7])),
                    "clock": _pad_clock(g[8], g[9]),
                    "quote": quote, "year_inferred": False,
                }
            else:
                end = {
                    "day": start["day"],
                    "clock": _pad_clock(g[10], g[11]),
                    "quote": quote, "year_inferred": False,
                }
            if end["day"] - start["day"] <= timedelta(days=120):
                data = {"kind": kind, "title": title, "title_quote": title, "start": start, "end": end}
                return ground_proposals(Proposals.model_validate({"events": [data]}), body, title)
        except ValueError:
            pass

    # 2. Relative version-anchored activity ranges
    if kind == "activity":
        rel_matches = list(dict.fromkeys(m.group(0) for line in lines if (m := REL_RANGE.search(line))))
        if len(rel_matches) == 1:
            quote = rel_matches[0]
            m = REL_RANGE.search(quote)
            version = _anchor_version(m.group(1), versions)
            if version is not None:
                g = m.groups()
                try:
                    start = {
                        "day": version.starts_on, "clock": None, "quote": quote,
                        "year_inferred": False, "anchored_event_id": version.id,
                    }
                    end = {
                        "day": date(int(g[1]), int(g[2]), int(g[3])),
                        "clock": _pad_clock(g[4], g[5]),
                        "quote": quote, "year_inferred": False,
                    }
                    if end["day"] - start["day"] <= timedelta(days=120):
                        data = {"kind": kind, "title": title, "title_quote": title, "start": start, "end": end}
                        return ground_proposals(
                            Proposals.model_validate({"events": [data]}), body, title,
                            anchored_events={version.id: version.starts_on},
                        )
                except ValueError:
                    pass

    # 3. Yearless month/day ranges anchored by article publication date (common in NTE maintenance notices)
    ref = _pub_reference(body)
    if ref is not None:
        short_matches = list(dict.fromkeys(m.group(0) for line in lines if (m := SHORT_RANGE.search(line))))
        if len(short_matches) == 1:
            quote = short_matches[0]
            m = SHORT_RANGE.search(quote)
            g = m.groups()
            try:
                start_day = _infer_date(int(g[0]), int(g[1]), ref)
                start = {
                    "day": start_day, "clock": _pad_clock(g[2], g[3]),
                    "quote": quote, "year_inferred": True,
                }
                if g[4]:
                    end_day = _infer_date(int(g[4]), int(g[5]), ref)
                    end = {
                        "day": end_day, "clock": _pad_clock(g[6], g[7]),
                        "quote": quote, "year_inferred": True,
                    }
                else:
                    end = {
                        "day": start_day, "clock": _pad_clock(g[8], g[9]),
                        "quote": quote, "year_inferred": True,
                    }
                if end["day"] - start["day"] <= timedelta(days=90):
                    data = {"kind": kind, "title": title, "title_quote": title, "start": start, "end": end}
                    return ground_proposals(Proposals.model_validate({"events": [data]}), body, title)
            except ValueError:
                pass

    return [entry]


GAME_REVIEW_CONFIG = {
    "wuwa": ("wuwa-cn", "wuwa-official-v1", "自动审核 · 鸣潮"),
    "re1999": ("re1999-cn", "re1999-official-v1", "自动审核 · 重返未来：1999"),
    "nte": ("nte-cn", "nte-official-v1", "自动审核 · 异环"),
}


def run_cn_game_review(engine, game_key: str):
    source_key, extractor, reviewer = GAME_REVIEW_CONFIG[game_key]
    return review_official_source(engine, source_key, extractor, reviewer, cn_official_candidates)
