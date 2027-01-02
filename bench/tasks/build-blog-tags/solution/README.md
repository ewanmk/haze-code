# quill

A very small static blog generator.

    python -m quill build SITE_DIR [--out DIR]
    python -m quill new SITE_DIR "Post title"

A site is a folder with `quill.toml` and a `posts/` folder of markdown files. Output goes to `SITE_DIR/public`.

## quill.toml

    title = "My blog"
    base_url = "https://example.com"

## Front matter

    ---
    title: Hello world
    date: 2026-01-05
    ---

Posts are listed newest first. The build also writes `feed.xml`.

## Tags and drafts

`tags: a, b`, `draft: true`, `--drafts`, `tags = false`.

## Templates

Pages come from `quill/templates/*.html` (`string.Template` syntax). A site can override any of them by putting a file
with the same name in its own `templates/` folder.

Tests: `python -m pytest`.
