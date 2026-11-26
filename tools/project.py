"""The project a running Lab serves: where its Lab folder is, and what its lab.json says.

One instance of the app serves one research project. The Lab folder of that project is given in the environment
variable LAB_DIR (the `lab` command and the wrappers in <Lab folder>/tools set it). Everything that belongs to the
project is read from that folder; the app's own folder holds no project data.

    LAB       the Lab folder (absolute)
    ROOT      the top of the git repository that contains it (the working directory of `claude` and `codex`)
    LABREL    the Lab folder as written from ROOT, for example "lab"
    PAGES     LAB/pages          STATE    LAB/state (never in git)
    config()  lab.json, checked: project name, port, machines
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
        return dict(project="", port=8000, machines=[]), ["lab.json must hold one object"]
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
    return dict(project=str(raw.get("project") or "")[:80], port=port, machines=machines), problems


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
