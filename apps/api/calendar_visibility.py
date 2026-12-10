import re

BANNER_TERMS = re.compile(
    r"卡池|寻访|祈愿|活动跃迁|限时频段|独家频段|音擎频段|调频|唤取|卡牌召唤|弦定观测|羁点观测|武库申领"
)
BANNER_NAMES = {
    "明日方舟：终末地": re.compile(r"(?:重构|武库)?申领"),
    "重返未来：1999": re.compile(r"角色征集|活动征集|轮换征集|限时征集|常驻征集"),
    "异环": re.compile(r"限定棋盘|弧盘研募|角色研募"),
    "白银之城": re.compile(r"限时剧目|限时独白"),
}
NOT_A_BANNER = re.compile(
    r"预抽卡|创作征集|(?:乐评|作品|意见|攻略|同人|视频)征集|征集(?:测试|问卷)|"
    r"(?:签到|招募|攻略|福利|统计|记录|问卷|商店|礼包|时装|家具)"
)
EXPLICIT_BANNER_TIME = re.compile(r"(?:寻访|祈愿|跃迁|调频|唤取|征集)\s*(?:开放)?时间")
FFXIV_CREATOR_ACTIVITY = re.compile(r"创作者(?:激励|活动|招募|扶持)|(?:光之战士|光战)激励计划")
R1999_NON_GAMEPLAY_ACTIVITY = re.compile(
    r"衣着风尚|活动奖励衣着|吼吼点唱机|星光礼赠|网页活动|原声专辑|主题音乐活动|"
    r"狂想与解构|焦点闪回|蜡泪所栖|注定之城|书页与小憩"
)


def is_ffxiv_creator_activity(title: str) -> bool:
    return bool(FFXIV_CREATOR_ACTIVITY.search(title))


def is_r1999_non_gameplay_activity(title: str) -> bool:
    return bool(R1999_NON_GAMEPLAY_ACTIVITY.search(title))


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
    if game == "最终幻想14" and kind == "activity" and is_ffxiv_creator_activity(title):
        return False
    if game == "重返未来：1999" and kind == "activity" and is_r1999_non_gameplay_activity(title):
        return False
    return not hide_other_activities or kind != "activity" or activity_type(game, title, excerpt) == "banner"
