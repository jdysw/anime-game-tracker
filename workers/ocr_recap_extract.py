import re
from dataclasses import dataclass
from datetime import date, timedelta

from workers.date_parsing import pad_clock, resolve_day
from workers.processors.proposals import Proposals, ground_proposals

RECAP_HINT_RE = re.compile(r"前瞻|回顾|情报|汇总|一览|长图|版本")
RULE_LINE_RE = re.compile(r"共享|保底|计数|礼遇|保留|不同棋盘|所有「|[。；]")
NOISE_LINE_RE = re.compile(r"^(?:NTE|[A-Za-z0-9?？+._\-\s]{1,20})$")

NTE_CARD_MARKER_RE = re.compile(r"^[+、\s]*限定棋盘[+、\s]*$")
NTE_SECTION_STOP_RE = re.compile(r"^(?:弧盘研募|全新角色|全新版本活动|版本福利|新区域|新角色预告)")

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
    inherit_next_window: bool = True
    max_window_scan: int = 5


OCR_RECAP_PROFILES: dict[str, tuple[OcrRecapProfile, ...]] = {
    "nte": (
        OcrRecapProfile(
            section_header="限定棋盘",
            card_marker_re=NTE_CARD_MARKER_RE,
            section_stop_re=NTE_SECTION_STOP_RE,
            title_template="「{pool}」限定棋盘 · {target}",
        ),
    ),
}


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
    if not (2 <= len(line) <= 18):
        return False
    if RULE_LINE_RE.search(line) or NOISE_LINE_RE.match(line) or card_marker_re.match(line):
        return False
    if SINGLE_WINDOW_RE.search(line) or SPLIT_START_RE.search(line) or SPLIT_END_RE.match(line):
        return False
    return True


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
        return []

    section: list[tuple[int, str]] = []
    for raw_idx, line in indexed_lines[section_start + 1 :]:
        if profile.section_stop_re.match(line):
            break
        if RULE_LINE_RE.search(line):
            continue
        section.append((raw_idx, line))

    markers = [pos for pos, (_, line) in enumerate(section) if profile.card_marker_re.match(line)]
    if not markers:
        return []

    cards: list[dict] = []
    for card_pos, marker_pos in enumerate(markers):
        prev_marker = markers[card_pos - 1] if card_pos > 0 else -1
        next_marker = markers[card_pos + 1] if card_pos + 1 < len(markers) else len(section)

        pool_pos = next(
            (p for p in range(marker_pos - 1, prev_marker, -1) if _is_name_line(section[p][1], profile.card_marker_re)),
            None,
        )
        char_pos = next(
            (p for p in range(marker_pos + 1, next_marker) if _is_name_line(section[p][1], profile.card_marker_re)),
            None,
        )
        if pool_pos is None or char_pos is None:
            continue

        pool_name = section[pool_pos][1]
        char_name = section[char_pos][1]
        raw_start, raw_end = section[pool_pos][0], section[char_pos][0]
        verbatim_quote = "\n".join(raw_lines[raw_start : raw_end + 1])
        title_quote = verbatim_quote if len(verbatim_quote) <= 400 and verbatim_quote in ocr_text else char_name

        sec_lines = [line for _, line in section]
        window = None
        scan_limit = min(next_marker, char_pos + profile.max_window_scan)
        for scan_pos in range(char_pos + 1, scan_limit):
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


def ocr_recap_candidates(
    game_key: str,
    title: str,
    ocr_text: str,
    versions=(),
    *,
    observed_day: date | None = None,
) -> list[dict]:
    if not ocr_text or not RECAP_HINT_RE.search(title):
        return []
    results: list[dict] = []
    for profile in OCR_RECAP_PROFILES.get(game_key, ()):
        if profile.section_header in ocr_text:
            results.extend(extract_profile_banners(profile, title, ocr_text, observed_day))
    return results
