"""Unified registry for automated announcement/event reviewers.

Each reviewer is loaded lazily on first invocation so importing ``workers.tasks``
does not eagerly pull every reviewer module into memory.
"""
from collections.abc import Callable
from importlib import import_module
from typing import Any

ReviewerFn = Callable[..., Any]


def _lazy(module_path: str, attr: str) -> ReviewerFn:
    def _runner(engine, *args):
        fn = getattr(import_module(module_path), attr)
        return fn(engine, *args)

    return _runner


def _review_arknights(engine):
    mod = import_module("workers.arknights_auto")
    result = mod.run_auto_review(engine)
    story = mod.run_story_version_review(engine)
    return {
        **result,
        "story_versions_published": story["published"],
        "story_versions_needing_review": story["needs_review"],
    }


def _review_silverpalace(engine):
    source = import_module("workers.collectors.silverpalace").SILVERPALACE_SOURCE
    launch_fn = import_module("workers.launch_review").review_launch_source
    banner_fn = import_module("workers.silverpalace_banner_review").review_silverpalace_banners
    result = launch_fn(engine, source)
    banners = banner_fn(engine, source)
    return {key: value + banners[key] for key, value in result.items()}


REVIEWERS: dict[str, ReviewerFn] = {
    "arknights": _review_arknights,
    "endfield": _lazy("workers.endfield_review", "run_endfield_review"),
    "mihoyo": _lazy("workers.mihoyo_review", "run_mihoyo_review"),
    "genshin": _lazy("workers.genshin_review", "run_genshin_review"),
    "cn_game": _lazy("workers.cn_games_review", "run_cn_game_review"),
    "taptap_launches": _lazy("workers.taptap_review", "run_taptap_launch_review"),
    "bilibili_livestreams": _lazy("workers.livestream_review", "run_bilibili_livestream_review"),
    "silverpalace": _review_silverpalace,
    "gacha_core": _lazy("workers.gacha_core_review", "run_gacha_core_review"),
    "promilia": _lazy("workers.promilia_review", "run_promilia_review"),
    "ffxiv": _lazy("workers.ffxiv_review", "run_ffxiv_review"),
    "sra": _lazy("workers.sra_review", "run_sra_review"),
    "bilibili_dynamics": _lazy("workers.bilibili_dynamics_review", "run_bilibili_dynamics_review"),
}


def register_reviewer(key: str, runner: ReviewerFn) -> None:
    REVIEWERS[key] = runner


def run_reviewer(key: str, engine, *args):
    runner = REVIEWERS.get(key)
    if runner is None:
        raise KeyError(f"Unknown reviewer: {key}")
    return runner(engine, *args)
