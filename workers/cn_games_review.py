import re
from datetime import date, timedelta

from workers.date_parsing import (
    CLOCK_ONLY,
    FULL_DT,
    SHORT_DT,
    ZONE,
    anchor_version,
    interleave_role_and_weapon,
    pad_clock as _pad_clock,
)
from workers.official_review import review_official_source, shanghai_observed_day
from workers.processors.proposals import Proposals, ground_proposals
from workers.publishers.event_matching import ORIGINAL_WINDOW, R1999_TIME_CHANGE
from workers.version_evidence import phase_candidates, version_number, version_phase

FULL_RANGE = re.compile(rf"{FULL_DT}{ZONE}\s*(?:~|～|-|—|至)\s*(?:{FULL_DT}|{CLOCK_ONLY}){ZONE}")
SHORT_RANGE = re.compile(rf"{SHORT_DT}{ZONE}\s*(?:~|～|-|—|至)\s*(?:{SHORT_DT}|{CLOCK_ONLY}){ZONE}")
REL_RANGE = re.compile(rf"(?:(\d+\.\d+)\s*)?版本更新后\s*(?:~|～|-|—|至)\s*{FULL_DT}{ZONE}")
PUB_LABEL_LINE = re.compile(
    r"^(?:发布日期|发布时间|公告日期|发表于)[：:]\s*"
    r"(20\d{2})[.\-/年](\d{1,2})[.\-/月](\d{1,2})日?"
    r"(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?$"
)
PUB_STANDALONE_LINE = re.compile(
    r"^(20\d{2})[.\-/年](\d{1,2})[.\-/月](\d{1,2})日?"
    r"(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?$"
)
CANCEL = re.compile(r"延期至|时间调整为|取消(?:本次|该)活动")
WEIBO_RELEASE = re.compile(
    r"(?P<title>\d+\.\d+\s*版本\s*[「【][^」】\n]+[」】])\s*(?:将于|于)\s*"
    r"(?:(?P<year>20\d{2})年)?(?P<month>\d{1,2})月(?P<day>\d{1,2})日"
    r"(?:\s*(?P<hour>\d{1,2})[:：](?P<minute>[0-5]\d))?\s*(?:正式开启|正式上线|正式开幕)"
)
WUWA_CHAPTER_RELEASE = re.compile(
    r"《鸣潮[：:](?P<chapter>[^》\n]+)》[^\n。！]{0,16}?"
    r"(?:(?P<year>20\d{2})年)?(?P<month>\d{1,2})月(?P<day>\d{1,2})日\s*(?:正式开启|正式上线)"
)
WUWA_ROLE_CONVENES = re.compile(
    r"((?:[\[「【][^\]」】\n]{2,20}[\]」】][ \t]*[、，,]?[ \t]*)+)角色活动唤取"
)
WUWA_WEAPON_CONVENES = re.compile(
    r"((?:[\[「【][^\]」】\n]{2,20}[\]」】][ \t]*[、，,]?[ \t]*)+)武器活动唤取"
)
WUWA_POOL_NAME = re.compile(r"[\[「【]([^\]」】\n]{2,20})[\]」】]")
WUWA_POOL_TARGET = re.compile(r"^(.+?)[（(]([^）)]+)[）)]$")


def _wuwa_split_banners(title: str, body: str) -> list[tuple[str, str]]:
    if "唤取" not in title and "唤取" not in body:
        return []

    role_entries: list[tuple[str, str]] = []
    weapon_entries: list[tuple[str, str]] = []
    for raw_line in body.splitlines():
        line = raw_line.strip()
        for prefix, bucket in (("角色活动唤取：", role_entries), ("武器活动唤取：", weapon_entries)):
            if not line.startswith(prefix):
                continue
            pool_kind = prefix.rstrip("：")
            for item in re.split(r"[、，,]", line.removeprefix(prefix)):
                clean = item.strip()
                if not clean:
                    continue
                if m := WUWA_POOL_TARGET.match(clean):
                    formatted = f"「{m.group(1).strip()}」{pool_kind} · {m.group(2).strip()}"
                else:
                    formatted = f"{pool_kind} · {clean}"
                bucket.append((formatted, line[:400]))

    if role_entries or weapon_entries:
        return interleave_role_and_weapon(role_entries, weapon_entries)

    def _extract_bracketed(pattern, pool_kind):
        m = pattern.search(body)
        if not m:
            return []
        pools = list(dict.fromkeys(p.strip() for p in WUWA_POOL_NAME.findall(m.group(1)) if p.strip()))
        quote_line = next((line.strip() for line in body.splitlines() if m.group(0) in line), m.group(0))
        quote = quote_line[:400]
        return [(f"{pool_kind} · 「{p}」", quote) for p in pools]

    roles = _extract_bracketed(WUWA_ROLE_CONVENES, "角色活动唤取")
    weapons = _extract_bracketed(WUWA_WEAPON_CONVENES, "武器活动唤取")
    return interleave_role_and_weapon(roles, weapons)


