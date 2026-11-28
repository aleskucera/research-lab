"""The checks of texts and figures that the Lab runs in rounds: the Scribe's, the Arithmancer's and the Painter's.

A check is one file <Lab folder>/state/checks/<id>.json. The server (app/server.py, "checks") makes it when a rule
fires, queues the reviewer with the id of the check in the request, and moves the check on when the reviewer's run
has ended. The reviewer records what it finds with tools/edit.py (the Scribe, the Arithmancer) or tools/look.py
(the Painter); each finding is added to the round that is open. When the server closes a round, nothing more can be
added to it. The server opens at most one round more (the one round with the Writer, or with a Hand that fixes a
figure); a third round is never opened, by the program and not by the brief.

    new(kind, **fields)        make a check and return it
    load(cid)                  the check, or None
    change(cid, fn)            apply fn(check) under a lock, write it back, and pass on what fn returned
    all_checks(kind=None)      every check, newest first
    section_span(text, head)   (start, end) of the text under the heading "## head", or None
    scope_of(c, text)          (start, end) of the part of the file the check is about
    occurrences(text, s)       how often s occurs in text

A check: id, kind ("text", "proof" or "look"), who (the id of the reviewer in cast.json), target (the file, from
the top of the project), page (a path under pages/, when the file is a page of the Lab), scope ("file", or the
name of the one section it is about, such as "Reading"), because (the rule), created, state, round (the number of
the open round, or None when no round is open), rounds ([{n, rule_run, opened, closed}]), findings, and what each
kind adds: for a text, applied (what the Lab changed, each with what undoes it), proposed (for a file that is not
changed by the Lab: the change prepared for the owner), passages (what went to the Writer and came back); for a
proof, equations, symbols and second (the second derivation); for a look, pictures and the Hand that fixed a figure.
"""
import fcntl
import json
import os
import time

import cast
from project import STATE

DIR = os.path.join(STATE, "checks")
KINDS = ("text", "proof", "look")


def path(cid):
    if not cid or not all(ch.isalnum() for ch in str(cid)):
        raise ValueError(f"not the id of a check: {cid!r}")
    return os.path.join(DIR, f"{cid}.json")


def load(cid):
    try:
        d = json.load(open(path(cid), encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def new(kind, **fields):
    if kind not in KINDS:
        raise ValueError(kind)
    c = dict(id=cast.new_run()[:10], kind=kind, created=time.time(), state="open", round=None, rounds=[], findings=[])
    c.update(fields)
    os.makedirs(DIR, exist_ok=True)
    cast.write_atomic(path(c["id"]), json.dumps(c, indent=1, ensure_ascii=False) + "\n")
    return c


def change(cid, fn):
    """Apply fn(check) under a lock and write the check back; fn's return value is passed on. None when there is no such check."""
    os.makedirs(DIR, exist_ok=True)
    with open(os.path.join(DIR, ".lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        c = load(cid)
        if c is None:
            return None
        out = fn(c)
        cast.write_atomic(path(cid), json.dumps(c, indent=1, ensure_ascii=False) + "\n")
    return out


def all_checks(kind=None):
    out = []
    try:
        names = os.listdir(DIR)
    except OSError:
        return out
    for f in names:
        if f.endswith(".json"):
            c = load(f[:-5])
            if c and c.get("id") and c.get("kind") in KINDS and (kind is None or c.get("kind") == kind):
                out.append(c)
    return sorted(out, key=lambda c: -(c.get("created") or 0))


def section_span(text, head):
    """(start, end) of the body of the section `## <head>` (up to the next heading of level one or two), or None."""
    import re
    m = re.search(rf"^##[ \t]+{re.escape(head)}[ \t]*\n", text, re.M)
    if not m:
        return None
    n = re.compile(r"^#{1,2}[ \t]+\S", re.M).search(text, m.end())
    return m.end(), (n.start() if n else len(text))


def scope_of(c, text):
    """(start, end) of what the check is about in the text of its file: the whole file, or one section."""
    if (c.get("scope") or "file") == "file":
        return 0, len(text)
    return section_span(text, c["scope"])


def occurrences(text, s):
    if not s:
        return 0
    n, i = 0, text.find(s)
    while i >= 0:
        n += 1
        i = text.find(s, i + 1)
    return n


def rule_who():
    """The reviewer of the rule run this process belongs to (LAB_RULE_RUN), or None outside a rule run."""
    import rules
    rid = os.environ.get("LAB_RULE_RUN") if os.environ.get("LAB_SENT_BY") == "rule" else None
    return next((i.get("who") for i in rules.load() if i.get("id") == rid), None) if rid else None
