import configparser
from pathlib import Path

DEFAULTS = {"round_minutes": "0", "currency": "USD"}


class Settings:
    def __init__(self, folder: Path):
        parser = configparser.ConfigParser()
        parser.read_dict({"punch": DEFAULTS})
        parser.read(folder / "punch.ini", encoding="utf-8")
        self.round_minutes = parser.getint("punch", "round_minutes")
        self.currency = parser.get("punch", "currency")
