import json
from pathlib import Path

from .errors import StockError

DEFAULTS = {"default_location": "", "alerts": True}


def load(folder: Path) -> dict:
    path = folder / "stockroom.json"
    if not path.exists():
        return dict(DEFAULTS)
    try:
        return {**DEFAULTS, **json.loads(path.read_text(encoding="utf-8"))}
    except ValueError:
        raise StockError(f"{path.name} is not valid JSON") from None
