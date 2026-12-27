"""Rebuild haze/data/references.json.

The UI sources are curated by hand below. The effects tree is scraped from the
What the Frontend effects dictionary (name + one-line definition per effect), so the
agent can browse it offline and only fetches a full recipe when it picks one.

    python scripts/build_references.py
"""
import html
import json
import re
import sys
import urllib.request
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "haze" / "data" / "references.json"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/140.0 Safari/537.36"

UI = {
    "title": "UI design references: real screens, flows, components, visual style",
    "choose": ("Need a whole screen from a real web/SaaS product -> ui/web-screens. "
               "A multi-step mobile or web flow -> ui/app-flows. "
               "Variations of one component -> ui/components. "
               "Mood, color, type or illustration style -> ui/visual-style."),
    "entries": {
        "web-screens": {
            "site": "Refero", "url": "https://refero.design/",
            "has": "Tens of thousands of screenshots from shipped web and iOS products, tagged by page type, UI element and user flow.",
            "best_for": "How real products lay out a specific screen: pricing, settings, onboarding, dashboards, tables, empty states, auth, checkout.",
            "lookup": "web_search('site:refero.design <screen or pattern>'), or give the user the link to browse.",
            "access": "JavaScript-only app: web_fetch on it returns almost nothing. Do not invent what it shows.",
        },
        "app-flows": {
            "site": "Mobbin", "url": "https://mobbin.com/",
            "has": "600,000+ screens from shipped iOS, Android and web apps, organised as apps, screens, flows, UI elements and animations.",
            "best_for": "Multi-step flows (sign-up, onboarding, checkout, paywalls, KYC, settings) and how a named app solves them.",
            "lookup": "web_search('site:mobbin.com <app or flow>') for public pages; otherwise give the user the link.",
            "access": "Most content needs a free login (an MCP server exists on paid plans). Treat fetched pages as partial.",
        },
        "components": {
            "site": "Collect UI", "url": "https://collectui.com/",
            "has": "Daily UI challenge shots grouped by topic, one component or screen type per page.",
            "best_for": "Quick visual variations of a single component: sign up, login, calculator, checkout, music player, settings, 404, pricing.",
            "lookup": "Topic pages are https://collectui.com/challenges/<topic> (e.g. /challenges/sign-up, /challenges/calculator).",
            "access": "Shots are designer concepts, not shipped products. Images load via JavaScript, so web_fetch returns little.",
        },
        "visual-style": {
            "site": "Dribbble", "url": "https://dribbble.com/tags/ui",
            "has": "Designer concept shots tagged by topic and style.",
            "best_for": "Mood boards: color palettes, typography pairings, illustration and icon style, aesthetic direction.",
            "lookup": "Tag pages https://dribbble.com/tags/<tag> (ui, dashboard, landing-page, mobile-app); search https://dribbble.com/search/<query>.",
            "access": "Blocks automated fetches (HTTP 202). Give the user the link. Shots are often unbuildable; borrow style, not layout.",
        },
    },
}

GROUP_SLUGS = {
    "Text & Typography": "text", "Scroll": "scroll", "Cursor & Pointer": "cursor",
    "3D & WebGL": "3d-webgl", "Page & Layout": "page-layout", "Hover & Micro-interactions": "hover-micro",
    "Loading & State": "loading-state", "Background & Atmosphere": "background", "Video & Media": "video-media",
}


def scrape_effects() -> dict:
    req = urllib.request.Request("https://www.whatthefrontend.com/effects/", headers={"User-Agent": UA})
    page = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    groups = {}
    parts = re.split(r"<h2[^>]*>", page)[1:]
    for part in parts:
        head = html.unescape(re.sub(r"<[^>]+>", "", part.split("</h2>", 1)[0])).strip()
        m = re.match(r"(.+?)\s+—\s+(\d+)$", head)
        if not m:
            continue
        name = m.group(1)
        items = {}
        for slug, ename, sub in re.findall(
                r'<a class="row" href="/effects/([^/"]+)/">\s*<span class="row-name">(.*?)</span>\s*'
                r'<span class="row-sub">(.*?)</span>', part, re.S):
            items[slug] = {"name": html.unescape(ename).strip(), "what": html.unescape(sub).strip()}
        groups[GROUP_SLUGS.get(name, re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"))] = {
            "title": name, "items": items}
    return groups


def main():
    groups = scrape_effects()
    total = sum(len(g["items"]) for g in groups.values())
    if total < 50:
        sys.exit(f"only scraped {total} effects; page layout changed?")
    data = {
        "ui": UI,
        "effects": {
            "title": f"Named web animation & interaction effects with build recipes ({total}, whatthefrontend.com)",
            "site": "https://www.whatthefrontend.com/effects/",
            "reverse_lookup": "https://www.whatthefrontend.com/whats-that-effect-called/",
            "groups": groups,
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {OUT} ({len(groups)} effect groups, {total} effects)")


if __name__ == "__main__":
    main()
