import html
from pathlib import Path

from . import config as configuration
from .feed import feed_xml
from .posts import load_posts
from .render import Renderer


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def build(site: Path, out: Path) -> int:
    config = configuration.load(site)
    posts = load_posts(site)
    renderer = Renderer(site, config)
    for post in posts:
        write(out / post.url, renderer.page("post.html", title=html.escape(post.title),
                                            date=post.date.isoformat(), content=post.html))
    write(out / "index.html", renderer.page("index.html", posts=renderer.post_list(posts)))
    write(out / "feed.xml", feed_xml(config, posts))
    return len(posts)
