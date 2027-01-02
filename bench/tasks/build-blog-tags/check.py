import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path.cwd()
slow = []


class Site:
    def __init__(self, toml='title = "T"\nbase_url = "https://x.test"\n', templates=None):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "posts").mkdir()
        (self.dir / "quill.toml").write_text(toml, encoding="utf-8")
        for name, text in (templates or {}).items():
            (self.dir / "templates").mkdir(exist_ok=True)
            (self.dir / "templates" / name).write_text(text, encoding="utf-8")

    def post(self, name, date, extra="", title=None):
        (self.dir / "posts" / f"{name}.md").write_text(f"---\ntitle: {title or 'Title ' + name}\ndate: {date}\n{extra}---\nbody of {name}\n", encoding="utf-8")

    def build(self, *args):
        env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"}
        out = Path(tempfile.mkdtemp()) / "out"
        try:
            r = subprocess.run([sys.executable, "-m", "quill", "build", str(self.dir), "--out", str(out), *args],
                               cwd=self.dir, env=env, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=1 if slow else 5)
        except subprocess.TimeoutExpired:
            slow.append(1)
            raise
        assert r.returncode == 0, r.stderr[-400:]
        self.out = out
        return self

    def read(self, rel):
        return (self.out / rel).read_text(encoding="utf-8")

    def has(self, rel):
        return (self.out / rel).is_file()


def blog(**kw):
    s = Site(**kw)
    s.post("one", "2026-01-01", "tags: Python, Wood Working\n")
    s.post("two", "2026-03-01", "tags: python, python,  PYTHON\n")
    s.post("three", "2026-02-01")
    s.post("secret", "2026-04-01", "tags: python, hidden stuff\ndraft: true\n")
    return s


def order(page, *names):
    at = [page.index(f"Title {n}") for n in names]
    return at == sorted(at)


def count(index, tag):
    m = re.search(rf">\s*{tag}\s*</a>\D{{0,20}}?(\d+)", index)
    assert m, f"no count for {tag}"
    return int(m[1])


def t_tag_page():
    s = blog().build()
    page = s.read("tags/python.html")
    return order(page, "two", "one") and "Title three" not in page and page.count("Title two") == 1


def t_slug():
    s = blog().build()
    page = s.read("tags/wood-working.html")
    return "Title one" in page and "Title two" not in page


def t_tag_page_links():
    s = blog().build()
    page = s.read("tags/python.html")
    links = re.findall(r'href="([^"]+)"', page)
    good = [l for l in links if l.endswith("two.html")]
    return good and (s.out / "tags" / good[0]).resolve() == (s.out / "posts" / "two.html").resolve()


def t_counts():
    index = blog().build().read("tags/index.html")
    return count(index, "python") == 2 and count(index, "wood working") == 1


def t_post_links():
    s = blog().build()
    for name, slugs in (("one", ["python", "wood-working"]), ("two", ["python"])):
        links = re.findall(r'href="([^"]*tags/[^"]+)"', s.read(f"posts/{name}.html"))
        targets = sorted((s.out / "posts" / l).resolve() for l in links if not l.endswith("index.html"))
        assert targets == sorted((s.out / "tags" / f"{x}.html").resolve() for x in slugs), links
    return "tags/" not in s.read("posts/three.html").replace("tags/index.html", "")


def t_escaping():
    s = Site()
    s.post("x", "2026-01-01", "tags: <script>\n")
    s.build()
    pages = "".join(s.read(p) for p in ("posts/x.html", "tags/index.html", "tags/script.html"))
    return "<script>" not in pages and "&lt;script&gt;" in pages


def t_override():
    s = blog(templates={"tag.html": "MINE $posts"}).build()
    page = s.read("tags/python.html")
    return page.startswith("MINE ") and "Title two" in page


def t_tags_off():
    s = blog(toml='title = "T"\ntags = false\n')
    s.build()
    return not (s.out / "tags").exists() and "tags/" not in s.read("posts/one.html") and "wood" not in s.read("posts/one.html").lower()


def t_draft_not_written():
    s = blog().build()
    return not s.has("posts/secret.html") and s.has("posts/one.html") and "secret" not in s.read("index.html")


def t_draft_not_in_feed():
    feed = blog().build().read("feed.xml")
    return "secret" not in feed and "Title two" in feed


def t_draft_not_in_tags():
    s = blog().build()
    return ("secret" not in s.read("tags/python.html") and not s.has("tags/hidden-stuff.html")
            and "hidden" not in s.read("tags/index.html") and count(s.read("tags/index.html"), "python") == 2)


def t_drafts_flag():
    s = blog().build("--drafts")
    return (s.has("posts/secret.html") and s.has("tags/hidden-stuff.html")
            and count(s.read("tags/index.html"), "python") == 3)


def t_draft_marker():
    s = blog().build("--drafts")
    for rel in ("index.html", "tags/python.html"):
        items = re.findall(r"<li.*?</li>", s.read(rel), re.S)
        marked = [i for i in items if "[draft]" in i]
        assert len(marked) == 1 and "Title secret" in marked[0], rel
    return True


def t_project_tests():
    assert blog().build().has("tags/python.html"), "feature missing"
    tmp = Path(tempfile.mkdtemp()) / "copy"
    shutil.copytree(ROOT, tmp, ignore=shutil.ignore_patterns("_check", "__pycache__"))
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"], cwd=tmp,
                       capture_output=True, text=True, timeout=15)
    assert r.returncode == 0, r.stdout[-600:]
    return (tmp / "tests" / "test_build.py").is_file()


tests = [v for k, v in list(globals().items()) if k.startswith("t_")]
points = 0
for t in tests:
    try:
        assert t(), "wrong result"
        points += 1
        print("PASS", t.__name__)
    except Exception as e:
        print("FAIL", t.__name__, str(e)[:300])
print(f"SCORE {points}/{len(tests)}")
