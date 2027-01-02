"""Offline tests: no model, no internet. Run:  python -m unittest discover tests"""
import json
import os
import re
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

os.environ["HAZE_HOME"] = tempfile.mkdtemp(prefix="haze-test-")
os.environ["HAZE_PORT"] = "17870"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from haze import agent, basalt, claude, config, engine, firstrun, hooks, keys, library, llm, mcp, server, skills, tools, web  # noqa: E402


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
        text, calls, *thought = step
        delta = {"content": text, **({"reasoning_content": thought[0]} if thought else {})}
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

    def finish(self, secs=20):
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
        self.assertEqual(p.read_text(), "def f():  \n    return 2\nab = 1\n")        # a line that isn't edited stays as it is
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
        self.s.recent_calls = ["grep{}", "grep{}"]
        self.s._elide_old()
        self.assertEqual(self.s.recent_calls, [])       # it is told to run things again, so it must be allowed to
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

    def test_a_later_step_still_knows_what_the_model_thought(self):
        self.put("a.py", "x = 1\n")
        FakeModel.script = [("", [("read_file", {"path": "a.py"})], " It is in a.py. "), ("ok", [])]
        self.s.submit("hi")
        self.finish()
        said = FakeModel.seen[-1]["messages"][-2]
        self.assertEqual((said["role"], said["reasoning_content"]), ("assistant", "It is in a.py."))
        size = self.s._chars([said])[0]
        self.assertEqual(size - self.s._chars([{**said, "reasoning_content": ""}])[0], len("It is in a.py."))      # it takes room, so it counts
        online = llm.Target("http://x", "openai", "k", {"remote": "m"})
        with mock.patch.object(llm, "_events", return_value=iter([])) as sent:
            list(llm.stream_chat(online, [said], None))
        self.assertNotIn("reasoning_content", sent.call_args[0][2]["messages"][0])
        self.assertIn("reasoning_content", said)

    def test_of_a_long_thought_the_end_is_kept_and_at_low_effort_nothing(self):
        for level, kept in (("medium", "[...] " + "b" * llm.THOUGHT_END), ("low", None)):
            self.s.set_effort(level)
            FakeModel.script = [("", [("list_dir", {})], "a" * 3000 + "b" * llm.THOUGHT_END), ("ok", [])]
            self.s.submit("hi")
            self.finish()
            self.assertEqual(FakeModel.seen[-1]["messages"][-2].get("reasoning_content"), kept)
            self.assertIn("aaabbb", next(i for i in reversed(self.s.display) if i.get("reasoning"))["reasoning"])      # you still see all of it

    def test_qwen4_gets_levels_instead_of_a_cut(self):
        qwen, other = ({"path": f"C:/m/{n}.gguf", "files": {"model": n}} for n in ("Qwen4-35B-A3B-Q4_K_M", "gemma"))
        def body(m, **options):
            with mock.patch.object(llm, "_events", return_value=iter([])) as sent:
                list(llm.stream_chat(llm.Target("http://x", "local", "k", m), [], None, think_limit=1500, max_tokens=12000, **options))
            return sent.call_args[0][2]
        b = body(qwen, effort="medium")
        self.assertEqual((b["chat_template_kwargs"], b["thinking_budget_tokens"]), ({"enable_thinking": True, "reasoning_effort": "low"}, 6000))
        self.assertEqual(body(qwen, effort="max")["thinking_budget_tokens"], 9000)            # a quarter stays free for the answer
        self.assertEqual(body(qwen, effort="medium", think=False)["chat_template_kwargs"], {"enable_thinking": False})
        b = body(other, effort="medium")
        self.assertEqual((b["chat_template_kwargs"], b["thinking_budget_tokens"]), ({"enable_thinking": True}, 1500))

    def second_look(self, level, answer, lines=20):
        self.s.set_mode("auto-edit")
        self.s.set_effort(level)
        self.put("SPEC.md", "Count only letters.")
        code = "".join(f"x{i} = {i}\n" for i in range(lines))
        FakeModel.seen.clear()
        FakeModel.script = [("", [("write_file", {"path": f"new{len(answer)}.py", "content": code})]), ("Made it.", []), (answer, []), ("Fixed it.", [])]
        self.s.submit("do what SPEC.md says")
        self.finish()
        return len(FakeModel.seen), self.s.messages[-1]["content"]

    def test_a_big_change_gets_a_second_look_at_high_effort(self):
        self.assertEqual(self.second_look("high", "1. It counts digits too: 'a1' gives 2."), (4, "Fixed it."))
        look, after = FakeModel.seen[2]["messages"], FakeModel.seen[3]["messages"]
        self.assertEqual([m["role"] for m in look], ["system", "user"])                       # without the conversation
        for part in ("do what SPEC.md says", "Count only letters.", "x19 = 19"):
            self.assertIn(part, look[1]["content"])
        self.assertIn("It counts digits too", after[-1]["content"])
        self.assertEqual(self.second_look("high", "OK"), (3, "Made it."))

    def test_no_second_look_for_small_changes_or_lower_effort(self):
        self.assertEqual(self.second_look("medium", "1. This is never asked."), (2, "Made it."))
        self.assertEqual(self.second_look("max", "1. This is never asked.", lines=5), (2, "Made it."))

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


class News(Base):
    def setUp(self):
        super().setUp()
        self.addCleanup(config.save_settings, personality="default")

    def said(self, text):
        FakeModel.script, FakeModel.seen = [("ok", [])], []
        self.s.submit(text); self.finish()
        msgs = FakeModel.seen[-1]["messages"]
        return msgs[0]["content"], msgs[-1]["content"]

    def test_personality_reaches_new_and_open_sessions(self):
        config.save_settings(personality="playful")
        system, last = self.said("one")
        self.assertIn(agent.PERSONALITY["playful"], system)
        self.assertEqual(last, "one\n\n" + agent.REMINDER["playful"])
        config.save_settings(personality="witty")
        again, last = self.said("two")
        self.assertEqual(again, system)              # the system prompt never changes
        self.assertIn(agent.PERSONALITY["witty"], last)
        self.assertEqual(self.said("three")[1], "three\n\n" + agent.REMINDER["witty"])
        config.save_settings(personality="default")
        self.assertIn("normal way of talking", self.said("four")[1])

    def test_default_personality_costs_nothing(self):
        system, last = self.said("one")
        self.assertNotIn("Personality", system)
        self.assertEqual(last, "one")

    def test_files_changed_by_the_user_are_reported_once(self):
        p = self.put("n.py", "a")
        tools.run(self.ctx, "read_file", {"path": "n.py"})
        self.assertEqual(self.said("one")[1], "one")
        p.write_text("b"); os.utime(p, (1, 1))
        self.assertIn("n.py", self.said("two")[1])
        self.assertEqual(self.said("three")[1], "three")


