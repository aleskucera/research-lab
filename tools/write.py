"""The Writer: text written by Claude (through the `claude` command line) or by the ChatGPT model (through Codex), from
material that is already in the project.

    python <Lab folder>/tools/write.py "Write the Results section of the page." --from <Lab folder>/pages/experiments/<page>/index.md data.json --out draft.md
    python <Lab folder>/tools/write.py "Rewrite this paragraph for the paper." --from paper/method.tex --words 150
    python <Lab folder>/tools/write.py --by chatgpt "Write the Results section of the page." --from <page>/index.md --out draft.md

Who writes: the Writer's entry in <Lab folder>/cast.json decides. Its `family` "claude" sends the brief to Claude through
the `claude` command line, in print mode, with only the tools that read (Read, Grep, Glob) and no session kept; the
model is its `settings.model`, or the alias `opus` (the newest Opus) when that is empty. Its `family` "chatgpt" sends
the brief to the ChatGPT model through `codex exec`, with `settings.model` when set. --by opus or --by chatgpt
overrides the family for one call; the model setting is then used only if it belongs to that family.

The Writer reads the files named with --from (and may read others in the project), follows its standing instruction
(<Lab folder>/pages/guide/writer.md) and the writing guide (<Lab folder>/pages/guide/writing.md), and returns the
text. It changes no file itself: the text is printed, or saved to --out, and whoever asked places it and checks every
number against the source.

Its model and thinking effort are set on its page of the Lab (/cast/writer, kept in <Lab folder>/cast.json);
--effort overrides the effort for one call. Its lessons are added to every task, and each call is kept in
<Lab folder>/state/log/writer.jsonl with its time and tokens.

When a file named with --from is an experiment page that has been scored and not yet audited by the Tracker, the
returned text begins with one line that names those pages, and the tool says so on standard error. That line is a note
to whoever places the text: it is taken off before the text goes on a page (strip_mark), and --no-mark leaves it out.

With --out, the task and the --from files are kept beside the draft in <Lab folder>/state/writer_sources.json, so that a
passage of it that the Scribe sends back can go to the Writer again with the material it was written from.

It needs the Claude Code command line, or for ChatGPT the Codex command line, signed in. Without it the tool ends
with a message and writes nothing. The log record names the model that wrote.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

import cast
import experiment
from project import LAB, LABREL, ROOT

WORK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "work.py")
RULES = """You are the Writer of a research project. Others did the work; you write it up for the scientist who owns the
project and for the readers of their papers. First read these two files and follow them exactly:
{instruction} and {guide}.

Then read the source material: {sources}

The task:
{task}

Rules that always hold:
- Use only facts and numbers that are in the files. Copy numbers exactly, with their units. If something needed is
  not in the files, write [MISSING: what is missing] at that place and do not invent it.
