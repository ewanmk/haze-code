"""Web search and page fetching reduced to readable text.

Search covers the whole web, with no key or account. Parallel and You.com run free search endpoints meant
for personal agents. Both are asked at the same time and their results merged: a page that both rank high comes
first. DuckDuckGo's HTML page is next. A source that refuses (rate limit, human check) is left alone for a while.
Only when all of them refuse does Haze Code fall back to the open APIs of Stack Overflow, MDN, GitHub and
Wikipedia, and it tells the model so.
"""
import gzip
import html
import ipaddress
import json
import math
import re
import socket
import time
import urllib.parse
import urllib.request
import uuid
import zlib
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import date, timedelta
from html.parser import HTMLParser

from . import config

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/140.0 Safari/537.36")
MAX_BYTES = 4_000_000


def _check(url: str):
    """Haze Code's own page holds the key to its controls, so nothing the model reads may come from there."""
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https"):
        raise ValueError("only http and https addresses can be opened")
    if (u.port or 80) in range(config.PORT, config.PORT + 3) and not _public(u.hostname):
        raise ValueError("that is Haze Code itself")


def _public(host: str) -> bool:
    try:
        return all(ipaddress.ip_address(x[4][0].split("%")[0]).is_global for x in socket.getaddrinfo(host, None))
    except (OSError, ValueError, TypeError):
        return False


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _check(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_Redirects)


def http_get(url: str, timeout=25, accept="text/html,*/*;q=0.8") -> tuple[bytes, str, str]:
    _check(url)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept,
                                               "Accept-Language": "en-US,en;q=0.8",
                                               "Accept-Encoding": "gzip, deflate"})
    with _opener.open(req, timeout=timeout) as r:
        raw = r.read(MAX_BYTES)
        enc = (r.headers.get("Content-Encoding") or "").lower()
        if enc == "gzip":
            raw = gzip.decompress(raw)
        elif enc == "deflate":
            raw = zlib.decompress(raw)
        return raw, r.headers.get("Content-Type", ""), r.geturl()


def _decode(raw: bytes, ctype: str) -> str:
    m = re.search(r"charset=([\w-]+)", ctype or "")
    for enc in ([m.group(1)] if m else []) + ["utf-8", "latin-1"]:
        try:
            return raw.decode(enc)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", "replace")


# --- search -------------------------------------------------------------------

class Refused(Exception):
    """The source answered, but won't search right now."""


_resting: dict[str, float] = {}         # source name -> when it may be asked again
_SESSION = uuid.uuid4().hex             # Parallel counts its free limit per session; random, says nothing about the user


RECENT = {"day": 1, "week": 7, "month": 31, "year": 366}
_FILLER = set("a an and are as at be by can do does for from how i in is it its me my of on or should show tell than that the "
              "their there these this to was we were what when where which who why will with would you your about best way".split())


def _keywords(query: str) -> str:
    """The query as search keywords: without the small words, six at most."""
    words = [w for w in re.findall(r"[^\s,;?!\"()]+", query) if w.lower() not in _FILLER]
    return " ".join(words[:6]) or query


def search(query: str, n=8, also=(), recent="", site="") -> tuple[list[dict], bool]:
    """(results, limited). limited means only the open APIs were asked, not the whole web."""
    site = re.sub(r"^https?://|/.*$", "", site.strip())
    ask = {"query": query, "keywords": list(dict.fromkeys([_keywords(query), *also])), "recent": recent, "site": site, "n": n}
    lists, answered = [], False
    pool = ThreadPoolExecutor(len(BEST))
    asked = [pool.submit(_try, *s, ask) for s in BEST]
    if any(f.result() for f in wait(asked, return_when=FIRST_COMPLETED).done):
        wait(asked, 3)                  # one has answered: the other gets three more seconds
    else:
        wait(asked)
    pool.shutdown(wait=False)
    for f in asked:
        found = f.result() if f.done() else None
        answered |= found is not None
        lists.append(found or [])
    if not any(lists):
        found = _try("DuckDuckGo", _duckduckgo, 600, ask)
        answered |= found is not None
        lists.append(found or [])
    out = _merge(lists, query, n)
    return (out, False) if out or answered else (_open_apis(query), True)


