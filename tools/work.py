"""Report background work of an agent into the Lab's list (the ring in the bar and the drawer).

    python <Lab folder>/tools/work.py start "Maintainability review" --where local --note "reading src/model"
    python <Lab folder>/tools/work.py done  "Maintainability review" --link /reviews/2025-03-14-maintainability.md --note "7 findings"
    python <Lab folder>/tools/work.py fail  "Maintainability review" --note "could not read the folder"
    python <Lab folder>/tools/work.py wait  "Maintainability review" --note "needs a decision: ..."

A reviewer also says who it is and leaves a spoken message; the app then shows its portrait with that message:

    python <Lab folder>/tools/work.py done "Maintainability review" --who maintainability --link /reviews/... --say "Ten notes for you. ..."

A caller that knows more can record it for the character's page (/cast/<who>): what was asked, a short result, and
the tokens a subagent used:

    python <Lab folder>/tools/work.py done "Maintainability review" --who maintainability --asked "read src/model" --result "10 findings" --tokens 84000

Each finished run is also kept for good in <Lab folder>/state/log/<who>.jsonl (see tools/cast.py).

Entries live in <Lab folder>/state/work.json. The app shows running ones under "Working now" and those that ended
today under "Finished today". The name identifies an entry: "done" closes the running entry of that name.

In a project the command is the wrapper <Lab folder>/tools/work.py, which finds the app and names the Lab folder.
"""
import argparse
import json
import os
import tempfile
import time

import cast
from project import STATE

PATH = os.path.join(STATE, "work.json")
STATUS = {"start": "running", "done": "done", "fail": "failed", "wait": "waiting"}


def load():
    try:
        return json.load(open(PATH, encoding="utf-8"))
    except (OSError, ValueError):
        return []


def save(items):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(PATH))
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(items[-60:], f, indent=1)
    os.replace(tmp, PATH)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("verb", choices=list(STATUS))
    ap.add_argument("name")
    ap.add_argument("--where", default=None)
    ap.add_argument("--note", default=None)
    ap.add_argument("--link", default=None)
    ap.add_argument("--who", default=None, choices=list(cast.registry()))
    ap.add_argument("--say", default=None)
    ap.add_argument("--task", default=None, choices=["code", "experiment", "search", "figure", "other"], help="for a Hand: the kind of work, which sets its color")
    ap.add_argument("--asked", default=None, help="what was asked, for the log")
    ap.add_argument("--result", default=None, help="a short result, for the log")
    ap.add_argument("--tokens-in", type=int, default=None)
    ap.add_argument("--tokens-out", type=int, default=None)
    ap.add_argument("--tokens", type=int, default=None, help="total tokens, when the split is not known")
    ap.add_argument("--cost", type=float, default=None, help="cost in USD, where known")
    ap.add_argument("--model", default=None)
    ap.add_argument("--no-log", action="store_true", help="the caller writes the log record itself")
    a = ap.parse_args()
    items, now = load(), time.time()
    cur = next((w for w in reversed(items) if w["name"] == a.name and w.get("ended") is None), None)
    if a.verb == "start" or cur is None:
        cur = dict(name=a.name, kind="agent", where=a.where or "local", started=now, ended=None, run=cast.new_run())
        items.append(cur)
    cur["status"] = STATUS[a.verb]
    if a.verb in ("done", "fail"):
        cur["ended"] = now
    for k in ("where", "note", "link", "who", "say", "task"):
        if getattr(a, k) is not None:
            cur[k] = getattr(a, k)
    if a.asked is not None or (a.verb == "start" and a.note):
        cur["asked"] = a.asked if a.asked is not None else a.note
    for k, v in (("tokens_in", a.tokens_in), ("tokens_out", a.tokens_out), ("tokens_total", a.tokens), ("cost_usd", a.cost), ("model", a.model), ("result", a.result)):
        if v is not None:
            cur[k] = v
    cur.setdefault("run", cast.new_run())
    save(items)
    if cur.get("who") and not a.no_log:   # the permanent log: opened at the start if the character is known, closed at the end
        try:
            new = dict(run=cur["run"], who=cur["who"], name=cur["name"], asked=cur.get("asked"), started=cur["started"], ended=cur["ended"], status=cur["status"],
                       result=cur.get("result") or cur.get("say") or (cur.get("note") if cur["ended"] else None), link=cur.get("link"), model=cur.get("model"),
                       tokens_in=cur.get("tokens_in"), tokens_out=cur.get("tokens_out"), tokens_total=cur.get("tokens_total"), cost_usd=cur.get("cost_usd"))
            cast.log_change(cur["who"], cur["run"], lambda old: cast.record(**dict({k: v for k, v in (old or {}).items() if v is not None}, **{k: v for k, v in new.items() if v is not None or k in ("ended",)})), add=True)
        except Exception as e:  # noqa: BLE001  the list of work must not fail because the log could not be written
            print(f"(log not written: {e!r})")
    print(f"{a.name}: {cur['status']}")