def _explicit_pub_date(body: str) -> date | None:
    lines = [line.strip() for line in body.splitlines()[:8]]
    for line in lines:
        if m := PUB_LABEL_LINE.fullmatch(line):
            try:
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                continue
    for line in lines[:5]:
        if m := PUB_STANDALONE_LINE.fullmatch(line):
            try:
                return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                continue
    return None


def _original_window_start_day(body: str) -> date | None:
    matches = ORIGINAL_WINDOW.findall(body)
    if len(matches) != 1:
        return None
    m = re.match(r"(\d{4})年(\d{1,2})月(\d{1,2})日", matches[0][0].replace(" ", ""))
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _pub_reference(body: str, fallback_day: date | str | None = None, *, confirmed_adjustment: bool = False) -> date | None:
    if explicit := _explicit_pub_date(body):
        return explicit
    if confirmed_adjustment:
        if orig_start := _original_window_start_day(body):
            return orig_start
    return shanghai_observed_day(fallback_day)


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


def _infer_end_date(month: int, day: int, start_day: date) -> date:
    for y in (start_day.year, start_day.year + 1):
        try:
            candidate = date(y, month, day)
        except ValueError:
            continue
        if start_day <= candidate <= start_day + timedelta(days=90):
            return candidate
    raise ValueError("推断结束日期与开始日期相隔过远")


def _anchor_version(version_num, versions):
    return anchor_version(version_num, versions, match_version_number=True)


def _classify(title: str) -> str | None:
    if any(k in title for k in ("封禁公示", "答谢", "PV", "展示", "前瞻节目回顾", "制作组播报")):
        return None
    if any(k in title for k in ("公测开启", "正式开服", "全平台公测")):
        return "launch"
    if version_phase(title) or any(k in title for k in ("版本更新", "停服维护", "停机维护", "不停服更新", "版本内容说明", "维护公告")):
        return "version"
    if any(k in title for k in ("活动", "唤取", "征集", "祈愿", "限定")):
        return "activity"
    return None


def _wuwa_version_release_candidates(title: str, body: str, observed_day: date | None):
    if "鸣潮" not in title or not any(k in title for k in ("版本内容前瞻", "版本前瞻通讯")):
        return []
    if CANCEL.search(body):
        return []
    ver = version_number(title) or version_number(body)
    if not ver:
        return []
    ref = _pub_reference(body, fallback_day=observed_day)
    for line in body.splitlines():
        m = WUWA_CHAPTER_RELEASE.search(line)
        if not m:
            continue
        year_s, month_s, day_s = m.group("year"), m.group("month"), m.group("day")
        try:
            if year_s:
                start_day = date(int(year_s), int(month_s), int(day_s))
                inferred = False
            elif ref is not None:
                start_day = _infer_date(int(month_s), int(day_s), ref)
                inferred = True
            else:
                continue
        except ValueError:
            continue
        chapter = m.group("chapter").strip()
        quote = line.strip()[:400]
        data = {
            "kind": "version",
            "title": f"{ver}版本「{chapter}」",
            "title_quote": quote,
            "start": {"day": start_day, "clock": None, "quote": quote, "year_inferred": inferred},
            "end": None,
        }
        try:
            return ground_proposals(Proposals.model_validate({"events": [data]}), body, title)
        except ValueError:
            return []
    return []


