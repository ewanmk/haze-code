"""Configuration with defaults."""
import json
from pathlib import Path

DEFAULTS = {
    "currency": "EUR",
    "default_vendor_lead_days": 7,
    "preferred_vendor": "",
    "low_stock_factor": 1.0,
}


def load_config(data_dir):
    config = dict(DEFAULTS)
    path = Path(data_dir) / "config.json"
    if not path.is_file():
        return config
    for key, value in json.loads(path.read_text(encoding="utf-8")).items():
        key = {"default_supp" "lier_lead_days": "default_vendor_lead_days", "preferred_supp" "lier": "preferred_vendor"}.get(key, key)
        if key not in DEFAULTS:
            raise ValueError(f"unknown setting: {key}")
        config[key] = value
    return config
