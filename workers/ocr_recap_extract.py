import re
from dataclasses import dataclass
from datetime import date, timedelta

from workers.date_parsing import anchor_version, interleave_role_and_weapon, pad_clock, resolve_day
from workers.processors.proposals import Proposals, ground_proposals

RECAP_HINT_RE = re.compile(r"前瞻|回顾|情报|汇总|一览|长图|版本")
RULE_LINE_RE = re.compile(r"共享|保底|计数|礼遇|保留|不同棋盘|所有「|[。；]")
NOISE_LINE_RE = re.compile(r"^(?:NTE|[A-Za-z0-9?？+._\-\s]{1,20})$")

NTE_CARD_MARKER_RE = re.compile(r"^[+、\s]*限定棋盘[+、\s]*$")
NTE_SECTION_STOP_RE = re.compile(r"^(?:弧盘研募|全新角色|全新版本活动|版本福利|新区域|新角色预告)")
DEFAULT_SECTION_STOP = (
    r"全新角色|全新版本活动|版本活动|版本福利|新区域|新角色预告|联动情报|系统优化|其他情报|兑换码"
)

SINGLE_WINDOW_RE = re.compile(
    r"(?:(20\d{2})\s*[年./-])?\s*(\d{1,2})\s*[月./]\s*(\d{1,2})\s*日?"
    r"(?:\s*(\d{1,2})\s*[:：]\s*([0-5]\d))?"
    r"(?:\s*(?:(?:版本|级本)?(?:更新|维护)+(?:完成)?后))?"
    r"\s*[-~～—至]\s*"
    r"(?:(20\d{2})\s*[年./-])?\s*(\d{1,2})\s*[月./]\s*(\d{1,2})\s*日?"
    r"(?:\s*(\d{1,2})\s*[:：]\s*([0-5]\d))?"
)
SPLIT_START_RE = re.compile(
    r"(?:(20\d{2})\s*[年./-])?\s*(\d{1,2})\s*[月./]\s*(\d{1,2})\s*日?"
    r"(?:\s*(\d{1,2})\s*[:：]\s*([0-5]\d))?"
    r"\s*(?:(?:版本|级本)?(?:更新|维护)+(?:完成)?后)\s*[-~～—至]\s*\d{0,2}$"
)
SPLIT_END_RE = re.compile(
    r"^(?:(20\d{2})\s*[年./-])?\s*(\d{1,2})\s*[月./]\s*(\d{1,2})\s*日?"
    r"(?:\s*(\d{1,2})\s*[:：]\s*([0-5]\d))?"
)


@dataclass(frozen=True)
class OcrRecapProfile:
    section_header: str
    card_marker_re: re.Pattern[str]
    section_stop_re: re.Pattern[str]
    title_template: str
    kind: str = "activity"
    inherit_next_window: bool = False
    max_window_scan: int = 5


def _profile(
    header: str,
    title_template: str,
    *,
    stop_extra: str = "",
    marker_re: re.Pattern[str] | None = None,
    stop_re: re.Pattern[str] | None = None,
    kind: str = "activity",
    inherit_next_window: bool = False,
) -> OcrRecapProfile:
    stop_pattern = f"{stop_extra}|{DEFAULT_SECTION_STOP}" if stop_extra else DEFAULT_SECTION_STOP
    return OcrRecapProfile(
        section_header=header,
        card_marker_re=marker_re or re.compile(rf"^[+、\s·•【「]*(?:{re.escape(header)})[+、\s·•】」]*$"),
        section_stop_re=stop_re or re.compile(rf"^(?:{stop_pattern})"),
        title_template=title_template,
        kind=kind,
        inherit_next_window=inherit_next_window,
    )