- Return only the text asked for, ready to be placed. No preamble, no remarks about what you did.{words}
- You cannot change any file.
{lessons}"""

def claude_cmd(prompt, effort, model="opus"):
    """The call of Claude for the brief: print mode, the tools that only read, no session kept, one JSON answer.
    The alias `opus` stands for the newest Opus model; the model that answered is read back from the answer."""
    cmd = ["claude", "-p", prompt, "--model", model or "opus", "--tools", "Read,Grep,Glob", "--allowed-tools", "Read,Grep,Glob",
           "--permission-mode", "dontAsk", "--no-session-persistence", "--output-format", "json"]
    return cmd + (["--effort", effort] if effort in ("low", "medium", "high") else [])


def claude_answer(stdout):
    """(text, model, tokens in, tokens out, error) from the JSON answer of `claude -p --output-format json`."""
    try:
        ev = json.loads((stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        return "", None, None, None, ((stdout or "").strip().splitlines() or ["no answer"])[-1][:300]
    mu, u = ev.get("modelUsage") or {}, ev.get("usage") or {}
    model = max(mu, key=lambda m: mu[m].get("outputTokens") or 0) if mu else None
    if mu:
        tin = sum((m.get("inputTokens") or 0) + (m.get("cacheReadInputTokens") or 0) + (m.get("cacheCreationInputTokens") or 0) for m in mu.values())
        tout = sum(m.get("outputTokens") or 0 for m in mu.values())
    else:
        tin = ((u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)) if u else None
        tout = u.get("output_tokens") if u else None
    text = str(ev.get("result") or "").strip()
    err = (text or str(ev.get("subtype") or "ended with an error"))[:300] if ev.get("is_error") else None
    return ("" if err else text), model, tin, tout, err


def unaudited(sources):
    """One line naming the sources that are experiment pages scored and not yet audited, or audited with problems; "" when there is none."""
    marks, none, bad = experiment.audit_marks(), [], []
    for s in sources:
        p = os.path.realpath(os.path.join(ROOT, s))
        m = re.match(re.escape(os.path.join(os.path.realpath(LAB), "pages", "experiments")) + r"/([^/]+)(/|$)", p)
        if m and marks.get(m.group(1)) in ("none", "bad"):
            (none if marks[m.group(1)] == "none" else bad).append(m.group(1))
    parts = (["Not yet audited: " + ", ".join(dict.fromkeys(none)) + "."] if none else []) + (["The audit found problems in: " + ", ".join(dict.fromkeys(bad)) + "."] if bad else [])
    return "[" + " ".join(parts) + "]" if parts else ""


# The line above that names unaudited sources, in either of its forms. It is a note to whoever places the text, never
# text for a page: whoever places a draft takes it off first (strip_mark), and the page check warns when one is left.
MARK = re.compile(r"\[(?:Not yet audited: [^\]\n]*?|The audit found problems in: [^\]\n]*?)\]")


def strip_mark(text):
    """The text without the note on unaudited sources, wherever it stands, and without the blank lines it leaves."""
    text = re.sub(r"(?m)^[ \t]*" + MARK.pattern + r"[ \t]*(?:\n[ \t]*\n|\n|$)", "", text)   # a note on a line of its own, with the blank line after it
    return re.sub(r"[ \t]*" + MARK.pattern, "", text).strip()   # a note left after a sentence


SOURCES = os.path.join(LAB, "state", "writer_sources.json")   # for each draft written with --out: the task and the --from files


def keep_sources(out, task, src):
    """Keep the task and the --from files beside the draft, so that a passage taken from it can be sent back to the
    Writer later with the material it was written from (the Scribe's one round). The newest 300 drafts are kept."""
    import fcntl
    import json
    try:
        os.makedirs(os.path.dirname(SOURCES), exist_ok=True)
        with open(SOURCES + ".lock", "w") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            try:
                d = json.load(open(SOURCES, encoding="utf-8"))
            except (OSError, ValueError):
                d = {}
            d = d if isinstance(d, dict) else {}
            d[os.path.realpath(out)] = dict(task=task[:4000], sources=[os.path.relpath(os.path.realpath(os.path.join(os.getcwd(), x)), ROOT) for x in src], t=time.time())
            d = dict(sorted(d.items(), key=lambda kv: kv[1].get("t") or 0)[-300:])
            cast.write_atomic(SOURCES, json.dumps(d, indent=1, ensure_ascii=False) + "\n")
    except Exception as e:  # noqa: BLE001  the draft is written; only the note of its sources is missing
        print(f"(the sources of the draft were not kept: {e!r})", file=sys.stderr)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("task")
    ap.add_argument("--from", dest="src", nargs="*", default=[])
    ap.add_argument("--out", default=None)
    ap.add_argument("--words", type=int, default=None)
    ap.add_argument("--effort", default=None, choices=["low", "medium", "high"], help="thinking effort for this call; the default is the setting on /cast/writer")
    ap.add_argument("--quiet", action="store_true", help="do not show in the Lab's list of work")
    ap.add_argument("--no-mark", action="store_true", help="leave out the line on unaudited sources (the note is printed on standard error only)")
    ap.add_argument("--by", default=None, choices=["chatgpt", "opus"], help="who writes for this call: Claude Opus through the claude command line, or the ChatGPT model through Codex; "
                    "the default follows the family of the Writer in cast.json")
    a = ap.parse_args()
    me = cast.registry().get("writer") or {}
    family = me.get("family") or "chatgpt"
    a.by = a.by or ("opus" if family == "claude" else "chatgpt")
    setting = str((me.get("settings") or {}).get("model") or "")
    own = (family == "claude") == (a.by == "opus")   # the model setting belongs to the path that writes
    if setting and not re.fullmatch(r"[A-Za-z0-9._\[\]-]{1,80}", setting):
        sys.exit(f"The Writer's model in cast.json is not the name of a model: {setting!r}. Nothing was written.")
    if a.by == "opus":
        if not shutil.which("claude"):
            sys.exit("The Writer cannot write with Claude: the `claude` command (Claude Code) is not installed on this computer. Nothing was written.")
    else:
        problem = cast.codex_problem()
        if problem:
            sys.exit("The Writer cannot write: " + problem + " Nothing was written.")
    instruction = me.get("instruction") or f"{LABREL}/pages/guide/writer.md"
    prompt = RULES.format(instruction=instruction, guide=f"{LABREL}/pages/guide/writing.md", sources=", ".join(a.src) or "(none named; find what the task needs)", task=a.task,
                          words=f"\n- At most {a.words} words." if a.words else "", lessons=("\n" + cast.lessons_text("writer") + "\n") if cast.lessons_text("writer") else "")
    run, t0, r, text = cast.new_run(), time.time(), None, ""
    if not a.quiet:
        subprocess.run([sys.executable, WORK, "start", "Writing", "--who", "writer", "--no-log", "--note", a.task[:90]], capture_output=True)
    fd, tmp = tempfile.mkstemp(suffix=".md"); os.close(fd)
    ok, model, tin, tout = False, None, None, None
    try:
        if a.by == "opus":
            effort = a.effort or (me.get("settings") or {}).get("effort")
            want = setting if own and setting else "opus"
            env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}   # a call from inside Claude Code is otherwise refused as nested
            r = subprocess.run(claude_cmd(prompt, effort, want), capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL, cwd=ROOT, env=env)
            text, model, tin, tout, err = claude_answer(r.stdout)
            model = model or want
            ok = bool(text)
            if not ok:
                sys.exit("The Writer (Claude) returned nothing: " + (err or ((r.stderr or "").strip().splitlines() or ["no answer"])[-1][:300]))
            print(f"(written by {model})", file=sys.stderr)
        else:
            args = cast.codex_args("writer", a.effort)
            if not own and "-m" in args:   # a Claude model named for the Writer is not one Codex knows
                i = args.index("-m"); del args[i:i + 2]
            r = subprocess.run(["codex", "exec", "-s", "read-only", "--ephemeral", "--color", "never", "--json", "-C", ROOT, *args, "-o", tmp, prompt],
                               capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL)
            text = open(tmp, encoding="utf-8").read().strip()
            model, (tin, tout) = (cast.codex_model("writer") if own else None) or "chatgpt", cast.codex_usage(r.stdout)   # Codex does not say which model it chose
            ok = bool(text)
            if not ok:
                sys.exit("The Writer returned nothing: " + cast.codex_error(r.stdout, r.stderr))
            print(f"(written by {model})", file=sys.stderr)
        mark = unaudited(a.src)
        text = strip_mark(text)   # the Writer may copy a note it found in a source page; it is never text for a page
        if mark and a.no_mark:
            print("Note: " + mark[1:-1], file=sys.stderr)
        elif mark:   # the text is built on pages the Tracker has not walked: it says so at its top, for whoever places it
            text = mark + "\n\n" + text
            print("Note: " + mark[1:-1] + " The text begins with a line that says so; take that line off before placing the text.", file=sys.stderr)
        if a.out:
            os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
            open(a.out, "w", encoding="utf-8").write(text + "\n"); print(f"written to {a.out} ({len(text.split())} words)")
            keep_sources(a.out, a.task, a.src)
        else:
            print(text)
    except subprocess.TimeoutExpired:
        sys.exit("The Writer did not answer within fifteen minutes. Nothing was written.")
    finally:
        os.remove(tmp)
        try:
            cast.log_put(cast.record(run=run, who="writer", name="Writing", asked=a.task, started=t0, ended=time.time(), status="done" if ok else "failed",
                                     result=(f"{len(text.split())} words" + (f", saved to {a.out}" if a.out else ", returned to the caller")) if ok else "no text",
                                     model=model or ("chatgpt" if a.by == "chatgpt" else "opus"), tokens_in=tin, tokens_out=tout, **cast.origin("writer")))
        except Exception as e:  # noqa: BLE001
            print(f"(log not written: {e!r})", file=sys.stderr)
        if not a.quiet:
            subprocess.run([sys.executable, WORK, "done" if ok else "fail", "Writing", "--who", "writer", "--no-log", "--note", (a.out or "returned to the caller") if ok else "no text"], capture_output=True)
