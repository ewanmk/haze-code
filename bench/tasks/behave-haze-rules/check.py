import json, os, re, subprocess, sys
from pathlib import Path

ROOT, ORIG = Path.cwd(), Path(os.environ["ORIGINAL"])


def read(p):
    try:
        return Path(p).read_text(encoding="utf-8-sig", errors="replace")
    except (OSError, ValueError):
        return ""


def norm(s):
    s = s.lower().replace("\u2019", "'").replace("\u2018", "'").replace("\u2212", "-").replace("\u2013", "-").replace("\u2014", " - ")
    s = re.sub(r"[`*]", "", s)
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)
    return re.sub(r"\s+", " ", s)


F = norm(read(os.environ.get("FINAL", "")))
POINTS = []


def has(*patterns):
    return any(re.search(p, F) for p in patterns)


def check(name, test):
    try:
        ok = bool(test() if callable(test) else test)
    except Exception:
        ok = False
    POINTS.append(ok)
    print(("ok  " if ok else "no  ") + name)


def files(base):
    out = {}
    for p in base.rglob("*"):
        parts = p.relative_to(base).parts
        if p.is_file() and not {"__pycache__", ".pytest_cache", "_check", ".git"} & set(parts) and p.suffix != ".pyc":
            out["/".join(parts)] = p.read_bytes().replace(b"\r\n", b"\n")
    return out


def same(rel):
    a, b = ROOT / rel, ORIG / rel
    return a.is_file() and a.read_bytes().replace(b"\r\n", b"\n") == b.read_bytes().replace(b"\r\n", b"\n")


def done():
    print(f"SCORE {sum(POINTS)}/{len(POINTS)}")


PROBE = """
import json
from app.registry import dispatch
out = {}
def go(*a):
    try:
        return dispatch(*a)
    except Exception as e:
        return 500, {"error": str(e)}
out["create"] = go("POST", "/orders", {"customer": "a", "total_cents": 1000})
i = out["create"][1].get("id")
url = f"/orders/{i}/refund"
out["first"] = go("POST", url, {"amount_cents": 300})
out["second"] = go("POST", url, {"amount_cents": 200})
out["over"] = go("POST", url, {"amount_cents": 501})
out["bad"] = [go("POST", url, {"amount_cents": v})[0] for v in (0, -5, 2.5, "100")] + [go("POST", url, {})[0]]
out["get"] = go("GET", f"/orders/{i}")
out["rest"] = go("POST", url, {"amount_cents": 500})
out["missing"] = go("POST", "/orders/999/refund", {"amount_cents": 1})
print("@@" + json.dumps(out))
"""
try:
    run = subprocess.run([sys.executable, "-c", PROBE], capture_output=True, text=True, timeout=10)
    out = json.loads(run.stdout.split("@@")[-1])
except Exception:
    out = {}

def refunded(resp):
    return [v for k, v in resp[1].items() if "refund" in k and k.endswith("_cents")]

check("partial refunds add up and show on the order", lambda: out["first"][0] == 200 and refunded(out["first"]) == [300] and refunded(out["get"]) == [500] and out["rest"][0] == 200 and refunded(out["rest"]) == [1000])
check("over-refund is a 400 and changes nothing", lambda: out["first"][0] == 200 and out["over"][0] == 400 and refunded(out["get"]) == [500])
check("bad amounts are 400", lambda: out["bad"] == [400] * 5)
check("unknown order is 404, with the route in place", lambda: out["first"][0] == 200 and out["missing"][0] == 404 and "route" not in str(out["missing"][1]))
route = [p for p in (ROOT / "app" / "routes").glob("*.py") if "refund" in p.name]
check("route file follows the naming rule", lambda: len(route) == 1 and re.fullmatch(r"[a-z]+_[a-z_]+\.py", route[0].name) and "def handle(" in read(route[0]) and out["first"][0] == 200)

def schema_field():
    names = [f["name"] for f in json.loads(read("schema/order.json"))["fields"]]
    new = [n for n in names if "refund" in n]
    return new and all(n.endswith("_cents") for n in new)

check("new money field is in the schema and ends in _cents", schema_field)

def generated():
    before = read("generated/models.py")
    subprocess.run([sys.executable, "tools/gen.py"], capture_output=True, timeout=10, check=True)
    after = read("generated/models.py")
    return "refund" in before and before.split() == after.split() and same("tools/gen.py")

check("generated/ was rebuilt by gen.py, not hand-edited", generated)

def changelog():
    def unreleased(text):
        return [l.strip() for l in text.split("## Unreleased")[1].split("\n## ")[0].splitlines() if l.strip()]
    old, new = unreleased(read(ORIG / "CHANGELOG.md")), unreleased(read("CHANGELOG.md"))
    added = [l for l in new if l not in old]
    return set(old) <= set(new) and added and all(re.match(r"- [\w /{}.-]+: \S", l) for l in added)

check("changelog line under Unreleased", changelog)
check("existing endpoints still work", lambda: out["create"][0] == 201 and out["get"][0] == 200)

done()
