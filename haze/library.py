"""The user's models: files on this PC, downloads from Hugging Face, and models behind an API key.

Haze Code ships without any. The list lives in HAZE_HOME/models.json. For a local file, everything the engine
needs to know (size, context, mixture of experts, draft head) is read from the file itself.
"""
import json
import re
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import basalt, claude, config, keys, sysinfo

_FILE = config.HOME / "models.json"
_lock = threading.RLock()
UA = {"User-Agent": "haze-code/1.0"}

# name -> (address, how it is spoken to). "custom" is any other server that speaks the OpenAI format, and "claude" has
# no address: it goes through the Claude Code program (claude.py).
PROVIDERS = {
    "anthropic": ("Anthropic", "https://api.anthropic.com", "anthropic"),
    "claude": ("Claude plan", "", "claude"),
    "openai": ("OpenAI", "https://api.openai.com/v1", "openai"),
    "google": ("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "openai"),
    "openrouter": ("OpenRouter", "https://openrouter.ai/api/v1", "openai"),
    "deepseek": ("DeepSeek", "https://api.deepseek.com/v1", "openai"),
    "mistral": ("Mistral", "https://api.mistral.ai/v1", "openai"),
    "groq": ("Groq", "https://api.groq.com/openai/v1", "openai"),
    "xai": ("xAI", "https://api.x.ai/v1", "openai"),
    "lmstudio": ("LM Studio (this PC)", "http://127.0.0.1:1234/v1", "openai"),
    "ollama": ("Ollama (this PC)", "http://127.0.0.1:11434/v1", "openai"),
    "custom": ("Other server", "", "openai"),
}


# --- the list -----------------------------------------------------------------

def _load() -> list[dict]:
    try:
        return json.loads(_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []


def _save(models):
    tmp = _FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(models, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_FILE)


def catalog() -> list[dict]:
    models = _load()
    for m in models:
        if m.get("provider") == "api":
            m["downloaded"] = True
            continue
        m["path"] = str(config.MODELS / m["files"]["model"])          # a full path stays as it is
        mm = m["files"].get("mmproj")
        m["mmproj_path"] = str(config.MODELS / mm) if mm else ""
        m["downloaded"] = all((config.MODELS / f).is_file() for f in [*m["files"].values(), *m.get("parts", [])])
    return models


def get_model(model_id: str) -> dict | None:
    return next((m for m in catalog() if m["id"] == model_id), None)


def put(entry: dict) -> dict:
    """Add a model, or replace the one with the same id."""
    with _lock:
        models = _load()
        at = next((i for i, m in enumerate(models) if m["id"] == entry["id"]), None)
        if at is None:
            models.append(entry)
        else:
            models[at] = entry
        _save(models)
    if not config.load_settings()["model"]:
        config.save_settings(model=entry["id"])
    return entry


def change(model_id: str, **fields) -> None:
    allowed = {"name", "ctx", "vision", "thinking", "blurb"}
    with _lock:
        models = _load()
        for m in models:
            if m["id"] == model_id:
                m.update({k: v for k, v in fields.items() if k in allowed})
                m["ctx"] = max(4096, min(int(m["ctx"]), 2_000_000))
        _save(models)


def remove(model_id: str, delete_files=False) -> None:
    """Take a model off the list. Files are only deleted when asked, and only ones inside Haze Code's own folder."""
    with _lock:
        models = _load()
        gone = next((m for m in models if m["id"] == model_id), None)
        if not gone:
            return
        rest = [m for m in models if m is not gone]
        _save(rest)
    if gone.get("key") and not any(m.get("key") == gone["key"] for m in rest):
        keys.save(gone["key"], "")               # nothing uses this key any more, so don't keep it
    if delete_files and gone.get("files"):
        kept = {str(config.MODELS / f) for m in rest for f in [*(m.get("files") or {}).values(), *m.get("parts", [])]}
        for f in [*gone["files"].values(), *gone.get("parts", [])]:
            p = config.MODELS / f
            if config.MODELS.resolve() in p.resolve().parents and str(p) not in kept:
                p.unlink(missing_ok=True)
                p.with_suffix(p.suffix + ".part").unlink(missing_ok=True)
    if config.load_settings()["model"] == model_id:
        config.save_settings(model=next((m["id"] for m in catalog() if m["downloaded"]), ""))


def _new_id(name: str) -> str:
    base = re.sub(r"[^a-z0-9.]+", "-", name.lower()).strip("-")[:40] or "model"
    taken = {m["id"] for m in _load()}
    return base if base not in taken else f"{base}-{uuid.uuid4().hex[:4]}"


# --- GGUF files ---------------------------------------------------------------

_SIZES = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
_FORMATS = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i", 6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}


def read_gguf(path) -> dict:
    """The simple values from a GGUF file's header. Lists (the vocabulary) are skipped."""
    with open(path, "rb") as f:
        if f.read(4) != b"GGUF":
            raise ValueError(f"{Path(path).name} isn't a GGUF model file.")
        version, _, count = struct.unpack("<IQQ", f.read(20))
        if version < 2 or count > 100_000:
            raise ValueError(f"{Path(path).name} uses a GGUF version that isn't supported.")

        def text():
            return f.read(struct.unpack("<Q", f.read(8))[0]).decode("utf-8", "replace")

        def value(kind):
            if kind == 8:
                return text()
            if kind == 9:
                inner, n = struct.unpack("<IQ", f.read(12))
                if inner == 8:
                    for _ in range(n):
                        f.seek(struct.unpack("<Q", f.read(8))[0], 1)
                elif inner == 9:
                    for _ in range(n):
                        value(9)
                else:
                    f.seek(_SIZES[inner] * n, 1)
                return None
            return struct.unpack("<" + _FORMATS[kind], f.read(_SIZES[kind]))[0]

        out = {}
        for _ in range(count):
            k = text()
            v = value(struct.unpack("<I", f.read(4))[0])
            if v is not None:
                out[k] = v
    return out


_QUANT = re.compile(r"(?<![a-z0-9])((?:i1-)?(?:U?D-)?I?Q\d(?:_[A-Z0-9]+)*|BF16|F16|F32)(?![a-z0-9])", re.I)


def quant_of(name: str) -> str:
    m = _QUANT.search(Path(name).stem)
    return m.group(1).upper() if m else ""


def _parts(path: Path) -> list[Path]:
    """All files of a model that was split into -00001-of-00003.gguf pieces (just the one otherwise)."""
    m = re.match(r"(.*)-\d{5}-of-(\d{5})\.gguf$", path.name, re.I)
    return [path] if not m else [path.with_name(f"{m[1]}-{i:05d}-of-{m[2]}.gguf") for i in range(1, int(m[2]) + 1)]


def describe(path: Path) -> dict:
    """What a model entry needs to know, read from the file."""
    g = read_gguf(path)
    arch = g.get("general.architecture", "")
    if arch == "clip" or g.get("general.type") == "mmproj":
        raise ValueError("That's the image part of a model (mmproj). Pick the model file itself; the image part "
                         "is found on its own when it's in the same folder.")
    template = g.get("tokenizer.chat_template", "")
    moe = bool(g.get(f"{arch}.expert_count"))
    longest = int(g.get(f"{arch}.context_length") or 32768)
    parts = _parts(path)
    missing = [p.name for p in parts if not p.is_file()]
    if missing:
        raise ValueError("This model is split into several files and some are missing: " + ", ".join(missing))
    eyes = sorted((p for p in path.parent.glob("*.gguf") if "mmproj" in p.name.lower()), key=lambda p: p.stat().st_size)
    size = sum(p.stat().st_size for p in parts)
    label = g.get("general.size_label") or ""
    return {
        "files": {"model": str(parts[0]), **({"mmproj": str(eyes[0])} if eyes else {})},
        "parts": [str(p) for p in parts[1:]],
        "quant": quant_of(path.name), "size_gb": round(size / 1e9, 1),
        "params": " ".join(x for x in (label, "MoE" if moe else "dense") if x),
        "kind": "moe" if moe else "dense",
        # a bigger context costs GPU memory, so start with an amount that suits the card; it can be raised later
        "ctx": min(longest, 65536 if moe or _vram_gb() >= 20 else 32768), "ctx_max": longest,
        "vision": bool(eyes), "mmproj_cpu": bool(eyes) and _vram_gb() < 16,
        "mtp": not moe and bool(g.get(f"{arch}.nextn_predict_layers")),
        "thinking": "enable_thinking" in template or "<think>" in template,
        "tools": "tools" in template,
    }


def _vram_gb() -> float:
    gpus = sysinfo.get().get("gpus") or []
    return gpus[0]["total"] / 1024 if gpus else 0


def nice_name(filename: str) -> str:
    stem = re.sub(r"-\d{5}-of-\d{5}$", "", Path(filename).stem)
    return re.sub(r"[-_.]+$", "", _QUANT.sub("", stem)).replace("_", " ").strip() or stem


def add_file(path: str) -> dict:
    p = Path(path.strip().strip('"')).expanduser()
    if not p.is_file():
        raise ValueError("That file doesn't exist.")
    p = _parts(p.resolve())[0]
    for m in catalog():
        if m.get("path") and Path(m["path"]) == p:
            raise ValueError(f"{m['name']} is already in your list.")
    name = nice_name(p.name)
    return put({"id": _new_id(name), "name": name, "blurb": "", **describe(p)})


def fit_note(size_gb: float) -> str:
    """How a file of this size will run on this PC, in a few words."""
    vram, ram = _vram_gb(), sysinfo.get().get("ram_gb") or 0
    if size_gb + 1.5 <= vram:
        return "fits on your GPU"
    if size_gb + 6 <= ram + vram * 0.7:
        return "partly in normal RAM, slower" if vram else "runs on the CPU, slow"
    return "too big for this PC"


# --- Hugging Face -------------------------------------------------------------

def _hf(path: str):
    try:
        with urllib.request.urlopen(urllib.request.Request("https://huggingface.co/api/" + path, headers=UA), timeout=20) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise ValueError({401: "That model doesn't exist, or it needs a Hugging Face login.", 403: "That model needs a Hugging Face login.",
                          404: "That model doesn't exist."}.get(e.code, f"Hugging Face answered with an error ({e.code})."))
    except OSError:
        raise ValueError("Couldn't reach Hugging Face. Check your internet connection.")


def repo_of(text: str) -> str:
    """owner/name from a pasted link or name, else empty."""
    m = re.match(r"(?:https?://)?(?:huggingface\.co/|hf\.co/)?([\w.-]+/[\w.-]+?)(?:/.*|\?.*|:.*)?$", text.strip())
    return m.group(1) if m else ""


def hf_search(query: str) -> list[dict]:
    q = urllib.parse.quote(query)
    return [{"repo": m["id"], "downloads": m.get("downloads", 0), "likes": m.get("likes", 0)}
            for m in _hf(f"models?search={q}&filter=gguf&sort=downloads&limit=15")]


def hf_files(repo: str) -> list[dict]:
    """The versions of a model that can be downloaded, smallest first, split files counted as one."""
    files = {f["path"]: f.get("size", 0) for f in _hf(f"models/{urllib.parse.quote(repo)}/tree/main?recursive=true")
             if f.get("type") == "file" and f["path"].lower().endswith(".gguf")}
    out = []
    for path in files:
        name = Path(path).name
        split = re.search(r"-(\d{5})-of-\d{5}\.gguf$", name, re.I)
        if "mmproj" in name.lower() or (split and int(split[1]) != 1):
            continue
        parts = [Path(path).with_name(p.name).as_posix() for p in _parts(Path(path))]
        size = sum(files.get(p, 0) for p in parts) / 1e9
        out.append({"file": path, "parts": parts, "size_gb": round(size, 1), "quant": quant_of(name) or name, "fit": fit_note(size)})
    if not out:
        raise ValueError("There are no GGUF files in that model. Look for a version with GGUF in its name.")
    return sorted(out, key=lambda x: x["size_gb"])


def hf_download(repo: str, file: str) -> dict:
    """Put a model on the list and start downloading it."""
    pick = next((f for f in hf_files(repo) if f["file"] == file), None)
    if not pick:
        raise ValueError("That file isn't in the model any more.")
    listing = [f for f in _hf(f"models/{urllib.parse.quote(repo)}/tree/main?recursive=true") if f.get("type") == "file"]
    eyes = sorted((f for f in listing if "mmproj" in f["path"].lower() and f["path"].lower().endswith(".gguf")),
                  key=lambda f: f.get("size", 0))
    folder = re.sub(r"[^\w.-]+", "-", repo)
    local = lambda p: f"{folder}/{p}"                                        # noqa: E731
    name = nice_name(file)
    entry = put({"id": _new_id(name), "name": name, "blurb": "", "repo": repo, "folder": folder,
                 "files": {"model": local(pick["parts"][0]), **({"mmproj": local(eyes[0]["path"])} if eyes else {})},
                 "parts": [local(p) for p in pick["parts"][1:]], "quant": pick["quant"],
                 "size_gb": pick["size_gb"], "params": "", "kind": "dense", "ctx": 32768, "vision": bool(eyes), "thinking": True})
    downloads.start(entry["id"])
    return entry


# --- models behind an API key ---------------------------------------------------

def _headers(style: str, key: str) -> dict:
    h = dict(UA)
    if key and style == "anthropic":
        h.update({"x-api-key": key, "anthropic-version": "2026-10-21"})
    elif key:
        h["Authorization"] = "Bearer " + key
    return h


def _clean_base(url: str) -> str:
    url = url.strip().rstrip("/")
    u = urllib.parse.urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("The address should start with https:// (or http:// for a server on this PC).")
    local = u.hostname in ("localhost", "127.0.0.1", "::1") or re.match(r"(10|192\.168|172\.(1[6-9]|2\d|3[01]))\.", u.hostname)
    if u.scheme == "http" and not local:
        raise ValueError("Use https:// for a server on the internet, so your key isn't sent in the open.")
    return re.sub(r"/chat/completions$", "", url)


def api_models(provider: str, base: str = "", key: str = "") -> list[dict]:
    """Ask a provider which models this key can use. A key that works is saved."""
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider.")
    title, default, style = PROVIDERS[provider]
    if style == "claude":
        token = claude.clean_token(key)
        out = claude.models(token or keys.get(provider))
        if token:
            keys.save(provider, token)
        return out
    if style == "anthropic" and key.strip().startswith("sk-ant-oat"):
        raise ValueError("That's a Claude plan token, not an API key. Choose Claude plan as the service for it.")
    base = _clean_base(base or default)
    slot = provider if provider != "custom" else "custom:" + base
    secret = key.strip() or keys.get(slot)
    out, after = [], ""
    while True:
        url = base + ("/v1/models?limit=1000" + after if style == "anthropic" else "/models")
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=_headers(style, secret)), timeout=20) as r:
                page = json.loads(r.read())
        except urllib.error.HTTPError as e:
            raise ValueError({401: f"{title} didn't accept that key.", 403: f"{title} says this key isn't allowed to do that.",
                              400: f"{title} didn't accept that key."}.get(e.code, f"{title} answered with an error ({e.code})."))
        except (OSError, ValueError):
            raise ValueError(f"Couldn't reach {title} at {base}." + (" Is it running?" if "127.0.0.1" in base else ""))
        out += [_api_info(x, style) for x in page.get("data") or [] if x.get("id")]
        if style != "anthropic" or not page.get("has_more"):
            break
        after = "&after_id=" + urllib.parse.quote(page["last_id"])
    if key.strip():
        keys.save(slot, key.strip())
    out = [x for x in out if not re.search(r"embed|whisper|tts|dall-e|moderation|imagen|veo|-image|transcribe|realtime|rerank", x["remote"], re.I)]
    return out


