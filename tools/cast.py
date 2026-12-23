"""The cast: the registry of characters (<Lab folder>/cast.json), their lessons, and the permanent log of their runs.

Used by the app (app/server.py) and by the tools that run a character (work.py, write.py), so that all of them
read the same registry and write the same log. The paths in cast.json are written from the top of the project.

    registry()            the characters by id, in the order of cast.json
    lessons_text(id)      the lessons of a character as a block to append to a prompt ("" when there are none)
    log_put(record)       add a run to <Lab folder>/state/log/<who>.jsonl, or replace the record with the same run id
    codex_args(id)        the model and thinking effort of a ChatGPT character as arguments for `codex exec`
    codex_usage(stdout)   tokens in and out from the output of `codex exec --json`
    codex_problem()       None when Codex can be used, else a sentence saying what is missing
    claude_json(prompt, schema, ...)  one read-only call of Claude that returns JSON for a schema, with its model and tokens
    family_problem(family)            the same as codex_problem() for the family "chatgpt" or "claude"
    second_model()        the model of the reading check for flags and of the second derivation (second_model in lab.json)
"""
import fcntl
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid

import project
from project import CLAUDE_MODEL, LAB, ROOT, STATE

REGISTRY = os.path.join(LAB, "cast.json")
LOG_DIR = os.path.join(STATE, "log")
FIELDS = ("run", "who", "name", "asked", "started", "ended", "seconds", "status", "result", "link", "model", "tokens_in", "tokens_out", "tokens_total",
          "cost_usd", "verdict", "verdict_note", "blocked",   # blocked: how many of his own steps the Lab refused (the Archmage only)
          "sent_by", "because", "page",                      # who started the run, why in words, and the page it concerns (a path under pages/)
          "ruling", "reason",                                # how a review ended (see RULINGS in experiment.py), with one sentence of reason
          "blocking", "to_fix",                              # the Judge before a launch: the points that block it, and the notes to fix that do not
          "owner_note",                                      # the note for the owner: verdict, effect, todo, level (see ownernote.py)
          "asked_by", "thread")                              # an advisor's run: who asked (you, archmage, worker, a reviewer's id, terminal) and in which thread
EFFORTS = ("low", "medium", "high")
ADVISORS = {"librarian": "citations", "arithmancer": "proof", "duelist": "skeptic"}   # the name an advisor is asked by: its id in cast.json
SENT_BY = ("you", "archmage", "rule") + tuple(ADVISORS.values())   # an advisor sends Searchers
TIERS = (("main", "The main agent"), ("advisor", "The advisors"), ("worker", "The workers"), ("reviewer", "The reviewers"), ("voice", "The voices"))


def tier(c):
    """The tier of a character: main agent, advisor, worker, reviewer or voice. An entry of cast.json may name it
    ("tier"); otherwise it follows from the kind."""
    return c.get("tier") or {"main": "main", "worker": "worker", "searcher": "worker", "reviewer": "reviewer"}.get(c.get("kind"), "voice")


def advisors():
    """The advisors of this project, by id: the Librarian, the Arithmancer, then the Duelist."""
    reg = registry()
    return {cid: reg[cid] for cid in ADVISORS.values() if cid in reg and tier(reg[cid]) == "advisor"}


def in_bar(c):
    """Is this advisor's portrait in the bar? An entry of cast.json may say "in_bar": false (the Duelist): she is
    reached from her page and from a selected passage, not from the bar."""
    return c.get("in_bar", True) is not False


def resolve(who):
    """The ids of cast.json for a list of characters, each named by its id or by its name ("scribe" for the Scribe,
    "painter", "duelist", "arithmancer", "librarian", "hand"), in the order given; names not in the cast are left out."""
    reg, out = registry(), []
    by_name = {}
    for cid, c in reg.items():
        words = str(c.get("name") or "").lower().split()
        if words and words[0] in ("the", "a", "an"):
            words = words[1:]
        if words:
            by_name.setdefault(" ".join(words), cid)
    by_name.update({k: v for k, v in ADVISORS.items() if v in reg})
    for w in who or []:
        cid = w if w in reg else by_name.get(str(w).lower())
        if cid and cid not in out:
            out.append(cid)
    return out


