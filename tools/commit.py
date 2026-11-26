"""Commits of the project: a proposal waits for the owner, who commits on the Lab's commit page (/commit).

No agent commits. A Hand prepares a proposal; the owner looks at it on the page, unticks files, edits the message
and presses Commit; the server itself then runs `git add` for exactly the ticked files and `git commit` with the
message in the box. Pushing is a second button. Used from the project root:

    python3 <Lab folder>/tools/commit.py propose --message-file <file> [--group "<how the files were grouped>"] [--include <path> ...] [--by worker]
    python3 <Lab folder>/tools/commit.py status       what is changed, in the groups of the commit page
    python3 <Lab folder>/tools/commit.py clear        withdraw the proposal
    python3 <Lab folder>/tools/commit.py finding "<title>" --where <file:line> --size hour|halfday|large --results yes|no --what "<what is there and why it matters>" [--fix "<suggested change>"] [--copies]
                                                  the Builder records one finding of his run, so that the page can list it
    python3 <Lab folder>/tools/commit.py findings     the findings of the Builder's latest run

`propose` stores the message and raises "A commit is ready to look at" under "needs you", which leads to the page.
It also queues the Builder (cast id `maintainability`) by the rule "a commit is prepared", on the code files of the
proposal only. His findings stand beside the list of files; they do not hold the commit. `--include` names the files
or folders the proposal is about: only those are ticked when the page opens (files marked in amber stay unticked).

The repository is the git top-level that contains the Lab folder. The state is <Lab folder>/state/commit.json (the
proposal, the last commit made from the page) and <Lab folder>/state/builder.json (the Builder's findings by rule
run). The library part is used by the server (app/server.py) for the page and the two buttons.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time

import cast
import rules
from project import LABREL, ROOT, STATE, config

FILE = os.path.join(STATE, "commit.json")
BUILDER = os.path.join(STATE, "builder.json")
WORK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "work.py")
ITEM = "A commit is ready to look at"
RULE_COMMIT = "a commit is prepared"
RULE_DAILY = "code changed today"
SIZES = {"hour": "under an hour", "halfday": "half a day", "large": "large"}
KINDS = (("code", "Code"), ("pages", "Pages of the Lab"), ("settings", "Instructions and settings"), ("report", "The report"), ("other", "Other"))
CODE_EXT = {".py", ".pyx", ".pxd", ".sh", ".bash", ".zsh", ".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".cu", ".cuh", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".rs", ".go",
            ".jl", ".m", ".r", ".R", ".java", ".kt", ".scala", ".lua", ".pl", ".rb", ".swift", ".f90", ".f", ".glsl", ".wgsl", ".hlsl", ".ipynb", ".sql", ".slurm", ".sbatch"}
SETTINGS_NAMES = {"CLAUDE.md", "AGENTS.md", "GEMINI.md", ".gitignore", ".gitattributes", ".gitmodules", "pyproject.toml", "setup.cfg", "setup.py", "uv.lock", "uv.toml",
                  "requirements.txt", "environment.yml", "environment.yaml", "Makefile", "justfile", ".pre-commit-config.yaml", "pixi.toml", "package.json", ".python-version"}
SETTINGS_DIRS = (".claude/", ".github/", ".codex/", ".vscode/", ".devcontainer/")
DATA_EXT = {".npz", ".npy", ".pt", ".pth", ".ckpt", ".safetensors", ".onnx", ".h5", ".hdf5", ".pkl", ".pickle", ".joblib", ".parquet", ".feather", ".arrow", ".csv", ".tsv",
            ".jsonl", ".log", ".bin", ".dat", ".mat", ".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".zst", ".mp4", ".avi", ".mov", ".mkv", ".webm", ".out", ".db",
            ".sqlite", ".lmdb", ".tfrecord", ".msgpack", ".nc", ".zarr", ".bag", ".mcap", ".tfevents", ".err"}
DATA_DIRS = {"results", "result", "data", "dataset", "datasets", "logs", "log", "out", "outs", "output", "outputs", "checkpoints", "checkpoint", "ckpt", "ckpts", "runs",
             "wandb", "mlruns", "artifacts", "cache", "tmp", "scratch", "dumps"}
DATA_DIR = re.compile(r"(?:(?:\w+[_-])?(?:" + "|".join(sorted(DATA_DIRS)) + r")(?:[_-]\w+)?)")   # results, results_sweep, train_logs, data-2026
DIFF_LINES, DIFF_BYTES, TEXT_MAX = 400, 60_000, 2_000_000
STATUS = {"M": "modified", "A": "added", "D": "deleted", "R": "renamed", "C": "copied", "T": "type changed", "U": "in conflict", "?": "new"}


# ------------------------------------------------------------------ git, run by the Lab itself
def git(*args, input=None, timeout=60, env=None):
    """Run git in the project's repository: (exit code, standard output, standard error). Never asks for anything."""
    e = dict(os.environ, LC_ALL="C", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0", GIT_EDITOR="true", GIT_PAGER="cat", **(env or {}))
    try:
        r = subprocess.run(["git", "-C", ROOT, *args], input=input, capture_output=True, timeout=timeout, env=e)
    except (OSError, subprocess.TimeoutExpired) as ex:
        return 1, b"", str(ex).encode()
    return r.returncode, r.stdout, r.stderr


def out(*args, **kw):
    code, o, _ = git(*args, **kw)
    return o.decode("utf-8", "replace").strip() if code == 0 else None


def large_mb():
    v = (config().get("commit_large_file_mb") if isinstance(config(), dict) else None)
    return float(v) if isinstance(v, (int, float)) and v > 0 else 1.0


def report_dirs():
    v = config().get("report_dir")
    if v:
        return [v.strip("/") + "/"]
    return [d + "/" for d in ("docs/report", "report", "paper") if os.path.isdir(os.path.join(ROOT, d))]


def kind_of(path):
    base, ext = os.path.basename(path), os.path.splitext(path)[1]
    if path.startswith(LABREL + "/pages/"):
        return "pages"
    if base in SETTINGS_NAMES or path.startswith(SETTINGS_DIRS) or path in (f"{LABREL}/cast.json", f"{LABREL}/lab.json", f"{LABREL}/template.json") or re.fullmatch(r"requirements[\w-]*\.txt", base):
        return "settings"
    if any(path.startswith(d) for d in report_dirs()):
        return "report"
    if ext in CODE_EXT:
        return "code"
    return "other"


def area_of(path):
    parts = path.split("/")
    return "the top of the repository" if len(parts) == 1 else parts[0] if len(parts) == 2 else "/".join(parts[:2])


def data_like(path, kind):
    """Does the file look like a result, data or model file? By its extension anywhere; by a folder named like results,
    data, logs, out or checkpoints for a file that is not code and not a page of the Lab (those folders also hold the
    data of experiment pages, which are the record)."""
    ext = os.path.splitext(path)[1].lower()
    if ext in DATA_EXT:
        return f"a {ext} file looks like a result, data or model file"
    if kind not in ("code", "pages"):
        hit = next((p for p in path.split("/")[:-1] if DATA_DIR.fullmatch(p.lower())), None)
        if hit:
            return f"it lives in a folder named {hit}/, like results, data or logs"
    return None


def is_text(full):
    try:
        if os.path.getsize(full) > TEXT_MAX:
            return False
        with open(full, "rb") as f:
            return b"\0" not in f.read(8000)
    except OSError:
        return False


def busy():
    """A merge, rebase, cherry-pick, revert or bisect in progress, in words, or None."""
    gd = out("rev-parse", "--git-dir")
    if gd is None:
        return "this folder is not in a git repository"
    gd = os.path.join(ROOT, gd)
    for f, what in (("MERGE_HEAD", "a merge"), ("rebase-merge", "a rebase"), ("rebase-apply", "a rebase or git am"), ("CHERRY_PICK_HEAD", "a cherry-pick"), ("REVERT_HEAD", "a revert"),
                    ("BISECT_LOG", "a bisect")):
        if os.path.exists(os.path.join(gd, f)):
            return f"{what} is in progress"
    return None


def nul(b):
    return [x.decode("utf-8", "surrogateescape") for x in b.split(b"\0") if x]


def changes():
    """What is changed and untracked, for the page and for `status`. A dict:
    repo, branch, head, short, files [{path, status, x, y, size, kind, area, marks [words], folder, text, tick}],
    folders [{path, n, bytes, kind, area}], groups [{kind, label, area, files, folders}], staged [paths in the index],
    busy (words or None), token (a mark of all of it, so that a commit can tell the page was current)."""
    branch = out("symbolic-ref", "--short", "-q", "HEAD")
    head = out("rev-parse", "-q", "--verify", "HEAD")
    code, raw, err = git("status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames")
    if code != 0:
        return dict(repo=ROOT, branch=branch, head=head, short=(head or "")[:7], files=[], folders=[], groups=[], staged=[], busy=err.decode("utf-8", "replace").strip() or "git status failed", token="")
    entries = [(e[0], e[1], e[3:]) for e in nul(raw)]
    tracked = nul(git("ls-files", "-z")[1])
    tdirs = {"/".join(p.split("/")[:k]) for p in tracked for k in range(1, p.count("/") + 1)}
    forced = set(nul(git("ls-files", "-z", "-ci", "--exclude-standard")[1]))
    staged = nul(git("diff", "--cached", "--name-only", "-z", "--no-renames")[1]) if head else nul(git("ls-files", "-z", "--cached")[1])
    limit = large_mb() * 1e6
    files, folders = [], {}
    for x, y, path in entries:
        full = os.path.join(ROOT, path)
        try:
            size = os.path.getsize(full) if os.path.isfile(full) else 0
        except OSError:
            size = 0
        kind = kind_of(path)
        st = STATUS.get(y if y not in (" ", "?") else x, "changed") if x != "?" else "new"
        if x in "D" or y == "D":
            st = "deleted"
        marks = []
        folder = None
        if x == "?":
            parts = path.split("/")
            for k in range(1, len(parts)):
                d = "/".join(parts[:k])
                if d not in tdirs:
                    folder = d
                    break
        if size > limit:
            marks.append(f"larger than {large_mb():g} MB")
        dl = data_like(path, kind)
        if dl and st != "deleted":
            marks.append(dl)
        if path in forced:
            marks.append("git would ignore it; it was added by force")
        files.append(dict(path=path, x=x, y=y, status=st, size=size, kind=kind, area=area_of(folder or path), marks=marks, folder=folder,
                          text=st != "deleted" and is_text(full), tick=not marks and not folder))
        if folder:
            f = folders.setdefault(folder, dict(path=folder, n=0, bytes=0, kinds={}))
            f["n"] += 1; f["bytes"] += size; f["kinds"][kind] = f["kinds"].get(kind, 0) + 1
    for f in folders.values():
        f["kind"] = max(f["kinds"], key=f["kinds"].get)
        f["area"] = area_of(f["path"])
    groups = {}
    for f in files:
        k = (folders[f["folder"]]["kind"] if f["folder"] else f["kind"], f["area"])
        g = groups.setdefault(k, dict(kind=k[0], label=dict(KINDS)[k[0]], area=k[1], files=[], folders=[]))
        if f["folder"]:
            if f["folder"] not in g["folders"]:
                g["folders"].append(f["folder"])
        else:
            g["files"].append(f)
    order = [k for k, _ in KINDS]
    glist = sorted(groups.values(), key=lambda g: (order.index(g["kind"]), g["area"]))
    token = hashlib.sha256(raw + b"|" + (head or "").encode() + b"|" + "\0".join(staged).encode()).hexdigest()[:16]
    return dict(repo=ROOT, branch=branch, head=head, short=(head or "")[:7], files=files, folders=sorted(folders.values(), key=lambda f: f["path"]), groups=glist,
                staged=staged, busy=busy(), token=token)


def diff_of(path):
    """The diff of one changed file as text, capped; for a new file, its text. (text, how many lines were left out)."""
    full = os.path.join(ROOT, path)
    tracked = git("ls-files", "--error-unmatch", "--", path, env=dict(GIT_LITERAL_PATHSPECS="1"))[0] == 0
    if tracked:
        base = ["diff", "HEAD"] if out("rev-parse", "-q", "--verify", "HEAD") else ["diff", "--cached"]
        code, o, e = git(*base, "--no-color", "--no-ext-diff", "--", path, env=dict(GIT_LITERAL_PATHSPECS="1"))
        text = o.decode("utf-8", "replace") if code == 0 else e.decode("utf-8", "replace")
    elif os.path.isfile(full) and is_text(full):
        text = "".join("+" + ln for ln in open(full, encoding="utf-8", errors="replace").read(DIFF_BYTES * 2).splitlines(True))
    else:
        return "(not a text file, or too large to show)", 0
    lines = text.splitlines(True)
    kept, n = [], 0
    for ln in lines:
        if len(kept) >= DIFF_LINES or n + len(ln) > DIFF_BYTES:
            break
        kept.append(ln); n += len(ln)
    return "".join(kept), len(lines) - len(kept)


# ------------------------------------------------------------------ the state: the proposal and the last commit of the page
def load():
    try:
        d = json.load(open(FILE, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(d):
    os.makedirs(STATE, exist_ok=True)
    cast.write_atomic(FILE, json.dumps(d, indent=1, ensure_ascii=False) + "\n")


def item_open():
    try:
        return any(w.get("name") == ITEM and w.get("ended") is None for w in json.load(open(os.path.join(STATE, "work.json"), encoding="utf-8")))
    except (OSError, ValueError):
        return False


def item_close(note):
    if item_open():
        subprocess.run([sys.executable, WORK, "done", ITEM, "--no-log", "--note", note], capture_output=True, env=dict(os.environ, LAB_DIR=os.path.join(ROOT, LABREL)))


def builder_files(ch, include=None):
    """The code files of a proposal: the changed code files, or those under --include when it was given. Deleted files are left out."""
    fs = [f for f in ch["files"] if f["kind"] == "code" and f["status"] != "deleted"]
    if include:
        fs = [f for f in fs if any(f["path"] == p or f["path"].startswith(p.rstrip("/") + "/") for p in include)]
    return [f["path"] for f in fs]


def builder_request(because, files):
    listing = "\n".join("- " + p for p in files[:200]) + (f"\n- and {len(files) - 200} more" if len(files) > 200 else "")
    when = "A commit has been prepared, and your findings stand beside its list of files on the commit page" if because == RULE_COMMIT else \
        "Code was changed today and no commit was prepared, so this is your daily look"
    return (f"The Lab started you by a rule ({because}). {when}. Read these code files, and what they import from the project where it matters; nothing else:\n\n{listing}\n\n"
            "Nobody reads your last message; what is kept is your ruling, its reason, the message of --say, your report and your findings. "
            f"Record every finding of your report also with `python3 {LABREL}/tools/commit.py finding ...` (see your brief), so that the commit page lists it. "
            "Your findings do not hold the commit: you only flag.")


def queue_builder(because, files):
    """Queue a run of the Builder on these files; the entry of the queue, or None when one waits already."""
    if not files or "maintainability" not in cast.registry():
        return None
    return rules.put("maintainability", because, None, builder_request(because, files), limit_s=20 * 60)


TRAILER = re.compile(r"^\s*(?:co-authored-by|signed-off-by|claude-session|generated-by|reviewed-by|change-id)\s*:|^\s*\W*\s*generated with \[?claude", re.I)


def without_trailers(message):
    """The message without co-author lines and other trailers, and the lines that were left out. A commit made from the
    page carries the message as the owner leaves it; a proposal does not put such lines into it."""
    keep, dropped = [], []
    for ln in message.replace("\r\n", "\n").split("\n"):
        (dropped if TRAILER.search(ln) else keep).append(ln)
    return "\n".join(keep).rstrip() + "\n", [d.strip() for d in dropped]


def propose(message, group=None, by=None, include=None):
    """Store a proposal, raise the item for the owner, and queue the Builder. Returns (proposal, words)."""
    ch = changes()
    files = builder_files(ch, include)
    now = time.time()
    run = queue_builder(RULE_COMMIT, files)
    if run is None and files:   # a run waits already under the same rule: it serves this proposal too
        run = next((i for i in rules.load() if i.get("who") == "maintainability" and i.get("because") == RULE_COMMIT and i.get("status") == "waiting"), None)
    p = dict(t=now, message=message, group=group or None, by=by or "worker", include=include or None, head=ch["head"], builder_files=files, builder_run=(run or {}).get("id"),
             sent_by=os.environ.get("LAB_SENT_BY") or None, turn=os.environ.get("LAB_TURN") or None)
    d = load()
    if d.get("proposal"):
        d.setdefault("withdrawn", []).append(dict(d["proposal"], replaced=now)); d["withdrawn"] = d["withdrawn"][-20:]
    d["proposal"] = p
    d.setdefault("proposed_days", []).append(time.strftime("%Y-%m-%d", time.localtime(now))); d["proposed_days"] = sorted(set(d["proposed_days"]))[-30:]
    save(d)
    subject = message.strip().splitlines()[0][:120] if message.strip() else ""
    subprocess.run([sys.executable, WORK, "wait", ITEM, "--who", by if by in cast.registry() else "worker", "--no-log", "--link", "/commit",
                    "--note", f"A commit is ready to look at: “{subject}”. Open the commit page, check the files and the message, and press Commit."],
                   capture_output=True, env=dict(os.environ, LAB_DIR=os.path.join(ROOT, LABREL)))
    return p, ch


def clear(note="The proposal was withdrawn."):
    d = load()
    had = d.pop("proposal", None)
    if had:
        d.setdefault("withdrawn", []).append(dict(had, withdrawn=time.time(), note=note)); d["withdrawn"] = d["withdrawn"][-20:]
    save(d)
    item_close(note)
    return had


# ------------------------------------------------------------------ the Builder's findings
def builder_load():
    try:
        d = json.load(open(BUILDER, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def builder_change(fn):
    import fcntl
    os.makedirs(STATE, exist_ok=True)
    with open(BUILDER + ".lock", "w") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        d = builder_load()
        r = fn(d)
        keep = sorted(d.items(), key=lambda kv: kv[1].get("t") or 0)[-40:]
        cast.write_atomic(BUILDER, json.dumps(dict(keep), indent=1, ensure_ascii=False) + "\n")
    return r


def findings_of(run_id):
    return (builder_load().get(run_id) or {}).get("findings") or []


def add_finding(f):
    """Record one finding under the rule run this is called from (LAB_RULE_RUN), or under a run of today by hand."""
    rid = os.environ.get("LAB_RULE_RUN") if os.environ.get("LAB_SENT_BY") == "rule" else None
    rid = rid or "hand-" + time.strftime("%Y-%m-%d")

    def put(d):
        r = d.setdefault(rid, dict(t=time.time(), findings=[]))
        r["t"] = time.time()
        r["findings"].append(dict(f, n=len(r["findings"]) + 1, t=time.time()))
        return rid, len(r["findings"])
    return builder_change(put)


# ------------------------------------------------------------------ the two buttons, run by the server
def do_commit(paths, message, staged_choice=None, token=None):
    """Commit exactly these files with this message. Returns dict(ok, hash, summary, stat, files) or dict(error, [staged])."""
    paths = [p for p in dict.fromkeys(paths or []) if isinstance(p, str) and p]
    message = (message or "").replace("\r\n", "\n")
    if not paths:
        return dict(error="Nothing is ticked, so nothing was committed.")
    if not message.strip():
        return dict(error="The message is empty, so nothing was committed.")
    ch = changes()
    if ch["busy"]:
        return dict(error=f"Nothing was committed: {ch['busy']}. Finish or abort it in a terminal first.")
    if not ch["branch"]:
        return dict(error="Nothing was committed: the repository is not on a branch (a detached HEAD).")
    if token and token != ch["token"]:
        return dict(error="The changes are not the same as when the page was loaded. Load the page again and look before committing.")
    known = {f["path"] for f in ch["files"]}
    odd = [p for p in paths if p not in known]
    if odd:
        return dict(error="These are not among the changed files, so nothing was committed: " + ", ".join(odd[:10]))
    ours = set(paths)
    extra = [p for p in ch["staged"] if p not in ours]
    if extra and staged_choice not in ("include", "leave"):
        return dict(error="The index already holds staged changes that this page did not make. Choose whether to include them in this commit or leave them staged.", staged=extra)
    env = dict(GIT_LITERAL_PATHSPECS="1")
    spec = ("\0".join(paths) + "\0").encode("utf-8", "surrogateescape")
    code, _, e = git("add", "--pathspec-from-file=-", "--pathspec-file-nul", input=spec, env=env)
    if code != 0:
        return dict(error="git add failed, so nothing was committed: " + e.decode("utf-8", "replace").strip()[:500])
    fd, tmp = tempfile.mkstemp(prefix="lab-commit-", suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(message.strip("\n") + "\n")
    try:
        args = ["commit", "--file", tmp, "--cleanup=whitespace"]
        if extra and staged_choice == "leave" or not extra:
            args += ["--only", "--pathspec-from-file=-", "--pathspec-file-nul"]
            code, o, e = git(*args, input=spec, env=env, timeout=300)
        else:
            code, o, e = git(*args, env=env, timeout=300)
    finally:
        os.remove(tmp)
    if code != 0:
        git("reset", "-q", "--pathspec-from-file=-", "--pathspec-file-nul", input=("\0".join(p for p in paths if p not in ch["staged"]) + "\0").encode("utf-8", "surrogateescape"), env=env)
        return dict(error="git commit failed, so nothing was committed: " + (e or o).decode("utf-8", "replace").strip()[-800:])
    h = out("rev-parse", "HEAD")
    summary = out("log", "-1", "--format=%s")
    stat = out("show", "--stat", "--format=", "HEAD") or ""
    in_commit = nul(git("diff-tree", "--no-commit-id", "--name-only", "-r", "-z", "--root", "HEAD")[1])
    d = load()
    had = d.pop("proposal", None)
    d["last_commit"] = dict(hash=h, t=time.time(), summary=summary, files=len(in_commit), branch=ch["branch"], proposal_t=(had or {}).get("t"))
    d.setdefault("commits", []).append(d["last_commit"]); d["commits"] = d["commits"][-50:]
    save(d)
    item_close(f"The owner committed it on the commit page as {h[:7]}.")
    return dict(ok=True, hash=h, short=h[:7], summary=summary, stat=stat, files=in_commit)


def push_state():
    """dict(branch, remote, merge, upstream, ahead, error) for the Push button."""
    b = out("symbolic-ref", "--short", "-q", "HEAD")
    if not b:
        return dict(branch=None, error="The repository is not on a branch, so there is nothing to push.")
    remote, merge = out("config", "--get", f"branch.{b}.remote"), out("config", "--get", f"branch.{b}.merge")
    up = out("rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}")
    if not remote or not merge or not up:
        return dict(branch=b, error=f"The branch {b} has no upstream, so nothing is pushed from here. Set one in a terminal (git push -u <remote> {b}) if it should have one.")
    ahead = out("rev-list", "--count", "@{u}..HEAD")
    return dict(branch=b, remote=remote, merge=merge, upstream=up, ahead=int(ahead) if ahead and ahead.isdigit() else None, error=None)


def do_push():
    ps = push_state()
    if ps.get("error"):
        return dict(error=ps["error"])
    if ps["remote"] == ".":
        return dict(error=f"The upstream of {ps['branch']} is a branch of this repository ({ps['upstream']}), not a remote, so nothing was pushed.")
    code, o, e = git("push", "--porcelain", ps["remote"], f"refs/heads/{ps['branch']}:{ps['merge']}", timeout=180)
    text = (o + b"\n" + e).decode("utf-8", "replace").strip()
    if code != 0:
        return dict(error="git push failed: " + text[-800:])
    d = load()
    d["last_push"] = dict(t=time.time(), branch=ps["branch"], upstream=ps["upstream"], commits=ps["ahead"], head=out("rev-parse", "HEAD"))
    save(d)
    return dict(ok=True, text=text[-1500:], upstream=ps["upstream"], commits=ps["ahead"])


# ------------------------------------------------------------------ the evening look of the Builder
def changed_today():
    """The code files changed today: in commits since midnight, and uncommitted code files written today."""
    day0 = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
    log = out("log", "--since=" + time.strftime("%Y-%m-%d 00:00:00"), "--name-only", "--format=") or ""
    fs = {p for p in log.splitlines() if p and kind_of(p) == "code" and os.path.isfile(os.path.join(ROOT, p))}
    for f in changes()["files"]:
        try:
            if f["kind"] == "code" and f["status"] != "deleted" and os.path.getmtime(os.path.join(ROOT, f["path"])) >= day0:
                fs.add(f["path"])
        except OSError:
            pass
    return sorted(fs)


def evening():
    """lab.json "builder_evening" as (hour, minute), 18:00 when it is not set."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(config().get("builder_evening") or "18:00"))
    return (int(m.group(1)), int(m.group(2))) if m else (18, 0)


def daily_tick():
    """Once a day, from the evening hour on, while the server runs: the Builder on the code changed today, when no
    commit was proposed today. Returns what was decided, in words, or None when it is not time."""
    now = time.localtime()
    h, m = evening()
    today = time.strftime("%Y-%m-%d", now)
    d = load()
    if (now.tm_hour, now.tm_min) < (h, m) or (d.get("daily") or {}).get("day") == today:
        return None
    if today in (d.get("proposed_days") or []):
        why, run = "a commit was proposed today, so the Builder ran then", None
    else:
        files = changed_today()
        run = queue_builder(RULE_DAILY, files) if files else None
        why = f"queued on {len(files)} code file{'s' if len(files) != 1 else ''} changed today" if run else "no code was changed today"
    d = load()
    d["daily"] = dict(day=today, t=time.time(), note=why, run=(run or {}).get("id"))
    save(d)
    return why


# ------------------------------------------------------------------ the command line
def human(n):
    return f"{n} B" if n < 1000 else f"{n / 1e3:.0f} KB" if n < 1e6 else f"{n / 1e6:.1f} MB"


def print_status(ch):
    print(f"Repository {ch['repo']}, branch {ch['branch'] or '(not on a branch)'} at {ch['short'] or '(no commit yet)'}.")
    if ch["busy"]:
        print(f"NOTE: {ch['busy']}; the commit page refuses to commit until it is finished.")
    if ch["staged"]:
        print(f"Already staged (not by the page): {len(ch['staged'])} file(s): " + ", ".join(ch["staged"][:8]))
    if not ch["files"]:
        print("Nothing is changed.")
        return
    fold = {f["path"]: f for f in ch["folders"]}
    for g in ch["groups"]:
        print(f"\n{g['label']}, {g['area']}:")
        for f in g["files"]:
            print(f"  [{'x' if f['tick'] else ' '}] {f['status']:<10} {human(f['size']):>8}  {f['path']}" + ("   ! " + "; ".join(f["marks"]) if f["marks"] else ""))
        for p in g["folders"]:
            fo = fold[p]
            print(f"  [ ] new folder {human(fo['bytes']):>8}  {p}/   ! added for the first time: {fo['n']} files")
    print("\n[x] ticked when the page opens; [ ] unticked; ! marked in amber on the page.")


def main():
    ap = argparse.ArgumentParser(description="Prepare a commit for the owner, who commits on the Lab's commit page. See the top of this file.")
    ap.add_argument("verb", choices=["propose", "status", "clear", "finding", "findings"])
    ap.add_argument("title", nargs="?", help="finding: its title")
    ap.add_argument("--message-file", help="propose: a file with the proposed commit message (a short subject line, an empty line, then what and why)")
    ap.add_argument("--group", help="propose: how the files were grouped, in a sentence or two, for the owner")
    ap.add_argument("--include", nargs="+", metavar="PATH", help="propose: the files or folders this commit is about; only these are ticked when the page opens")
    ap.add_argument("--by", default="worker", help="propose: who prepared it (a cast id; the Hand is worker)")
    ap.add_argument("--where", help="finding: file and line")
    ap.add_argument("--size", choices=list(SIZES), help="finding: hour (under an hour), halfday (half a day) or large")
    ap.add_argument("--results", choices=["yes", "no"], help="finding: could fixing it change results")
    ap.add_argument("--what", help="finding: what is there and why it matters")
    ap.add_argument("--fix", help="finding: the suggested change")
    ap.add_argument("--copies", action="store_true", help="finding: it is about copies of the same code")
    a = ap.parse_args()
    if a.verb == "propose":
        if not a.message_file:
            ap.error("give the message with --message-file <file>")
        try:
            msg = open(a.message_file, encoding="utf-8").read()
        except OSError as e:
            sys.exit(f"The message file could not be read: {e}")
        msg, dropped = without_trailers(msg)
        if not msg.strip():
            sys.exit("The message file is empty; nothing was proposed.")
        p, ch = propose(msg, a.group, a.by, a.include)
        print(f"Proposal stored: “{msg.strip().splitlines()[0]}”. The owner sees “{ITEM}” under “needs you” and commits on the page /commit; "
              "nothing was committed. Do not wait for it.")
        if dropped:
            print("Left out of the message, because a commit here carries no co-author line or other trailer: " + "; ".join(dropped))
        print(f"The Builder was queued on {len(p['builder_files'])} code file(s); his findings will stand beside the list." if p["builder_run"] else
              "No code file is in the proposal, so the Builder was not called." if not p["builder_files"] else "The Builder could not be queued.")
        if not rules.server_alive():
            print(f"Note: the Lab's server does not seem to be running; the Builder starts when it is ({LABREL}/lab serve).")
        print()
        print_status(ch)
        return
    if a.verb == "status":
        print_status(changes())
        p = load().get("proposal")
        print("\nA proposal waits: “" + p["message"].strip().splitlines()[0] + "”" if p else "\nNo proposal waits.")
        return
    if a.verb == "clear":
        had = clear()
        print("The proposal was withdrawn." if had else "No proposal was waiting.")
        return
    if a.verb == "finding":
        miss = [o for o, v in (("title", a.title), ("--where", a.where), ("--size", a.size), ("--results", a.results), ("--what", a.what)) if not v]
        if miss:
            ap.error("a finding needs " + ", ".join(miss))
        rid, n = add_finding(dict(title=" ".join(a.title.split())[:200], where=a.where[:300], size=a.size, results=a.results == "yes", what=a.what[:2000],
                                  fix=(a.fix or "")[:2000] or None, copies=bool(a.copies)))
        print(f"Finding {n} recorded for the run {rid}.")
        return
    if a.verb == "findings":
        p = load().get("proposal") or {}
        rid = p.get("builder_run") or (load().get("daily") or {}).get("run")
        fs = findings_of(rid) if rid else []
        if not fs:
            print("No findings recorded for the latest run of the Builder.")
        for f in fs:
            print(f"{f['n']}. {f['title']} ({f['where']}): {SIZES.get(f['size'], f['size'])}; could change results: {'yes' if f['results'] else 'no'}. {f['what']}")


if __name__ == "__main__":
    main()
