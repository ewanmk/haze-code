"""Offline tests: no model, no internet. Run:  python -m unittest discover tests"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

os.environ["HAZE_HOME"] = tempfile.mkdtemp(prefix="haze-test-")
os.environ["HAZE_PORT"] = "17870"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from haze import agent, config, engine, keys, library, llm, mcp, skills, tools, web  # noqa: E402


class FakeModel(BaseHTTPRequestHandler):
    """Plays back FakeModel.script, one entry per request. 'hang' never answers."""
    script, seen = [], []

    def log_message(self, *a):
        pass

    def do_POST(self):
        FakeModel.seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        step = FakeModel.script.pop(0)
        if isinstance(step, list) or isinstance(step, tuple) and step[0] == 400:       # an Anthropic-style answer
            self.send_response(200 if isinstance(step, list) else 400)
            self.end_headers()
            if isinstance(step, tuple):
                self.wfile.write(json.dumps({"error": {"message": step[1]}}).encode())
                return
            for ev in step:
                self.wfile.write(f"event: {ev['type']}\ndata: {json.dumps(ev)}\n\n".encode())
            return
        if step == "hang":
            time.sleep(8)
            return
        self.send_response(200)
        self.end_headers()
        text, calls = step
        delta = {"content": text}
        if calls:
            delta["tool_calls"] = [{"index": i, "id": f"c{i}", "function": {"name": n, "arguments": json.dumps(a)}}
                                   for i, (n, a) in enumerate(calls)]
        self.wfile.write(b"data: " + json.dumps({"choices": [{"delta": delta, "finish_reason": "stop"}]}).encode()
                         + b"\n\ndata: [DONE]\n\n")


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), FakeModel)
        cls.httpd.daemon_threads = True
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        engine.main.port = cls.httpd.server_port

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="haze-proj-"))
        config.save_settings(mode="ask")
        self.s = agent.Session(str(self.dir))
        self.s._ensure_model = lambda: True
        self.ctx = self.s.ctx
        FakeModel.script, FakeModel.seen = [], []

    def put(self, name, data):
        p = self.dir / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if isinstance(data, bytes) else data.encode())
        return p

    def finish(self, secs=6):
        self.s.thread.join(secs)
        self.assertFalse(self.s.thread.is_alive(), "run did not finish")


class Tools(Base):
    def run_tool(self, name, **args):
        return tools.run(self.ctx, name, args)

    def test_long_file_header_matches_lines_shown(self):
        self.put("a.txt", "\n".join(f"{i} " + "x" * 200 for i in range(1, 251)))
        text = self.run_tool("read_file", path="a.txt").text
        last = int(text.splitlines()[-1].split("|")[0])
        self.assertIn(f"lines 1-{last} of 250", text)
        self.assertIn(f"offset={last + 1}", text)
        self.assertLessEqual(len(text), tools.MAX_RESULT)

    def test_edit_keeps_bom_and_crlf(self):
        p = self.put("a.ps1", b"\xef\xbb\xbfone\r\ntwo\r\n")
        self.run_tool("read_file", path="a.ps1")
        self.assertTrue(self.run_tool("edit_file", path="a.ps1", old_string="two", new_string="2").ok)
        self.assertEqual(p.read_bytes(), b"\xef\xbb\xbfone\r\n2\r\n")

    def test_edit_forgives_trailing_space_only(self):
        p = self.put("a.py", "def f():  \n    return 1\nab = 1\n")
        self.run_tool("read_file", path="a.py")
        self.assertTrue(self.run_tool("edit_file", path="a.py", old_string="def f():\n    return 1",
                                      new_string="def f():\n    return 2").ok)
        self.assertEqual(p.read_text(), "def f():\n    return 2\nab = 1\n")
        self.assertFalse(self.run_tool("edit_file", path="a.py", old_string="a b = 1", new_string="x").ok)

    def test_edit_needs_a_read_first(self):
        self.put("a.py", "x = 1\n")
        self.assertFalse(self.run_tool("edit_file", path="a.py", old_string="x", new_string="y").ok)

    def test_glob(self):
        for f in ("a.ts", "src/b.tsx", "src/deep/c.ts", "bin/cli.js", "node_modules/x/d.ts"):
            self.put(f, "x")
        hits = lambda p: set(self.run_tool("glob", pattern=p).text.splitlines())   # noqa: E731
        self.assertEqual(hits("*.ts"), {"a.ts", "src/deep/c.ts"})
        self.assertEqual(hits("src/*.tsx"), {"src/b.tsx"})
        self.assertEqual(hits("**/*.{ts,tsx}"), {"a.ts", "src/b.tsx", "src/deep/c.ts"})
        self.assertEqual(hits("bin/*.js"), {"bin/cli.js"})

    def test_grep_glob(self):
        self.put("a.py", "needle\n")
        self.put("b.js", "needle\n")
        text = self.run_tool("grep", pattern="needle", glob="*.py").text
        self.assertIn("a.py:1", text)
        self.assertNotIn("b.js", text)

    @unittest.skipUnless(os.name == "nt", "PowerShell")
    def test_shell_exit_codes(self):
        self.assertTrue(self.run_tool("shell", command="cmd /c exit 3; Write-Output hi").ok)
        self.assertIn("exit 3", self.run_tool("shell", command="cmd /c exit 3").text)
        self.assertFalse(self.run_tool("shell", command="Get-Item nope.txt").ok)


class Agent(Base):
    def test_bypass_is_not_saved_as_default(self):
        self.s.set_mode("bypass")
        self.assertEqual(config.load_settings()["mode"], "ask")
        self.assertEqual(agent.Session(str(self.dir)).mode, "ask")

    def test_always_allow_does_not_apply_in_plan_mode(self):
        self.s.always.add("shell")
        self.s.set_mode("plan")
        threading.Timer(0.3, lambda: [self.s.decide(a, "deny") for a in list(self.s.approvals)]).start()
        self.assertFalse(self.s._permit("shell", {"command": "x"})[0])

    def test_stop_while_model_reads_prompt(self):
        FakeModel.script = ["hang"]
        self.s.submit("hi")
        time.sleep(0.7)
        t = time.time()
        self.s.stop()
        self.finish()
        self.assertLess(time.time() - t, 2)
        self.assertFalse([i for i in self.s.display if i.get("state") == "streaming"])

    def test_stop_while_model_loads(self):
        del self.s._ensure_model
        with mock.patch.multiple(engine.main, state="loading", model={"id": self.s.model_id, "name": "x"}):
            self.s.submit("hi")
            time.sleep(0.3)
            self.s.stop()
            self.finish(2)

    def test_stop_answers_every_tool_call(self):
        FakeModel.script = [("", [("write_file", {"path": "a", "content": "1"}), ("glob", {"pattern": "*"})])]
        self.s.submit("go")
        while not self.s.approvals:
            time.sleep(0.05)
        self.s.stop()
        self.finish()
        self.assertEqual([m["tool_call_id"] for m in self.s.messages if m["role"] == "tool"], ["c0", "c1"])
        self.assertFalse((self.dir / "a").exists())

    def test_tool_round_trip(self):
        self.s.set_mode("auto-edit")
        FakeModel.script = [("", [("write_file", {"path": "a.txt", "content": "hello"})]), ("Done.", None)]
        self.s.submit("write it")
        self.finish()
        self.assertEqual((self.dir / "a.txt").read_text(), "hello")
        self.assertEqual(self.s.messages[-1]["content"], "Done.")
        self.assertNotIn("_meta", json.dumps(FakeModel.seen[-1]))

    def _fill(self, results, chars):
        self.s.messages = [{"role": "user", "content": "start"}]
        for i in range(results):
            self.s.messages += [{"role": "assistant", "content": "", "tool_calls": [
                {"id": str(i), "type": "function", "function": {"name": "grep", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": str(i), "content": "y" * chars, "_meta": {"name": "grep"}}]

    def test_old_output_is_cleared_in_batches(self):
        self._fill(30, 9000)
        self.s._elide_old()
        before = json.dumps(self.s.messages)
        self.assertIn("removed to save", before)
        # one more tool round must not touch old messages again (that would void the prompt cache)
        self.s.messages += [{"role": "assistant", "content": ""}, {"role": "tool", "content": "z" * 9000}]
        self.s._elide_old()
        self.assertEqual(json.dumps(self.s.messages)[:len(before) - 1], before[:-1])

    def test_compact_keeps_the_request(self):
        self._fill(20, 9000)
        self.s.messages[0]["content"] = "build the parser"
        FakeModel.script = [("The brief.", None)]
        self.s._compact()
        first = self.s.messages[0]["content"]
        self.assertIn("The brief.", first)
        self.assertIn("build the parser", first)

    def test_deleted_session_stays_deleted(self):
        s = agent.sessions.create(str(self.dir))
        agent.sessions.delete(s.id)
        s.save()
        self.assertFalse(s.path.exists())

    def test_reopened_session_has_nothing_running(self):
        self.s.display = [{"kind": "tool", "state": "running", "id": "1"}]
        self.s.save()
        self.assertEqual(agent.Session.load(self.s.id).display[0]["state"], "done")


class Undo(Base):
    def edit(self, *calls):
        self.s.mode = "bypass"
        FakeModel.script = [("", list(calls)), ("done", [])]
        self.s.submit("go")
        self.finish()
        return [i for i in self.s.display if i["kind"] == "tool"]

    def test_undo_restores_the_exact_bytes(self):
        p = self.put("a.txt", b"\xef\xbb\xbfone\r\ntwo\r\n")
        items = self.edit(("read_file", {"path": "a.txt"}),
                          ("edit_file", {"path": "a.txt", "old_string": "two", "new_string": "2"}))
        self.s.undo(items[-1]["id"])
        self.assertEqual(p.read_bytes(), b"\xef\xbb\xbfone\r\ntwo\r\n")
        self.assertTrue(items[-1]["undone"])
        self.assertIn("undid", self.s.pending_notes[-1])
        self.assertRaises(RuntimeError, self.s.undo, items[-1]["id"])           # only once

    def test_undo_removes_a_created_file(self):
        items = self.edit(("write_file", {"path": "new.txt", "content": "hi"}))
        self.s.undo(items[-1]["id"])
        self.assertFalse((self.dir / "new.txt").exists())

    def test_undo_never_overwrites_newer_work(self):
        items = self.edit(("write_file", {"path": "new.txt", "content": "hi"}))
        self.put("new.txt", "the user's own version")
        self.assertRaises(tools.ToolError, self.s.undo, items[-1]["id"])
        self.assertEqual((self.dir / "new.txt").read_text(), "the user's own version")


class Effort(Base):
    def ask(self, level):
        self.s.set_effort(level)
        FakeModel.script = [("ok", [])]
        self.s.submit("hi")
        self.finish()
        return FakeModel.seen[-1]

    def test_effort_reaches_the_model(self):
        low, top = self.ask("low"), self.ask("max")
        self.assertEqual(low["thinking_budget_tokens"], 400)
        self.assertNotIn("thinking_budget_tokens", top)
        self.assertLess(low["max_tokens"], top["max_tokens"])
        self.assertIn("Effort: max", top["messages"][-1]["content"])
        self.assertEqual(low["messages"][0], top["messages"][0])        # same system prompt, so the cache holds

    def test_reply_limit_fits_a_nearly_full_context(self):
        self.s.set_effort("max")
        with mock.patch.object(self.s, "ctx_limit", return_value=6000):
            self.assertLess(self.ask("max")["max_tokens"], 6000)


class Files(Base):
    def test_mention_menu_prefers_names(self):
        for f in ("src/cart.py", "cart/readme.md", "tests/test_cart.py", "node_modules/cart.js"):
            self.put(f, "x")
        self.assertEqual(tools.find_files(str(self.dir), "cart"), ["src/cart.py", "tests/test_cart.py", "cart/readme.md"])

    def test_big_image_is_shrunk(self):
        import struct
        import zlib
        w, h = 2400, 1500
        raw = b"".join(b"\0" + os.urandom(w * 3) for _ in range(h))
        chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))   # noqa: E731
        png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(
            b"IDAT", zlib.compress(raw, 1)) + chunk(b"IEND", b"")
        url = tools.image_data_url(png)
        self.assertTrue(url.startswith("data:image/jpeg"))
        self.assertLess(len(url), len(png) / 2)          # noise is the worst case for a JPEG


class Search(Base):
    def search(self, *sources):
        web._resting.clear()
        with mock.patch.object(web, "BEST", [(str(i), f, 600) for i, f in enumerate(sources)]), \
                mock.patch.object(web, "_duckduckgo", side_effect=web.Refused) as ddg, \
                mock.patch.object(web, "_open_apis", return_value=[]) as sites:
            texts = [tools.run(self.ctx, "web_search", {"query": "x"}).text for _ in range(2)]
        web._resting.clear()
        return texts, sites

    @staticmethod
    def page(url, **more):
        return {"title": "T", "url": url, "texts": ["some text"], "date": "", **more}

    def test_one_source_refusing_is_not_noticed(self):
        refuses = mock.Mock(side_effect=web.Refused)
        works = mock.Mock(return_value=[self.page("https://a.b")])
        texts, sites = self.search(refuses, works)
        self.assertIn("https://a.b", texts[0])
        self.assertNotIn("unavailable", texts[0])
        self.assertEqual((refuses.call_count, works.call_count), (1, 2))      # left alone after refusing
        sites.assert_not_called()

    def test_pages_both_sources_found_come_first(self):
        one = [self.page("https://only-one.com/x"), self.page("https://www.both.com/p/")]
        two = [self.page("https://only-two.com/y"), self.page("https://both.com/p?utm_source=z", date="2026-12-01")]
        out = web._merge([one, two], "some text", 8)
        self.assertEqual(len(out), 3)
        self.assertEqual((out[0]["url"], out[0]["date"]), ("https://www.both.com/p/", "2026-12-01"))

    def test_says_so_when_the_whole_web_is_unavailable(self):
        texts, sites = self.search(mock.Mock(side_effect=web.Refused), mock.Mock(side_effect=OSError))
        self.assertIn("unavailable", texts[0])
        self.assertEqual(sites.call_count, 2)

    def test_really_no_results(self):
        texts, sites = self.search(mock.Mock(return_value=[]))
        self.assertNotIn("unavailable", texts[0])
        sites.assert_not_called()

    def test_haze_itself_cannot_be_fetched(self):
        for host in ("localhost", "127.0.0.1", "[::1]"):
            r = tools.run(self.ctx, "web_fetch", {"url": f"http://{host}:17870/api/state"})
            self.assertFalse(r.ok, host)


class Rewind(Base):
    def two_turns(self):
        FakeModel.script = [("", [("write_file", {"path": "a.txt", "content": "1\n"})]), ("one", None),
                            ("", [("write_file", {"path": "b.txt", "content": "2\n"})]), ("two", None)]
        self.s.mode = "auto-edit"
        for text in ("first", "second"):
            self.s.submit(text)
            self.finish()
        return [i["id"] for i in self.s.display if i["kind"] == "user"]

    def test_rewind_takes_back_chat_and_files(self):
        _, second = self.two_turns()
        back = self.s.rewind(second, files=True)
        self.assertEqual((back["text"], back["stuck"]), ("second", []))
        self.assertTrue((self.dir / "a.txt").exists())
        self.assertFalse((self.dir / "b.txt").exists())
        self.assertEqual([i["text"] for i in self.s.display if i["kind"] == "user"], ["first"])
        self.assertNotIn("second", json.dumps(self.s.messages))

    def test_rewind_of_the_chat_only_tells_the_model(self):
        first, _ = self.two_turns()
        self.s.rewind(first)
        self.assertTrue((self.dir / "b.txt").exists())
        self.assertEqual(self.s.display, [])
        FakeModel.script = [("ok", None)]
        self.s.submit("again")
        self.finish()
        self.assertIn("b.txt", json.dumps(FakeModel.seen[-1]["messages"]))

    def test_branch_leaves_the_first_session_alone(self):
        _, second = self.two_turns()
        before = json.dumps(self.s.messages)
        b = self.s.branch(second)
        self.assertNotIn("second", json.dumps(b.messages))
        self.assertIn("first", json.dumps(b.messages))
        self.assertEqual(json.dumps(self.s.messages), before)
        self.assertFalse(any(i.get("undo") for i in b.display))


class NewTools(Base):
    def test_several_edits_are_all_or_nothing(self):
        p = self.put("a.py", "one\ntwo\nthree\n")
        tools.run(self.ctx, "read_file", {"path": "a.py"})
        r = tools.run(self.ctx, "edit_file", {"path": "a.py", "edits": [{"old_string": "one", "new_string": "1"}, {"old_string": "nope", "new_string": "x"}]})
        self.assertFalse(r.ok)
        self.assertEqual(p.read_text(), "one\ntwo\nthree\n")
        r = tools.run(self.ctx, "edit_file", {"path": "a.py", "edits": [{"old_string": "one", "new_string": "1"}, {"old_string": "three", "new_string": "3"}]})
        self.assertTrue(r.ok, r.text)
        self.assertEqual(p.read_text(), "1\ntwo\n3\n")

    def test_background_job_can_be_read_later(self):
        r = tools.run(self.ctx, "shell", {"command": "Write-Output started; Start-Sleep 1; Write-Output finished", "background": True})
        self.assertTrue(r.ok, r.text)
        job = next(iter(tools._jobs))
        end = time.time() + 15
        while time.time() < end:
            r = tools.run(self.ctx, "job", {"id": job})
            if "finished" in r.text:
                break
            time.sleep(.3)
        self.assertIn("finished", r.text)

    def test_a_folder_shows_as_a_tree(self):
        self.put("src/deep/x.py", "1")
        self.assertIn("x.py", tools.run(self.ctx, "list_dir", {"path": ".", "depth": 3}).text)


class Library(unittest.TestCase):
    def setUp(self):
        for m in library.catalog():
            library.remove(m["id"])

    def test_ships_empty(self):
        self.assertEqual(library.catalog(), [])

    def test_keys_are_encrypted_and_leave_with_the_last_model(self):
        keys.save("openai", "made-up-key-123")
        self.assertEqual(keys.get("openai"), "made-up-key-123")
        self.assertFalse(any(b"made-up-key-123" in f.read_bytes() for f in config.HOME.rglob("*") if f.is_file()))
        m = library.add_api("openai", {"remote": "x-1", "name": "X"})
        self.assertNotIn("made-up-key-123", json.dumps(library.public(library.get_model(m["id"]))))
        library.remove(m["id"])
        self.assertNotIn("openai", keys.names())


class Skills(Base):
    def test_a_skill_is_listed_and_opens(self):
        skills.save("web-design", "For pages", "Use big type.")
        self.assertIn("web-design", skills.index(str(self.dir)))
        self.assertIn("Use big type.", tools.run(self.ctx, "skill", {"name": "web-design"}).text)


class Mcp(Base):
    SERVER = '''
import json, sys
for line in sys.stdin:
    m = json.loads(line)
    if "id" not in m: continue
    r = {"initialize": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "t", "version": "1"}},
         "tools/list": {"tools": [{"name": "add", "description": "adds", "inputSchema": {"type": "object", "properties": {}}}]},
         "tools/call": {"content": [{"type": "text", "text": "sum is 5"}]}}.get(m["method"], {})
    print(json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}), flush=True)
'''

    def test_tools_from_a_server(self):
        p = self.put("server.py", self.SERVER)
        mcp.add(mcp.parse(json.dumps({"mcpServers": {"calc": {"command": sys.executable, "args": [str(p)]}}})))
        self.addCleanup(mcp.stop_all)
        mcp.connect()
        self.assertIn("mcp__calc__add", json.dumps(mcp.schemas()))
        self.assertIn("sum is 5", tools.run(self.ctx, "mcp__calc__add", {}).text)


class Anthropic(Base):
    def target(self):
        return llm.Target(f"http://127.0.0.1:{self.httpd.server_port}", "anthropic", "k",
                          {"name": "C", "remote": "c-1", "thinking": True, "effort": ["low", "medium", "high"]})

    ANSWER = [
        {"type": "message_start", "message": {"usage": {"input_tokens": 10, "cache_read_input_tokens": 5}}},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "hm"}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "sig"}},
        {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "t1", "name": "grep", "input": {}}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '{"pattern":'}},
        {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '"x"}'}},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 7}}, {"type": "message_stop"}]

    def test_a_round_trip_keeps_thinking_and_results_in_place(self):
        tool = [{"type": "function", "function": {"name": "grep", "description": "d", "parameters": {"type": "object"}}}]
        FakeModel.script = [self.ANSWER, self.ANSWER]
        msgs = [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}]
        done = dict(llm.stream_chat(self.target(), msgs, tool, effort="high"))["done"]
        self.assertEqual(json.loads(done["message"]["tool_calls"][0]["function"]["arguments"]), {"pattern": "x"})
        self.assertEqual(done["usage"], {"prompt_tokens": 15, "completion_tokens": 7})
        sent = FakeModel.seen[0]
        self.assertEqual((sent["system"][0]["text"], sent["output_config"]["effort"], sent["thinking"]["type"]), ("sys", "high", "adaptive"))
        msgs += [done["message"], {"role": "tool", "tool_call_id": "t1", "content": "found"}]
        list(llm.stream_chat(self.target(), msgs, tool))
        turn, result = FakeModel.seen[1]["messages"][-2:]
        self.assertEqual([b["type"] for b in turn["content"]], ["thinking", "tool_use"])
        self.assertEqual(turn["content"][0]["signature"], "sig")
        self.assertEqual(result["content"][0]["tool_use_id"], "t1")

    def test_refused_thinking_is_dropped_and_sent_again(self):
        FakeModel.script = [(400, "thinking blocks cannot be modified"), self.ANSWER]
        msgs = [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b", "thinking_blocks": [{"type": "thinking", "thinking": "", "signature": "s"}]},
                {"role": "user", "content": "c"}]
        kinds = [k for k, _ in llm.stream_chat(self.target(), msgs)]
        self.assertIn("forget_thinking", kinds)
        self.assertNotIn("thinking", json.dumps(FakeModel.seen[1]["messages"]))


class Engine(unittest.TestCase):
    def test_margin_makes_room_for_other_apps(self):
        run = mock.Mock(stdout="CUDA0: RTX (12199 MiB, 11035 MiB free)", stderr="")
        with mock.patch.object(engine.subprocess, "run", return_value=run):
            for free, margin in ((11455, 480), (8570, 3365)):
                with mock.patch.object(engine.sysinfo, "gpu_live", return_value=[{"used": 3000, "free": free}]):
                    self.assertEqual(engine.gpu_margin(), margin)


class Llm(unittest.TestCase):
    def test_text_tool_call_fallback(self):
        text, calls = llm.extract_text_tool_calls(
            "ok <tool_call><function=grep>\n<parameter=pattern>\nfoo\n</parameter>\n</function></tool_call>")
        self.assertEqual(text, "ok")
        self.assertEqual(json.loads(calls[0]["function"]["arguments"]), {"pattern": "foo"})


if __name__ == "__main__":
    unittest.main()