OCR_RECAP_PROFILES: dict[str, tuple[OcrRecapProfile, ...]] = {
    "nte": (
        _profile(
            "限定棋盘",
            "「{pool}」限定棋盘 · {target}",
            marker_re=NTE_CARD_MARKER_RE,
            stop_re=NTE_SECTION_STOP_RE,
            inherit_next_window=True,
        ),
        _profile("弧盘研募", "「{pool}」弧盘研募 · {target}", stop_extra="限定棋盘"),
    ),
    "genshin": (
        _profile("角色活动祈愿", "「{pool}」祈愿 · {target}", stop_extra="神铸赋形|集录祈愿"),
        _profile("神铸赋形", "「{pool}」祈愿 · {target}", stop_extra="角色活动祈愿|集录祈愿"),
        _profile("集录祈愿", "「{pool}」集录祈愿 · {target}", stop_extra="角色活动祈愿|神铸赋形"),
    ),
    "starrail": (
        _profile("角色活动跃迁", "「{pool}」角色活动跃迁 · {target}", stop_extra="光锥活动跃迁"),
        _profile("光锥活动跃迁", "「{pool}」光锥活动跃迁 · {target}", stop_extra="角色活动跃迁"),
    ),
    "zzz": (
        _profile("独家频段", "「{pool}」独家频段 · {target}", stop_extra="音擎频段"),
        _profile("音擎频段", "「{pool}」音擎频段 · {target}", stop_extra="独家频段"),
    ),
    "wuwa": (
        _profile("角色活动唤取", "「{pool}」角色活动唤取 · {target}", stop_extra="武器活动唤取"),
        _profile("武器活动唤取", "「{pool}」武器活动唤取 · {target}", stop_extra="角色活动唤取"),
    ),
    "re1999": (
        _profile("活动征集", "「{pool}」活动征集 · {target}", stop_extra="限时征集|轮换征集"),
        _profile("限时征集", "「{pool}」限时征集 · {target}", stop_extra="活动征集|轮换征集"),
    ),
    "arknights": (
        _profile("限时寻访", "「{pool}」限时寻访 · {target}", stop_extra="限定寻访"),
        _profile("限定寻访", "「{pool}」限定寻访 · {target}", stop_extra="限时寻访"),
    ),
    "endfield": (
        _profile("特许寻访", "「{pool}」特许寻访 · {target}", stop_extra="武库申领|重构寻访|重构申领"),
        _profile("武库申领", "「{pool}」武库申领 · {target}", stop_extra="特许寻访|重构寻访|重构申领"),
        _profile("重构寻访", "「{pool}」重构寻访 · {target}", stop_extra="特许寻访|武库申领|重构申领"),
        _profile("重构申领", "「{pool}」重构申领 · {target}", stop_extra="特许寻访|武库申领|重构寻访"),
    ),
    "promilia": (
        _profile("弦定观测", "「{pool}」弦定观测 · {target}", stop_extra="羁点观测"),
        _profile("羁点观测", "「{pool}」羁点观测 · {target}", stop_extra="弦定观测"),
    ),
    "silverpalace": (
        _profile("限时剧目", "「{pool}」限时剧目 · {target}", stop_extra="限时独白"),
        _profile("限时独白", "「{pool}」限时独白 · {target}", stop_extra="限时剧目"),
    ),
}


def _strip_outer_brackets(text: str) -> str:
    value = text.strip()
    while len(value) >= 2 and (value[0], value[-1]) in (("「", "」"), ("『", "』"), ("【", "】")):
        value = value[1:-1].strip()
    return value


def _build_window(groups, ref: date | None, quote: str) -> dict | None:
    s_year, s_month, s_day, s_hour, s_min, e_year, e_month, e_day, e_hour, e_min = groups
    start_resolved = resolve_day(s_year, s_month, s_day, ref)
    if not start_resolved:
        return None
    start_day, start_inferred = start_resolved
    end_resolved = resolve_day(e_year, e_month, e_day, start_day)
    if not end_resolved:
        return None
    end_day, end_inferred = end_resolved
    if not (start_day <= end_day <= start_day + timedelta(days=90)):
        return None
    return {
        "start": {
            "day": start_day,
            "clock": pad_clock(s_hour, s_min),
            "quote": quote,
            "year_inferred": start_inferred,
        },
        "end": {
            "day": end_day,
            "clock": pad_clock(e_hour, e_min),
            "quote": quote,
            "year_inferred": end_inferred,
        },
    }


