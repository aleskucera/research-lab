"""Cards: one per family of similar scripts, and the flags the reviewers leave for the next run of the family.

A card is a page, <Lab folder>/pages/cards/<family>.md, written by the Clockwright and the Vaultwarden: how long the
runs took, where the time goes, what was tried. Beside it lies <family>.json with what a program has to read:

    {"family": "...", "scripts": ["path/of/a/script.py", ...],
     "needs": {"machine": "...", "gpus": 1, "cores": 4, "mem_gb": 8, "minutes": 30, "note": "...", "by": "resources", "t": ...},
     "flags": [{"id": "<family>-1", "state": "open" | "fixed" | "not now", "reason": "...", "by": "speed",
                "what": "...", "seen": "where it was seen", "recognize": "how to recognize it elsewhere, one sentence",
                "saving_min": 15, "share": 0.3, "file": "path/from/the/project/root.py", "function": "name",
                "plain": "what it is, in one plain sentence for the owner (optional)",
                "fix_min": 45,   (optional: what fixing it would cost, in minutes, as the reviewer estimated it)
                "put_off": [{"page": "<experiment folder>", "reason": "...", "t": ...}], "t": ...,
                "decisions": [{"what": "fix" | "put off", "by": "owner", "t": ..., "reason": "...", "item": "oi-31"}]}]}

The json file is written only through experiment.py (`flag add`, `flag <id> fixed|notnow`, `needs`, `family`), so that
it always holds this form. This file is the library behind those verbs:

    open_flags()                  every flag that is not fixed, of all families
    closure(script)               the files of the project a script reads in through Python imports, itself included
    by_code(flag, files, script)  does the script run the flagged function, or is it the flagged file? (exact, by use; see callgraph.py)
    by_code_look(...)             the same, with the flags that are only imported or where the calls cannot be followed
    by_reading(script, flags)     which flags a fast model finds in the script from their "recognize" sentences (one call of the second model, see cast.py)
    saving(flag, minutes)         the minutes a flag would save on a run of that expected length
    request_of(text)              the numbers in a machine request written in words
    more_than_needed(req, needs)  what a request asks for beyond about twice what the card says is needed
"""
import ast
import json
import os
import re
import subprocess
import tempfile
import time

import cast
from project import LABREL, PAGES, ROOT, STATE

DIR = os.path.join(PAGES, "cards")
FAMILY = re.compile(r"[a-z0-9][a-z0-9_-]{0,60}")
STATES = ("open", "fixed", "not now", "to fix")   # "to fix": the owner asked for it to be fixed before the next run of the family
BLOCKS_MIN = 10          # a flag that would save this many minutes on the run blocks its launch
TWICE = 2.0              # a request above this many times the card's need is shown
SKELETON = """# Card: {family}

What is known about runs of this family of similar scripts. The Clockwright and the Vaultwarden read it before each
run and bring it up to date after. The tables of flags, of what the runs need and of the runs themselves are added by
the Lab under this text; they come from `{family}.json` and from the record of the experiments.

## Where the time goes

Not measured yet.

## What was tried

Nothing yet.
"""


def slug(text):
    s = re.sub(r"[^a-z0-9_-]+", "-", str(text or "").lower()).strip("-")[:60]
    return s if FAMILY.fullmatch(s or "") else None


def families():
    return sorted(f[:-5] for f in os.listdir(DIR) if f.endswith(".json") and FAMILY.fullmatch(f[:-5])) if os.path.isdir(DIR) else []


