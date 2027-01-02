import html
from pathlib import Path

from . import config as configuration
from .feed import feed_xml
from .posts import load_posts
from .render import Renderer


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def build(site: Path, out: Path, drafts: bool = False) -> int:
    config = configuration.load(site)
    posts = [p for p in load_posts(site) if drafts or not p.draft]
    renderer = Renderer(site, config)
    tagged = {}
    for post in posts:
        links = ""
        if config["tags"]:
            links = " ".join(f'<a href="../tags/{slug}.html">{html.escape(name)}</a>' for slug, name in post.tags)
            for slug, name in post.tags:
                tagged.setdefault(slug, (name, []))[1].append(post)
        write(out / post.url, renderer.page("post.html", title=html.escape(post.title),
                                            date=post.date.isoformat(), content=post.html, tags=links))
    if config["tags"]:
        for slug, (name, group) in tagged.items():
            write(out / "tags" / f"{slug}.html", renderer.page("tag.html", tag=html.escape(name),
                                                              posts=renderer.post_list(group, "../")))
        rows = "".join(f'<li><a href="{slug}.html">{html.escape(name)}</a> ({len(group)})</li>'
                       for slug, (name, group) in sorted(tagged.items()))
        write(out / "tags" / "index.html", renderer.page("tags.html", tags=f"<ul>{rows}</ul>"))
    write(out / "index.html", renderer.page("index.html", posts=renderer.post_list(posts)))
    write(out / "feed.xml", feed_xml(config, posts))
    return len(posts)
