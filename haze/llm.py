"""Streaming chat client for the local model servers, llama-server and Basalt.

Plain HTTP on purpose: the app has no packages to install.
"""
import http.client
import json
import re
import socket
import threading
import time
import uuid
from dataclasses import dataclass, field
from urllib.parse import urlparse

from . import basalt, engine


@dataclass
class Target:
    """Where a request goes."""
    url: str
    key: str = ""
    model: dict = field(default_factory=dict)


def target(m: dict) -> Target:
    return Target(engine.main.url, engine.API_KEY, m)


class Cancelled(Exception):
    pass


def _abort_on_cancel(sock, cancel, finished):
    """Cut the connection when the user presses Stop, even while the model is still reading the prompt.

    sock.close() would wait for the response object to let go, and on Windows shutdown() doesn't wake a
    read that is already waiting, so the handle itself is closed.
    """
    while not finished.wait(0.15):
        if cancel.is_set():
            try:
                socket.close(sock.detach())
            except OSError:
                pass
            return


def _events(t: Target, path: str, body: dict, headers: dict, cancel):
    """POST and yield the JSON of each server-sent event."""
    u, finished = urlparse(t.url), threading.Event()
    conn = http.client.HTTPConnection(u.hostname, u.port, timeout=1800)
    try:
        conn.connect()
        if cancel is not None:
            threading.Thread(target=_abort_on_cancel, args=(conn.sock, cancel, finished), daemon=True).start()
        conn.request("POST", path, json.dumps(body), {"Content-Type": "application/json", **headers})
        resp = conn.getresponse()
        if resp.status != 200:
            raise ApiError(resp.status, _error_text(resp.read()))
        for raw in resp:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("data:") and line[5:].strip() != "[DONE]":
                try:
                    yield json.loads(line[5:])
                except ValueError:
                    continue
    except (OSError, http.client.HTTPException):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        raise
    finally:
        finished.set()
        conn.close()
    if cancel is not None and cancel.is_set():
        raise Cancelled()


class ApiError(RuntimeError):
    def __init__(self, status, text):
        self.status, self.text = status, text
        super().__init__(f"Model server error {status}: {text[:800]}")


def _error_text(raw: bytes) -> str:
    text = raw.decode("utf-8", "replace")
    try:
        err = json.loads(text)
        err = err[0] if isinstance(err, list) else err
        return err["error"]["message"] if isinstance(err["error"], dict) else str(err["error"])
    except (ValueError, KeyError, TypeError, IndexError):
        return text


THOUGHT_END = 500             # characters kept of a thought: the end is where it decides
# Qwen4 learned levels of thinking, which work better than cutting its thoughts off early. Over 850 runs of the benchmark "low" solved
# as much as "high" and was a fifth faster. The numbers only leave room for the answer.
QWEN4_EFFORT = {"low": ("low", 800), "medium": ("low", 6000), "high": ("high", 8000), "max": ("xhigh", 14000)}
# Muse Glimmer has levels as well, and thinks longer at each
GLIMMER_EFFORT = {"low": ("low", 2000), "medium": ("medium", 8000), "high": ("high", 12000), "max": ("xhigh", 16000)}


