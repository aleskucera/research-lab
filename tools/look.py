"""What the Painter saw, recorded for the Lab, which acts on it.

The Lab takes the pictures itself (headless Chromium at the owner's screen width, `screen_width` in lab.json, and
for a PDF its pages through pdftoppm), starts the Painter by a rule with the id of a check and the pictures in the
request (see tools/checks.py), and acts on what she records here once her run has ended:

    python <Lab folder>/tools/look.py finding <check> --kind right --picture <name> --region "<x>,<y>,<width>,<height>" --what "<what you see>" [--rule "<rule>"] [--script <path>]
    python <Lab folder>/tools/look.py finding <check> --kind judgment --picture <name> --region "<x>,<y>,<width>,<height>" --what "<one sentence>"
    python <Lab folder>/tools/look.py show <check>

  right:    what has one right answer: text that overlaps, a label or title cut off, text too small or too faint, a
            table wider than the page, a missing picture, raw markup. For a figure made by a script the Lab sends it
            back once to a Hand, with the picture and the script, and asks her to look once more.
  judgment: what needs the owner ("this figure says nothing", a figure that disagrees with its caption or with the
            numbers in the text). It always goes to the owner, with the picture and the sentence.

--picture is the name of one of the pictures the request lists. --region is the box in pixels of that picture,
from its top left corner. --what names what is seen, with the words of the labels as they appear. --script, when
the request does not name the script that makes the figure. In the second look add --of <k>, the number of the
finding of the first look that still fails.
"""
import argparse
import os
import struct
import sys
import time

import checks
from project import ROOT


def fail(msg):
    sys.exit("Not recorded: " + msg)


def png_size(p):
    """(width, height) of a PNG file, or None."""
    try:
        with open(p, "rb") as f:
            head = f.read(24)
        if head[:8] == b"\x89PNG\r\n\x1a\n":
            return struct.unpack(">II", head[16:24])
    except OSError:
        pass
    return None


def finding(a):
    c = checks.load(a.check)
    if c is None or c.get("kind") != "look":
        fail(f"there is no look check {a.check}.")
    runner = checks.rule_who()
    if runner and runner != c["who"]:
        fail(f"check {a.check} belongs to the Painter; this run is the {runner}'s.")
    rnd = c.get("round")
    if rnd is None:
        fail("this check has no open round. The Lab closed it when the run ended; it sends a figure back to a Hand once and asks for one second look, and nothing more.")
    if a.kind not in ("right", "judgment"):
        fail("--kind is right or judgment.")
    pics = {p["name"]: p for p in c.get("pictures") or [] if p.get("round") == rnd}
    if a.picture not in pics:
        fail(f"there is no picture {a.picture!r} in this round. The pictures are: " + ", ".join(sorted(pics)) + ".")
    try:
        x, y, w, h = [int(float(v)) for v in str(a.region or "").replace(" ", "").split(",")]
    except ValueError:
        fail("--region is four numbers: x,y,width,height in pixels of the picture.")
    size = png_size(pics[a.picture]["path"])
    if size and (x < 0 or y < 0 or w <= 0 or h <= 0 or x >= size[0] or y >= size[1]):
        fail(f"the region lies outside the picture, which is {size[0]} by {size[1]} pixels.")
    if not a.what or len(a.what.split()) < 3:
        fail("--what says in words what is seen, with the text of the labels.")
    if a.of is not None:
        if rnd != 2:
            fail("--of is only for the second look.")
        if not any(f.get("k") == a.of and f.get("round") == 1 for f in c["findings"]):
            fail(f"there is no finding {a.of} of the first look.")
    script = a.script
    if script and not os.path.isfile(os.path.join(ROOT, script)):
        fail(f"there is no script {script} (give the path from the top of the project).")

    def put(c):
        if c.get("round") != rnd:
            return None
        k = 1 + max((f.get("k", 0) for f in c["findings"]), default=0)
        c["findings"].append(dict(k=k, round=rnd, kind=a.kind, picture=a.picture, region=[x, y, w, h], what=" ".join(a.what.split())[:600], rule=a.rule or "",
                                  script=script, of=a.of, t=time.time()))
        return k
    k = checks.change(c["id"], put)
    if k is None:
        fail("the round closed while this was being recorded.")
    print(f"Recorded finding {k} ({a.kind}) in check {c['id']}.")


def show(a):
    import json
    c = checks.load(a.check)
    if c is None:
        sys.exit(f"There is no check {a.check}.")
    print(json.dumps(c, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Record what the Painter saw. See the top of this file.")
    sub = ap.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("finding"); p.add_argument("check")
    p.add_argument("--kind"); p.add_argument("--picture"); p.add_argument("--region"); p.add_argument("--what"); p.add_argument("--rule"); p.add_argument("--script")
    p.add_argument("--of", type=int)
    p = sub.add_parser("show"); p.add_argument("check")
    a = ap.parse_args()
    {"finding": finding, "show": show}[a.verb](a)
