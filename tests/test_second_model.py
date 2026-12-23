"""Tests of the calls that can run on Claude instead of Codex: the Herald (her family in cast.json), and the reading
check for flags and the second derivation of equations (second_model in lab.json).

    python3 -m unittest discover -s tests        (from the top of the app; no server, no model is called)

Small scripts named `claude` and `codex` stand in for the two command lines, in a folder that is put first on PATH.
Each writes down how it was called, and answers with the file named in STUB_ANSWER.
"""
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
from unittest import mock

warnings.simplefilter("ignore", ResourceWarning)
APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(APP, "tools")); sys.path.insert(0, os.path.join(APP, "app"))
TMP = tempfile.mkdtemp(prefix="lab-test-second-")
if "project" not in sys.modules:   # the tools read LAB_DIR once: with the other tests in one process, their Lab is used
    os.makedirs(os.path.join(TMP, "proj"))
    subprocess.run(["git", "init", "-q", os.path.join(TMP, "proj")], check=True)
    subprocess.run([sys.executable, os.path.join(APP, "lab.py"), "init", os.path.join(TMP, "proj"), "--name", "Test"], check=True, capture_output=True)
    os.environ["LAB_DIR"] = os.path.join(TMP, "proj", "lab")

import cards  # noqa: E402
import cast  # noqa: E402
import chatelaine  # noqa: E402
import project  # noqa: E402
import server  # noqa: E402

BIN = os.path.join(TMP, "bin")
CALLS, ANSWER = os.path.join(TMP, "calls.jsonl"), os.path.join(TMP, "answer")
STUB = f"""#!{sys.executable}
import json, os, sys
name, args = os.path.basename(sys.argv[0]), sys.argv[1:]
if args[:2] == ["login", "status"]:
    sys.exit(0)
text = sys.stdin.read() if name == "claude" else args[-1]
with open({CALLS!r}, "a") as f:
    f.write(json.dumps(dict(name=name, args=args, cwd=os.getcwd(), files=os.listdir("."), prompt=text, nested="CLAUDECODE" in os.environ)) + "\\n")
answer = open({ANSWER!r}).read()
if name == "codex":
    open(args[args.index("-o") + 1], "w").write(answer)
else:
    print(answer)
"""


def answer(obj=None, **more):
    """What the stand-in for claude prints: the JSON of `claude -p --output-format json`."""
    ev = dict(type="result", is_error=False, result=json.dumps(obj), modelUsage={"claude-test": dict(inputTokens=10, cacheReadInputTokens=5, cacheCreationInputTokens=1, outputTokens=7)})
    if obj is not None:
        ev["structured_output"] = obj
    ev.update(more)
    write(json.dumps(ev))


def write(text):
    with open(ANSWER, "w", encoding="utf-8") as f:
        f.write(text)


def calls():
    return [json.loads(ln) for ln in open(CALLS, encoding="utf-8")] if os.path.exists(CALLS) else []


def second(value):
    raw = json.load(open(project.CONFIG, encoding="utf-8"))
    raw.pop("second_model", None)
    if value is not None:
        raw["second_model"] = value
    cast.write_atomic(project.CONFIG, json.dumps(raw))
    project._CACHE["mtime"] = None


def herald(family, **settings):
    data = json.load(open(cast.REGISTRY, encoding="utf-8"))
    for c in data["cast"]:
        if c["id"] == "herald":
            c["family"] = family
            c["settings"] = dict(c["settings"], **settings)
    cast.write_atomic(cast.REGISTRY, json.dumps(data))


