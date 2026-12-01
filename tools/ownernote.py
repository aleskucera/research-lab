"""The note for the owner that closes a review: three short lines and a level.

    verdict   at most 6 words, plain: "Let it finish."
    effect    one sentence, at most 25 words and at most 2 numbers: what was found, and whether the result or the
              conclusion of the experiment is affected
    todo      at most 15 words, or exactly "Nothing."
    level     fine    nothing found, or what was found is settled and nothing is left to do
              next    the result stands; something should be done differently in later runs
              result  a point bears on a result or a conclusion and is still open: nothing on the page, in a later
                      experiment or in the open items has settled it
              A level is revisited when its point is settled (the side store and log records alike):
                  python3 tools/ownernote.py level <run id> <fine|next|result> [--todo "..."]

A speed or resources note about a flag on the card of a family of scripts (pages/cards/<family>.json) may carry that
flag's id, or a list of ids, as `flag` (`work.py done ... --flag block-chain-timing-5`), so that the page can point
"Left to do" at it.

A reviewer gives it with `work.py done ... --verdict "..." --effect "..." --todo "..." --level next`; it is kept on the
log record as `owner_note`. Notes written afterwards for older records live in <Lab folder>/state/notes/review-notes.json,
keyed by the run id of the record; a note on the record itself comes first. The experiment page shows the note in its
block "Steps and reviews" and falls back to the reason when there is none.

    python3 tools/ownernote.py check '{"verdict": "...", "effect": "...", "todo": "...", "level": "next"}'
"""
import json
import os
import re
import sys

LEVELS = {"fine": "fine", "next": "for next time", "result": "touches the result"}   # level: the tag shown in the block
FIELDS = ("verdict", "effect", "todo", "level")
LIMITS = {"verdict": 6, "effect": 25, "todo": 15}   # words
MAX_NUMBERS = 2   # in the effect sentence
NOTHING = "Nothing."

FLAG_ID = re.compile(r"[a-z0-9][a-z0-9-]*-\d+")   # the id of a flag on a card: <family>-<n>
NUM = re.compile(r"(?<![\w.])[-−+]?\d+(?:[.,:]\d+)*%?")   # 0.013, 1 400, 12:35 and 28.11.2026 count as one number each
LABEL = re.compile(r"\b(?:[A-Z]{1,2}\d+[a-z]?|[A-Z]\([a-z0-9]\)|[a-z]+\d+[a-z]*)\b")   # G2, E4, K(c), cellcut4
ISO_DATE = re.compile(r"\b20\d\d-\d\d-\d\d\b")
FIRST_PERSON = re.compile(r"\b(?:I|we|We|our|Our|us|my|My|me)\b")
RECORD_WORDS = re.compile(r"\b(?:flag(?:s|ged)?|a return|returned|holds? the launch|ruling|ruled)\b", re.I)
CODE_LINE = re.compile(r"\b(?:line|lines|l\.)\s*\d+|\.py:\d+|\w+\.py\b")


def words(s):
    return len(str(s or "").split())


def numbers(s):
    return NUM.findall(str(s or ""))


def problems(note):
    """What is wrong with a note, as messages that say what to shorten or change; empty when it may be kept."""
    if not isinstance(note, dict):
        return ["The note is not a set of fields verdict, effect, todo and level."]
    out = []
    for k in FIELDS:
        if not str(note.get(k) or "").strip():
            out.append(f"--{k} is missing.")
    lv = str(note.get("level") or "")
    if lv and lv not in LEVELS:
        out.append(f"--level is one of {', '.join(LEVELS)}, not {lv!r}.")
    for k, lim in LIMITS.items():
        n = words(note.get(k))
        if n > lim:
            out.append(f"--{k} has {n} words; at most {lim}. Shorten it by {n - lim}.")
    nn = numbers(note.get("effect"))
    if len(nn) > MAX_NUMBERS:
        out.append(f"--effect has {len(nn)} numbers ({', '.join(nn)}); at most {MAX_NUMBERS}. Keep the one or two that carry the finding.")
    if len(numbers(note.get("verdict"))) > 1:
        out.append("--verdict holds more than one number; say it in words.")
    fl = note.get("flag")
    if fl is not None and not (isinstance(fl, str) and FLAG_ID.fullmatch(fl) or isinstance(fl, list) and fl and all(isinstance(x, str) and FLAG_ID.fullmatch(x) for x in fl)):
        out.append("--flag is the id of a flag on a card, as block-chain-timing-5.")
    todo = str(note.get("todo") or "").strip()
    if todo.lower().rstrip(".") == "nothing" and todo != NOTHING:
        out.append(f"--todo: write exactly {NOTHING!r} when nothing is left to do.")
    for k in ("verdict", "effect", "todo"):
        s = str(note.get(k) or "")
        for pat, msg in ((LABEL, "a label a newcomer would not know ({m}); say what it is in words"),
                         (ISO_DATE, "a date written as {m}; write it as 28.11.2026"),
                         (FIRST_PERSON, "first person ({m}); write without it"),
                         (RECORD_WORDS, "a word of the record ({m}); say what it means for the result instead"),
                         (CODE_LINE, "a file or code line ({m}); leave it to the report")):
            m = pat.search(s)
            if m:
                out.append(f"--{k} has " + msg.format(m=repr(m.group(0))) + ".")
    return out