def cn_official_candidates(
    title: str,
    body: str,
    versions=(),
    *,
    schedule_text=None,
    kind=None,
    confirmed_adjustment=False,
    observed_day: date | None = None,
):
    if kind is None and (phase := phase_candidates(title, body)) is not None:
        return phase
    if kind is None and (wuwa_ver := _wuwa_version_release_candidates(title, body, observed_day)):
        return wuwa_ver
    kind = kind or _classify(title)
    if kind is None:
        return []
    entry = {
        "kind": kind, "title": title, "title_quote": title, "start": None, "end": None,
        "automation_note": "公告未找到可直接核对的唯一北京时间区间，请对照原文复核。",
    }
    if CANCEL.search(body) and not confirmed_adjustment:
        return [entry]

    lines = (body if schedule_text is None else schedule_text).splitlines()
    if kind == "version" and schedule_text is None:
        maintenance = [
            lines[index + 1] for index, line in enumerate(lines[:-1])
            if line.strip("✦■▌【】 \t").rstrip("：:") in {"更新维护时间", "停服维护时间", "停机维护时间"}
        ]
        if maintenance:
            lines = maintenance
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
                split_entries = (
                    _wuwa_split_banners(title, body)
                    if (kind == "activity" and schedule_text is None and "唤取" in title)
                    else []
                )
                if split_entries:
                    events = [
                        {"kind": kind, "title": ev_title, "title_quote": title_quote, "start": start, "end": end}
                        for ev_title, title_quote in split_entries
                    ]
                else:
                    events = [{"kind": kind, "title": title, "title_quote": title, "start": start, "end": end}]
                return ground_proposals(Proposals.model_validate({"events": events}), body, title)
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
    ref = _pub_reference(body, fallback_day=observed_day, confirmed_adjustment=confirmed_adjustment)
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
                    end_day = _infer_end_date(int(g[4]), int(g[5]), start_day)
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
    "re1999_weibo": ("re1999-cn-weibo", "re1999-weibo-v1", "自动审核 · 重返未来：1999官方微博"),
    "nte": ("nte-cn", "nte-official-v1", "自动审核 · 异环"),
}


WEIBO_BANNER_HEAD = re.compile(r"[「【『]([^」】』\n]{2,30})[」】』]\s*(活动征集|限时征集|轮换征集|角色征集|征集)")
WEIBO_STAR_GROUP = re.compile(r"★+[：:]\s*([^★\n]+)")


def _re1999_banner(title: str, body: str, *, observed_day: date | None = None):
    if "▶▶征集开放时间◀◀" not in body:
        return []
    head_match = WEIBO_BANNER_HEAD.search(body) or WEIBO_BANNER_HEAD.search(title)
    if not head_match:
        return []
    pool_name, pool_kind = head_match.group(1).strip(), head_match.group(2).strip()
    schedule_section = body.split("▶▶征集开放时间◀◀", 1)[1].split("▶▶", 1)[0].strip()

    roles: list[str] = []
    if "▶▶UP角色◀◀" in body:
        up_section = body.split("▶▶UP角色◀◀", 1)[1].split("▶▶", 1)[0]
        for m in WEIBO_STAR_GROUP.finditer(up_section):
            for part in re.split(r"[、,，/／]", m.group(1)):
                clean = re.sub(r"[（(][^）)]*[）)]", "", part).strip()
                if clean and clean not in roles:
                    roles.append(clean)

    formatted_title = f"「{pool_name}」{pool_kind}"
    if roles:
        formatted_title += " · " + " / ".join(roles)

    quote_line = next((line.strip() for line in body.splitlines() if head_match.group(0) in line), head_match.group(0))
    if len(quote_line) > 400:
        quote_line = head_match.group(0)
    candidates = cn_official_candidates(
        quote_line, body, schedule_text=schedule_section, kind="activity", observed_day=observed_day,
    )
    if not candidates or not candidates[0].get("start"):
        return candidates
    candidate = dict(candidates[0])
    candidate["title"] = formatted_title
    candidate["title_quote"] = quote_line
    return [candidate]


def re1999_official_candidates(title: str, body: str, versions=(), *, observed_day: date | None = None):
    adjustments = R1999_TIME_CHANGE.findall(body)
    if adjustments and not re.search(r"取消(?:本次|该)活动", body):
        return cn_official_candidates(
            title, body, versions, schedule_text="\n".join(adjustments), kind="activity",
            confirmed_adjustment=True, observed_day=observed_day,
        )
    if banner := _re1999_banner(title, body, observed_day=observed_day):
        return banner
    return cn_official_candidates(title, body, versions, observed_day=observed_day)