def _try(name, source, rest, ask) -> list | None:
    """The source's results, or None when it wouldn't answer (then it gets a break)."""
    if time.time() < _resting.get(name, 0):
        return None
    try:
        return source(ask)
    except Exception:                   # refused, offline or changed its format
        _resting[name] = time.time() + rest
        return None


def _same_page(url: str) -> str:
    u = urllib.parse.urlparse(url)
    query = "&".join(q for q in u.query.split("&") if q and not re.match(r"utm_|ref=|spm=|gclid|fbclid", q))
    return (u.hostname or "").removeprefix("www.") + u.path.rstrip("/").lower() + ("?" + query if query else "")


def _merge(lists: list[list[dict]], query: str, n: int) -> list[dict]:
    """One list out of several: each source's rank counts, and a page both of them found moves up."""
    pages, per_site = {}, {}
    for found in lists:
        for rank, r in enumerate(found):
            p = pages.setdefault(_same_page(r["url"]), {**r, "score": 0, "texts": []})
            p["score"] += 1 / (rank + 4)
            p["texts"] += r["texts"]
            p["date"] = p.get("date") or r.get("date")
    out = []
    for p in sorted(pages.values(), key=lambda p: -p["score"]):
        host = urllib.parse.urlparse(p["url"]).hostname
        per_site[host] = per_site.get(host, 0) + 1
        if per_site[host] <= 3 or len(pages) <= n:         # one website shouldn't fill the whole list
            out.append({"title": p["title"][:140], "url": p["url"], "date": (p.get("date") or "")[:10], "snippet": _snippet(p["texts"], query)})
    return out[:n]


