MULTI_GAME_SOURCES = ("taptap-cn-launches", "bilibili-cn-livestreams", "gacha-core-cn")


def actual_game_name(source, revision) -> str | None:
    if source.key not in MULTI_GAME_SOURCES:
        return source.game or None

    # These collectors write the game on its own metadata line in the evidence.
    names = {
        line.removeprefix("游戏：").strip()
        for line in (revision.body or "").splitlines()
        if line.startswith("游戏：")
    }
    if len(names) == 1:
        name = names.pop()
        if name and name != source.game:
            return name
    return None
