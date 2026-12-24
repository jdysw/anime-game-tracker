import re

from apps.api.calendar_visibility import activity_type
from apps.api.game_registry import GAME_ALIAS_MAP
from apps.api.version_evidence import version_number, version_phase

NOTICE_TAG_PREFIX = re.compile(
    r"^(?:\[(?:活动预告|公告|维护公告|更新公告)\]|【(?:季节活动|活动预告|公告|版本活动|版本预告)】)\s*"
)
TRAILING_PUNCT = re.compile(r"[！!。;；\s]+$")
MULTI_SPACE = re.compile(r"\s+")
COLLAB_FOLLOW = re.compile(r"^\s*[xX×]\s*")

QUOTED_SEGMENT = re.compile(r"[「【『\[]([^」】』\]]+)[」】』\]]")
OUTER_BRACKET_WRAP = re.compile(r"^([【『\[])([^】』\]]+)([】』\]])(.*)$")
TRAILING_QUALIFIER = re.compile(r"\s*[（(](预计|暂定|待定)[）)]\s*$")
VERSION_MAINTENANCE_TIME = re.compile(
    r"^(\d{1,2}月\d{1,2}日)\s*(?:\d{1,2}[:：]\d{2})?\s*(.+?)(?:公告|预告|说明)?$"
)
LIVESTREAM_SHORT_VER = re.compile(r"(?<![\d.])(\d+\.\d+)\s*(前瞻)")
LIVESTREAM_DATE_TAIL = re.compile(r"\s+\d{1,2}月\d{1,2}日(?:上演|开启|播出|直播)?$")

GENSHIN_WISH_SPLIT = re.compile(r"^(.+?祈愿)[：:]\s*(.+)$")
BANNER_COLON_SPLIT = re.compile(
    r"^(.+?(?:卡池|寻访|祈愿|活动跃迁|限时频段|独家频段|调频|唤取|观测|棋盘|研募|征集|剧目|独白))[：:]\s*(.+)$"
)
BANNER_TRAILING_RERUN = re.compile(r"(?:\s+|（|\()(?:返场|复刻)[）)]?$")
BANNER_LEFT_RERUN = re.compile(r"(?:（|\()?(?:返场|复刻)(?:）|\))?")
BANNER_COMPLIANT_HINT = re.compile(r"概率\s*UP|自选|集录")

ALL_SQUARE_BRACKETS = re.compile(r"[【『]([^】』]+)[】』]")
ACTIVITY_SPLIT_SUBTITLE = re.compile(r"^([「【『\[][^」】』\]]+[」】』\]])\s*活动[：:]\s*(.+)$")
ACTIVITY_TRAILING_NOISE = re.compile(
    r"(?:\s*活动说明|\s*(?:现已正式上线|正式上线|正式开启|即将开启|现已开启|限时开启))\s*$"
)
ACTIVITY_PROMO_SENTENCE = re.compile(r"(?:即将开启|现已开启|限时开启|现已正式上线|正式上线)[！!。].+$")
BARE_QUOTED_ACTIVITY = re.compile(r"^(「[^」]+」)\s*活动$")

BRACKET_PAIRS = (("「", "」"), ("【", "】"), ("[", "]"), ("《", "》"), ("（", "）"), ("(", ")"))
FORBIDDEN_BOILERPLATE = re.compile(
    r"^\[(?:活动预告|公告)\]|^【季节活动】|活动说明$|更新维护(?:公告|预告)$|即将开启$"
)


def resolve_public_kind(game: str, kind: str, title: str, excerpt: str = "") -> str:
    if kind == "activity" and activity_type(game, title, excerpt) == "banner":
        return "banner"
    return kind


def _clean_spaces(text: str) -> str:
    return MULTI_SPACE.sub(" ", text).strip()


def _normalize_interpunct(text: str) -> str:
    return text.replace("•", "·").replace("・", "·")


def _strip_game_prefix(game: str, text: str) -> str:
    if not game:
        return text
    variants = GAME_ALIAS_MAP.get(game, (game,))
    for name in sorted(variants, key=len, reverse=True):
        escaped = re.escape(name)
        pattern = re.compile(rf"^(?:《{escaped}》|\[{escaped}\]|【{escaped}】|{escaped})(?:\s*[·：:\-]\s*|\s*)")
        match = pattern.match(text)
        if match:
            remainder = text[match.end():].strip()
            if remainder and not COLLAB_FOLLOW.match(remainder):
                return remainder
    return text