class Base(unittest.TestCase):
    def setUp(self):
        self.kept = {p: open(p, encoding="utf-8").read() for p in (project.CONFIG, cast.REGISTRY)}
        shutil.rmtree(BIN, ignore_errors=True); os.makedirs(BIN)
        for name in ("claude", "codex"):
            p = os.path.join(BIN, name)
            with open(p, "w", encoding="utf-8") as f:
                f.write(STUB)
            os.chmod(p, os.stat(p).st_mode | stat.S_IXUSR)
        for p in (CALLS, ANSWER, server.HERALD_FILE, cast.log_path("herald"), cast.log_path("proof")):
            if os.path.exists(p):
                os.remove(p)
        path = mock.patch.dict(os.environ, {"PATH": BIN + os.pathsep + "/usr/bin" + os.pathsep + "/bin", "CLAUDECODE": "1"})
        path.start(); self.addCleanup(path.stop)
        cast._CODEX.update(t=0, problem=None)
        server.HERALD_TRIES.clear()

    def tearDown(self):
        for p, text in self.kept.items():
            cast.write_atomic(p, text)
        project._CACHE["mtime"] = None
        cast._CODEX.update(t=0, problem=None)

    def without(self, name):
        os.remove(os.path.join(BIN, name))
        p = mock.patch.object(cast.shutil, "which", lambda n, *a, **k: None if n == name else os.path.join(BIN, n))
        p.start(); self.addCleanup(p.stop)
        os.environ["PATH"] = BIN


class Herald(Base):
    def setUp(self):
        super().setUp()
        now = time.time()
        self.msgs = [dict(name=n, who="worker", started=now + i, ended=now + i, status="done", say=f"message {n}") for i, n in enumerate(("one", "two", "three"))]
        self.keys = [server.item_key(w) for w in self.msgs]
        for name, value in (("news_today", []), ("work_file", self.msgs)):
            p = mock.patch.object(server, name, lambda value=value: value)
            p.start(); self.addCleanup(p.stop)

    def item(self, k, **kw):
        return dict(dict(key=self.keys[k], importance="later", headline="H", text="T", needs_you=False), **kw)

    def test_valid_items_are_kept_and_the_others_passed_on(self):
        herald("claude", model="claude-some-model", effort="low")
        bad = self.item(1, importance="urgent")
        answer(dict(items=[self.item(0, importance="now"), bad]))   # the second is not valid, the third is missing
        server.herald_once()
        d = server.herald_load()
        self.assertEqual(list(d), [self.keys[0]])
        self.assertEqual((d[self.keys[0]]["importance"], d[self.keys[0]]["headline"]), ("now", "H"))
        server.herald_once()   # asked once more, then passed on as they are
        d = server.herald_load()
        self.assertEqual(set(d), set(self.keys))
        for k in self.keys[1:]:
            self.assertTrue(d[k]["unjudged"])
        self.assertEqual(d[self.keys[1]]["text"], "message two")
        c = calls()[0]
        self.assertEqual((c["name"], c["cwd"], c["nested"]), ("claude", project.ROOT, False))
        a = c["args"]
        self.assertEqual((a[a.index("--model") + 1], a[a.index("--effort") + 1], a[a.index("--tools") + 1], a[a.index("--permission-mode") + 1]), ("claude-some-model", "low", "Read,Grep,Glob", "dontAsk"))
        self.assertIn("--no-session-persistence", a)
        self.assertIn("message one", c["prompt"])
        rec = cast.log_read("herald")[0]
        self.assertEqual((rec["model"], rec["tokens_in"], rec["tokens_out"], rec["status"]), ("claude-test", 16, 7, "done"))
        self.assertFalse(any(x["name"] == "codex" for x in calls()))

    def test_default_model(self):
        herald("claude", model="")
        answer(dict(items=[self.item(k) for k in range(3)]))
        server.herald_once()
        a = calls()[0]["args"]
        self.assertEqual(a[a.index("--model") + 1], "claude-opus-5-6")

    def test_an_answer_that_is_not_json_or_an_error_loses_nothing(self):
        herald("claude")
        for text in ("no JSON here", json.dumps(dict(type="result", is_error=True, result="usage limit reached"))):
            write(text)
            server.herald_once()
        d = server.herald_load()
        self.assertEqual(set(d), set(self.keys))
        self.assertTrue(all(x["unjudged"] for x in d.values()))
        self.assertIn("usage limit reached", cast.log_read("herald")[-1]["result"])

    def test_without_claude_all_are_passed_on_at_once(self):
        herald("claude")
        self.without("claude")
        server.herald_once()
        d = server.herald_load()
        self.assertEqual(set(d), set(self.keys))
        self.assertTrue(all(x["unjudged"] for x in d.values()))
        self.assertEqual(calls(), [])

    def test_family_chatgpt_still_calls_codex(self):
        herald("chatgpt")
        write(json.dumps(dict(items=[self.item(k) for k in range(3)])))
        server.herald_once()
        self.assertEqual([c["name"] for c in calls()], ["codex"])
        self.assertEqual(set(server.herald_load()), set(self.keys))

    def test_the_briefing_follows_her_family(self):
        herald("claude")
        answer(result="## Today\n\nNothing waits.")
        with mock.patch.object(chatelaine, "briefing_facts", lambda: {}), mock.patch.object(chatelaine, "change", lambda fn: None):
            path, by = chatelaine.write_briefing()
        self.assertEqual((by, [c["name"] for c in calls()]), ("herald", ["claude"]))
        self.assertIn("Nothing waits.", open(path, encoding="utf-8").read())
        self.assertNotIn("--json-schema", calls()[0]["args"])
        os.remove(path)

    def test_her_page_offers_claude_models_and_saves(self):
        herald("claude", model="")
        c = cast.registry()["herald"]
        form = server.settings_html(c)
        self.assertIn('value="claude-opus-5-6"', form)
        self.assertNotIn("Codex", form + server.model_words(c, []))
        self.assertIn("claude-opus-5-6", server.model_words(c, []))
        self.assertTrue(server.cast_post("herald", "settings", dict(model="claude-haiku-5-5", effort="low")).get("ok"))
        self.assertEqual(cast.registry()["herald"]["settings"]["model"], "claude-haiku-5-5")
        self.assertEqual(calls(), [])

    def test_the_figure_of_the_cast_says_who_runs_on_what(self):
        reg = {k: dict(family="claude") for k in ("owl", "writer", "herald")}
        fig = server.diagram(reg)
        self.assertNotIn("ChatGPT", fig); self.assertNotIn("_CLS", fig); self.assertNotIn("_RX", fig)
        reg["herald"]["family"] = "chatgpt"
        self.assertIn("Round boxes run on ChatGPT", server.diagram(reg))
        self.assertEqual(server.diagram(reg).count('class="gpt"'), 1)