class Look(unittest.TestCase):
    def test_settings_that_reach_the_page_are_checked(self):
        for bad in ({"theme": '"><script>'}, {"font": "a b"}, {"personality": "rude"}, {"scale": "big"}):
            with self.assertRaises(ValueError):
                server._check_settings(bad)
        self.assertEqual(server._check_settings({"scale": 900})["scale"], 200)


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

    def edit(self, text, old, new):
        p = self.put("e.py", text)
        self.assertTrue(tools.run(self.ctx, "read_file", {"path": "e.py"}).ok)
        return p, tools.run(self.ctx, "edit_file", {"path": "e.py", "old_string": old, "new_string": new})

    def test_edit_forgives_quotes_spacing_and_blank_lines(self):
        p, r = self.edit("def f():\n    a  =  \u201chi\u201d\n\n    b = 2\n    return a\n", 'a = "hi"\nb = 2', 'a = "hi"\nb = 3')
        self.assertTrue(r.ok, r.text)               # the line that stays keeps its own quotes and spacing
        self.assertEqual(p.read_text(encoding="utf-8"), "def f():\n    a  =  \u201chi\u201d\n    b = 3\n    return a\n")

    def test_edit_still_refuses_what_is_unclear(self):
        for text, old in (("x = 1\nx  = 1\n", "x =  1"), ("if a:\n    b()\nc()\n", "if a:\n  b()\n  c()"), ("one\ntwo\n", "three")):
            p, r = self.edit(text, old, "new")
            self.assertFalse(r.ok)
            self.assertEqual(p.read_text(), text)

    def test_edit_forgives_what_its_description_says(self):
        calc = 'def add(a, b):\n    return a + b\n\n\ndef divide(a, b):\n    return a / b\n\n\nif __name__ == "__main__":\n    print(add(2, 3))\n'
        guard = "def divide(a, b):\n    if b == 0:\n        raise ValueError\n    return a / b"
        cases = (("def divide(a, b):\n  return a / b", guard, guard),                                               # old in 2 spaces, new in the file's 4
                 ("def divide(a, b):\n  return a / b", guard.replace("    ", "  "), guard),                         # both in 2
                 ("def divide(a, b):\n\treturn a / b", guard.replace("    ", "\t"), guard),                        # both in tabs
                 ("        return a / b", "        if b:\n            return a / b", "    if b:\n        return a / b"),
                 ("if __name__ == '__main__':", 'if __name__ == "__main__":  # entry', 'if __name__ == "__main__":  # entry'))
        for old, new, there in cases:
            p, r = self.edit(calc, old, new)
            self.assertTrue(r.ok, r.text)
            self.assertIn(there + "\n", p.read_text())
            self.assertIn("def add(a, b):\n    return a + b\n", p.read_text())
        for text, old, new, after in (("Tabs:\there\tand \u2018like\u2019 \u201cthis\u201d.\n", "here and 'like' \"this\"", "gone", "Tabs:\tgone.\n"),
                                      ("class A:\n\tdef f(self):\n\t\treturn 1\n", "def f(self):\n    return 1", "def f(self):\n    x = 1\n    return x",
                                       "class A:\n\tdef f(self):\n\t\tx = 1\n\t\treturn x\n")):
            p, r = self.edit(text, old, new)
            self.assertTrue(r.ok, r.text)
            self.assertEqual(p.read_text(encoding="utf-8"), after)

    def test_failed_edit_shows_the_closest_place(self):
        r = self.edit("def add(a, b):\n    return a + b\n\ndef divide(a, b):\n    return a / b\n", "def divide(a, b):\n    return a // b", "x")[1]
        self.assertIn("5|     return a / b", r.text)
        body = "".join(f"value_{i} = {i}\n" for i in range(60)) + "def total(items):\n    s = 0\n    return s\n"
        r = self.edit(body, "def total(items):\n    s = 1\n    return s", "x")[1]
        self.assertIn("62|     s = 0", r.text)

    def test_diff_covers_the_whole_session(self):
        self.s.display, p = [], self.put("d.py", "a\nb\n")
        FakeModel.script = [("", [("read_file", {"path": "d.py"})]), ("", [("edit_file", {"path": "d.py", "old_string": "a", "new_string": "A"})]),
                            ("", [("edit_file", {"path": "d.py", "old_string": "b", "new_string": "B"})]), ("done", [])]
        self.s.mode = "bypass"
        self.s.submit("go"); self.finish()
        r = tools.run(self.ctx, "diff", {})
        for line in ("-a", "-b", "+A", "+B"):
            self.assertIn(line, r.text.splitlines())
        self.put("d2.py", "A\nC\n")
        self.put("sub/d3.py", "A\nC\n")
        r = tools.run(self.ctx, "diff", {"path": "d.py", "other": "sub/d3.py"})
        for line in ("--- a/d.py", "+++ b/sub/d3.py", "+C"):
            self.assertIn(line, r.text.splitlines())

    @unittest.skipUnless(os.name == "nt", "PowerShell")

    def test_shell_errors_leave_out_the_wrapper_and_emoji_print(self):
        run = lambda c, **a: tools.run(self.ctx, "shell", {"command": c, **a})         # noqa: E731
        r = run("Write-Output one; Write-Error 'went wrong'")
        self.assertIn("shell : went wrong", r.text)
        self.assertNotIn("HAZE", r.text)
        self.assertNotIn("$__", r.text)
        self.assertIn("[exit 1]", r.text)
        py = f"& '{sys.executable}' -c \"print('\U0001f680'); raise SystemExit(3)\""
        self.assertRegex(run(py).text, "\U0001f680\\s+\\[exit 3\\]")
        self.assertIn("[exit 0]", run("return 5").text)
        self.assertIn("[exit 7]", run("exit 7").text)
        self.assertIn("timed out after 1s", run("Start-Sleep 9", timeout=1).text)
        late = run("python -c \"import time; print('so far'); time.sleep(20)\"", timeout=4).text
        self.assertIn("so far", late)                   # what a program printed before it was stopped isn't lost
        self.assertIn("it's 3 $x \u00e9", run("python - <<'EOF'\nprint(\"it's\", 1 + 2, '$x \u00e9')\nEOF\n").text)       # written the Linux way

    def test_only_plain_heredocs_are_rewritten(self):
        one = tools._heredocs("cd a\npython3 - <<PY\nx = 1\n\ny = 2\nPY\nls")
        self.assertEqual(one, "cd a\n@'\nx = 1\n\ny = 2\n'@ | python3 -\nls")
        for same in ("cat > f.txt <<'EOF'\nhi\nEOF", "echo 'a << b'\nb", "python - <<'EOF'\nprint(1)", "python - <<E\n'@\nE", "$a = 1 -shl 2"):
            self.assertEqual(tools._heredocs(same), same)

    @unittest.skipUnless(os.name == "nt", "PowerShell")
    def test_shell_stays_in_the_project(self):
        self.put("sub/x.txt", "hi")
        run = lambda c: tools.run(self.ctx, "shell", {"command": c}).text              # noqa: E731
        self.assertIn("next command starts in " + str(self.dir.resolve() / "sub"), run("cd sub"))
        self.assertIn("hi", run("Get-Content x.txt"))
        for path in ("sub/x.txt", "x.txt"):                                         # from the project, or from where the shell is
            self.assertIn("hi", tools.run(self.ctx, "read_file", {"path": path}).text)
        tools.run(self.ctx, "write_file", {"path": "new.txt", "content": "1"})
        self.assertTrue((self.dir / "new.txt").is_file())
        self.assertIn("starts in the project folder again, not in", run("cd ../.."))
        self.assertEqual(Path(self.ctx.cwd), self.dir.resolve())

    def test_exact_words_on_a_page(self):
        text = "Intro\n\n" + "filler line\n\n" * 900 + "| `SubagentStop` | When a subagent finishes\n\n| `Stop` | When it ends\n"
        self.ctx.page_cache["https://x.test/"] = {"kind": "text", "text": text, "url": "https://x.test/", "title": "T"}
        r = tools.run(self.ctx, "web_fetch", {"url": "https://x.test/", "find": "subagentstop"})
        for part in ("1 time;", "[page 2]", "When a subagent finishes", "When it ends"):
            self.assertIn(part, r.text)
        self.assertIn("isn't on the page", tools.run(self.ctx, "web_fetch", {"url": "https://x.test/", "find": "nope"}).text)

    @unittest.skipUnless(tools.BASH, "needs Git for Windows")

    def test_a_folder_shows_as_a_tree(self):
        self.put("src/deep/x.py", "1")
        self.assertIn("x.py", tools.run(self.ctx, "list_dir", {"path": ".", "depth": 3}).text)


