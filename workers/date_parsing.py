from datetime import date
from typing import TypeVar

from workers.processors.proposals import _inferred_date
from workers.version_evidence import version_number, version_phase

T = TypeVar("T")

SLASH_DAY_TIME = r"(\d{4})[/-](\d{1,2})[/-](\d{1,2})\s+((?:[01]\d|2[0-3]):[0-5]\d)"
FULL_DT = r"(\d{4})[-/年](\d{1,2})[-/月](\d{1,2})日?\s*(\d{1,2})[:：]([0-5]\d)"
SHORT_DT = r"(\d{1,2})[月/](\d{1,2})日?\s*(\d{1,2})[:：]([0-5]\d)"
CLOCK_ONLY = r"(\d{1,2})[:：]([0-5]\d)"
ZONE = r"(?:\s*[（(](?:UTC\s*\+\s*8|北京时间|服务器时间)[）)])?"
RANGE_SEP = r"\s*(?:~|～|-|—|至)\s*"


def pad_clock(hour: str | None, minute: str | None) -> str | None:
    if not hour or not minute:
        return None
    return f"{int(hour):02d}:{minute}"


def make_point(
    year: int | str,
    month: int | str,
    day: int | str,
    clock: str | None,
    quote: str,
    *,
    year_inferred: bool = False,
    anchored_event_id: int | None = None,
) -> dict:
    point = {
        "day": date(int(year), int(month), int(day)),
        "clock": clock,
        "quote": quote,
        "year_inferred": year_inferred,
    }
    if anchored_event_id is not None:
        point["anchored_event_id"] = anchored_event_id
    return point


def resolve_day(year_str: str | None, month_str: str, day_str: str, ref: date | None) -> tuple[date, bool] | None:
    month, day = int(month_str), int(day_str)
    if year_str:
        try:
            return date(int(year_str), month, day), False
        except ValueError:
            return None
    if ref is None:
        return None
    resolved = _inferred_date(ref, month, day)
    return (resolved, True) if resolved is not None else None


def anchor_version(
    version_hint: str | None,
    versions,
    *,
    match_substring: bool = False,
    match_version_number: bool = False,
):
    candidates = list(versions) if match_substring else [v for v in versions if not version_phase(v.title)]
    if not candidates:
        return None
    if not version_hint:
        return candidates[0] if len(candidates) == 1 else None
    if match_substring:
        matches = [event for event in candidates if version_hint in event.title]
        return matches[0] if len(matches) == 1 else None
    if match_version_number:
        matches = [event for event in candidates if version_number(event.title) == version_hint]
        if matches and len({event.starts_on for event in matches}) == 1:
            return min(matches, key=lambda event: event.id)
        return None
    matches = [event for event in candidates if f"{version_hint}版本" in event.title]
    return matches[0] if len(matches) == 1 else None


def interleave_role_and_weapon(roles: list[T], weapons: list[T]) -> list[T]:
    if roles and len(roles) == len(weapons):
        return [entry for pair in zip(roles, weapons) for entry in pair]
    return [*roles, *weapons]
