import json
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "config"
DEFAULTS = {"free_shipping_over": 50.0, "included_kg": 1, "per_extra_kg": 2.0,
            "express_multiplier": 2.0, "remote_surcharge": 5.0, "remote_prefixes": []}


def load():
    return {**DEFAULTS, **json.loads((CONFIG / "shop.json").read_text())}


def zones():
    return json.loads((CONFIG / "zones.json").read_text())