def origin(who):
    """Who started a run of this character, as far as the environment says: {sent_by, because, turn}, or {}.
    The Lab's chat gives these variables to Claude Code, so every tool that the Archmage or one of his helpers
    runs in a turn sees them: LAB_SENT_BY (archmage), LAB_TURN (the turn of the chat), LAB_BECAUSE (a reason in words)
    and LAB_SUMMON (the character the owner asked for from its page in this turn: that one was sent by "you").
    A reviewer that the Lab started by a rule gets LAB_SENT_BY=rule, the name of the rule in LAB_BECAUSE, and the id of
    its entry in the queue of rule runs in LAB_RULE_RUN, by which the server finds its record afterwards. A job sent with
    tools/send.py carries LAB_SENT_BY and LAB_TURN of the one who sent it, and its id in LAB_JOB."""
    sent = os.environ.get("LAB_SENT_BY")
    if sent not in SENT_BY:
        return {}
    turn = os.environ.get("LAB_TURN") or None
    if who and os.environ.get("LAB_SUMMON") == who:
        return dict(sent_by="you", because="asked for from its page", turn=turn)
    return dict(sent_by=sent, because=os.environ.get("LAB_BECAUSE") or None, turn=turn, rule_run=os.environ.get("LAB_RULE_RUN") or None, job=os.environ.get("LAB_JOB") or None)


def registry():
    try:
        items = json.load(open(REGISTRY, encoding="utf-8"))["cast"]
    except (OSError, ValueError, KeyError):
        return {}
    return {c["id"]: c for c in items if re.fullmatch(r"[a-z]+", str(c.get("id", "")))}