def _normalize_leading_brackets(text: str) -> str:
    text = ALL_SQUARE_BRACKETS.sub(
        lambda m: f"「{_clean_spaces(_normalize_interpunct(m.group(1))).replace(' · ', '·')}」",
        text,
    )
    match = OUTER_BRACKET_WRAP.match(text)
    if not match:
        return text
    open_ch, inner, close_ch, rest = match.groups()
    if (open_ch, close_ch) != ("[", "]"):
        return text
    inner = _clean_spaces(_normalize_interpunct(inner)).replace(" · ", "·")
    return f"「{inner}」{rest}"


def _has_unbalanced_brackets(text: str) -> bool:
    for left, right in BRACKET_PAIRS:
        if text.count(left) != text.count(right):
            return True
    return False


def _normalize_launch(game: str, text: str) -> str:
    body = _strip_game_prefix(game, text)
    body = TRAILING_PUNCT.sub("", body).strip(" ·：:-")
    if not body:
        body = "公测开服"
    if game and game not in {"聚合卡池", "国服新游", "TapTap 国服新游日历"}:
        return f"{game} · {body}"
    return body


def _normalize_version(game: str, text: str) -> str:
    body = _strip_game_prefix(game, text)
    body = TRAILING_PUNCT.sub("", body)
    qualifier = ""
    if q_match := TRAILING_QUALIFIER.search(body):
        qualifier = f"（{q_match.group(1)}）"
        body = body[:q_match.start()].strip()

    ver = version_number(body)
    phase = version_phase(body)
    quoted = QUOTED_SEGMENT.search(body)
    ver_name = quoted.group(1).strip() if quoted else ""

    if ver and phase:
        base = f"{ver}版本「{ver_name}」 · {phase}" if ver_name else f"{ver}版本 · {phase}"
        return base + qualifier
    if ver and ver_name:
        return f"{ver}版本「{ver_name}」" + qualifier
    if ver:
        return f"{ver}版本更新" + qualifier

    if ver_name and any(k in body for k in ("版本更新", "更新说明", "更新公告")):
        return f"「{ver_name}」版本更新" + qualifier

    if m := VERSION_MAINTENANCE_TIME.match(body):
        day_part, kind_part = m.group(1), m.group(2).strip()
        return f"{day_part} {kind_part}" + qualifier

    body = re.sub(r"(?:说明|公告|预告)$", "", body).strip()
    return body + qualifier


def _normalize_livestream(game: str, text: str) -> str:
    body = _strip_game_prefix(game, text)
    body = TRAILING_PUNCT.sub("", body)
    body = LIVESTREAM_DATE_TAIL.sub("", body).strip()
    body = TRAILING_PUNCT.sub("", body)
    body = LIVESTREAM_SHORT_VER.sub(r"\1版本\2", body)
    return _clean_spaces(body)


BANNER_POOL_MARKERS = (
    "祈愿", "寻访", "跃迁", "唤取", "征集", "频段", "申领", "棋盘", "研募", "观测",
)


def _normalize_banner(game: str, text: str) -> str:
    body = _strip_game_prefix(game, text)
    body = TRAILING_PUNCT.sub("", body)
    body = _normalize_interpunct(body)
    body = _normalize_leading_brackets(body)
    body = re.sub(r"(?:即将开启|现已开启|限时开启)$", "", body).strip()
    if game == "原神":
        body = re.sub(r"「神铸赋形」\s*武器祈愿", "「神铸赋形」祈愿", body)

    # Genshin wish format: 「池名」祈愿：「角色/武器」概率UP！
    if m := GENSHIN_WISH_SPLIT.match(body):
        left, right = m.group(1).strip(), m.group(2).strip()
        right = re.sub(r"概率\s*UP$", "", right, flags=re.IGNORECASE).strip()
        right = re.sub(r"开启$", "", right).strip()
        quoted_items = re.findall(r"「([^」]+)」", right)
        if quoted_items:
            right = " / ".join(_clean_spaces(item) for item in quoted_items if item.strip())
        if right:
            body = f"{left} · {right}"
    elif " · " not in body and (m := BANNER_COLON_SPLIT.match(body)):
        left, right = m.group(1).strip(), m.group(2).strip()
        if right:
            body = f"{left} · {right}"

    if " · " in body:
        left, right = body.split(" · ", 1)
        rerun = bool(BANNER_TRAILING_RERUN.search(right))
        if rerun:
            right = BANNER_TRAILING_RERUN.sub("", right).strip()
        # Strip rerun markers outside 「...」 on the left side and unify as trailing （复刻）.
        left_parts = re.split(r"(「[^」]+」)", left)
        cleaned_left = []
        for seg in left_parts:
            if seg.startswith("「") and seg.endswith("」"):
                cleaned_left.append(seg)
            else:
                if BANNER_LEFT_RERUN.search(seg):
                    rerun = True
                    seg = BANNER_LEFT_RERUN.sub("", seg)
                cleaned_left.append(seg)
        left = _clean_spaces("".join(cleaned_left))
        split_pattern = (
            r"\s*[/／、]\s*"
            if ("「" in left or any(marker in left for marker in BANNER_POOL_MARKERS))
            else r"\s*/\s*"
        )
        parts = []
        for raw_part in re.split(split_pattern, right):
            part = _clean_spaces(raw_part)
            if not part:
                continue
            if BANNER_TRAILING_RERUN.search(part):
                rerun = True
                part = BANNER_TRAILING_RERUN.sub("", part).strip()
            if part:
                parts.append(part)
        parts = list(dict.fromkeys(parts))
        right_norm = " / ".join(parts)
        if rerun and right_norm:
            right_norm += "（复刻）"
        body = f"{_clean_spaces(left)} · {right_norm}" if right_norm else _clean_spaces(left)
    else:
        rerun = bool(BANNER_TRAILING_RERUN.search(body))
        if rerun:
            body = BANNER_TRAILING_RERUN.sub("", body).strip() + "（复刻）"

    return _clean_spaces(body)