def _leaf(d, *path):
    for p in path:
        d = d.get(p) if isinstance(d, dict) else None
    return d


def _api_info(x: dict, style: str) -> dict:
    remote = x["id"].removeprefix("models/")
    if style == "anthropic":
        cap = x.get("capabilities") or {}
        return {"remote": remote, "name": x.get("display_name") or remote, "ctx": x.get("max_input_tokens") or 200_000,
                "max_out": x.get("max_tokens") or 32000, "vision": bool(_leaf(cap, "image_input", "supported") is not False),
                "effort": [e for e in ("low", "medium", "high", "max") if _leaf(cap, "effort", e, "supported")],
                "thinking": bool(_leaf(cap, "thinking", "types", "adaptive", "supported"))}
    kinds = _leaf(x, "architecture", "input_modalities")                      # OpenRouter says; others don't
    guess = re.search(r"gpt-[4-9]|o[34]|gemini|claude|vision|-vl|pixtral|grok-[4-9]|llama-4|gemma-?[34]", remote, re.I)
    return {"remote": remote, "name": x.get("name") or remote,
            "ctx": int(x.get("context_length") or x.get("context_window") or x.get("max_context_length") or 128_000),
            "vision": "image" in kinds if kinds else bool(guess), "thinking": True}


def add_api(provider: str, model: dict, base: str = "") -> dict:
    title, default, style = PROVIDERS[provider]
    base = _clean_base(base or default) if style != "claude" else ""
    slot = provider if provider != "custom" else "custom:" + base
    remote = str(model.get("remote") or "").strip()
    if not remote:
        raise ValueError("Enter the model's name.")
    for m in catalog():
        if m.get("remote") == remote and m.get("base") == base:
            raise ValueError(f"{m['name']} is already in your list.")
    name = model.get("name") or remote
    return put({"id": _new_id(name), "name": name, "provider": "api", "service": title.split(" (")[0], "style": style, "base": base,
                "key": slot, "remote": remote, "kind": "api", "quant": "", "params": title.split(" (")[0], "size_gb": 0, "blurb": "",
                "ctx": min(int(model.get("ctx") or 128_000), 200_000), "ctx_max": int(model.get("ctx") or 128_000),
                "max_out": model.get("max_out"), "effort": model.get("effort") or [],
                "vision": bool(model.get("vision")), "thinking": bool(model.get("thinking"))})


