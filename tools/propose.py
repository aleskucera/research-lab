"""Proposals for runs: the smallest run that would settle an untested rival explanation, as the Duelist names it.

    python <Lab folder>/tools/propose.py experiment --question "<what it would settle>" --bar "<the bar, with its number>" --minutes <expected length> --script <path> --page <page> --by skeptic [--rival "<the rival explanation>"]
    python <Lab folder>/tools/propose.py list

A proposal is only a proposal. It is kept in <Lab folder>/state/proposals.json, shown on the page /proposals
(linked from the reference block of the left panel and from the page of the question that the page it concerns belongs to), and
passed to the Archmage as a quiet item through the Herald. It becomes an experiment only through the usual way: a
page with Bars and Setup, the Judge, and the owner's approval.

--page is the page the conclusion stands on (a path under pages/, or the folder of an experiment); --script is the
script the run would use, from the top of the project (it may not exist yet: say so in --question).
"""
import argparse
import fcntl
import json
import os
import subprocess
import sys
import time

import cast
import experiment
from dates import eu_when
from project import STATE

FILE = os.path.join(STATE, "proposals.json")
WORK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "work.py")


def load():
    try:
        d = json.load(open(FILE, encoding="utf-8"))
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def change(fn):
    os.makedirs(STATE, exist_ok=True)
    with open(FILE + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        items = load()
        out = fn(items)
        cast.write_atomic(FILE, json.dumps(items, indent=1, ensure_ascii=False) + "\n")
    return out


def add(a):
    for k in ("question", "bar", "script", "page"):
        if not (getattr(a, k) or "").strip():
            sys.exit(f"Not recorded: --{k} is needed.")
    if a.minutes is None or a.minutes <= 0:
        sys.exit("Not recorded: --minutes is the expected length of the run, a number above zero.")
    page = experiment.page_of(a.page) or a.page.strip("/")
    item = dict(id=cast.new_run()[:8], question=" ".join(a.question.split())[:600], bar=" ".join(a.bar.split())[:600], minutes=a.minutes, script=a.script.strip(),
                page=page, rival=" ".join((a.rival or "").split())[:600], by=a.by or "skeptic", t=time.time(), state="proposed",
                rule_run=os.environ.get("LAB_RULE_RUN") if os.environ.get("LAB_SENT_BY") == "rule" else None)
    change(lambda items: items.append(item))
    who = item["by"] if item["by"] in cast.registry() else None
    say = (f"For the Archmage: a proposed run, {a.minutes:g} min, to settle this: {item['question']} Bar: {item['bar']} Script: {item['script']}. "
           "Nothing is asked of the owner now: the Archmage decides whether a page is written for it, and only that page would come to the owner for approval.")
    subprocess.run([sys.executable, WORK, "done", f"Proposal: {item['question'][:60]}", "--no-log", "--link", "/proposals", "--note", "a proposal for a run", "--say", say]
                   + (["--who", who] if who else []) + (["--page", page] if experiment.page_of(page) else []), capture_output=True)
    print(f"Recorded proposal {item['id']}. It is listed on /proposals and passed to the Archmage as a quiet item.")


def show(_a):
    items = load()
    if not items:
        print("No proposals."); return
    for i in items[::-1]:
        print(f"{i['id']}  {eu_when(i['t'], year=False)}  {i['state']:9s}  {i['minutes']:g} min  {i['question']}\n    bar: {i['bar']}\n    script: {i['script']}  page: {i['page']}  by: {i['by']}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Proposals for runs. See the top of this file.")
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("experiment")
    for o in ("question", "bar", "script", "page", "by", "rival"):
        p.add_argument("--" + o)
    p.add_argument("--minutes", type=float)
    sub.add_parser("list")
    a = ap.parse_args()
    (add if a.verb == "experiment" else show)(a)
