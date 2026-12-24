import re
from dataclasses import dataclass
from typing import Literal

PoolType = Literal["role", "weapon", "chronicled"]

GENERIC_WEAPON_BANNER_RE = re.compile(
    r"神铸赋形|武库申领|重构申领|羁点观测|限时独白|"
    r"武器(?:活动)?(?:祈愿|唤取|跃迁|频段|申领)|"
    r"光锥(?:活动)?跃迁|音擎频段|流光定影|弧盘研募|武器池"
)
GENERIC_CHRONICLED_BANNER_RE = re.compile(r"集录祈愿")


@dataclass(frozen=True)
class GameSpec:
    name: str
    slug: str
    short: str
    official_sources: frozenset[str]
    aliases: tuple[str, ...] = ()
    banner_terms: re.Pattern[str] | None = None
    weapon_terms: re.Pattern[str] | None = None
    chronicled_terms: re.Pattern[str] | None = None
    non_gameplay_activity: re.Pattern[str] | None = None
    version_cycle_days: int | None = None
    version_horizon_days: int = 65
    bilibili: tuple[int, int] | None = None  # Official account UID and collection slot.
    story_version_prefixes: tuple[str, ...] = ()
    inherit_minor_version_name_from: str | None = None
    strip_version_qualifier: bool = False
    open_activity_source_key: str | None = None


GAME_SPECS: tuple[GameSpec, ...] = (
    GameSpec(
        name="原神",
        slug="genshin",
        bilibili=(401742377, 3),
        short="原神",
        official_sources=frozenset({"genshin-cn", "genshin-cn-bili"}),
        weapon_terms=re.compile(r"神铸赋形|武器(?:活动)?祈愿"),
        chronicled_terms=re.compile(r"集录祈愿"),
        version_cycle_days=42,
    ),
    GameSpec(
        name="崩坏：星穹铁道",
        slug="starrail",
        bilibili=(1340190821, 4),
        short="星铁",
        official_sources=frozenset({"starrail-cn", "starrail-cn-bili", "starrail-cn-special"}),
        aliases=("崩坏：星穹铁道", "崩坏:星穹铁道", "星穹铁道"),
        banner_terms=re.compile(r"流光定影"),
        weapon_terms=re.compile(r"光锥(?:活动)?跃迁|流光定影|武器(?:活动)?跃迁"),
        version_cycle_days=42,
    ),
    GameSpec(
        name="绝区零",
        slug="zzz",
        bilibili=(1636034895, 5),
        short="绝区零",
        official_sources=frozenset({"zzz-cn", "zzz-cn-bili"}),
        weapon_terms=re.compile(r"音擎频段|武器(?:活动)?频段"),
        version_cycle_days=42,
    ),
    GameSpec(
        name="明日方舟",
        slug="arknights",
        bilibili=(161775300, 8),
        short="方舟",
        official_sources=frozenset({"arknights-cn", "arknights-cn-bili"}),
        story_version_prefixes=("主线", "SideStory", "故事集"),
    ),
    GameSpec(
        name="明日方舟：终末地",
        slug="endfield",
        bilibili=(1265652806, 9),
        short="终末地",
        official_sources=frozenset({"endfield-cn", "endfield-cn-bili"}),
        aliases=("明日方舟：终末地", "明日方舟:终末地", "终末地"),
        banner_terms=re.compile(r"(?:重构|武库)?申领"),
        weapon_terms=re.compile(r"武库申领|重构申领|武器(?:活动)?申领"),
        open_activity_source_key="endfield-cn",
    ),
    GameSpec(
        name="鸣潮",
        slug="wuwa",
        bilibili=(1955897084, 6),
        short="鸣潮",
        official_sources=frozenset({"wuwa-cn", "wuwa-cn-bili"}),
        weapon_terms=re.compile(r"武器(?:活动|联动)?唤取"),
        version_cycle_days=42,
    ),
    GameSpec(
        name="重返未来：1999",
        slug="re1999",
        bilibili=(1197454103, 0),
        short="1999",
        official_sources=frozenset({"re1999-cn", "re1999-cn-weibo", "re1999-cn-bili", "gacha-core-cn"}),
        aliases=("重返未来：1999", "重返未来:1999", "重返未来1999"),
        banner_terms=re.compile(r"角色征集|活动征集|轮换征集|限时征集|常驻征集"),
        non_gameplay_activity=re.compile(
            r"衣着风尚|活动奖励衣着|吼吼点唱机|星光礼赠|网页活动|原声专辑|主题音乐活动|"
            r"狂想与解构|焦点闪回|蜡泪所栖|注定之城|书页与小憩"
        ),
        version_cycle_days=42,
    ),
    GameSpec(
        name="异环",
        slug="nte",
        bilibili=(3546636978489848, 1),
        short="异环",
        official_sources=frozenset({"nte-cn", "nte-cn-bili"}),
        banner_terms=re.compile(r"限定棋盘|弧盘研募|角色研募"),
        weapon_terms=re.compile(r"弧盘研募"),
    ),
    GameSpec(
        name="白银之城",
        slug="silverpalace",
        bilibili=(3546879304403742, 2),
        short="白银之城",
        official_sources=frozenset({"silverpalace-cn-launch", "silverpalace-cn-bili"}),
        banner_terms=re.compile(r"限时剧目|限时独白"),
        weapon_terms=re.compile(r"限时独白"),
        version_cycle_days=42,
    ),
    GameSpec(
        name="蓝色星原：旅谣",
        slug="promilia",
        bilibili=(3546569016085336, 7),
        short="星原",
        official_sources=frozenset({"promilia-cn", "promilia-cn-bili"}),
        aliases=("蓝色星原：旅谣", "蓝色星原:旅谣", "蓝色星原"),
        weapon_terms=re.compile(r"羁点观测"),
    ),
    GameSpec(
        name="最终幻想14",
        slug="ffxiv",
        short="FF14",
        official_sources=frozenset({"ffxiv-cn"}),
        aliases=("最终幻想14", "FF14"),
        non_gameplay_activity=re.compile(r"创作者(?:激励|活动|招募|扶持)|(?:光之战士|光战)激励计划"),
        inherit_minor_version_name_from="ffxiv-cn",
        strip_version_qualifier=True,
    ),
)

