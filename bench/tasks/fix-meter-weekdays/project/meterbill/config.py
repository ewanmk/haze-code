"""Settings, with defaults that can be overridden by data/config.json."""
import json
from pathlib import Path

DEFAULTS = {
    "currency": "EUR",
    "tax_rate_percent": 19,
    "invoice_due_days": 14,
    "week_starts_on": 0,
    "company_name": "Meterbill Coworking",
    "report_width": 60,
}


class Config(dict):
    def __getattr__(self, name):
        try:
            return self[name]
        except KeyError:
            raise AttributeError(name) from None


def load_config(data_dir):
    values = dict(DEFAULTS)
    path = Path(data_dir) / "config.json"
    if path.is_file():
        extra = json.loads(path.read_text(encoding="utf-8"))
        unknown = sorted(set(extra) - set(DEFAULTS))
        if unknown:
            raise ValueError("unknown config keys: " + ", ".join(unknown))
        values.update(extra)
    return Config(values)
