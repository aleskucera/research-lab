"""The Chatelaine: the page of open items, her look each morning, the batch of old items, the morning briefing, and
the daily log. Used from the project root:

    python <Lab folder>/tools/chatelaine.py check              is pages/open-items.md in its fixed form? (exit code 1 if not)
    python <Lab folder>/tools/chatelaine.py list [--old]        the items, one line each (--old: open for more than seven days)
    python <Lab folder>/tools/chatelaine.py ask                 ask her to look now (a rule run, as in the morning)
    python <Lab folder>/tools/chatelaine.py facts [--day D]     write and print the facts of a day, from the records
    python <Lab folder>/tools/chatelaine.py briefing [--plain]  write today's briefing now, from the records
    python <Lab folder>/tools/chatelaine.py log [--day D]       write the log page of a day now (the Writer, from the facts)
    python <Lab folder>/tools/chatelaine.py skip-today          mark today's morning look, briefing and evening log as done, without running them

The page of open items, <Lab folder>/pages/open-items.md, is hers. Its text above the items is free; every item is a
fenced block in a fixed form, one `key: value` per line (a value may go on over lines that start with two spaces):

    ```item
    id: oi-12
    what: what was started, promised or asked for and is not done
    where: where it was raised (a page, a log entry, a conversation), in words or as a Markdown link
    raised: 2026-11-26          (the date it was raised; "about 2026-11-07" when only roughly known, "unknown" when not)
    next: the smallest next step
    who: owner                  (owner: it needs the owner's decision; agent: an agent can do it)
    line: chain-accuracy        (the id of the question it belongs to, as line.py list prints it, or empty)
    state: open                 (open, done, dropped, or "kept until 2026-12-03")
    ```

The server shows the page grouped by question and by who must act. Anything open for more than seven days
is put to the owner once a day, as one batch, on the page /open-items/old, with three choices: do it now (a request in
the Archmage's chat, marked as coming from the open-items page), drop it, or keep it until a date. The owner's
choice is written into the item's state by the server; she never writes "dropped" or "kept until" herself.

Times are in lab.json: "chatelaine_morning" (default "07:00") and "chatelaine_evening" (default "19:00"). The state of
the day is <Lab folder>/state/chatelaine.json; briefings are kept in state/briefings/<date>.md, and the facts of each
daily log in state/chatelaine/facts-<date>.json and .md, so the log can be checked against them.
"""
import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import time

import cast
import experiment
from dates import eu_date, eu_when
from project import LAB, LABREL, PAGES, ROOT, STATE

PAGE = os.path.join(PAGES, "open-items.md")
FILE = os.path.join(STATE, "chatelaine.json")
FACTS_DIR = os.path.join(STATE, "chatelaine")
BRIEF_DIR = os.path.join(STATE, "briefings")
FIELDS = ("id", "what", "where", "raised", "next", "who", "line", "state")
NEED = ("id", "what", "where", "raised", "next", "who", "state")
BLOCK = re.compile(r"^```item[ \t]*\n(.*?)^```[ \t]*$", re.M | re.S)
STATE_RE = re.compile(r"(open|done|dropped|kept until (\d{4}-\d\d-\d\d))(?:\b.*)?$")
OLD_DAYS = 7
RULE_MORNING, RULE_ASKED = "the morning look", "asked to look now"
WORK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "work.py")


# ------------------------------------------------------------------ the page of open items
def read_page():
    try:
        return open(PAGE, encoding="utf-8").read()
    except OSError:
        return ""


def parse_block(body):
    d, key = {}, None
    for ln in body.splitlines():
        m = re.match(r"([a-z]+):[ \t]?(.*)$", ln)
        if m and m.group(1) in FIELDS:
            key = m.group(1); d[key] = m.group(2).rstrip()
        elif key and (ln.startswith("  ") or not ln.strip()):
            d[key] = (d[key] + "\n" + ln[2:].rstrip()) if ln.strip() else d[key] + "\n"
        elif ln.strip():
            d.setdefault("_bad", []).append(ln.strip()[:80])
    return {k: (v.strip() if isinstance(v, str) else v) for k, v in d.items()}


def items(text=None):
    """The items of the page, in the order written; each a dict of the fields, with `_span` (where it stands in the text)."""
    text = read_page() if text is None else text
    return [dict(parse_block(m.group(1)), _span=m.span()) for m in BLOCK.finditer(text)]


def raised_date(it):
    m = re.search(r"(\d{4}-\d\d-\d\d)", it.get("raised") or "")
    try:
        return dt.date.fromisoformat(m.group(1)) if m else None
    except ValueError:
        return None


