import datetime
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from chores import rota  # noqa: E402


def test_rotation():
    data = {"members": ["Ana", "Bo"], "tasks": ["bins", "floor"]}
    first = rota.assignments(data, datetime.date(2026, 3, 2))
    second = rota.assignments(data, datetime.date(2026, 3, 9))
    assert first == [("bins", "Ana"), ("floor", "Bo")]
    assert second == [("bins", "Bo"), ("floor", "Ana")]
