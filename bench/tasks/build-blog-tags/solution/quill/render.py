import html
from pathlib import Path
from string import Template

BUILTIN = Path(__file__).parent / "templates"


class Renderer:
    def __init__(self, site: Path, config: dict):
        self.site = site
        self.config = config

    def template(self, name: str) -> Template:
        own = self.site / "templates" / name
        path = own if own.is_file() else BUILTIN / name
        return Template(path.read_text(encoding="utf-8"))

    def page(self, name: str, **values) -> str:
        return self.template(name).safe_substitute(site_title=html.escape(self.config["title"]), **values)

    def post_list(self, posts, prefix: str = "") -> str:
        items = "".join(
            f'<li><time>{p.date.isoformat()}</time> <a href="{prefix}{p.url}">{html.escape(p.title)}</a>{" [draft]" if p.draft else ""}</li>'
            for p in posts
        )
        return f'<ul class="posts">{items}</ul>'