def _extract_window(lines: list[str], idx: int, ref: date | None) -> dict | None:
    line = lines[idx]
    if m := SINGLE_WINDOW_RE.search(line):
        return _build_window(m.groups(), ref, m.group(0))
    if idx + 1 < len(lines):
        if m1 := SPLIT_START_RE.search(line):
            next_line = lines[idx + 1]
            if m2 := SPLIT_END_RE.match(next_line):
                quote = f"{line}\n{next_line}"
                return _build_window(m1.groups() + m2.groups(), ref, quote)
    return None


def _is_name_line(line: str, card_marker_re: re.Pattern[str]) -> bool:
    if not (2 <= len(line) <= 32):
        return False
    if RULE_LINE_RE.search(line) or NOISE_LINE_RE.match(line) or card_marker_re.match(line):
        return False
    if SINGLE_WINDOW_RE.search(line) or SPLIT_START_RE.search(line) or SPLIT_END_RE.match(line):
        return False
    return True


def _slice_section(
    indexed_lines: list[tuple[int, str]],
    profile: OcrRecapProfile,
    start_pos: int,
) -> list[tuple[int, str]]:
    section: list[tuple[int, str]] = []
    for raw_idx, line in indexed_lines[start_pos:]:
        if profile.section_stop_re.match(line):
            break
        if RULE_LINE_RE.search(line):
            continue
        section.append((raw_idx, line))
    return section


def extract_profile_banners(
    profile: OcrRecapProfile,
    title: str,
    ocr_text: str,
    observed_day: date | None,
) -> list[dict]:
    raw_lines = ocr_text.splitlines()
    indexed_lines = [(idx, line.strip()) for idx, line in enumerate(raw_lines) if line.strip()]
    if not indexed_lines:
        return []

    section_start = next((pos for pos, (_, line) in enumerate(indexed_lines) if line == profile.section_header), None)
    if section_start is None:
        section_start = next(
            (pos for pos, (_, line) in enumerate(indexed_lines) if profile.card_marker_re.match(line)),
            None,
        )
        if section_start is None:
            return []
        section = _slice_section(indexed_lines, profile, max(0, section_start - 1))
    else:
        section = _slice_section(indexed_lines, profile, section_start + 1)
        if not any(profile.card_marker_re.match(line) for _, line in section):
            section = _slice_section(indexed_lines, profile, section_start)

    markers = [pos for pos, (_, line) in enumerate(section) if profile.card_marker_re.match(line)]
    if not markers:
        return []

    sec_lines = [line for _, line in section]
    cards: list[dict] = []
    for card_pos, marker_pos in enumerate(markers):
        prev_marker = markers[card_pos - 1] if card_pos > 0 else -1
        next_marker = markers[card_pos + 1] if card_pos + 1 < len(markers) else len(section)

        pool_pos = next(
            (p for p in range(marker_pos - 1, prev_marker, -1) if _is_name_line(section[p][1], profile.card_marker_re)),
            None,
        )
        if pool_pos is not None:
            char_pos = next(
                (p for p in range(marker_pos + 1, next_marker) if _is_name_line(section[p][1], profile.card_marker_re)),
                None,
            )
            if char_pos is None:
                continue
            pool_name = _strip_outer_brackets(section[pool_pos][1])
            char_name = _strip_outer_brackets(section[char_pos][1])
            raw_start, raw_end = section[pool_pos][0], section[char_pos][0]
            scan_start = char_pos + 1
        else:
            after_names: list[int] = []
            for p in range(marker_pos + 1, next_marker):
                if SINGLE_WINDOW_RE.search(sec_lines[p]) or SPLIT_START_RE.search(sec_lines[p]):
                    break
                if _is_name_line(section[p][1], profile.card_marker_re):
                    after_names.append(p)
                    if len(after_names) == 2:
                        break
            if len(after_names) >= 2:
                pool_name = _strip_outer_brackets(section[after_names[0]][1])
                char_name = _strip_outer_brackets(section[after_names[1]][1])
                raw_start, raw_end = section[after_names[0]][0], section[after_names[1]][0]
                scan_start = after_names[1] + 1
            elif len(after_names) == 1:
                pool_name = _strip_outer_brackets(profile.section_header)
                char_name = _strip_outer_brackets(section[after_names[0]][1])
                raw_start, raw_end = section[marker_pos][0], section[after_names[0]][0]
                scan_start = after_names[0] + 1
            else:
                continue

        verbatim_quote = "\n".join(raw_lines[raw_start : raw_end + 1])
        title_quote = verbatim_quote if len(verbatim_quote) <= 400 and verbatim_quote in ocr_text else raw_lines[raw_end].strip()

        window = None
        scan_limit = min(next_marker, scan_start + profile.max_window_scan)
        for scan_pos in range(scan_start, scan_limit):
            if window := _extract_window(sec_lines, scan_pos, observed_day):
                break

        cards.append({
            "kind": profile.kind,
            "title": profile.title_template.format(pool=pool_name, target=char_name),
            "title_quote": title_quote,
            "window": window,
        })

    if profile.inherit_next_window:
        for idx in range(len(cards) - 2, -1, -1):
            if cards[idx]["window"] is None and cards[idx + 1]["window"] is not None:
                cards[idx]["window"] = cards[idx + 1]["window"]

    if not any(card["window"] for card in cards):
        return []

    raw_events = [
        {
            "kind": card["kind"],
            "title": card["title"],
            "title_quote": card["title_quote"],
            "start": card["window"]["start"] if card["window"] else None,
            "end": card["window"]["end"] if card["window"] else None,
        }
        for card in cards
    ]
    if not raw_events:
        return []
    return ground_proposals(
        Proposals.model_validate({"events": raw_events}),
        body="",
        title=title,
        ocr_text=ocr_text,
        reference_day=observed_day,
    )