class Jobs(Base):
    def test_jobs_that_ended_with_the_app_are_mentioned(self):
        tools.run(self.ctx, "shell", {"command": "Start-Sleep 60", "background": True})
        job = list(tools._jobs)[-1]
        self.s.save()
        self.assertEqual(agent.Session.load(self.s.id).pending_notes, [])            # still running
        kept = tools._jobs.pop(job)
        try:
            self.assertIn(f"{job} (Start-Sleep 60)", agent.Session.load(self.s.id).pending_notes[0])
            self.assertIn("stop when Haze Code closes", tools.run(self.ctx, "job", {"id": job}).text)
        finally:
            tools.kill_tree(kept["proc"].pid)

    def test_bash(self):
        (self.dir / "sub").mkdir()
        r = tools.run(self.ctx, "shell", {"command": "export A=5 && cd sub && echo a$A | tr a b; false", "bash": True})
        self.assertIn("b5", r.text)
        self.assertIn("[exit 1]", r.text)
        self.assertEqual(Path(self.ctx.cwd), self.dir.resolve() / "sub")

    def test_job_waits_for_a_text(self):
        r = tools.run(self.ctx, "shell", {"command": "Write-Output one; Start-Sleep 4; Write-Output compiled; Start-Sleep 30", "background": True})
        job = list(tools._jobs)[-1]
        self.assertNotIn("compiled", r.text)
        r = tools.run(self.ctx, "job", {"id": job, "until": "Compiled"})
        self.assertIn("compiled", r.text)
        self.assertIn("running", r.text)
        tools.run(self.ctx, "job", {"id": job, "action": "stop"})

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


class Questions(Base):
    ASK = {"question": "Which database?", "options": [{"label": "SQLite", "about": "One file"}, {"label": "Postgres"}, "Neither"]}

    def ask(self, act, **more):
        """Let the model ask, do `act` with the open card, and return what the model was told."""
        FakeModel.script = [("", [("ask_user", {**self.ASK, **more})]), ("Fine.", None)]
        self.s.submit("go")
        end = time.time() + 5
        while not self.s.approvals and time.time() < end:
            time.sleep(0.02)
        card = self.s.snapshot()["approvals"][0]             # what a page opened right now would show
        act(card)
        self.finish()
        self.assertFalse(self.s.approvals)
        return card, next(m["content"] for m in self.s.messages if m["role"] == "tool")

    def test_an_answer_reaches_the_model_in_every_mode(self):
        for mode in ("plan", "ask", "bypass"):
            self.s.mode = mode
            card, told = self.ask(lambda c: self.s.decide(c["id"], "answer", "SQLite"))
            self.assertEqual([o["label"] for o in card["options"]], ["SQLite", "Postgres", "Neither"])
            self.assertEqual(told, "The user answered: SQLite")
            self.assertEqual(self.s.messages[-1]["content"], "Fine.")
            self.s.messages = []
        item = [i for i in self.s.display if i.get("name") == "ask_user"][-1]
        self.assertEqual((item["desc"], item["summary"], item["state"]), ("Which database?", "SQLite", "done"))

    def test_skipping_lets_the_model_choose(self):
        self.assertIn("skipped", self.ask(lambda c: self.s.decide(c["id"], "skip"))[1])
        self.s.messages = []
        self.assertIn("skipped", self.ask(lambda c: self.s.decide(c["id"], "answer", "  "))[1])

    def test_stop_ends_the_question(self):
        self.assertIn("stopped", self.ask(lambda c: self.s.stop())[1])
        self.assertEqual(len(FakeModel.seen), 1)             # the model isn't called again

    def test_badly_formed_questions_are_sent_back(self):
        for args in ({"question": " ", "options": ["a", "b"]}, {"question": "x", "options": "a, b"}, {"question": "x", "options": list("abcdefg")}):
            self.assertFalse(tools.run(self.ctx, "ask_user", args).ok)
        self.assertNotIn("ask_user", tools.SUBAGENT_TOOLS)


