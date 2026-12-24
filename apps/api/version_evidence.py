import re

NUMBER = re.compile(r"(?<![\d.])(\d+\.\d+)\s*(?=版本|全新主线版本|[「【])")
PHASE = re.compile(r"(?:版本|阶段)(?:\s*[「【][^」】]+[」】])?(?:的|[ ·：:])*\s*([上下])半(?:期|场)?")
ACTIVITY_WORDS = ("卡池", "祈愿", "跃迁", "寻访", "频段", "唤取", "签到", "活动")


def version_number(text: str) -> str | None:
    match = NUMBER.search(text)
    return match[1] if match else None


def version_phase(title: str) -> str | None:
    match = PHASE.search(title)
    return match[1] + "半" if match and not any(word in title for word in ACTIVITY_WORDS) else None