def load(family):
    try:
        d = json.load(open(os.path.join(DIR, family + ".json"), encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    d.setdefault("family", family); d.setdefault("scripts", []); d.setdefault("needs", {}); d.setdefault("flags", [])
    return d


def save(d):
    cast.write_atomic(os.path.join(DIR, d["family"] + ".json"), json.dumps(d, indent=1, ensure_ascii=False) + "\n")
    md = os.path.join(DIR, d["family"] + ".md")
    if not os.path.exists(md):
        cast.write_atomic(md, SKELETON.format(family=d["family"]))


def all_flags():
    return [dict(f, family=fam) for fam in families() for f in load(fam)["flags"]]


def open_flags():
    return [f for f in all_flags() if f.get("state") != "fixed"]


def flag(fid):
    return next((f for f in all_flags() if f.get("id") == fid), None)


def flag_add(family, by, what, seen, recognize, saving_min, share=None, file=None, function=None, fix_min=None, plain=None):
    d = load(family)
    n = 1 + max([int(m.group(1)) for f in d["flags"] for m in [re.search(r"-(\d+)$", f.get("id", ""))] if m] or [0])
    f = dict(id=f"{family}-{n}", state="open", reason=None, by=by, what=what, seen=seen, recognize=recognize, saving_min=saving_min, share=share,
             file=rel(file) if file else None, function=function or None, fix_min=fix_min, plain=plain, put_off=[], t=time.time())
    d["flags"].append(f); save(d)
    return f


def flag_set(fid, state, reason, pages=()):
    """Mark a flag fixed, or put it off for the named experiment pages. Returns the flag, or None when there is none."""
    for fam in families():
        d = load(fam)
        for f in d["flags"]:
            if f.get("id") == fid:
                if state == "fixed":
                    f.update(state="fixed", reason=reason, t_fixed=time.time())
                else:
                    f.update(state="not now", reason=reason)
                    f.setdefault("put_off", []).extend(dict(page=p, reason=reason, t=time.time()) for p in pages)
                save(d)
                return dict(f, family=fam)
    return None


def flag_decide(fid, what, reason, by="owner", item=None):
    """The owner's decision on a flag that was raised to them: "fix" (it must be fixed before the next run of the
    family; the state becomes "to fix") or "put off" (it stays open; it is raised again only by runs after this).
    Returns the flag, or None when there is none."""
    for fam in families():
        d = load(fam)
        for f in d["flags"]:
            if f.get("id") == fid:
                f.setdefault("decisions", []).append(dict(what=what, by=by, t=time.time(), reason=reason or None, item=item))
                if what == "fix":
                    f["state"] = "to fix"
                save(d)
                return dict(f, family=fam)
    return None


def last_decision(f, what=None):
    return next((x for x in reversed(f.get("decisions") or []) if what is None or x.get("what") == what), None)


def flag_edit(fid, changes, by=None):
    """Change fields of a recorded flag (what, seen, recognize, saving_min, share, file, function, fix_min). The earlier values
    are kept in the flag's list "edits". Returns the flag with the names of the fields that changed, or None."""
    for fam in families():
        d = load(fam)
        for f in d["flags"]:
            if f.get("id") == fid:
                was = {k: f.get(k) for k in changes if f.get(k) != changes[k]}
                if was:
                    f.update(changes)
                    f.setdefault("edits", []).append(dict(t=time.time(), by=by, was=was))
                    save(d)
                return dict(f, family=fam, changed=sorted(was))
    return None


def put_off_for(f, name):
    return next((p for p in reversed(f.get("put_off") or []) if p.get("page") == name), None)


def saving(f, minutes=None):
    """The minutes this flag would save on a run expected to take `minutes`: its share of the run when the flag has one
    and the length is known, else the saving per run that was written down."""
    if f.get("share") and minutes:
        return float(f["share"]) * float(minutes)
    return float(f.get("saving_min") or 0)


# ------------------------------------------------------------------ which files a script reads in
def rel(path):
    """A path as written from the top of the project."""
    p = os.path.realpath(os.path.join(ROOT, str(path)))
    return os.path.relpath(p, ROOT).replace(os.sep, "/")


def _module_file(mod, bases):
    """The file of a module name such as a.b.c, looked for under each base folder; None when it is not of the project."""
    parts = mod.split(".")
    for base in bases:
        for cand in (os.path.join(base, *parts) + ".py", os.path.join(base, *parts, "__init__.py")):
            if os.path.isfile(cand) and os.path.realpath(cand).startswith(os.path.realpath(ROOT) + os.sep):
                return os.path.realpath(cand)
    return None


def closure(script, limit=400):
    """{path from the project root: source} of the script and of every file of the project it imports, directly or
    through other files. Modules are looked for beside each importing file, in the folders above it up to the top of
    the project, and in src/ there; what is not found there is a library and is left out."""
    start = os.path.realpath(os.path.join(ROOT, script))
    out, todo = {}, [start]
    top = os.path.realpath(ROOT)
    while todo and len(out) < limit:
        path = todo.pop()
        key = os.path.relpath(path, top).replace(os.sep, "/")
        if key in out or not os.path.isfile(path):
            continue
        try:
            src = open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        out[key] = src
        if not path.endswith(".py"):
            continue
        try:
            tree = ast.parse(src)
        except (SyntaxError, ValueError):
            continue
        here = os.path.dirname(path)
        bases, d = [], here
        while d.startswith(top):
            bases.append(d)
            if d == top:
                break
            d = os.path.dirname(d)
        bases += [os.path.join(top, "src")]
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = here
                for _ in range(max(node.level - 1, 0)):
                    base = os.path.dirname(base)
                mod = node.module or ""
                if node.level:   # a relative import: from the folder of this file
                    cands = [mod] if mod else []
                    cands += [(mod + "." if mod else "") + a.name for a in node.names]
                    for c in cands:
                        f = _module_file(c, [base])
                        if f:
                            todo.append(f)
                    continue
                names = [mod] + [mod + "." + a.name for a in node.names]
            for n in names:
                while n:   # a.b.c: the file of a.b.c, else of a.b, else of a
                    f = _module_file(n, bases)
                    if f:
                        todo.append(f); break
                    n = n.rpartition(".")[0]
    return out


def by_code(f, files, script=None):
    """Why a flag applies to these files, exactly, or None. It applies by use, not by import: the script is the flagged
    file, or it runs the flagged function (directly or through what it calls; see callgraph.py). See by_code_look for
    the flags that are only in a file the script imports, or where the calls could not be followed."""
    verdict, why = by_code_look(f, files, script)
    return why if verdict == "runs" else None


def by_code_look(f, files, script=None):
    """(verdict, why) for one flag and the files of a script: "runs" (it applies and may hold the launch), "imports"
    (the flagged code is in a file the script imports and not in the code it runs), "unknown" (the calls could not be
    followed; it does not hold the launch), or (None, None) when the flagged file is not read in at all, or the flagged
    function is no longer defined there."""
    import callgraph
    path = f.get("file")
    if not path or path not in files:
        return None, None
    fn = f.get("function")
    if fn and path.endswith(".py") and not re.search(rf"^\s*(?:async\s+)?def\s+{re.escape(fn)}\b|^\s*class\s+{re.escape(fn)}\b", files[path], re.M):
        return None, None
    if not path.endswith(".py") or not script:
        return "runs", f"the run reads in {path}"
    try:
        verdict, why = callgraph.reach(script, files, path, fn)
    except Exception as e:  # noqa: BLE001  the look itself failed: it cannot tell, and does not hold
        return "unknown", f"the calls could not be followed ({type(e).__name__})"
    if verdict == "imports":
        why = f"in a file this script imports ({path}), not in the code it runs"
    elif verdict == "unknown":
        why = "could not tell: " + why
    return verdict, why


SCHEMA = {"type": "object", "additionalProperties": False, "required": ["applies"], "properties": {"applies": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["id", "why"], "properties": {"id": {"type": "string"}, "why": {"type": "string"}}}}}}
PROMPT = """You are given one script and a list of known problems ("flags") that were found in similar scripts. For each
flag, decide whether the same problem is present in this script, going by the sentence that says how to recognize it.
Answer only for flags that clearly apply; when in doubt, leave the flag out. For each one that applies, give its id
and one sentence that names the place in the script (a function or a line). Read no other file and run nothing.

The flags:
{flags}

The script ({path}):
<<<
{script}
>>>"""