GAME_REGISTRY: dict[str, GameSpec] = {spec.name: spec for spec in GAME_SPECS}
BILIBILI_GAMES = {
    spec.slug: spec for spec in sorted(
        (spec for spec in GAME_SPECS if spec.bilibili is not None), key=lambda spec: spec.bilibili[1],
    )
}
OFFICIAL_SOURCES: dict[str, set[str]] = {
    spec.name: set(spec.official_sources) for spec in GAME_SPECS
}
GAME_ALIAS_MAP: dict[str, tuple[str, ...]] = {
    spec.name: spec.aliases for spec in GAME_SPECS if spec.aliases
}
BANNER_NAMES: dict[str, re.Pattern[str]] = {
    spec.name: spec.banner_terms for spec in GAME_SPECS if spec.banner_terms is not None
}


def is_non_gameplay_activity(game: str, title: str) -> bool:
    spec = GAME_REGISTRY.get(game)
    if spec is None or spec.non_gameplay_activity is None:
        return False
    return bool(spec.non_gameplay_activity.search(title))


def is_story_version_for_game(game: str, kind: str, title: str) -> bool:
    if kind != "version":
        return False
    spec = GAME_REGISTRY.get(game)
    return bool(spec and spec.story_version_prefixes and title.startswith(spec.story_version_prefixes))


def minor_version_name_source(game: str) -> str | None:
    spec = GAME_REGISTRY.get(game)
    return spec.inherit_minor_version_name_from if spec else None


def should_strip_version_qualifier(game: str) -> bool:
    spec = GAME_REGISTRY.get(game)
    return bool(spec and spec.strip_version_qualifier)


def infer_pool_type(game: str, title: str, explicit_pool: str = "") -> PoolType:
    if explicit_pool == "weapon":
        return "weapon"
    spec = GAME_REGISTRY.get(game)
    if spec is not None:
        if spec.weapon_terms and spec.weapon_terms.search(title):
            return "weapon"
        if spec.chronicled_terms and spec.chronicled_terms.search(title):
            return "chronicled"
    if GENERIC_WEAPON_BANNER_RE.search(title):
        return "weapon"
    if GENERIC_CHRONICLED_BANNER_RE.search(title):
        return "chronicled"
    return "role"
