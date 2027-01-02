"""Measure real speed of a model under different llama-server or Basalt flags.

    python scripts/bench.py <model-id>                      current Haze Code settings
    python scripts/bench.py <model-id> "--flag a" "--flag b"  extra flags, one run each

Each run reports prompt speed on a ~2k-token prompt and generation speed over three
different replies, because the first reply after loading is usually the slowest. The last figure plays a
short agent run and shows how many tokens each step had to read (about 300 are new).
A leading "!" on a variant drops Haze Code's own tuning, leaving only model and context.
"""
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from haze import basalt, config, engine, library, sysinfo  # noqa: E402

PORT = 7899
SOURCE = (config.PROJECT / "haze" / "tools.py").read_text(encoding="utf-8")[:7000]
ASKS = ["Write a Python LRU cache class with tests.",
        "Write a JavaScript debounce and throttle, with comments.",
        "Explain how a B-tree insert works, step by step."]


def reread(steps=4):
    """Tokens read again per agent step beyond the new ones. High means the prompt cache isn't holding.

    Plays an agent run the way Haze Code does: the model thinks, its thinking is dropped, a tool result is added.
    """
    chat = [{"role": "user", "content": SOURCE + "\n\nReview this file with me, one part at a time. Be brief."}]
    extra = []
    for i in range(steps):
        body = post(chat, 120, think=True, full=True)
        t = body["timings"]
        if i:
            extra.append(t["prompt_n"])
        chat += [{"role": "assistant", "content": (body["choices"][0]["message"].get("content") or "Next part.")},
                 {"role": "user", "content": SOURCE[i * 900:(i + 1) * 900] + "\nAnd this part?"}]
    return f"{'/'.join(map(str, extra))} of {t['prompt_n'] + t['cache_n']}"


def post(messages, n, think=False, full=False):
    body = {"model": "haze", "messages": messages, "max_tokens": n, "temperature": 0.6, "top_k": 20, "top_p": 0.95,
            "chat_template_kwargs": {"enable_thinking": think}}
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/v1/chat/completions", json.dumps(body).encode(),
                                 {"Content-Type": "application/json",
                                  "Authorization": "Bearer " + engine.API_KEY})
    out = json.load(urllib.request.urlopen(req, timeout=75))
    return out if full else out["timings"]


def run(model, variant):
    server = engine.Server("bench", PORT)
    if variant.startswith("!"):
        args = [str(engine.SERVER_EXE), "-m", model["path"], "--port", str(PORT), "--jinja", "-np", "1",
                "-c", str(model["ctx"]), "--api-key", engine.API_KEY] + variant[1:].split()
    else:
        args = server.build_args(model) + variant.split()
    log = open(server.log_path, "w", encoding="utf-8")
    t0 = time.time()
    fast = basalt.runs(model)
    proc = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT, creationflags=engine.NO_WINDOW,
                            cwd=str(basalt.FOLDER if fast else config.BIN), env=basalt.environment() if fast else None)
    try:
        if not server._wait_ready(proc, 600):
            print(f"[{variant or 'haze'}] FAILED\n{server.log_tail(6)}", flush=True)
            return
        load = time.time() - t0
        big = post([{"role": "user", "content": SOURCE + "\n\nSummarize this file in one sentence."}], 60)
        gen = [post([{"role": "user", "content": a}], 100)["predicted_per_second"] for a in ASKS]
        gpu = (sysinfo.gpu_live() or [{}])[0]
        print(f"[{variant or 'haze'}] load {load:.0f}s | prompt {big['prompt_per_second']:.0f} t/s "
              f"({big['prompt_n']} tok) | gen {' '.join(f'{g:.1f}' for g in gen)} t/s | "
              f"VRAM {gpu.get('used')}/{gpu.get('total')} | "
              f"re-read per step {reread()}", flush=True)
    except Exception as e:
        print(f"[{variant or 'haze'}] TOO SLOW OR FAILED: {e}", flush=True)
    finally:
        if fast:
            engine._kill(proc.pid)          # it is a few processes
        proc.kill()
        proc.wait()
        log.close()
        time.sleep(3)


if __name__ == "__main__":
    m = library.get_model(sys.argv[1])
    for v in sys.argv[2:] or [""]:
        run(m, v)
