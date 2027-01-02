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
from haze import agent, basalt, checks, config, engine, firstrun, hooks, library, llm, mcp, server, skills, stacks, tools, web  # noqa: E402


class FakeModel(BaseHTTPRequestHandler):
    """Plays back FakeModel.script, one entry per request. 'hang' never answers."""
    script, seen = [], []

    def log_message(self, *a):
        pass

    def do_POST(self):
        FakeModel.seen.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        step = FakeModel.script.pop(0)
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
                list(llm.stream_chat(llm.Target("http://x", "k", m), [], None, think_limit=1500, max_tokens=12000, **options))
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

    def test_online_models_of_older_versions_are_left_alone(self):
        cloud = {"id": "cloud", "name": "Cloud", "provider": "api", "style": "claude", "base": "", "key": "claude", "remote": "x", "ctx": 200000}
        file = config.MODELS / "own.gguf"
        file.write_bytes(b"GGUF")
        self.addCleanup(file.unlink)
        library.put(cloud)
        self.addCleanup(library.remove, "cloud")
        self.assertEqual((library.catalog(), library.usable("cloud")), ([], ""))
        library.put({"id": "own", "name": "Own", "files": {"model": str(file)}, "ctx": 4096})
        config.save_settings(model="cloud")
        self.assertEqual(([m["id"] for m in server.state()["models"]], server.state()["settings"]["model"]), (["own"], "own"))
        s = agent.Session(tempfile.mkdtemp())
        s.model_id, s.messages = "cloud", [{"role": "assistant", "content": "hi", "thinking_blocks": [{"type": "thinking"}]}]
        s.save()
        old = agent.Session.load(s.id)
        self.assertEqual((old.model_id, old.messages), ("own", [{"role": "assistant", "content": "hi"}]))
        library.change("own", name="Mine")
        self.assertIn(cloud, library._load())                            # still in the file, for if they come back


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


class Checks(Base):
    def test_finds_what_is_wrong(self):
        self.put("there.css", "")
        for name, text, want in (("a.py", "def f(:\n", "line 1"), ("b.json", '{"a": 1,}', "line 1"), ("ok.py", "x = 1\n", ""), ("ok.json", "[1]", ""),
                                 ("c.html", '<link rel="stylesheet" href="there.css"><img src="gone.png">', "gone.png doesn't exist"),
                                 ("d.html", '<p id="a"></p><p id="a"></p>', "used twice"),
                                 ("ok.html", '<script src="https://x.y/z.js"></script><img src="{{ url }}"><a href="later.html">x</a><img src="/static/a.png">', "")):
            found = "\n".join(checks.look(self.put(name, text)))
            self.assertIn(want, found) if want else self.assertEqual(found, "", name)

    def test_javascript(self):
        if not checks.shutil.which("node"):
            self.skipTest("no Node on this PC")
        self.assertIn("SyntaxError", "".join(checks.look(self.put("a.js", "const a = ;\n"))))
        self.assertEqual(checks.look(self.put("b.js", "import x from './x.js';\nexport default x;\n")), [])
        self.assertIn("line 3", "".join(checks.look(self.put("c.html", "<p>\n<script>\nlet a = ;\n</script>"))))

    def test_old_mistakes_are_left_alone(self):
        p = self.put("a.py", "def f(:\n")
        self.assertEqual(checks.run([str(p)], {str(p): "def f(:\n"}, lambda x: x.name), "")
        self.assertIn("a.py, line 1", checks.run([str(p)], {str(p): "x = 1\n"}, lambda x: x.name))
        self.assertEqual(checks.run([str(self.dir / "gone.py")], {}, lambda x: x.name), "")

    def test_the_model_is_sent_back(self):
        self.s.mode = "bypass"
        FakeModel.script = [("", [("write_file", {"path": "a.py", "content": "def f(:\n"})]), ("Done.", []),
                            ("", [("write_file", {"path": "a.py", "content": "x = 1\n"})]), ("Fixed.", [])]
        self.s.submit("make a.py")
        self.finish()
        self.assertEqual((self.dir / "a.py").read_text(), "x = 1\n")
        self.assertIn("a.py, line 1", FakeModel.seen[2]["messages"][-1]["content"])
        self.assertEqual(FakeModel.script, [])


