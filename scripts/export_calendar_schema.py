"""Export calendar schemas for openapi-typescript."""
import json

from apps.api.main import app


def schema():
    spec = app.openapi()
    models = spec["components"]["schemas"]
    return {
        "openapi": spec["openapi"],
        "info": spec["info"],
        "paths": {},
        "components": {"schemas": {k: models[k] for k in ("Schedule", "Evidence", "VersionRef")}},
    }


if __name__ == "__main__":
    print(json.dumps(schema()))
