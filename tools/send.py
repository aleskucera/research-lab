"""Hand a job to the Lab instead of holding it inside a turn of the chat.

The Archmage runs one turn of Claude Code per message of the owner. A Hand he starts inside the turn (the Agent tool)
keeps the turn, and the chat, busy until it ends. A job sent with this tool runs on its own, as a run that the Lab
starts and follows, and the turn can end at once. When the job ends (done, failed, stopped, out of time), the Lab
starts a turn of his chat with its report, marked as started by a rule.

    python3 <Lab>/tools/send.py hand "<name>" '<brief>'          queue a Hand; prints the id of the job at once
    python3 <Lab>/tools/send.py hand "<name>" --brief-file <file> [--model sonnet] [--minutes 60] [--task code] [--page <experiment folder>] [--anyway]
    python3 <Lab>/tools/send.py continue <job id> '<message>'    the same Hand again, with what it did and read before
    python3 <Lab>/tools/send.py list                             the jobs that run or wait, and those that ended today
    python3 <Lab>/tools/send.py status <job id>                  how one job stands; its final report once it ended

A job about one experiment names it with --page (or names its folder in its name or brief). While such a job waits
or runs, the Lab starts no Hand of its own to answer the Judge on that experiment; and a job is not queued while a
Hand of the Lab answers the Judge on it (one fixer at a time), unless --anyway is given.

A job is an entry of <Lab>/state/rules.json (the queue of rule runs, tools/rules.py) with kind "job". The server
starts it as `claude -p <brief> --agent hand --permission-mode auto`, in a session of its own (so `continue` can
resume it), with the Lab's guard for the steps of git that only the owner takes, and writes its events to
<Lab>/state/jobs/<id>.jsonl and its final report to <Lab>/state/jobs/<id>.md. Several jobs run at once (JOB_MAX in
the server); the others wait their turn.

Entry fields besides those of a rule run: kind ("job"), name, session (the id of its Claude Code session), resume
(true for a follow-up), parent (the job it follows up), sent_by and turn (who sent it, from LAB_SENT_BY and LAB_TURN),
task, stop (who stopped it), seconds, wake (None, "pending": the Archmage is still to be told, "told": he was told,
with told_turn), report (the first lines of the final report).
"""
import argparse
import json
import os
import re
import sys
import time
import uuid

import cast
import rules
from project import LABREL, STATE

DIR = os.path.join(STATE, "jobs")
LIMIT_MIN = 60
KINDS = ("code", "experiment", "search", "figure", "other")
LIVE = ("waiting", "running")


def log_file(jid):
    return os.path.join(DIR, jid + ".jsonl")


def report_file(jid):
    return os.path.join(DIR, jid + ".md")


def jobs():
    return [i for i in rules.load() if i.get("kind") == "job"]


def find(jid):
    return next((i for i in jobs() if i.get("id") == jid), None)


def dur(s):
    s = max(0, int(s or 0))
    return f"{s} s" if s < 90 else f"{round(s / 60)} min" if s < 5400 else f"{s / 3600:.1f} h"


# ------------------------------------------------------------------ the current step of a job, from its events
def short_path(p):
    p = str(p or "")
    return os.path.basename(p.rstrip("/")) or p


def step_words(name, i):
    """A tool call of the Hand, in plain words: "editing fig_short.py", "running a command", "reading short.md"."""
    i = i if isinstance(i, dict) else {}
    f = short_path(i.get("file_path") or i.get("notebook_path") or i.get("path"))
    if name in ("Read", "NotebookRead"):
        return "reading " + (f or "a file")
    if name in ("Edit", "MultiEdit", "NotebookEdit"):
        return "editing " + (f or "a file")
    if name == "Write":
        return "writing " + (f or "a file")
    if name in ("Grep", "Glob", "LS"):
        return "searching files"
    if name == "WebSearch":
        return "searching the web"
    if name == "WebFetch":
        return "reading a web page"
    if name == "Bash":
        segs = [x.split() for x in re.split(r"&&|\|\||;|\|", str(i.get("command") or ""))]
        seg = next((x for x in segs if x and x[0] not in ("cd", "export", "source", ".", "set")), [])
        words = [w for w in seg if "=" not in w and w not in ("env", "sudo", "nohup", "uv", "run", "time")]
        words = words[2:] if words[:1] == ["timeout"] else words
        prog = short_path(words[0]) if words else ""
        if prog in ("python", "python3") and len(words) > 1 and words[1].endswith(".py"):
            lab = {"work.py": "reporting to the Lab", "write.py": "asking the Writer", "ask.py": "asking an advisor", "experiment.py": "using the Lab's experiment tool",
                   "commit.py": "preparing a commit proposal", "send.py": "handing a job to the Lab"}
            return lab.get(short_path(words[1])) or "running " + short_path(words[1])
        if prog == "ssh":
            return "running a command on another machine"
        if prog == "sleep":
            return "waiting (sleep)"
        return "running a command"
    if name in ("Agent", "Task"):
        return "sending a helper"
    if name in ("TodoWrite", "TaskCreate", "TaskUpdate"):
        return "planning"
    return "using " + str(name or "a tool")