def re1999_weibo_candidates(title: str, body: str, *, observed_day: date | None = None):
    match = WEIBO_RELEASE.search(body)
    if match:
        version_title = match["title"]
        entry = {
            "kind": "version", "title": version_title, "title_quote": version_title,
            "start": None, "end": None,
        }
        ref = _pub_reference(body, fallback_day=observed_day)
        if CANCEL.search(body) or (not match["year"] and ref is None):
            return [entry]
        try:
            month, day = int(match["month"]), int(match["day"])
            starts_on = date(int(match["year"]), month, day) if match["year"] else _infer_date(month, day, ref)
            entry["start"] = {
                "day": starts_on, "clock": _pad_clock(match["hour"], match["minute"]) if match["hour"] else None,
                "quote": match[0], "year_inferred": match["year"] is None,
            }
            return ground_proposals(Proposals.model_validate({"events": [entry]}), body, title)
        except ValueError:
            return [{**entry, "start": None}]
    if banner := _re1999_banner(title, body, observed_day=observed_day):
        return banner
    if "活动" in title and "▶▶活动时间◀◀" in body and len(title) <= 200:
        section = body.split("▶▶活动时间◀◀", 1)[1].split("▶▶", 1)[0].strip()
        named = [re.fullmatch(r"(【[^】]+】)\s*(.+)", line) for line in section.splitlines()]
        if len(named) > 1 and all(named) and not CANCEL.search(body):
            entries = []
            for part in named:
                heading, schedule = part.groups()
                candidate, = cn_official_candidates(
                    heading, body, schedule_text=schedule, kind="activity", observed_day=observed_day,
                )
                if not candidate["start"]:
                    break
                if "签到" in title:
                    candidate["title"] += "签到活动"
                entries.append(candidate)
            if len(entries) == len(named) and len({item["title"] for item in entries}) == len(entries):
                return entries
            return cn_official_candidates(title, body, schedule_text="", kind="activity", observed_day=observed_day)
        return cn_official_candidates(title, body, schedule_text=section, kind="activity", observed_day=observed_day)
    return []


def run_cn_game_review(engine, game_key: str, *, revision_id=None):
    source_key, extractor, reviewer = GAME_REVIEW_CONFIG[game_key]
    extract = cn_official_candidates
    if game_key == "re1999":
        extract = re1999_official_candidates
    elif game_key == "re1999_weibo":
        def extract(title, body, versions, *, observed_day=None):
            adjustments = R1999_TIME_CHANGE.findall(body)
            if adjustments and not re.search(r"取消(?:本次|该)活动", body):
                return cn_official_candidates(
                    title, body, versions, schedule_text="\n".join(adjustments), kind="activity",
                    confirmed_adjustment=True, observed_day=observed_day,
                )
            if candidates := re1999_weibo_candidates(title, body, observed_day=observed_day):
                return candidates
            return re1999_official_candidates(title, body, versions, observed_day=observed_day)
    result = review_official_source(
        engine, source_key, extractor, reviewer, extract,
        match_version_number=True, revision_id=revision_id,
    )
    if game_key == "wuwa":
        sections = review_official_source(engine, source_key, "wuwa-activities-v1", reviewer, wuwa_version_activities,
                                          revision_id=revision_id)
        for key, value in sections.items():
            result[key] += value
    return result


def wuwa_version_activities(title: str, body: str, versions=(), *, observed_day: date | None = None):
    if _classify(title) != "version" or "【版本活动】" not in body or CANCEL.search(body):
        return []
    section = body.split("【版本活动】", 1)[1]
    result = []
    heading = ""
    for line in section.splitlines():
        if line.startswith("✦") and line.endswith("✦"):
            break
        if match := re.match(r"^(\[[^]]+\])[^：:]*活动$", line):
            heading = match[1]
        elif heading and (match := re.fullmatch(r"✦活动时间[：:]\s*(.+)", line)):
            result.extend(cn_official_candidates(
                heading, body, versions, schedule_text=match[1], kind="activity", observed_day=observed_day,
            ))
            heading = ""
    return result
