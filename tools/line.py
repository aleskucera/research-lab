"""Investigations (lines): an investigation is several experiments that lead to a conclusion, with a short name and a
main question. Until 1.12.2026 it was called a "question"; in the code, in lines.json and in this tool's commands it
is still a "line", and "question" in the commands below means the investigation. Used from the project root:

    python3 <Lab folder>/tools/line.py list
    python3 <Lab folder>/tools/line.py propose "<title>" --question "<the question in one or two sentences>" [--findings <findings page>] [--why "<why a new question>"]
    python3 <Lab folder>/tools/line.py assign <experiment folder> <question id> [--also <question id>] [--why "<why it belongs there>"]
    python3 <Lab folder>/tools/line.py close-proposal <question id> "<reason>"
    python3 <Lab folder>/tools/line.py merge <id to keep> <id to fold into it> [--title "<name>"] [--question "<main question>"] [--findings-note "<items>"] --why "<why>"

`merge` folds one suggested investigation into another suggested one: its pages (suggested as main or as second
investigation) move to the one kept, its id is kept as a former id (so /line/<old id> leads to the merged page), and
the merge is recorded on the investigation kept (`merged_from`). Both must still be suggested; the result stays
suggested. Confirmed investigations are merged by the owner in the Lab, not by this tool.

A question is named by its id or its title. Everything this tool records is a suggestion for the owner of the
project: a new question, a page put under a question, a question to close. The owner confirms or declines each on the
question's page in the Lab (/line/<id>); nothing here writes an experiment page. When the owner confirms, the Lab
writes the fixed rows into the page, under its title:

    Line: [<title of the question>](/line/<id>)
    Also: [<title of a second question>](/line/<id>)        (rarely; a page belongs to one main question)

A Hand that writes a new experiment page for an open question writes the `Line:` row itself.

The questions are kept in <Lab folder>/lines.json, which belongs in git: each with its id, title, the question in
full, a state (proposed, open or closed; shown as suggested, open or closed), the findings page that holds its
current answer, and dates; and the suggested assignments of pages that are not yet confirmed. Once confirmed, an
assignment lives in the page's own `Line:` row, and the row is what counts.

An investigation may also have a page written by hand, <Lab folder>/pages/investigations/<id>.md, with its main
question, the conclusion so far and a map of how it narrowed down (form in guide/investigations.md); /line/<id>
then shows that page, with the Lab's record of the investigation folded under it.

The same file is the library the app (app/server.py) uses.
"""
import argparse
import fcntl
import json
import os
import re
import sys
import time

import cast
from project import LAB, LABREL, PAGES, STATE

FILE = os.path.join(LAB, "lines.json")
STATES = ("proposed", "open", "closed")
WORD = {"proposed": "suggested", "open": "open", "closed": "closed"}   # the states as a person reads them
ROW = re.compile(r"^(?P<lead>\W*)(?P<key>Line|Also)\W*?:[ \t]*(?P<val>\S.*)$", re.M)


def today():
    return time.strftime("%Y-%m-%d")