def by_reading(script, flags, timeout=150):
    """({flag id: why}, note). One call of the second model (second_model in lab.json: ChatGPT through Codex, or Claude) at
    low thinking effort, read-only. The note says why nothing was asked (its command line is missing, no flag to ask about, the script cannot be read) or that the call failed; None when it answered."""
    flags = [f for f in flags if f.get("recognize")]
    if not flags:
        return {}, "no open flag to ask about"
    try:
        text = open(os.path.join(ROOT, script), encoding="utf-8", errors="replace").read()
    except OSError:
        return {}, "the script could not be read"
    second = cast.second_model()
    problem = cast.family_problem(second["family"])
    if problem:
        return {}, "left out: " + problem
    prompt = PROMPT.format(flags="\n".join(f"- id {f['id']}: {f.get('what', '')} How to recognize it: {f['recognize']}" for f in flags), path=script, script=text[:60000])
    ids = {f["id"] for f in flags}
    if second["family"] == "claude":
        a = cast.claude_json(prompt, SCHEMA, second["model"], "low", timeout=timeout)
        if a["answer"] is None:
            return {}, "the reading check gave no answer: " + a["error"]
        return {g["id"]: " ".join(g["why"].split())[:300] for g in a["answer"]["applies"] if g["id"] in ids}, None
    os.makedirs(STATE, exist_ok=True)
    fd, out = tempfile.mkstemp(suffix=".json", dir=STATE); os.close(fd)
    fd, sch = tempfile.mkstemp(suffix=".json", dir=STATE)
    with os.fdopen(fd, "w") as fh:
        json.dump(SCHEMA, fh)
    try:
        r = subprocess.run(["codex", "exec", "-s", "read-only", "--ephemeral", "--color", "never", "--json", "-C", ROOT, *cast.second_codex_args(), "-c", 'model_reasoning_effort="low"', "--output-schema", sch, "-o", out, prompt],
                           capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        got = json.load(open(out, encoding="utf-8")).get("applies", [])
        return {g["id"]: " ".join(str(g.get("why", "")).split())[:300] for g in got if g.get("id") in ids}, None
    except subprocess.TimeoutExpired:
        return {}, "the reading check did not answer in time"
    except (OSError, ValueError):
        return {}, "the reading check gave no answer: " + cast.codex_error(r.stdout, r.stderr) if "r" in locals() else "the reading check could not be started"
    finally:
        for p in (out, sch):
            if os.path.exists(p):
                os.remove(p)


# ------------------------------------------------------------------ what a run asks for, against what the card says it needs
def script_of(setup_value):
    """The script named in the `script:` line of a Setup section: the first word that is a file of the project."""
    for w in re.split(r"[\s,;()]+", str(setup_value or "")):
        w = w.strip("`'\"")
        if w and os.path.isfile(os.path.join(ROOT, w)) and os.path.realpath(os.path.join(ROOT, w)).startswith(os.path.realpath(ROOT) + os.sep):
            return rel(w)
    return None


def family_of_script(script):
    return next((fam for fam in families() if script and script in load(fam)["scripts"]), None)


def request_of(text):
    """{gpus, cores, mem_gb, minutes} read from a request written in words such as "1 GPU, 8 cores, 32 GB, 4 h";
    a number that is not named is left out."""
    t, out = " " + str(text or "").lower(), {}
    m = re.search(r"(\d+)\s*(?:x\s*)?gpus?\b", t)
    if m:
        out["gpus"] = int(m.group(1))
    elif re.search(r"\b(no|without a?)\s*gpu", t):
        out["gpus"] = 0
    m = re.search(r"(\d+)\s*(?:cpu\s*)?(?:cores?|cpus?|threads?)\b", t)
    if m:
        out["cores"] = int(m.group(1))
    m = re.search(r"(\d+(?:\.\d+)?)\s*(gb|g|mb|m)\b(?!\w)", t)
    if m:
        out["mem_gb"] = float(m.group(1)) / (1024 if m.group(2) in ("mb", "m") else 1)
    m = re.search(r"\b(\d+):(\d\d):(\d\d)\b", t)
    if m:
        out["minutes"] = int(m.group(1)) * 60 + int(m.group(2)) + int(m.group(3)) / 60
    else:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?)\b", t)
        if m:
            out["minutes"] = float(m.group(1)) * (60 if m.group(2).startswith("h") else 1)
    return out


WORDS = dict(gpus=("GPUs", "{:g}"), cores=("cores", "{:g}"), mem_gb=("GB of memory", "{:g}"), minutes=("minutes", "{:g}"))


def more_than_needed(req, needs):
    """Sentences for each number of the request that is more than about twice what the card says the family needs."""
    out = []
    for k, (word, fmt) in WORDS.items():
        a, b = req.get(k), needs.get(k)
        if a is None or b is None:
            continue
        if (b == 0 and a > 0) or (b > 0 and a > TWICE * b):
            out.append(f"{fmt.format(a)} {word} asked, the card says {fmt.format(b)} " + ("is" if b == 1 else "are") + " needed")
    return out


def needs_words(n):
    one = dict(gpus="GPU", cores="core", minutes="minute")
    parts = [n.get("machine")] + [f"{fmt.format(n[k])} {one[k] if n[k] == 1 and k in one else word}" for k, (word, fmt) in WORDS.items() if n.get(k) is not None]
    return ", ".join(p for p in parts if p)


def page_url(family):
    return f"/cards/{family}.md"


def lab_path(family):
    return f"{LABREL}/pages/cards/{family}.md"
