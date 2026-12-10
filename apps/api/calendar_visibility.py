import re

from apps.api.game_registry import BANNER_NAMES, GAME_REGISTRY, is_non_gameplay_activity

BANNER_TERMS = re.compile(
    r"卡池|寻访|祈愿|活动跃迁|限时频段|独家频段|音擎频段|调频|唤取|卡牌召唤|弦定观测|羁点观测|武库申领"
)
NOT_A_BANNER = re.compile(
    r"预抽卡|创作征集|(?:乐评|作品|意见|攻略|同人|视频)征集|征集(?:测试|问卷)|"
    r"(?:签到|招募|攻略|福利|统计|记录|问卷|商店|礼包|时装|家具)"
)
EXPLICIT_BANNER_TIME = re.compile(r"(?:寻访|祈愿|跃迁|调频|唤取|征集)\s*(?:开放)?时间")
FFXIV_CREATOR_ACTIVITY = GAME_REGISTRY["最终幻想14"].non_gameplay_activity
R1999_NON_GAMEPLAY_ACTIVITY = GAME_REGISTRY["重返未来：1999"].non_gameplay_activity


def is_ffxiv_creator_activity(title: str) -> bool:
    return is_non_gameplay_activity("最终幻想14", title)


def is_r1999_non_gameplay_activity(title: str) -> bool:
    return is_non_gameplay_activity("重返未来：1999", title)


def activity_type(game: str, title: str, excerpt: str = "") -> str:
    if NOT_A_BANNER.search(title):
        return "other"
    game_terms = BANNER_NAMES.get(game)
    if BANNER_TERMS.search(title) or (game_terms and game_terms.search(title)):
        return "banner"
    if EXPLICIT_BANNER_TIME.search(excerpt):
        return "banner"
    return "other"


def visible_on_calendar(
    game: str, kind: str, title: str, excerpt: str = "", *, hide_other_activities: bool = True,
) -> bool:
    if kind == "activity" and is_non_gameplay_activity(game, title):
        return False
    return not hide_other_activities or kind != "activity" or activity_type(game, title, excerpt) == "banner"
