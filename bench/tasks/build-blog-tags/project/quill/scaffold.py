import datetime
from pathlib import Path

from .errors import SiteError
from .text import slugify


def new_post(site: Path, title: str) -> Path:
    path = site / "posts" / f"{slugify(title)}.md"
    if path.exists():
        raise SiteError(f"{path.name} already exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\ntitle: {title}\ndate: {datetime.date.today().isoformat()}\n---\n\nWrite here.\n",
                    encoding="utf-8")
    return path
