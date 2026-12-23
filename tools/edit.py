"""What the Scribe and the Arithmancer found in a text, recorded for the Lab, which acts on it.

The Lab starts the Scribe or the Arithmancer by a rule with the id of a check in the request (see tools/checks.py).
They do not edit the file. They record each finding with this tool, and when their run has ended the Lab does the
rest: it applies the Scribe's mechanical fixes (or prepares them as a change for the owner, for a file that leaves
the Lab), sends the passages that need judgment to the Writer once, and asks the Scribe for one second look; it asks
the second model (second_model in lab.json) for a second derivation of each equation of a report file; and it writes the report page.

The Scribe:

    python <Lab folder>/tools/edit.py finding <check> --mechanical --rule "<rule>" --old '<exact text>' --new '<its replacement>'
    python <Lab folder>/tools/edit.py finding <check> --judgment --rule "<rule>" --where '<the exact passage>' --aim "<what a rewrite must achieve>"

  mechanical: a British spelling, a word from the list of words not to write, a missing unit, a number format: one
  exact text and its exact replacement. The text must occur exactly once in what the check is about (the whole file,
  or the one section the request names); give a few words more around it when it occurs more than once.
  judgment: an undefined term, the conclusion not first, a guess stated as a measurement, a failed bar described
  softly, a symbol used before it is introduced or against the notation page: the place (whole sentences, exactly
  as they stand, occurring once), the rule, and what a rewrite must achieve.
  In a second look, on the passages the Writer rewrote, add --passage <k> (the number the request gives the passage)
  and quote from the rewrite. A passage that is now fine gets no finding.

The Arithmancer:

    python <Lab folder>/tools/edit.py equation <check> --label "(3)" --written '<the equation as the file has it>' --derived '<your derivation>' --agrees yes|no [--note "..."]
    python <Lab folder>/tools/edit.py symbol <check> --old '<the line as written>' --new '<the line with the symbol as the notation page writes it>' --why "..."

  --written is copied exactly from the file (the Lab finds the equation by it). --agrees says whether your own
  derivation gives the equation as written. A symbol that disagrees with the notation page is recorded as the
  corrected line, which the owner may apply; nothing of hers is applied by the Lab.

Anyone:

    python <Lab folder>/tools/edit.py show <check>

Put a text in single quotes when it has a backslash or a dollar sign. A finding is refused, with the reason, when
the round it would belong to is closed: the Lab gives each text one round with the Writer, and no more.
"""
import argparse
import os
import sys
import time

import checks
from project import ROOT


def fail(msg):
    sys.exit("Not recorded: " + msg)


def open_check(cid, who):
    c = checks.load(cid)
    if c is None:
        fail(f"there is no check {cid}.")
    if c["who"] != who:
        fail(f"check {cid} is not a check of this kind (it belongs to {c['who']}).")
    runner = checks.rule_who()
    if runner and runner != c["who"]:
        fail(f"check {cid} belongs to another reviewer; this run is the {runner}'s.")
    if c.get("round") is None:
        fail(f"check {cid} has no open round. The Lab closed it when the run ended; it gives a text one round with the Writer and asks for one second look, and nothing more.")
    return c


def file_text(c):
    try:
        return open(os.path.join(ROOT, c["target"]), encoding="utf-8").read()
    except OSError:
        fail(f"the file {c['target']} cannot be read.")


def where_words(c):
    return "the file" if (c.get("scope") or "file") == "file" else f"the section “{c['scope']}”"