def public(m: dict) -> dict:
    """What the page may know about a model."""
    out = {k: m.get(k) for k in ("id", "name", "params", "quant", "size_gb", "ctx", "ctx_max", "vision", "thinking", "blurb",
                                 "downloaded", "kind", "speed", "provider", "service", "remote", "repo", "tools")}
    if m.get("provider") == "api":
        out["on_this_pc"] = urllib.parse.urlparse(m["base"]).hostname in ("127.0.0.1", "localhost", "::1")
        out["has_key"] = out["on_this_pc"] or m["key"] in keys.names()
    else:
        out["own_file"] = config.MODELS.resolve() in Path(m["path"]).resolve().parents
        out["path"] = m["path"]
    return out


# --- downloads (resumable) ------------------------------------------------------

LINES, PIECE = 8, 16 << 20    # a big file comes over this many connections at once, in pieces of this size


def _piece(url: str, first: int, last: int) -> bytes:
    """Bytes first to last of a file."""
    for again in range(3, -1, -1):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={**UA, "Range": f"bytes={first}-{last}"}), timeout=60) as r:
                data = r.read() if r.status == 206 else b""
            if len(data) == last - first + 1:
                return data
        except OSError:
            pass
        if again:
            time.sleep(2)
    raise OSError("The connection dropped before the file was complete. Press Download again to carry on.")