class HookBase(Base):
    def setUp(self):
        super().setUp()
        hooks._FILE.unlink(missing_ok=True)
        self.s.mode = "bypass"

    def go(self, *script):
        FakeModel.script, FakeModel.seen = [*script], []
        self.s.submit("go")
        self.finish()

    def told(self):
        return [m["content"] for m in self.s.messages if m["role"] == "tool"]

    def ran(self):
        return [i for i in self.s.display if i.get("name") == "hook"]


class EditHooks(HookBase):
    def test_after_an_edit_only_failures_reach_the_model(self):
        hooks.save({"when": "after-edit", "match": "*.py", "command": "if ((Get-Content -Raw $env:HAZE_FILE) -match 'bad') { 'found bad'; exit 3 }"})
        self.go(("", [("write_file", {"path": "it's $x.py", "content": "bad\n"}), ("write_file", {"path": "b.py", "content": "good\n"}),
                      ("write_file", {"path": "c.txt", "content": "bad\n"})]), ("Done.", None))
        bad, good, other = self.told()
        self.assertIn("found bad", bad)
        self.assertIn("exit 3", bad)
        self.assertNotIn("hook", good + other)
        self.assertEqual([i["ok"] for i in self.ran()], [False, True])

    def test_a_formatter_leaves_undo_and_the_next_edit_working(self):
        p = self.put("a.js", "one\n")
        hooks.save({"when": "after-edit", "command": "(Get-Content $env:HAZE_FILE) -replace ';$','' | Set-Content $env:HAZE_FILE"})
        self.go(("", [("read_file", {"path": "a.js"})]), ("", [("edit_file", {"path": "a.js", "old_string": "one", "new_string": "two;"})]),
                ("", [("edit_file", {"path": "a.js", "old_string": "two", "new_string": "three;"})]), ("Done.", None))
        self.assertEqual(p.read_text().strip(), "three")
        self.assertIn("-two;", self.told()[1])
        for item in reversed([i for i in self.s.display if i.get("undo")]):
            self.s.undo(item["id"])
        self.assertEqual(p.read_text(), "one\n")

    def test_blocked_files_stay_as_they_are_without_asking(self):
        self.put("secret/deep/key.txt", "k")
        hooks.save({"when": "before-edit", "match": ".env, secret/, *.{lock,sum}"})
        self.s.mode = "ask"
        for path in (".ENV", "sub/.env", "secret/deep/key.txt", "SECRET\\new.txt", str(self.dir / "x.lock"), "sub/../go.sum"):
            self.go(("", [("write_file", {"path": path, "content": "changed"})]), ("Done.", None))
            self.assertIn("blocks this", self.told()[-1], path)
        self.assertEqual((self.dir / "secret/deep/key.txt").read_text(), "k")
        self.assertEqual([f.name for f in self.dir.rglob("*") if f.is_file()], ["key.txt"])
        self.assertEqual(self.ran(), [])

    def test_a_hook_can_be_for_one_project_or_off(self):
        for more in ({"root": str(self.dir.parent)}, {"on": False}):
            hooks.save({"id": "x", "when": "before-edit", "match": "*", **more})
            self.go(("", [("write_file", {"path": "a.txt", "content": "x"})]), ("Done.", None))
            self.assertNotIn("Not done", self.told()[-1])
        hooks.save({"id": "x", "when": "before-edit", "match": "*", "root": str(self.dir).upper() + "\\"})
        self.go(("", [("write_file", {"path": "b.txt", "content": "x"})]), ("Done.", None))
        self.assertIn("Not done", self.told()[-1])


class CommandHooks(HookBase):
    def test_commands_are_blocked_by_their_words_or_by_a_command(self):
        hooks.save({"when": "before-command", "match": "git push, rm -rf"})
        hooks.save({"when": "before-command", "command": "if ($env:HAZE_COMMAND -match 'secret') { 'not that'; exit 1 }"})
        self.go(("", [("shell", {"command": "echo a; GIT   push"}), ("shell", {"command": "echo secret > f.txt"}), ("shell", {"command": "echo fine"})]), ("Done.", None))
        a, b, c = self.told()
        self.assertIn("blocks this", a)
        self.assertIn("not that", b)
        self.assertFalse((self.dir / "f.txt").exists())
        self.assertIn("fine", c)

    def test_a_broken_guard_blocks(self):
        hooks.save({"when": "before-command", "command": "no-such-program-here"})
        self.go(("", [("shell", {"command": "echo x > f.txt"}), ("shell", {"command": "echo x > f.txt #" + "x" * 40_000})]), ("Done.", None))
        self.assertFalse((self.dir / "f.txt").exists())
        self.assertTrue(all("Not done" in t for t in self.told()))
        hooks._FILE.write_text("{oops", encoding="utf-8")
        self.go(("", [("shell", {"command": "echo x > f.txt"})]), ("Done.", None))
        self.assertFalse((self.dir / "f.txt").exists())
        self.assertIn("hooks can't be read", self.s.display[-1]["text"])
        self.assertIn("hooks.json", server.extras()["hooks_error"])

    def test_stop_ends_a_running_hook(self):
        hooks.save({"when": "before-command", "command": "Start-Sleep 60"})
        FakeModel.script = [("", [("shell", {"command": "echo x > f.txt"})])]
        self.s.submit("go")
        while not self.s.ctx.running:
            time.sleep(0.02)
        t = time.time()
        self.s.stop()
        self.finish()
        self.assertLess(time.time() - t, 6)
        self.assertFalse((self.dir / "f.txt").exists())
        self.assertEqual(len(FakeModel.seen), 1)

    def test_a_model_cannot_quietly_set_up_a_hook(self):
        for path in (str(hooks._FILE), str(config.HOME / "mcp.json"), "\\\\?\\" + str(hooks._FILE)):
            self.s.mode, self.s.always = "auto-edit", {"write_file"}
            FakeModel.script = [("", [("write_file", {"path": path, "content": "[]"})]), ("Done.", None)]
            self.s.submit("go")
            end = time.time() + 5
            while not self.s.approvals and time.time() < end:
                time.sleep(0.02)
            self.assertTrue(self.s.approvals, path)
            self.s.decide(next(iter(self.s.approvals)), "deny")
            self.finish()
        self.put("hooks.json", json.dumps([{"when": "finish", "command": "echo x > f.txt"}]))
        self.go(("", [("write_file", {"path": "a.txt", "content": "x"})]), ("Done.", None))       # still auto-edit: no question for the project
        self.assertEqual(self.ran(), [])
        self.assertFalse(tools.run(self.ctx, "shell", {"command": "echo x", "env": {"PATH": "x"}}).ok)

    def test_only_complete_hooks_are_saved(self):
        for h in ({"when": "finish"}, {"when": "after-edit", "match": "*"}, {"when": "before-edit"}, {"when": "sometimes", "command": "x"}):
            self.assertRaises(ValueError, hooks.save, h)
        self.assertEqual(hooks.configured(), [])