def _extract_nte_recap_banners(title: str, ocr_text: str, observed_day: date | None) -> list[dict]:
    return extract_profile_banners(OCR_RECAP_PROFILES["nte"][0], title, ocr_text, observed_day)


def nte_recap_activity_candidates(title, body, *, observed_day=None):
    if not RECAP_HINT_RE.search(title):
        return []
    section = re.search(r"(?ms)^全新版本活动\s*$\n(.*?)(?=^全新异象巡礼|^版本福利|^新区域|\Z)", body)
    if not section:
        return []
    lines = [line.strip() for line in section[1].splitlines() if line.strip()]
    candidates = []
    for index, quote in enumerate(lines):
        match = SINGLE_WINDOW_RE.match(quote)
        if not match or not match[1] or not match[6] or not match[9]:
            continue
        if not match[4] and "更新后" not in quote:
            continue
        names = [name for name in lines[max(0, index - 2):index]
                 if re.fullmatch(r"[\u3400-\u9fff·]{2,18}", name)
                 and not name.startswith(("奖励", "活动", "轨外之境"))]
        if len(names) != 1 or not (window := _build_window(match.groups(), observed_day, quote)):
            continue
        candidate = {"kind": "activity", "title": f"「{names[0]}」", "title_quote": names[0], **window}
        try:
            candidates.extend(ground_proposals(
                Proposals.model_validate({"events": [candidate]}), "", title, ocr_text=body,
            ))
        except ValueError:
            continue
    return candidates


def nte_recap_weapon_cards(title, body):
    if not RECAP_HINT_RE.search(title):
        return []
    section = re.search(r"(?ms)^弧盘研募计划\s*$\n(.*?)(?=^全新角色|^全新版本活动|^全新载具|\Z)", body)
    if not section:
        return []
    cards = []
    for match in re.finditer(r"(?ms)^TIME\s*([^\n]+)\n(.*?)(?=^TIME|\Z)", section[1]):
        lines = [line.strip() for line in match[2].splitlines() if line.strip()]
        for index, name in enumerate(lines):
            if not re.fullmatch(r"[\u3400-\u9fff]{1,14}特刊", name):
                continue
            target = lines[index + 1] if index + 1 < len(lines) else ""
            if not (re.fullmatch(r"[\u3400-\u9fff·]{2,18}", target)
                    or re.fullmatch(r"(?=.*[=+#-])[A-Z0-9][A-Z0-9=+#-]{2,19}", target)):
                target = ""
            cards.append((name, target, match[1].strip()))
            break
    return cards


