from .errors import ChoreError


def find(data: dict, name: str) -> str:
    for member in data["members"]:
        if member.lower() == name.lower():
            return member
    raise ChoreError(f"no member called {name}")


def add(data: dict, name: str) -> None:
    if any(m.lower() == name.lower() for m in data["members"]):
        raise ChoreError(f"{name} is already a member")
    data["members"].append(name)


def remove(data: dict, name: str) -> str:
    member = find(data, name)
    data["members"].remove(member)
    data["away"] = [a for a in data["away"] if a["name"] != member]
    return member
