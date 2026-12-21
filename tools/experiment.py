"""The state of an experiment: whether it may start, when it was launched, when it ended, when it was scored.
Used from the project root:

    python <Lab folder>/tools/experiment.py ready    <page folder> [--where <machine>] [--minutes <expected length>] [--until-exit] [--attempts] -- <the command that starts the run>
    python <Lab folder>/tools/experiment.py ready    <page folder> --again    the same start command, machine and minutes as the last `ready`
    python <Lab folder>/tools/experiment.py stuck    <page folder> "<one or two plain sentences for the owner>"   a point of the Judge needs a change of a bar, a higher cost or another machine
    python <Lab folder>/tools/experiment.py launch   <page folder> [--where <machine>] [--job <id>] [--minutes <expected length>] [-- <the command you start>]
    python <Lab folder>/tools/experiment.py relaunch <page folder> [--minutes <expected length>] [--attempts] [-- <the command that starts the run>]
    python <Lab folder>/tools/experiment.py attempts <page folder>            further attempts may follow (a repair): the end of a run queues no scoring
    python <Lab folder>/tools/experiment.py complete <page folder>            the last attempt has run (or runs now): the page is scored after it
    python <Lab folder>/tools/experiment.py withdraw <page folder> "<reason>"   take a page that was declared ready out of the queue
    python <Lab folder>/tools/experiment.py end      <page folder>
    python <Lab folder>/tools/experiment.py score    <page folder> [--surprise "<bar>: expected holds, failed" ...]
    python <Lab folder>/tools/experiment.py status   <page folder>
    python <Lab folder>/tools/experiment.py approved <page folder>            the Bars, the cost and the Setup as the owner approved them
    python <Lab folder>/tools/experiment.py estimate <page folder> --minutes <minutes from now until the run ends> [--by speed]
    python <Lab folder>/tools/experiment.py family   <page folder> <family>   which card the run belongs to
    python <Lab folder>/tools/experiment.py needs    <family> [--machine M] [--gpus N] [--cores N] [--mem-gb N] [--minutes N] [--note "..."]
    python <Lab folder>/tools/experiment.py flag add --family <family> --by <speed|resources> --what "..." --seen "..." --recognize "..." --saving <minutes per run> [--fix <minutes the fix would take>] [--plain "<what it is, in one plain sentence for the owner>"] [--share <part of the run, 0 to 1>] [--file <path> [--function <name>]]
    python <Lab folder>/tools/experiment.py flag <id> fixed  "<what was changed>"
    python <Lab folder>/tools/experiment.py flag <id> notnow "<reason>" [--page <page folder>]
    python <Lab folder>/tools/experiment.py flag edit <id> [--what "..."] [--seen "..."] [--recognize "..."] [--saving <minutes>] [--share <0 to 1>] [--file <path> [--function <name>]] [--by <who>]
    python <Lab folder>/tools/experiment.py flag list

The page folder is the name of the experiment's folder under <Lab folder>/pages/experiments/.

The usual way: whoever wrote the page declares it ready with `ready` and the command that starts the run, and does not
wait. `ready` stores the command, looks for open flags that apply to the script, compares the machine request with the
card of the script's family, and queues the Judge (a rule run, see tools/rules.py). The Lab's server then starts the
stored command by itself, from the top of the project, as soon as all of this holds for the page as it is now:

1. the latest ruling of the Judge on the page before a launch is "may launch", given on the text of its two sections
   `## Bars` and `## Setup` as they are now (a mark of each is taken after spaces and line breaks are evened out;
   the marks are stored with the ruling by `work.py done --who referee --page <page> --ruling "may launch"`). Any
   change to either section needs a new ruling; the server queues the Judge again by itself when the text changed
   and has been still for a minute;
2. the owner of the project has approved the bars and the cost of the run with the button on the experiment page,
   or the page is a repeat (a line `Repeats: <folder of the earlier page>` above its first section) of a page whose
   approved bars and cost are the same. The approval is bound to the text of `## Bars` and to the cost: the machine
   and the expected minutes given to `ready` (--where, --minutes), and what the Setup lines that request machines
   (a key `machine request`, `machine`, `memory`, `gpus`, `graphics cards`, `cores` or `time limit`) ask for, read
   from their first sentence without remarks in parentheses: the machine named first, the partition, nodes, cores,
   graphics cards, memory and time limit (request_of). The first length of an `expected length` line counts only
   when no minutes were given to `ready`. A cost that only gets cheaper keeps the approval: the same machine and
   partition, and every quantity (nodes, cores, graphics cards, memory, time limit, the expected minutes) the same or
   lower, each read as one number on both sides; `status` then says what went down. Any quantity higher or not read
   on either side, another machine or partition, or any change of a bar cancels it. Any other edit of the Setup or of
   the page needs a new ruling, not a new approval. The approval is offered to the owner only once the Judge has ruled "may launch" on
   the current text;
3. no open flag that applies to the script and would save 10 minutes or more on this run is left: each is marked
   fixed, or put off for this page with a reason (`flag <id> notnow "<reason>"`).

A ruling of the Judge carries two lists: blocking points (`work.py done ... --blocking "<point>"`, once per point),
and notes to fix that do not block (`--to-fix "<point>"`). He rules "not yet" only with at least one blocking point.
The notes are kept with the experiment, shown on its page, and given to the Tracker after the run, who checks that
each was fixed. On a "not yet" on the current text, the rule "the Judge ruled not yet" (settle(), from the server)
queues a Hand that answers the blocking points without the owner: it fixes them truthfully, changes no bar, may
lower the nodes, cores, graphics cards, memory or time limit when the Judge asks for it (saying on the page what it
changed and why), and declares the page ready again (`ready <folder> --again`). At most three such rounds per
experiment and day; after the third, or when the Hand finds that a point can only be met by changing a bar, raising
the cost or changing the machine or partition (`stuck <folder> "<one or two sentences>"`), the experiment is "stuck"
and one item asks the owner. A round that ends with a bar changed or the cost changed in any way but down makes the
experiment "stuck" by itself. While a Hand
that the Archmage sent with `send.py hand --page <folder>` (or that names the folder) runs, no round is started.

`status` prints first the one line of state that the page and the front page show (state_line()): being prepared,
waiting for the Judge, the Hand is answering the Judge (round n of 3), waiting for your approval, starting, running
until HH:MM, ended, being scored, scored, or stuck: <sentence>. The owner gets an item only for: ready for your
approval, stuck, and an approval cancelled because a bar or the cost changed (with what changed).

`withdraw <page folder> "<reason>"` takes a page that was declared ready (and is not running and not scored) out of the
queue: it records the time and the reason, moves the pending `ready` record and the stored approval into the record
of the withdrawal (so that nothing can start it), stops the Judge and the Hand that answers him where they still wait
in the queue (a run already under way is left to end), closes the Lab's own items for the page (Approval, Approval
cancelled, Stuck, Request, Attempt, Flag) with the note "withdrawn: <reason>", and makes the state line "withdrawn:
<reason>". A later `ready` brings the page back: rulings of the Judge and approvals given before the withdrawal no
longer count, so it waits for a new ruling and a new approval. `launch` and `relaunch` refuse a withdrawn page
(`launch --force` still records the owner's override); a Hand started by the rule "the Judge ruled not yet" cannot
declare it ready again.

`launch` records a launch under the same three conditions for a run that is started by hand right after it, and
refuses with exit code 2 when one is missing. `--force "<reason>"` records the launch anyway; the page then shows
"launched without approval" with the reason. When `ready` stored a start command and no command is given after `--`,
a forced launch has the server start that stored command, exactly as at its own launch (environment, run.log, the
end recorded at exit under --until-exit). Only the owner's click on the page approves; the override is the only
other route. When a run ends (`end`, or the exit of the stored command under --until-exit), the rule "a run has
ended" queues a Hand that scores the page (pages/guide/briefs/scoring.md). `relaunch` records a new run of the same page under the same approval
and ruling when its Bars and Setup are unchanged; a run that is still recorded as running is recorded as stopped.
A repair that may need several attempts is declared with `--attempts` (or `attempts <page folder>` before its run
ends): the end of an attempt then queues no scoring but an item for the Archmage, and the page is scored once, after
`complete` names the last attempt, against the bars approved before the first. `score` refuses while further attempts
are declared, and while a run the Lab started is still running. Every attempt stays in the record.

A launch queues the Clockwright at once and the Vaultwarden a few minutes later; `score` queues the Judge and the
Tracker. No reviewer and no rule stops a job.

Every launch, by the Lab or by hand, and every relaunch, records what produced the run (`provenance`): the exact
command (for a launch by hand, the one given after `--`), the working folder, the machine, the time, the commit of the
project's repository, the uncommitted files with a hash of the full diff (the diff itself is kept in
<Lab folder>/state/experiments/<page folder>/launch-<time>.diff, cut at 2 MB), the versions of Python and of the
packages the script imports as read on this computer, and the Setup section as approved. The page shows it in one
line under its header, and the page /launch/<page folder> shows the whole record.

A stored command is run only by the server, exactly as it was given to `ready` or `relaunch` in this project: one word
is run through `bash -c`, several words are run as they are, without a shell. Its output goes to
<Lab folder>/state/experiments/<page folder>/run.log.

The state is kept in <Lab folder>/state/experiments.json. Two steps are not stored but read: "bars written" from the
page having text under `## Bars`, and "audited" from a ruling of the Tracker that is newer than `score`.

The same file is the library the app (app/server.py), work.py and write.py use.
"""
import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time

import cards
import cast
import rules
from dates import eu_date, eu_when
from project import LABREL, PAGES, ROOT, STATE

FILE = os.path.join(STATE, "experiments.json")
WORK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "work.py")
BEFORE = ("may launch", "not yet")            # what the Judge rules before a launch
RULINGS = ("fine", "flag", "return") + BEFORE   # how a review ends
# The reviews an experiment is expected to get: (reviewer, moment, the words for the moment).
EXPECTED = (("referee", "before", "before launch"), ("speed", "running", "while it runs"), ("resources", "running", "while it runs"),
            ("audit", "after", "after scoring"), ("referee", "after", "after scoring"))
# What the Setup section must name at least: (as it is called, a key holding one of these words counts).
SETUP_KEYS = (("script", ("script",)), ("machine request", ("machine",)), ("number of plans or cases", ("plans", "cases")), ("seeds", ("seed",)),
              ("training length", ("training",)), ("precision", ("precision",)))


# The Setup lines that are part of the cost of a run, which the owner approves with the bars: a key named so, alone or
# followed by a date ("expected length on 15.12.2026"). "machine check" or "machine moved" are not.
COST_KEY = re.compile(r"(machine request|machines? requested|machine|memory|gpus?|graphics cards?|cards|cores|expected length|expected run time|expected time|run time|time limit)"
                      r"(\s+(on|of|from)\b.*)?")
FIX_ROUNDS = 3                 # rounds of a Hand answering the Judge, per experiment and day
FIX_LIMIT_S = 45 * 60          # the time limit of one round
JUDGE_QUIET_S = 60             # the page must have been still this long before the server asks the Judge again by itself
FIX_FRESH_S = 12 * 3600        # a "not yet" older than this starts no round by itself (a preparation left alone; the Archmage decides)


def page_of(text):
    """A page as a path under pages/, from what a caller wrote: the folder name of an experiment, a path under
    pages/, a path from the top of the project, or the address in the browser. None if it is not a path of a page."""
    p = str(text or "").strip().replace(os.sep, "/").lstrip("/")
    for lead in (LABREL + "/pages/", "pages/"):
        if p.startswith(lead):
            p = p[len(lead):]
    p = p.rstrip("/")
    if not p or ".." in p.split("/"):
        return None
    if "/" not in p and not p.endswith(".md"):
        p = "experiments/" + p
    return p if p.endswith(".md") else p + "/index.md"


def name_of(page):
    """The folder name of an experiment page, or None for any other page."""
    m = re.fullmatch(r"experiments/([^/]+)/index\.md", page or "")
    return m.group(1) if m else None


def page_text(page):
    try:
        return open(os.path.join(PAGES, page), encoding="utf-8").read()
    except OSError:
        return None


def section(text, head):
    """The text under the heading `## <head> ...` of a page, up to the next heading of that level; "" if there is none."""
    m = re.search(rf"^## +{head}\b[^\n]*\n(.*?)(?=^## |\Z)", text or "", re.S | re.M)
    return m.group(1).strip() if m else ""


def mark(text):
    """A mark of a section's text (spaces and line breaks do not count); None when there is no text."""
    flat = " ".join((text or "").split())
    return hashlib.sha256(flat.encode("utf-8")).hexdigest()[:16] if flat else None


def marks_of(page):
    """The marks of the two sections a launch is approved on, as they are now: {bars_hash, setup_hash}."""
    text = page_text(page)
    return dict(bars_hash=mark(section(text, "Bars")), setup_hash=mark(section(text, "Setup")))


def same(a, b):
    """Were two things (a ruling, an approval, the page) given on the same Bars and Setup?"""
    return bool(a and b and a.get("bars_hash") and a.get("bars_hash") == b.get("bars_hash") and a.get("setup_hash") == b.get("setup_hash"))


def repeats_of(text):
    """The folder name of the page this page says it repeats (`Repeats: <name>` above the first section), or None."""
    m = re.search(r"^\W*Repeats\W*?:\W*([A-Za-z0-9][A-Za-z0-9_-]*)", (text or "").split("\n## ", 1)[0], re.M)
    return m.group(1) if m else None


def clean(s):
    return " ".join(re.sub(r"\*\*|`", "", s).split())


def items(text):
    """The bars of a Bars section, one string each: a list item with the lines that continue it, or a paragraph."""
    out, cur = [], None
    for ln in (text or "").splitlines():
        if re.match(r"([-*+]|\d+[.)])\s+", ln):
            cur = [re.sub(r"^([-*+]|\d+[.)])\s+", "", ln)]; out.append(cur)
        elif not ln.strip():
            cur = None
        elif cur is not None:
            cur.append(ln)
        else:
            cur = [ln]; out.append(cur)
    return [clean(" ".join(c)) for c in out]


def setup_of(text):
    """The Setup section as {key: value}, from its lines `key: value`; keys in small letters."""
    d = {}
    for ln in (text or "").splitlines():
        m = re.match(r"\s*(?:[-*+]\s+)?([^:|]+?)\s*:\s*(\S.*)", clean(ln))
        if m:
            d[m.group(1).lower()] = m.group(2).strip()
    return d


NUMBER_WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
NUM = r"(\d+(?:[.,]\d+)?|" + "|".join(NUMBER_WORDS) + r"|both)"