def stream_chat(t: Target, messages: list, tools: list | None = None, *, params=None, cancel=None, slot=0, think=True, max_tokens=8192,
                think_limit=None, effort=None):
    """Yields ('reasoning'|'content', text), then ('done', {message, reasoning, usage, timings, finish}).

    The message keeps the end of what the model thought (reasoning_content). Without that, it forgets between two steps what
    it had decided, and solves a tenth fewer tasks of the benchmark. Whole thoughts were no better and fill the context. At low effort
    nothing is kept: the model then also thinks less, which makes it a third faster.
    """
    body = {"messages": messages, "stream": True, "stream_options": {"include_usage": True}, "max_tokens": max_tokens, "cache_prompt": True,
            "id_slot": slot, "chat_template_kwargs": {"enable_thinking": bool(think)}}
    levels = QWEN4_EFFORT if engine.is_qwen4(t.model) else GLIMMER_EFFORT if engine.is_glimmer(t.model) else {}
    if think and effort in levels:
        body["chat_template_kwargs"]["reasoning_effort"], think_limit = levels[effort]
    if think and think_limit:
        body["thinking_budget_tokens"] = min(think_limit, max_tokens * 3 // 4)           # the answer needs room too
    body.update(params or {})
    if basalt.runs(t.model):
        body = basalt.request(body)
    if tools:
        body["tools"] = tools
        body["parallel_tool_calls"] = True
    content, reasoning, calls, usage, timings, finish = [], [], {}, {}, {}, None
    first, started = None, time.time()
    for ev in _events(t, "/v1/chat/completions", body, {"Authorization": "Bearer " + t.key}, cancel):
        if ev.get("error"):
            raise ApiError(500, _error_text(json.dumps(ev).encode()))
        usage = ev.get("usage") or usage
        timings = ev.get("timings") or timings
        for ch in ev.get("choices") or []:
            d = ch.get("delta") or {}
            thought = d.get("reasoning_content") or d.get("reasoning")
            first = first or time.time()
            if thought and isinstance(thought, str):
                reasoning.append(thought)
                yield "reasoning", thought
            if d.get("content"):
                content.append(d["content"])
                yield "content", d["content"]
            for tc in d.get("tool_calls") or []:
                i = tc.get("index")
                i = len(calls) if i is None else i           # some servers send whole calls without a number
                c = calls.setdefault(i, {"id": "", "name": "", "args": ""})
                c["id"] = tc.get("id") or c["id"]
                f = tc.get("function") or {}
                c["name"] += f.get("name") or ""
                c["args"] += f.get("arguments") or ""
            finish = ch.get("finish_reason") or finish
    text = "".join(content)
    tool_calls = [{"id": c["id"] or "call_" + uuid.uuid4().hex[:8], "type": "function",
                   "function": {"name": c["name"], "arguments": c["args"] or "{}"}}
                  for _, c in sorted(calls.items()) if c["name"]]
    if not tool_calls:
        text, tool_calls = extract_text_tool_calls(text)
    msg = {"role": "assistant", "content": text}
    thought = "".join(reasoning).strip()
    if thought and effort != "low":
        msg["reasoning_content"] = thought if len(thought) <= THOUGHT_END + 20 else "[...] " + thought[-THOUGHT_END:]
    if tool_calls:
        msg["tool_calls"] = tool_calls
    yield "done", {"message": msg, "reasoning": "".join(reasoning), "usage": usage, "finish": finish,
                   "timings": timings or _timed(usage.get("completion_tokens"), first or started)}


def _timed(tokens, since) -> dict:
    return {"predicted_per_second": (tokens or 0) / max(0.05, time.time() - since)}


def complete(t: Target, messages, *, slot=1, max_tokens=1200, think=False, params=None, cancel=None) -> str:
    out = ""
    for kind, val in stream_chat(t, messages, None, params=params, slot=slot, think=think, max_tokens=max_tokens,
                                 cancel=cancel, effort="low"):
        if kind == "done":
            out = val["message"]["content"]
    return out.strip()


# --- fallback: tool calls the template parser missed -------------------------

_JSON_CALL = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)
_XML_CALL = re.compile(r"<function=([\w.-]+)>(.*?)</function>", re.S)
_XML_PARAM = re.compile(r"<parameter=([\w.-]+)>\n?(.*?)\n?</parameter>", re.S)


def extract_text_tool_calls(text: str):
    calls = []
    for m in _JSON_CALL.finditer(text):
        try:
            obj = json.loads(m.group(1))
            calls.append((obj.get("name"), obj.get("arguments") or obj.get("parameters") or {}))
        except ValueError:
            continue
    if not calls:
        for m in _XML_CALL.finditer(text):
            args = {k: _coerce(v) for k, v in _XML_PARAM.findall(m.group(2))}
            calls.append((m.group(1), args))
    if not calls:
        return text, []
    clean = _JSON_CALL.sub("", text)
    clean = re.sub(r"<tool_call>.*?</tool_call>", "", clean, flags=re.S)
    clean = _XML_CALL.sub("", clean).strip()
    return clean, [{"id": "call_" + uuid.uuid4().hex[:8], "type": "function",
                    "function": {"name": n, "arguments": json.dumps(a)}} for n, a in calls if n]


def _coerce(v: str):
    s = v.strip()
    if s in ("true", "false"):
        return s == "true"
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if s[:1] in "[{":
        try:
            return json.loads(s)
        except ValueError:
            pass
    return v