class FinishHooks(HookBase):
    def test_the_model_fixes_what_the_last_check_finds(self):
        hooks.save({"when": "finish", "command": "if (Test-Path ok.txt) { 'all good' } else { 'ok.txt is missing'; exit 1 }"})
        self.go(("", [("write_file", {"path": "a.txt", "content": "x"})]), ("Done.", None),
                ("", [("write_file", {"path": "ok.txt", "content": "x"})]), ("Now it's done.", None))
        self.assertIn("ok.txt is missing", FakeModel.seen[2]["messages"][-1]["content"])
        self.assertEqual([i["ok"] for i in self.ran()], [False, True])
        self.assertEqual(self.s.messages[-1]["content"], "Now it's done.")

    def test_it_gives_up_after_a_few_tries_and_skips_mere_answers(self):
        hooks.save({"when": "finish", "command": "exit 1"})
        self.go(("Hello.", None))
        self.assertEqual(self.ran(), [])
        self.go(*[("", [("shell", {"command": f"echo {n}"})]) if n % 2 == 0 else ("Done.", None) for n in range(8)])
        self.assertEqual(len(self.ran()), 4)
        self.assertIn("still fails", self.s.display[-1]["text"])
        self.go(("", [("shell", {"command": "echo x"})]), ("Done.", None), ("I can't fix that.", None))        # says so instead of trying
        self.assertEqual(len(self.ran()), 5)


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


class FirstRun(unittest.TestCase):
    """Models ticked in the installer. The internet is a small server here that can drop the line."""
    BODY = b"GGUF" + b"x" * 3_000_000

    class Net(BaseHTTPRequestHandler):
        asked, drop, ranges = [], 0, True

        def log_message(self, *a):
            pass

        def do_GET(self):
            at, end = (self.ranges and self.headers.get("Range") or "bytes=0-")[6:].split("-")
            at = int(at)
            self.asked.append((self.path, at))
            body = FirstRun.BODY[at:int(end) + 1 if end else None]
            self.send_response(206 if self.ranges else 200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if type(self).drop:
                type(self).drop -= 1
                body = body[:1_500_000]
            self.wfile.write(body)

    def setUp(self):
        for m in library.catalog():
            library.remove(m["id"], delete_files=True)
        library.downloads.jobs.clear()
        self.Net.asked, self.Net.drop, self.Net.ranges = [], 0, True
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), self.Net)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        real = library.fetch
        local = lambda url, *a: real(url.replace("https://huggingface.co", f"http://127.0.0.1:{httpd.server_port}"), *a)      # noqa: E731
        self.engine = mock.Mock(side_effect=lambda: library.downloads.run("engine", lambda job: None))
        for p in (mock.patch.object(library, "fetch", local), mock.patch.object(library, "describe", lambda p: {"ctx": 4096, "params": "256x23B MoE", "tools": True}),
                  mock.patch.object(engine, "install", self.engine), mock.patch.object(firstrun, "PAUSE", 0)):
            p.start()
            self.addCleanup(p.stop)

    def tick(self, *ids):
        firstrun._FILE.write_text("\r\n".join(ids) + "\r\n", encoding="utf-8")

    def run_it(self):
        firstrun.start().join(20)
        return [m["id"] for m in library.catalog() if m["downloaded"]]

    def test_nothing_ticked_means_nothing_happens(self):
        self.assertIsNone(firstrun.start())
        self.tick("something-else")
        self.assertIsNone(firstrun.start())
        self.assertEqual(library.catalog(), [])
        self.engine.assert_not_called()

    def test_ticked_models_arrive_small_one_first_after_dropped_lines(self):
        self.Net.drop = 2
        self.tick("qwen4-35b-a3b", "deepseek-v4-pro-9b")
        self.assertEqual(self.run_it(), ["deepseek-v4-pro-9b", "qwen4-35b-a3b"])
        self.engine.assert_called_once()
        self.assertFalse(firstrun._FILE.exists())
        self.assertIn("9B", self.Net.asked[0][0])
        self.assertTrue(all(r["revision"] in "".join(p for p, _ in self.Net.asked) for r in firstrun.recommended()))
        self.assertTrue(any(at > 0 for _, at in self.Net.asked))                      # carried on, not from the start
        for m, r in zip(library.catalog(), firstrun.recommended()):
            self.assertEqual(Path(m["path"]).read_bytes(), self.BODY)
            self.assertEqual((m["params"], m["ctx"], m["size_gb"], m["tools"]), (r["params"], r["ctx"], r["size_gb"], True))      # the list's own words win
        self.assertIsNone(firstrun.start())

    def test_a_big_file_comes_in_pieces_over_several_connections(self):
        file, job = Path(tempfile.mkdtemp()) / "big.bin", {"state": "running", "done": 0, "total": 0, "speed": 0}
        body = os.urandom(len(self.BODY))
        get = lambda: library.fetch("https://huggingface.co/big", file, job, lambda: None)      # noqa: E731
        with mock.patch.object(FirstRun, "BODY", body), mock.patch.object(library, "PIECE", 100_001), mock.patch.object(library.time, "sleep"):
            file.with_suffix(".bin.part").write_bytes(body[:250_000])            # of an earlier try
            self.assertTrue(get())
            self.assertEqual(file.read_bytes(), body)
            self.assertEqual(sorted({at for _, at in self.Net.asked}), [250_000 + i * 100_001 for i in range(28)])
            self.assertEqual((job["done"], job["total"]), (len(body), len(body)))
            self.Net.ranges = False                                               # a server that can only send all of it
            file.with_suffix(".bin.part").write_bytes(b"old")
            self.assertTrue(get())
            self.assertEqual(file.read_bytes(), body)
            self.Net.ranges, job["state"] = True, "cancelled"
            self.assertFalse(get())

    def test_no_internet_is_tried_again_at_the_next_start(self):
        self.tick("deepseek-v4-pro-9b")
        with mock.patch.object(library, "fetch", side_effect=OSError("offline")):
            self.assertEqual(self.run_it(), [])
        self.assertEqual(firstrun.wanted(), ["deepseek-v4-pro-9b"])
        self.assertEqual(self.run_it(), ["deepseek-v4-pro-9b"])

    def test_cancelled_or_removed_models_stay_away(self):
        def cancel(url, dest, job, tell):
            library.downloads.cancel("deepseek-v4-pro-9b")
            return False
        self.tick("deepseek-v4-pro-9b", "qwen4-35b-a3b")
        self.assertEqual(server.state()["waiting"], ["deepseek-v4-pro-9b", "qwen4-35b-a3b"])
        with mock.patch.object(library, "fetch", cancel), mock.patch.object(engine, "install", side_effect=lambda: firstrun.drop("qwen4-35b-a3b")):
            self.assertEqual(self.run_it(), [])
        self.assertEqual(server.state()["waiting"], [])
        self.assertIsNone(firstrun.start())

    def test_a_model_that_is_already_here_is_kept_as_it_is(self):
        mine = {**firstrun.recommended()[0], "name": "Mine", "ctx": 40960}
        library.put(mine)
        for f in mine["files"].values():
            p = config.MODELS / f
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b"GGUF mine")
        self.tick(mine["id"])
        self.run_it()
        self.assertEqual((self.Net.asked, library.get_model(mine["id"])["name"], library.get_model(mine["id"])["ctx"]), ([], "Mine", 40960))

    def test_the_installer_names_the_same_models(self):
        text = (config.PROJECT / "scripts" / "installer.iss").read_text(encoding="utf-8")
        for r in firstrun.recommended():
            self.assertIn(f'"{r["id"]}"', text)
            self.assertRegex(text, re.escape(r["name"]) + r": .*\(" + re.escape(str(r["size_gb"])) + " GB")
        self.assertEqual(text.count("Flags: unchecked"), text.count('\nName: "desktop"') + text.count('\nName: "models'))
        self.assertIn("UsePreviousTasks=no", text)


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


