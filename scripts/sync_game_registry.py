import argparse
import json
from pathlib import Path

from apps.api.game_registry import BILIBILI_GAMES, GAME_SPECS

OUTPUT = Path(__file__).resolve().parents[1] / "apps/web/app/game-registry.generated.json"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    data = {
        "slugs": {spec.slug: spec.name for spec in GAME_SPECS},
        "badges": {spec.name: {"short": spec.short, "tone": f"game-{spec.slug}"} for spec in GAME_SPECS},
        "bilibiliSourceLabels": {f"{slug}-cn-bili": f"{spec.name} · B站动态" for slug, spec in BILIBILI_GAMES.items()},
        "supportedGames": sorted(spec.name for spec in GAME_SPECS),
    }
    rendered = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if options.check:
        if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != rendered:
            parser.exit(1, "Game registry changed. Run python -m scripts.sync_game_registry.\n")
    else:
        OUTPUT.write_text(rendered, encoding="utf-8")


if __name__ == "__main__":
    main()
