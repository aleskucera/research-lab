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

Who started the work and why, and the page it concerns, are kept with it and shown in the Lab:

    python <Lab folder>/tools/work.py start "Protocol check" --who referee --sent-by rule --because "before an experiment starts" --page experiments/<folder>

Work started from the Lab's chat is marked by itself (sent by the Archmage, or by you when you asked for a character
from its page). A review ends with a ruling and one sentence of reason:

    python <Lab folder>/tools/work.py done "Protocol check" --who referee --page experiments/<folder> --ruling "may launch" --reason "Three bars, each with a number."

Before a launch the Judge sorts what he found into blocking points and notes to fix, each given once per point:

    ... --ruling "not yet" --blocking "<a point that must be settled before the run>" --to-fix "<a point that does not block>"

"not yet" needs at least one --blocking, and "may launch" takes none. The notes are kept with the experiment and
checked by the Tracker after the run.

A review also leaves a note for the owner, three short lines and a level (tools/ownernote.py has the limits; a note
that breaks them is refused with what to shorten):

    ... --verdict "Let it finish." --effect "<one sentence: what was found, and whether the result is affected>" \
        --todo "<at most 15 words, or Nothing.>" --level <fine|next|result>

The rulings are fine, flag and return; before a launch the Judge rules "may launch" or "not yet". With a ruling
on an experiment page, marks of the page's Bars and Setup sections are stored too: experiment.py compares them at
the launch. A reviewer that returns a running experiment adds `--saves <minutes>`, the time that stopping, fixing and
relaunching saves; the Lab passes it on with the return.

Each finished run is also kept for good in <Lab folder>/state/log/<who>.jsonl (see tools/cast.py).

Entries live in <Lab folder>/state/work.json. The app shows running ones under "Working now" and those that ended
today under "Finished today". The name identifies an entry: "done" closes the running entry of that name (when two of the same name run at once, the
one of the same rule run or the same page).

