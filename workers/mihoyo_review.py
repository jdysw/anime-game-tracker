import re
from datetime import date, timedelta

from workers.collectors.mihoyo import MIHOYO_SOURCES
from workers.date_parsing import SLASH_DAY_TIME as DAY_TIME, ZONE, anchor_version, interleave_role_and_weapon
from workers.official_review import review_official_source
from workers.processors.proposals import Proposals, ground_proposals
from workers.version_evidence import phase_candidates

DAY_ONLY = r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})"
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
FIVE_STAR_CONE = re.compile(r"限定5星光锥((?:「[^」]+」)+)")
ZZZ_BANNER_AGENTS = re.compile(
    r"限定S级代理人\s*((?:\[[^\]]+\]\s*[、，,]?\s*)+)"
)
ZZZ_BANNER_WENGINES = re.compile(
    r"限定S级音擎\s*((?:\[[^\]]+\]\s*[、，,]?\s*)+)"
)
ZZZ_BRACKET_NAME = re.compile(r"\[([^\]()（）]+)")


def _zzz_banner_entries(title, body):
    if "限时频段" not in title:
        return [(title, title)]
    ver_match = re.match(r"^(\d+\.\d+版本)", title)
    ver_prefix = ver_match.group(1) if ver_match else ""
    agents_match = ZZZ_BANNER_AGENTS.search(body)
    wengines_match = ZZZ_BANNER_WENGINES.search(body)
    agents = (
        list(dict.fromkeys(n.strip() for n in ZZZ_BRACKET_NAME.findall(agents_match.group(1)) if n.strip()))
        if agents_match else []
    )
    wengines = (
        list(dict.fromkeys(n.strip() for n in ZZZ_BRACKET_NAME.findall(wengines_match.group(1)) if n.strip()))
        if wengines_match else []
    )
    if not agents and not wengines:
        return [(title, title)]

    def _quote_for(match):
        if not match:
            return title
        line = next((row.strip() for row in body.splitlines() if match.group(0) in row), match.group(0))
        return line[:400]

    agent_quote = _quote_for(agents_match)
    wengine_quote = _quote_for(wengines_match)
    role_entries = [(f"{ver_prefix}独家频段 · {name}", agent_quote) for name in agents]
    cone_entries = [(f"{ver_prefix}音擎频段 · {name}", wengine_quote) for name in wengines]
    return interleave_role_and_weapon(role_entries, cone_entries)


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
    return anchor_version(version_num, versions)


WARP_POOL_DETAIL = re.compile(
    r"「([^」]+)」(角色|光锥)活动跃迁期间[，,]?\s*限定\s*5\s*星(?:角色|光锥)\s*「([^」]+)」"
)


def _strip_starrail_pool_target(pool_name: str, target_name: str) -> str:
    clean_pool = pool_name.replace("•", "·").replace("・", "·").strip()
    clean_target = target_name.replace("•", "·").replace("・", "·").strip()
    if clean_pool.endswith("·" + clean_target):
        clean_pool = clean_pool[: -(len(clean_target) + 1)].strip()
    return clean_pool


def _warp_candidates(title, body):
    candidates = []
    seen_titles = set()

    def _clean_names(raw_block):
        return list(dict.fromkeys(
            re.sub(r"[（(][^）)]*[）)]", "", raw).replace("•", "·").replace("・", "·").strip()
            for raw in re.findall(r"「([^」]+)」", raw_block)
            if raw.strip()
        ))

    role_pools: dict[str, str] = {}
    cone_pools: dict[str, str] = {}
    for detail in WARP_POOL_DETAIL.finditer(body):
        raw_pool, pool_kind, raw_target = detail.groups()
        target = re.sub(r"[（(][^）)]*[）)]", "", raw_target).replace("•", "·").replace("・", "·").strip()
        pool_name = _strip_starrail_pool_target(raw_pool, target)
        if not pool_name or not target:
            continue
        if pool_kind == "角色":
            role_pools.setdefault(target, pool_name)
        else:
            cone_pools.setdefault(target, pool_name)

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
        cones_match = FIVE_STAR_CONE.search(line)
        roles = _clean_names(chars_match.group(1)) if chars_match else []
        cones = _clean_names(cones_match.group(1)) if cones_match else []
        if not roles and not cones:
            continue
        suffix = "（复刻）" if ("返场" in line or "复刻" in line) else ""
        role_titles = [
            (f"「{role_pools[name]}」角色活动跃迁 · {name}{suffix}" if name in role_pools
             else f"角色活动跃迁 · {name}{suffix}")
            for name in roles
        ]
        cone_titles = [
            (f"「{cone_pools[name]}」光锥活动跃迁 · {name}{suffix}" if name in cone_pools
             else f"光锥活动跃迁 · {name}{suffix}")
            for name in cones
        ]
        pool_titles = interleave_role_and_weapon(role_titles, cone_titles)
        for item_title in pool_titles:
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


ZZR_VERSION_RELEASE = re.compile(
    r"(\d+\.\d+\s*版本(?:「[^」]+」)?)\s*(?:将于|即将于)\s*(20\d{2})年(\d{1,2})月(\d{1,2})日\s*(?:正式)?(?:上线|更新|开启)"
)
VERSION_RELEASE_EXCLUDE = re.compile(r"前瞻|直播|特别节目|预约|预下载|测试|活动|卡池|跃迁|频段|维护")


def _version_release_candidates(title, body):
    if re.search(r"延期至|时间调整为|取消本次", body):
        return []
    for line in (title + "\n" + body).splitlines():
        match = ZZR_VERSION_RELEASE.search(line)
        if not match:
            continue
        prefix = line[:match.start()]
        if VERSION_RELEASE_EXCLUDE.search(prefix) or VERSION_RELEASE_EXCLUDE.search(match.group(1)):
            continue
        ver_title = re.sub(r"\s+", "", match.group(1))
        try:
            release_day = date(int(match.group(2)), int(match.group(3)), int(match.group(4)))
        except ValueError:
            continue
        quote = line.strip()[:400]
        data = {
            "kind": "version",
            "title": ver_title,
            "title_quote": quote,
            "start": {"day": release_day, "clock": None, "quote": quote, "year_inferred": False},
            "end": None,
        }
        try:
            return ground_proposals(Proposals.model_validate({"events": [data]}), body, title)
        except ValueError:
            return []
    return []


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
    elif (release := _version_release_candidates(title, body)):
        return release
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
        events = [
            {"kind": kind, "title": event_title, "title_quote": title_quote, "start": start, "end": end}
            for event_title, title_quote in _zzz_banner_entries(title, body)
        ]
        return ground_proposals(
            Proposals.model_validate({"events": events}), body, title, anchored_events=anchored_events,
        )
    except ValueError:
        return [entry]


def run_mihoyo_review(engine, game):
    source = MIHOYO_SOURCES[game]
    return review_official_source(
        engine, source["source_key"], "mihoyo-cn-official-v1",
        "自动审核 · " + source["game"], official_candidates, match_version_number=True,
    )