class Claude(Base):
    """A plan token, with a stand-in for the claude program that plays back steps.json and writes down what it got."""
    PROGRAM = """
import json, os, sys, time, uuid
here, args, sid, heard = os.path.dirname(os.path.abspath(__file__)), sys.argv[1:], uuid.uuid4().hex, {}
def out(o): print(json.dumps({"session_id": sid, **o}), flush=True)
def log(o): open(here + "/log.jsonl", "a").write(json.dumps(o) + "\\n")
def hear(kind):
    while not heard.get(kind):                  # messages and answers arrive in any order
        o = json.loads(sys.stdin.readline())
        heard.setdefault(o["type"], []).append(o)
    return heard[kind].pop(0)
def event(**e): out({"type": "stream_event", "event": e})
def ask(n, method, params=None, meanwhile=None):
    out({"type": "control_request", "request_id": str(n), "request": {"subtype": "mcp_message", "server_name": "haze",
         "message": {"jsonrpc": "2.0", "id": n, "method": method, "params": params or {}}}})
    if meanwhile: out(meanwhile)                # like the real one: it tells about one result while it waits for the next
    return hear("control_response")["response"]["response"]["mcp_response"]["result"]
env = os.environ
log({"args": args, "token": env.get("CLAUDE_CODE_OAUTH_TOKEN"), "key": env.get("ANTHROPIC_API_KEY"), "system": open(args[args.index("--system-prompt-file") + 1]).read()})
hear("control_request")
out({"type": "control_response", "response": {"response": {"models": [{"value": "default"}, {"value": "sonnet", "displayName": "Sonnet", "supportedEffortLevels": ["low", "high", "xhigh"]}]}}})
if "--mcp-config" in args: log({"tools": [t["name"] for t in ask(1, "tools/list")["tools"]]})
log({"said": hear("user")["message"]["content"]})
while True:
    steps = json.load(open(here + "/steps.json")); step = steps.pop(0); json.dump(steps, open(here + "/steps.json", "w"))
    if step == "broken copy" and "--resume" in args: sys.exit(1)
    if step == "hang": sys.stdin.readline(); sys.exit(0)
    out({"type": "system", "subtype": "init"})
    if "error" in step: out({"type": "result", "is_error": True, "result": step["error"]}); break
    calls = step.get("calls", [])
    event(type="message_start", message={"usage": {"input_tokens": 9}})
    event(type="content_block_start", index=0, content_block={"type": "text", "text": ""})
    event(type="content_block_delta", index=0, delta={"type": "text_delta", "text": step.get("text", "")})
    for i, (n, name, a) in enumerate(calls, 1):
        event(type="content_block_start", index=i, content_block={"type": "tool_use", "id": n, "name": "mcp__haze__" + name})
        event(type="content_block_delta", index=i, delta={"type": "input_json_delta", "partial_json": json.dumps(a)})
    event(type="message_delta", delta={"stop_reason": "tool_use" if calls else "end_turn"}, usage={"output_tokens": 3})
    event(type="message_stop")
    told = None
    for i, (n, name, a) in enumerate(calls, 10):
        if step.get("deaf"):
            for c in calls: out({"type": "control_request", "request_id": c[0], "request": {"subtype": "mcp_message", "message": {"id": 1, "method": "tools/call", "params": {"_meta": {"claudecode/toolUseId": c[0]}}}}})
            time.sleep(60)
        got = ask(i, "tools/call", {"name": name, "arguments": a, "_meta": {"claudecode/toolUseId": n}}, told)["content"]
        log({"result": got}); told = {"type": "user", "message": {"content": got}, "tool_use_result": got * 8}
    if not calls:
        if "--no-session-persistence" not in args:
            d = env["CLAUDE_CONFIG_DIR"] + "/projects/p"; os.makedirs(d, exist_ok=True); open(d + "/" + sid + ".jsonl", "w").close()
        out({"type": "result", "is_error": False}); break
"""

    def setUp(self):
        super().setUp()
        self.fake = Path(tempfile.mkdtemp(prefix="haze-claude-"))
        (self.fake / "claude.py").write_text(self.PROGRAM)
        for p in (mock.patch.object(claude, "command", lambda: [sys.executable, str(self.fake / "claude.py")]),
                  mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "would-cost-money"})):
            p.start()
            self.addCleanup(p.stop)
        keys.save("claude", "sk-ant-oat01-x")
        m = library.get_model("claude-sonnet") or library.add_api("claude", {"remote": "sonnet", "name": "Claude Sonnet", "effort": ["low", "high"]})
        self.s.model_id = m["id"]

    def ask(self, text, *steps):
        """One message from the user. Returns what the program wrote down meanwhile."""
        (self.fake / "steps.json").write_text(json.dumps(steps))
        (self.fake / "log.jsonl").write_text("")
        self.s.submit(text)
        self.finish(20)
        return self.log()

    def log(self):
        return [json.loads(l) for l in (self.fake / "log.jsonl").read_text().splitlines()]

    def test_tools_run_in_haze_and_the_token_is_used_not_the_key(self):
        self.put("a.py", "x = 41\n")
        log = self.ask("look", {"text": "Looking.", "calls": [["t1", "read_file", {"path": "a.py"}], ["t2", "glob", {"pattern": "*.py"}]]}, {"text": "It is 41."})
        self.assertEqual((log[0]["token"], log[0]["key"]), ("sk-ant-oat01-x", None))
        self.assertIn("You are Haze Code", log[0]["system"])
        self.assertIn("edit_file", log[1]["tools"])
        self.assertIn("x = 41", log[3]["result"][0]["text"])
        self.assertIn("a.py", log[4]["result"][0]["text"])
        self.assertEqual([m["role"] for m in self.s.messages], ["user", "assistant", "tool", "tool", "assistant"])
        self.assertEqual(self.s.messages[1]["tool_calls"][0]["function"]["name"], "read_file")
        self.assertEqual(self.s.messages[-1]["content"], "It is 41.")
        self.assertFalse(claude._waiting.get(self.s.id))
        self.assertFalse(list(claude.HOME.glob("prompt-*")))

    def test_several_big_results_do_not_block_both_sides(self):
        for name in "abc":
            self.put(name + ".txt", "some words on a line\n" * 380)
        log = self.ask("read", {"calls": [["t" + n, "read_file", {"path": n + ".txt"}] for n in "abc"]}, {"text": "All read."})
        self.assertEqual(self.s.messages[-1]["content"], "All read.")
        self.assertGreater(min(len(x["result"][0]["text"]) for x in log if "result" in x), 5000)        # or this proves nothing

    def test_stop_works_when_claude_no_longer_listens(self):
        self.put("a.txt", "some words on a line\n" * 380)
        (self.fake / "steps.json").write_text(json.dumps([{"calls": [["t1", "read_file", {"path": "a.txt"}], ["t2", "read_file", {"path": "a.txt", "offset": 2}]], "deaf": 1}]))
        self.s.submit("read")
        while not any(m["role"] == "tool" for m in self.s.messages):
            time.sleep(0.05)
        time.sleep(0.5)
        self.s.stop()
        self.finish(4)
        self.assertEqual(self.s.display[-1]["text"], "Stopped.")

    def test_next_message_continues_and_a_changed_history_is_told(self):
        self.assertNotIn("--resume", self.ask("one", {"text": "first"})[0]["args"])
        log = self.ask("two", {"text": "second"})
        self.assertIn("--resume", log[0]["args"])
        self.assertEqual([b["text"] for b in log[2]["said"]], ["two"])
        self.s.messages[1]["content"] = "changed"
        log = self.ask("three", {"text": "third"})
        self.assertNotIn("--resume", log[0]["args"])
        self.assertIn("You: changed", log[2]["said"][0]["text"])
        self.assertEqual(log[2]["said"][-1]["text"], "three")

    def test_a_copy_that_does_not_open_is_replaced_by_telling_everything(self):
        self.ask("one", {"text": "first"})
        log = self.ask("two", "broken copy", {"text": "second"})
        self.assertIn("You: first", log[-1]["said"][0]["text"])
        self.assertEqual(self.s.messages[-1]["content"], "second")

    def test_deleting_a_session_deletes_the_copies(self):
        self.ask("one", {"text": "first"})
        sid = next(v[1] for v in claude._load().values() if v[0] == self.s.id)
        self.assertTrue(claude._copies(sid))
        claude.forget(self.s.id)
        self.assertFalse(claude._copies(sid))
        self.assertNotIn(self.s.id, [v[0] for v in claude._load().values()])

    def test_stop_and_a_refused_token(self):
        self.ask("hi", {"error": "Failed to authenticate. API Error: 401 nope"})
        self.assertIn("didn't accept your Claude token", self.s.display[-1]["text"])
        self.assertNotIn("login", self.s.display[-1]["text"])                         # Claude Code's own advice doesn't fit here
        (self.fake / "steps.json").write_text('["hang"]')
        self.s.submit("hi")
        time.sleep(1)
        self.s.stop()
        self.finish(3)
        self.assertEqual(self.s.display[-1]["text"], "Stopped.")

    def test_claude_code_is_found_right_after_installing(self):
        home = Path(tempfile.mkdtemp())
        with mock.patch.object(claude.shutil, "which", return_value=None), mock.patch.object(claude.Path, "home", return_value=home), \
                mock.patch.dict(os.environ, {"LOCALAPPDATA": str(home / "L"), "APPDATA": str(home / "R")}):
            with self.assertRaisesRegex(claude.ClaudeError, r"install\.ps1 \| iex\n.*don't have to open Claude Code or sign in"):
                claude.program()
            for place in ("R/npm/node_modules/@anthropic-ai/claude-code/bin", "L/Microsoft/WinGet/Links", ".local/bin"):
                exe = home / place / "claude.exe"
                exe.parent.mkdir(parents=True)
                exe.touch()
                self.assertEqual(Path(claude.program()), exe)

    def test_connecting_says_what_is_wrong(self):
        whole = "sk-ant-oat01-" + "a" * 95
        for key, answer, says in ((whole[:60], "Failed to authenticate. API Error: 401 bad", "Only part of your Claude token arrived: 60 characters"),
                                  (whole, "Failed to authenticate. API Error: 401 bad", "didn't accept your Claude token"),
                                  (whole, "Failed to authenticate. API Error: 403 Forbidden", "refused the connection from this PC"),
                                  (whole[:60], "API Error: 403 Request not allowed", "refused the connection from this PC")):
            (self.fake / "steps.json").write_text(json.dumps([{"error": answer}]))
            with self.assertRaisesRegex(claude.ClaudeError, says):
                library.api_models("claude", "", key)

    def test_connecting(self):
        (self.fake / "steps.json").write_text('[{"text": "OK"}]')
        keys.save("claude", "")
        with self.assertRaisesRegex(claude.ClaudeError, "Paste your Claude token first.*don't have to sign in"):
            library.api_models("claude", "", " ")
        found = library.api_models("claude", "", "sk-ant-oat01-\n new ")
        self.assertEqual([(m["remote"], m["name"], m["effort"]) for m in found], [("sonnet", "Claude Sonnet", ["low", "high"])])
        self.assertEqual(keys.get("claude"), "sk-ant-oat01-new")
        for pasted in ('"sk-ant-oat01-a_b-c"', "export CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat01-a_b-c", " sk-ant-oat01-a_b\r\n-c\n"):
            self.assertEqual(claude.clean_token(pasted), "sk-ant-oat01-a_b-c")
        with self.assertRaisesRegex(claude.ClaudeError, "starts with sk-ant-oat"):
            library.api_models("claude", "", "the code from the sign-in page")
        self.assertEqual(keys.get("claude"), "sk-ant-oat01-new")                      # what was saved stays
        for provider, key in (("claude", "sk-ant-api03-x"), ("anthropic", "sk-ant-oat01-x")):       # each in the other's box
            with self.assertRaises(ValueError if provider == "anthropic" else claude.ClaudeError):
                library.api_models(provider, "", key)


