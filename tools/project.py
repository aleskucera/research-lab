"""The project a running Lab serves: where its Lab folder is, and what its lab.json says.

One instance of the app serves one research project. The Lab folder of that project is given in the environment
variable LAB_DIR (the `lab` command and the wrappers in <Lab folder>/tools set it). Everything that belongs to the
project is read from that folder; the app's own folder holds no project data.

    LAB       the Lab folder (absolute)
    ROOT      the top of the git repository that contains it (the working directory of `claude` and `codex`)
    LABREL    the Lab folder as written from ROOT, for example "lab"
    PAGES     LAB/pages          STATE    LAB/state (never in git)
    config()  lab.json, checked: project name, port, machines, private_words (words that may not leave the machine in a
              web search of an advisor), watch (files outside the Lab whose change starts a character by a rule), and for
              the commit page commit_large_file_mb (files above it are marked; 1), builder_evening (when the Builder looks
              at the code changed on a day without a proposal; "18:00") and report_dir (the folder of the report, from
              the top; by default docs/report, report or paper when one exists), and colors (the color scheme of the app:
              "current" (Current neutral, the default), "slate" (Night slate), "oak" (Lamp and oak) or "desk" (Lit desk)), and
              chatelaine_morning and chatelaine_evening (when the Chatelaine looks at the open items and when the daily
              log is written; "07:00" and "19:00"), and screen_width (the width in pixels of the owner's screen, at which the
              Painter's pictures of pages are taken; 1500), and second_model (the model of the two calls that belong to no
              character, the reading check for flags and the second derivation of equations: {"family": "chatgpt" | "claude",
              "model": "..."}; without it, ChatGPT through Codex. tools/cast.py second_model() reads it). In watch, "who" names characters by id or by name
              ("scribe", "arithmancer", "duelist", "painter", "librarian"); tools/cast.py resolve() turns names into ids.
"""
import json
import os
import re
import subprocess
import sys

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@-]*")   # a machine name, an ssh alias, a partition: never starts with a dash
KINDS = ("box", "slurm")
POLL_S = 90
CLAUDE_MODEL = "claude-opus-5-6"   # the Claude model of the Herald and of the second model when none is named
SCHEMES = {"current": "Current neutral", "slate": "Night slate", "oak": "Lamp and oak", "desk": "Lit desk"}   # app/assets/app.css holds their colors


def _lab():
    d = os.environ.get("LAB_DIR")
    if not d:
        sys.exit("No Lab folder is named. Run this through `lab` or through the tools of a project's Lab folder, or set LAB_DIR.")
    d = os.path.abspath(d)
    if not os.path.isdir(d):
        sys.exit(f"The Lab folder {d} does not exist. Create it with `lab init <project root>`.")
    return d