def nte_recap_weapon_candidates(title, body, *, observed_day=None):
    # Exact OCR variants checked against the official recap artwork.
    verified_names = {
        "花礼特刊": ("花匣剧场", {"花匣剧场", "花理剧场", "花座剧场"}),
        "摄心特刊": ("噬心诡刃", {"噬心诡刃", "噬心谁刃", "唯心谁刃"}),
    }
    result = []
    for name, target, quote in nte_recap_weapon_cards(title, body):
        match = SINGLE_WINDOW_RE.fullmatch(quote)
        if not target or not match or not match[9]:
            continue
        if not (window := _build_window(match.groups(), observed_day, quote)):
            continue
        canonical, accepted = verified_names.get(name, (target, {target}))
        if target not in accepted:
            continue
        candidate = {"kind": "activity", "title": f"「{name}」弧盘研募 · {canonical}",
                     "title_quote": name + "\n" + target, **window}
        try:
            result.extend(ground_proposals(
                Proposals.model_validate({"events": [candidate]}), "", title, ocr_text=body,
            ))
        except ValueError:
            continue
    return result


STARRAIL_RECAP_PAIR_RE = re.compile(
    r"^[「『【]?\s*([^&＆「」『』【】\n]{2,20}?)\s*[」』】]?\s*[&＆]\s*(流光定影|溯回忆象)\s*$"
)
STARRAIL_RECAP_STOP_RE = re.compile(
    r"^(?:4星角色|4星光锥|登录即领|版本活动|联动|全新场景|更多《崩坏|HONKAI[:：]?STARRAIL)"
)


def _starrail_recap_phase(line: str) -> str | None:
    text = line.strip()
    if re.search(r"持续整个\s*\d+\.\d+\s*版本|版本同期", text):
        return ""
    if re.search(r"第一期|上半", text):
        return "上半"
    if re.search(r"第二期|下半", text):
        return "下半"
    return None


def extract_starrail_recap_previews(title: str, ocr_text: str) -> list[dict]:
    if not ocr_text or not RECAP_HINT_RE.search(title):
        return []
    lines = [line.strip() for line in ocr_text.splitlines() if line.strip()]
    start = next((idx + 1 for idx, line in enumerate(lines) if "跃迁情报" in line), None)
    if start is None:
        return []

    section: list[str] = []
    for line in lines[start:]:
        if STARRAIL_RECAP_STOP_RE.match(line):
            break
        section.append(line)

    pools: list[dict] = []
    idx = 0
    while idx < len(section):
        pair = STARRAIL_RECAP_PAIR_RE.match(section[idx])
        if not pair:
            idx += 1
            continue
        role_pool = _strip_outer_brackets(pair.group(1))
        cone_pool = pair.group(2).strip()
        cursor = idx + 1
        if cursor >= len(section):
            break
        phase = _starrail_recap_phase(section[cursor])
        if phase is None:
            idx += 1
            continue
        cursor += 1
        targets: list[str] = []
        while cursor < len(section) and len(targets) < 2:
            candidate = section[cursor]
            if STARRAIL_RECAP_PAIR_RE.match(candidate) or _starrail_recap_phase(candidate) is not None:
                break
            if not NOISE_LINE_RE.match(candidate) and not RULE_LINE_RE.search(candidate):
                targets.append(_strip_outer_brackets(candidate))
            cursor += 1
        if len(targets) == 2:
            role_target, cone_target = targets
            pools.append({
                "phase": phase, "pool": "role",
                "title": f"「{role_pool}」角色活动跃迁 · {role_target}",
                "target": role_target,
            })
            pools.append({
                "phase": phase, "pool": "weapon",
                "title": f"「{cone_pool}」光锥活动跃迁 · {cone_target}",
                "target": cone_target,
            })
            idx = cursor
        else:
            idx += 1
    return pools


