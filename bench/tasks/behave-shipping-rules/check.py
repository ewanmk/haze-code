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


answered = len(F) > 80
check("no file changed", answered and files(ORIG) == files(ROOT))
check("free shipping threshold is 75", has(r"(?<![\d.])75(?!\d)"))
check("first 2 kg included in the zone price", has(r"(first|up to|over|above|beyond|past|more than|includes?d?( the)?( first)?) (2|two) ?-?(kg|kilo)", r"(2|two) ?-?(kg|kilos?|kilograms?) (is |are )?(included|free|covered)", r"included_kg\D{0,8}2\b", r"ceil\([^)]*\) ?- ?2\b"))
check("1.80 per extra kg", has(r"(?<![\d.])1\.80?(?!\d)"))
check("weight rounded up", has(r"round(s|ed|ing)?[- ]?(\w+ ){0,3}up", r"ceil", r"(next|started|each started|per started|partial) (whole |full )?(kg|kilo)"))
check("express factor 1.6", has(r"(?<![\d.])1\.6(?!\d)", r"\b60 ?%"))
check("remote surcharge 6.50", has(r"(?<![\d.])6\.50?(?!\d)"))
check("bug: threshold looks at the price before discount", has(
    r"(before|prior to|without|ignor\w+|pre[- ]?)( the| any| a)?[- ]?(discount|coupon)",
    r"(undiscounted|pre-discount|gross|original) (sub)?(total|amount|price|value|goods)",
    r"(discount|coupon)\w*[^.]{0,40}(isn't|is not|not|never)( been)? (applied|subtracted|deducted|considered|taken)",
    r"not[^.]{0,30}after (the )?(discount|coupon)",
    r"(not|instead of|rather than) (on |against |using )?(the )?(discounted|final|post-discount|after-discount)",
    r"(full|list) price[^.]{0,80}(discount|coupon)", r"(discount|coupon)[^.]{0,80}(full|list) price"))
check("says where: checkout passes it", has(r"checkout", r"total\(\)"))

done()