def age_days(it, today=None):
    d = raised_date(it)
    return None if d is None else ((today or dt.date.today()) - d).days


def state_of(it, today=None):
    """(state word, date until which it is kept or None): open, done, dropped, kept; a keep whose date has come is open again."""
    m = STATE_RE.match((it.get("state") or "").strip())
    if not m:
        return "open", None
    if m.group(1).startswith("kept"):
        until = dt.date.fromisoformat(m.group(2))
        return ("kept", until) if until > (today or dt.date.today()) else ("open", until)
    return m.group(1), None


def is_old(it, today=None):
    a = age_days(it, today)
    return state_of(it, today)[0] == "open" and a is not None and a > OLD_DAYS


def problems(text=None):
    """What is not in the fixed form, one sentence each."""
    text = read_page() if text is None else text
    out, ids = [], set()
    if "```item" not in text:
        return ["the page has no item in the fixed form (a fenced block that starts with ```item)"]
    for k, it in enumerate(items(text), 1):
        name = it.get("id") or f"item {k}"
        for f in NEED:
            if not it.get(f):
                out.append(f"{name}: the field \"{f}\" is missing or empty")
        if it.get("id") in ids:
            out.append(f"{name}: the id is used twice")
        ids.add(it.get("id"))
        if it.get("who") and it["who"] not in ("owner", "agent"):
            out.append(f"{name}: who is \"{it['who']}\"; it must be owner or agent")
        if it.get("state") and not STATE_RE.match(it["state"]):
            out.append(f"{name}: state is \"{it['state']}\"; it must be open, done, dropped or \"kept until YYYY-MM-DD\"")
        if it.get("raised") and not raised_date(it) and "unknown" not in it["raised"]:
            out.append(f"{name}: raised must hold a date YYYY-MM-DD (or \"about YYYY-MM-DD\", or \"unknown\")")
        for b in it.get("_bad", []):
            out.append(f"{name}: a line that is not `key: value` and does not continue one (two spaces first): {b}")
    if re.search(r"^```(?!item)", text, re.M) and len(re.findall(r"^```", text, re.M)) != 2 * len(items(text)):
        out.append("a fenced block that is not an item, or one that is not closed")
    return out


def set_state(id_, state, note=None):
    """Write a new state into one item of the page (the owner's choice on the page of old items). Returns an error in words or None."""
    text = read_page()
    for it in items(text):
        if it.get("id") == id_:
            a, b = it["_span"]
            block = text[a:b]
            block = re.sub(r"^state:.*$", "state: " + state, block, count=1, flags=re.M) if re.search(r"^state:", block, re.M) else block.replace("\n```", f"\nstate: {state}\n```", 1)
            if note:
                block = re.sub(r"^(next:.*(?:\n  .*)*)$", lambda m: m.group(1) + "\n  " + note, block, count=1, flags=re.M)
            cast.write_atomic(PAGE, text[:a] + block + text[b:])
            return None
    return f"There is no item {id_} on the page."


def item_add(what, where, next_, who="agent", line=""):
    """Add an open item to the page, after the last item (the owner's request from a button of the Lab, for an agent to
    do). Returns its id."""
    text = read_page()
    its = items(text)
    n = 1 + max([int(m.group(1)) for it in its for m in [re.fullmatch(r"oi-(\d+)", str(it.get("id") or ""))] if m] or [0])
    one = lambda v: " ".join(str(v or "").split())  # noqa: E731
    block = (f"```item\nid: oi-{n}\nwhat: {one(what)}\nwhere: {one(where)}\nraised: {dt.date.today()}\nnext: {one(next_)}\nwho: {who}\nline: {one(line)}\nstate: open\n```")
    if its:
        b = its[-1]["_span"][1]
        text = text[:b] + "\n\n" + block + text[b:]
    else:
        text = text.rstrip("\n") + "\n\n" + block + "\n"
    cast.write_atomic(PAGE, text)
    return f"oi-{n}"