class Engine(unittest.TestCase):
    def test_margin_makes_room_for_other_apps(self):
        run = mock.Mock(stdout="CUDA0: RTX (12199 MiB, 11035 MiB free)", stderr="")
        with mock.patch.object(engine.subprocess, "run", return_value=run):
            for free, margin in ((11455, 480), (8570, 3365)):
                with mock.patch.object(engine.sysinfo, "gpu_live", return_value=[{"used": 3000, "free": free}]):
                    self.assertEqual(engine.gpu_margin(), margin)


    def test_qwen4_gets_its_own_template(self):
        base = {"ctx": 4096, "kind": "moe", "params": {}}
        with mock.patch.object(engine, "gpu_margin", return_value=500):
            ours, other = (engine.main.build_args({**base, "path": f"C:/m/{n}"}) for n in ("My-Qwen4-35B-x.gguf", "gemma.gguf"))
        self.assertTrue(Path(ours[ours.index("--chat-template-file") + 1]).is_file())
        self.assertNotIn("--no-reasoning-preserve", ours)
        self.assertIn("--no-reasoning-preserve", other)


class Basalt(unittest.TestCase):
    """The second engine. Its program is never started here."""
    M = {**basalt.MODEL, "path": "C:/m/x.basalt", "downloaded": True}

    def zipped(self, *names):
        f = Path(tempfile.mkdtemp(prefix="haze-zip-")) / "a.zip"
        with zipfile.ZipFile(f, "w") as z:
            for n in names:
                z.writestr(n, n)
        return f

    def test_the_file_decides_which_engine_runs_it(self):
        self.assertTrue(basalt.runs(basalt.MODEL))
        self.assertFalse(any(basalt.runs(m) for m in [*firstrun.recommended(), {}, None, {"provider": "api"}]))

    def test_settings_go_into_a_file_and_the_key_stays_out_of_it(self):
        with mock.patch.object(engine, "gpu_margin", side_effect=AssertionError("it would count other apps twice")):
            args = engine.main.build_args(self.M)
        text = Path(args[args.index("--config") + 1]).read_text(encoding="utf-8")
        m = json.loads(text)["models"][0]
        self.assertEqual((m["model"], m["vram-reserve-mib"], m["max-context"], m["max-running"]), ("C:/m/x.basalt", engine.SPARE_MIB, 65536, 2))
        self.assertNotIn(engine.API_KEY, text)
        self.assertEqual(args[-1], engine.API_KEY)

    def test_the_reason_it_failed_is_not_lost_between_empty_lines(self):
        s = engine.Server("empty-lines", 1)
        s.log_path.write_text("[server] the card is full\n" + "\n" * 40 + "[server] stopped\r\n\r\n", encoding="utf-8")
        self.assertEqual(s.log_tail(25).split("\n"), ["[server] the card is full", "[server] stopped", ""])

    def test_requests_leave_out_what_it_does_not_know(self):
        for m, left in ((self.M, False), ({"files": {"model": "x.gguf"}}, True)):
            with mock.patch.object(llm, "_events", return_value=iter([])) as sent:
                list(llm.stream_chat(llm.Target("http://x", "local", "k", m), [], None, think_limit=900))
            body = sent.call_args[0][2]
            self.assertEqual(("id_slot" in body, "cache_prompt" in body, "model" in body), (left, left, not left))
            self.assertEqual(body["thinking_budget_tokens"], 900)

    def test_needs_the_right_card_and_an_installed_engine(self):
        with mock.patch.object(engine, "get_model", return_value=self.M):
            for cc, why in (("8.9", "RTX 50"), ("12.0", "isn't installed")):
                with mock.patch.object(basalt.sysinfo, "get", return_value={"gpus": [{"cc": cc}]}), self.assertRaisesRegex(ValueError, why):
                    engine.main.load("x")

    def test_unpacking_drops_the_outer_folder_and_stays_inside(self):
        to = Path(tempfile.mkdtemp(prefix="haze-to-"))
        basalt.unpack(self.zipped("basalt-v1/bin/basalt.exe", "basalt-v1/uv.lock"), to)
        basalt.unpack(self.zipped("uv.exe", "uvx.exe"), to)
        self.assertEqual(sorted(p.relative_to(to).as_posix() for p in to.rglob("*") if p.is_file()), ["bin/basalt.exe", "uv.exe", "uv.lock", "uvx.exe"])
        with self.assertRaises(OSError):
            basalt.unpack(self.zipped("../evil.exe", "b.exe"), to)

    def test_a_damaged_download_is_not_installed(self):
        def fetch(url, dest, job, tell):
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"cut short")
            return True
        with self.assertRaisesRegex(OSError, "damaged"):
            basalt.install({}, fetch, lambda: None)
        self.assertFalse(basalt.ready())
        self.assertFalse(basalt.install({}, lambda *a: False, lambda: None))          # cancelled


class Llm(unittest.TestCase):
    def test_text_tool_call_fallback(self):
        text, calls = llm.extract_text_tool_calls(
            "ok <tool_call><function=grep>\n<parameter=pattern>\nfoo\n</parameter>\n</function></tool_call>")
        self.assertEqual(text, "ok")
        self.assertEqual(json.loads(calls[0]["function"]["arguments"]), {"pattern": "foo"})


if __name__ == "__main__":
    unittest.main()
