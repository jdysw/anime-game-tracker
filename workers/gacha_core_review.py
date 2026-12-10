import re
from datetime import date, timedelta

from workers.official_review import review_official_source
from workers.processors.proposals import Proposals, ground_proposals

GC_RANGE = re.compile(
    r"^(?:卡池时间|活动时间)：(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}) ~ (\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2})$",
    re.MULTILINE,
)


ROTATION_DAY = re.compile(r"^轮换征集更新日期：(\d{4}-\d{2}-\d{2})$", re.MULTILINE)


def gacha_core_candidates(title: str, body: str):
    official = any(line.startswith(("官方游戏内公告 #", "官方 TapTap 公告：")) for line in body.splitlines())
    match = GC_RANGE.search(body)
    rotation_day = ROTATION_DAY.search(body) if official and title.startswith("轮换征集更新 · ") else None
    if not match and not rotation_day:
        return []
    line = (match or rotation_day).group(0)

    def evidence(prefix):
        return next((row.removeprefix(prefix) for row in body.splitlines() if row.startswith(prefix)), line)

    end = None
    try:
        if match:
            y1, m1, d1, h1, mi1, y2, m2, d2, h2, mi2 = match.groups()
            start_day = date(int(y1), int(m1), int(d1))
            end_day = date(int(y2), int(m2), int(d2))
            if end_day < start_day or end_day - start_day > timedelta(days=120):
                return []
            clock = f"{h1}:{mi1}"
            end = {"day": end_day, "clock": f"{h2}:{mi2}",
                   "quote": evidence("公告结束原文：") if official else line, "year_inferred": official}
        else:
            start_day = date.fromisoformat(rotation_day[1])
            clock = None
    except ValueError:
        return []
    up_line = next((row.strip() for row in body.splitlines() if row.strip().startswith("UP角色：")), None)
    titles = [title]
    if " · " in title:
        pool_part, _, target_part = title.partition(" · ")
        if "&" in pool_part or "＆" in pool_part:
            pools = [p.strip() for p in re.split(r"\s*[&＆]\s*", pool_part) if p.strip()]
            targets = [t.strip() for t in re.split(r"\s*/\s*", target_part) if t.strip()]
            if len(pools) >= 2 and len(pools) == len(targets):
                titles = [f"{p} · {t}" for p, t in zip(pools, targets)]
    events = [
        {
            "kind": "activity",
            "title": item_title,
            "title_quote": up_line or title,
            "start": {"day": start_day, "clock": clock,
                      "quote": evidence("公告开始原文：") if official else line, "year_inferred": official},
            "end": end,
        }
        for item_title in titles
    ]
    try:
        return ground_proposals(Proposals.model_validate({"events": events}), body, title)
    except ValueError:
        return []


def run_gacha_core_review(engine):
    return review_official_source(
        engine,
        "gacha-core-cn",
        "gacha-core-v1",
        "自动审核 · gacha-calendar-core",
        gacha_core_candidates,
    )