def _ask_agent_endpoint(url: str, tool: str, args: dict, timeout=15) -> dict:
    """One tool call to a hosted MCP server; returns the tool's own JSON."""
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}}
    req = urllib.request.Request(url, json.dumps(body).encode(), {
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream",
        "User-Agent": "haze-code/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        text = r.read(MAX_BYTES).decode("utf-8", "replace")
    if not text.lstrip().startswith("{"):              # the same JSON, sent as an event stream
        text = [line[5:] for line in text.split("\n") if line.startswith("data:")][-1]
    reply = json.loads(text)
    result = reply.get("result") or {}
    if "error" in reply or result.get("isError"):
        raise Refused(str(reply)[:200])
    return result.get("structuredContent") or json.loads(result["content"][0]["text"])


PARALLEL = "https://search.parallel.ai/mcp"


def _parallel(ask: dict) -> list[dict]:
    query, wanted = ask["query"], ask["query"]
    if ask["recent"]:
        wanted += f". Only pages published after {date.today() - timedelta(RECENT[ask['recent']])}."
    if ask["site"]:
        wanted += f" Only from {ask['site']}."
    queries = [k + (f" site:{ask['site']}" if ask["site"] else "") for k in ask["keywords"]][:4]
    found = _ask_agent_endpoint(PARALLEL, "web_search", {"objective": wanted, "search_queries": queries, "session_id": _SESSION})["results"]
    if query.isascii():             # it mixes in pages the user can't read, such as Japanese ones for English words
        found = [x for x in found if not re.search(r"[\u0400-\u04ff\u0600-\u06ff\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7af]",
                                                   x.get("title") or "")]
    if ask["recent"]:
        oldest = str(date.today() - timedelta(RECENT[ask["recent"]]))
        found = [x for x in found if (x.get("publish_date") or "9")[:10] >= oldest]
    if ask["site"]:
        found = [x for x in found if (urllib.parse.urlparse(x["url"]).hostname or "").endswith(ask["site"])]
    return [_result(x, x.get("excerpts"), x.get("publish_date")) for x in found]


def _you(ask: dict) -> list[dict]:
    args = {"query": (ask["query"] + (f" site:{ask['site']}" if ask["site"] else ""))[:400], "count": ask["n"] + 2}
    if ask["recent"]:
        args["freshness"] = ask["recent"]
    found = _ask_agent_endpoint("https://api.you.com/mcp/free", "you-search", args)
    return [_result(x, x.get("snippets") or [x.get("description") or ""], x.get("page_age"))
            for x in (found.get("results") or {}).get("web", [])]


def _result(x: dict, texts, day) -> dict:
    return {"title": _strip(x.get("title") or x["url"]), "url": x["url"], "texts": list(texts or []), "date": day or ""}


def _snippet(excerpts, query: str, size=480) -> str:
    """The stretch of the excerpts that mentions the most query words, so the model gets the useful part."""
    text = _strip(re.sub(r"[|#*]+|-{3,}|!?\[([^\]]*)\]\([^)]*\)", r" \1", " ".join(excerpts or [])))
    terms = set(re.findall(r"\w{3,}", query.lower())) - _FILLER
    starts = [0] + [m.end() for m in re.finditer(r"[.!?:] ", text[:9000])]
    best = max(starts, key=lambda i: (sum(t in text[i:i + size].lower() for t in terms), -i))
    return text[best:best + size]


def _open_apis(query: str) -> list[dict]:
    q = urllib.parse.quote(query)

    def ask(url, pick):
        try:
            return [pick(x) for x in _items(json.loads(http_get(url, 12, "application/json")[0]))][:2]
        except Exception:
            return []          # one source being down shouldn't hide the others

    def _items(d):
        return d.get("items") or d.get("documents") or (d.get("query") or {}).get("search") or []

    sources = [
        (f"https://api.stackexchange.com/2.3/search/advanced?order=desc&sort=relevance&site=stackoverflow&q={q}",
         lambda x: (x["title"], x["link"], f"Stack Overflow, {x['answer_count']} answers, score {x['score']}")),
        (f"https://developer.mozilla.org/api/v1/search?locale=en-US&q={q}",
         lambda x: (x["title"], "https://developer.mozilla.org" + x["mdn_url"], x["summary"])),
        (f"https://api.github.com/search/repositories?per_page=2&q={q}",
         lambda x: (x["full_name"], x["html_url"], f"GitHub, {x['stargazers_count']} stars. {x['description'] or ''}")),
        (f"https://en.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=2&srsearch={q}",
         lambda x: (x["title"], "https://en.wikipedia.org/wiki/" + urllib.parse.quote(x["title"].replace(" ", "_")),
                    "Wikipedia. " + x["snippet"])),
    ]
    with ThreadPoolExecutor(len(sources)) as pool:
        found = pool.map(lambda s: ask(*s), sources)
    return [{"title": _strip(t), "url": u, "snippet": _strip(s)[:480]} for group in found for t, u, s in group]


def _duckduckgo(ask: dict) -> list[dict]:
    q = ask["query"] + (f" site:{ask['site']}" if ask["site"] else "")
    data = urllib.parse.urlencode({"q": q, "kl": "us-en", "df": ask["recent"][:1]}).encode()
    req = urllib.request.Request("https://html.duckduckgo.com/html/", data=data,
                                 headers={"User-Agent": "haze-code/1.0", "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=20) as r:
        page = r.read().decode("utf-8", "replace")
    if "anomaly-modal" in page:
        raise Refused("DuckDuckGo wants a human check")
    results = []
    blocks = re.split(r'<div class="result results_links', page)[1:]
    for b in blocks:
        a = re.search(r'class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', b, re.S)
        if not a:
            continue
        href = html.unescape(a.group(1))
        q = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
        if "uddg" in q:
            href = q["uddg"][0]
        if "duckduckgo.com/y.js" in href:   # ads
            continue
        snip = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', b, re.S)
        results.append(_result({"title": a.group(2), "url": href}, [snip.group(1)] if snip else [], ""))
        if len(results) >= ask["n"]:
            break
    return results


# asked together: (name, search function, seconds to leave it alone after it refuses)
BEST = [("Parallel", _parallel, 30), ("You.com", _you, 120)]


def _strip(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()


# --- html -> text -----------------------------------------------------------------

class _Text(HTMLParser):
    NOISE = {"script", "style", "noscript", "svg", "template", "iframe"}
    CHROME = {"nav", "footer", "header", "form", "aside", "dialog"}          # around the content, not part of it
    BLOCK = {"p", "div", "section", "article", "main", "br", "tr", "table", "ul", "ol", "dl", "dd", "dt",
             "blockquote", "figure", "figcaption", "details", "summary"}

    def __init__(self, skip):
        super().__init__(convert_charrefs=True)
        self.SKIP, self.out, self.skip, self.pre, self.title, self._in_title = skip, [], 0, 0, "", False
        self.main, self.kept = 0, []              # how deep inside <main> or <article>, and the pieces found there
        self.links, self._href, self._label = [], "", []

    def put(self, text):
        self.out.append(text)
        if self.main:
            self.kept.append(text)

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag == "title" and not self.title:
            self._in_title = True
        if tag in ("main", "article"):
            self.main += 1
        if self.skip:
            return
        if tag in ("h1", "h2", "h3", "h4"):
            self.put("\n\n" + "#" * int(tag[1]) + " ")
        elif tag == "li":
            self.put("\n- ")
        elif tag == "pre":
            self.pre += 1
            self.put("\n```\n")
        elif tag == "code" and not self.pre:
            self.put("`")
        elif tag in ("td", "th"):
            self.put(" | ")
        elif tag == "a":
            self._href, self._label = dict(attrs).get("href") or "", []
        elif tag in self.BLOCK:
            self.put("\n")

    def handle_endtag(self, tag):
        if tag in ("main", "article"):
            self.main = max(0, self.main - 1)
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
            return
        if tag == "title":
            self._in_title = False
        if self.skip:
            return
        if tag == "pre":
            self.pre = max(0, self.pre - 1)
            self.put("\n```\n")
        elif tag == "code" and not self.pre:
            self.put("`")
        elif tag == "a" and self._href:
            self.links.append((re.sub(r"\s+", " ", "".join(self._label)).strip(), self._href))
            self._href = ""
        elif tag in ("h1", "h2", "h3", "h4") or tag in self.BLOCK:
            self.put("\n")

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self.skip or self._in_title:
            return
        if self._href:
            self._label.append(data)
        self.put(data if self.pre else re.sub(r"\s+", " ", data))


def _tidy(pieces) -> str:
    text = re.sub(r"[ \t]+\n", "\n", "".join(pieces))
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def html_to_text(page: str) -> tuple[str, str, list]:
    """(title, text, links). Just the main part of the page, when it can be told apart."""
    p = text = None
    for skip in (_Text.NOISE | _Text.CHROME, _Text.NOISE):
        p = _Text(skip)
        try:
            p.feed(page)
        except Exception:
            pass
        text, main = _tidy(p.out), _tidy(p.kept)
        if len(main) > 500 and len(main) > len(text) * 0.25:
            text = main
        if len(text) >= 200:            # else the page keeps its content in a form or header: take everything
            break
    return p.title.strip(), text, p.links


def fetch_text(url: str) -> dict:
    raw, ctype, final = http_get(url)
    if ctype.startswith("image/") and "svg" not in ctype:
        return {"kind": "image", "bytes": raw, "ctype": ctype, "url": final}
    links = []
    if raw.startswith(b"%PDF"):
        title, text = _read_elsewhere(final) or ("", "")
        if not text:
            raise ValueError("this PDF couldn't be read")
    else:
        page = _decode(raw, ctype)
        if "html" in ctype or page.lstrip()[:200].lower().startswith(("<!doctype", "<html")):
            title, text, links = html_to_text(page)
            if len(text) < 200:         # built by JavaScript
                title, text = _read_elsewhere(final) or (title, text)
        else:
            title, text = "", page
    links = [(t[:80], urllib.parse.urljoin(final, u)) for t, u in links if len(t) > 2 and not u.startswith(("#", "javascript:", "mailto:"))]
    return {"kind": "text", "title": title, "text": text, "url": final, "ctype": ctype, "links": links}


def _read_elsewhere(url: str) -> tuple[str, str] | None:
    """Text of a public PDF or JavaScript page, from the same service the search uses. Never for addresses on
    the user's own network, whose names are nobody else's business."""
    if not _public(urllib.parse.urlparse(url).hostname):
        return None
    try:
        x = _ask_agent_endpoint(PARALLEL, "web_fetch", {"urls": [url], "full_content": True, "session_id": _SESSION}, 45)["results"][0]
        text = x.get("full_content") or "\n\n".join(x.get("excerpts") or [])
        return (x.get("title") or "", text) if text else None
    except Exception:
        return None


# --- focus: keep only the passages that match what the agent is looking for ---------

def focus_chunks(text: str, focus: str, budget: int) -> str:
    terms = _terms(focus)
    if not terms:
        return text[:budget]
    paras = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    # merge tiny paragraphs so code blocks and their captions stay together
    chunks, cur = [], ""
    for p in paras:
        if len(cur) + len(p) < 700:
            cur = (cur + "\n\n" + p) if cur else p
        else:
            if cur:
                chunks.append(cur)
            cur = p
    if cur:
        chunks.append(cur)
    lows = [c.lower() for c in chunks]
    # a word that is on every part of the page says nothing about which part is the right one
    weight = {t: math.log(1 + len(chunks) / (1 + sum(t in low for low in lows))) for t in terms}
    scored = []
    for i, low in enumerate(lows):
        score = sum(w * (min(low.count(t), 4) + 3 * (t in low[:120])) for t, w in weight.items() if t in low)
        if score:
            scored.append((score * (1 + sum(t in low for t in terms)), i))
    if not scored:
        return ""
    keep, used = set(), 0
    for score, i in sorted(scored, reverse=True):
        if used + len(chunks[i]) > budget:
            continue
        keep.add(i)
        used += len(chunks[i])
    return "\n\n[...]\n\n".join(chunks[i] for i in sorted(keep))


def find_text(text: str, what: str, budget: int, page: int) -> tuple[int, str]:
    """(how often `what` is in the text, each place with the lines around it). `page` is the page size, to say where each one is."""
    lines, at, hits, blocks = text.split("\n"), 0, 0, []
    rx = re.compile(r"\s+".join(map(re.escape, what.split())) or r"(?!)", re.I)
    full = [(i, l) for i, l in enumerate(lines) if l.strip()]
    starts = [0]
    for l in lines:
        starts.append(starts[-1] + len(l) + 1)
    for n, (i, line) in enumerate(full):
        found = list(rx.finditer(line))
        if not found:
            continue
        hits += len(found)
        a, b = max(0, found[0].start() - 400), found[-1].end() + 400
        blocks.append((n, starts[i] + found[0].start(), ("..." if a else "") + line[a:min(b, a + 1500)] + ("..." if b < len(line) else "")))
    out, last = [], -9
    for n, where, line in blocks:
        near = lambda k: full[k][1][:200] + ("..." if len(full[k][1]) > 200 else "") if 0 <= k < len(full) else ""       # noqa: E731
        fresh = n > last + 1
        piece = (f"\n[page {where // page + 1}]\n{near(n - 1)}\n" if fresh else "") + line + "\n"
        after = "" if any(m == n + 1 for m, _, _ in blocks) else near(n + 1) + "\n"
        if at + len(piece) + len(after) > budget:
            out.append(f"\n[... more places further down, from page {where // page + 1} on]")
            break
        out.append(piece + after)
        at, last = at + len(piece) + len(after), n
    return hits, "".join(out).strip()


def _terms(focus: str) -> set[str]:
    """Words to look for, without endings, so "installing" also finds "install"."""
    return {re.sub(r"(ing|ed|es|s)$", "", w) if len(w) > 5 else w for w in re.findall(r"[^\W_]{3,}|\w+_\w+", focus.lower())
            if w not in _FILLER}


def pick_links(links: list, focus: str, n=8) -> list:
    """The page's links that fit what the model is looking for."""
    terms, seen, out = _terms(focus), set(), []
    for text, url in links:
        hits = sum(t in (text + " " + url).lower() for t in terms)
        if hits and url not in seen:
            seen.add(url)
            out.append((hits, text, url))
    return [(t, u) for _, t, u in sorted(out, key=lambda x: -x[0])[:n]]
