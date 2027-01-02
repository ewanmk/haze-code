"""Streaming chat clients: llama-server and other OpenAI-style servers, and Anthropic's Messages API.
Claude on a plan token goes through claude.py.

All of them take the same OpenAI-style messages and give the same events, so the agent loop doesn't care
which one it talks to. Plain HTTP on purpose: the app has no packages to install.
"""
import http.client
import json
import re
import socket
import ssl
import threading
import time
import uuid
from dataclasses import dataclass, field
from urllib.parse import urlparse

from . import basalt, engine, keys


@dataclass
class Target:
    """Where a request goes. style is local (our llama-server), openai, anthropic or claude (a plan token)."""
    url: str
    style: str = "local"
    key: str = ""
    model: dict = field(default_factory=dict)
    session: str = ""       # only claude needs to know which session is asking, and in which folder
    root: str = ""


def target(m: dict, session="", root="") -> Target:
    if m.get("provider") == "api":
        return Target(m["base"], m["style"], keys.get(m["key"]), m, session, root)
    return Target(engine.main.url, "local", engine.API_KEY, m)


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
    """POST and yield the JSON of each server-sent event. A busy provider is asked again a few times."""
    u = urlparse(t.url)
    for attempt in range(4):
        finished = threading.Event()
        if u.scheme == "https":
            conn = http.client.HTTPSConnection(u.hostname, u.port, timeout=600, context=ssl.create_default_context())
        else:
            conn = http.client.HTTPConnection(u.hostname, u.port, timeout=1800)
        try:
            conn.connect()
            if cancel is not None:
                threading.Thread(target=_abort_on_cancel, args=(conn.sock, cancel, finished), daemon=True).start()
            conn.request("POST", u.path.rstrip("/") + path, json.dumps(body), {"Content-Type": "application/json", **headers})
            resp = conn.getresponse()
            if resp.status in (429, 500, 502, 503, 529) and t.style != "local" and attempt < 3:
                resp.read()
                wait = resp.headers.get("retry-after", "")
                wait = min(30.0, float(wait)) if wait.replace(".", "", 1).isdigit() else 2.0 * 2 ** attempt
                if cancel is not None and cancel.wait(wait):
                    raise Cancelled()
                if cancel is None:
                    time.sleep(wait)
                continue
            if resp.status != 200:
                raise ApiError(resp.status, _error_text(resp.read()), t)
            for raw in resp:
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                line = raw.decode("utf-8", "replace").strip()
                if line.startswith("data:") and line[5:].strip() != "[DONE]":
                    try:
                        yield json.loads(line[5:])
                    except ValueError:
                        continue
            break
        except (OSError, http.client.HTTPException) as e:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            if t.style == "local":
                raise
            raise RuntimeError(f"Lost the connection to {t.model.get('service') or u.hostname}: {e}")
        finally:
            finished.set()
            conn.close()
    if cancel is not None and cancel.is_set():
        raise Cancelled()


class ApiError(RuntimeError):
    def __init__(self, status, text, t: Target):
        self.status, self.text = status, text
        who = t.model.get("service") if t.style != "local" else ""
        plain = {401: "didn't accept your API key. Check it in Settings, Models.", 402: "says your account has no credit left.",
                 403: "says your key isn't allowed to use this model.", 404: "doesn't know this model.",
                 429: "is limiting how fast you can send requests. Wait a little and try again."}.get(status)
        super().__init__(f"{who} {plain}\n{text[:400]}" if who and plain else f"{who or 'Model server'} error {status}: {text[:800]}")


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


def stream_chat(t: Target, messages: list, tools: list | None = None, **options):
    """Yields ('reasoning'|'content'|'status', text), then ('done', {message, reasoning, usage, timings, finish}).

    options: params, cancel, slot, think, max_tokens, think_limit, effort.

    A local model's message keeps the end of what it thought (reasoning_content). Without that, it forgets between two steps what
    it had decided, and solves a tenth fewer tasks of the benchmark. Whole thoughts were no better and fill the context. At low effort
    nothing is kept: the model then also thinks less, which makes it a third faster. Online services don't take it.
    """
    if t.style != "local":
        messages = [{k: v for k, v in m.items() if k != "reasoning_content"} for m in messages]
    if t.style == "claude":
        from . import claude
        talk = claude.chat
    else:
        talk = _anthropic if t.style == "anthropic" else _openai
    yield from talk(t, messages, tools, **options)


# --- OpenAI-style ------------------------------------------------------------------

