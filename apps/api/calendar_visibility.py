import re

ITEMS = ("时装", "新装", "衣装", "服饰", "礼包", "组合包", "家具")
OFFER_ACTIONS = ("上架", "复刻", "售卖", "贩售", "开售", "购买", "限时获取", "限时领取", "限时兑换", "限时免费")
QUOTED_NAMES = re.compile(r"「[^」]+」|【[^】]+】|〖[^〗]+〗|《[^》]+》")


def visible_on_calendar(game: str, kind: str, title: str) -> bool:
    if game != "明日方舟" or kind != "activity":
        return True
    label = QUOTED_NAMES.sub("", title)
    if "SideStory" in label or "活动关卡" in label:
        return True
    is_merchandise = any(item in label for item in ITEMS)
    is_offer = any(action in label for action in OFFER_ACTIONS)
    return not ("主题家具" in label or (is_merchandise and is_offer))
