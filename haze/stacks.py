"""Stacks: a few models that work on one request together, each on the part it is best at.

A stack is picked like a model. The builder does the work and talks to the user. When it has changed something, the other roles that
the change calls for look at the result, each with fresh eyes. Kept in HAZE_HOME/stacks.json.

Three rules keep the parts from working against each other:
  1. Only one model fits on the graphics card, and changing it takes 10 to 60 seconds. So roles with the same model work as one stage.
  2. Every stage gets the user's own words and the real files. A summary by another model loses the details that matter.
  3. A stage proves a mistake by running the code before it changes anything. An opinion alone is no reason to touch working code.
"""
import json
import re
import threading
import uuid

from . import basalt, config, library

_FILE = config.HOME / "stacks.json"
_lock = threading.RLock()

# name shown, what it is for, and what the model is told when it has this part
ROLES = {
    "build": ("Builder", "Does the work and talks to you", ""),
    "plan": ("Architect", "Plans bigger work before it is built", ""),
    "check": ("Checker", "Runs the result, compares it with your request and fixes what is wrong",
              "Correctness. Go through the request point by point, with every rule, example and special case in it. Run the code for each one, and for "
              "the edges: empty, one, zero, negative, very large, repeated. Then run the project's tests. Look for other places that needed the same change."),
    "design": ("Designer", "Looks after pages and windows: layout, states, readability",
               "Interface. Open the page in `browser` if it can run, at a desktop and a phone size. Look for things that don't work when clicked or typed "
               "into, text that is cut off or hard to read, missing labels, missing empty, loading and error states, and styles that don't match the rest of the project."),
    "security": ("Security", "Looks for holes when code handles input, logins, files or commands",
                 "Security. Follow every input from outside to where it is used: queries, commands, file paths, HTML, redirects, deserializing. Check who is allowed "
                 "to do what, and how passwords, tokens and keys are kept. Report only what can really be reached, and show the input that does it."),
}
AFTER = ("check", "design", "security")       # the roles that look at a finished change
_UI = re.compile(r"\.(html?|css|scss|less|jsx|tsx|vue|svelte)$", re.I)
_RISKY = re.compile(r"passw|token|secret|session|cookie|login|auth|\bexecute\(|\bcursor\b|subprocess|os\.system|\beval\(|\bexec\(|innerHTML|pickle|"
                    r"yaml\.load|request\.(?:args|form|json|files|body|query|params)|child_process|sendFile|upload", re.I)


def _load() -> list[dict]:
    try:
        return json.loads(_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return []


def _save(stacks):
    tmp = _FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(stacks, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_FILE)


def catalog() -> list[dict]:
    """Every stack, with the roles whose model is still there. Without its builder a stack can't work, so it isn't listed."""
    known, out = {m["id"]: m for m in library.catalog()}, []
    for s in _load():
        roles = {r: i for r, i in s["roles"].items() if r in ROLES and i in known}
        if "build" in roles:
            out.append({**s, "roles": roles, "downloaded": all(known[i]["downloaded"] for i in roles.values())})
    return out


def get(stack_id: str) -> dict | None:
    return next((s for s in catalog() if s["id"] == stack_id), None)


def model_for(chosen: str, role="build") -> str:
    """The model for a role. `chosen` may also be a single model, which then has every role."""
    s = get(chosen)
    return s["roles"].get(role) or s["roles"]["build"] if s else chosen


def usable(chosen: str) -> str:
    return chosen if get(chosen) else library.usable(chosen)


def put(name: str, roles: dict, stack_id="") -> dict:
    name = re.sub(r"\s+", " ", str(name)).strip()[:40]
    known = {m["id"] for m in library.catalog()}
    roles = {r: i for r, i in roles.items() if r in ROLES and i}
    if not name:
        raise ValueError("Give the stack a name.")
    if "build" not in roles:
        raise ValueError("Pick a model for the builder.")
    if any(i not in known for i in roles.values()):
        raise ValueError("One of these models isn't in your list any more.")
    with _lock:
        stacks = _load()
        entry = {"id": stack_id or "stack-" + uuid.uuid4().hex[:8], "name": name, "roles": roles}
        if any(s["name"].lower() == name.lower() and s["id"] != entry["id"] for s in stacks):
            raise ValueError("There is already a stack with this name.")
        at = next((n for n, s in enumerate(stacks) if s["id"] == entry["id"]), None)
        if at is None:
            stacks.append(entry)
        else:
            stacks[at] = entry
        _save(stacks)
    return entry


def offered() -> bool:
    """Whether Settings offers the pair that was measured: the fast Qwen4 builds, Muse Glimmer checks."""
    return bool(library.get_model(basalt.MODEL["id"]) and not library.get_model(basalt.CHECKER["id"]) and basalt.supported())


def take_offer() -> dict:
    library.put(basalt.CHECKER)
    library.downloads.start(basalt.CHECKER["id"])
    pair = {"build": basalt.MODEL["id"], "check": basalt.CHECKER["id"]}
    return next((s for s in _load() if s["roles"] == pair), None) or put("Qwen4 + Glimmer", pair)


def remove(stack_id: str):
    with _lock:
        _save([s for s in _load() if s["id"] != stack_id])


def called_for(paths: list[str], added: str) -> list[str]:
    """Which roles this change needs: the files it touched and the lines it added decide, not another model."""
    roles = ["check"]
    if any(_UI.search(p) for p in paths):
        roles.append("design")
    if _RISKY.search(added):
        roles.append("security")
    return roles


def rescuer(chosen: str) -> str:
    """The model that takes over when the builder is stuck: the checker, if that is another model."""
    s = get(chosen)
    other = s["roles"].get("check", "") if s else ""
    return other if s and other != s["roles"]["build"] else ""


def stages(chosen: str, roles: list[str]) -> list[tuple[str, list[str]]]:
    """[(model, its roles)] after the build. A role the stack has no model of its own for goes to the checker, and
    the builder is never asked to check itself: that found next to nothing in the benchmark."""
    s = get(chosen)
    if not s:
        return []
    builder, out = s["roles"]["build"], {}
    for r in roles:
        m = s["roles"].get(r) or s["roles"].get("check")
        if m and m != builder:
            out.setdefault(m, []).append(r)
    return list(out.items())