def _num(w):
    w = w.lower()
    return 2.0 if w == "both" else float(NUMBER_WORDS[w]) if w in NUMBER_WORDS else float(w.replace(",", "."))


def machine_names():
    """The names (and labels) of the machines in lab.json, in small letters, and the words for this computer."""
    try:
        import project
        ms = project.config()["machines"]
    except Exception:  # noqa: BLE001
        ms = []
    return sorted({str(x).lower() for m in ms for x in (m.get("name"), m.get("label")) if x} | {"laptop", "local"})


def request_of(text):
    """What a machine request asks for, read from its words: {machines, partition, nodes, cores, cards, memory_gb,
    hours}, each a sorted list of what is named. Remarks in parentheses and every sentence after the first are left
    out, so that an explanation added to the line does not count as a change of the request."""
    t = " ".join(str(text or "").split())
    while re.search(r"\([^()]*\)", t):
        t = re.sub(r"\s*\([^()]*\)", "", t)
    t = re.split(r"(?<=[^.\d])\.\s+(?=[A-Z`])", t, maxsplit=1)[0].lower()
    out = {}

    def put(k, v):
        out.setdefault(k, set()).add(v)
    head = re.split(r"[,;:]", t, maxsplit=1)[0].strip()
    if re.fullmatch(r"[a-z][\w.@-]*", head) and head not in ("up", "one", "two", "both", "no", "cpu", "gpu", "the", "a", "any", "same", "as"):
        put("machines", head)   # the request names its machine first: "dasenka, both graphics cards, ..."
    for m in machine_names():
        if re.search(rf"(?<![\w-]){re.escape(m)}(?![\w-])", t):
            put("machines", m)
    for m in re.finditer(r"partitions?\s+`?([a-z0-9_-]+)", t):
        put("partition", m.group(1))
    for k, rx in (("nodes", r"nodes?\b"), ("cores", r"(?:cpu )?cores?\b"), ("cards", r"(?:(?:rtx|a|v|h)\s?\d+\s)?(?:gpus?|graphics cards?)\b"), ("memory_gb", r"(?:gb|gib)\b"), ("hours", r"(?:hours?|h)\b")):
        for m in re.finditer(r"(?<![\w.,])" + NUM + r"\s*" + rx, t):
            put(k, _num(m.group(1)))
    if re.search(r"\bno (?:graphics card|gpu)s?\b|\bcpu only\b|\bwithout (?:a )?(?:graphics card|gpu)", t):
        put("cards", 0.0)
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*min(?:utes)?\b", t) if "time limit" in t or "at most" in t else ():
        put("limit_min", float(m.group(1)))
    if not out and t.strip():
        out["words"] = {t.strip()[:200]}
    return {k: sorted(v, key=str) for k, v in out.items()}


def first_minutes(text):
    """The first length in minutes (or hours) a line names: "about 70 minutes in all" gives 70."""
    t = " ".join(str(text or "").split()).lower()
    m = re.search(NUM + r"\s*(minutes?|min\b|hours?|h\b)", t)
    return None if not m else _num(m.group(1)) * (60 if m.group(2).startswith("h") else 1)


def cost_of(setup_text, rd=None):
    """The cost of a run as the owner approves it: the machine and the expected minutes given to `ready` (where,
    minutes); what the Setup's machine lines ask for (request: machines, partition, nodes, cores, cards, memory,
    hours, read by request_of); and the first length the Setup's expected-length line names (expected, compared
    only when no minutes were given to `ready`)."""
    rd = rd or {}
    sv = {k: v for k, v in setup_of(setup_text).items() if COST_KEY.fullmatch(k)}
    req = {}
    for k, v in sv.items():
        if not k.startswith(("expected", "run time")):
            for kk, vv in request_of(v if not k.startswith(("memory", "gpu", "graphics", "cards", "cores", "time limit")) else f"{v} {k}").items():
                req[kk] = sorted(set(req.get(kk, [])) | set(vv), key=str)
    exp = next((first_minutes(v) for k, v in sv.items() if k.startswith(("expected", "run time"))), None)
    return dict(where=(rd.get("where") or None) and str(rd["where"]).lower(), minutes=rd.get("minutes"), request=req, expected=exp)