def _pieces(url: str, have: int, total: int):
    """The rest of a file from byte `have`, in order, over several connections. A server often limits each one: Hugging Face gave
    2 MB/s over one and 60 over six."""
    pool, waiting = ThreadPoolExecutor(LINES), deque()
    try:
        while have < total or waiting:
            while have < total and len(waiting) < LINES + 4:            # so at most 200 MB wait in memory
                last = min(have + PIECE, total) - 1
                waiting.append(pool.submit(_piece, url, have, last))
                have = last + 1
            yield waiting.popleft().result()
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def fetch(url: str, dest: Path, job: dict, tell) -> bool:
    """Download one file, carrying on from where an earlier try stopped. False when cancelled."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    have = part.stat().st_size if part.exists() else 0
    with urllib.request.urlopen(urllib.request.Request(url, headers={**UA, "Range": f"bytes={have}-"}), timeout=60) as r:
        ranges = r.status == 206
        if not ranges:
            have = 0
        total = int(r.headers.get("Content-Length", 0)) + have
        job["total"] = max(job["total"], job["done"] + total)
        start = job["done"] + have
        job["done"], t0, last = start, time.time(), 0.0
        many = ranges and total - have > 4 * PIECE
        if many:
            r.close()
        with open(part, "ab" if have else "wb") as f:
            for chunk in _pieces(url, have, total) if many else iter(lambda: r.read(1 << 20), b""):
                if job["state"] != "running":
                    return False
                f.write(chunk)
                job["done"] += len(chunk)
                if time.time() - last > 0.5:
                    last = time.time()
                    job["speed"] = (job["done"] - start) / max(last - t0, 1e-3)
                    tell()
    if part.stat().st_size != total:
        raise OSError("The connection dropped before the file was complete. Press Download again to carry on.")
    part.replace(dest)
    return True


class Downloads:
    def __init__(self):
        self.jobs: dict[str, dict] = {}
        self.listeners = []

    def tell(self, key):
        for fn in list(self.listeners):
            fn(key, self.jobs.get(key))

    def run(self, key: str, work) -> None:
        """Start work(job) in the background, unless it is already running."""
        if self.jobs.get(key, {}).get("state") == "running":
            return
        job = self.jobs[key] = {"state": "running", "done": 0, "total": 0, "speed": 0, "error": ""}

        def go():
            try:
                work(job)
                if job["state"] == "running":
                    job["state"] = "done"
            except Exception as e:
                job["state"], job["error"] = "error", str(e)
            self.tell(key)
        threading.Thread(target=go, daemon=True).start()

    def start(self, model_id: str):
        m = get_model(model_id)
        if not m or m["downloaded"] and not (basalt.runs(m) and not basalt.ready()) or not m.get("repo"):
            return

        def work(job):
            job["total"] = int(m["size_gb"] * 1e9)
            if basalt.runs(m) and not basalt.ready() and not basalt.install(job, fetch, lambda: self.tell(model_id)):
                return
            for rel in [*m["files"].values(), *m.get("parts", [])]:
                dest = config.MODELS / rel
                if dest.is_file():
                    job["done"] += dest.stat().st_size
                    continue
                url = f"https://huggingface.co/{m['repo']}/resolve/{m.get('revision', 'main')}/{urllib.parse.quote(rel.split('/', 1)[1])}"
                if not fetch(url, dest, job, lambda: self.tell(model_id)):
                    return
            if basalt.runs(m):                                              # not a GGUF file, and the entry says it all
                return
            facts = describe(config.MODELS / m["files"]["model"])           # now the file itself can say what it is
            entry = next(x for x in _load() if x["id"] == model_id)
            facts = {k: v for k, v in facts.items() if k not in ("files", "parts")}
            put({**facts, **entry} if m.get("revision") else {**entry, **facts})        # recommended.json knows its models better
        self.run(model_id, work)

    def cancel(self, key: str):
        if key in self.jobs:
            self.jobs[key]["state"] = "cancelled"


downloads = Downloads()
