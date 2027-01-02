"""The second engine: Basalt, which runs Qwen4 35B 2 to 4 times faster than llama.cpp on NVIDIA's RTX 50 cards.

https://github.com/jesdga95/basalt. It only knows those cards (the "Blackwell" generation) and its own model files, which
end in .basalt, so the file decides which engine a model gets. It is installed when the first such model is downloaded:
the program itself, and a small Python environment of its own that uv sets up from Basalt's lock file.
"""
import hashlib
import json
import os
import shutil
import subprocess
import zipfile
from pathlib import Path

from . import config, sysinfo

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
VERSION = "v0.12.0"            # the release Haze Code was tested with
FILES = [                      # address and sha256
    (f"https://github.com/jesdga95/basalt/releases/download/{VERSION}/basalt-{VERSION}-windows-x64.zip",
     "80cb6ca543be672c2c8e9bbd63cfaf6680dfaf6cd9686bf8a2d43c2adaf626a8"),
    ("https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip",
     "4599e5fcab7f4eb1c1524c2ead0a95f825971b5d32015cdc22477193b4b7e27f"),
]
MODEL = {                      # offered under Settings, Models on PCs with such a card
    "id": "qwen4-35b-a3b-fast", "name": "Qwen4 35B-A3B Fast", "repo": "jesdga/Qwen4-35B-A3B-Basalt",
    "revision": "e986e975935d96b01f491dd9f9bf4ca9dce112d5", "files": {"model": "qwen4-35b-a3b-fast/Qwen4-35B-A3B-NVFP4.basalt"},
    "quant": "NVFP4", "params": "35B MoE, 3B active", "kind": "moe", "size_gb": 34.4, "ctx": 65536, "ctx_max": 262144,
    "vision": False, "thinking": True, "tools": True, "sampling": {"temperature": 0.6, "top_p": 0.95, "top_k": 20, "min_p": 0.0},
    "blurb": "The same model on Basalt, an engine made for RTX 50 cards. 2 to 4 times faster, but it takes longer to load.",
}
CHECKER = {                    # offered under Settings, Models, Stacks to who has the model above
    "id": "muse-glimmer-1.5-30b", "name": "Muse Glimmer 1.5 30B", "repo": "florian862-art/Muse-Glimmer-1.5-30B-STQ-Basalt",
    "revision": "22c14a8dfce4b619308b1623782a3b3e0906342d",
    "files": {"model": "muse-glimmer-1.5-30b/Muse-Glimmer-1.5-30B-STQ-2.50bpw-Attn3.00.basalt"},
    "quant": "STQ 2.5-bit", "params": "30B dense", "kind": "dense", "size_gb": 13.3, "ctx": 65536, "ctx_max": 131072,
    "vision": False, "thinking": True, "tools": True, "sampling": {},
    "basalt": {"spec": 0, "vram-reserve-mib": 600},           # without its draft model, or it doesn't fit on 12 GB
    "blurb": "A strong coder that is slower than Qwen4. Made to check another model's work in a stack.",
}
FOLDER = config.HOME / f"basalt-{VERSION}"
EXE = FOLDER / "bin" / ("basalt.exe" if os.name == "nt" else "basalt")
DONE = FOLDER / "installed"    # written last, so a half-finished install is never used


def runs(m: dict | None) -> bool:
    """Is this a model for Basalt?"""
    return str(((m or {}).get("files") or {}).get("model", "")).endswith(".basalt")


def supported() -> bool:
    gpus = sysinfo.get().get("gpus")
    try:
        return bool(gpus) and float(gpus[0]["cc"]) >= 12
    except ValueError:
        return False


def ready() -> bool:
    return DONE.is_file() and EXE.is_file()


def install(job: dict, fetch, tell) -> bool:
    """False when cancelled. `fetch` is library.fetch."""
    for url, digest in FILES:
        dest = config.HOME / "dl" / url.rsplit("/", 1)[1]
        if not fetch(url, dest, job, tell):
            return False
        with open(dest, "rb") as f:
            good = hashlib.file_digest(f, "sha256").hexdigest() == digest
        if not good:
            dest.unlink()
            raise OSError("The download was damaged. Try again.")
        unpack(dest, FOLDER)
        dest.unlink()
    env = {**os.environ, "UV_CACHE_DIR": str(FOLDER / "cache"), "UV_PYTHON_INSTALL_DIR": str(FOLDER / "python"), "UV_NO_PROGRESS": "1"}
    env.pop("VIRTUAL_ENV", None)
    uv = next(FOLDER.rglob("uv.exe" if os.name == "nt" else "uv"))
    r = subprocess.run([str(uv), "sync", "--frozen", "--managed-python"], cwd=FOLDER, env=env, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", creationflags=NO_WINDOW, timeout=900)
    if r.returncode:
        raise OSError("Basalt's Python environment couldn't be set up: " + (r.stderr or r.stdout).strip()[-400:])
    shutil.rmtree(FOLDER / "cache", ignore_errors=True)
    DONE.write_text(VERSION, encoding="utf-8")
    for old in config.HOME.glob("basalt-v*"):
        if old != FOLDER:
            shutil.rmtree(old, ignore_errors=True)
    return True


def unpack(archive: Path, folder: Path) -> None:
    """Unzip, leaving out the single folder everything may be wrapped in."""
    with zipfile.ZipFile(archive) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        tops = {n.split("/", 1)[0] for n in names}
        cut = len(tops.pop()) + 1 if len(tops) == 1 and all("/" in n for n in names) else 0
        for n in names:
            dest = (folder / n[cut:]).resolve()
            if folder.resolve() not in dest.parents:
                raise OSError("The download contains a file that doesn't belong there.")
            dest.parent.mkdir(parents=True, exist_ok=True)
            with z.open(n) as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)


def command(m: dict, port: int, key: str, spare_mib: int, slots: int = 2) -> list[str]:
    """What starts the server. Its settings go into a file, except the key, which it only takes here."""
    conf = {"version": 2, "server": {"port": port}, "models": [{
        "model": m["path"], "alias": "haze", "gpu": 0, "kv": "int8", "max-context": m["ctx"], "max-running": slots,
        "vram-reserve-mib": spare_mib, **m.get("basalt", {})}]}
    f = config.CACHE / f"basalt-{port}.json"
    f.write_text(json.dumps(conf, indent=1), encoding="utf-8")
    return [str(EXE), "serve", "--config", str(f), "--api-key", key]


def environment() -> dict:
    """cuBLAS comes with llama.cpp's download, so it doesn't have to be fetched twice."""
    return {**os.environ, "PATH": str(config.BIN) + os.pathsep + os.environ.get("PATH", ""), "NO_COLOR": "1"}


def request(body: dict) -> dict:
    """llama-server's request, as Basalt wants it."""
    for k in ("id_slot", "cache_prompt"):           # it finds the conversation by itself
        body.pop(k, None)
    return {"model": "haze", **body}