def make(verdict, effect, todo, level, flag=None):
    """A note from its four parts (and the ids of flags it is about, if any), stripped; check it with problems()."""
    n = {"verdict": " ".join(str(verdict or "").split()), "effect": " ".join(str(effect or "").split()),
         "todo": " ".join(str(todo or "").split()), "level": str(level or "").strip()}
    if flag:
        n["flag"] = flag[0] if len(flag) == 1 else list(flag)
    return n


def side_path(state):
    return os.path.join(state, "notes", "review-notes.json")


_cache = {}


def side(state):
    """The notes written afterwards for older records: {run id: note}. Read again when the file changes."""
    p = side_path(state)
    try:
        t = os.path.getmtime(p)
    except OSError:
        return {}
    if _cache.get(p, (None,))[0] != t:
        try:
            d = json.load(open(p, encoding="utf-8"))
            d = d.get("notes", d) if isinstance(d, dict) else {}
        except (OSError, ValueError):
            d = {}
        _cache[p] = (t, {k: v for k, v in d.items() if isinstance(v, dict) and not problems(v)})
    return _cache[p][1]


def of(rec, state):
    """The owner note of a log record: its own, else the one written afterwards, else None."""
    if not rec:
        return None
    n = rec.get("owner_note")
    if isinstance(n, dict) and not problems(n):
        return n
    return side(state).get(str(rec.get("run") or "")) or None


def set_level(run, level, todo=None):
    """Change the level (and the todo, if given) of the note of a run, on its log record or in the side store.
    Returns (where, new note); exits with a message when there is no such note or the new note breaks a limit."""
    from project import STATE   # only here: the app imports this module without needing a Lab folder named
    import cast

    def changed(n):
        n = dict(n, level=level)
        if todo is not None:
            n["todo"] = " ".join(todo.split())
        p = problems(n)
        if p:
            sys.exit("\n".join(p))
        return n

    logs = sorted(f[:-6] for f in os.listdir(cast.LOG_DIR) if re.fullmatch(r"[a-z]+\.jsonl", f)) if os.path.isdir(cast.LOG_DIR) else []
    for cid in logs:
        for r in cast.log_read(cid):
            if r.get("run") == run and isinstance(r.get("owner_note"), dict):
                new = changed(r["owner_note"])
                cast.log_change(cid, run, lambda old: dict(old, owner_note=new))
                return f"the log record of {cid}", new
    p = side_path(STATE)
    try:
        d = json.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    notes = d.get("notes", d) if isinstance(d, dict) else {}
    if run in notes:
        notes[run] = changed(notes[run])
        cast.write_atomic(p, json.dumps(d, indent=1, ensure_ascii=False) + "\n")
        return "the side store", notes[run]
    sys.exit(f"No note for the owner has the run id {run!r}.")


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "check":
        p = problems(json.loads(sys.argv[2]))
        print("\n".join(p) if p else "The note may be kept.")
        sys.exit(1 if p else 0)
    if len(sys.argv) >= 2 and sys.argv[1] == "level":
        import argparse
        ap = argparse.ArgumentParser(prog="ownernote.py level", description="Change the level of a note for the owner when its point is settled or reopened.")
        ap.add_argument("run", help="the run id of the review record")
        ap.add_argument("level", choices=list(LEVELS))
        ap.add_argument("--todo", default=None, help=f"a new todo, at most {LIMITS['todo']} words, or {NOTHING!r}")
        a = ap.parse_args(sys.argv[2:])
        where, n = set_level(a.run, a.level, a.todo)
        print(f"{a.run}: level {n['level']} ({LEVELS[n['level']]}), todo {n['todo']!r}; written to {where}.")
        sys.exit(0)
    print(__doc__)
