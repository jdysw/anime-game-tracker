from apps.api.game_registry import infer_pool_type


def test_infer_pool_type_across_games():
    assert infer_pool_type("原神", "「神铸赋形」祈愿 · 弓·银昼 / 双手剑·春潮") == "weapon"
    assert infer_pool_type("原神", "「炎天铸名」祈愿 · 集录祈愿") == "chronicled"
    assert infer_pool_type("原神", "「华黍由仪」祈愿 · 兹白(岩)") == "role"

    assert infer_pool_type("崩坏：星穹铁道", "4.7版本光锥活动跃迁 · 银昼") == "weapon"
    assert infer_pool_type("崩坏：星穹铁道", "4.7版本活动跃迁 · 星神★阿哈") == "role"

    assert infer_pool_type("绝区零", "3.4版本音擎频段 · 终暮") == "weapon"
    assert infer_pool_type("绝区零", "3.4版本独家频段 · 挽昼") == "role"

    assert infer_pool_type("明日方舟：终末地", "「恣游申领」武库申领 · 甜美交易") == "weapon"
    assert infer_pool_type("明日方舟：终末地", "「飘行申领」重构申领1 · 使命必达") == "weapon"
    assert infer_pool_type("明日方舟：终末地", "「锻砧、行囊与蜜糖」特许寻访 · 小刻") == "role"

    assert infer_pool_type("鸣潮", "武器活动唤取 · 「浮声沉兵」") == "weapon"
    assert infer_pool_type("异环", "「追猎特刊」弧盘研募") == "weapon"
    assert infer_pool_type("异环", "「流彩理论」限定棋盘 · 妮夏") == "role"
    assert infer_pool_type("蓝色星原：旅谣", "羁点观测「绯影入怀」 · 花之舞") == "weapon"
    assert infer_pool_type("白银之城", "限时独白 · 某某") == "weapon"

    assert infer_pool_type("未知游戏", "自定义武器池", explicit_pool="weapon") == "weapon"


def test_starrail_weapon_pool_identity_is_shared_with_preview_and_review():
    from types import SimpleNamespace

    from apps.api.banner_previews import matches_preview_pool
    from apps.api.calendar_visibility import activity_type
    from workers.official_review import _same_banner_pool

    game = "崩坏：星穹铁道"
    title = "「流光定影」"
    assert activity_type(game, title) == "banner"
    assert matches_preview_pool(SimpleNamespace(game=game, pool="weapon", title="光锥活动跃迁"), title)
    assert not matches_preview_pool(SimpleNamespace(game=game, pool="role", title="角色活动跃迁"), title)
    assert _same_banner_pool(game, title, "光锥活动跃迁")
    assert not _same_banner_pool(game, title, "角色活动跃迁")
