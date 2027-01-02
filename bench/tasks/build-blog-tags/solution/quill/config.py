import tomllib
from pathlib import Path

from .errors import SiteError

DEFAULTS = {"title": "Untitled", "base_url": "", "tags": True}


def load(site: Path) -> dict:
    path = site / "quill.toml"
    if not path.is_file():
        raise SiteError(f"no quill.toml in {site}")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise SiteError(f"quill.toml: {e}") from None
    return {**DEFAULTS, **data}
