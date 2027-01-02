import datetime
from dataclasses import dataclass
from pathlib import Path

from .errors import SiteError
from .markdown import to_html
from .text import slugify


@dataclass
class Post:
    title: str
    date: datetime.date
    slug: str
    html: str
    tags: list
    draft: bool

    @property
    def url(self) -> str:
        return f"posts/{self.slug}.html"


def split_front_matter(text: str, name: str) -> tuple[dict, str]:
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        raise SiteError(f"{name}: missing front matter")
    meta = {}
    for i, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            return meta, "\n".join(lines[i + 1:])
        if line.strip():
            key, sep, value = line.partition(":")
            if not sep:
                raise SiteError(f"{name}: bad front matter line {line!r}")
            meta[key.strip().lower()] = value.strip()
    raise SiteError(f"{name}: front matter never ends")


def load_post(path: Path) -> Post:
    meta, body = split_front_matter(path.read_text(encoding="utf-8"), path.name)
    try:
        title, date = meta["title"], datetime.date.fromisoformat(meta["date"])
    except (KeyError, ValueError):
        raise SiteError(f"{path.name}: needs a title and a date (YYYY-MM-DD)") from None
    tags = {}
    for raw in meta.get("tags", "").split(","):
        if raw.strip():
            tags.setdefault(slugify(raw.strip()), raw.strip().lower())
    return Post(title, date, slugify(path.stem), to_html(body), sorted(tags.items()),
                meta.get("draft", "").lower() == "true")


def load_posts(site: Path) -> list[Post]:
    posts = [load_post(p) for p in sorted((site / "posts").glob("*.md"))]
    return sorted(posts, key=lambda p: (p.date, p.slug), reverse=True)
