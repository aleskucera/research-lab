"""The queue of rule runs: reviewers that the Lab starts by itself when a rule fires, without a turn of the chat.

A rule run is one entry of <Lab folder>/state/rules.json. Tools put entries there (experiment.py does, at `ready`, at
a launch and at `score`); the server (app/server.py, "rule runs") takes them out, starts each as a run of Claude Code
of its own, at most three at once, and writes back how it ended. The file is the whole interface, so an entry that
was put while the server was down, or that was waiting when the server was stopped, runs when the server is up again.

    put(who, because, page, request, delay=0)    queue a run of the reviewer `who` (an id of cast.json)
    load()                                       the entries, oldest first
    change(fn)                                   apply fn to the list under a lock and write it back

An entry: id, who, because (the name of the rule, shown beside the gold "§"), page (a path under pages/), request
(what the reviewer is asked), file (a watched file outside the Lab, from the top of the project, when the rule is
about one), queued, not_before (it does not start earlier), limit_s (after that long it is stopped
and recorded as "ran out of time"), status (waiting, running, done, failed, ran out of time), started, ended, pid,
and optionally model and profile (of the guard), note (why it failed, in words), retry_of and retried (a run that ended
without a ruling is started once more; the two entries name each other).
"""
import fcntl
import json
import os
import time

import cast
from project import STATE

FILE = os.path.join(STATE, "rules.json")
ALIVE = os.path.join(STATE, "rules_alive")   # touched by the server every few seconds: a tool can tell whether rule runs will start
LIMIT_S = {"referee": 15 * 60, "speed": 25 * 60, "resources": 15 * 60, "audit": 25 * 60, "citations": 25 * 60, "proof": 25 * 60, "worker": 60 * 60, "steward": 20 * 60,
           "editor": 15 * 60, "skeptic": 25 * 60, "viewer": 20 * 60}
KEEP = 120


def load():
    try:
        d = json.load(open(FILE, encoding="utf-8"))
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def change(fn):
    """Apply fn(items) under a lock; fn changes the list in place and its return value is passed on."""
    os.makedirs(STATE, exist_ok=True)
    with open(FILE + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        items = load()
        out = fn(items)
        live = [i for i in items if i.get("status") in ("waiting", "running")]
        past = [i for i in items if i.get("status") not in ("waiting", "running")][-KEEP:]
        cast.write_atomic(FILE, json.dumps(sorted(past + live, key=lambda i: i.get("queued") or 0), indent=1, ensure_ascii=False) + "\n")
    return out


def put(who, because, page, request, delay=0, limit_s=None, file=None, model=None, profile=None):
    """Queue one run. Nothing is added when the same reviewer already waits for the same page (and file) under the same rule.
    model: the model for this run instead of the one on the character's page; profile: the guard's profile instead of "open"."""
    now = time.time()
    item = dict(id=cast.new_run(), who=who, because=because, page=page, request=request, queued=now, not_before=now + max(0, delay),
                limit_s=limit_s or LIMIT_S.get(who, 20 * 60), status="waiting", started=None, ended=None, pid=None, **(dict(file=file) if file else {}),
                **(dict(model=model) if model else {}), **(dict(profile=profile) if profile else {}))

    def add(items):
        if any(i.get("status") == "waiting" and (i.get("who"), i.get("because"), i.get("page"), i.get("file")) == (who, because, page, file) for i in items):
            return None
        items.append(item)
        return item
    return change(add)


def server_alive():
    """Did a server of this Lab folder look at the queue in the last half minute?"""
    try:
        return time.time() - os.path.getmtime(ALIVE) < 30
    except OSError:
        return False