class Stacks(Base):
    def setUp(self):
        super().setUp()
        config.MODELS.mkdir(parents=True, exist_ok=True)
        for i in ("one", "two", "three"):
            (config.MODELS / f"{i}.gguf").touch()
            library.put({"id": i, "name": i.title(), "files": {"model": f"{i}.gguf"}, "ctx": 32768, "kind": "moe", "size_gb": 1, "thinking": True})
        for s in stacks.catalog():
            stacks.remove(s["id"])
        self.stack = stacks.put("Pair", {"build": "one", "check": "two"})
        self.s.model_id, self.s.mode = self.stack["id"], "bypass"
        self.used = []
        self.s._ensure_model = lambda: self.used.append(self.s.model()["id"]) or True
        self.build = [("", [("write_file", {"path": "a.py", "content": "def add(a, b):\n    total = a - b\n    return total\n"})]), ("Built it.", [])]

    def tearDown(self):
        for i in ("one", "two", "three"):
            library.remove(i)

    def test_what_a_stack_may_be(self):
        for name, roles in (("", {"build": "one"}), ("X", {"check": "one"}), ("X", {"build": "nope"}), ("pair", {"build": "one"})):
            with self.assertRaises(ValueError):
                stacks.put(name, roles)
        stacks.put("Pair", {"build": "two"}, self.stack["id"])
        self.assertEqual(stacks.model_for(self.stack["id"]), "two")
        self.assertEqual(stacks.model_for(self.stack["id"], "check"), "two")
        self.assertEqual(stacks.model_for("one", "check"), "one")
        library.remove("two")
        self.assertIsNone(stacks.get(self.stack["id"]))                        # no builder any more
        self.assertIn(stacks.usable(self.stack["id"]), ("one", "three"))

    def test_who_looks_at_what(self):
        self.assertEqual(stacks.called_for(["a.py"], "x = 1"), ["check"])
        self.assertEqual(stacks.called_for(["a.css"], "password = x"), ["check", "design", "security"])
        self.assertEqual(stacks.stages(self.stack["id"], ["check", "design"]), [("two", ["check", "design"])])
        full = stacks.put("Three", {"build": "one", "check": "two", "security": "three", "design": "one"})["id"]
        self.assertEqual(stacks.stages(full, ["check", "design", "security"]), [("two", ["check"]), ("three", ["security"])])
        self.assertEqual(stacks.stages("one", ["check"]), [])

    def test_the_checker_takes_over_and_the_builder_hears_of_it(self):
        FakeModel.script = self.build + [("", [("read_file", {"path": "a.py"})]), ("", [("edit_file", {"path": "a.py", "old_string": "a - b", "new_string": "a + b"})]),
                                         ("add() adds now.", []), ("Hello again.", [])]
        self.s.submit("write add(a, b) in a.py")
        self.finish()
        self.assertEqual(self.used, ["one", "two"])
        self.assertIn("a + b", (self.dir / "a.py").read_text())
        first = FakeModel.seen[2]["messages"]
        self.assertEqual(len(first), 2)                                        # a conversation of its own
        self.assertIn("# Your part", first[0]["content"])
        self.assertIn("write add(a, b) in a.py", first[1]["content"])
        self.assertIn("+    total = a - b", first[1]["content"])
        self.assertEqual(self.s.display[-1]["text"], "add() adds now.")
        self.assertNotIn("# Your part", self.s.system)
        self.assertEqual(self.s.messages[-1]["content"], "Built it.")
        self.s.submit("hi")
        self.finish()
        told = FakeModel.seen[-1]["messages"][-1]["content"]
        self.assertIn("edited a.py", told)
        self.assertIn("add() adds now.", told)
        self.assertEqual(self.used[-1], "one")

    def test_the_architect_plans_and_the_builder_builds(self):
        sid = stacks.put("Planned", {"build": "one", "plan": "two"})["id"]
        self.s.model_id, self.s.mode = sid, "ask"
        self.s.set_mode("plan")
        FakeModel.script = [("1. a.py: add(a, b)", [])]
        self.s.submit("write add")
        self.finish()
        self.assertEqual(self.used, ["two"])
        self.assertTrue(self.s.snapshot()["plan"])
        self.s.before_plan = "bypass"
        FakeModel.script = self.build[:]
        self.s.build_plan()
        self.finish()
        self.assertEqual(self.used[1:], ["one"])
        sent = json.dumps(FakeModel.seen[1]["messages"])
        self.assertIn("1. a.py: add(a, b)", sent)                              # the plan itself, word for word
        self.assertIn("Plan mode is off", sent)
        self.assertNotIn("# Your part", sent)
        self.assertEqual((self.s.mode, self.s.plan), ("bypass", ""))
        with self.assertRaises(RuntimeError):
            self.s.build_plan()

    def test_the_checker_sees_the_plan(self):
        self.s.plan, self.s.before_plan = "1. a.py: add(a, b) adds", "bypass"
        FakeModel.script = self.build + [("Fine.", [])]
        self.s.build_plan()
        self.finish()
        self.assertIn("1. a.py: add(a, b) adds", FakeModel.seen[2]["messages"][1]["content"])

    def test_planning_every_request(self):
        sid = stacks.put("Planned", {"build": "one", "plan": "two"})["id"]
        self.s.model_id = sid
        FakeModel.script = [("1. Do it.", [])] + self.build
        with mock.patch.object(agent, "AUTO_PLAN", True):
            self.s.submit("go")
            self.finish()
        self.assertEqual(self.used, ["two", "one"] if len(self.used) == 2 else ["one", "two", "one"])
        self.assertIn("1. Do it.", FakeModel.seen[1]["messages"][-1]["content"])
        self.assertNotIn("write_file", json.dumps(FakeModel.seen[0]["tools"]))

    def test_the_builder_comes_back(self):
        loaded, status = [], engine.main.status()
        FakeModel.script = self.build + [("Fine.", [])]
        with mock.patch.object(engine.main, "load", loaded.append), mock.patch.object(engine.main, "status", lambda: {**status, "model": self.used[-1]}):
            self.s.submit("go")
            self.finish()
        self.assertEqual(loaded, ["one"])
        # when a stack is removed, its builder goes on
        agent.sessions.adopt(self.s)
        agent.sessions.replace_model(self.stack["id"], "one")
        self.assertEqual(self.s.model_id, "one")

    def test_a_note_from_during_a_stage_is_kept(self):
        with self.s._as("two", ["check"]):
            self.s.set_mode("ask")
        self.assertTrue(any(n.startswith("Ask mode") for n in self.s.pending_notes))
        self.s.mode = "bypass"

    def test_a_stuck_builder_is_relieved(self):
        self.put("b.txt", "hello")
        look = [("", [("grep", {"pattern": f"x{i}"})], f"Maybe it is {i}.") for i in range(3)]
        FakeModel.script = look + [("", [("write_file", {"path": "a.py", "content": "x = 1\ny = 2\nz = 3\n"})]), ("Wrote it.", [])]
        with mock.patch.object(agent, "PATIENCE", 3):
            self.s.submit("write x")
            self.finish()
        self.assertEqual(FakeModel.script, [])
        self.assertEqual(self.used, ["one", "two"])                            # and no check by the same model afterwards
        told = FakeModel.seen[3]["messages"]
        self.assertIn("did not finish", told[0]["content"])
        self.assertIn("If the request is a question", told[0]["content"])
        self.assertIn("Maybe it is 2.", told[1]["content"])
        self.assertEqual(self.s.display[-1]["text"], "Wrote it.")
        self.assertIn("You got stuck", self.s.pending_notes[-1])
        self.assertFalse(self.s.stuck)

    def test_a_single_model_has_all_its_steps(self):
        self.s.model_id = "one"
        FakeModel.script = [("", [("grep", {"pattern": f"x{i}"})]) for i in range(5)] + [("Nothing there.", [])]
        with mock.patch.object(agent, "PATIENCE", 3):
            self.s.submit("look")
            self.finish()
        self.assertEqual(FakeModel.script, [])

    def test_an_answer_needs_no_checker(self):
        FakeModel.script = [("42.", [])]
        self.s.submit("what is 6 * 7?")
        self.finish()
        self.assertEqual(self.used, ["one"])

    def test_stop_during_a_stage(self):
        FakeModel.script = self.build + ["hang"]
        self.s.submit("go")
        for _ in range(100):
            if self.s.aside and len(FakeModel.seen) == 3:
                break
            time.sleep(0.05)
        self.s.save()                                                          # as if Haze Code closed now
        saved = json.loads(self.s.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["messages"][-1]["content"], "Built it.")
        self.s.stop()
        self.finish()
        self.assertIsNone(self.s.aside)
        self.assertEqual(self.s.messages[-1]["content"], "Built it.")
        self.assertEqual(self.s.model()["id"], "one")

    def test_a_checker_that_fails_to_load(self):
        self.s._ensure_model = lambda: self.s.model()["id"] == "one"
        FakeModel.script = list(self.build)
        self.s.submit("go")
        self.finish()
        self.assertEqual(self.s.messages[-1]["content"], "Built it.")
        self.assertFalse(self.s.busy)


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
        self.assertFalse(any(basalt.runs(m) for m in [*firstrun.recommended(), {}, None]))

    def test_settings_go_into_a_file_and_the_key_stays_out_of_it(self):
        with mock.patch.object(engine, "gpu_margin", side_effect=AssertionError("it would count other apps twice")):
            args = engine.main.build_args(self.M)
        text = Path(args[args.index("--config") + 1]).read_text(encoding="utf-8")
        m = json.loads(text)["models"][0]
        self.assertEqual((m["model"], m["vram-reserve-mib"], m["max-context"], m["max-running"]), ("C:/m/x.basalt", engine.SPARE_MIB, 65536, 2))
        self.assertNotIn(engine.API_KEY, text)
        self.assertEqual(args[-1], engine.API_KEY)

    def test_a_fuller_card_means_a_shorter_context(self):
        s, tried = engine.Server("fuller-card", 1), []

        def start(args, stdout, **_):
            tried.append(json.loads(Path(args[args.index("--config") + 1]).read_text(encoding="utf-8"))["models"][0]["max-context"])
            stdout.write("error: haze did not load: needs 1970 MiB, 1753 MiB available. Lower --max-context\n")
            return mock.Mock(pid=1)
        for fits, state in ((49152, "ready"), (0, "error")):
            tried.clear()
            s.model, s.state, s.ctx = self.M, "loading", 0
            with mock.patch.object(engine.subprocess, "Popen", side_effect=start), mock.patch.object(s, "_kill_stale"), \
                    mock.patch.object(s, "_wait_ready", side_effect=lambda p: tried[-1] == fits):
                s._boot(self.M, False)
            self.assertEqual(s.state, state)
            self.assertEqual(s.status()["ctx"], fits or 65536)
            self.assertEqual(tried, [65536, 49152] if fits else [65536, 49152, 32768, 24576])
        self.assertIn("Lower --max-context", s.error)
        with mock.patch.object(engine.main, "status", return_value={"model": "m", "ctx": 24576}), \
                mock.patch.object(agent.Session, "model", return_value={"id": "m", "ctx": 65536}):
            self.assertEqual(agent.Session(tempfile.mkdtemp(prefix="haze-t-")).ctx_limit(), 24576)

    def test_the_reason_it_failed_is_not_lost_between_empty_lines(self):
        s = engine.Server("empty-lines", 1)
        s.log_path.write_text("[server] the card is full\n" + "\n" * 40 + "[server] stopped\r\n\r\n", encoding="utf-8")
        self.assertEqual(s.log_tail(25).split("\n"), ["[server] the card is full", "[server] stopped", ""])

    def test_requests_leave_out_what_it_does_not_know(self):
        for m, left in ((self.M, False), ({"files": {"model": "x.gguf"}}, True)):
            with mock.patch.object(llm, "_events", return_value=iter([])) as sent:
                list(llm.stream_chat(llm.Target("http://x", "k", m), [], None, think_limit=900))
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