def finding(a):
    c = open_check(a.check, "editor")
    if a.mechanical == a.judgment:
        fail("say --mechanical or --judgment.")
    if not a.rule:
        fail("name the rule with --rule.")
    rnd = c["round"]
    if a.passage is not None:
        if rnd != 2:
            fail("--passage is only for the second look, on a passage the Writer rewrote.")
        p = next((p for p in c.get("passages") or [] if p.get("k") == a.passage and p.get("rewrite")), None)
        if p is None:
            fail(f"there is no rewritten passage {a.passage} in this check.")
        scope = p["rewrite"]
        place = f"the rewrite of passage {a.passage}"
    else:
        if rnd == 2:
            fail("in the second look every finding names its passage with --passage <k>.")
        text = file_text(c)
        span = checks.scope_of(c, text)
        if span is None:
            fail(f"the file has no section “{c['scope']}”.")
        scope = text[span[0]:span[1]]
        place = where_words(c)
    if a.mechanical:
        if a.old is None or a.new is None:
            fail("a mechanical finding needs --old and --new.")
        if a.old == a.new:
            fail("--old and --new are the same.")
        n = checks.occurrences(scope, a.old)
        if n != 1:
            fail(f"the text given with --old occurs {n} times in {place}, not once. Copy it exactly" + (", with a few words around it" if n > 1 else "") + ".")
        f = dict(kind="mechanical", rule=a.rule, old=a.old, new=a.new)
    else:
        if not a.where or not a.aim:
            fail("a judgment finding needs --where (the exact passage) and --aim (what a rewrite must achieve).")
        n = checks.occurrences(scope, a.where)
        if n != 1:
            fail(f"the passage given with --where occurs {n} times in {place}, not once. Copy whole sentences exactly as they stand.")
        f = dict(kind="judgment", rule=a.rule, where=a.where, aim=a.aim)

    def put(c):
        if c.get("round") != rnd:
            return None
        k = 1 + max((x.get("k", 0) for x in c["findings"]), default=0)
        c["findings"].append(dict(f, k=k, round=rnd, passage=a.passage, t=time.time()))
        return k
    k = checks.change(c["id"], put)
    if k is None:
        fail("the round closed while this was being recorded.")
    print(f"Recorded finding {k} ({f['kind']}) in check {c['id']}.")


def equation(a):
    c = open_check(a.check, "proof")
    if not a.written or not a.derived or a.agrees not in ("yes", "no"):
        fail("an equation needs --written, --derived and --agrees yes|no.")
    text = file_text(c)
    span = checks.scope_of(c, text) or (0, len(text))
    found = " ".join(a.written.split()) in " ".join(text[span[0]:span[1]].split())

    def put(c):
        if c.get("round") is None:
            return None
        k = 1 + max((x.get("k", 0) for x in c.get("equations") or []), default=0)
        c.setdefault("equations", []).append(dict(k=k, label=a.label or str(k), written=a.written, derived=a.derived, agrees=a.agrees == "yes", note=a.note or "", found=found, t=time.time()))
        return k
    k = checks.change(c["id"], put)
    if k is None:
        fail("the round closed while this was being recorded.")
    print(f"Recorded equation {k} in check {c['id']}." + ("" if found else " Note: the equation as given with --written was not found in the file; copy it exactly, or the second derivation cannot find its place."))


def symbol(a):
    c = open_check(a.check, "proof")
    if not a.old or not a.new or not a.why:
        fail("a symbol needs --old, --new and --why.")
    if a.old == a.new:
        fail("--old and --new are the same.")
    n = checks.occurrences(file_text(c), a.old)
    if n != 1:
        fail(f"the line given with --old occurs {n} times in the file, not once. Copy it exactly.")

    def put(c):
        if c.get("round") is None:
            return None
        k = 1 + max((x.get("k", 0) for x in c.get("symbols") or []), default=0)
        c.setdefault("symbols", []).append(dict(k=k, old=a.old, new=a.new, why=a.why, t=time.time()))
        return k
    k = checks.change(c["id"], put)
    if k is None:
        fail("the round closed while this was being recorded.")
    print(f"Recorded the proposed line {k} in check {c['id']}. It is shown to the owner; nothing is changed without them.")


def show(a):
    import json
    c = checks.load(a.check)
    if c is None:
        sys.exit(f"There is no check {a.check}.")
    print(json.dumps(c, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Record what the Scribe or the Arithmancer found in a text. See the top of this file.")
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("finding"); p.add_argument("check")
    p.add_argument("--mechanical", action="store_true"); p.add_argument("--judgment", action="store_true")
    p.add_argument("--rule"); p.add_argument("--old"); p.add_argument("--new"); p.add_argument("--where"); p.add_argument("--aim"); p.add_argument("--passage", type=int)
    p = sub.add_parser("equation"); p.add_argument("check")
    p.add_argument("--label"); p.add_argument("--written"); p.add_argument("--derived"); p.add_argument("--agrees"); p.add_argument("--note")
    p = sub.add_parser("symbol"); p.add_argument("check"); p.add_argument("--old"); p.add_argument("--new"); p.add_argument("--why")
    p = sub.add_parser("show"); p.add_argument("check")
    a = ap.parse_args()
    {"finding": finding, "equation": equation, "symbol": symbol, "show": show}[a.verb](a)