def cost_mark(c):
    return hashlib.sha256(json.dumps(c or {}, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def cost_words(c):
    """The cost in a few words: "rci, 75 min expected; asks for rci, partition cpufast, 1 node, 32 cores, 64 GB, 2 hours, no graphics card"."""
    c, r = c or {}, (c or {}).get("request") or {}
    f = lambda v: ", ".join(f"{x:g}" if isinstance(x, float) else str(x) for x in v)  # noqa: E731
    bits = []
    for k, w in (("machines", ""), ("partition", "partition "), ("nodes", " node(s)"), ("cores", " cores"), ("cards", " graphics card(s)"), ("memory_gb", " GB"), ("hours", " hours at most"), ("limit_min", " minutes at most"), ("words", "")):
        if r.get(k):
            bits.append("no graphics card" if k == "cards" and r[k] == [0.0] else (w + f(r[k]) if w.endswith(" ") or not w else f(r[k]) + w))
    lead = f"machine {c.get('where') or '(not given)'}, " + (f"{c['minutes']:g} min expected" if c.get("minutes") is not None else
                                                             f"{c['expected']:g} min expected (from the Setup)" if c.get("expected") is not None else "length not given")
    return lead + ("; the Setup asks for " + ", ".join(bits) if bits else "; the Setup names no machine request")


COST_WORDS = dict(machines="machine named", partition="partition", nodes="nodes", cores="cores", cards="graphics cards", memory_gb="memory (GB)", hours="time limit (hours)",
                  limit_min="time limit (minutes)", words="machine request")


# The quantities of a cost that may go down without the owner (a request that only gets cheaper keeps the approval),
# with the words and unit the status uses to say what went down.
LOWER_OK = dict(nodes=("nodes", ""), cores=("cores", ""), cards=("graphics cards", ""), memory_gb=("memory", " GB"), hours=("time limit", " h"),
                limit_min=("time limit", " min"), minutes=("expected minutes", ""), expected=("expected length in the Setup", " min"))


def cost_compare(old, new, legacy=False):
    """Two costs compared: (every change, old value then new, one string each; what went down, one short string each;
    what changed in any other way, from the first list). A change "went down" only when the quantity is one of
    LOWER_OK, is read as one number on both sides, and the new number is lower. Anything else that differs counts as
    other: a higher number, a quantity named on one side only or read as several numbers, another machine or
    partition, or a request read only as words. legacy: the old cost was read back from the Setup text of an approval
    given before the cost was stored, so the machine and minutes given to `ready` are not known for it and are not
    compared."""
    out, down, other, old, new = [], [], [], old or {}, new or {}
    show = lambda v: "(not given)" if v in (None, "", []) else ", ".join(f"{x:g}" if isinstance(x, float) else str(x) for x in v) if isinstance(v, list) else f"{v:g}" if isinstance(v, (int, float)) else str(v)  # noqa: E731

    def one(v):   # the single number of a side, or None
        v = v[0] if isinstance(v, list) and len(v) == 1 else v
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    def put(k, a, b, line):
        out.append(line)
        x, y = one(a), one(b)
        if k in LOWER_OK and x is not None and y is not None and y < x:
            w, u = LOWER_OK[k]
            down.append(f"{w} {x:g} → {y:g}{u}")
        else:
            other.append(line)
    if not legacy:
        for k, w in (("where", "machine"), ("minutes", "expected minutes")):
            if old.get(k) != new.get(k):
                put(k, old.get(k), new.get(k), f"{w}: {show(old.get(k))} → {show(new.get(k))}")
    ro, rn = old.get("request") or {}, new.get("request") or {}
    for k in list(ro) + [k for k in rn if k not in ro]:
        if ro.get(k) != rn.get(k):
            put(k, ro.get(k), rn.get(k), f"{COST_WORDS.get(k, k)} in the machine request: {show(ro.get(k))} → {show(rn.get(k))}")
    if (legacy or old.get("minutes") is None or new.get("minutes") is None) and old.get("expected") != new.get("expected"):
        put("expected", old.get("expected"), new.get("expected"), f"expected length in the Setup (minutes): {show(old.get('expected'))} → {show(new.get('expected'))}")
    return out, down, other


def cost_changes(old, new, legacy=False):
    """What differs between two costs, one string each, old value then new (see cost_compare)."""
    return cost_compare(old, new, legacy)[0]


def only_cheaper(old, new, legacy=False):
    """What went down from cost `old` to cost `new`, when nothing else changed: a list of short strings ([] when the
    two are the same), or None when anything went up or changed in another way."""
    _, down, other = cost_compare(old, new, legacy)
    return None if other else down


def approval_cost(ap):
    """(the cost an approval was given on, whether it is read back from an approval older than this rule)."""
    if isinstance(ap.get("cost"), dict):
        return ap["cost"], False
    return cost_of(ap.get("setup") or ""), True


def approval_holds(ap, bars_hash, cost):
    """Does an approval still hold for a page whose Bars have this mark and whose cost is this? (holds, what changed).
    A cost that only got cheaper keeps it: the same machine and partition, and every quantity (nodes, cores, graphics
    cards, memory, time limit, expected minutes) the same or lower; what went down is then the list of changes. Any
    change of a bar, any quantity higher or not read as one number on both sides, or another machine or partition
    cancels it."""
    if not ap or not ap.get("bars_hash"):
        return False, []
    old, legacy = approval_cost(ap)
    ch = [] if ap["bars_hash"] == bars_hash else ["bars"]
    cc, down, other = cost_compare(old, cost, legacy)
    return not ch and not other, ch + (cc if (ch or other) else down)


def setup_lacks(text):
    """The things a Setup section must name and does not."""
    keys = list(setup_of(text))
    return [name for name, words in SETUP_KEYS if not any(w in k for k in keys for w in words)]


def cut(s, n=150):
    return s if len(s) <= n else s[:n - 1].rstrip() + "…"


def narrow(a, b):
    """Two versions of one bar, cut down to the words that differ and one word on each side."""
    x, y = a.split(), b.split()
    i = 0
    while i < min(len(x), len(y)) and x[i] == y[i]:
        i += 1
    j = 0
    while j < min(len(x), len(y)) - i and x[-1 - j] == y[-1 - j]:
        j += 1
    i, j = max(i - 1, 0), max(j - 1, 0)
    part = lambda w: ("… " if i else "") + " ".join(w[i:len(w) - j]) + (" …" if j else "")  # noqa: E731
    return cut(part(x)), cut(part(y))


def differences(old_bars, old_setup, new_bars, new_setup):
    """What differs between two versions of Bars and Setup, one sentence-like string per difference, old value then new."""
    out = []
    o, n = items(old_bars), items(new_bars)
    o, n = [i for i in o if i not in n], [i for i in n if i not in o]

    def label(i):
        m = re.match(r"([A-Za-z]{0,3}\d+[a-z]?)\b[\s:.]*(.*)", i)
        return (m.group(1), m.group(2)) if m else (None, i)
    left = []
    for i in o:
        lab, rest = label(i)
        j = next((x for x in n if lab and label(x)[0] == lab), None)
        if j is None:
            left.append(i); continue
        n.remove(j); out.append(f"{lab}: " + " → ".join(narrow(rest, label(j)[1])))
    if len(left) == len(n):
        out += ["bar changed: " + " → ".join(narrow(a, b)) for a, b in zip(left, n)]
    else:
        out += [f"bar removed: {cut(a)}" for a in left] + [f"bar added: {cut(b)}" for b in n]
    so, sn = setup_of(old_setup), setup_of(new_setup)
    for k in list(so) + [k for k in sn if k not in so]:
        if so.get(k) != sn.get(k):
            out.append(f"{k}: {cut(so[k], 80)} → {cut(sn[k], 80)}" if k in so and k in sn else f"{k}: {cut(so[k], 80)} → (removed)" if k in so else f"{k}: (not set) → {cut(sn[k], 80)}")
    if not out and (mark(old_bars) != mark(new_bars) or mark(old_setup) != mark(new_setup)):
        out.append("the wording of the Bars or the Setup section changed")
    return out


def load():
    try:
        d = json.load(open(FILE, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(d):
    cast.write_atomic(FILE, json.dumps(d, indent=1, ensure_ascii=False) + "\n")


def change(fn):
    """Apply fn(d) to the state under a lock and write it back: the tools, the scan for flags and the server all write
    this file. fn changes d in place; its return value is passed on."""
    os.makedirs(STATE, exist_ok=True)
    with open(FILE + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        d = load()
        out = fn(d)
        save(d)
    return out


def reviews(page):
    """The runs of reviewers that name this page, oldest first."""
    out = []
    for cid, c in cast.registry().items():
        if c.get("kind") == "reviewer":
            out += [r for r in cast.log_read(cid) if r.get("page") == page]
    return sorted(out, key=lambda r: r.get("started") or 0)


def last_seen(name, d):
    """The approval the owner last gave for this page or, going back along `Repeats:`, for a page it repeats:
    (approval, the folder name of the page it was given on), or (None, None)."""
    been = set()
    while name and name not in been:
        been.add(name)
        ap = (d.get(name) or {}).get("approval")
        if ap:
            return ap, name
        name = repeats_of(page_text(f"experiments/{name}/index.md"))
    return None, None


def day(t):
    return eu_date(t) if t else "–"


def when(t):
    return eu_when(t) if t else "–"


def command_words(argv):
    """A stored start command as one line, as it is shown; "" when there is none."""
    return (argv[0] if len(argv) == 1 else shlex.join(argv)) if argv else ""


def state_dir(name):
    return os.path.join(STATE, "experiments", name)


def run_log(name):
    return os.path.join(state_dir(name), "run.log")


HOW = {"code": "in the code", "reading": "by reading the script", "imports": "listed only", "unknown": "listed only"}


def how_words(f):
    return HOW.get(f.get("how"), f.get("how") or "")


def flags_for(name, rd):
    """The flags found for this page when it was declared ready, as they stand now: each flag of the card with how it
    was found, what it would save on this run, and whether it still holds the launch."""
    out = []
    for e in (rd or {}).get("flags") or []:
        f = cards.flag(e.get("id"))
        if not f:
            continue
        s, po = cards.saving(f, rd.get("minutes")), cards.put_off_for(f, name)
        held = e.get("how") in ("code", "reading")   # "imports" and "unknown" are listed and hold nothing
        out.append(dict(f, how=e.get("how"), why=e.get("why"), saving=s, put_off_here=po, blocks=held and f.get("state") != "fixed" and not po and s >= cards.BLOCKS_MIN))
    return out


def live_rules(page):
    """The entries of the queue of rule runs (and jobs) that wait or run and concern this page:
    (the Judge before a launch, the Hand answering the Judge, the jobs the Archmage sent for it)."""
    name = name_of(page) or ""
    judge, fixer, outside = None, None, []
    for i in rules.load():
        if i.get("status") not in ("waiting", "running"):
            continue
        if i.get("kind") == "job":
            if i.get("page") == page or (name and name in " ".join(str(i.get(k) or "") for k in ("name", "request"))):
                outside.append(i)
        elif i.get("page") == page and i.get("who") == "referee" and i.get("because") == RULE_BEFORE:
            judge = i
        elif i.get("page") == page and i.get("who") == "worker" and i.get("because") == RULE_FIX:
            fixer = i
    return judge, fixer, outside


def today():
    return time.strftime("%Y-%m-%d")


def judge_notes_since(revs, t0):
    """The notes to fix of every ruling of the Judge before a launch since t0, each once, oldest first."""
    out, seen = [], set()
    for r in revs:
        if r.get("who") == "referee" and r.get("ruling") in BEFORE and (r.get("ended") or 0) >= t0:
            for x in r.get("to_fix") or []:
                k = " ".join(str(x).split())
                if k and k not in seen:
                    seen.add(k); out.append(dict(text=k, t=r["ended"], run=r.get("run")))
    return out


def status(name):
    """Everything known about one experiment, for the command line and for the header of its page."""
    page = f"experiments/{name}/index.md"
    text, d = page_text(page), load()
    rec, revs, now = d.get(name) or {}, reviews(page), marks_of(page)
    bars, setup = section(text, "Bars"), section(text, "Setup")
    rd = rec.get("ready")
    cost = cost_of(setup, rd)
    now["cost_hash"] = cost_mark(cost)
    ruled = [r for r in revs if r.get("ended") and r.get("ruling")]
    wd = rec.get("withdrawn") or None
    cut_t = withdrawn_since(rec)   # rulings and approvals given before the last withdrawal no longer count
    judge = next((r for r in reversed(ruled) if r["who"] == "referee" and r["ruling"] in BEFORE and r["ended"] > cut_t), None)
    judge_ok = bool(judge and judge["ruling"] == "may launch" and same(judge, now))
    judge_here = bool(judge and same(judge, now))   # the latest ruling was given on the text as it is now
    ap, ap_page = last_seen(name, d)
    if ap and cut_t and (ap.get("t") or 0) <= cut_t:
        ap, ap_page = None, None
    holds, changed = approval_holds(ap, now["bars_hash"], cost)
    seen = dict(t=ap["t"], of=ap_page, own=ap_page == name, lowered=changed) if holds else None   # lowered: what went down since the approval
    repeats = repeats_of(text)
    launch, scored = rec.get("launch"), rec.get("scored")
    pending = bool(rd and not rd.get("done"))   # declared ready, and no launch since
    cmd = command_words((rd or {}).get("argv"))
    if seen or not bars:
        differs = []
    elif ap:
        old, legacy = approval_cost(ap)
        differs = differences(ap.get("bars", ""), "", bars, "") if "bars" in changed else []
        differs += cost_changes(old, cost, legacy)
    else:
        differs = None   # nothing was ever seen
    audit = next((r for r in reversed(ruled) if r["who"] == "audit" and r["ruling"] not in BEFORE and scored and r["ended"] >= scored), None)
    on_page = bool(section(text, "Scored"))   # a page written before this record existed says so itself
    # A page that was scored before the Lab kept runs (a Scored section with text, and no launch and no `ready` in the
    # record) is finished: it never asks for approval and raises no item, whatever reviews were logged on it since.
    scored_before = on_page and not launch and not rd and not scored and not wd   # a withdrawn page is not one scored before the record
    older = scored_before or (not rec and not revs and (on_page or bool(section(text, "Results"))))
    returned = []
    if launch:
        for who in ("speed", "resources"):
            r = next((r for r in reversed(ruled) if r["who"] == who and r["ended"] >= launch["t"]), None)
            if r and r["ruling"] == "return":
                returned.append(r)
    flags = flags_for(name, rd)
    reading = (rd or {}).get("reading")
    if pending and reading == "pending" and time.time() - (rd.get("t") or 0) > 300:
        reading = "left out: the reading check did not finish"
    needs_approval = bool(now["bars_hash"]) and not seen and not older and (not launch or pending) and not wd
    jq, fx, outside = live_rules(page)
    fixer = rec.get("fixer") or {}
    rounds_today = [r for r in fixer.get("rounds") or [] if r.get("day") == today()]
    stuck = fixer.get("stuck") if pending else None
    t0 = max((launch or {}).get("t", 0), cut_t)   # the notes of the rulings of this preparation: since the last launch
    return dict(name=name, page=page, exists=text is not None, bars=bool(now["bars_hash"]), setup=bool(now["setup_hash"]), marks=now, bars_text=bars, setup_text=setup,
                setup_lacks=setup_lacks(setup) if setup else [], judge=judge, judge_ok=judge_ok, judge_here=judge_here, stale=bool(judge and judge["ruling"] == "may launch" and not judge_ok),
                repeats=repeats, seen=seen, last_seen=dict(t=ap["t"], of=ap_page) if ap else None, differs=differs, cost=cost,
                launch=launch, ended=rec.get("ended"), scored=scored, scored_on_page=(not rec or scored_before) and on_page, audit=audit, reviews=revs, older=older, scored_before=scored_before,
                needs_approval=needs_approval, offer=bool(needs_approval and pending and judge_ok and not stuck),
                ready=rd, pending=pending, command=cmd, cmd_changed=False, flags=flags, reading=reading, request=(rd or {}).get("request") or [],
                family=rec.get("family") or (rd or {}).get("family"), estimate=rec.get("estimate"), returned=returned, stopped=rec.get("stopped"),
                bars_changed=bool(launch and launch.get("bars_hash") and now["bars_hash"] != launch["bars_hash"]), approved=ap, approved_on=ap_page,
                attempts=rec.get("attempts"), attempt=len([h for h in rec.get("history") or [] if isinstance(h, dict) and h.get("launch")]) + 1 if launch else 0,
                earlier=[h for h in rec.get("history") or [] if isinstance(h, dict) and h.get("launch")],
                judge_queued=jq, fixer_live=fx, outside=outside, rounds_today=len(rounds_today), stuck=stuck,
                judge_notes=(launch or {}).get("judge_notes") if launch and not pending else judge_notes_since(revs, t0),
                blocking=(judge or {}).get("blocking") or [] if judge_here and (judge or {}).get("ruling") == "not yet" else [],
                withdrawn=wd)


def withdrawn_since(rec):
    """The time of the last withdrawal of a page (0 if it was never withdrawn): what was ruled or approved before it
    no longer counts."""
    ws = [w for w in [(rec or {}).get("withdrawn")] + list((rec or {}).get("withdrawals") or []) if isinstance(w, dict)]
    return max([w.get("t") or 0 for w in ws] or [0])


def unwithdraw(rec, now, how):
    """In a record being changed: the page is brought back (by `ready`, or by a forced launch); the withdrawal is kept
    in the list of earlier ones."""
    w = rec.pop("withdrawn", None)
    if w:
        rec.setdefault("withdrawals", []).append(dict(w, until=now, how=how))


def state_line(st):
    """The one line of state of an experiment, as the page, the front page and `status` show it."""
    if st.get("withdrawn") and not st["scored"]:
        return "withdrawn: " + (st["withdrawn"].get("reason") or "no reason given")
    if st["older"] or st["scored"] or st["scored_on_page"]:
        return "scored"
    ln = st["launch"]
    if ln and not st["pending"]:
        if not st["ended"]:
            e = st["estimate"]
            end = e["ends"] if e and e.get("ends") and (e.get("t") or 0) >= ln["t"] else ln["t"] + ln["minutes"] * 60 if ln.get("minutes") else None
            if not end:
                return "running"
            return "running until " + (time.strftime("%H:%M", time.localtime(end)) if time.strftime("%Y-%m-%d", time.localtime(end)) == today() else day(end) + " " + time.strftime("%H:%M", time.localtime(end)))
        return "ended, being scored"
    if not st["pending"]:
        return "being prepared"
    if st["stuck"]:
        return "stuck: " + st["stuck"]["text"]
    j = st["judge"]
    if st["fixer_live"]:
        return f"the Hand is answering the Judge (round {st['fixer_live'].get('round') or st['rounds_today'] or 1} of {FIX_ROUNDS})"
    if j and st["judge_here"] and j["ruling"] == "not yet":
        if st["outside"] or time.time() - (j.get("ended") or 0) > FIX_FRESH_S:
            return "being prepared"   # a Hand of the Archmage works on it, or the preparation was left alone
        if st["rounds_today"] < FIX_ROUNDS:
            return f"the Hand is answering the Judge (round {st['rounds_today'] + 1} of {FIX_ROUNDS})"
        return "stuck: the Judge still rules \"not yet\" after three rounds today"
    if not st["judge_ok"]:
        return "waiting for the Judge"
    if st["needs_approval"]:
        return "waiting for your approval"
    if missing(st)[0]:
        return "being prepared"
    return "starting"


def differs_words(st):
    """One sentence saying what differs from what the owner last approved (the bars and the cost)."""
    if st["differs"] is None:
        return "new experiment: the bars have not been seen"
    ls = st["last_seen"]
    lead = (f"repeats {ls['of']} with changes" if ls["of"] != st["name"] else f"the bars or the cost changed since you approved them on {day(ls['t'])}")
    return f"{lead}: " + "; ".join(st["differs"])


def to_fix(st):
    """The flags the owner asked to be fixed before the next run, that bear on this page's next launch: those of its
    family's card and those found in its script. None once the page has been launched (and is not waiting again)."""
    if st.get("launch") and not st.get("pending"):
        return []
    fam = st.get("family")
    out = {f["id"]: f for f in (cards.load(fam)["flags"] if fam else []) if f.get("state") == "to fix"}
    out.update({f["id"]: f for f in st.get("flags") or [] if f.get("state") == "to fix"})
    return list(out.values())


# ------------------------------------------------------------------ how often a flag cost a run, and when it is raised
RAISE_RUNS = 2   # with no estimate of the fix's cost: the run that names it for the second time raises it


def _flag_rx(fid):
    return re.compile(r"(?<![\w-])" + re.escape(fid) + r"(?![\w-])")


def flag_histories():
    """For every flag of every card: the experiment runs that cost it, as far as the records say so with certainty.
    A run counts when the experiment was launched after the flag was recorded and its time or resources review names
    the flag (by its id in the reason, the result, the note for the owner or the report it links to). A run whose
    review names it although the flag was put off for that page is not counted and makes the count uncertain.
    Returns {id: dict(runs=[(page, launch time)], unsure=[page], per, lost, fix, since, ...)}."""
    import ownernote
    X = load()
    revs = {}
    for who in ("speed", "resources"):
        for r in cast.log_read(who):
            n = name_of(r.get("page") or "")
            if n and r.get("ended"):
                txt = " ".join(str(r.get(k) or "") for k in ("reason", "result"))
                link = str(r.get("link") or "")
                if link.startswith("/") and link.endswith(".md"):
                    txt += "\n" + (page_text(link.lstrip("/")) or "")
                on = ownernote.of(r, STATE) or {}
                fl = on.get("flag")
                revs.setdefault(n, []).append((txt, set([fl] if isinstance(fl, str) else fl or [])))
    out = {}
    for f in cards.all_flags():
        rx, since = _flag_rx(f["id"]), f.get("t") or 0
        runs, unsure = [], []
        for n, rv in revs.items():
            rec = X.get(n) or {}
            launches = [r["launch"]["t"] for r in (rec.get("history") or []) + [rec] if isinstance(r, dict) and r.get("launch")]
            after = [t for t in launches if t > since]
            if not after or not any(f["id"] in fl or rx.search(txt) for txt, fl in rv):
                continue
            if cards.put_off_for(f, n):
                unsure.append(n)
            else:
                runs.append((n, min(after)))
        runs.sort(key=lambda x: x[1])
        per = float(f.get("saving_min") or 0)
        fix = cast_num(f.get("fix_min"))
        dec = cards.last_decision(f, "put off")
        after_dec = [x for x in runs if not dec or x[1] > dec["t"]]
        lost_after = per * len(after_dec)
        due = (f.get("state") == "open" and not unsure and bool(after_dec)
               and (lost_after >= fix if fix else len(after_dec) >= RAISE_RUNS))
        out[f["id"]] = dict(id=f["id"], family=f["family"], state=f.get("state"), since=since, runs=runs, unsure=sorted(unsure), per=per,
                            lost=None if unsure else per * len(runs), fix=fix, due=due, runs_since_decision=len(after_dec), lost_since_decision=lost_after,
                            fixed_t=f.get("t_fixed"), decision=cards.last_decision(f))
    return out


def cast_num(v):
    try:
        return float(v) if v not in (None, "") and float(v) > 0 else None
    except (TypeError, ValueError):
        return None


def missing(st):
    """What a launch still needs: (sentences, whether the owner's approval is among them). Empty when it may start."""
    out, j = [], st["judge"]
    if not st["bars"]:
        out.append("the page has no text under the heading \"## Bars\"")
    if not st["setup"]:
        out.append("the page has no text under the heading \"## Setup\"")
    elif st["setup_lacks"]:
        out.append("the Setup section does not name: " + ", ".join(st["setup_lacks"]) + " (one line `key: value` each)")
    if not j:
        out.append("the Judge has not ruled on this page")
    elif j["ruling"] != "may launch":
        out.append(f"the latest ruling of the Judge is \"{j['ruling']}\"" + ("" if same(j, st["marks"]) else ", given on an earlier text of the Bars or the Setup; he rules again on the new text")
                   + (f" ({j['reason']})" if j.get("reason") else ""))
    elif not st["judge_ok"]:
        out.append("the Bars or the Setup section changed after the Judge ruled \"may launch\", so a new ruling is needed")
    need = st["bars"] and not st["seen"]
    if need:
        out.append("the owner has not approved the bars and the cost as they are now (" + differs_words(st) + ")"
                   + ("" if st["judge_ok"] else "; the approval is asked for once the Judge has ruled \"may launch\""))
    for f in to_fix(st):
        out.append(f"the owner asked for flag {f['id']} ({cut(f.get('plain') or f.get('what') or '', 120)}) to be fixed before the next run of these scripts; "
                   f"fix it and mark it fixed:  python3 {LABREL}/tools/experiment.py flag {f['id']} fixed \"<what was changed>\"")
    if st.get("pending"):
        for f in st["flags"]:
            if f["blocks"]:
                out.append(f"the open flag {f['id']} applies to this run and would save about {f['saving']:.0f} min ({cut(f.get('what') or '', 200)}); "
                           f"fix it and mark it fixed, or put it off:  python3 {LABREL}/tools/experiment.py flag {f['id']} notnow \"<reason>\" --page {st['name']}")
        if st["reading"] == "pending":
            out.append("the reading check for open flags is still running (it takes under a minute)")
    return out, bool(need)


# ------------------------------------------------------------------ items that wait for someone, in the list of work
def item_name(name, what="Approval"):
    return f"{what}: {name}"


def item_open(title):
    try:
        items_ = json.load(open(os.path.join(STATE, "work.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return any(w.get("name") == title and w.get("ended") is None for w in items_)


def item_wait(title, who, page, because, note):
    """Put (or refresh) an item that waits for someone; it shows in the bar until it is closed."""
    subprocess.run([sys.executable, WORK, "wait", title, "--who", who, "--page", page, "--no-log", "--sent-by", "rule", "--because", because, "--link", "/" + page, "--note", cut(note, 900)],
                   capture_output=True)


def item_close(title, note):
    if item_open(title):
        subprocess.run([sys.executable, WORK, "done", title, "--no-log", "--note", note], capture_output=True)


def item_raise(st):
    """Put (or refresh) the item that asks the owner to approve the bars and the cost of this page: only once the
    Judge has ruled "may launch" on the page as it is now. Never for a page scored before the Lab kept runs."""
    if st.get("older") or not st.get("offer"):
        return
    w = differs_words(st)
    item_wait(item_name(st["name"]), "referee", st["page"], "before an experiment starts",
              st["name"] + " is ready for your approval: the Judge ruled \"may launch\". " + w[:1].upper() + w[1:] + ".")


def item_clear(name, note):
    item_close(item_name(name), note)


def items_done(name, note):
    """Close everything that waited for a launch of this page."""
    item_clear(name, note)
    for what in ("Request", "Attempt", "Approval cancelled", "Stuck"):
        item_close(item_name(name, what), note)
    for f in cards.all_flags():
        item_close(item_name(name, f"Flag {f['id']}"), note)


def item_needed(kind, name):
    """Does an item of this kind ("Approval", "Approval cancelled", "Stuck") still wait for the owner on this page?"""
    st = status(name)
    if st["launch"] and not st["pending"] or st["withdrawn"]:
        return False
    if kind == "Approval":
        return st["offer"]
    if kind == "Approval cancelled":
        return bool(st["needs_approval"] and st["last_seen"] and st["last_seen"]["of"] == name)
    if kind == "Stuck":
        return bool(st["stuck"])
    return True


def approve(name, marks=None):
    """Record that the owner has approved the bars and the cost of this page as they are now and lets it start.
    `marks` are those that were shown (bars_hash, cost_hash); an error in words is returned when the bars or the cost
    changed since, or when the Judge has not ruled "may launch" on the page as it is now. The Setup text and the start
    command shown with them are kept with the approval, for the record."""
    st = status(name)
    if not st["exists"] or not st["bars"]:
        return "This page has no bars to approve."
    if not st["judge_ok"]:
        return "The Judge has not ruled \"may launch\" on this page as it is now; the approval is asked for after his ruling. Load the page again."
    if marks is not None and (marks.get("bars_hash") != st["marks"]["bars_hash"] or (marks.get("cost_hash") and marks["cost_hash"] != st["marks"]["cost_hash"])):
        return "The bars or the cost changed after the page was shown to you. Load it again and look at them as they are now."

    def put(d):
        d.setdefault(name, {})["approval"] = dict(st["marks"], t=time.time(), bars=st["bars_text"], setup=st["setup_text"], cost=st["cost"],
                                                  cmd=st["command"] if st["pending"] and st["command"] else None, judge_run=(st["judge"] or {}).get("run"))
    change(put)
    item_clear(name, "approved by the owner")
    item_close(item_name(name, "Approval cancelled"), "approved again by the owner")
    return None


# ------------------------------------------------------------------ settling with the Judge without the owner
def fix_ask(name, st, n):
    """What the Hand that answers a "not yet" of the Judge is asked (the rule "the Judge ruled not yet")."""
    page, tool, j = f"{LABREL}/pages/experiments/{name}/index.md", f"python3 {LABREL}/tools/experiment.py", st["judge"]
    pts = "".join(f"\n  - {x}" for x in j.get("blocking") or [j.get("reason") or "(no point given)"])
    notes = "".join(f"\n  - {x['text']}" for x in st["judge_notes"])
    return (f"The Lab started you by a rule ({RULE_FIX}); nobody reads your last message. This is round {n} of {FIX_ROUNDS} today for the experiment page {page}. "
            f"The Judge ruled \"not yet\" on its Bars and Setup at {when(j.get('ended'))}. His blocking points:{pts}\n"
            + (f"His notes to fix (they do not block; fix them too where it is quick and true):{notes}\n" if notes else "")
            + "\nWhat you do, and nothing else:\n"
            "1. Fix each blocking point truthfully against the records (the files, logs, job records and git). Write nothing the records do not show; where the records "
            "cannot settle a point, say so on the page in plain words instead of guessing.\n"
            "2. Change no bar, no threshold and no expectation. Of the cost (the Setup lines `machine request`, `memory`, `time limit`, `expected length` and the like), "
            "you may only lower what the Judge asks you to lower: the nodes, cores, graphics cards, memory or time limit asked for. A request that only gets cheaper keeps "
            "the owner's approval. When you lower one, write on the page, under the Setup, a line saying what you changed and why (old value, new value, the Judge's point). "
            "Raise nothing, change no machine and no partition, and keep the expected minutes; lower a quantity only as one plain number replaced by a lower one on the same "
            "line, in the same unit. If a blocking point can only be met by raising a quantity, by another machine or partition, or by changing a bar, change nothing, "
            f"run  {tool} stuck {name} \"<one or two plain sentences for the owner: what is stuck and why>\"  and finish.\n"
            "3. Never approve anything and start no job; the owner approves, and the Lab starts the run.\n"
            f"4. When the points are answered, declare the page ready again with the same command, machine and minutes:  {tool} ready {name} --again\n"
            f"5. Wait for the new ruling: look at `{tool} status {name}` once a minute, for at most 12 minutes. If it is \"not yet\" again, do not start another round "
            "yourself; the Lab does that. Finish.\n"
            f"Announce yourself with `python3 {LABREL}/tools/work.py start \"Answering the Judge: {name}\" --who worker --task code --page experiments/{name} --note \"round {n}\"` "
            "and close the same entry with `work.py done` (or `fail`), naming in the note each point and what you changed for it.")


def stuck_set(name, text, by="the Hand"):
    """Record that this page is stuck before its launch, and raise one item for the owner."""
    text = " ".join(str(text).split())

    def put(d):
        r = d.setdefault(name, {})
        f = r.setdefault("fixer", {})
        if f.get("stuck"):
            return False
        f["stuck"] = dict(t=time.time(), text=text, by=by)
        return True
    if change(put):
        item_wait(item_name(name, "Stuck"), "referee", f"experiments/{name}/index.md", RULE_FIX, f"{name} is stuck: {text}")
        return True
    return False


def stuck_clear(name, note):
    def put(d):
        f = (d.get(name) or {}).get("fixer") or {}
        if f.get("stuck"):
            f.setdefault("was_stuck", []).append(dict(f.pop("stuck"), cleared=time.time(), note=note))
            return True
        return False
    if change(put):
        item_close(item_name(name, "Stuck"), note)


def page_still(page, secs):
    try:
        return time.time() - os.path.getmtime(os.path.join(PAGES, page)) >= secs
    except OSError:
        return False


def settle(name):
    """Look at one page that waits for its launch and do what the rules say, once per change: ask the Judge again when
    the Bars or Setup changed, start the Hand that answers a "not yet" (at most FIX_ROUNDS rounds a day), say "stuck"
    to the owner, offer the approval after "may launch", and say when an approval was cancelled by a change of the
    bars or the cost. Called by the server every few seconds; returns what it did, in words (for tests)."""
    st = status(name)
    did = []
    if not st["exists"] or not st["pending"] or st["older"]:
        return did
    page, now = st["page"], time.time()
    key = f"{st['marks']['bars_hash']}|{st['marks']['setup_hash']}"
    rec = load().get(name) or {}
    # notes of the Judge, kept with the experiment
    if [x["text"] for x in st["judge_notes"]] != [x.get("text") for x in rec.get("judge_notes") or []]:
        def keep(d):
            d.setdefault(name, {})["judge_notes"] = st["judge_notes"]
        change(keep)
    # an approval of this page that no longer holds: say so once, with what changed
    ap = rec.get("approval")
    if ap and st["needs_approval"] and st["last_seen"] and st["last_seen"]["of"] == name and st["differs"]:
        ck = f"{st['marks']['bars_hash']}|{st['marks']['cost_hash']}"

        def mark_cancel(d):
            a = (d.get(name) or {}).get("approval") or {}
            if a.get("cancelled_for") == ck:
                return False
            a["cancelled_for"], a["cancelled_t"] = ck, now
            return True
        if change(mark_cancel):
            item_close(item_name(name), "the bars or the cost changed")
            what = "a bar" if "bars" in approval_holds(ap, st["marks"]["bars_hash"], st["cost"])[1] else "the cost"
            item_wait(item_name(name, "Approval cancelled"), "referee", page, "before an experiment starts",
                      f"Your approval of {name} was cancelled, because {what} changed: " + "; ".join(st["differs"]) + ". It is asked for again once the Judge has ruled on the new text.")
            did.append("approval cancelled")
    j = st["judge"]
    # the Judge has not ruled on the text as it is now: ask him, once per text, when the page has been still a while
    if not st["judge_here"] and not st["judge_queued"] and not st["fixer_live"] and not st["outside"] and page_still(page, JUDGE_QUIET_S) and rec.get("judge_asked") != key:
        def asked(d):
            r = d.setdefault(name, {})
            if r.get("judge_asked") == key:
                return False
            r["judge_asked"] = key
            return True
        if change(asked):
            rules.put("referee", RULE_BEFORE, page, ask("before", name))
            did.append("judge queued")
    if j and st["judge_here"] and j["ruling"] == "may launch":
        if st["stuck"]:
            stuck_clear(name, "the Judge ruled \"may launch\"")
            st = status(name)
            did.append("stuck cleared")
        if st["offer"] and rec.get("offered") != f"{st['marks']['bars_hash']}|{st['marks']['cost_hash']}|{j.get('run')}":
            def offered(d):
                d.setdefault(name, {})["offered"] = f"{st['marks']['bars_hash']}|{st['marks']['cost_hash']}|{j.get('run')}"
            change(offered)
            item_raise(st)
            did.append("approval offered")
    elif j and st["judge_here"] and j["ruling"] == "not yet" and not st["stuck"] and not st["fixer_live"] and not st["outside"] and now - (j.get("ended") or 0) <= FIX_FRESH_S:
        jr = j.get("run")
        rounds = (rec.get("fixer") or {}).get("rounds") or []
        if rounds and rounds[-1].get("ruling") == jr:
            return did   # this ruling is answered already, or being answered
        if st["rounds_today"] >= FIX_ROUNDS:
            first = (j.get("blocking") or [j.get("reason") or ""])[0]
            stuck_set(name, f"The Judge still rules \"not yet\" after {FIX_ROUNDS} rounds of fixes today. His remaining point: {cut(first, 220)}", by="the Lab")
            did.append("stuck")
            return did
        n = st["rounds_today"] + 1

        def add_round(d):
            f = d.setdefault(name, {}).setdefault("fixer", {})
            rs = f.setdefault("rounds", [])
            if rs and rs[-1].get("ruling") == jr:
                return False
            rs.append(dict(day=today(), t=now, n=n, ruling=jr, bars_hash=st["marks"]["bars_hash"], cost_hash=st["marks"]["cost_hash"], cost=st["cost"]))
            return True
        if change(add_round):
            it = rules.put("worker", RULE_FIX, page, fix_ask(name, st, n), limit_s=FIX_LIMIT_S)
            if it:
                rules.change(lambda items: [i.update(round=n) for i in items if i.get("id") == it["id"]])
                def keep_id(d):
                    d[name]["fixer"]["rounds"][-1]["run"] = it["id"]
                change(keep_id)
            did.append(f"round {n} queued")
    # a round that ended with the bars changed, or the cost changed in any way but down: the Hand went beyond what it may do
    rounds = (load().get(name) or {}).get("fixer", {}).get("rounds") or []
    if rounds and not st["fixer_live"] and not st["stuck"] and not rounds[-1].get("checked"):
        last = rounds[-1]
        if last.get("run") and not any(i.get("id") == last["run"] and i.get("status") in ("waiting", "running") for i in rules.load()):
            lowered = None
            if last.get("cost_hash") != st["marks"]["cost_hash"] and isinstance(last.get("cost"), dict):
                lowered = only_cheaper(last["cost"], st["cost"])

            def checked(d):
                r = d[name]["fixer"]["rounds"][-1]
                r["checked"] = now
                if lowered:
                    r["lowered"] = lowered
            change(checked)
            if last.get("bars_hash") != st["marks"]["bars_hash"]:
                stuck_set(name, "The Hand that answered the Judge changed the bars, which it may not do; please look at the change.", by="the Lab")
                did.append("stuck: bars changed by the Hand")
            elif last.get("cost_hash") != st["marks"]["cost_hash"] and lowered is None:
                stuck_set(name, "The Hand that answered the Judge changed the cost in a way other than lowering it ("
                          + ("; ".join(cost_compare(last["cost"], st["cost"])[2]) if isinstance(last.get("cost"), dict) else "the cost before the round is not recorded")
                          + "), which it may not do; please look at the change.", by="the Lab")
                did.append("stuck: cost changed by the Hand")
            elif lowered:
                did.append("cost lowered by the Hand: " + ", ".join(lowered))
    return did


# ------------------------------------------------------------------ what the reviewers are asked when a rule starts them
def ask(kind, name):
    page, tool = f"{LABREL}/pages/experiments/{name}/index.md", f"python3 {LABREL}/tools/experiment.py"
    tail = (f" Name the page at the start and at the end with `--page experiments/{name}`. The Lab started you by a rule and nobody reads your last message: "
            "the ruling, its reason and the report are what is kept.")
    if kind == "before":
        return (f"Before launch: rule \"may launch\" or \"not yet\" on the experiment page {page}, on its Bars and Setup sections as they are now. "
                "Sort what you find into blocking points (`--blocking \"<point>\"`, once each) and notes to fix that do not block (`--to-fix \"<point>\"`, once each), "
                "as your brief says; rule \"not yet\" only when there is at least one blocking point." + tail)
    if kind == "speed":
        return (f"An experiment is running: {page}. First, fast, estimate when it ends and record it; then find where the time goes, and write `time.md` in the folder of the page. "
                f"`{tool} status {name}` prints the machine, the start command, the file with the run's output, the expected length and the card of its family." + tail)
    if kind == "resources":
        return (f"An experiment is running (or has just ended): {page}. Compare what the run uses with what it asked for, and write `resources.md` in the folder of the page. "
                f"`{tool} status {name}` prints the machine, the start command, the process, the file with the run's output and the card of its family." + tail)
    if kind == "after":
        return (f"After scoring: the experiment page {page} has been scored. Check it against the bars as they were approved, which `{tool} approved {name}` prints; "
                f"`{tool} status {name}` prints how long the run took against what was expected." + tail)
    notes = ((load().get(name) or {}).get("launch") or {}).get("judge_notes") or []
    return (f"After scoring: audit the experiment page {page}."
            + (" Before the run the Judge left these notes to fix, which did not block the launch:" + "".join(f" ({i}) {x['text']}" for i, x in enumerate(notes, 1))
               + " Check for each whether it was fixed (on the page or in the files it names), and list each in audit.md as fixed or not fixed, with where you looked." if notes else "")
            + tail)


RULE_BEFORE, RULE_RUNNING, RULE_AFTER = "before an experiment starts", "an experiment is running", "after scoring"
RULE_ENDED = "a run has ended"
RULE_FIX = "the Judge ruled not yet"
SCORING_LIMIT_S = 60 * 60   # the scoring Hand's time limit


def scoring_ask(name, code=None, ended=None):
    """What the scoring Hand is asked when a run has ended. The brief itself is a page the owner can edit."""
    page, brief = f"{LABREL}/pages/experiments/{name}/index.md", f"{LABREL}/pages/guide/briefs/scoring.md"
    bad = code not in (0, None)
    return (f"The Lab started you by a rule ({RULE_ENDED}); nobody reads your last message, so what you write on the page and in `work.py done` is what is kept. "
            f"The run of the experiment page {page} ended at {when(ended or time.time())}" + (f", and its start command ended with code {code}" if code is not None else "") + ". "
            f"Read {brief} first and follow it exactly for this one page." + (" The run ended with an error: do what the brief says for that case, which is to report what the log says and not to score." if bad else "")
            + f" Announce yourself with `python3 {LABREL}/tools/work.py start \"Scoring {name}\" --who worker --task experiment --page experiments/{name} --note \"...\"` and close the same entry with "
            f"`work.py done` (or `fail`) with the same name and page. Output of the start command, when the Lab ran it: {os.path.relpath(run_log(name), ROOT)}. "
            f"`python3 {LABREL}/tools/experiment.py status {name}` and `approved {name}` print the state and the bars as approved."
            + (f" The page had {attempt_n(load().get(name) or {})} runs (attempts) under the same bars: score the last one, and keep each earlier one and its outcome visible on the page (`status` lists them)."
               if attempt_n(load().get(name) or {}) > 1 else ""))


def queue_scoring(name, code=None):
    """The rule "a run has ended": queue a Hand that scores the page (or, after an error, reports what the log says).
    Once per run: the record keeps that it was queued."""
    rec = load().get(name) or {}
    if not rec.get("launch") or rec.get("scored") or (rec.get("launch") or {}).get("scoring_queued"):
        return None
    if (rec.get("attempts") or {}).get("open"):   # a repair that may need another attempt: nobody scores until the launcher says the last one ran
        attempt_wait(name, rec, code)
        return None

    def put(d):
        ln = (d.get(name) or {}).get("launch") or {}
        if ln.get("scoring_queued"):
            return False
        ln["scoring_queued"] = time.time()
        return True
    if not change(put):
        return None
    return rules.put("worker", RULE_ENDED, f"experiments/{name}/index.md", scoring_ask(name, code, rec.get("ended")), limit_s=SCORING_LIMIT_S, model="opus")


# ------------------------------------------------------------------ attempts: a repair that may need more than one run under the same bars
# `ready --attempts` (or `attempts <folder>` before the run ends) says that further attempts may follow. While that
# holds, the end of a run queues no scoring: an item asks the Archmage to start the next attempt (`relaunch`, or `ready`
# when the page changed) or to say the last one has run (`complete`), and only then is the page scored, against the
# bars approved before the first attempt. Every attempt stays in the record (`history`), with its launch and its end.
def attempt_n(rec):
    """The number of the current run among the attempts of the page (1 for the first)."""
    return len([h for h in rec.get("history") or [] if isinstance(h, dict) and h.get("launch")]) + 1


def attempt_wait(name, rec, code=None):
    """A run of a page that may need more attempts has ended: say so in an item, and queue nothing."""
    k = attempt_n(rec)
    item_wait(item_name(name, "Attempt"), "main", f"experiments/{name}/index.md", "an attempt of a repair ended",
              f"For the Archmage: attempt {k} of {name} ended" + (f" with code {code}" if code not in (0, None) else "") + ". Further attempts were declared possible, so the page is not "
              f"scored yet. If another attempt follows, start it with `python3 {LABREL}/tools/experiment.py relaunch {name} -- <command>` (or `ready` if the page changed); "
              f"if this was the last, run `python3 {LABREL}/tools/experiment.py complete {name}`, which queues the scoring of the page.")


def attempts_open(name):
    def put(d):
        r = d.setdefault(name, {})
        if r.get("scored"):
            return False
        r["attempts"] = dict(open=True, t=time.time(), closed=None)
        return True
    return change(put)


# ------------------------------------------------------------------ ready: the page is declared ready, with the command that starts the run
def scan_code(name, st):
    """What can be told about the script at once: (script, family, the flags that apply by code, the request note)."""
    setup = setup_of(st["setup_text"])
    script = cards.script_of(next((v for k, v in setup.items() if "script" in k), ""))
    family = (load().get(name) or {}).get("family") or cards.slug(next((v for k, v in setup.items() if k == "family"), "")) or cards.family_of_script(script)
    if not family and st["repeats"]:
        family = (load().get(st["repeats"]) or {}).get("family")
    files = cards.closure(script) if script else {}
    found = []
    for f in cards.open_flags():
        verdict, why = cards.by_code_look(f, files, script)
        if verdict == "runs":
            found.append(dict(id=f["id"], how="code", why=why))
        elif verdict:   # listed, and holds nothing: in a file it imports, not in the code it runs; or the calls could not be followed
            found.append(dict(id=f["id"], how=verdict, why=why))
    req = cards.request_of(next((v for k, v in setup.items() if "machine" in k), ""))
    needs = cards.load(family)["needs"] if family in cards.families() else {}
    note = cards.more_than_needed(req, needs) if needs else []
    return script, family, found, note


def scan_reading(name):
    """The second look for flags, by a fast model that reads the script. Writes what it found into the record."""
    rd = (load().get(name) or {}).get("ready") or {}
    have = {e["id"] for e in rd.get("flags") or [] if e.get("how") == "code"}   # a flag only imported, or not followed, is read for again
    got, note = cards.by_reading(rd.get("script"), [f for f in cards.open_flags() if f["id"] not in have]) if rd.get("script") else ({}, "the Setup names no script that is a file of the project")

    def put(d):
        cur = (d.get(name) or {}).get("ready")
        if not cur or cur.get("t") != rd.get("t"):
            return
        keep = [e for e in cur.get("flags") or [] if e.get("how") == "code" or e["id"] not in got]   # the reading check found it: it holds, by reading
        cur["flags"] = keep + [dict(id=i, how="reading", why=w) for i, w in got.items() if i not in {e["id"] for e in keep}]
        cur["reading"] = note or "done"
    change(put)
    flag_items(name)


def flag_items(name):
    """A waiting item for each flag that holds the launch of this page."""
    st = status(name)
    if not st["pending"]:
        return
    for f in st["flags"]:
        if f["blocks"]:
            item_wait(item_name(name, f"Flag {f['id']}"), f.get("by") if f.get("by") in ("speed", "resources") else "speed", st["page"], "open flags before a launch",
                      f"For the Archmage: the launch of {name} waits for the open flag {f['id']}, which would save about {f['saving']:.0f} min on this run. {f.get('what') or ''} "
                      f"Found {how_words(f)}: {f.get('why') or ''}. Have it fixed and mark it fixed, or put it off: "
                      f"python3 {LABREL}/tools/experiment.py flag {f['id']} notnow \"<reason>\" --page {name}")


def make_ready(name, argv, where=None, minutes=None, until_exit=False, sync=False, relaunch=False):
    """Store that the page is ready, with the start command if one is given, look for flags, and queue the Judge
    unless he has ruled "may launch" on this text. Returns the status afterwards."""
    st = status(name)
    script, family, found, note = scan_code(name, st)
    now = time.time()
    others = [f for f in cards.open_flags() if f["id"] not in {e["id"] for e in found if e["how"] == "code"} and f.get("recognize")]   # imported only, or not followed: read for too
    rd = dict(t=now, argv=list(argv) if argv else None, where=where, minutes=minutes, until_exit=bool(until_exit), script=script, family=family, flags=found,
              reading="pending" if others and script else ("no other open flag to look for" if script else "the Setup names no script that is a file of the project"),
              request=note, relaunch=bool(relaunch), done=False, bars_hash=st["marks"]["bars_hash"], setup_hash=st["marks"]["setup_hash"])

    def put(d):
        r = d.setdefault(name, {})
        unwithdraw(r, now, "declared ready again")
        r["ready"] = rd
    change(put)
    stuck_clear(name, "declared ready again")
    if rd["reading"] == "pending":
        if sync:
            scan_reading(name)
        else:   # in the background, so that `ready` returns at once
            subprocess.Popen([sys.executable, os.path.abspath(__file__), "flagscan", name], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True, env=dict(os.environ, LAB_DIR=os.path.join(ROOT, LABREL)))
    flag_items(name)
    if note:
        item_wait(item_name(name, "Request"), "resources", st["page"], "the request against the card",
                  f"{name} asks for more than the card of the family {family} says is needed: " + "; ".join(note) + ". This does not hold the launch.")
    st = status(name)
    if not st["judge_ok"]:
        rules.put("referee", RULE_BEFORE, st["page"], ask("before", name))

        def asked(d):
            d.setdefault(name, {})["judge_asked"] = f"{st['marks']['bars_hash']}|{st['marks']['setup_hash']}"
        change(asked)
    return st


# ------------------------------------------------------------------ what produced a run: kept with every launch
DIFF_CAP = 2_000_000   # bytes of the stored diff; the hash is of the whole of it
HASH_CAP = 50_000_000  # an untracked file larger than this is hashed by its size and time, not its content


def _git(*args, timeout=30):
    try:
        r = subprocess.run(["git", "-C", ROOT, *args], capture_output=True, timeout=timeout, env=dict(os.environ, LC_ALL="C", GIT_OPTIONAL_LOCKS="0", GIT_PAGER="cat"))
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def script_modules(script):
    """The top-level names a Python script imports, without the standard library and the project's own modules."""
    import ast
    path = os.path.join(ROOT, script or "")
    if not script or not script.endswith(".py") or not os.path.isfile(path):
        return []
    try:
        tree = ast.parse(open(path, encoding="utf-8", errors="replace").read())
    except (SyntaxError, ValueError, OSError):
        return []
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names.update(a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module and not n.level:
            names.add(n.module.split(".")[0])
    here = os.path.dirname(path)
    local = lambda m: os.path.exists(os.path.join(here, m + ".py")) or os.path.isdir(os.path.join(here, m))  # noqa: E731
    return sorted(m for m in names if m not in sys.stdlib_module_names and not local(m))


def versions(modules):
    """(python version, {package: version}, the Python that was asked, a note) on this computer, read without importing
    the packages: the project's .venv when there is one, else python3 in PATH. Gives up after 15 seconds."""
    import shutil
    py = os.path.join(ROOT, ".venv", "bin", "python")
    py = py if os.access(py, os.X_OK) else shutil.which("python3")
    if not py:
        return None, {}, None, "no Python found"
    code = ("import sys, json, importlib.metadata as m\n"
            "pd = m.packages_distributions()\n"
            "out = {}\n"
            "for mod in json.loads(sys.argv[1]):\n"
            "    for dist in pd.get(mod, [mod]):\n"
            "        try: out[mod if dist.lower() == mod.lower() else f'{mod} ({dist})'] = m.version(dist)\n"
            "        except Exception: pass\n"
            "print(json.dumps(dict(python=sys.version.split()[0], packages=out)))")
    try:
        r = subprocess.run([py, "-I", "-c", code, json.dumps(modules)], capture_output=True, text=True, timeout=15, cwd=ROOT)
        d = json.loads(r.stdout)
        missing = [m for m in modules if not any(k == m or k.startswith(m + " (") for k in d["packages"])]
        return d["python"], d["packages"], py, ("not found there: " + ", ".join(missing)) if missing else None
    except (OSError, ValueError, subprocess.TimeoutExpired, KeyError) as e:
        return None, {}, py, f"could not be read ({type(e).__name__})"


def provenance(name, st, command=None, where=None, by="hand"):
    """What produced a run, recorded at its launch: the command, the folder, the machine, the time, the commit of the
    project's repository, the uncommitted changes (the files, a hash of the full diff, and the diff itself in the run's
    state folder, cut at DIFF_CAP), the versions of Python and of the packages the script imports as read on this
    computer, and the Setup section as the owner approved it."""
    import socket
    now = time.time()
    rec = dict(t=now, command=command or None, cwd=ROOT, machine=where or "local", host=socket.gethostname(), by=by)
    head = _git("rev-parse", "-q", "--verify", "HEAD")
    rec["commit"] = head.decode().strip() if head else None
    br = _git("symbolic-ref", "--short", "-q", "HEAD")
    rec["branch"] = br.decode().strip() if br else None
    raw = _git("status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames") or b""
    entries = [e.decode("utf-8", "surrogateescape") for e in raw.split(b"\0") if e]
    rec["changed"] = [e[3:] for e in entries]
    if rec["changed"]:
        diff = (_git("diff", "HEAD", "--binary", "--no-color", "--no-ext-diff", timeout=60) if head else _git("diff", "--cached", "--binary", "--no-color")) or b""
        h = hashlib.sha256(diff)
        extra = []
        for e in entries:
            if not e.startswith("??"):
                continue
            p = os.path.join(ROOT, e[3:])
            try:
                size = os.path.getsize(p)
                if size > HASH_CAP:
                    tag = f"size {size} mtime {os.path.getmtime(p):.0f}"
                else:
                    with open(p, "rb") as f:
                        tag = hashlib.sha256(f.read()).hexdigest()
            except OSError:
                tag = "unreadable"
            h.update(f"\nuntracked {e[3:]} {tag}".encode("utf-8", "surrogateescape"))
            extra.append(f"untracked {e[3:]}  sha256 {tag}")
        rec["diff_sha"] = h.hexdigest()
        body = diff + ("\n# untracked files, by content hash (their content is not stored here):\n" + "\n".join(extra) + "\n").encode("utf-8", "surrogateescape") if extra else diff
        rec["diff_cut"] = len(body) > DIFF_CAP
        fn = "launch-" + time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + ".diff"
        try:
            os.makedirs(state_dir(name), exist_ok=True)
            with open(os.path.join(state_dir(name), fn), "wb") as f:
                f.write(body[:DIFF_CAP])
            rec["diff_file"] = fn
        except OSError:
            rec["diff_file"] = None
    script = (st.get("ready") or {}).get("script") or cards.script_of(next((v for k, v in setup_of(st.get("setup_text")).items() if "script" in k), "")) if st else None
    mods = script_modules(script)
    rec["script"] = script
    rec["python"], rec["packages"], rec["python_path"], rec["packages_note"] = versions(mods) if mods or script else (None, {}, None, "no Python script is named in Setup")
    rec["setup"], rec["setup_from"] = (st.get("setup_text") if st else None, "page")   # the Setup as the Judge ruled on it at the launch; the owner approves the bars and the cost
    return rec


def record_words(r):
    """One line for the header of an experiment page, or None."""
    if not r:
        return None
    n = len(r.get("changed") or [])
    return (f"run from commit {(r.get('commit') or '')[:7]}" if r.get("commit") else "run from no commit") + (f", with uncommitted changes in {n} file{'s' if n != 1 else ''}" if n else ", with no uncommitted changes")


def launch_record(name, st, where=None, job=None, minutes=None, force=None, miss=(), by="hand", pid=None, command=None):
    """Record a launch and queue the two reviewers that look at every run. Returns the note of the launch."""
    now, s, rd = time.time(), st["seen"], st["ready"] or {}
    try:
        prov = provenance(name, st, st["command"] if by == "lab" else (command or None), where or rd.get("where"), by)
    except Exception as e:  # noqa: BLE001  the launch is recorded all the same
        prov = dict(t=now, error=repr(e)[:300])
    note = "relaunch of the same page, with the same bars and setup" if rd.get("relaunch") and not rd.get("done") else \
        f"repeat of {s['of']}, same bars and setup as approved on {day(s['t'])}" if s and not s["own"] else None
    minutes = minutes if minutes is not None else rd.get("minutes")
    where = where or rd.get("where")

    def put(d):
        rec = d.setdefault(name, {})
        if rec.get("launch"):
            rec.setdefault("history", []).append({k: rec.get(k) for k in RUN_KEYS})
        for k in RUN_KEYS:
            rec.pop(k, None)
        unwithdraw(rec, now, "launched")
        rec.update(launch=dict(st["marks"], bars=st["bars_text"], setup=st["setup_text"], t=now, where=where, job=job, minutes=minutes, forced=force if force and miss else None, missing=list(miss) if force else [],
                               judge=bool(st["judge_ok"]), seen=s, note=note, by=by, pid=pid, command=st["command"] if by == "lab" else None, record=prov,
                               judge_notes=st.get("judge_notes") or [], cost=st.get("cost")), ended=None, scored=None)
        if rec.get("ready"):
            rec["ready"]["done"] = True
            rec.setdefault("family", rec["ready"].get("family"))
    change(put)
    items_done(name, "launched")
    rules.put("speed", RULE_RUNNING, st["page"], ask("speed", name))
    rules.put("resources", RULE_RUNNING, st["page"], ask("resources", name), delay=max(180, (minutes or 0) * 6))
    return note


RUN_KEYS = ("launch", "ended", "scored", "estimate", "returns", "stopped")   # what belongs to one run of a page


def end_record(name, stopped=None):
    """Record the end of the run now. Returns the time, or None when no run was open."""
    def put(d):
        rec = d.get(name) or {}
        if not rec.get("launch") or rec.get("ended"):
            return None
        rec["ended"] = time.time()
        if stopped:
            rec["stopped"] = stopped
        return rec["ended"]
    return change(put)


def audit_marks():
    """{folder name: "ok" | "none" | "bad"} for every experiment that was scored with a record: audited and fine, not
    yet audited, or the audit found problems. A page scored before the record existed is not in it."""
    audits = [r for r in cast.log_read("audit") if r.get("ended") and r.get("ruling") in ("fine", "flag", "return")]
    out = {}
    for name, rec in load().items():
        sc = rec.get("scored") if isinstance(rec, dict) else None
        if not sc:
            continue
        mine = [r for r in audits if r.get("page") == f"experiments/{name}/index.md" and r["ended"] >= sc]
        out[name] = "none" if not mine else "ok" if mine[-1]["ruling"] == "fine" else "bad"
    return out


def say(st):
    j, ln = st["judge"], st["launch"]
    out = [state_line(st), f"{st['name']}  ({LABREL}/pages/{st['page']})" + (f"  repeats {st['repeats']}" if st["repeats"] else "")]
    w = st.get("withdrawn")
    if w:
        out.append(f"  withdrawn:     at {when(w.get('t'))}: {w.get('reason')}. Nothing starts it; `ready` brings it back, with a new ruling of the Judge and a new approval.")
    out.append("  bars written:  " + ("yes" if st["bars"] else "no") + ("" if st["setup"] else "; no Setup section") + ("; the Setup section does not name: " + ", ".join(st["setup_lacks"]) if st["setup_lacks"] else ""))
    out.append("  the Judge:     " + (f"\"{j['ruling']}\" at {when(j['ended'])}" + (f": {j['reason']}" if j.get("reason") else "")
                                      + ("" if st["judge_here"] else "; the Bars or the Setup changed since, a new ruling is needed") if j else "no ruling")
               + ("; he is asked again (queued)" if st["judge_queued"] else ""))
    for b in st["blocking"]:
        out.append(f"    blocking:    {b}")
    for x in st["judge_notes"] or []:
        out.append(f"    note to fix: {x['text']}")
    if st["rounds_today"] or st["fixer_live"]:
        out.append(f"  answering:     {st['rounds_today']} of {FIX_ROUNDS} rounds of a Hand answering the Judge today" + ("; one runs now" if st["fixer_live"] else ""))
    if st["outside"]:
        out.append("  a Hand of the Archmage works on this page: " + ", ".join(f"job {i['id']} ({i.get('name')})" for i in st["outside"]) + "; no round is started meanwhile")
    s = st["seen"]
    c = st["cost"]
    out.append("  cost:          " + cost_words(c))
    out.append("  approved:      " + ((f"bars and cost approved at {when(s['t'])}" if s["own"] else f"same bars and cost as {s['of']}, approved at {when(s['t'])}")
                                      + (f"; the cost went down since: {', '.join(s['lowered'])}; the approval of {day(s['t'])} still covers it" if s.get("lowered") else "")
                                      if s else "no"
                                      + ("; " + differs_words(st) if st["bars"] and not st["older"] and not st.get("withdrawn") else "")
                                      + ("" if not st["needs_approval"] or st["offer"] else "; it is asked for once the Judge has ruled \"may launch\" on the page as it is now")))
    if st["older"]:
        out.append("  note:          " + ("this page was scored before the Lab kept a record of runs, so it needs no approval and no launch" if st.get("scored_before")
                                          else "this page is older than the reviews: no launch and no review was recorded for it"))
    rd = st["ready"]
    if rd:
        out.append(f"  ready:         declared at {when(rd['t'])}" + (f"; start command: {st['command']}" if st["command"] else "; no start command, the run is started by hand")
                   + (f"; script {rd['script']}" if rd.get("script") else ""))
    if st["command"]:
        out.append(f"  output of run: {os.path.relpath(run_log(st['name']), ROOT)}")
    fam = st["family"]
    out.append("  family:        " + (f"{fam}  (card: {cards.lab_path(fam)})" if fam else f"not chosen yet; cards are in {LABREL}/pages/cards/, set it with:  python3 {LABREL}/tools/experiment.py family {st['name']} <family>"))
    for f in st["flags"]:
        out.append(f"  flag {f['id']}: {f['state']}" + (", put off for this page: " + f["put_off_here"]["reason"] if f["put_off_here"] else "") + f"; would save about {f['saving']:.0f} min"
                   + ("; HOLDS THE LAUNCH" if f["blocks"] and st["pending"] else "") + f"; {cut(f.get('what') or '', 120)} ({how_words(f)}: {f.get('why')})")
    if rd and st["reading"] not in (None, "done"):
        out.append(f"  reading check: {st['reading']}")
    if st["request"]:
        out.append("  request:       more than the card says is needed: " + "; ".join(st["request"]))
    if ln:
        out.append(f"  launched:      {when(ln['t'])}" + (f" on {ln['where']}" if ln.get("where") else "") + (f", job {ln['job']}" if ln.get("job") else "") + (", by the Lab" if ln.get("by") == "lab" else "")
                   + (f", process {ln['pid']}" if ln.get("pid") else "") + (f", expected to take {ln['minutes']:g} min" if ln.get("minutes") else "") + (f"; {ln['note']}" if ln.get("note") else "")
                   + (f"; without approval: {ln['forced']}" if ln.get("forced") else ""))
        if ln.get("exit_t"):
            out.append(f"  start command: ended at {when(ln['exit_t'])}" + (f" with code {ln['exit']}" if ln.get("exit") is not None else ""))
    elif st.get("scored_before"):
        out.append("  launched:      not recorded; none is needed")
    elif st.get("withdrawn"):
        out.append("  launched:      no; withdrawn, so nothing is missing for a launch")
    else:
        miss = missing(st)[0]
        out.append("  launched:      no" + ("; it may be launched" if not miss else ""))
        out += [f"    missing: {m}" for m in miss]
    for i, h in enumerate(st["earlier"], 1):
        hl = h["launch"]
        out.append(f"  attempt {i}:     launched {when(hl['t'])}" + (f" on {hl['where']}" if hl.get("where") else "") + f", ended {when(h.get('ended'))}"
                   + (f", start command ended with code {hl['exit']}" if hl.get("exit") not in (0, None) else "") + (f"; {h['stopped']}" if h.get("stopped") else "")
                   + ("; scored" if h.get("scored") else "; not scored") + (f"; the current run is attempt {st['attempt']}" if i == len(st["earlier"]) else ""))
    at = st["attempts"]
    if at:
        out.append("  attempts:      " + (f"further attempts declared possible since {when(at['t'])}; the end of a run queues no scoring. After the last:  python3 {LABREL}/tools/experiment.py complete {st['name']}"
                                          if at.get("open") else f"the last attempt was named at {when(at.get('closed'))}"))
    e = st["estimate"]
    if e:
        out.append(f"  estimate:      ends about {when(e['ends'])} (given at {when(e['t'])}" + (f" by {e['by']}" if e.get("by") else "") + ")")
    out.append("  ended:         " + when(st["ended"]) + (f", {(st['ended'] - ln['t']) / 60:.1f} min after the launch" + (f", against {ln['minutes']:g} min expected" if ln.get("minutes") else "") if st["ended"] and ln else "")
               + (f"; {st['stopped']}" if st.get("stopped") else ""))
    for r in st["returned"]:
        out.append(f"  returned:      by {r['who']} at {when(r['ended'])}: {r.get('reason') or ''}")
    out.append("  scored:        " + (when(st["scored"]) if st["scored"] else "the page has a Scored section; no time was recorded" if st["scored_on_page"] else "–")
               + ("; the Bars section is not the one the run was launched on" if st["bars_changed"] else ""))
    a = st["audit"]
    out.append("  audited:       " + (f"\"{a['ruling']}\" at {when(a['ended'])}" if a else "–"))
    return "\n".join(out)


def refusal(name, st, miss, need_owner, running, rec, verb="launch"):
    return (f"Not launched: {name} may not start yet. Do not start the job. Missing:\n" + "".join(f"  - {m}\n" for m in miss)
            + "An experiment starts only when the Judge has ruled \"may launch\" on its Bars and Setup as they are now, the owner of the project has approved its bars and its cost "
            "(or the page repeats, with a line `Repeats: <folder>`, a page whose approved bars and cost are the same), and no open flag that would save 10 minutes or more is left. "
            "The owner is asked only after the Judge's \"may launch\"; on a \"not yet\" the Lab sends a Hand to answer his blocking points.\n"
            + ("For the ruling: the Lab has queued the Judge by a rule; he rules within a few minutes" + ("" if rules.server_alive() else " after the Lab's server is started") + ".\n" if not st["judge_ok"] else "")
            + (f"For the approval: the owner has been asked in the Lab and approves on the page /{st['page']}; say so in your report and stop.\n" if need_owner and not running and st["offer"]
               else "For the approval: the owner is asked once the Judge has ruled \"may launch\"; say so in your report and stop.\n" if need_owner and not running else "")
            + (f"A run of it is also recorded as running since {when(rec['launch']['t'])}; record its end first with `end`.\n" if running else "")
            + "Then run this command again. If the owner said to start without these, give their reason:  --force \"<reason>\"  (it is recorded and shown on the page).")


def attempts_verb(verb, name, rec, running, tool):
    """`attempts`: further attempts may follow (before the run ends). `complete`: the last attempt has run (or runs now); score it."""
    at, k = rec.get("attempts") or {}, attempt_n(rec)
    if verb == "attempts":
        if rec.get("scored"):
            sys.exit(f"{name} is already scored; an attempt after the scoring is a new experiment page.")
        if at.get("open"):
            print(f"Further attempts of {name} are already declared possible (since {when(at['t'])}). When the last has run:  {tool} complete {name}"); return
        if (rec.get("launch") or {}).get("scoring_queued"):
            print(f"Note: the scoring of attempt {k} was already queued at {when(rec['launch']['scoring_queued'])}; tell the Archmage, so that the Hand that scores it is stopped.")
        attempts_open(name)
        print(f"Declared: {name} may need further attempts under the same bars. The end of a run now queues no scoring; start the next attempt with `{tool} relaunch {name} -- <command>` "
              f"(or `ready` if the page changed), and after the last one run:  {tool} complete {name}")
        return
    if not at.get("open"):
        sys.exit(f"No further attempts of {name} were declared, so there is nothing to complete: the page is scored when its run ends.")
    now = time.time()

    def put(d):
        d[name]["attempts"].update(open=False, closed=now)
    change(put)
    item_close(item_name(name, "Attempt"), f"attempt {k} was the last")
    if running:
        print(f"Recorded: attempt {k} of {name}, running since {when(rec['launch']['t'])}, is the last. The page is scored by the rule \"a run has ended\" when it ends."); return
    q = queue_scoring(name, (rec.get("launch") or {}).get("exit")) if rec.get("launch") and rec.get("ended") else None
    print(f"Recorded: attempt {k} of {name} is the last." + (" A Hand that scores the page has been queued; the earlier attempts stay in the record." if q
                                                              else " No ended run waits for scoring (it is already scored or queued, or nothing was launched)."))


def withdraw(name, reason, by=None):
    """Take a page that was declared ready out of the queue (see the top of the file). Returns (what happened in
    words, whether something was recorded); refuses a page that runs or was scored."""
    reason = " ".join(str(reason or "").split())
    page, now = f"experiments/{name}/index.md", time.time()

    def put(d):
        r = d.setdefault(name, {})
        if r.get("withdrawn"):
            return "already"
        if r.get("launch") and not r.get("ended"):
            return "running"
        if r.get("scored"):
            return "scored"
        w = dict(t=now, reason=reason, by=by, ready=r.pop("ready", None), approval=r.pop("approval", None))
        for k in ("offered", "judge_asked"):
            r.pop(k, None)
        f = r.get("fixer") or {}
        if f.get("stuck"):
            f.setdefault("was_stuck", []).append(dict(f.pop("stuck"), cleared=now, note="withdrawn: " + reason))
        r["withdrawn"] = w
        return "done"
    got = change(put)
    if got == "already":
        w = load()[name]["withdrawn"]
        return f"{name} was already withdrawn at {when(w.get('t'))}: {w.get('reason')}. Nothing more was recorded.", False
    if got == "running":
        return f"Not withdrawn: a run of {name} is recorded as running. Record its end first (`end`), then withdraw it.", False
    if got == "scored":
        return f"Not withdrawn: {name} has been scored; a scored page stays as it is.", False
    stopped = rules.change(lambda items: [i.update(status="stopped", ended=now, seconds=0, note="withdrawn: " + reason, stop="withdraw") or i.get("who")
                                          for i in items if i.get("status") == "waiting" and i.get("page") == page
                                          and (i.get("who"), i.get("because")) in (("referee", RULE_BEFORE), ("worker", RULE_FIX))])
    live = [i for i in rules.load() if i.get("status") == "running" and i.get("page") == page and (i.get("who"), i.get("because")) in (("referee", RULE_BEFORE), ("worker", RULE_FIX))]
    items_done(name, "withdrawn: " + reason)
    return (f"{name} is withdrawn: {reason}. Its pending `ready` record and any stored approval are kept in the record of the withdrawal; nothing can start it."
            + (f" Stopped in the queue before they started: {', '.join(stopped)}." if stopped else "")
            + (f" Still running, left to end (its ruling or `ready` no longer counts): {', '.join(i.get('who') + ' ' + i.get('id', '') for i in live)}." if live else "")
            + f" Its open items were closed. `ready` brings it back, with a new ruling of the Judge and a new approval."), True


def main():
    argv, cmd = sys.argv[1:], None
    if "--" in argv:
        k = argv.index("--"); argv, cmd = argv[:k], argv[k + 1:]
    ap = argparse.ArgumentParser(description="Record the state of an experiment, declare it ready with its start command, and keep the flags and cards of families of scripts. See the top of this file.")
    ap.add_argument("verb", choices=["ready", "launch", "relaunch", "end", "score", "status", "approved", "estimate", "family", "needs", "flag", "flagscan", "attempts", "complete", "stuck", "settle", "withdraw"])
    ap.add_argument("args", nargs="*", help="the folder name of the experiment under pages/experiments/; for `flag`, `needs` and `family` see the top of the file")
    ap.add_argument("--where", default=None, help="ready, launch: the machine")
    ap.add_argument("--job", default=None, help="launch: the job id or process id there")
    ap.add_argument("--minutes", type=float, default=None, help="ready, launch: how long the run is expected to take; estimate: minutes from now until it ends; needs: the time a run needs")
    ap.add_argument("--force", default=None, metavar="REASON", help="launch: record the launch without the ruling, the approval or the flags, with the reason; with a stored start command, the Lab starts it")
    ap.add_argument("--again", action="store_true", help="ready: the same start command, machine, minutes and --until-exit as the last `ready` of this page")
    ap.add_argument("--until-exit", action="store_true", help="ready: the start command runs for the whole experiment; the Lab records the end when it exits")
    ap.add_argument("--attempts", action="store_true", help="ready, relaunch: a repair that may need further attempts under the same bars; nobody scores the page until `complete`")
    ap.add_argument("--page", default=None, help="flag <id> notnow: the experiment page it is put off for")
    ap.add_argument("--surprise", action="append", default=None, metavar="BAR: EXPECTED, OUTCOME",
                    help="score: a bar whose outcome differs from the expectation written before the run, as \"<bar>: expected holds, failed\"; once per such bar")
    ap.add_argument("--by", default=None, help="estimate, flag add, flag edit, needs: who says so (speed, resources)")
    for o in ("family", "what", "seen", "recognize", "file", "function", "machine", "note", "plain"):
        ap.add_argument("--" + o, default=None, help="flag add / flag edit / needs")
    for o in ("saving", "share", "gpus", "cores", "mem-gb", "fix"):
        ap.add_argument("--" + o, type=float, default=None, help="flag add / flag edit / needs")
    a = ap.parse_intermixed_args(argv)
    tool = f"python3 {LABREL}/tools/experiment.py"
    if a.verb == "flag":
        return flag_verb(a, ap, tool)
    if a.verb == "needs":
        fam = cards.slug(a.args[0]) if a.args else None
        if not fam:
            sys.exit("Name the family:  needs <family> [--machine M] [--gpus N] [--cores N] [--mem-gb N] [--minutes N] [--note \"...\"]")
        d = cards.load(fam)
        new = {k: v for k, v in dict(machine=a.machine, gpus=a.gpus, cores=a.cores, mem_gb=a.mem_gb, minutes=a.minutes, note=a.note).items() if v is not None}
        if not new:
            print(f"{fam} needs: {cards.needs_words(d['needs']) or 'not recorded'}"); return
        d["needs"] = dict(d["needs"], **new, by=a.by or d["needs"].get("by"), t=time.time())
        cards.save(d)
        print(f"Recorded what the family {fam} needs: {cards.needs_words(d['needs'])}. The next request of the family is compared with it.")
        return
    if not a.args:
        ap.error("name the folder of the experiment")
    name = name_of(page_of(a.args[0])) or ""
    st = status(name) if name else None
    if not st or not st["exists"]:
        sys.exit(f"No experiment page {LABREL}/pages/experiments/{a.args[0].strip('/')}/index.md. Name the folder of the experiment under {LABREL}/pages/experiments/.")
    if a.verb == "status":
        print(say(st)); return
    if a.verb == "flagscan":
        scan_reading(name); return
    if a.verb == "approved":
        apv = st["approved"]
        ln = rec_launch = (load().get(name) or {}).get("launch") or {}
        if not apv and ln.get("forced"):   # launched by the override: the bars the run was launched on are the ones to score against
            bars = ln.get("bars") if ln.get("bars") is not None else (st["bars_text"] if ln.get("bars_hash") == st["marks"]["bars_hash"] else None)
            setup = ln.get("setup") if ln.get("setup") is not None else (st["setup_text"] if ln.get("setup_hash") == st["marks"]["setup_hash"] else None)
            if bars is None:
                sys.exit(f"{name} was launched without approval ({ln['forced']}), and the Bars text of the launch is not stored and differs from the page now; score nothing and report this.")
            print(f"The owner has not approved {name}: it was launched without approval at {when(ln['t'])} ({ln['forced']}). Score against the Bars and Setup as the run was launched on them, "
                  "and say on the page under Scored that no approval was given.")
            print("The Bars section of the page as it is now is " + ("the same text" if ln.get("bars_hash") == st["marks"]["bars_hash"] else "NOT the same text") + ".")
            print("\n## Bars (as launched)\n\n" + bars + "\n\n## Setup (as launched)\n\n" + (setup or "(not stored)"))
            return
        if not apv:
            sys.exit(f"The owner has not approved {name} or a page it repeats, so no approved bars are stored.")
        ln = (load().get(name) or {}).get("launch") or {}
        print(f"The Bars and the cost of {name} as the owner approved them at {when(apv['t'])}" + (f" on the page {st['approved_on']}, which it repeats" if st["approved_on"] != name else "") + ". "
              "The approval is bound to the bars and the cost; the Setup may have been corrected afterwards without a new approval, and the Judge ruled on the Setup as launched.")
        print("The Bars section of the page as it is now is " + ("the same text." if apv.get("bars_hash") == st["marks"]["bars_hash"] else "NOT the same text."))
        lsetup = ln.get("setup") if ln.get("setup") is not None else None
        print("\n## Bars (as approved)\n\n" + (apv.get("bars") or "")
              + ("\n\n## Setup (as launched, ruled \"may launch\" by the Judge)\n\n" + lsetup if lsetup is not None else "\n\n## Setup (as on the page when approved)\n\n" + (apv.get("setup") or "")))
        return
    if a.verb == "estimate":
        if a.minutes is None or a.minutes < 0:
            sys.exit("Give the minutes from now until the run ends:  estimate <page> --minutes N")
        now = time.time()

        def put(d):
            d.setdefault(name, {})["estimate"] = dict(t=now, ends=now + a.minutes * 60, by=a.by)
        change(put)
        print(f"Estimate recorded: {name} ends about {when(now + a.minutes * 60)}. The bar shows it under \"next ends\".")
        return
    if a.verb == "family":
        fam = cards.slug(a.args[1]) if len(a.args) > 1 else None
        if not fam:
            print(f"{name}: family {st['family'] or 'not chosen'}. Known families: {', '.join(cards.families()) or 'none yet'}."); return
        d = cards.load(fam)
        script = (st["ready"] or {}).get("script") or cards.script_of(next((v for k, v in setup_of(st["setup_text"]).items() if "script" in k), ""))
        if script and script not in d["scripts"]:
            d["scripts"].append(script)
        cards.save(d)

        def put(dd):
            dd.setdefault(name, {})["family"] = fam
        change(put)
        print(f"{name} belongs to the family {fam}. Its card: {cards.lab_path(fam)}")
        return
    rec, now = load().get(name) or {}, time.time()
    running = bool(rec.get("launch") and not rec.get("ended"))
    if a.verb in ("attempts", "complete"):
        return attempts_verb(a.verb, name, rec, running, tool)
    if a.verb == "stuck":
        text = " ".join(a.args[1:]).strip()
        if not text:
            sys.exit(f"Say in one or two plain sentences what is stuck and why:  {tool} stuck {name} \"<sentences>\"")
        if not st["pending"]:
            sys.exit(f"{name} does not wait for a launch, so it cannot be stuck before one.")
        if stuck_set(name, text, by=os.environ.get("LAB_SENT_BY") or "hand"):
            print(f"Recorded: {name} is stuck: {text} The owner has one item that says so. No further round is started; finish now.")
        else:
            print(f"{name} was already recorded as stuck: {(status(name)['stuck'] or {}).get('text')}. Nothing more was recorded.")
        return
    if a.verb == "withdraw":
        reason = " ".join(a.args[1:]).strip()
        if not reason:
            sys.exit(f"Give the reason in words:  {tool} withdraw {name} \"<reason>\"")
        words, ok = withdraw(name, reason, by=os.environ.get("LAB_SENT_BY") or "hand")
        if not ok and words.startswith("Not withdrawn"):
            sys.exit(words)
        print(words)
        return
    if a.verb == "settle":   # what the server does every few seconds, by hand (for tests and repairs)
        print("; ".join(settle(name)) or "nothing to do")
        print(state_line(status(name)))
        return
    if a.verb == "ready" and rec.get("withdrawn") and os.environ.get("LAB_BECAUSE") == RULE_FIX:
        sys.exit(f"Not ready: {name} was withdrawn at {when(rec['withdrawn'].get('t'))} ({rec['withdrawn'].get('reason')}). Answer nothing more; finish.")
    if a.verb in ("launch", "relaunch") and rec.get("withdrawn") and not (a.verb == "launch" and a.force):
        sys.exit(f"Not {a.verb}ed: {name} was withdrawn at {when(rec['withdrawn'].get('t'))} ({rec['withdrawn'].get('reason')}). Declare it ready again first:  {tool} ready {name} -- <command>")
    if a.verb == "ready":
        if rec.get("withdrawn"):
            print(f"{name} was withdrawn at {when(rec['withdrawn'].get('t'))} ({rec['withdrawn'].get('reason')}); declaring it ready brings it back. "
                  "Rulings and approvals given before the withdrawal no longer count.")
        prev = rec.get("ready") or (rec.get("withdrawn") or {}).get("ready") or {}
        if a.again:
            if cmd or not prev:
                sys.exit("`ready --again` takes no command after `--`, and needs an earlier `ready` of this page." if prev else f"No earlier `ready` of {name} is recorded; give the command:  {tool} ready {name} -- <command>")
            cmd = prev.get("argv")
            a.where = a.where or prev.get("where")
            a.minutes = a.minutes if a.minutes is not None else prev.get("minutes")
            a.until_exit = a.until_exit or bool(prev.get("until_exit"))
        elif prev and not prev.get("done"):   # declared ready again: what is not given is kept, so that the cost does not change by an omission
            kept = []
            if a.where is None and prev.get("where"):
                a.where = prev["where"]; kept.append(f"machine {a.where}")
            if a.minutes is None and prev.get("minutes") is not None:
                a.minutes = prev["minutes"]; kept.append(f"{a.minutes:g} minutes")
            if kept:
                print("Kept from the earlier `ready`: " + ", ".join(kept) + ". Give --where or --minutes to change them (a change of the cost cancels the owner's approval).")
        early = [m for m in missing(dict(st, judge=dict(ruling="may launch"), judge_ok=True, seen=True, pending=False))[0]]
        if early:
            sys.exit("Not ready: " + "; ".join(early) + ". Complete the page first; the Judge was not called.")
        if running:
            sys.exit(f"Not ready: {name} is recorded as running since {when(rec['launch']['t'])}. Record its end first, or use `relaunch`.")
        if a.attempts:
            attempts_open(name)
        st = make_ready(name, cmd, a.where, a.minutes, a.until_exit)
        miss, need_owner = missing(st)
        if need_owner:
            item_raise(st)
        print(f"{name} is declared ready." + (f" Stored start command: {st['command']}" if st["command"] else " No start command was given: start the run by hand with `launch` when everything is in place."))
        for f in st["flags"]:
            if f["how"] in ("imports", "unknown"):
                print(f"  flag {f['id']}: {f.get('why')}. It does not hold the launch; the reading check looks at it too.")
                continue
            print(f"  flag {f['id']} applies ({how_words(f)}: {f.get('why')}); it would save about {f['saving']:.0f} min: {cut(f.get('what') or '', 160)}"
                  + ("  IT HOLDS THE LAUNCH." if f["blocks"] else "  It does not hold the launch."))
        if st["request"]:
            print("  The request is more than the card says is needed: " + "; ".join(st["request"]) + ". This does not hold the launch.")
        print("Still missing:\n" + "".join(f"  - {m}\n" for m in miss) if miss else "Nothing is missing.", end="" if miss else "\n")
        if st["command"]:
            print("The Lab starts the command by itself when nothing is missing, and the Clockwright and the Vaultwarden then look at the run. Do not wait: report this and finish."
                  + ("" if rules.server_alive() else f" Note: the Lab's server does not seem to be running; the Judge and the launch wait until it is started ({LABREL}/lab serve)."))
        return
    if a.verb in ("launch", "relaunch"):
        if a.force is not None and not a.force.strip():
            sys.exit("--force needs the reason in words.")
        if a.verb == "relaunch":
            ln = rec.get("launch")
            if not ln:
                sys.exit(f"No launch of {name} is recorded, so there is nothing to launch again. Use `ready`.")
            if not same(ln, st["marks"]):
                sys.exit(f"Not relaunched: the Bars or the Setup of {name} changed since its launch. A changed page needs a new ruling of the Judge (and a new approval only when a bar or the cost changed): use `ready {name} --again`.")
            if running:
                end_record(name, stopped="stopped to be launched again")
            if a.attempts:
                attempts_open(name)
            st = make_ready(name, cmd, ln.get("where"), a.minutes if a.minutes is not None else ln.get("minutes"), a.until_exit, sync=not cmd, relaunch=True)
            if cmd:
                miss, _ = missing(st)
                print(f"{name} is set to be launched again with the same bars and setup. Stored start command: {st['command']}\n"
                      + ("Still missing:\n" + "".join(f"  - {m}\n" for m in miss) if miss else "Nothing is missing: the Lab starts it within a few seconds.\n"), end="")
                return
            running = False
        elif not st["pending"] or not same(st["ready"], st["marks"]):   # a launch by hand of a page that was not declared ready: look for flags now
            if not missing(dict(st, judge=dict(ruling="may launch"), judge_ok=True, seen=True, pending=False))[0] and not a.force:
                st = make_ready(name, None, a.where, a.minutes, sync=True)
        miss, need_owner = missing(st)
        if not miss and running or a.force and running:
            sys.exit(f"Not launched: {name} is recorded as running since {when(rec['launch']['t'])}. Record its end first:  {tool} end {name}")
        if a.force and not cmd and st["pending"] and st["command"]:   # the stored command: the Lab's server starts it, as its own launch does
            return force_stored(name, st, a, miss, tool)
        if miss and not a.force:
            if need_owner and not running:
                item_raise(st)
            print(refusal(name, st, miss, need_owner, running, rec), file=sys.stderr)
            sys.exit(2)
        note = launch_record(name, st, a.where, a.job, a.minutes, a.force.strip() if a.force else None, miss, command=command_words(cmd) if cmd else None)
        print(f"Launch of {name} recorded at {when(now)}" + (f"; expected to end about {time.strftime('%H:%M', time.localtime(now + a.minutes * 60))}" if a.minutes else "")
              + (f" ({note})" if note else "") + (f". Recorded as launched without approval ({'; '.join(miss)}): {a.force.strip()}" if a.force and miss else ".") + " Now start the job.")
        return
    if a.verb == "end":
        if not rec.get("launch"):
            sys.exit(f"No launch of {name} is recorded, so there is no run to end. An experiment is started with:  {tool} ready {name} -- <command>")
        if rec.get("ended"):
            sys.exit(f"The run of {name} is already recorded as ended at {when(rec['ended'])}.")
        end_record(name)
        q = queue_scoring(name, rec["launch"].get("exit"))
        print(f"End of {name} recorded at {when(now)}, {(now - rec['launch']['t']) / 60:.0f} min after the launch."
              + (" A Hand that scores the page has been queued by the rule \"a run has ended\"; if you were sent to score it, say so in your report and do not score it twice." if q else "")
              + (f" This was attempt {attempt_n(rec)}, and further attempts were declared possible, so nobody scores the page yet: start the next attempt with `relaunch`"
                 f" (or `ready` if the page changed), or say this was the last with:  {tool} complete {name}" if (rec.get("attempts") or {}).get("open") else ""))
    elif a.verb == "score":
        surprises = [" ".join(x.split()) for x in a.surprise or [] if x.strip()]
        bad = [x for x in surprises if ":" not in x or "expected" not in x.lower()]
        if bad:
            sys.exit(f"A surprise is written \"<bar>: expected holds, failed\" (or \"expected fails, held\"); not: {bad[0]}. Nothing was recorded.")
        if (rec.get("attempts") or {}).get("open"):
            sys.exit(f"Not scored: further attempts of {name} were declared possible, and the last one has not been named. The page is scored once, after the last attempt: "
                     f"when it has ended, run `{tool} complete {name}`, which queues the scoring. Nothing was recorded.")
        if running and rec["launch"].get("by") == "lab":
            sys.exit(f"Not scored: a run of {name} (attempt {attempt_n(rec)}) is recorded as running since {when(rec['launch']['t'])}, started by the Lab. The page is scored after "
                     f"this run, not before it has ended. Wait until it ends (the Lab records the end, or `{tool} end {name}` once the job has finished). Nothing was recorded.")

        def put(d):
            r = d.setdefault(name, {})
            if r.get("launch") and not r.get("ended"):
                r["ended"] = now
            r["scored"] = now
            r["surprises"] = [dict(text=x[:400], t=now) for x in surprises]   # the bars of this scoring that came out against the expectation
        change(put)
        rules.put("referee", RULE_AFTER, st["page"], ask("after", name))
        rules.put("audit", RULE_AFTER, st["page"], ask("audit", name))
        print(f"Scoring of {name} recorded at {when(now)}." + ("" if rec.get("launch") else " No launch of it was recorded.") + " The Judge and the Tracker have been queued by a rule; until the Tracker has ruled, "
              "the page and links to it are marked \"not yet audited\"."
              + (f" {len(surprises)} bar{'s' if len(surprises) != 1 else ''} came out against the expectation; the Lab asks the Duelist to test the conclusion." if surprises else ""))


def force_stored(name, st, a, miss, tool):
    """`launch --force "<reason>"` on a page with a stored start command: the server starts that command exactly as it
    starts it after an approval (the same environment, the output in run.log, the end recorded when it exits under
    --until-exit), and the launch is recorded as without approval when something was missing. Waits up to 20 s for
    the server to take it, and says what happened."""
    t0 = time.time()

    def put(d):
        rd = (d.get(name) or {}).get("ready")
        if rd and not rd.get("done"):
            rd["force"] = dict(reason=a.force.strip(), t=t0, where=a.where, job=a.job, minutes=a.minutes)
    change(put)
    alive = rules.server_alive()
    for _ in range(40 if alive else 0):
        ln = (load().get(name) or {}).get("launch") or {}
        if ln.get("t", 0) >= t0 - 1 and ln.get("by") == "lab":
            print(f"Started by the Lab at {when(ln['t'])}: {st['command']}" + (f" (process {ln['pid']})" if ln.get("pid") else "")
                  + (f". Recorded as launched without approval ({'; '.join(miss)}): {a.force.strip()}" if miss else "") + f". Its output goes to {os.path.relpath(run_log(name), ROOT)}."
                  + (" The Lab records the end when the command exits." if (st["ready"] or {}).get("until_exit") else f" Record the end with  {tool} end {name}.")
                  + " Do not start the job yourself.")
            return
        log = read_tail(run_log(name))
        if "could not be started" in log and os.path.getmtime(run_log(name)) >= t0:
            sys.exit("The Lab could not start the stored command: " + log.strip().splitlines()[-1])
        time.sleep(0.5)
    if not alive:
        print(f"The launch is stored: the Lab's server is not running, and it starts the stored command as soon as it is started ({LABREL}/lab serve). Do not start the job yourself.")
    else:
        print(f"The launch is stored, and the Lab has not started it within 20 seconds; `{tool} status {name}` shows when it does. Do not start the job yourself.")


def read_tail(path, n=2000):
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - n))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def flag_verb(a, ap, tool):
    args = a.args
    if args[:1] == ["list"] or not args:
        fl = [f for f in cards.all_flags() if not a.family or f["family"] == cards.slug(a.family)]
        for f in fl:
            print(f"{f['id']}  [{f['state']}]  saves about {f.get('saving_min') or 0:g} min per run" + (f" ({f['share']:.0%} of a run)" if f.get("share") else "") + f"  {f.get('what') or ''}"
                  + (f"\n    where: {f['file']}" + (f"::{f['function']}" if f.get("function") else "") if f.get("file") else "") + f"\n    recognize: {f.get('recognize') or ''}" + (f"\n    {f['state']}: {f['reason']}" if f.get("reason") else ""))
        if not fl:
            print("No flags.")
        return
    if args[0] == "add":
        fam = cards.slug(a.family)
        lack = [n for n, v in (("--family", fam), ("--what", a.what), ("--seen", a.seen), ("--recognize", a.recognize), ("--saving", a.saving)) if v in (None, "")]
        if lack:
            sys.exit("A flag needs: " + ", ".join(lack) + ". --recognize is one sentence that says how to recognize the same problem in another script.")
        if a.function and not a.file:
            sys.exit("--function needs --file, the file that defines it.")
        if a.file and not os.path.isfile(os.path.join(ROOT, a.file)):
            sys.exit(f"--file {a.file} is not a file of the project (write the path from the top of the project).")
        if a.share is not None and not 0 < a.share <= 1:
            sys.exit("--share is the part of a run the fix would save, above 0 and at most 1.")
        if a.fix is not None and a.fix <= 0:
            sys.exit("--fix is the estimated cost of the fix in minutes, above 0.")
        f = cards.flag_add(fam, a.by or "speed", " ".join(a.what.split()), " ".join(a.seen.split()), " ".join(a.recognize.split()), a.saving, a.share, a.file, a.function, a.fix,
                           " ".join(a.plain.split()) if a.plain else None)
        print(f"Flag {f['id']} recorded in the card of the family {fam} ({cards.lab_path(fam)}). It is looked for before each launch.")
        return
    if args[0] == "edit":   # a reviewer corrects an entry of his own: the text, the saving, the place, the recognition sentence
        if len(args) < 2:
            sys.exit(f"Use:  {tool} flag edit <id> [--what \"...\"] [--seen \"...\"] [--recognize \"...\"] [--saving <minutes>] [--share <0 to 1>] [--file <path> [--function <name>]]")
        fid = args[1]
        f = cards.flag(fid)
        if not f:
            sys.exit(f"There is no flag {fid}. `{tool} flag list` prints them.")
        ch = {}
        for k in ("what", "seen", "recognize", "plain"):
            v = getattr(a, k)
            if v is not None:
                if not v.strip():
                    sys.exit(f"--{k} may not be empty.")
                ch[k] = " ".join(v.split())
        if a.saving is not None:
            if a.saving < 0:
                sys.exit("--saving is minutes per run, zero or more.")
            ch["saving_min"] = a.saving
        if a.fix is not None:
            if a.fix < 0:
                sys.exit("--fix is the estimated cost of the fix in minutes (0 removes it).")
            ch["fix_min"] = a.fix or None
        if a.share is not None:
            if not 0 <= a.share <= 1:
                sys.exit("--share is the part of a run the fix would save, from 0 to 1 (0 removes it).")
            ch["share"] = a.share or None
        if a.file is not None:
            if a.file and not os.path.isfile(os.path.join(ROOT, a.file)):
                sys.exit(f"--file {a.file} is not a file of the project (write the path from the top of the project, or \"\" to remove the place).")
            ch["file"] = cards.rel(a.file) if a.file else None
            if not a.file:
                ch["function"] = None
        if a.function is not None:
            if a.function and not (ch.get("file") or f.get("file")):
                sys.exit("--function needs a file: give --file too.")
            ch["function"] = a.function or None
        if not ch:
            sys.exit("Name what to change: --what, --plain, --seen, --recognize, --saving, --share, --fix, --file or --function.")
        g = cards.flag_edit(fid, ch, by=a.by)
        print(f"Flag {fid} changed: {', '.join(g['changed'])}." if g["changed"] else f"Flag {fid} already had these values; nothing changed.")
        return g
    if len(args) < 3 or args[1] not in ("fixed", "notnow") or not args[2].strip():
        sys.exit(f"Use:  {tool} flag <id> fixed \"<what was changed>\"   or   {tool} flag <id> notnow \"<reason>\" [--page <experiment folder>]")
    fid, state, reason = args[0], args[1], " ".join(args[2].split()).rstrip(".")
    if not cards.flag(fid):
        sys.exit(f"There is no flag {fid}. `{tool} flag list` prints them.")
    if state == "notnow" and cards.flag(fid).get("state") == "to fix":
        sys.exit(f"Not put off: the owner asked for flag {fid} to be fixed before the next run of these scripts. Fix it and mark it fixed; "
                 f"only the owner's own `launch --force \"<reason>\"` launches without the fix.")
    pages = []
    if state == "notnow":
        if a.page:
            pages = [name_of(page_of(a.page)) or ""]
            if not pages[0] or page_text(f"experiments/{pages[0]}/index.md") is None:
                sys.exit(f"No experiment page {a.page}.")
        else:   # every page that waits for a launch and is held by this flag
            pages = [n for n, r in load().items() if (r.get("ready") or {}).get("done") is False and any(e.get("id") == fid for e in r["ready"].get("flags") or [])]
            if not pages:
                sys.exit("No experiment that waits for a launch is held by this flag. Name the page it is put off for with --page <experiment folder>.")
    f = cards.flag_set(fid, "fixed" if state == "fixed" else "not now", reason, pages)
    if state == "fixed":   # the owner's request to fix it, if there was one, is done: its open item too
        dec = cards.last_decision(f, "fix")
        if dec and dec.get("item"):
            try:
                import chatelaine
                chatelaine.set_state(dec["item"], "done", note=f"Done: flag {fid} was marked fixed on {day(time.time())}: {reason}.")
            except Exception:  # noqa: BLE001  the page of open items must not stop the record of the fix
                pass
    for n, r in load().items():
        if state == "fixed" or n in pages:
            item_close(item_name(n, f"Flag {fid}"), "fixed" if state == "fixed" else "put off: " + reason)
    print(f"Flag {fid} is marked fixed: {reason}." if state == "fixed" else f"Flag {fid} is put off for {', '.join(pages)}: {reason}. It stays open in the card and is looked for again before the next launch of another page.")
    return f


if __name__ == "__main__":
    main()
