import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture
def site(tmp_path):
    (tmp_path / "posts").mkdir()
    (tmp_path / "quill.toml").write_text('title = "T"\n', encoding="utf-8")

    def post(name, title, date, body="text", extra=""):
        (tmp_path / "posts" / f"{name}.md").write_text(f"---\ntitle: {title}\ndate: {date}\n{extra}---\n{body}\n",
                                                       encoding="utf-8")

    return tmp_path, post
