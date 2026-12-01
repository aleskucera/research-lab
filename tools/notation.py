"""Change sets for the notation page: the Arithmancer prepares a whole change, the owner agrees to it with one click.

    python <Lab folder>/tools/notation.py draft [--name <word>]
        copy the notation page as it is now to <Lab folder>/state/drafts/notation/<word>.md and print the path;
        edit that copy (Read, Edit, Write) into the page as it should be.
    python <Lab folder>/tools/notation.py propose --from <draft> --why "<reason for the owner>" [--title "<short name>"]
                                              [--rename '<old latex>' '<new latex>'] [--no-auto-rename] [--no-pages] [--keep]
        check the draft, compare it with the page and store it as a change set that waits for the owner; prints its link.
    python <Lab folder>/tools/notation.py check --from <draft> [--rename ...] [--no-pages]
        the same check and comparison, printed, nothing stored.
    python <Lab folder>/tools/notation.py list
    python <Lab folder>/tools/notation.py show <id>

A change set is the whole notation page as it should be (any edit: a line added, a meaning changed, a symbol renamed,
a line removed, lines reordered, a heading added), with the reason, the hash of the page it was made from, and the
replacements in other pages that a rename brings. The draft must be a Markdown file under <Lab folder>/state/drafts/
(the Arithmancer may write only <Lab folder>/state/drafts/notation/). It must still be a notation page: a title, tables
of four columns (symbol | meaning | how it is written, as `latex` | where it was settled), every line with a symbol, a
meaning and its latex, no two lines with the same latex, and formulas whose brackets close.

A line whose latex changes is a rename. The tool pairs a removed line and an added line as a rename when their meanings
are much alike (say --no-auto-rename to stop that, or --rename to name a pair). For a rename, the formulas \\( \\), \\[ \\]
and $$ $$ of the pages under pages/ that use the old latex get the new one, applied together with the change. Only an
exact, whole use is replaced: not inside another symbol of the notation page (P inside \\hat P), not under an accent
or font command, not as part of a longer word or command. Listed and not changed, for the owner to see: uses in the
Bars and Setup sections of experiment pages (the Lab fingerprints them for an approval), in code, in the Library, in
files outside the pages (the report), the doubtful ones, and every use of a removed symbol. --no-pages changes the
notation page only.

Nothing is written to the notation page by this tool. The Lab applies a change set when the owner presses Agree on
its page (/notation/change/<id>), all of it or nothing, and keeps a copy of every file it changed so that Undo can put
them back. A second proposal of the same author replaces a waiting one (that one is logged as withdrawn) unless
--keep is given. Every change set is kept in <Lab folder>/state/notation/<id>.json and listed on /notation/log.
"""
import argparse
import difflib
import fcntl
import glob
import hashlib
import json
import os
import re
import sys
import time

import cast
from project import LAB, LABREL, PAGES, ROOT, STATE

REL = "guide/notation.md"
NOTATION = os.path.join(PAGES, REL)
DIR = os.path.join(STATE, "notation")
DRAFTS = os.path.join(STATE, "drafts")
OWN_DRAFTS = os.path.join(DRAFTS, "notation")
HEAD = "| Symbol | Meaning | How it is written | Where it was settled |\n|---|---|---|---|"
MATH = re.compile(r"\\\((.+?)\\\)|\\\[(.+?)\\\]|\$\$(.+?)\$\$", re.S)
CODE = re.compile(r"^(```|~~~).*?^\1[ \t]*$|`[^`\n]+`", re.S | re.M)
# A command before an occurrence that makes it part of another symbol: the use is listed, not replaced.
MODIFIERS = {"hat", "widehat", "tilde", "widetilde", "bar", "overline", "underline", "vec", "dot", "ddot", "check", "breve", "acute", "grave", "mathring",
             "mathrm", "mathbf", "mathcal", "mathbb", "mathsf", "mathit", "mathfrak", "boldsymbol", "bm", "operatorname", "overrightarrow", "text", "textrm"}
STATES = {"waiting": "waits for the owner", "agreed": "agreed and applied", "declined": "declined", "withdrawn": "withdrawn", "outdated": "out of date"}