def _normalize_activity(game: str, text: str) -> str:
    body = _strip_game_prefix(game, text)
    body = _normalize_interpunct(body)
    body = ACTIVITY_PROMO_SENTENCE.sub("", body).strip()
    body = TRAILING_PUNCT.sub("", body)

    if m := ACTIVITY_SPLIT_SUBTITLE.match(body):
        lead = _normalize_leading_brackets(m.group(1).strip())
        sub = TRAILING_PUNCT.sub("", m.group(2).strip())
        return _clean_spaces(f"{lead} · {sub}")

    body = _normalize_leading_brackets(body)
    body = ACTIVITY_TRAILING_NOISE.sub("", body).strip()
    body = TRAILING_PUNCT.sub("", body)
    if m := BARE_QUOTED_ACTIVITY.match(body):
        body = m.group(1)
    return _clean_spaces(body)


def normalize_event_title(game: str, kind: str, title: str, *, excerpt: str = "") -> str:
    raw = _clean_spaces(title or "")
    if not raw:
        return ""
    text = NOTICE_TAG_PREFIX.sub("", raw).strip()
    public_kind = resolve_public_kind(game, kind, text, excerpt)

    if public_kind == "launch":
        result = _normalize_launch(game, text)
    elif public_kind == "version":
        result = _normalize_version(game, text)
    elif public_kind == "livestream":
        result = _normalize_livestream(game, text)
    elif public_kind == "banner":
        result = _normalize_banner(game, text)
    else:
        result = _normalize_activity(game, text)

    return result[:200] if result else raw[:200]


def has_banner_up_target(title: str) -> bool:
    if " · " in title and title.split(" · ", 1)[1].strip():
        return True
    return bool(BANNER_COMPLIANT_HINT.search(title))


def is_compliant_banner_title(title: str, *, require_up_target: bool = False) -> bool:
    if has_banner_up_target(title):
        return True
    if require_up_target:
        return False
    # Official single-pool or schedule-adjustment notices with a concrete quoted pool name (e.g. 「蝼蚁的复仇」)
    return bool(re.search(r"「[^」]{2,40}」", title))


def validate_event_title(
    game: str,
    kind: str,
    title: str,
    *,
    excerpt: str = "",
    strict_banner_up: bool = True,
) -> list[str]:
    errors: list[str] = []
    clean = (title or "").strip()
    if not clean:
        return ["标题不能为空"]
    if len(clean) > 200:
        errors.append("标题长度超过 200 字符")
    if _has_unbalanced_brackets(clean):
        errors.append("标题包含不成对括号")
    if FORBIDDEN_BOILERPLATE.search(clean):
        errors.append("标题残留未清洗的公告体裁前后缀")

    public_kind = resolve_public_kind(game, kind, clean, excerpt)
    if public_kind == "banner":
        pool_prefix = clean.split(" · ", 1)[0]
        if re.search(r"[&＆]", pool_prefix):
            errors.append("多卡池不应合并在同一日程中，需按独立卡池拆分")
    if public_kind == "banner" and strict_banner_up and not is_compliant_banner_title(clean):
        errors.append("卡池标题缺少具体 UP 角色/武器信息或明确池名，不符合卡池规范")
    if public_kind == "version" and re.search(r"\d+\.\d+版本.+版本更新", clean):
        errors.append("版本标题重复出现版本号/版本更新表述")
    return errors
