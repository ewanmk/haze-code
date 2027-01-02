import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
db = sqlite3.connect(ROOT / "studio.db")
for script in sorted((ROOT / "old").glob("*.sql")):
    db.executescript(script.read_text())
db.commit()
