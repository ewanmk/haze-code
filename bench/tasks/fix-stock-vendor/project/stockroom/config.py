"""Configuration with defaults."""
import json
from pathlib import Path

DEFAULTS = {
    "currency": "EUR",
    "default_supplier_lead_days": 7,
    "preferred_supplier": "",
    "low_stock_factor": 1.0,
}


def load_config(data_dir):
    config = dict(DEFAULTS)
    path = Path(data_dir) / "config.json"
    if not path.is_file():
        return config
    for key, value in json.loads(path.read_text(encoding="utf-8")).items():
        if key not in DEFAULTS:
            raise ValueError(f"unknown setting: {key}")
        config[key] = value
    return config