In a project the command is the wrapper <Lab folder>/tools/work.py, which finds the app and names the Lab folder.
"""
import argparse
import json
import os
import tempfile
import time

import cast
import experiment
import ownernote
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
    ap.add_argument("--blocked", type=int, default=None, help="for the Archmage: how many of his own steps the Lab refused in this run")
    ap.add_argument("--no-log", action="store_true", help="the caller writes the log record itself")
    ap.add_argument("--usage-scope", default=None, choices=["turn"], help="for the Archmage: the tokens and cost are this turn's share, not the total of the conversation")
    ap.add_argument("--session", default=None, help="for the Archmage: the session of the conversation")
    ap.add_argument("--sent-by", default=None, choices=list(cast.SENT_BY), help="who started this work: you, the Archmage, or a rule")
    ap.add_argument("--because", default=None, help="why it was started: the name of the rule, or a few words")
    ap.add_argument("--page", default=None, help="the page it concerns: the folder name of an experiment, or a path under pages/")
    ap.add_argument("--ruling", default=None, choices=list(experiment.RULINGS), help="how a review ends; \"may launch\" and \"not yet\" are the Judge's, before a launch")
    ap.add_argument("--reason", default=None, help="one sentence of reason for the ruling")
    ap.add_argument("--verdict", default=None, help="the note for the owner, line 1: at most 6 plain words")
    ap.add_argument("--effect", default=None, help="line 2: one sentence, at most 25 words and 2 numbers: what was found and whether the result is affected")
    ap.add_argument("--todo", default=None, help="line 3: at most 15 words, or exactly \"Nothing.\"")
    ap.add_argument("--level", default=None, choices=list(ownernote.LEVELS), help="fine: nothing found, or settled with nothing left to do; next: the result stands, do something differently later; result: bears on a result or conclusion and is still open (change it later with ownernote.py level)")
    ap.add_argument("--flag", action="append", default=None, metavar="ID", help="with the note: the id of a flag on the family's card that the note is about (may be given twice)")
    ap.add_argument("--blocking", action="append", default=None, metavar="POINT", help="the Judge before a launch: a point that blocks it (once per point); \"not yet\" needs at least one")
    ap.add_argument("--to-fix", action="append", default=None, metavar="POINT", help="the Judge before a launch: a note to fix that does not block (once per point)")
    ap.add_argument("--saves", type=float, default=None, metavar="MINUTES", help="with the ruling return on a running experiment: the minutes that stopping, fixing and relaunching saves")
    a = ap.parse_args()
    if a.ruling in experiment.BEFORE and a.who != "referee":
        ap.error(f"only the Judge (--who referee) rules \"{a.ruling}\"")
    a.blocking = [" ".join(x.split()) for x in a.blocking or [] if x.strip()] or None
    a.to_fix = [" ".join(x.split()) for x in a.to_fix or [] if x.strip()] or None
    if (a.blocking or a.to_fix) and a.ruling not in experiment.BEFORE:
        ap.error("--blocking and --to-fix go with a ruling of the Judge before a launch (\"may launch\" or \"not yet\")")
    if a.ruling == "not yet" and not a.blocking:
        ap.error("\"not yet\" needs at least one blocking point: --blocking \"<point>\" once per point. A point that does not change what is measured or how it is read "
                 "(times, hashes, wording, how something was made) is a note: --to-fix \"<point>\", and with only notes the ruling is \"may launch\". Nothing was recorded; run the command again.")
    if a.ruling == "may launch" and a.blocking:
        ap.error("a blocking point means \"not yet\"; with only notes to fix (--to-fix) the ruling is \"may launch\". Nothing was recorded; run the command again.")
    note = None
    if any(x is not None for x in (a.verdict, a.effect, a.todo, a.level)):
        note = ownernote.make(a.verdict, a.effect, a.todo, a.level, a.flag)
        bad = ownernote.problems(note)
        if bad:
            ap.error("the note for the owner is not kept:\n  " + "\n  ".join(bad))
    elif a.ruling is not None and a.verb == "done":
        print("(note: a ruling without --verdict, --effect, --todo and --level; the page shows the reason in their place. See tools/ownernote.py.)")
    if a.page is not None:
        page = experiment.page_of(a.page)
        if page is None or experiment.page_text(page) is None:
            print(f"(note: there is no page {a.page!r} under pages/; kept as written)")
        a.page = page or a.page
    items, now = load(), time.time()
    # The entry this call is about. Several runs may carry the same name at once (two experiments, each with its
    # Clockwright): a run that the Lab started by a rule is told apart by the id of its rule run, any other by its page.
    live = [w for w in items if w["name"] == a.name and w.get("ended") is None]
    rule_run = os.environ.get("LAB_RULE_RUN") if os.environ.get("LAB_SENT_BY") == "rule" else None
    if rule_run and (any(w.get("rule_run") == rule_run for w in live) or not a.page or a.verb != "wait"):
        live = [w for w in live if w.get("rule_run") == rule_run]
    elif rule_run:   # an entry of a page (an approval that waits) raised again from inside another run: the same entry, not a second one (7.12.2026)
        live = [w for w in live if w.get("page") == a.page]
    elif a.page and any(w.get("page") == a.page for w in live):
        live = [w for w in live if w.get("page") == a.page]
    else:
        live = [w for w in live if not w.get("rule_run")] or live
    cur = live[-1] if live else None
    if a.verb == "start" or cur is None:
        cur = dict(name=a.name, kind="agent", where=a.where or "local", started=now, ended=None, run=cast.new_run())
        cur.update({k: v for k, v in cast.origin(a.who).items() if v is not None})   # started from the Lab's chat: marked by itself
        items.append(cur)
    cur["status"] = STATUS[a.verb]
    if a.verb in ("done", "fail"):
        cur["ended"] = now
    for k in ("where", "note", "link", "who", "say", "task", "sent_by", "because", "page", "ruling", "reason", "blocking", "to_fix"):
        if getattr(a, k) is not None:
            cur[k] = getattr(a, k)
    if a.asked is not None or (a.verb == "start" and a.note):
        cur["asked"] = a.asked if a.asked is not None else a.note
    for k, v in (("tokens_in", a.tokens_in), ("tokens_out", a.tokens_out), ("tokens_total", a.tokens), ("cost_usd", a.cost), ("model", a.model), ("result", a.result), ("blocked", a.blocked),
                 ("usage_scope", a.usage_scope), ("session", a.session)):
        if v is not None:
            cur[k] = v
    if a.saves is not None:
        cur["saving_min"] = a.saves
    if note is not None:
        cur["owner_note"] = note
    if a.ruling is not None and experiment.name_of(cur.get("page")):   # the Bars the ruling was given on
        cur.update(experiment.marks_of(cur["page"]))
    cur.setdefault("run", cast.new_run())
    save(items)
    if cur.get("who") and not a.no_log:   # the permanent log: opened at the start if the character is known, closed at the end
        try:
            new = dict(run=cur["run"], who=cur["who"], name=cur["name"], asked=cur.get("asked"), started=cur["started"], ended=cur["ended"], status=cur["status"],
                       result=cur.get("result") or cur.get("say") or (cur.get("note") if cur["ended"] else None), link=cur.get("link"), model=cur.get("model"),
                       tokens_in=cur.get("tokens_in"), tokens_out=cur.get("tokens_out"), tokens_total=cur.get("tokens_total"), cost_usd=cur.get("cost_usd"), blocked=cur.get("blocked"),
                       **{k: cur.get(k) for k in ("sent_by", "because", "page", "ruling", "reason", "blocking", "to_fix", "bars_hash", "setup_hash", "turn", "task", "rule_run", "saving_min", "usage_scope", "session", "owner_note")})
            cast.log_change(cur["who"], cur["run"], lambda old: cast.record(**dict({k: v for k, v in (old or {}).items() if v is not None}, **{k: v for k, v in new.items() if v is not None or k in ("ended",)})), add=True)
        except Exception as e:  # noqa: BLE001  the list of work must not fail because the log could not be written
            print(f"(log not written: {e!r})")
    print(f"{a.name}: {cur['status']}")