def sha(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


def read(path):
    try:
        return open(path, encoding="utf-8").read()
    except OSError:
        return None


# ------------------------------------------------------------------ reading a notation page
def cells_of(line):
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|") and len(s) > 1):
        return None
    return [c.strip() for c in re.split(r"(?<!\\)\|", s[1:-1])]


def balanced(text):
    """None when the brackets of the formulas in a text close, else what is wrong."""
    if text.count("\\(") != text.count("\\)"):
        return "\\( and \\) do not pair"
    if text.count("\\[") != text.count("\\]"):
        return "\\[ and \\] do not pair"
    for m in MATH.finditer(text):
        f = next(g for g in m.groups() if g is not None)
        why = braces(f)
        if why:
            return why + " in " + m.group(0)[:60]
    return None


def braces(f):
    flat = f.replace("\\{", "").replace("\\}", "")
    depth = 0
    for ch in flat:
        depth += {"{": 1, "}": -1}.get(ch, 0)
        if depth < 0:
            return "a } closes nothing"
    if depth:
        return "a { is not closed"
    if len(re.findall(r"\\left\b", f)) != len(re.findall(r"\\right\b", f)):
        return "\\left and \\right do not pair"
    return None


def parse(text):
    """The page as a list of items in order and what is wrong with it.
    items: dict(kind="row", latex, symbol, meaning, note, line) or dict(kind="text", text, line) (also table heads).
    Returns dict(items, rows, problems, warnings)."""
    lines, items, problems, warnings = (text or "").split("\n"), [], [], []
    i, in_table = 0, False
    while i < len(lines):
        ln = lines[i]
        c = cells_of(ln)
        if c is None:
            in_table = False
            items.append(dict(kind="text", text=ln, line=i + 1))
            i += 1
            continue
        nxt = cells_of(lines[i + 1]) if i + 1 < len(lines) else None
        if not in_table and nxt and all(re.fullmatch(r":?-{3,}:?", x) for x in nxt):   # the head of a table
            if len(c) != 4:
                problems.append(f"line {i + 1}: a table has {len(c)} columns; a notation table has four (symbol, meaning, how it is written, where it was settled)")
            elif [x.lower() for x in c] != [x.lower() for x in cells_of(HEAD.split("\n")[0])]:
                warnings.append(f"line {i + 1}: the head of the table is not the usual one ({' | '.join(cells_of(HEAD.split(chr(10))[0]))})")
            items.append(dict(kind="text", text=ln, line=i + 1, head=True)); items.append(dict(kind="text", text=lines[i + 1], line=i + 2, head=True))
            in_table, i = True, i + 2
            continue
        if not in_table:
            problems.append(f"line {i + 1}: a table line outside a table (a table starts with its head and a line |---|---|---|---|)")
            items.append(dict(kind="text", text=ln, line=i + 1)); i += 1
            continue
        if len(c) != 4 or len(ln.strip().strip("|").split(" | ")) != 4:
            problems.append(f"line {i + 1}: {len(c)} cells where four are needed (a | inside a cell must be written \\vert)")
            items.append(dict(kind="text", text=ln, line=i + 1)); i += 1
            continue
        m = re.fullmatch(r"`([^`]+)`", c[2])
        if not m:
            problems.append(f"line {i + 1}: the third cell must be the latex in backticks, as `\\mu_k`")
        elif not c[0]:
            problems.append(f"line {i + 1}: the symbol cell is empty")
        elif not c[1]:
            problems.append(f"line {i + 1}: the meaning is empty")
        else:
            latex = " ".join(m.group(1).split())
            for cell, name in ((c[0], "symbol"), (c[1], "meaning"), (c[3], "note")):
                why = balanced(cell)
                if why:
                    problems.append(f"line {i + 1}, {name}: {why}")
            why = braces(latex)
            if why:
                problems.append(f"line {i + 1}, latex: {why}")
            if "\\(" + latex + "\\)" not in c[0].replace("\\( ", "\\(").replace(" \\)", "\\)") and latex not in c[0]:
                warnings.append(f"line {i + 1}: the symbol cell does not show the latex {latex}")
            items.append(dict(kind="row", latex=latex, symbol=c[0], meaning=c[1], note=c[3], line=i + 1, raw=ln))
            i += 1
            continue
        items.append(dict(kind="text", text=ln, line=i + 1)); i += 1
    rows = [x for x in items if x["kind"] == "row"]
    seen = {}
    for r in rows:
        if r["latex"] in seen:
            problems.append(f"lines {seen[r['latex']]} and {r['line']}: the same latex {r['latex']} twice")
        seen.setdefault(r["latex"], r["line"])
    if not any(x["kind"] == "text" and x["text"].startswith("# ") for x in items):
        problems.append("the page has no title (a first line starting with '# ')")
    if not any(x.get("head") for x in items):
        problems.append("the page has no table")
    return dict(items=items, rows=rows, problems=problems, warnings=warnings)


# ------------------------------------------------------------------ comparing two versions
def words_alike(a, b):
    return difflib.SequenceMatcher(None, a.lower().split(), b.lower().split()).ratio()


def compare(old_text, new_text, renames=(), auto=True):
    """The lines of the new page set against the old: entries in the order of the new page, removed lines placed after
    the line that came before them. entry: dict(kind=same|changed|added|removed|renamed, old, new, fields, moved, section).
    Also the renames used [(old latex, new latex, how)] and the lines of text around the tables that changed."""
    o, n = parse(old_text), parse(new_text)
    om, nm = {r["latex"]: r for r in o["rows"]}, {r["latex"]: r for r in n["rows"]}
    gone, new = [k for k in om if k not in nm], [k for k in nm if k not in om]
    pairs = []
    for a, b in renames:
        a, b = " ".join(a.split()), " ".join(b.split())
        if a in gone and b in new:
            pairs.append((a, b, "named")); gone.remove(a); new.remove(b)
    if auto:
        cand = sorted(((words_alike(om[a]["meaning"], nm[b]["meaning"]), a, b) for a in gone for b in new), reverse=True)
        for s, a, b in cand:
            if s >= 0.6 and a in gone and b in new:
                pairs.append((a, b, f"meanings {round(100 * s)}% alike")); gone.remove(a); new.remove(b)
    to_new = {a: b for a, b, _ in pairs}
    # moved: lines kept whose order changed (outside the longest run kept in order)
    old_order = [to_new.get(r["latex"], r["latex"]) for r in o["rows"] if to_new.get(r["latex"], r["latex"]) in nm]
    new_order = [r["latex"] for r in n["rows"] if r["latex"] in set(old_order)]
    sm = difflib.SequenceMatcher(None, old_order, new_order, autojunk=False)
    in_order = {x for blk in sm.get_matching_blocks() for x in new_order[blk.b:blk.b + blk.size]}
    from_old = {b: a for a, b in to_new.items()}
    entries, section = [], ""
    for it in n["items"]:
        if it["kind"] == "text":
            if re.match(r"#{2,6} ", it["text"]):
                section = it["text"].lstrip("#").strip()
                entries.append(dict(kind="section", title=section))
            continue
        k = it["latex"]
        ok = om.get(from_old.get(k, k))
        if ok is None:
            e = dict(kind="added", old=None, new=it)
        else:
            fields = [f for f in ("symbol", "meaning", "note") if ok[f] != it[f]]
            e = dict(kind="renamed" if k in from_old else ("changed" if fields else "same"), old=ok, new=it, fields=fields)
        e.update(moved=ok is not None and k not in in_order, section=section)
        entries.append(e)
    # removed lines, after the kept line that came before them in the old page
    for r in o["rows"]:
        if r["latex"] in gone:
            prev = [x for x in o["rows"] if x["line"] < r["line"]]
            at = 0
            for p in reversed(prev):
                key = to_new.get(p["latex"], p["latex"])
                idx = next((j for j, e in enumerate(entries) if e.get("new") and e["new"]["latex"] == key), None)
                if idx is not None:
                    at = idx + 1
                    break
                idx = next((j for j, e in enumerate(entries) if e["kind"] == "removed" and e["old"]["latex"] == p["latex"]), None)
                if idx is not None:
                    at = idx + 1
                    break
            else:
                at = next((j for j, e in enumerate(entries) if e["kind"] != "section"), len(entries))
            entries.insert(at, dict(kind="removed", old=r, new=None, fields=[], moved=False, section=""))
    o_text = [x["text"] for x in o["items"] if x["kind"] == "text"]
    n_text = [x["text"] for x in n["items"] if x["kind"] == "text"]
    text_diff = [ln for ln in difflib.unified_diff(o_text, n_text, lineterm="", n=1)][2:]
    count = lambda kind: sum(1 for e in entries if e["kind"] == kind)  # noqa: E731
    counts = dict(added=count("added"), changed=count("changed"), removed=count("removed"), renamed=count("renamed"), same=count("same"),
                  moved=sum(1 for e in entries if e.get("moved")), text=sum(1 for ln in text_diff if ln[:1] in "+-" and ln[1:].strip()))
    return dict(entries=entries, renames=pairs, text_diff=text_diff, counts=counts, old=o, new=n)


# ------------------------------------------------------------------ the pages that use a renamed or removed symbol
def occurrences(f, old, others):
    """Each use of the latex `old` in the formula f: (start, end, verdict), verdict "clean", "doubt: <why>"; uses that
    belong to another symbol of the notation page (others: their latex) are left out."""
    covered = []
    for o in others:
        if o != old and old in o:
            j = f.find(o)
            while j >= 0:
                covered.append((j, j + len(o))); j = f.find(o, j + 1)
    out, i = [], f.find(old)
    while i >= 0:
        j = i + len(old)
        if any(a <= i and j <= b for a, b in covered):
            i = f.find(old, i + 1); continue
        before, after = f[:i], f[j:]
        if old[0].isalnum() and before[-1:].isalnum() or before.endswith("\\") or (old[-1].isalpha() and after[:1].isalpha()):
            i = f.find(old, i + 1); continue   # part of a longer word or command
        m = re.search(r"\\([A-Za-z]+)\s*\{?\s*$", before)
        if m and m.group(1) in MODIFIERS:
            out.append((i, j, f"doubt: under \\{m.group(1)}, which may make it another symbol"))
        elif after[:1] == "'":
            out.append((i, j, "doubt: with a prime after it, which may make it another symbol"))
        else:
            out.append((i, j, "clean"))
        i = f.find(old, j)
    return out


def zones(rel, text):
    """The parts of a page whose uses are listed and not replaced: [(start, end, why)]."""
    z = [(m.start(), m.end(), "in code") for m in CODE.finditer(text)]
    if rel.startswith("experiments/"):
        for head in ("Bars", "Setup"):   # as tools/experiment.py section() finds them
            for m in re.finditer(rf"^## +{head}\b[^\n]*\n(.*?)(?=^## |\Z)", text, re.S | re.M):
                z.append((m.start(), m.end(), f"in the {head} section, which the approval of an experiment fingerprints"))
    if rel.startswith("library/"):
        z.append((0, len(text), "in the Library, where it may quote a cited work"))
    return z


def line_at(text, pos, width=None):
    """(number of the line, the line) at a position; with width, the part of a long line around the position, cut
    outside formulas and marked with … where it was cut."""
    a = text.rfind("\n", 0, pos) + 1
    b = text.find("\n", pos)
    line = text[a:b if b >= 0 else len(text)]
    ln = text.count("\n", 0, pos) + 1
    if not width or len(line) <= width:
        return ln, line
    col = pos - a
    s, e = max(0, col - width // 2), min(len(line), col + width // 2)
    for m in MATH.finditer(line):   # never cut inside a formula
        if m.start() < s < m.end():
            s = m.start()
        if m.start() < e < m.end():
            e = m.end()
    while s > 0 and not line[s - 1].isspace():
        s -= 1
    while e < len(line) and not line[e].isspace():
        e += 1
    return ln, ("… " if s > 0 else "") + line[s:e].strip() + (" …" if e < len(line) else "")


def short(line, width=360):
    line = line.strip()
    return line if len(line) <= width else line[:width] + " …"


def outside_files():
    """Files outside the pages that may use a symbol: the report's .tex files and the .tex files lab.json watches."""
    import project
    cfg = project.config()
    pats = [os.path.join(ROOT, cfg["report_dir"], "**", "*.tex")] if cfg.get("report_dir") else [os.path.join(ROOT, d, "**", "*.tex") for d in ("docs/report", "report", "paper")]
    pats += [os.path.join(ROOT, w["glob"]) for w in cfg.get("watch") or [] if str(w.get("glob", "")).endswith(".tex")]
    out = set()
    for p in pats:
        out.update(x for x in glob.glob(p, recursive=True) if os.path.isfile(x))
    return sorted(out)


def scan(renames, removed, others, pages=True):
    """The replacements a change brings to other pages, and the uses listed and not changed.
    renames: [(old, new)]; removed: [old]; others: every latex of the two versions of the notation page.
    Returns (changes [{rel, sha, reps: [{line, before, after}], new_text}], listed [{where, line, text, why}])."""
    changes, listed = [], []
    if not pages or not (renames or removed):
        return changes, listed
    todo = [(a, b) for a, b in renames] + [(a, None) for a in removed]
    for root, _, files in os.walk(PAGES):
        for fn in sorted(files):
            if not fn.endswith(".md"):
                continue
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, PAGES).replace(os.sep, "/")
            if rel == REL:
                continue
            text = read(full)
            if not text or not any(a in text for a, _ in todo):
                continue
            z = zones(rel, text)
            edits = []   # (start, end, new)
            for m in MATH.finditer(text):
                g = next(k for k in (1, 2, 3) if m.group(k) is not None)
                f, base = m.group(g), m.start(g)
                for old, new in todo:
                    for i, j, verdict in occurrences(f, old, others):
                        pos = base + i
                        where = next((w for a, b, w in z if a <= pos < b), None)
                        ln, line = line_at(text, pos, 320)
                        if where:
                            listed.append(dict(where=f"{LABREL}/pages/{rel}", rel=rel, line=ln, text=line, old=old, why=where))
                        elif new is None:
                            listed.append(dict(where=f"{LABREL}/pages/{rel}", rel=rel, line=ln, text=line, old=old, why="uses a symbol that this change removes"))
                        elif verdict != "clean":
                            listed.append(dict(where=f"{LABREL}/pages/{rel}", rel=rel, line=ln, text=line, old=old, why=verdict[7:]))
                        else:
                            edits.append((pos, pos + len(old), new, old))
            # uses in code outside formulas are listed too
            for a, b, why in z:
                if why != "in code":
                    continue
                seg = text[a:b]
                if MATH.search(seg):
                    continue   # already seen as a formula
                for old, _ in todo:
                    for i, _j, _v in occurrences(seg, old, others):
                        ln, line = line_at(text, a + i, 320)
                        listed.append(dict(where=f"{LABREL}/pages/{rel}", rel=rel, line=ln, text=line, old=old, why="in code"))
            if edits:
                edits.sort()
                new_text, last, reps = [], 0, {}
                for s, e, new, old in edits:
                    new_text.append(text[last:s] + new); last = e
                new_text = "".join(new_text) + text[last:]
                # one row per changed line, before and after
                shift = 0
                for s, e, new, old in edits:
                    ln, before = line_at(text, s)
                    reps.setdefault(ln, dict(line=ln, before=before, n=0, old=old, new=new))["n"] += 1
                    shift += len(new) - len(old)
                after_lines = new_text.split("\n")
                rows = []
                for ln, r in sorted(reps.items()):
                    # the same line in the new text: lines do not move, since no replacement holds a line break
                    rows.append(dict(line=ln, before=r["before"][:6000], after=after_lines[ln - 1][:6000], n=r["n"], old=r["old"], new=r["new"]))
                changes.append(dict(rel=rel, sha=sha(text), reps=rows, n=len(edits), new_text=new_text))
    for full in outside_files():
        text = read(full) or ""
        rel = os.path.relpath(full, ROOT).replace(os.sep, "/")
        for old, new in todo:
            for i, _j, _v in occurrences(text, old, others):
                ln, line = line_at(text, i, 320)
                listed.append(dict(where=rel, rel=None, line=ln, text=line, old=old, why="outside the Lab's pages: change it by hand"))
    return changes, listed


# ------------------------------------------------------------------ the store: one file per change set
def path_of(cid):
    if not re.fullmatch(r"[a-z0-9-]{6,40}", cid or ""):
        return None
    return os.path.join(DIR, cid + ".json")


def load(cid):
    p = path_of(cid)
    try:
        return json.load(open(p, encoding="utf-8")) if p else None
    except (OSError, ValueError):
        return None


def all_sets():
    out = []
    if os.path.isdir(DIR):
        for fn in os.listdir(DIR):
            if fn.endswith(".json"):
                r = load(fn[:-5])
                if r:
                    out.append(r)
    return sorted(out, key=lambda r: -(r.get("t") or 0))


class locked:
    def __enter__(self):
        os.makedirs(DIR, exist_ok=True)
        self.f = open(os.path.join(DIR, "lock"), "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        self.f.close()


def save(rec):
    cast.write_atomic(path_of(rec["id"]), json.dumps(rec, indent=1, ensure_ascii=False) + "\n")


def change(cid, fn):
    """Apply fn(record) under the lock and write it back; fn's value is passed on."""
    with locked():
        rec = load(cid)
        if rec is None:
            return None
        out = fn(rec)
        save(rec)
    return out


def new_id():
    return time.strftime("%Y%m%d-%H%M") + "-" + cast.new_run()[:4]


def summary(rec):
    """The counts of a stored change set in plain words: '2 lines added, 1 changed; 14 replacements in 6 pages; 3 places listed but not changed'."""
    c = rec.get("counts") or {}
    parts = [f"{c[k]} line{'s' if c[k] != 1 else ''} {w}" if i == 0 else f"{c[k]} {w}" for i, (k, w) in enumerate((k, w) for k, w in (("added", "added"), ("changed", "changed"),
             ("renamed", "renamed"), ("removed", "removed"), ("moved", "moved")) if c.get(k))]
    head = ", ".join(parts) if parts else "no line changed"
    if c.get("text"):
        head += f"; {c['text']} line{'s' if c['text'] != 1 else ''} of text around the tables"
    tail = []
    if c.get("reps"):
        tail.append(f"{c['reps']} replacement{'s' if c['reps'] != 1 else ''} in {c['rep_pages']} page{'s' if c['rep_pages'] != 1 else ''}")
    if c.get("listed"):
        tail.append(f"{c['listed']} place{'s' if c['listed'] != 1 else ''} listed but not changed")
    return "; ".join([head] + tail)


def build(base_text, text, renames=(), auto=True, pages=True):
    """Everything a change set holds that is computed: (record fields, problems, warnings)."""
    p = parse(text)
    if p["problems"]:
        return None, p["problems"], p["warnings"]
    cmp_ = compare(base_text, text, renames, auto)
    c = cmp_["counts"]
    if not any(c[k] for k in ("added", "changed", "removed", "renamed", "moved", "text")):
        return None, ["the draft is the same as the notation page: there is nothing to change"], p["warnings"]
    others = sorted({r["latex"] for r in cmp_["old"]["rows"]} | {r["latex"] for r in cmp_["new"]["rows"]}, key=len)
    removed = [e["old"]["latex"] for e in cmp_["entries"] if e["kind"] == "removed"]
    changes, listed = scan([(a, b) for a, b, _ in cmp_["renames"]], removed, others, pages)
    c = dict(c, reps=sum(x["n"] for x in changes), rep_pages=len(changes), listed=len(listed))
    return dict(renames=[[a, b, how] for a, b, how in cmp_["renames"]], pages=changes, listed=listed, counts=c, with_pages=bool(pages)), [], p["warnings"]


def who_now(by=None):
    """Who proposes: the advisor of the run (LAB_ADVISOR), else --by, else someone at a terminal."""
    adv = os.environ.get("LAB_ADVISOR")
    if adv:
        return adv
    return by or "terminal"


def store(base_text, text, why, title, who, sets, thread=None, keep=False, kind="set", decided=None):
    """Write a new change set (and withdraw the waiting one of the same author unless keep). Returns the record."""
    rec = dict(id=new_id(), kind=kind, t=time.time(), who=who, title=title, why=why, base_hash=sha(base_text), base_text=base_text, proposed_text=text,
               state="waiting", thread=thread, replaced=None, decided=decided, applied=None, undone=None, notes=[], **sets)
    with locked():
        if not keep and kind == "set":
            for r in all_sets():
                if r.get("state") == "waiting" and r.get("who") == who and r.get("kind", "set") == "set":
                    r.update(state="withdrawn", decided=dict(t=time.time(), how="withdrawn", why=f"replaced by the change set {rec['id']}"))
                    save(r)
                    rec["replaced"] = r["id"]
        save(rec)
    return rec


# ------------------------------------------------------------------ applying (the Lab, on the owner's Agree) and undoing
def apply(cid, seen=None, now=None):
    """Write the new notation page and the pages' replacements, all of it or nothing. seen(full path): the Lab takes
    the change as its own (the watch rule's watch_seen). Returns dict(ok=True) or dict(error=..., outdated=bool)."""
    with locked():
        rec = load(cid)
        if rec is None:
            return dict(error="There is no such change set.")
        if rec.get("state") != "waiting":
            return dict(error=f"This change set is {STATES.get(rec.get('state'), rec.get('state'))}; only a waiting one can be agreed to.")
        live = read(NOTATION)
        stale = []
        if sha(live) != rec["base_hash"]:
            stale.append(f"{LABREL}/pages/{REL}")
        for pg in rec.get("pages") or []:
            if sha(read(os.path.join(PAGES, pg["rel"]))) != pg["sha"]:
                stale.append(f"{LABREL}/pages/{pg['rel']}")
        if stale:
            rec.update(state="outdated", decided=dict(t=now or time.time(), how="outdated", why="changed since the change set was made: " + ", ".join(stale)))
            save(rec)
            return dict(error="Nothing was applied: " + ", ".join(stale) + " changed since the change set was made. Ask her to make it again on the page as it is now.", outdated=True)
        writes = [(NOTATION, live, rec["proposed_text"])] + [(os.path.join(PAGES, pg["rel"]), read(os.path.join(PAGES, pg["rel"])), pg["new_text"]) for pg in rec.get("pages") or []]
        import tempfile
        done, tmps = [], []
        try:
            for full, _old, new in writes:   # everything is written beside its file first; then each is put in place
                fd, tmp = tempfile.mkstemp(dir=os.path.dirname(full))
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(new)
                tmps.append(tmp)
            for (full, old, _new), tmp in zip(writes, tmps):
                os.replace(tmp, full); done.append((full, old))
        except Exception as e:  # noqa: BLE001  put back what was replaced, so it is all or nothing
            for full, old in done:
                cast.write_atomic(full, old)
            for tmp in tmps:
                if os.path.exists(tmp):
                    os.remove(tmp)
            return dict(error=f"Nothing was applied: {e!r}")
        t = now or time.time()
        rec.update(state="agreed", decided=dict(t=t, how="agreed"),
                   applied=dict(t=t, backups={os.path.relpath(full, PAGES).replace(os.sep, "/"): old for full, old, _ in writes},
                                after={os.path.relpath(full, PAGES).replace(os.sep, "/"): sha(new) for full, _, new in writes}))
        save(rec)
    for full, _, _ in writes:
        if seen:
            try:
                seen(full)
            except Exception:  # noqa: BLE001
                pass
    return dict(ok=True)


def undo_refusal(rec):
    """None when Undo may put the files back, else why not (in words)."""
    a = (rec or {}).get("applied")
    if not a:
        return "nothing of this change set was applied"
    if rec.get("undone"):
        return "it was already undone"
    moved = [rel for rel, h in a["after"].items() if sha(read(os.path.join(PAGES, rel))) != h]
    if moved:
        return "these files changed after it was applied, so putting the old text back would lose that: " + ", ".join(f"{LABREL}/pages/{r}" for r in moved)
    return None


def undo(cid, seen=None, now=None):
    with locked():
        rec = load(cid)
        why = undo_refusal(rec) if rec else "there is no such change set"
        if why:
            return dict(error="Not undone: " + why + ".")
        for rel, old in rec["applied"]["backups"].items():
            cast.write_atomic(os.path.join(PAGES, rel), old)
        rec["undone"] = dict(t=now or time.time())
        save(rec)
    for rel in rec["applied"]["backups"]:
        if seen:
            try:
                seen(os.path.join(PAGES, rel))
            except Exception:  # noqa: BLE001
                pass
    return dict(ok=True)


def log_adopt(before, after, latex, thread_title, thread=None):
    """The owner pressed Adopt on one proposed line in a chat and the Lab wrote it: kept as a change set of one line,
    agreed at once, so that the log is complete and Undo works for it too."""
    if before == after:
        return None
    sets, _, _ = build(before, after, auto=False, pages=False)
    if sets is None:
        sets = dict(renames=[], pages=[], listed=[], counts=dict(added=0, changed=0, removed=0, renamed=0, moved=0, text=0, reps=0, rep_pages=0, listed=0), with_pages=False)
    t = time.time()
    rec = store(before, after, f"One line proposed in the thread “{thread_title}” and adopted with the Adopt button of the chat.", f"Adopted line {latex}", "proof", sets, thread=thread,
                keep=True, kind="adopt", decided=dict(t=t, how="agreed", why="adopted from the chat"))
    def put(r):
        r.update(state="agreed", applied=dict(t=t, backups={REL: before}, after={REL: sha(after)}))
    change(rec["id"], put)
    return rec["id"]


def last_touch():
    """{latex: (the agreed change set that last added, changed or renamed that line, which of the three)}, from the log, for the notation page."""
    out = {}
    for r in sorted(all_sets(), key=lambda r: r.get("t") or 0):
        if r.get("state") != "agreed" or r.get("undone"):
            continue
        cmp_ = compare(r.get("base_text") or "", r.get("proposed_text") or "", [(a, b) for a, b, *_ in r.get("renames") or []], auto=False)
        for e in cmp_["entries"]:
            if e["kind"] in ("added", "changed", "renamed"):
                out[e["new"]["latex"]] = (r, e["kind"])
            elif e["kind"] == "removed":
                out.pop(e["old"]["latex"], None)
    return out


# ------------------------------------------------------------------ the command line
def read_draft(path):
    if path == "-":
        return sys.stdin.read()
    full = os.path.realpath(path if os.path.isabs(path) else os.path.join(os.getcwd(), path))
    if not full.startswith(os.path.realpath(DRAFTS) + os.sep) or not full.endswith(".md"):
        sys.exit(f"Not recorded: the draft must be a .md file under {LABREL}/state/drafts/ (yours: {LABREL}/state/drafts/notation/). Make one with: notation.py draft")
    text = read(full)
    if text is None:
        sys.exit(f"Not recorded: {path} cannot be read.")
    if len(text) > 400_000:
        sys.exit("Not recorded: the draft is larger than 400 kB.")
    return text


def port():
    try:
        return json.load(open(os.path.join(STATE, "server.json"), encoding="utf-8")).get("port") or 8000
    except (OSError, ValueError):
        return 8000


def print_sets(base, sets, warnings):
    print(summary(dict(counts=sets["counts"])) + ".")
    for a, b, how in sets["renames"]:
        print(f"  rename: {a}  ->  {b}  ({how})")
    for pg in sets["pages"]:
        print(f"  {pg['n']} replacement{'s' if pg['n'] != 1 else ''} in {LABREL}/pages/{pg['rel']}")
    for x in sets["listed"][:40]:
        print(f"  listed, not changed: {x['where']}:{x['line']}  ({x['why']})")
    if len(sets["listed"]) > 40:
        print(f"  ... and {len(sets['listed']) - 40} more listed")
    for w in warnings:
        print("  note: " + w)


def cmd_draft(a):
    name = re.sub(r"[^a-z0-9-]+", "-", (a.name or time.strftime("%Y-%m-%d") + "-change").lower()).strip("-") or "change"
    os.makedirs(OWN_DRAFTS, exist_ok=True)
    full = os.path.join(OWN_DRAFTS, name + ".md")
    cast.write_atomic(full, read(NOTATION) or "# Notation\n\n" + HEAD + "\n")
    print(f"The notation page as it is now is copied to {LABREL}/state/drafts/notation/{name}.md. Edit that file into the page as it should be, then run:\n"
          f"    python3 {LABREL}/tools/notation.py propose --from {LABREL}/state/drafts/notation/{name}.md --why \"<one or two sentences for the owner>\" --title \"<short name>\"")


def cmd_check(a, store_it=False):
    text = read_draft(a.src)
    base = read(NOTATION) or ""
    sets, problems, warnings = build(base, text, [tuple(x) for x in a.rename or []], not a.no_auto_rename, not a.no_pages)
    if problems:
        sys.exit("Not recorded: the draft is not a well-formed notation page or changes nothing:\n" + "\n".join("  - " + p for p in problems))
    if not store_it:
        print("The draft is a well-formed notation page (nothing stored).")
        print_sets(base, sets, warnings)
        return
    why = " ".join((a.why or "").split())
    if not why:
        sys.exit("Not recorded: --why is needed, one or two sentences for the owner in plain words.")
    title = " ".join((a.title or "").split())[:100] or (why[:60] + ("…" if len(why) > 60 else ""))
    tid, cid = os.environ.get("LAB_THREAD"), os.environ.get("LAB_ADVISOR")
    rec = store(base, text, why[:1200], title, who_now(a.by), sets, thread=dict(cid=cid, tid=tid) if tid and cid else None, keep=a.keep)
    rec["warnings"] = warnings
    change(rec["id"], lambda r: r.update(warnings=warnings))
    print(f"Stored the change set {rec['id']}, waiting for the owner" + (f" (it replaces {rec['replaced']}, now withdrawn)" if rec.get("replaced") else "") + ".")
    print_sets(base, sets, warnings)
    print(f"\nIts page: http://127.0.0.1:{port()}/notation/change/{rec['id']}\nPut this line in your reply, so the owner sees the card:\n    [Notation change: {title}](/notation/change/{rec['id']})")


def cmd_list(_a):
    sets = all_sets()
    if not sets:
        print("No change sets yet.")
    for r in sets:
        print(f"{r['id']}  {('applied, then undone' if r.get('undone') else STATES.get(r['state'], r['state'])):20s}  {r.get('title')}  ({summary(r)})")


def cmd_show(a):
    r = load(a.id)
    if not r:
        sys.exit("There is no such change set.")
    print(f"{r['id']}: {r.get('title')}\n  state: {STATES.get(r['state'], r['state'])}\n  why: {r.get('why')}\n  {summary(r)}")
    for n in r.get("notes") or []:
        print(f"  note from the owner: {n.get('text')}")
    if r.get("decided"):
        print(f"  decided: {r['decided'].get('how')} {r['decided'].get('why') or ''}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Change sets for the notation page. See the top of this file.")
    sub = ap.add_subparsers(dest="verb", required=True)
    d = sub.add_parser("draft"); d.add_argument("--name")
    for v in ("propose", "check"):
        p = sub.add_parser(v)
        p.add_argument("--from", dest="src", required=True)
        p.add_argument("--rename", nargs=2, action="append", metavar=("OLD", "NEW"))
        p.add_argument("--no-auto-rename", action="store_true")
        p.add_argument("--no-pages", action="store_true")
        if v == "propose":
            p.add_argument("--why"); p.add_argument("--title"); p.add_argument("--keep", action="store_true"); p.add_argument("--by")
    sub.add_parser("list")
    s = sub.add_parser("show"); s.add_argument("id")
    a = ap.parse_args()
    if a.verb == "draft":
        cmd_draft(a)
    elif a.verb in ("propose", "check"):
        cmd_check(a, store_it=a.verb == "propose")
    elif a.verb == "list":
        cmd_list(a)
    else:
        cmd_show(a)