def step_of(lines, bg=None):
    """(the current step in words, or None) from new lines of a job's event file; the last step wins. bg: a dict kept
    by the caller between calls, of the commands and helpers it runs in the background (task id: description)."""
    step, bg = None, {} if bg is None else bg
    for ln in lines:
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "assistant" and not ev.get("parent_tool_use_id"):
            for b in (ev.get("message") or {}).get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    step = step_words(b.get("name"), b.get("input"))
                elif isinstance(b, dict) and b.get("type") == "text" and b.get("text", "").strip():
                    step = "thinking"
        elif ev.get("type") == "user" and not ev.get("parent_tool_use_id"):
            if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in (ev.get("message") or {}).get("content") or []):
                step = "thinking"
        elif ev.get("type") == "system" and ev.get("subtype") == "task_started":
            bg[str(ev.get("task_id"))] = " ".join(str(ev.get("description") or "a background step").split())[:80]
        elif ev.get("type") == "system" and ev.get("subtype") == "task_notification":
            bg.pop(str(ev.get("task_id")), None)
        elif ev.get("type") == "result":   # its answer so far; Claude Code still waits for what runs in the background
            step = ("waiting for its background step: " + next(iter(bg.values()))) if bg else "finishing"
    return step


def last_step(jid):
    try:
        return step_of(open(log_file(jid), encoding="utf-8", errors="replace").read().splitlines())
    except OSError:
        return None


# ------------------------------------------------------------------ the commands
def put(name, request, session, resume=False, parent=None, model=None, minutes=None, task=None, page=None):
    now = time.time()
    item = dict(id="j" + cast.new_run()[:7], kind="job", who="worker", because="sent with send.py", name=name, page=page, request=request, queued=now, not_before=now,
                limit_s=int((minutes or LIMIT_MIN) * 60), status="waiting", started=None, ended=None, pid=None, session=session, resume=bool(resume),
                sent_by=os.environ.get("LAB_SENT_BY") if os.environ.get("LAB_SENT_BY") in cast.SENT_BY else "you", turn=os.environ.get("LAB_TURN") or None,
                **({"parent": parent} if parent else {}), **({"model": model} if model else {}), **({"task": task} if task else {}))
    rules.change(lambda items: items.append(item))
    return item


def ack(item):
    alive = rules.server_alive()
    print(f"Job {item['id']} queued: {item['name']}.")
    print("The Lab starts it within seconds and wakes you with its report when it ends; there is nothing to wait for. "
          "End your turn now: tell the owner in one or two lines what was sent and what they will get, and roughly when."
          if alive else "The Lab is not running at the moment, so the job waits until it is started again.")


def brief_text(a):
    if a.brief_file:
        try:
            return open(a.brief_file, encoding="utf-8").read()
        except OSError as e:
            sys.exit(f"The brief file could not be read: {e}")
    return a.brief or ""


RULE_FIX = "the Judge ruled not yet"   # experiment.RULE_FIX: a Hand of the Lab answering the Judge


def fixer_on(page, words):
    """A Hand of the Lab that answers the Judge, waiting or running, on this page or on an experiment named in words."""
    for i in rules.load():
        if i.get("kind") != "job" and i.get("who") == "worker" and i.get("because") == RULE_FIX and i.get("status") in LIVE:
            m = re.fullmatch(r"experiments/([^/]+)/index\.md", str(i.get("page") or ""))
            if i.get("page") == page or (m and m.group(1) in words):
                return i, m.group(1) if m else i.get("page")
    return None, None


def page_arg(p):
    """--page as a path under pages/ (an experiment folder becomes experiments/<folder>/index.md)."""
    p = str(p or "").strip().strip("/")
    if not p:
        return None
    for lead in ("lab/pages/", "pages/"):
        if p.startswith(lead):
            p = p[len(lead):]
    if "/" not in p and not p.endswith(".md"):
        p = f"experiments/{p}/index.md"
    return p if p.endswith(".md") else p + "/index.md"