class Reading(Base):
    FLAGS = [dict(id="fam-1", what="a slow loop", recognize="a loop over all cases")]

    def setUp(self):
        super().setUp()
        self.script = os.path.join(project.ROOT, "second_model_script.py")
        with open(self.script, "w", encoding="utf-8") as f:
            f.write("for case in cases:\n    run(case)\n")
        self.addCleanup(os.remove, self.script)

    def read(self):
        return cards.by_reading("second_model_script.py", self.FLAGS)

    def test_on_claude(self):
        second(dict(family="claude"))
        answer(dict(applies=[dict(id="fam-1", why="line 1  loops"), dict(id="other", why="x"), dict(id="fam-1")]))
        self.assertEqual(self.read(), ({"fam-1": "line 1 loops"}, None))
        c = calls()[0]; a = c["args"]
        self.assertEqual((c["name"], a[a.index("--model") + 1], a[a.index("--effort") + 1], a[a.index("--tools") + 1]), ("claude", "claude-opus-5-6", "low", ""))
        self.assertEqual(c["files"], [])
        self.assertIn("run(case)", c["prompt"])

    def test_failures_are_said_in_the_note(self):
        second(dict(family="claude"))
        write("nothing")
        got, note = self.read()
        self.assertEqual(got, {}); self.assertIn("gave no answer", note)
        answer(dict(wrong=1))
        got, note = self.read()
        self.assertEqual(got, {}); self.assertIn("form", note)
        self.without("claude")
        got, note = self.read()
        self.assertEqual(got, {}); self.assertIn("left out: The claude command line is not installed", note)

    def test_without_the_key_codex_is_called(self):
        second(None)
        write(json.dumps(dict(applies=[dict(id="fam-1", why="it loops")])))
        self.assertEqual(self.read(), ({"fam-1": "it loops"}, None))
        self.assertEqual([c["name"] for c in calls()], ["codex"])
        self.assertNotIn("-m", calls()[0]["args"])


