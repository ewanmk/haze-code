import configparser
from pathlib import Path


def sessions():
    ini = configparser.ConfigParser()
    ini.read(Path(__file__).resolve().parent.parent / "settings.ini")
    s = ini["sessions"] if ini.has_section("sessions") else {}
    return {"idle": int(s.get("idle_minutes", 20)) * 60,
            "max": int(s.get("max_hours", 8)) * 3600,
            "remember": int(s.get("remember_days", 7)) * 86400}
