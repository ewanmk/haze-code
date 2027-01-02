import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from punch.cli import main  # noqa: E402


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("PUNCH_FILE", str(tmp_path / "punch.json"))
    return tmp_path / "punch.json"


def test_log_and_report(capsys):
    main(["log", "acme", "2026-03-02 09:00", "2026-03-02 10:30"])
    main(["report"])
    assert "1:30" in capsys.readouterr().out


def test_saved_format(data):
    main(["log", "acme", "2026-03-02 09:00", "2026-03-02 10:00", "--note", "call"])
    assert json.loads(data.read_text()) == {"rates": {}, "entries": [
        {"project": "acme", "start": "2026-03-02 09:00", "end": "2026-03-02 10:00", "note": "call"}]}


def test_rounding(data, capsys):
    (data.parent / "punch.ini").write_text("[punch]\nround_minutes = 15\n")
    main(["log", "acme", "2026-03-02 09:00", "2026-03-02 09:05"])
    main(["report"])
    assert "0:15" in capsys.readouterr().out
