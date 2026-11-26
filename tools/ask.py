"""Ask an advisor of the Lab a question and print the answer.

    python <Lab folder>/tools/ask.py librarian "<question>" [--depth shelf|search|survey] [--page <page>] [--by <who>]
    python <Lab folder>/tools/ask.py arithmancer "<question>" [--page <page>] [--by <who>]
    python <Lab folder>/tools/ask.py librarian --thread <id>        the answer to an earlier question, when it took long

The advisors are the Librarian (what is known, what a cited work says, whether an idea is new) and the Arithmancer
(a derivation, a symbol, whether a formula says what the text says). The question goes to the running Lab, which
starts the advisor in a run of its own, under the advisor's own limits, and keeps question and answer as a thread
under "Consultations" on the advisor's page. The tool waits for the answer (--wait seconds, 540 by default) and
prints it. When the answer takes longer, it prints the id of the thread and ends with code 3; call again with
--thread.

--depth is for the Librarian: shelf (only what is already in his Library, seconds), search (he may send one or two
Searchers to the web, minutes), survey (several Searchers and a page, longer). Without it he starts at the shelf and
goes as far as a search when the shelf does not answer.
--page names the page of the Lab the question is about (a path under pages/).
--by says who asks, as an id of the cast (worker for a Hand, a reviewer's id). Without it the tool takes it from the
environment the Lab gave the run: the Archmage's turn, a rule run, an advisor's run; from a terminal it is "terminal".

The Lab must be running (`<Lab folder>/lab serve`). A consultation cannot start another consultation.
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

import cast
import project
import rules

DEPTHS = ("shelf", "search", "survey")


def port():
    try:
        return int(json.load(open(os.path.join(project.STATE, "server.json"), encoding="utf-8"))["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return project.config()["port"]


def call(path, body=None, timeout=30):
    req = urllib.request.Request(f"http://127.0.0.1:{port()}{path}", data=None if body is None else json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=timeout).read())
    except (urllib.error.URLError, OSError, ValueError) as e:
        sys.exit(f"The Lab did not answer ({e}). An advisor is asked through the running Lab: start it with `{project.LABREL}/lab serve`.")


def asker(by):
    """Who asks: --by, else what the environment of the caller says."""
    if by:
        return by
    if os.environ.get("LAB_ADVISOR"):
        return os.environ["LAB_ADVISOR"]
    if os.environ.get("LAB_SENT_BY") == "rule":
        return next((i.get("who") for i in rules.load() if i.get("id") == os.environ.get("LAB_RULE_RUN")), None) or "rule"
    if os.environ.get("LAB_SENT_BY") == "archmage":
        return "archmage"
    return "terminal"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Ask an advisor of the Lab.")
    ap.add_argument("advisor", choices=sorted(cast.ADVISORS))
    ap.add_argument("question", nargs="?")
    ap.add_argument("--depth", choices=DEPTHS, default=None)
    ap.add_argument("--page", default=None)
    ap.add_argument("--by", default=None)
    ap.add_argument("--wait", type=int, default=540, help="seconds to wait for the answer")
    ap.add_argument("--thread", default=None, help="print the answer of an earlier question")
    a = ap.parse_args()
    cid = cast.ADVISORS[a.advisor]
    if a.thread is None:
        if not a.question or not a.question.strip():
            ap.error("give the question in quotes")
        if int(os.environ.get("LAB_ASK_DEPTH") or 0) >= 1:
            sys.exit("This run is itself a consultation, and a consultation cannot start another. Say in your answer what should be asked.")
        if os.environ.get("LAB_ADVISOR") == cid:
            sys.exit("An advisor does not ask itself.")
        d = call(f"/api/advisor/{cid}/ask", dict(question=a.question, depth=a.depth, page=a.page, by=asker(a.by)))
        if d.get("error"):
            sys.exit("Not asked: " + d["error"])
        a.thread = d["thread"]
    end = time.time() + max(0, a.wait)
    while True:
        d = call(f"/api/advisor/{cid}/thread/{a.thread}")
        if d.get("error"):
            sys.exit(d["error"])
        if not d.get("busy"):
            last = next((m for m in reversed(d.get("chat") or []) if m.get("role") != "you"), None)
            if last is None:
                sys.exit(f"There is no answer in thread {a.thread}.")
            print(last.get("text") or "")
            print(f"\n[{d.get('name')}, thread {a.thread}, asked by {d.get('by') or 'you'}; kept under Consultations on /cast/{cid}]")
            sys.exit(1 if last.get("error") else 0)
        if time.time() > end:
            print(f"{d.get('name')} is still working on it ({d.get('activity') or 'thinking'}). Get the answer later with:\n"
                  f"    python3 {project.LABREL}/tools/ask.py {a.advisor} --thread {a.thread}")
            sys.exit(3)
        time.sleep(2)