def load():
    try:
        d = json.load(open(FILE, encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    if not isinstance(d, dict):
        d = {}
    d["lines"] = [x for x in d.get("lines") or [] if isinstance(x, dict) and x.get("id")]
    d["proposed"] = {k: v for k, v in (d.get("proposed") or {}).items() if isinstance(v, dict)}
    d.setdefault("declined", [])
    return d


def save(d):
    cast.write_atomic(FILE, json.dumps(d, indent=1, ensure_ascii=False) + "\n")


def change(fn):
    """Apply fn(d) under a lock and write the file back; fn's return value is passed on. The lock file is in state/."""
    os.makedirs(STATE, exist_ok=True)
    with open(os.path.join(STATE, "lines.json.lock"), "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        d = load()
        out = fn(d)
        save(d)
    return out


def slug(title):
    s = re.sub(r"[^a-z0-9]+", "-", str(title).lower()).strip("-")
    s = re.sub(r"^(the|a|an)-", "", s)
    return s[:48].rstrip("-") or "line"


def find(d, ref):
    """The line named by an id, a title (any case), or a link /line/<id>; None if there is none."""
    ref = str(ref or "").strip()
    m = re.search(r"/line/([a-z0-9-]+)", ref)
    if m:
        ref = m.group(1)
    ref = re.sub(r"[*_`\[\]]", "", ref).strip()
    low = ref.lower()
    return next((x for x in d["lines"] if x["id"] == ref), None) or next((x for x in d["lines"] if x["title"].lower() == low), None)


def merged_into(d, ref):
    """The line that an id merged away now lives in (its `former_ids`), or None."""
    ref = str(ref or "").strip()
    return next((x for x in d["lines"] if ref in (x.get("former_ids") or [])), None)


# ------------------------------------------------------------------ the rows of an experiment page
def page_path(name):
    return os.path.join(PAGES, "experiments", name, "index.md")


def experiments():
    """The folder names of the experiment pages, newest first."""
    d = os.path.join(PAGES, "experiments")
    return sorted((n for n in os.listdir(d) if os.path.isfile(page_path(n))), reverse=True) if os.path.isdir(d) else []


def rows_of(text):
    """(the value of the `Line:` row, the value of the `Also:` row) above the first section of a page; None for a row that is not there."""
    head = (text or "").split("\n## ", 1)[0]
    got = {}
    for m in ROW.finditer(head):
        got.setdefault(m.group("key"), m.group("val").strip())
    return got.get("Line"), got.get("Also")


def row_text(key, line):
    return f"{key}: [{line['title']}](/line/{line['id']})"


def write_rows(name, line, also):
    """Write (or remove, for None) the `Line:` and `Also:` rows of an experiment page, under its title and any
    `Repeats:` row. Nothing else of the page changes. Returns True when the page changed."""
    path = page_path(name)
    try:
        text = open(path, encoding="utf-8").read()
    except OSError:
        return False
    head, sep, rest = text.partition("\n## ")
    lines = head.split("\n")
    lines = [ln for ln in lines if not re.match(r"^\W*(Line|Also)\W*?:", ln)]
    out = "\n".join(lines)
    out = re.sub(r"\n{3,}", "\n\n", out)
    new = [row_text("Line", line)] if line else []
    new += [row_text("Also", also)] if also else []
    if new:
        ls = out.split("\n")
        at = next((i for i, ln in enumerate(ls) if ln.startswith("# ")), -1) + 1
        j = at
        while j < len(ls) and (not ls[j].strip() or re.match(r"^\W*Repeats\W*?:", ls[j])):   # after a `Repeats:` row right under the title
            if ls[j].strip():
                at = j + 1
            j += 1
        ls[at:at] = [""] + [x for r in new for x in (r, "")]
        out = re.sub(r"\n{3,}", "\n\n", "\n".join(ls))
    new_text = out + sep + rest
    if new_text == text:
        return False
    cast.write_atomic(path, new_text)
    return True


def page_lines(d, name, text=None):
    """Where a page stands: {line, also} as confirmed in its rows (ids, or None), the raw row values, and its
    proposed assignment if any."""
    if text is None:
        try:
            text = open(page_path(name), encoding="utf-8").read()
        except OSError:
            text = ""
    rl, ra = rows_of(text)
    ln, al = find(d, rl) if rl else None, find(d, ra) if ra else None
    return dict(line=ln["id"] if ln else None, also=al["id"] if al else None, line_row=rl, also_row=ra, proposed=d["proposed"].get(name))


# ------------------------------------------------------------------ what the Archmage (or anyone with the tool) proposes
def propose(title, question, by="archmage", findings=None, why=None, line_id=None):
    title, question = " ".join(str(title).split())[:120], " ".join(str(question or "").split())[:600]
    if not title or not question:
        raise ValueError("A question needs a title and the question itself in one or two sentences (--question).")
    if findings:
        findings = findings.replace(os.sep, "/").lstrip("/")
        for lead in (LABREL + "/pages/", "pages/"):
            findings = findings[len(lead):] if findings.startswith(lead) else findings
        if not os.path.isfile(os.path.join(PAGES, findings)):
            raise ValueError(f"There is no page {findings} under {LABREL}/pages/.")

    def put(d):
        if find(d, title):
            raise ValueError(f"A question called “{title}” exists already: {find(d, title)['id']}.")
        lid = line_id or slug(title)
        base, k = lid, 2
        while any(x["id"] == lid for x in d["lines"]) or merged_into(d, lid):
            lid, k = f"{base}-{k}", k + 1
        x = dict(id=lid, title=title, question=question, state="proposed", findings=findings or None, findings_note=None,
                 created=today(), opened=None, closed=None, proposed_by=by, proposed_t=time.time(), why=why or None, close_proposal=None)
        d["lines"].append(x)
        return x
    return change(put)


def assign(name, line, also=None, by="archmage", why=None):
    """Propose a page for a line (and, rarely, a second one). Stays a proposal until the owner confirms."""
    if not os.path.isfile(page_path(name)):
        raise ValueError(f"No experiment page {LABREL}/pages/experiments/{name}/index.md.")

    def put(d):
        ln, al = find(d, line), find(d, also) if also else None
        if not ln:
            raise ValueError(f"No question {line!r}. `line.py list` prints them; suggest a new one with `line.py propose`.")
        if also and not al:
            raise ValueError(f"No question {also!r}.")
        if al and al["id"] == ln["id"]:
            raise ValueError("The second question is the same as the main question.")
        for x in (ln, al):
            if x and x["state"] == "closed":
                raise ValueError(f"The question “{x['title']}” is closed. A closed question takes no new pages.")
        d["proposed"][name] = dict(line=ln["id"], also=al["id"] if al else None, by=by, t=time.time(), why=why or None)
        return ln, al
    return change(put)


def close_proposal(line, reason, by="archmage"):
    reason = " ".join(str(reason or "").split())[:400]
    if not reason:
        raise ValueError("Give the reason in words.")

    def put(d):
        x = find(d, line)
        if not x:
            raise ValueError(f"No question {line!r}.")
        if x["state"] != "open":
            raise ValueError(f"The question “{x['title']}” is {WORD[x['state']]}; only an open question can be suggested for closing.")
        x["close_proposal"] = dict(by=by, reason=reason, t=time.time())
        return x
    return change(put)


def merge(keep, gone, by="archmage", why=None, title=None, question=None, findings_note=None):
    """Fold the suggested line `gone` into the suggested line `keep`. The suggested pages of `gone` (main or second)
    move to `keep`, a page that would then name `keep` twice keeps it once as its main line. `gone` leaves the list of
    lines; its record, the date and the reason are kept on `keep` under `merged_from`, and its id under `former_ids`.
    A new name, main question or findings note for `keep` may be given. Refused unless both are still suggested."""
    why = " ".join(str(why or "").split())[:400]
    if not why:
        raise ValueError("Give the reason for the merge in one sentence (--why).")

    def put(d):
        a, b = find(d, keep), find(d, gone)
        if not a:
            raise ValueError(f"No investigation {keep!r}.")
        if not b:
            raise ValueError(f"No investigation {gone!r}.")
        if a["id"] == b["id"]:
            raise ValueError("The two investigations are the same.")
        for x in (a, b):
            if x["state"] != "proposed":
                raise ValueError(f"The investigation “{x['title']}” is {WORD[x['state']]}, not only suggested. Merging investigations the owner has "
                                 "confirmed is the owner's decision: the owner does it in the Lab, on their pages (move the pages, then close one).")
        if title:
            t = " ".join(str(title).split())[:120]
            other = find(d, t)
            if other and other["id"] not in (a["id"], b["id"]):
                raise ValueError(f"Another investigation is called “{t}”: {other['id']}.")
        moved = []
        for name, p in d["proposed"].items():
            hit = False
            for k in ("line", "also"):
                if p.get(k) == b["id"]:
                    p[k], hit = a["id"], True
            if p.get("also") and p.get("also") == p.get("line"):
                p["also"] = None
            if not p.get("line") and p.get("also"):
                p["line"], p["also"] = p["also"], None
            if hit:
                moved.append(name)
        rows = []   # pages whose own `Line:` or `Also:` row names `gone` (a Hand writes the row for a suggested line too)
        for name in experiments():
            cur = page_lines(d, name)
            if b["id"] in (cur["line"], cur["also"]):
                rows.append((name, cur))
        rec = {k: b.get(k) for k in ("id", "title", "question", "findings", "findings_note", "created", "proposed_by", "why")}
        rec.update(merged=today(), merged_t=time.time(), merged_by=by, merge_why=why, title_before=a["title"], question_before=a["question"])
        a.setdefault("merged_from", []).append(rec)
        a["former_ids"] = sorted(set(a.get("former_ids") or []) | set(b.get("former_ids") or []) | {b["id"]})
        if title:
            a["title"] = " ".join(str(title).split())[:120]
        if question and " ".join(str(question).split()):
            a["question"] = " ".join(str(question).split())[:600]
        if findings_note is not None:
            a["findings_note"] = " ".join(str(findings_note).split())[:200] or None
        d["lines"].remove(b)
        for name, cur in rows:
            line = a["id"] if cur["line"] == b["id"] else cur["line"]
            also = a["id"] if cur["also"] == b["id"] else cur["also"]
            also = None if also == line else also
            write_rows(name, find(d, line) if line else None, find(d, also) if also else None)
            moved.append(name)
        return a, rec, sorted(set(moved))
    return change(put)


# ------------------------------------------------------------------ what the owner decides (the Lab's server, on a button of the line's page)
def _write_confirmed(d, names):
    """For each page, write the rows of the parts of its proposal whose line is open; drop those parts from the proposal."""
    for name in names:
        p = d["proposed"].get(name)
        if not p:
            continue
        cur = page_lines(d, name)
        line = cur["line"]
        also = cur["also"]
        ok = lambda lid: bool(lid) and (find(d, lid) or {}).get("state") == "open"  # noqa: E731
        if ok(p.get("line")):
            line = p["line"]
            p["line"] = None
            if also == line:
                also = None
        if ok(p.get("also")):
            also = p["also"]
            p["also"] = None
        if also == line:
            also = None
        write_rows(name, find(d, line) if line else None, find(d, also) if also else None)
        if not p.get("line") and not p.get("also"):
            d["proposed"].pop(name, None)


def confirm(lid):
    def put(d):
        x = find(d, lid)
        if not x or x["state"] != "proposed":
            raise ValueError("There is no suggested question of that name.")
        x.update(state="open", opened=today(), confirmed_t=time.time())
        _write_confirmed(d, [n for n, p in d["proposed"].items() if lid in (p.get("line"), p.get("also"))])
        return x
    return change(put)


def decline(lid):
    def put(d):
        x = find(d, lid)
        if not x or x["state"] != "proposed":
            raise ValueError("There is no suggested question of that name.")
        d["lines"].remove(x)
        d["declined"].append(dict(x, declined=today()))
        for name in list(d["proposed"]):
            p = d["proposed"][name]
            for k in ("line", "also"):
                if p.get(k) == lid:
                    p[k] = None
            if not p.get("line") and not p.get("also"):
                d["proposed"].pop(name)
        return x
    return change(put)


def confirm_page(name):
    def put(d):
        if name not in d["proposed"]:
            raise ValueError("Nothing is suggested for that page.")
        _write_confirmed(d, [name])
    return change(put)


def decline_page(name):
    def put(d):
        if d["proposed"].pop(name, None) is None:
            raise ValueError("Nothing is suggested for that page.")
    return change(put)


def set_state(lid, state):
    """Open or close a line (the owner). Closing clears a proposal to close; opening a closed line clears its date."""
    def put(d):
        x = find(d, lid)
        if not x or x["state"] == "proposed":
            raise ValueError("No such open or closed question.")
        if state == "closed":
            x.update(state="closed", closed=today(), close_proposal=None)
        else:
            x.update(state="open", closed=None, close_proposal=None)
        return x
    return change(put)


def keep_open(lid):
    def put(d):
        x = find(d, lid)
        if not x or not x.get("close_proposal"):
            raise ValueError("Nobody suggested closing that question.")
        x["kept_open"] = dict(x["close_proposal"], kept=today())
        x["close_proposal"] = None
        return x
    return change(put)


def rename(lid, title, question=None):
    """A new title (and, if given, question). The rows of the pages that name the line are written again with the new title."""
    title = " ".join(str(title or "").split())[:120]
    if not title:
        raise ValueError("The title is empty.")

    def put(d):
        x = find(d, lid)
        if not x:
            raise ValueError("No such question.")
        other = find(d, title)
        if other and other["id"] != x["id"]:
            raise ValueError("Another question has that title.")
        x["title"] = title
        if question is not None and " ".join(str(question).split()):
            x["question"] = " ".join(str(question).split())[:600]
        for name in experiments():
            cur = page_lines(d, name)
            if x["id"] in (cur["line"], cur["also"]):
                write_rows(name, find(d, cur["line"]) if cur["line"] else None, find(d, cur["also"]) if cur["also"] else None)
        return x
    return change(put)


def move(name, to, also=False):
    """The owner moves a page into another line (main, or as its second line). The page's rows are written at once."""
    def put(d):
        x = find(d, to)
        if not x or x["state"] != "open":
            raise ValueError("Pages can be moved only under an open question.")
        cur = page_lines(d, name)
        line, al = cur["line"], cur["also"]
        if also:
            al = x["id"] if x["id"] != line else None
        else:
            line = x["id"]
            al = None if al == line else al
        p = d["proposed"].get(name)
        if p:
            for k in ("line", "also"):
                if p.get(k) in (line, al):
                    p[k] = None
            if not p.get("line") and not p.get("also"):
                d["proposed"].pop(name)
        if not write_rows(name, find(d, line) if line else None, find(d, al) if al else None) and not os.path.isfile(page_path(name)):
            raise ValueError("No such experiment page.")
        return x
    return change(put)


def unassign(name, which="also"):
    """The owner removes a page's second line (or its main line, which leaves it in no line)."""
    def put(d):
        cur = page_lines(d, name)
        line, al = cur["line"], cur["also"]
        if which == "also":
            al = None
        else:
            line, al = al, None
        write_rows(name, find(d, line) if line else None, None)
    return change(put)


def set_findings(lid, page, note=None):
    page = (page or "").replace(os.sep, "/").lstrip("/")
    if page and not os.path.isfile(os.path.join(PAGES, page)):
        raise ValueError(f"No page {page}.")

    def put(d):
        x = find(d, lid)
        if not x:
            raise ValueError("No such question.")
        x["findings"], x["findings_note"] = page or None, (" ".join(str(note).split())[:200] if note else x.get("findings_note"))
        return x
    return change(put)


def pending():
    """What waits for the owner: (proposed lines, proposed assignments to lines that are open, lines proposed for closing)."""
    d = load()
    lines = [x for x in d["lines"] if x["state"] == "proposed"]
    pages = [n for n, p in d["proposed"].items() if any((find(d, p.get(k)) or {}).get("state") == "open" for k in ("line", "also"))]
    closing = [x for x in d["lines"] if x["state"] == "open" and x.get("close_proposal")]
    return lines, pages, closing


# ------------------------------------------------------------------ the command line
def main():
    ap = argparse.ArgumentParser(description="Suggest investigations (lines: several experiments toward one conclusion), put pages under them, suggest closing one; list them. See the top of this file.")
    ap.add_argument("verb", choices=["list", "propose", "assign", "close-proposal", "merge"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--question", default=None)
    ap.add_argument("--findings", default=None, help="propose: the findings page that holds the question's current answer, under pages/")
    ap.add_argument("--also", default=None, help="assign: a second question, rarely")
    ap.add_argument("--why", default=None, help="propose, assign, merge: one sentence for the owner")
    ap.add_argument("--title", default=None, help="merge: a new name for the investigation kept")
    ap.add_argument("--findings-note", default=None, help="merge: which items of the findings page it holds")
    ap.add_argument("--by", default=None, help="who suggests it; by default the Archmage")
    a = ap.parse_intermixed_args()
    by = a.by if a.by in ("archmage", "you", "worker") else "archmage"
    tool = f"python3 {LABREL}/tools/line.py"
    try:
        if a.verb == "list":
            d = load()
            if not d["lines"]:
                print("No investigations (lines) yet. Suggest one:  " + tool + ' propose "<title>" --question "<the question>"')
            for x in sorted(d["lines"], key=lambda x: (STATES.index(x["state"]), x["title"])):
                names = [n for n in experiments() if x["id"] in (page_lines(d, n)["line"], page_lines(d, n)["also"])]
                prop = [n for n, p in d["proposed"].items() if x["id"] in (p.get("line"), p.get("also"))]
                print(f"{x['id']}  [{WORD[x['state']]}{', suggested for closing' if x.get('close_proposal') else ''}]  {x['title']}\n    {x['question']}"
                      + (f"\n    findings: {x['findings']}" + (f" ({x['findings_note']})" if x.get("findings_note") else "") if x.get("findings") else "")
                      + (f"\n    pages: {', '.join(names)}" if names else "") + (f"\n    suggested pages: {', '.join(prop)}" if prop else ""))
            free = [n for n in experiments() if not page_lines(d, n)["line"] and n not in d["proposed"]]
            if free:
                print("Not in an investigation (line) yet: " + ", ".join(free))
            return
        if a.verb == "propose":
            if not a.args:
                ap.error("give the title of the question")
            x = propose(" ".join(a.args), a.question, by=by, findings=a.findings, why=a.why)
            print(f"Suggested the investigation (line) “{x['title']}” ({x['id']}). The owner confirms or declines it on its page /line/{x['id']}; until then it is shown as a suggestion. "
                  f"Put pages into it with:  {tool} assign <experiment folder> {x['id']}")
            return
        if a.verb == "assign":
            if len(a.args) < 2:
                ap.error("assign <experiment folder> <question id> [--also <question id>]")
            name = a.args[0].strip("/").split("/")[-2] if a.args[0].endswith("index.md") else a.args[0].strip("/").split("/")[-1]
            ln, al = assign(name, " ".join(a.args[1:]), a.also, by=by, why=a.why)
            print(f"Suggested {name} for the investigation (line) “{ln['title']}”" + (f", and for “{al['title']}” as its second investigation" if al else "") + ". The owner confirms it on the investigation's page; "
                  "the Lab then writes the `Line:` row into the experiment page.")
            return
        if a.verb == "close-proposal":
            if len(a.args) < 2:
                ap.error('close-proposal <question id> "<reason>"')
            x = close_proposal(a.args[0], " ".join(a.args[1:]), by=by)
            print(f"Suggested closing the investigation (line) “{x['title']}”. The owner closes it or keeps it open on its page /line/{x['id']}.")
            return
        if a.verb == "merge":
            if len(a.args) != 2:
                ap.error('merge <id to keep> <id to fold into it> [--title "<name>"] [--question "<main question>"] [--findings-note "<items>"] --why "<why>"')
            x, rec, moved = merge(a.args[0], a.args[1], by=by, why=a.why, title=a.title, question=a.question, findings_note=a.findings_note)
            print(f"Merged the suggested investigation “{rec['title']}” ({rec['id']}) into “{x['title']}” ({x['id']}); it stays suggested, and the owner confirms or declines it on /line/{x['id']}. "
                  f"/line/{rec['id']} now leads there. Pages moved: {', '.join(moved) or 'none'}.")
    except ValueError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