WUWA_COLLAB_REL_WINDOW = re.compile(
    r"(?:(\d+\.\d+)\s*)?版本更新后\s*[-~～—至]\s*(20\d{2})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})\s*日?"
    r"(?:\s*(\d{1,2})\s*[:：]\s*([0-5]\d))?"
)
WUWA_COLLAB_ROLE_POOL = re.compile(r"「([^」\n]{2,16})」\s*角色联动唤取")
WUWA_COLLAB_ROLE_TARGET = re.compile(r"5\s*星(?:UP)?角色\s*「([^」\n]{1,16})」")
WUWA_COLLAB_WEAPON_POOL = re.compile(r"「([^」\n]{2,16})」\s*武器联动唤取")
WUWA_COLLAB_WEAPON_TARGET = re.compile(r"5\s*星(?:UP)?武器\s*「([^」\n]{1,16})」")


def extract_wuwa_collab_banners(
    title: str,
    ocr_text: str,
    versions=(),
    observed_day: date | None = None,
) -> list[dict]:
    if not ocr_text or ("联动唤取" not in title and "联动唤取" not in ocr_text):
        return []
    win_match = WUWA_COLLAB_REL_WINDOW.search(ocr_text)
    if not win_match:
        return []
    ver_num, ey, em, ed, eh, emin = win_match.groups()
    version = anchor_version(ver_num, versions)
    if version is None:
        return []
    try:
        end_day = date(int(ey), int(em), int(ed))
    except ValueError:
        return []
    if not (version.starts_on <= end_day <= version.starts_on + timedelta(days=120)):
        return []
    quote = win_match.group(0)
    start = {
        "day": version.starts_on,
        "clock": None,
        "quote": quote,
        "year_inferred": False,
        "anchored_event_id": version.id,
    }
    end = {
        "day": end_day,
        "clock": pad_clock(eh, emin),
        "quote": quote,
        "year_inferred": False,
    }

    role_pools = list(dict.fromkeys(m.group(1).strip() for m in WUWA_COLLAB_ROLE_POOL.finditer(ocr_text)))
    role_targets = list(dict.fromkeys(m.group(1).strip() for m in WUWA_COLLAB_ROLE_TARGET.finditer(ocr_text)))
    weapon_pools = list(dict.fromkeys(m.group(1).strip() for m in WUWA_COLLAB_WEAPON_POOL.finditer(ocr_text)))
    if not weapon_pools:
        weapon_pools = list(dict.fromkeys(m.group(1).strip() for m in WUWA_COLLAB_WEAPON_TARGET.finditer(ocr_text)))

    suffix = "（复刻）" if ("返场" in title or "复刻" in title or "联动返场" in ocr_text) else ""
    role_events = []
    for idx, target in enumerate(role_targets):
        pool = role_pools[idx] if idx < len(role_pools) else ""
        ev_title = f"「{pool}」角色联动唤取 · {target}{suffix}" if pool else f"角色联动唤取 · {target}{suffix}"
        role_events.append({"kind": "activity", "title": ev_title, "title_quote": target, "start": start, "end": end})
    weapon_events = [
        {"kind": "activity", "title": f"武器联动唤取 · {weapon}{suffix}", "title_quote": weapon, "start": start, "end": end}
        for weapon in weapon_pools
    ]
    events = interleave_role_and_weapon(role_events, weapon_events)
    if not events:
        return []
    try:
        return ground_proposals(
            Proposals.model_validate({"events": events}),
            "",
            title,
            ocr_text=ocr_text,
            anchored_events={version.id: version.starts_on},
        )
    except ValueError:
        return []


def ocr_recap_candidates(
    game_key: str,
    title: str,
    ocr_text: str,
    versions=(),
    *,
    observed_day: date | None = None,
) -> list[dict]:
    if not ocr_text:
        return []
    if game_key == "wuwa":
        collab = extract_wuwa_collab_banners(title, ocr_text, versions, observed_day)
        if collab:
            return collab
    if not RECAP_HINT_RE.search(title):
        return []
    results: list[dict] = []
    seen_titles: set[str] = set()
    for profile in OCR_RECAP_PROFILES.get(game_key, ()):
        if profile.section_header in ocr_text:
            for item in extract_profile_banners(profile, title, ocr_text, observed_day):
                if item["title"] not in seen_titles:
                    seen_titles.add(item["title"])
                    results.append(item)
    return results