def _openai(t, messages, tools, *, params=None, cancel=None, slot=0, think=True, max_tokens=8192, think_limit=None, effort=None):
    google, mistral = "googleapis" in t.url, "mistral.ai" in t.url
    clean = []
    for m in messages:                                   # leave out what only another provider understands
        m = {k: v for k, v in m.items() if k != "thinking_blocks"}
        if m.get("tool_calls") and not google:
            m["tool_calls"] = [{k: v for k, v in c.items() if k != "extra_content"} for c in m["tool_calls"]]
        clean.append(m)
    body = {"messages": clean, "stream": True}
    if not mistral:                                      # it always sends the usage, and refuses the option
        body["stream_options"] = {"include_usage": True}
    if t.style == "local":
        body.update(max_tokens=max_tokens, cache_prompt=True, id_slot=slot, chat_template_kwargs={"enable_thinking": bool(think)})
        if think and effort in QWEN4_EFFORT and engine.is_qwen4(t.model):
            body["chat_template_kwargs"]["reasoning_effort"], think_limit = QWEN4_EFFORT[effort]
        if think and think_limit:
            body["thinking_budget_tokens"] = min(think_limit, max_tokens * 3 // 4)           # the answer needs room too
        body.update(params or {})
        if basalt.runs(t.model):
            body = basalt.request(body)
    else:
        body["model"] = t.model["remote"]                # no length limit: each provider knows its models' own
    if tools:
        body["tools"] = tools
        if t.style == "local":
            body["parallel_tool_calls"] = True
    content, reasoning, calls, usage, timings, finish = [], [], {}, {}, {}, None
    first, started = None, time.time()
    for ev in _events(t, "/v1/chat/completions" if t.style == "local" else "/chat/completions", body,
                      {"Authorization": "Bearer " + t.key} if t.key else {}, cancel):
        if ev.get("error"):
            raise ApiError(500, _error_text(json.dumps(ev).encode()), t)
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
                if tc.get("extra_content"):                  # Gemini wants this back with the call
                    c["extra"] = tc["extra_content"]
                f = tc.get("function") or {}
                c["name"] += f.get("name") or ""
                c["args"] += f.get("arguments") or ""
            finish = ch.get("finish_reason") or finish
    text = "".join(content)
    tool_calls = [{"id": c["id"] or "call_" + uuid.uuid4().hex[:8], "type": "function",
                   "function": {"name": c["name"], "arguments": c["args"] or "{}"},
                   **({"extra_content": c["extra"]} if c.get("extra") else {})}
                  for _, c in sorted(calls.items()) if c["name"]]
    if not tool_calls and t.style == "local":
        text, tool_calls = extract_text_tool_calls(text)
    msg = {"role": "assistant", "content": text}
    thought = "".join(reasoning).strip()
    if t.style == "local" and thought and effort != "low":
        msg["reasoning_content"] = thought if len(thought) <= THOUGHT_END + 20 else "[...] " + thought[-THOUGHT_END:]
    if tool_calls:
        msg["tool_calls"] = tool_calls
    yield "done", {"message": msg, "reasoning": "".join(reasoning), "usage": usage, "finish": finish,
                   "timings": timings or _timed(usage.get("completion_tokens"), first or started)}


def _timed(tokens, since) -> dict:
    return {"predicted_per_second": (tokens or 0) / max(0.05, time.time() - since)}


# --- Anthropic ---------------------------------------------------------------------

def _blocks(content) -> list:
    """OpenAI-style content as Anthropic blocks."""
    if isinstance(content, str):
        return [{"type": "text", "text": content}] if content.strip() else []
    out = []
    for p in content or []:
        if p.get("type") == "text":
            if p["text"].strip():
                out.append({"type": "text", "text": p["text"]})
        else:
            head, _, data = p["image_url"]["url"].partition(",")
            out.append({"type": "image", "source": {"type": "base64", "media_type": head[5:].split(";")[0], "data": data}})
    return out


def to_anthropic(messages: list) -> tuple[str, list]:
    system, out = "", []

    def add(role, blocks):
        if not blocks:
            return
        if out and out[-1]["role"] == role:          # all results of one round belong in one message
            out[-1]["content"] += blocks
        else:
            out.append({"role": role, "content": list(blocks)})

    for m in messages:
        if m["role"] == "system":
            system = m["content"]
        elif m["role"] == "tool":
            add("user", [{"type": "tool_result", "tool_use_id": m["tool_call_id"], "content": m["content"] or "(empty)"}])
        elif m["role"] == "assistant":
            blocks = list(m.get("thinking_blocks") or []) + _blocks(m.get("content"))
            for tc in m.get("tool_calls") or []:
                try:
                    args = json.loads(tc["function"]["arguments"] or "{}")
                except ValueError:
                    args = {"invalid_json": tc["function"]["arguments"]}
                blocks.append({"type": "tool_use", "id": tc["id"], "name": tc["function"]["name"],
                               "input": args if isinstance(args, dict) else {"value": args}})
            add("assistant", blocks)
        else:
            add("user", _blocks(m.get("content")))
    return system, out


def _anthropic(t, messages, tools, *, params=None, cancel=None, slot=0, think=True, max_tokens=8192, think_limit=None, effort=None):
    system, msgs = to_anthropic(messages)
    m = t.model
    # thinking counts toward the limit here, so leave plenty of room for both
    body = {"model": m["remote"], "stream": True, "messages": msgs, "max_tokens": min(max(max_tokens, 32000), m.get("max_out") or 32000),
            "cache_control": {"type": "ephemeral"}}                      # caches the whole conversation so far
    if system:
        body["system"] = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
    if tools:
        body["tools"] = [{"name": x["function"]["name"], "description": x["function"]["description"],
                          "input_schema": x["function"]["parameters"], "eager_input_streaming": True} for x in tools]
    if m.get("thinking") and think:
        body["thinking"] = {"type": "adaptive", "display": "summarized"}
    if m.get("effort"):
        level = effort if think else "low"                               # newer models can't stop thinking, only think less
        body["output_config"] = {"effort": level if level in m["effort"] else m["effort"][-1]}
    headers = {"anthropic-version": "2026-10-21", "x-api-key": t.key}
    try:
        yield from read_anthropic(t, _events(t, "/v1/messages", body, headers, cancel))
    except ApiError as e:
        # Thinking is tied to the exact conversation that produced it. If something before it changed after all,
        # send the history once more without the thinking.
        if e.status != 400 or "thinking" not in e.text or not any("thinking_blocks" in x for x in messages):
            raise
        for x in messages:
            x.pop("thinking_blocks", None)
        body["messages"] = to_anthropic(messages)[1]
        yield "forget_thinking", ""
        yield from read_anthropic(t, _events(t, "/v1/messages", body, headers, cancel))


def read_anthropic(t, events):
    """Put a reply together from the API's events."""
    blocks, usage, stop, started, details, base, whole = {}, {}, None, time.time(), {}, 0, False
    for ev in events:
        kind = ev.get("type")
        if kind == "message_start":
            # Claude Code can send a second message: the rest of one that got too long, or a new try after a lost connection
            blocks = {i: b for i, b in blocks.items() if whole and b["type"] != "tool_use"}
            base, whole, started = max(blocks, default=-1) + 1, False, time.time()
            usage.update(ev["message"].get("usage") or {})
        elif kind == "message_stop":
            whole = True
        elif kind == "status":
            yield "status", ev["text"]
        elif kind == "content_block_start":
            blocks[base + ev["index"]] = {**ev["content_block"], "json": ""}
        elif kind == "content_block_delta":
            b, d = blocks[base + ev["index"]], ev["delta"]
            if d["type"] == "text_delta":
                b["text"] += d["text"]
                yield "content", d["text"]
            elif d["type"] == "thinking_delta":
                b["thinking"] = b.get("thinking", "") + d["thinking"]
                yield "reasoning", d["thinking"]
            elif d["type"] == "signature_delta":
                b["signature"] = b.get("signature", "") + d["signature"]
            elif d["type"] == "input_json_delta":
                b["json"] += d["partial_json"]
        elif kind == "message_delta":
            stop = ev["delta"].get("stop_reason") or stop
            details = ev["delta"].get("stop_details") or details
            usage.update(ev.get("usage") or {})
        elif kind == "error":
            raise ApiError(500, (ev.get("error") or {}).get("message", "unknown error"), t)
    order = [blocks[i] for i in sorted(blocks)]
    msg = {"role": "assistant", "content": "".join(b["text"] for b in order if b["type"] == "text")}
    calls = [{"id": b["id"], "type": "function", "function": {"name": b["name"], "arguments": b["json"] or "{}"}}
             for b in order if b["type"] == "tool_use"]
    if stop == "refusal":
        msg["content"] = (msg["content"] + "\n\n" if msg["content"] else "") + (
            f"{t.model['name']} declined this request" + (f" ({details['category']})" if details.get("category") else "") + ".")
    if calls and stop == "tool_use":                     # at any other stop, the last call may be cut off
        msg["tool_calls"] = calls
    kept = [{k: v for k, v in b.items() if k != "json"} for b in order if b["type"] in ("thinking", "redacted_thinking")]
    if kept and stop != "refusal":
        msg["thinking_blocks"] = kept
    read = usage.get("cache_read_input_tokens") or 0
    out = usage.get("output_tokens") or 0
    yield "done", {"message": msg, "reasoning": "".join(b.get("thinking", "") for b in order if b["type"] == "thinking"),
                   "usage": {"prompt_tokens": (usage.get("input_tokens") or 0) + read + (usage.get("cache_creation_input_tokens") or 0),
                             "completion_tokens": out},
                   "timings": {**_timed(out, started), "cache_n": read}, "finish": "length" if stop == "max_tokens" else stop}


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
