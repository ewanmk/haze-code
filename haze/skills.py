"""Skills: folders with a SKILL.md that teaches the model one kind of job.

Only the names and one-line descriptions go into the system prompt. The rest is read when the model (or the user,
with /name) asks for it, so a shelf full of skills costs almost no context.
"""
import re
import shutil
from pathlib import Path

from . import config


def _read(folder: Path, where: str) -> dict | None:
    f = folder / "SKILL.md"
    try:
        text = f.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = re.match(r"\ufeff?---\s*\n(.*?)\n---\s*\n?(.*)", text, re.S)
    head, body = (m.group(1), m.group(2)) if m else ("", text)

    def field(name):
        x = re.search(rf"^{name}:[ \t]*(.*(?:\n[ \t]+.+)*)", head, re.M)
        return re.sub(r"\s+", " ", re.sub(r"^[>|]-?", "", x.group(1).strip())).strip().strip("\"'") if x else ""
    name = re.sub(r"[^\w-]+", "-", field("name") or folder.name).strip("-").lower()
    return {"name": name, "description": field("description")[:400], "body": body.strip(), "folder": str(folder), "where": where}


def find(root: str = "") -> list[dict]:
    """The user's own skills, then the open project's. The first of two with the same name wins."""
    places = [(config.SKILLS, "yours")]
    if root:
        places += [(Path(root) / ".haze" / "skills", "project"), (Path(root) / ".claude" / "skills", "project")]
    out = {}
    for place, where in places:
        if place.is_dir():
            for folder in sorted(p for p in place.iterdir() if p.is_dir()):
                s = _read(folder, where)
                if s:
                    out.setdefault(s["name"], s)
    return list(out.values())


def active(root: str) -> list[dict]:
    off = set(config.load_settings()["skills_off"])
    return [s for s in find(root) if s["name"] not in off]


def index(root: str) -> str:
    """The part of the system prompt that lists them."""
    rows = [f"- {s['name']}: {s['description'][:200]}" for s in active(root)][:40]
    return "\n\n# Skills\nWhen a task matches one of these, load it with the skill tool before you start.\n" + "\n".join(rows) if rows else ""


def load(root: str, name: str) -> str:
    s = next((s for s in active(root) if s["name"] == name.strip().lower()), None)
    if not s:
        raise KeyError(", ".join(s["name"] for s in active(root)) or "none")
    files = [p.relative_to(s["folder"]).as_posix() for p in sorted(Path(s["folder"]).rglob("*")) if p.is_file() and p.name != "SKILL.md"][:40]
    return f"# Skill: {s['name']}\n{s['body']}" + (f"\n\nFiles that come with it, in {s['folder']}:\n" + "\n".join(files) if files else "")


def save(name: str, description: str, body: str) -> dict:
    clean = re.sub(r"[^\w-]+", "-", name.strip()).strip("-").lower()[:60]
    if not clean:
        raise ValueError("Give the skill a name.")
    folder = config.SKILLS / clean
    folder.mkdir(parents=True, exist_ok=True)
    line = re.sub(r"\s+", " ", description).strip()
    (folder / "SKILL.md").write_text(f"---\nname: {clean}\ndescription: {line}\n---\n\n{body.strip()}\n", encoding="utf-8")
    return _read(folder, "yours")


def bring(path: str) -> list[str]:
    """Copy a skill folder, or every skill in a folder of them, into the user's own."""
    src = Path(path.strip().strip('"'))
    folders = [src] if (src / "SKILL.md").is_file() else [p.parent for p in sorted(src.glob("*/SKILL.md"))]
    if not folders:
        raise ValueError("There's no SKILL.md in that folder.")
    for f in folders:
        shutil.copytree(f, config.SKILLS / f.name, dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git", "node_modules", "__pycache__"))
    return [f.name for f in folders]


def delete(name: str) -> None:
    s = next((s for s in find() if s["name"] == name), None)
    if s and config.SKILLS.resolve() == Path(s["folder"]).resolve().parent:
        shutil.rmtree(s["folder"])