class Derivation(Base):
    def setUp(self):
        super().setUp()
        self.file = os.path.join(project.ROOT, "second_model_report.tex")
        with open(self.file, "w", encoding="utf-8") as f:
            f.write("Let $a = 1$ and $b = a + a$. Then\n\\[ b = 2 \\]\nand the end.\n")
        self.addCleanup(os.remove, self.file)
        self.c = server.checklib.new("proof", who="proof", target="second_model_report.tex", page=None, scope="file", because="a test", report=True,
                                     equations=[dict(k=1, label="(1)", written="b = 2", derived="b = 2", agrees=True, note="")], symbols=[], second=[], rounds=[dict(closed=time.time())])

    def run_it(self):
        server.second_derivation(self.c["id"])
        return server.checklib.load(self.c["id"])

    def test_on_claude(self):
        second(dict(family="claude", model="claude-some-model"))
        answer(dict(derived="\\[b = 2\\]", agrees=True, reason="a + a"))
        c = self.run_it()
        self.assertEqual([(r["k"], r["derived"], r["agrees"], r["tokens_in"]) for r in c["second"]], [(1, "b = 2", True, 16)])
        self.assertEqual((c["state"], c["second_by"]), ("closed", "Claude (claude-some-model)"))
        k = calls()[0]; a = k["args"]
        self.assertEqual((k["name"], k["files"], a[a.index("--tools") + 1], a[a.index("--effort") + 1]), ("claude", [], "", "high"))
        self.assertNotIn("the end", k["prompt"])
        rec = cast.log_read("proof")[-1]
        self.assertNotIn("ChatGPT", json.dumps(rec)); self.assertIn("claude-some-model", rec["model"])
        page = server.proof_page(c["id"])
        self.assertIn("Claude (claude-some-model)", page); self.assertIn("weaker check", page); self.assertNotIn("ChatGPT", page)

    def test_a_failure_is_said_in_words(self):
        second(dict(family="claude"))
        write(json.dumps(dict(type="result", is_error=True, result="over the limit")))
        c = self.run_it()
        self.assertEqual(c["second"][0]["error"], "Claude (claude-opus-5-6) gave no answer: over the limit")
        self.assertEqual(c["state"], "closed")

    def test_without_claude_it_is_left_out(self):
        second(dict(family="claude"))
        self.without("claude")
        c = self.run_it()
        self.assertIn("skipped: The claude command line is not installed", c["second_skipped"])

    def test_without_the_key_codex_is_called(self):
        second(None)
        write(json.dumps(dict(derived="b = 2", agrees=True, reason="r")))
        c = self.run_it()
        self.assertEqual([k["name"] for k in calls()], ["codex"])
        self.assertEqual(c["second_by"], "the ChatGPT model")
        self.assertIn("ChatGPT", cast.log_read("proof")[-1]["model"])


class Config(unittest.TestCase):
    def check(self, **raw):
        value, problems = project.check_config(raw)
        return value["second_model"], problems

    def test_values(self):
        self.assertEqual(self.check(), (dict(family="chatgpt", model=""), []))
        self.assertEqual(self.check(second_model=dict(family="claude")), (dict(family="claude", model="claude-opus-5-6"), []))
        self.assertEqual(self.check(second_model=dict(family="chatgpt", model="gpt-x")), (dict(family="chatgpt", model="gpt-x"), []))
        self.assertEqual(project.check_config([])[0]["second_model"], dict(family="chatgpt", model=""))

    def test_problems_are_named(self):
        for bad in ("claude", None, dict(model="x"), dict(family="other")):
            got, problems = self.check(second_model=bad)
            self.assertEqual((got["family"], len(problems)), ("chatgpt", 1))
        got, problems = self.check(second_model=dict(family="claude", model="--bad name"))
        self.assertEqual((got, len(problems)), (dict(family="claude", model="claude-opus-5-6"), 1))


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