def _root(lab):
    try:
        r = subprocess.run(["git", "-C", lab, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=10)
        if r.returncode == 0 and r.stdout.strip():
            return os.path.realpath(r.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        pass
    return os.path.dirname(os.path.realpath(lab))   # not in a git repository: the folder above the Lab folder


LAB = os.path.realpath(_lab())
ROOT = _root(LAB)
LABREL = os.path.relpath(LAB, ROOT).replace(os.sep, "/")
PAGES = os.path.join(LAB, "pages")
STATE = os.path.join(LAB, "state")
CONFIG = os.path.join(LAB, "lab.json")
_CACHE = dict(mtime=None, value=None)


def check_config(raw):
    """(config, problems). The config always has every field; a machine with a problem is left out and named."""
    problems = []
    if not isinstance(raw, dict):
        return dict(project="", port=8000, machines=[], private_words=[], watch=[], commit_large_file_mb=1, builder_evening="18:00", report_dir=None, colors="current",
                    chatelaine_morning="07:00", chatelaine_evening="19:00", screen_width=1500, second_model=dict(family="chatgpt", model="")), ["lab.json must hold one object"]
    port = raw.get("port", 8000)
    if not isinstance(port, int) or not 1024 <= port <= 65535:
        problems.append(f"port {port!r} is not a number from 1024 to 65535; 8000 is used"); port = 8000
    machines, seen = [], set()
    for m in raw.get("machines") or []:
        name = str(m.get("name", "")) if isinstance(m, dict) else ""
        if not isinstance(m, dict) or not NAME.fullmatch(name) or name in seen:
            problems.append(f"machine {name or m!r}: the name is missing, repeated or has characters other than letters, digits, . _ - @"); continue
        kind, aliases = m.get("kind"), m.get("ssh") or [name]
        if kind not in KINDS:
            problems.append(f"machine {name}: kind must be \"box\" or \"slurm\""); continue
        if not isinstance(aliases, list) or not aliases or not all(isinstance(a, str) and NAME.fullmatch(a) for a in aliases):
            problems.append(f"machine {name}: ssh must be a list of host aliases"); continue
        parts = m.get("partitions") or []
        if not isinstance(parts, list) or not all(isinstance(p, str) and NAME.fullmatch(p) for p in parts):
            problems.append(f"machine {name}: partitions must be a list of partition names"); continue
        cap = m.get("gpu_cap")
        if cap is not None and (not isinstance(cap, int) or cap < 1):
            problems.append(f"machine {name}: gpu_cap must be a whole number above zero, or left out"); cap = None
        seen.add(name)
        machines.append(dict(name=name, label=str(m.get("label") or name)[:24], kind=kind, ssh=aliases, partitions=parts, gpu_cap=cap))
    words = raw.get("private_words") or []
    if not isinstance(words, list) or not all(isinstance(w, str) for w in words):
        problems.append("private_words must be a list of words; until it is, no web search of an advisor is let through"); words = []
    watch = []
    for w in raw.get("watch") or [] if isinstance(raw.get("watch") or [], list) else [None]:
        glob, who = (str(w.get("glob") or ""), w.get("who")) if isinstance(w, dict) else ("", None)
        who = [who] if isinstance(who, str) else who
        if not glob or os.path.isabs(glob) or ".." in glob.split("/") or not isinstance(who, list) or not who or not all(isinstance(x, str) and re.fullmatch(r"[a-z]+", x) for x in who):
            problems.append(f"watch entry {w!r}: it needs \"glob\" (a path or pattern from the top of the project) and \"who\" (a list of character ids)"); continue
        watch.append(dict(glob=glob, who=who, reason=" ".join(str(w.get("reason") or "").split())[:120]))
    big = raw.get("commit_large_file_mb", 1)
    if isinstance(big, bool) or not isinstance(big, (int, float)) or big <= 0:
        problems.append(f"commit_large_file_mb {big!r} is not a number above zero; 1 is used"); big = 1
    eve = raw.get("builder_evening", "18:00")
    if not isinstance(eve, str) or not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", eve):
        problems.append(f"builder_evening {eve!r} is not a time of day such as \"18:00\"; 18:00 is used"); eve = "18:00"
    hours = {}
    for k, default in (("chatelaine_morning", "07:00"), ("chatelaine_evening", "19:00")):
        v = raw.get(k, default)
        if not isinstance(v, str) or not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", v):
            problems.append(f"{k} {v!r} is not a time of day such as \"{default}\"; {default} is used"); v = default
        hours[k] = v
    rep = raw.get("report_dir")
    if rep is not None and (not isinstance(rep, str) or os.path.isabs(rep) or ".." in rep.split("/")):
        problems.append(f"report_dir {rep!r} must be a folder from the top of the project; it is not used"); rep = None
    colors = raw.get("colors", "current")
    by_name = {v.lower(): k for k, v in SCHEMES.items()}
    if isinstance(colors, str) and (colors.lower() in SCHEMES or colors.lower() in by_name):
        colors = colors.lower() if colors.lower() in SCHEMES else by_name[colors.lower()]
    else:
        problems.append(f"colors {colors!r} is not one of " + ", ".join(f'"{k}" ({v})' for k, v in SCHEMES.items()) + "; \"current\" is used"); colors = "current"
    width = raw.get("screen_width", 1500)
    if isinstance(width, bool) or not isinstance(width, int) or not 600 <= width <= 4000:
        problems.append(f"screen_width {width!r} is not a whole number of pixels from 600 to 4000; 1500 is used"); width = 1500
    second = raw.get("second_model", {"family": "chatgpt"})
    if not isinstance(second, dict) or second.get("family") not in ("chatgpt", "claude"):
        problems.append(f"second_model {second!r} must be an object with \"family\": \"chatgpt\" or \"claude\"; ChatGPT through Codex is used"); second = {"family": "chatgpt"}
    family, model = second["family"], second.get("model") or ""
    if not isinstance(model, str) or not re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9._\[\]-]{0,79})?", model):
        problems.append(f"second_model: {model!r} is not the name of a model; the default model is used"); model = ""
    second = dict(family=family, model=model or (CLAUDE_MODEL if family == "claude" else ""))
    return dict(project=str(raw.get("project") or "")[:80], port=port, machines=machines, private_words=[w.strip() for w in words if w.strip()], watch=watch,
                commit_large_file_mb=big, builder_evening=eve, report_dir=rep, colors=colors, screen_width=width, second_model=second, **hours), problems


def config():
    """lab.json, read again when the file has changed. A missing or broken file gives an empty project."""
    try:
        mt = os.path.getmtime(CONFIG)
    except OSError:
        mt = 0
    if _CACHE["mtime"] != mt:
        try:
            raw = json.load(open(CONFIG, encoding="utf-8")) if mt else {}
            value, problems = check_config(raw)
        except ValueError as e:
            value, problems = check_config({})
            problems = [f"lab.json is not valid JSON: {e}"]
        _CACHE.update(mtime=mt, value=dict(value, problems=problems))
    return _CACHE["value"]