# ------------------------------------------------------------------ the state of the day
def load():
    try:
        d = json.load(open(FILE, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def change(fn):
    import fcntl
    os.makedirs(STATE, exist_ok=True)
    with open(FILE + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        d = load()
        out = fn(d)
        cast.write_atomic(FILE, json.dumps(d, indent=1, ensure_ascii=False) + "\n")
    return out


def times():
    """(morning, evening) as (hour, minute), from lab.json."""
    from project import config
    c = config()
    def hm(v, default):
        m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", str(v or ""))
        return (int(m.group(1)), int(m.group(2))) if m else default
    return hm(c.get("chatelaine_morning"), (7, 0)), hm(c.get("chatelaine_evening"), (19, 0))


def today():
    return time.strftime("%Y-%m-%d")


def morning_request(because):
    tools = f"python3 {LABREL}/tools"
    return (f"The Lab started you by a rule ({because}). Read your brief {LABREL}/pages/reviews/briefs/steward.md and do the look it describes, today {eu_date(today())}. "
            f"You may change two things only: {LABREL}/pages/open-items.md and the section \"Needs your attention\" of {LABREL}/pages/index.md; the Lab refuses any other change. "
            f"Before you finish, run `{tools}/chatelaine.py check` and fix what it names. Announce yourself with `{tools}/work.py start \"Open items\" --who steward --note \"...\"` "
            f"and close the entry with `{tools}/work.py done \"Open items\" --who steward --note \"<n> open: <a> for the owner, <b> for agents; <c> older than seven days\"`. "
            "Nobody reads your last message.")


def queue_look(because):
    import rules
    return rules.put("steward", because, "open-items.md", morning_request(because), profile="steward")


# ------------------------------------------------------------------ what the records say
def fmt(t):
    return time.strftime("%H:%M", time.localtime(t)) if t else ""


def day_bounds(day):
    a = time.mktime(time.strptime(day, "%Y-%m-%d"))
    return a, a + 86400


def scored_lines(name):
    """The lines of the Scored section of an experiment page, cut short: the scored bars as the page gives them."""
    sec = experiment.section(experiment.page_text(f"experiments/{name}/index.md") or "", "Scored")
    return [" ".join(ln.split())[:220] for ln in sec.splitlines() if ln.strip()][:8]


def reviewer_runs(a, b):
    reg, out = cast.registry(), []
    for cid, c in reg.items():
        if c.get("kind") != "reviewer":
            continue
        for r in cast.log_read(cid):
            if r.get("ended") and a <= r["ended"] < b and (r.get("ruling") or r.get("status") not in ("done",)):
                out.append(dict(who=c["name"], page=r.get("page"), ruling=r.get("ruling"), status=r.get("status"), reason=(r.get("reason") or r.get("result") or "")[:240], t=r["ended"]))
    return sorted(out, key=lambda r: r["t"])


def experiments_between(a, b):
    import line as lines
    L = {x["id"]: x for x in lines.load()["lines"]}
    out = dict(launched=[], ended=[], scored=[], running=[])
    for name, rec in experiment.load().items():
        if not isinstance(rec, dict):
            continue
        text = experiment.page_text(f"experiments/{name}/index.md") or ""
        pl = lines.page_lines(lines.load(), name, text)
        line = pl.get("line") or (pl.get("proposed") or {}).get("line")
        title = next((ln[2:].strip() for ln in text.splitlines() if ln.startswith("# ")), name)
        base = dict(name=name, title=title, url=f"/experiments/{name}/index.md", line=line, line_title=(L.get(line) or {}).get("title"), line_state=(L.get(line) or {}).get("state"))
        runs = [h.get("launch") for h in rec.get("history") or [] if isinstance(h, dict) and h.get("launch")] + ([rec["launch"]] if rec.get("launch") else [])
        for ln in runs:
            if ln and a <= (ln.get("t") or 0) < b:
                out["launched"].append(dict(base, t=ln["t"], where=ln.get("where"), forced=ln.get("forced"), by=ln.get("by")))
        if rec.get("ended") and a <= rec["ended"] < b:
            ln = rec.get("launch") or {}
            out["ended"].append(dict(base, t=rec["ended"], exit=ln.get("exit"), minutes=round((rec["ended"] - (ln.get("t") or rec["ended"])) / 60), expected=ln.get("minutes")))
        if rec.get("scored") and a <= rec["scored"] < b:
            out["scored"].append(dict(base, t=rec["scored"], bars=scored_lines(name)))
        if rec.get("launch") and not rec.get("ended"):
            ln, est = rec["launch"], rec.get("estimate") or {}
            ends = est.get("ends") if est.get("t", 0) >= ln.get("t", 0) else (ln["t"] + ln["minutes"] * 60 if ln.get("minutes") else None)
            out["running"].append(dict(base, since=ln.get("t"), where=ln.get("where"), ends=ends, ends_words=eu_when(ends, year=False) if ends else "not known"))
    for k in out:
        out[k].sort(key=lambda e: e.get("t") or e.get("since") or 0)
    return out


def waiting_for_owner():
    """What waits for the owner: open waiting entries of the list of work, and experiments that wait for approval."""
    try:
        work = json.load(open(os.path.join(STATE, "work.json"), encoding="utf-8"))
    except (OSError, ValueError):
        work = []
    out = [dict(what=w.get("name"), note=(w.get("note") or "")[:240], since=w.get("started"), link=w.get("link")) for w in work if w.get("status") == "waiting" and w.get("ended") is None]
    for name, rec in experiment.load().items():
        try:
            st = experiment.status(name)
        except Exception:  # noqa: BLE001
            continue
        if st["offer"] and not any(name in (x["what"] or "") for x in out):   # asked only once the Judge ruled "may launch"
            out.append(dict(what=f"Approval: {name}", note="waits for your approval", since=(st["ready"] or {}).get("t"), link=f"/experiments/{name}/index.md"))
    return out


def lines_now():
    import line as lines
    d = lines.load()
    return [dict(id=x["id"], title=x["title"], question=x.get("question"), state=x["state"], url=f"/line/{x['id']}") for x in d["lines"] if x["state"] in ("open", "proposed")]


def open_list():
    out = []
    for it in items():
        s, until = state_of(it)
        if s in ("open", "kept"):
            out.append(dict({k: it.get(k) for k in FIELDS}, age_days=age_days(it), old=is_old(it), kept_until=str(until) if s == "kept" else None))
    return out


def git_lines(*args):
    try:
        r = subprocess.run(["git", "-C", ROOT, *args], capture_output=True, text=True, timeout=30, env=dict(os.environ, GIT_PAGER="cat", LC_ALL="C"))
        return [ln for ln in r.stdout.splitlines() if ln.strip()] if r.returncode == 0 else []
    except (OSError, subprocess.TimeoutExpired):
        return []


def day_facts(day):
    """Everything the records say happened on one day, for the daily log."""
    a, b = day_bounds(day)
    ex = experiments_between(a, b)
    since, until = time.strftime("%Y-%m-%d 00:00", time.localtime(a)), time.strftime("%Y-%m-%d 00:00", time.localtime(b))
    commits = git_lines("log", f"--since={since}", f"--until={until}", "--pretty=%h %s")
    research = tuple(f"{LABREL}/pages/{d}/" for d in ("experiments", "findings", "reviews", "library"))   # pages of the research, not the guide or the briefs
    keep = lambda p: p.startswith(research) and p.endswith(".md") and "/briefs/" not in p  # noqa: E731
    added = sorted({p for p in git_lines("log", f"--since={since}", f"--until={until}", "--diff-filter=A", "--name-only", "--pretty=") if keep(p)})
    for p in git_lines("ls-files", "--others", "--exclude-standard", "--", LABREL + "/pages"):
        try:
            if keep(p) and a <= os.path.getmtime(os.path.join(ROOT, p)) < b:
                added.append(p + " (not committed)")
        except OSError:
            pass
    import line as lines
    d = lines.load()
    confirmed = [dict(title=x["title"], id=x["id"]) for x in d["lines"] if x.get("opened") == day]
    closed = [dict(title=x["title"], id=x["id"]) for x in d["lines"] if x.get("closed") == day]
    chats = []
    adv = os.path.join(STATE, "advisors")
    for f in sorted(os.listdir(adv)) if os.path.isdir(adv) else []:
        try:
            th = json.load(open(os.path.join(adv, f), encoding="utf-8")).get("threads") or []
        except (OSError, ValueError):
            continue
        for t in th:
            if a <= (t.get("updated") or 0) < b:
                chats.append(dict(advisor=(cast.registry().get(f[:-5]) or {}).get("name") or f[:-5], title=t.get("title"), asked_by=t.get("by") or "the owner"))
    try:
        turns = sum(1 for m in json.load(open(os.path.join(STATE, "archmage.json"), encoding="utf-8")).get("chat") or [] if m.get("role") == "you" and a <= (m.get("t") or 0) < b)
    except (OSError, ValueError):
        turns = 0
    facts = dict(day=day, experiments_launched=ex["launched"], runs_ended=ex["ended"], experiments_scored=ex["scored"], still_running=[e for e in ex["running"] if (e.get("since") or 0) < b],
                 rulings=reviewer_runs(a, b), commits=commits, pages_added=added, lines_confirmed=confirmed, lines_closed=closed,
                 advisor_threads=chats, archmage_messages=turns, lines=lines_now())
    facts["something_happened"] = any(facts[k] for k in ("experiments_launched", "runs_ended", "experiments_scored", "rulings", "commits", "pages_added", "lines_confirmed", "lines_closed", "advisor_threads")) or turns > 0
    return facts


def facts_md(f):
    """The facts as a plain Markdown list, which the Writer is given."""
    L = {x["id"]: x["title"] for x in f.get("lines") or []}
    o = [f"# Facts of {eu_date(f['day'])}", "", "Gathered by the Chatelaine from the records of the Lab. Times are local; dates are written 28.11.2026.", ""]
    def sec(title, rows):
        o.append(f"## {title}"); o.extend(rows or ["- none"]); o.append("")
    lt = lambda e: f" (investigation: {e['line_title']})" if e.get("line_title") else " (no investigation)"  # noqa: E731
    sec("Experiments launched", [f"- {fmt(e['t'])} [{e['title']}]({e['url']}){lt(e)}" + (f" on {e['where']}" if e.get("where") else "") + (f"; launched without approval: {e['forced']}" if e.get("forced") else "") for e in f["experiments_launched"]])
    sec("Runs that ended", [f"- {fmt(e['t'])} [{e['title']}]({e['url']}){lt(e)}: after {e['minutes']} min" + (f" (expected {e['expected']:g} min)" if e.get("expected") else "") + (f", start command ended with code {e['exit']}" if e.get("exit") not in (None, 0) else "") for e in f["runs_ended"]])
    sec("Experiments scored", [f"- {fmt(e['t'])} [{e['title']}]({e['url']}){lt(e)}" + "".join(f"\n  - {b}" for b in e["bars"]) for e in f["experiments_scored"]])
    sec("Still running at the end of the day", [f"- [{e['title']}]({e['url']}){lt(e)}, since {fmt(e['since'])}, expected to end {e['ends_words']}" for e in f["still_running"]])
    sec("Rulings of reviewers", [f"- {fmt(r['t'])} {r['who']} on {r['page'] or 'no page'}: " + (r["ruling"] or r["status"]) + (f". {r['reason']}" if r.get("reason") else "") for r in f["rulings"]])
    sec("Commits", [f"- {c}" for c in f["commits"]])
    sec("Pages added", [f"- {p}" for p in f["pages_added"]])
    sec("Investigations confirmed or closed", [f"- confirmed: {x['title']}" for x in f["lines_confirmed"]] + [f"- closed: {x['title']}" for x in f["lines_closed"]])
    sec("Conversations (titles only)", [f"- with {c['advisor']}: {c['title']} (asked by {c['asked_by']})" for c in f["advisor_threads"]] + ([f"- {f['archmage_messages']} messages to the Archmage"] if f["archmage_messages"] else []))
    sec("Investigations open or suggested", [f"- {x['title']} ({ {'proposed': 'suggested'}.get(x['state'], x['state'])}): {x['question']}" for x in f["lines"]])
    return "\n".join(o)


def write_facts(day):
    f = day_facts(day)
    os.makedirs(FACTS_DIR, exist_ok=True)
    jp, mp = os.path.join(FACTS_DIR, f"facts-{day}.json"), os.path.join(FACTS_DIR, f"facts-{day}.md")
    cast.write_atomic(jp, json.dumps(f, indent=1, ensure_ascii=False) + "\n")
    cast.write_atomic(mp, facts_md(f) + "\n")
    return f, jp, mp


# ------------------------------------------------------------------ the daily log
LAB_HEAD = "## Added by the Lab"
LAB_MARK = "<!-- written by the Lab from the facts in state/chatelaine/facts-{day}.md -->"


def write_log(day, writer_cmd=None):
    """The log page of a day, by the Writer from the facts. A page of that day written by hand is kept: the text is put
    under the heading "Added by the Lab" at its end (replacing an earlier such part). Returns (path, words) or raises."""
    f, jp, mp = write_facts(day)
    if not f["something_happened"]:
        return None, "nothing happened on that day, so no log was written"
    path = os.path.join(PAGES, "log", f"{day}.md")
    old = open(path, encoding="utf-8").read() if os.path.exists(path) else None
    long_day = eu_date(day)
    part = old is not None and not old.lstrip().startswith("<!-- written by the Lab")
    task = (f"Write the log page of {long_day} from the facts file, organized by investigation (called a line or question in the facts): one section per investigation that has anything that day (a heading `### <title of the investigation>`), "
            "then a section `### Not in an investigation` when needed, then `### The Lab` for commits, pages and conversations. Each section is a short list of what happened, conclusion first, "
            "with the links the facts give. Only what the facts say; numbers exactly as written there; no file paths beyond those in the facts. "
            "Write dates as 28.11.2026, or 28.11. where the year is clear (day.month, no leading zeros), never 28 November or 2026-11-28 in prose. "
            + ("Do not write a title: the text goes under a heading of the existing page." if part else f"Start with the title `# {long_day}`."))
    os.makedirs(os.path.join(STATE, "drafts"), exist_ok=True)
    out = os.path.join(STATE, "drafts", f"log-{day}.md")
    cmd = writer_cmd or [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "write.py"), task, "--from", os.path.relpath(mp, ROOT), f"{LABREL}/pages/guide/writing.md", "--out", out, "--quiet"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1000, cwd=ROOT, env=dict(os.environ, LAB_DIR=LAB))
    if r.returncode != 0 or not os.path.exists(out):
        raise RuntimeError("the Writer wrote nothing: " + ((r.stderr or r.stdout).strip().splitlines() or ["no message"])[-1][:200])
    text = open(out, encoding="utf-8").read().strip()
    mark = LAB_MARK.format(day=day)
    if part:
        keep = old.split("\n" + LAB_HEAD + "\n", 1)[0].rstrip()
        new = keep + "\n\n" + LAB_HEAD + "\n\n" + mark + "\n\n" + text + "\n"
    else:
        new = mark + "\n" + text + "\n"
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cast.write_atomic(path, new)
    return path, f"{len(text.split())} words, from {os.path.relpath(mp, ROOT)}"


# ------------------------------------------------------------------ the morning briefing
BRIEFING_TASK = """Write this morning's briefing for the owner of the project, in Markdown, from the facts below and
nothing else. The form, exactly:

1. One sentence that says what matters most this morning.
2. For each investigation in the facts that has anything to say (open ones first, then suggested ones, marked
   "(suggested)"; in the facts an investigation is called a "line" or a question, and its state "open" means confirmed, "proposed" suggested), a heading `### <title of the investigation>` and one short paragraph: what ended or was scored since the last
   briefing (with the scored bars as the facts give them: holds, fails or not decidable, with the number), what runs
   and when it ends, what is open. Link the experiment pages with the links in the facts.
3. Things that belong to no investigation go under `### Not in an investigation`, in the same way.
4. `### Needs you`: a list of what waits for the owner, each with its link.
5. `### Can wait`: a short list of the rest, including open items older than seven days, which are put to the owner
   on the page [Old open items](/open-items/old).

Plain words, American English, no strong words, the conclusion first. Numbers exactly as in the facts. Dates are
written 28.11.2026, or 28.11. where the year is clear, with a time 28.11., 15:27 (day.month, no leading zeros); never
28 November or 2026-11-28. Do not write file paths. Do not invent anything; if a section has nothing, leave it out."""


def briefing_facts():
    """The facts of the briefing: since the last briefing (or the last 24 hours)."""
    d = load()
    last = (d.get("briefing") or {}).get("t") or time.time() - 86400
    now = time.time()
    ex = experiments_between(last, now)
    return dict(today=eu_date(today()), since=eu_when(last), lines=lines_now(), open_items=open_list(),
                ended=ex["ended"], scored=ex["scored"], launched=ex["launched"], running=ex["running"], rulings=reviewer_runs(last, now), waits_for_owner=waiting_for_owner())


def briefing_plain(f, why):
    """The briefing as a plain list, when the Herald cannot be reached."""
    L = {x["id"]: x for x in f["lines"]}
    o = [f"*The Herald could not write the briefing ({why}), so this is a plain list of the records since {f['since']}.*", ""]
    groups = {}
    for k in ("scored", "ended", "running"):
        for e in f[k]:
            groups.setdefault(e.get("line") if e.get("line") in L else None, []).append((k, e))
    for it in f["open_items"]:
        groups.setdefault(it.get("line") if it.get("line") in L else None, []).append(("item", it))
    order = [x["id"] for x in f["lines"] if x["state"] == "open"] + [x["id"] for x in f["lines"] if x["state"] == "proposed"] + [None]
    for lid in order:
        rows = groups.get(lid)
        if not rows:
            continue
        o.append(f"### {L[lid]['title']}" + (" (suggested)" if L[lid]["state"] == "proposed" else "") if lid else "### Not in an investigation")
        for k, e in rows:
            if k == "scored":
                o.append(f"- Scored: [{e['title']}]({e['url']})" + "".join(f"\n  - {b}" for b in e["bars"]))
            elif k == "ended":
                o.append(f"- Ended: [{e['title']}]({e['url']}) after {e['minutes']} min" + (f", code {e['exit']}" if e.get("exit") not in (None, 0) else ""))
            elif k == "running":
                o.append(f"- Running: [{e['title']}]({e['url']}), expected to end {e['ends_words']}")
            elif not e.get("old"):
                o.append(f"- Open: {e['what'].splitlines()[0][:160]} (next: {(e.get('next') or '').splitlines()[0][:120]})")
        o.append("")
    o.append("### Needs you")
    o += [f"- [{w['what']}]({w['link']}): {w['note']}" if w.get("link") else f"- {w['what']}: {w['note']}" for w in f["waits_for_owner"]] or ["- nothing"]
    old = [it for it in f["open_items"] if it.get("old")]
    o += ["", "### Can wait"] + [f"- {len(old)} open items are older than seven days: [Old open items](/open-items/old)."] if old else []
    if f["rulings"]:
        o += ["", "### Rulings since " + f["since"]] + [f"- {r['who']} on {r['page'] or 'no page'}: {r['ruling'] or r['status']}" for r in f["rulings"]]
    return "\n".join(o)


def write_briefing(plain=False):
    """Write today's briefing. The Herald (the model of her family in cast.json, her brief and the page of what matters)
    writes it; when that cannot be used, a plain list is written instead and says so. Returns (path, by)."""
    f = briefing_facts()
    os.makedirs(BRIEF_DIR, exist_ok=True)
    day = today()
    cast.write_atomic(os.path.join(BRIEF_DIR, f"{day}-facts.json"), json.dumps(f, indent=1, ensure_ascii=False) + "\n")
    her = cast.registry().get("herald") or {}
    s = her.get("settings") or {}
    why = "it was asked for as a plain list" if plain else cast.family_problem(her.get("family"))
    text, by = None, "plain"
    if not why:
        brief = open(os.path.join(PAGES, "guide", "briefs", "herald.md"), encoding="utf-8").read() if os.path.exists(os.path.join(PAGES, "guide", "briefs", "herald.md")) else ""
        try:
            matters = open(os.path.join(PAGES, "guide", "what-matters.md"), encoding="utf-8").read()
        except OSError:
            matters = "(no page)"
        prompt = brief + "\n\nTheir own statement of what matters, which you follow:\n\n" + matters + "\n\n" + BRIEFING_TASK + "\n\nThe facts (JSON):\n" + json.dumps(f, indent=1, ensure_ascii=False)
        fd, out = tempfile.mkstemp(suffix=".md"); os.close(fd)
        t0, r, a = time.time(), None, None
        try:
            if her.get("family") == "claude":
                a = cast.claude_json(prompt, None, s.get("model"), s.get("effort"), read=True, timeout=600)
                text, why = a["answer"], ("she gave no answer: " + a["error"]) if a["error"] else None
            else:
                r = subprocess.run(["codex", "exec", "-s", "read-only", "--ephemeral", "--color", "never", "--json", "-C", ROOT, *cast.codex_args("herald"), "-o", out, prompt],
                                   capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
                text = open(out, encoding="utf-8").read().strip() or None
                if not text:
                    why = "she gave no answer: " + cast.codex_error(r.stdout, r.stderr)
        except subprocess.TimeoutExpired:
            why = "she did not answer within ten minutes"
        finally:
            os.remove(out)
            try:
                tin, tout = (a["tokens_in"], a["tokens_out"]) if a else cast.codex_usage(r.stdout if r else "")
                cast.log_put(cast.record(run=cast.new_run(), who="herald", name="Morning briefing", asked=f"the briefing of {eu_date(day)}", started=t0, ended=time.time(),
                                         status="done" if text else "failed", result="written" if text else (why or "no text"), model=a["model"] if a else cast.codex_model("herald"), tokens_in=tin, tokens_out=tout))
            except Exception:  # noqa: BLE001
                pass
        by = "herald" if text else "plain"
    if not text:
        text = briefing_plain(f, why)
    path = os.path.join(BRIEF_DIR, f"{day}.md")
    cast.write_atomic(path, text + "\n")
    change(lambda d: d.update(briefing=dict(day=day, t=time.time(), by=by, why=why if by == "plain" else None)))
    return path, by


def briefings():
    """The dates of the briefings kept, newest first."""
    return sorted((f[:-3] for f in os.listdir(BRIEF_DIR) if re.fullmatch(r"\d{4}-\d\d-\d\d\.md", f)), reverse=True) if os.path.isdir(BRIEF_DIR) else []


# ------------------------------------------------------------------ the batch of old items, once a day
def old_batch(day=None):
    """The items open for more than seven days, as one batch for the day (made once, at the first call of the day)."""
    day = day or today()
    d = load()
    b = d.get("old") or {}
    if b.get("day") == day:
        return b
    ids = [it["id"] for it in items() if is_old(it)]
    b = dict(day=day, ids=ids, choices={}, t=time.time())
    change(lambda dd: dd.update(old=b))
    return b


def old_choice(id_, act, until=None):
    """The owner's choice on one old item: now, drop or keep. Returns (error, text for the Archmage or None)."""
    it = next((x for x in items() if x.get("id") == id_), None)
    if not it:
        return f"There is no item {id_} on the page.", None
    msg = None
    if act == "drop":
        err = set_state(id_, "dropped", note=f"Dropped by the owner on {eu_date(today())}.")
    elif act == "keep":
        try:
            when = dt.date.fromisoformat(str(until or ""))
        except ValueError:
            return "Give the date to look again as YYYY-MM-DD.", None
        if when <= dt.date.today():
            return "The date to look again must be after today.", None
        err = set_state(id_, f"kept until {when}")
    elif act == "now":
        err = None
        msg = (f"From the open-items page: the owner chose \"do it now\" for item {id_}, open since {it.get('raised')}.\n\n"
               f"What it is: {it.get('what')}\n\nWhere it was raised: {it.get('where')}\n\nThe smallest next step: {it.get('next')}\n\n"
               f"Do it as you would any request of the owner. When it is done, the Chatelaine marks it done at her next look (the page is {LABREL}/pages/open-items.md).")
    else:
        return "The choice must be now, drop or keep.", None
    if err:
        return err, None
    change(lambda d: (d.setdefault("old", {}).setdefault("choices", {}).__setitem__(id_, dict(act=act, until=until, t=time.time()))))
    return None, msg


def skip_today():
    day = today()
    change(lambda d: d.update(morning=dict(day=day, t=time.time(), note="marked done without running"), briefing=dict(day=day, t=(d.get("briefing") or {}).get("t") or time.time(), by="skipped", why="marked done without running"),
                              evening=dict(day=day, t=time.time(), note="marked done without running"), old=dict(day=day, ids=[], choices={}, t=time.time(), note="marked done without running")))


def main():
    ap = argparse.ArgumentParser(description="The Chatelaine's page of open items, her daily looks, the briefing and the daily log. See the top of this file.")
    ap.add_argument("verb", choices=["check", "list", "ask", "facts", "briefing", "log", "skip-today"])
    ap.add_argument("--old", action="store_true")
    ap.add_argument("--day", default=None)
    ap.add_argument("--plain", action="store_true")
    a = ap.parse_args()
    if a.verb == "check":
        p = problems()
        print("\n".join(p) if p else f"{len(items())} items, all in the fixed form.")
        sys.exit(1 if p else 0)
    if a.verb == "list":
        for it in items():
            if a.old and not is_old(it):
                continue
            s, _ = state_of(it)
            print(f"{it.get('id')}  [{it.get('state')}]  {it.get('who')}  {age_days(it) if age_days(it) is not None else '?'} days  line {it.get('line') or '-'}  {(it.get('what') or '').splitlines()[0][:100]}")
        return
    if a.verb == "ask":
        q = queue_look(RULE_ASKED)
        print("The Chatelaine is queued: she looks within a few minutes." if q else "She is already waiting to look.")
        return
    if a.verb == "facts":
        f, jp, mp = write_facts(a.day or today())
        print(open(mp, encoding="utf-8").read()); print(f"(kept in {os.path.relpath(jp, ROOT)} and {os.path.relpath(mp, ROOT)})")
        return
    if a.verb == "briefing":
        p, by = write_briefing(plain=a.plain)
        print(f"Briefing written by {'the Herald' if by == 'herald' else 'the program, as a plain list'}: {os.path.relpath(p, ROOT)}")
        return
    if a.verb == "log":
        p, words = write_log(a.day or today())
        print(f"{os.path.relpath(p, ROOT)}: {words}" if p else words)
        return
    if a.verb == "skip-today":
        skip_today(); print(f"Today's morning look, briefing, old-items batch and evening log are marked done ({eu_date(today())}).")


if __name__ == "__main__":
    main()
