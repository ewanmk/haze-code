import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def settings():
    env = dict(l.split("=", 1) for l in (ROOT / ".studio").read_text().split() if "=" in l)
    return {"studio": env["STUDIO_NAME"], "prices": json.loads((ROOT / "data" / "prices.tmp").read_text())}


def quote(item, qty):
    s = settings()
    return f"{s['studio']}: {qty} x {item} = {s['prices'][item] * qty}"


if __name__ == "__main__":
    print(quote("print", 3))