def cmd_hand(a):
    text = brief_text(a).strip()
    if not a.name.strip():
        sys.exit("Give the job a short name: send.py hand \"<name>\" '<brief>'.")
    if len(text) < 20:
        sys.exit("The brief is missing or too short. Give a complete brief, as for any Hand: send.py hand \"<name>\" '<brief>' (or --brief-file <file>).")
    task, page = a.task, page_arg(a.page)
    busy, which = fixer_on(page, a.name + " " + text)
    if busy and not a.anyway:
        sys.exit(f"Not queued: a Hand of the Lab is answering the Judge on {which} now (round {busy.get('round') or '?'}), and only one Hand works on an experiment at a time. "
                 f"It ends within {round((busy.get('limit_s') or 0) / 60)} min; `python3 {LABREL}/tools/experiment.py status {which}` shows how it stands. "
                 "Send this job after it, or give --anyway if this job is about something else.")
    request = text + ("" if task is None else f"\n\nKind of work: {task}.")
    ack(put(" ".join(a.name.split())[:120], request, str(uuid.uuid4()), model=a.model, minutes=a.minutes, task=task, page=page))


def cmd_continue(a):
    old = find(a.id)
    if old is None:
        sys.exit(f"There is no job {a.id}. See: send.py list")
    chain = [i for i in jobs() if i.get("session") == old.get("session")]
    if any(i.get("status") in LIVE for i in chain):
        sys.exit(f"Job {a.id} (or a follow-up of it) is still {next(i['status'] for i in chain if i.get('status') in LIVE)}. Its report wakes you when it ends; continue it then.")
    if not any(i.get("started") for i in chain):
        sys.exit(f"Job {a.id} never started, so there is nothing to continue. Send a new one with send.py hand.")
    msg = (a.message or "").strip()
    if not msg:
        sys.exit("Give the message for the Hand: send.py continue <job id> '<message>'.")
    base = old.get("name") or "job"
    ack(put(base if base.endswith("(follow-up)") else base + " (follow-up)", msg, old["session"], resume=True, parent=old["id"],
            model=a.model or old.get("model"), minutes=a.minutes, task=old.get("task"), page=old.get("page")))


def line(i):
    st = i.get("status")
    if st == "running":
        t = f"running for {dur(time.time() - (i.get('started') or time.time()))}" + (f", {last_step(i['id'])}" if last_step(i["id"]) else "")
    elif st == "waiting":
        t = "waiting to start"
    else:
        t = f"{st} after {dur(i.get('seconds') or ((i.get('ended') or 0) - (i.get('started') or i.get('ended') or 0)))}"
    return f"{i['id']}  {i.get('name')}: {t}"


def cmd_list(a):
    today = time.strftime("%Y-%m-%d")
    got = [i for i in jobs() if i.get("status") in LIVE or time.strftime("%Y-%m-%d", time.localtime(i.get("ended") or 0)) == today]
    if not got:
        print("No job runs or waits, and none ended today.")
    for i in got:
        print(line(i))


def cmd_status(a):
    i = find(a.id)
    if i is None:
        sys.exit(f"There is no job {a.id}. See: send.py list")
    print(line(i))
    if i.get("note"):
        print("Note: " + str(i["note"]))
    if i.get("status") not in LIVE:
        try:
            print("\nThe Hand's final report:\n\n" + open(report_file(i["id"]), encoding="utf-8").read().strip())
        except OSError:
            print("\nNo final report was kept.")


def main():
    ap = argparse.ArgumentParser(prog=f"python3 {LABREL}/tools/send.py", description="Hand a job to the Lab; it runs on its own and wakes the Archmage when it ends.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    h = sub.add_parser("hand", help="queue a Hand with a brief")
    h.add_argument("name", help="three to six words naming the job")
    h.add_argument("brief", nargs="?", help="the whole brief, as one argument (in single quotes)")
    h.add_argument("--brief-file", help="read the brief from this file instead")
    h.add_argument("--model", choices=("opus", "sonnet", "haiku"), help="the model of the Hand (default: as set on the Hand's page)")
    h.add_argument("--minutes", type=float, help=f"stop it after this long (default {LIMIT_MIN})")
    h.add_argument("--task", choices=KINDS, help="the kind of work, which sets the Hand's color")
    h.add_argument("--page", help="the experiment the job is about (its folder): the Lab starts no Hand of its own to answer the Judge on it meanwhile")
    h.add_argument("--anyway", action="store_true", help="queue it even while a Hand of the Lab answers the Judge on an experiment it names")
    c = sub.add_parser("continue", help="run the same Hand again with a follow-up, with its earlier context")
    c.add_argument("id"); c.add_argument("message")
    c.add_argument("--model", choices=("opus", "sonnet", "haiku")); c.add_argument("--minutes", type=float)
    sub.add_parser("list", help="the jobs that run or wait, and those that ended today")
    s = sub.add_parser("status", help="one job; its final report once it ended")
    s.add_argument("id")
    a = ap.parse_args()
    if a.cmd == "hand" and a.minutes is not None and not 1 <= a.minutes <= 600:
        sys.exit("--minutes must be between 1 and 600.")
    dict(hand=cmd_hand, **{"continue": cmd_continue}, list=cmd_list, status=cmd_status)[a.cmd](a)


if __name__ == "__main__":
    main()