def write_atomic(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def set_settings(cid, changes):
    """Change settings of one character in cast.json. Only the settings are touched, never a path."""
    data = json.load(open(REGISTRY, encoding="utf-8"))
    for c in data["cast"]:
        if c["id"] == cid:
            c.setdefault("settings", {}).update(changes)
    write_atomic(REGISTRY, json.dumps(data, indent=1, ensure_ascii=False) + "\n")


# ------------------------------------------------------------------ lessons: one bullet per lesson, with its date
def lessons(cid):
    c = registry().get(cid)
    if not c or not c.get("lessons"):
        return []
    try:
        lines = open(os.path.join(ROOT, c["lessons"]), encoding="utf-8").read().splitlines()
    except OSError:
        return []
    return [ln[2:].strip() for ln in lines if ln.startswith("- ") and ln[2:].strip()]


def lessons_text(cid):
    ls = lessons(cid)
    if not ls:
        return ""
    return "Lessons from earlier runs, written down by the owner of the project. Follow them:\n" + "\n".join("- " + x for x in ls)


# ------------------------------------------------------------------ the log: one JSON line per run, kept for good
def new_run():
    return uuid.uuid4().hex[:12]


def log_path(cid):
    if not re.fullmatch(r"[a-z]+", cid or ""):
        raise ValueError("not a character: " + repr(cid))
    return os.path.join(LOG_DIR, cid + ".jsonl")


def log_read(cid):
    out = []
    try:
        for ln in open(log_path(cid), encoding="utf-8"):
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass
    except (OSError, ValueError):
        pass
    return out


def record(**kw):
    """A log record with every field present; what is not known stays None."""
    r = {k: None for k in FIELDS}
    r.update({k: v for k, v in kw.items() if v is not None or k in FIELDS})
    if r["started"] is not None and r["ended"] is not None and r["seconds"] is None:
        r["seconds"] = round(r["ended"] - r["started"], 1)
    if r["verdict"] is None:
        r["verdict"] = "none"
    return r


def log_put(rec):
    """Append a record, or replace the one with the same run id. Safe against two processes writing at once."""
    return log_change(rec["who"], rec["run"], lambda old: dict(old or {}, **rec), add=True)


def log_change(cid, run, fn, add=False):
    """Apply fn to the record of a run and write the log back. Returns the new record, or None if there is no such run."""
    path = log_path(cid)
    os.makedirs(LOG_DIR, exist_ok=True)
    with open(path + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        recs, new = log_read(cid), None
        for i, r in enumerate(recs):
            if r.get("run") == run:
                new = recs[i] = fn(r)
        if new is None:
            if not add:
                return None
            new = fn(None)
            recs.append(new)
        write_atomic(path, "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in recs))
    return new


# ------------------------------------------------------------------ ChatGPT characters run through `codex exec`
def codex_args(cid, effort=None):
    s = (registry().get(cid) or {}).get("settings") or {}
    out, model, eff = [], str(s.get("model") or ""), effort or s.get("effort")
    if re.fullmatch(r"[A-Za-z0-9._-]+", model):
        out += ["-m", model]
    if eff in EFFORTS:
        out += ["-c", f'model_reasoning_effort="{eff}"']
    return out


_CODEX = dict(t=0, problem=None)


def codex_problem(fresh=False):
    """None when the Codex command line is installed and signed in; else one sentence for the person. Asked at most once a minute."""
    if fresh or time.time() - _CODEX["t"] > 60:
        problem = None
        if not shutil.which("codex"):
            problem = "Codex is not installed on this computer. Install the Codex command line and sign in with `codex login`."
        else:
            try:
                r = subprocess.run(["codex", "login", "status"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
                if r.returncode != 0:
                    problem = "Codex is installed but not signed in. Run `codex login` in a terminal."
            except (OSError, subprocess.TimeoutExpired):
                problem = "Codex did not answer when asked whether it is signed in."
        _CODEX.update(t=time.time(), problem=problem)
    return _CODEX["problem"]


def codex_model(cid):
    """The model named in the settings, or None when Codex chooses (it does not report which in its JSON output)."""
    m = str(((registry().get(cid) or {}).get("settings") or {}).get("model") or "")
    return m or None


def codex_usage(stdout):
    """(tokens in, tokens out) summed over the turns of one `codex exec --json` call; (None, None) if it reported none.
    Tokens in include what was read from the cache; tokens out include the tokens spent on thinking."""
    tin = tout = None
    for ln in (stdout or "").splitlines():
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        u = ev.get("usage") if isinstance(ev, dict) and ev.get("type") == "turn.completed" else None
        if isinstance(u, dict):
            tin = (tin or 0) + int(u.get("input_tokens") or 0)
            tout = (tout or 0) + int(u.get("output_tokens") or 0)
    return tin, tout


def codex_error(stdout, stderr=""):
    """The last error that `codex exec --json` reported, as one line."""
    msg = ""
    for ln in (stdout or "").splitlines():
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("type") in ("error", "turn.failed"):
            msg = str(ev.get("message") or (ev.get("error") or {}).get("message") or msg)
    return (msg or ((stderr or "").strip().splitlines() or ["no answer"])[-1])[:300]


# ------------------------------------------------------------------ one read-only call of Claude that returns JSON
def fits(value, schema):
    """The value when it has the form of the JSON schema (the parts of JSON Schema used in the Lab: type, required, enum,
    properties, items), else None. An entry of a list that does not fit is left out and the others are kept."""
    kind = schema.get("type")
    if kind == "object":
        if not isinstance(value, dict) or any(k not in value for k in schema.get("required", [])):
            return None
        out = {}
        for k, s in schema.get("properties", {}).items():
            if k in value:
                out[k] = fits(value[k], s)
                if out[k] is None:
                    return None
        return out
    if kind == "array":
        return [x for x in (fits(v, schema.get("items", {})) for v in value) if x is not None] if isinstance(value, list) else None
    if (kind == "string" and not isinstance(value, str)) or (kind == "boolean" and not isinstance(value, bool)) or ("enum" in schema and value not in schema["enum"]):
        return None
    return value


def claude_problem():
    """None when the claude command line is installed; else one sentence for the person. Whether it is signed in shows at the first call."""
    return None if shutil.which("claude") else "The claude command line is not installed on this computer."


def family_problem(family):
    return claude_problem() if family == "claude" else codex_problem()


def claude_json(prompt, schema=None, model=None, effort=None, read=False, timeout=300):
    """One call of `claude -p` that changes nothing and keeps no session. Returns a dict: answer (an object of the form of
    the schema, or the text when no schema is given; None when there is none), error (in words, or None), model (the one
    that answered), tokens_in, tokens_out. It never raises. With read, it runs at the top of the project with the tools
    that only read; without, in an empty folder with no tools, so that it sees nothing but the prompt. --safe-mode
    leaves out CLAUDE.md, hooks, plugins and MCP servers: the call gets the brief it is given and nothing else."""
    out = dict(answer=None, error=None, model=model or CLAUDE_MODEL, tokens_in=None, tokens_out=None)
    tools = "Read,Grep,Glob" if read else ""
    cmd = ["claude", "-p", "--safe-mode", "--model", out["model"], "--tools", tools, "--permission-mode", "dontAsk", "--no-session-persistence", "--output-format", "json"]
    cmd += (["--allowed-tools", tools] if read else []) + (["--effort", effort] if effort in EFFORTS else []) + (["--json-schema", json.dumps(schema)] if schema else [])
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}   # a call from inside Claude Code is otherwise refused as nested
    empty = None if read else tempfile.mkdtemp(prefix="lab-claude-")
    try:   # the prompt goes in on standard input: one argument of a command may hold 128 KB only
        r = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout, cwd=empty or ROOT, env=env)
    except FileNotFoundError:
        return dict(out, error=claude_problem() or "the claude command line could not be started")
    except subprocess.TimeoutExpired:
        return dict(out, error=f"no answer within {timeout} seconds")
    except (OSError, ValueError) as e:
        return dict(out, error=repr(e)[:300])
    finally:
        if empty:
            shutil.rmtree(empty, ignore_errors=True)
    try:
        ev = json.loads((r.stdout or "").strip().splitlines()[-1])
    except (ValueError, IndexError):
        ev = None
    if not isinstance(ev, dict):
        return dict(out, error=((r.stderr or r.stdout or "").strip().splitlines() or ["no answer"])[-1][:300])
    mu, u = ev.get("modelUsage") or {}, ev.get("usage") or {}
    if mu:
        out["model"] = max(mu, key=lambda m: mu[m].get("outputTokens") or 0)
        out["tokens_in"] = sum((m.get(k) or 0) for m in mu.values() for k in ("inputTokens", "cacheReadInputTokens", "cacheCreationInputTokens"))
        out["tokens_out"] = sum(m.get("outputTokens") or 0 for m in mu.values())
    elif u:
        out["tokens_in"] = sum(u.get(k) or 0 for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens"))
        out["tokens_out"] = u.get("output_tokens") or 0
    text = str(ev.get("result") or "").strip()
    if ev.get("is_error"):
        return dict(out, error=(text or str(ev.get("subtype") or "it ended with an error"))[:300])
    if not schema:
        return dict(out, answer=text or None, error=None if text else "the answer was empty")
    got = ev.get("structured_output")
    if got is None:
        try:
            got = json.loads(text)
        except ValueError:
            pass
    got = fits(got, schema)
    return dict(out, answer=got, error=None if got is not None else "the answer did not have the form that was asked for")


# ------------------------------------------------------------------ the second model: the calls that belong to no character
def second_model():
    """{"family": "chatgpt" | "claude", "model": name or ""} from lab.json; ChatGPT through Codex when it is not set."""
    return project.config()["second_model"]


def second_words():
    """The second model as the subject of a sentence: "the ChatGPT model", or "Claude (claude-opus-5-6)"."""
    s = second_model()
    return f"Claude ({s['model']})" if s["family"] == "claude" else "the ChatGPT model" + (f" ({s['model']})" if s["model"] else "")


def second_codex_args():
    """The model of second_model as an argument for `codex exec`; nothing when Codex chooses."""
    m = second_model()["model"]
    return ["-m", m] if m else []


if __name__ == "__main__":
    for cid, c in registry().items():
        print(f"{cid:16s}{c['name']:18s}{len(log_read(cid)):4d} runs  {len(lessons(cid)):3d} lessons  {time.strftime('%H:%M')}")
