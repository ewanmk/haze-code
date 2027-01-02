"""How fast is a model server for agent work? The same questions for any engine that speaks the OpenAI format, timed from outside.

    python speed.py http://127.0.0.1:8080 [--parallel 8] [--temp 0.6] [--json]

read   tokens/s for a prompt it hasn't seen (about 12k tokens)
write  tokens/s for one reply at a time: prose, new code, rewriting a file it was shown (where drafting helps most), thinking
agent  a short agent run in Haze Code's own way: how many tokens each step reads again, and the seconds per step
many   tokens/s of all replies together when several come at once
"""
import argparse
import json
import random
import statistics
import threading
import time
import urllib.request
from pathlib import Path

SOURCE = (Path(__file__).resolve().parent.parent / "haze" / "tools.py").read_text(encoding="utf-8")
ASKS = {
    "prose": "Explain how a B-tree insert works, step by step, for someone who knows binary trees.",
    "code": "Write a Python LRU cache class with expiry and a small test for each method. Only the code.",
    "rewrite": SOURCE[9000:13500] + "\n\nReturn this code again in full, with the function _walk renamed to _each_file everywhere and nothing else changed. Only the code.",
}
TOOL = [{"type": "function", "function": {"name": "read_file", "description": "Read part of a file", "parameters": {
    "type": "object", "properties": {"path": {"type": "string"}, "offset": {"type": "integer"}}, "required": ["path"]}}}]


def chat(a, messages, n, think=False, tools=None, slot=None):
    body = {"model": a.model, "messages": messages, "max_tokens": n, "stream": True, "stream_options": {"include_usage": True},
            "temperature": a.temp, "top_p": 0.95, "top_k": 20, "chat_template_kwargs": {"enable_thinking": think}}
    if tools:
        body["tools"] = tools
    if slot is not None and not a.plain:
        body["id_slot"] = slot
    req = urllib.request.Request(a.url + "/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json", "Authorization": "Bearer " + a.key})
    t0, first, last, usage, timings, said, thought = time.time(), None, None, {}, {}, "", ""
    with urllib.request.urlopen(req, timeout=600) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:") or line.endswith("[DONE]"):
                continue
            ev = json.loads(line[5:])
            usage, timings = ev.get("usage") or usage, ev.get("timings") or timings
            for c in ev.get("choices") or []:
                d = c.get("delta") or {}
                if d.get("content") or d.get("reasoning_content") or d.get("reasoning") or d.get("tool_calls"):
                    first, last = first or time.time(), time.time()
                    said += d.get("content") or ""
                    thought += d.get("reasoning_content") or d.get("reasoning") or ""
    out = usage.get("completion_tokens") or 0
    return {"ttft": (first or time.time()) - t0, "secs": time.time() - t0, "out": out, "prompt": usage.get("prompt_tokens") or 0, "said": said, "thought": thought,
            "tps": timings.get("predicted_per_second") or (out - 1) / max(1e-6, (last or 1) - (first or 0)), "read": timings.get("prompt_n"),
            "draft": (timings.get("draft_n") or 0, timings.get("draft_n_accepted") or 0)}


def fresh(text):
    return f"[{random.random()}]\n{text}"            # a new beginning, so that nothing comes from a cache


def main():
    p = argparse.ArgumentParser()
    p.add_argument("url")
    p.add_argument("--key", default="bench")
    p.add_argument("--model", default="bench")
    p.add_argument("--parallel", type=int, default=0)
    p.add_argument("--temp", type=float, default=0.6)
    p.add_argument("--plain", action="store_true", help="the server doesn't know llama.cpp's extra fields")
    p.add_argument("--json", action="store_true")
    p.add_argument("--quick", action="store_true", help="two short replies each instead of three long ones: about a minute on a slow engine")
    a = p.parse_args()
    res, times, length = {}, 2 if a.quick else 3, 260 if a.quick else 500
    chat(a, [{"role": "user", "content": "Say hi."}], 20)
    got = []
    for i in range(1 if a.quick else 3):
        r = chat(a, [{"role": "user", "content": fresh(SOURCE[:42000]) + "\n\nIn one sentence: what is this?"}], 16)
        got.append(r["prompt"] / r["ttft"])
    res["read"] = round(statistics.median(got))
    drafted = accepted = 0
    for name, ask in ASKS.items():
        rs = [chat(a, [{"role": "user", "content": fresh(ask)}], length) for _ in range(times)]
        res[name] = round(statistics.median(r["tps"] for r in rs), 1)
        drafted, accepted = drafted + sum(r["draft"][0] for r in rs), accepted + sum(r["draft"][1] for r in rs)
    rs = [chat(a, [{"role": "user", "content": fresh("Plan how to add undo to a text editor written in Python. Think it through.")}], length, think=True) for _ in range(2)]
    res["think"] = round(statistics.median(r["tps"] for r in rs), 1)
    if drafted:
        res["draft_ok"] = round(accepted / drafted, 2)
    # the agent loop: thinking is dropped from the history, tool results are added
    msgs = [{"role": "system", "content": fresh(SOURCE[20000:34000])}, {"role": "user", "content": "Review haze/tools.py for bugs, one part at a time. Read the first part."}]
    reread, secs = [], []
    for i in range(4 if a.quick else 6):
        r = chat(a, msgs, length // 2, think=True, tools=TOOL, slot=0)
        if i:
            secs.append(r["ttft"])
            if r["read"] is not None:
                reread.append(r["read"])
        msgs += [{"role": "assistant", "content": r["said"] or "Next part.", "tool_calls": [{"id": f"c{i}", "type": "function", "function": {
            "name": "read_file", "arguments": json.dumps({"path": "haze/tools.py", "offset": i * 40 + 1})}}]},
                 {"role": "tool", "tool_call_id": f"c{i}", "content": SOURCE[i * 2000:(i + 1) * 2000]}]
    res["step_ttft"], res["step_read"] = round(statistics.median(secs), 2), reread
    if a.parallel:
        out, t0 = [], time.time()
        ts = [threading.Thread(target=lambda k=k: out.append(chat(a, [{"role": "user", "content": fresh(list(ASKS.values())[k % 2])}], 600)["out"])) for k in range(a.parallel)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        res[f"many{a.parallel}"] = round(sum(out) / (time.time() - t0))
    print(json.dumps(res) if a.json else "  ".join(f"{k} {v}" for k, v in res.items()), flush=True)


if __name__ == "__main__":
    main()
