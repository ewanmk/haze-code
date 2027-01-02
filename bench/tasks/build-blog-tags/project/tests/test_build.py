from quill.build import build


def test_newest_first(site):
    root, post = site
    post("a", "Older", "2026-01-01")
    post("b", "Newer", "2026-02-01")
    assert build(root, root / "public") == 2
    index = (root / "public" / "index.html").read_text()
    assert index.index("Newer") < index.index("Older")


def test_template_override(site):
    root, post = site
    post("a", "One", "2026-01-01")
    (root / "templates").mkdir()
    (root / "templates" / "index.html").write_text("custom $posts")
    build(root, root / "public")
    assert (root / "public" / "index.html").read_text().startswith("custom ")
