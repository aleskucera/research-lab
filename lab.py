"""Research Lab: the command line. Run it through the `lab` script beside this file.

    lab init <project root> [--dir lab] [--name "My project"] [--force]
                                   create the Lab folder of a project from template/, install the agent
                                   definitions, add the Lab's rules to CLAUDE.md, keep state/ out of git
    lab update <project root> [--dir lab] [--take <file> ...]
                                   refresh the agent definitions and the block in CLAUDE.md, and list the files
                                   of the template that changed since the project took them
    lab serve <Lab folder> [--port N] [--dev]    the web app, on this computer only (--dev: the app's files are read at each request)
    lab check <Lab folder>               render every page, report broken links and missing pictures
    lab doctor [<Lab folder>]            which optional tools are present, and whether each machine answers
    lab portraits <Lab folder> <folder of pictures> [--quality 80]
    lab portraits --app <folder of pictures>

Where a Lab folder is asked for, it may be left out when the environment variable LAB_DIR names it.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys

APP = os.path.dirname(os.path.abspath(__file__))
TEMPLATE = os.path.join(APP, "template")
START, END = "<!-- research-lab:start (written by `lab init` and `lab update`; edit outside these two lines) -->", "<!-- research-lab:end -->"
BLOCK = re.compile(r"<!-- research-lab:start.*?<!-- research-lab:end -->\n?", re.S)
SPECIAL = ("CLAUDE.block.md",)      # not copied into the Lab folder


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def read(path):
    try:
        return open(path, encoding="utf-8").read()
    except OSError:
        return None


def write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if mode:
        os.chmod(path, mode)


def fill(text, labrel, name):
    return text.replace("{{LAB}}", labrel).replace("{{PROJECT}}", name)


def template_files(labrel, name, root, lab):
    """Every file the template gives a project: (kind, path as shown, absolute target, text, executable)."""
    out = []
    for d, _, files in os.walk(TEMPLATE):
        for f in sorted(files):
            src = os.path.join(d, f); rel = os.path.relpath(src, TEMPLATE).replace(os.sep, "/")
            if rel in SPECIAL or "__pycache__" in rel:
                continue
            text = fill(open(src, encoding="utf-8").read(), labrel, name)
            if rel.startswith("agents/"):
                out.append(("agent", ".claude/agents/" + rel[7:], os.path.join(root, ".claude", "agents", rel[7:]), text, False))
            else:
                out.append(("lab", rel, os.path.join(lab, rel), text, os.access(src, os.X_OK)))
    return sorted(out, key=lambda t: (t[0], t[1]))


def manifest_path(lab):
    return os.path.join(lab, "template.json")


def manifest_load(lab):
    try:
        return json.load(open(manifest_path(lab), encoding="utf-8")).get("files", {})
    except (OSError, ValueError):
        return {}


def manifest_save(lab, files):
    note = "Written by `lab init` and `lab update --take`: for each file taken from the template of the Research Lab, a mark of the template's text at that time. `lab update` uses it to tell a file you edited from a file that changed in the template. Keep it in git."
    write(manifest_path(lab), json.dumps(dict(note=note, files=dict(sorted(files.items()))), indent=1) + "\n")


def project_name(lab, fallback):
    try:
        return str(json.load(open(os.path.join(lab, "lab.json"), encoding="utf-8")).get("project") or fallback)
    except (OSError, ValueError):
        return fallback


def claude_block(root, labrel, name):
    """Put the Lab's rules into CLAUDE.md between the two marker lines. Returns what was done, in words."""
    path = os.path.join(root, "CLAUDE.md")
    block = START + "\n" + fill(open(os.path.join(TEMPLATE, "CLAUDE.block.md"), encoding="utf-8").read(), labrel, name).strip("\n") + "\n" + END + "\n"
    old = read(path)
    if old is None:
        write(path, f"# {name}\n\n" + block); return "created, with the Lab's rules"
    if BLOCK.search(old):
        new = BLOCK.sub(lambda m: block, old, count=1)
        if new == old:
            return "the Lab's rules are up to date"
        write(path, new); return "the Lab's rules were replaced (the rest of the file is as it was)"
    write(path, old.rstrip("\n") + "\n\n" + block); return "the Lab's rules were added at the end"


def gitignore(root, labrel):
    path, line = os.path.join(root, ".gitignore"), f"{labrel}/state/"
    old = read(path) or ""
    if line in [ln.strip() for ln in old.splitlines()]:
        return "already keeps " + line + " out of git"
    write(path, old + ("" if not old or old.endswith("\n") else "\n") + f"\n# Research Lab: logs, chats and news of this computer\n{line}\n")
    return "now keeps " + line + " out of git"


def pointer(lab):
    write(os.path.join(lab, "state", "lab_home"), APP + "\n")


def keep_model(new, old):
    """An agent definition as the template has it, with the `model:` line of the project's file (set on the character's page)."""
    m = re.search(r"^model:.*\n", old or "", re.M)
    if not m or re.search(r"^model:", new, re.M):
        return new
    front = re.match(r"---\n.*?\n---\n", new, re.S)
    return new if not front else front.group(0)[:-4] + m.group(0) + "---\n" + new[front.end():]


def roots(a):
    root = os.path.abspath(a.root)
    if not os.path.isdir(root):
        sys.exit(f"{root} is not a folder.")
    labrel = a.dir.strip("/").replace(os.sep, "/")
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_./-]*", labrel) or ".." in labrel.split("/"):
        sys.exit("--dir is a folder inside the project, such as lab or docs/lab.")
    return root, labrel, os.path.join(root, labrel)


def cmd_init(a):
    root, labrel, lab = roots(a)
    name = a.name or project_name(lab, os.path.basename(root))
    git = subprocess.run(["git", "-C", root, "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    if git.returncode != 0:
        print(f"Note: {root} is not a git repository. The Lab works, but the agents are started in the folder above the Lab folder; `git init` is recommended.")
    elif os.path.realpath(git.stdout.strip()) != os.path.realpath(root):
        print(f"Note: the top of the git repository is {git.stdout.strip()}, not {root}. Agents are started at the top of the repository; run init there.")
    marks, made, same, kept = manifest_load(lab), [], [], []
    for kind, shown, target, text, exe in template_files(labrel, name, root, lab):
        old = read(target)
        if old is None or (a.force and old != text):
            write(target, text, 0o755 if exe else None); made.append(shown + (" (replaced)" if old is not None else ""))
        elif old == text:
            same.append(shown)
        else:
            kept.append(shown); continue
        if kind == "lab":
            marks[shown] = sha(text)
    manifest_save(lab, marks)
    pointer(lab)
    print(f"Lab folder: {lab}")
    print(f"  written: {len(made)} file{'s' if len(made) != 1 else ''}" + ("".join("\n    " + m for m in made) if made and (same or kept) else ""))
    print(f"  already the same as the template: {len(same)}")
    if kept:
        print(f"  kept as they are, because they differ from the template ({len(kept)}; --force would replace them):" + "".join("\n    " + k for k in kept))
    print(f"CLAUDE.md: {claude_block(root, labrel, name)}")
    print(f".gitignore: {gitignore(root, labrel)}")
    print(f"Next: put the project's name and machines into {labrel}/lab.json, then run  {labrel}/lab serve")


def cmd_update(a):
    root, labrel, lab = roots(a)
    if not os.path.isfile(os.path.join(lab, "cast.json")):
        sys.exit(f"{lab} is not a Lab folder (it has no cast.json). Name it with --dir, or create it with `lab init`.")
    name = project_name(lab, os.path.basename(root))
    try:
        instructions = {c.get("instruction") for c in json.load(open(os.path.join(lab, "cast.json"), encoding="utf-8"))["cast"]}
    except (OSError, ValueError, KeyError):
        instructions = set()
    marks, take = manifest_load(lab), set(a.take or [])
    print("Agent definitions:")
    changed = []
    for kind, shown, target, text, exe in template_files(labrel, name, root, lab):
        old = read(target)
        if kind == "agent":
            new = keep_model(text, old)
            if shown in instructions and old is not None:
                print(f"  {shown}: left as it is; cast.json names it as a character's instruction, so its text is the project's")
            elif old == new:
                print(f"  {shown}: up to date")
            else:
                write(target, new); print(f"  {shown}: {'refreshed' if old is not None else 'installed'}")
            continue
        if shown in take:
            write(target, text, 0o755 if exe else None); marks[shown] = sha(text); take.discard(shown)
            print(f"  taken from the template: {shown}"); continue
        if old == text:
            continue
        was = marks.get(shown)
        if old is None:
            changed.append(f"{shown}: not in the project (new in the template, or deleted here)")
        elif was is None:
            changed.append(f"{shown}: differs from the template; it is not known which side changed")
        elif was != sha(text):
            changed.append(f"{shown}: changed in the template" + (", and edited in the project" if sha(old) != was else "; the project's copy is the old template"))
    for t in sorted(take):
        print(f"  --take {t}: the template has no such file")
    if a.take:
        manifest_save(lab, marks)
    pointer(lab)
    print(f"CLAUDE.md: {claude_block(root, labrel, name)}")
    if changed:
        print(f"Template files that changed upstream ({len(changed)}); nothing was done to them:" + "".join("\n  " + c for c in changed))
        print(f"To take one as the template has it:  lab update {a.root} --dir {labrel} --take <file>   (compare first: the template is in {TEMPLATE})")
    else:
        print("Template files that changed upstream: none.")


def use_lab(arg):
    lab = arg or os.environ.get("LAB_DIR")
    if not lab:
        sys.exit("Name the Lab folder of a project, or set LAB_DIR.")
    if not os.path.isfile(os.path.join(lab, "cast.json")):
        sys.exit(f"{os.path.abspath(lab)} is not a Lab folder (it has no cast.json). Create one with:  lab init <project root>")
    os.environ["LAB_DIR"] = os.path.abspath(lab)
    sys.path.insert(0, os.path.join(APP, "app")); sys.path.insert(0, os.path.join(APP, "tools"))
    return os.path.abspath(lab)


def cmd_serve(a):
    lab = use_lab(a.lab)
    pointer(lab)
    if a.dev:   # the app's script and style sheet are read from disk at every request, and hooks run app/guard.py itself
        os.environ["LAB_DEV"] = "1"
    import server
    try:
        server.serve(a.port)
    except OSError as e:
        sys.exit(f"The Lab could not start on port {a.port or server.project.config()['port']}: {e.strerror}. Is another one running? Choose another port in lab.json or with --port.")
    except KeyboardInterrupt:
        pass


def cmd_check(a):
    use_lab(a.lab)
    import server
    sys.exit(1 if server.check() else 0)


def version(cmd):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
        return ((r.stdout or r.stderr).strip().splitlines() or [""])[0][:70]
    except (OSError, subprocess.TimeoutExpired):
        return ""


CODEX_WITHOUT = "those that use ChatGPT stop: the owl says so, the Herald passes messages on unjudged, the Writer refuses, the reading check and the second derivation are left out"


def cmd_doctor(a):
    row = lambda ok, what, note: print(f"  {'ok     ' if ok else 'missing' if ok is False else 'note   '}  {what:22s}{note}")  # noqa: E731
    print("Needed:")
    for tool, why in (("uv", "runs the app"), ("git", "finds the top of the project")):
        row(bool(shutil.which(tool)), tool, version([tool, "--version"]) or why)
    print("Optional:")
    lab = a.lab or os.environ.get("LAB_DIR")
    on = None   # who runs on ChatGPT in this project; None when no project was named
    if lab and os.path.isfile(os.path.join(lab, "cast.json")):
        use_lab(lab)
        import cast
        on = [c["name"] for c in cast.registry().values() if c.get("family") == "chatgpt"]
        on += ["the reading check for flags", "the second derivation of equations"] if cast.second_model()["family"] == "chatgpt" else []
    has = bool(shutil.which("claude"))
    row(has, "claude (Claude Code)", (version(["claude", "--version"]) + "; whether it is signed in is not checked") if has else "without it: no Archmage chat, no Hands, no reviewers")
    if on == []:
        row(None, "codex (Codex)", "not used: every character and the second model of this project run on Claude")
    elif shutil.which("codex"):
        r = subprocess.run(["codex", "login", "status"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        row(r.returncode == 0, "codex (Codex)", version(["codex", "--version"]) + ("; signed in" if r.returncode == 0 else "; NOT signed in: run `codex login`. Until then: " + CODEX_WITHOUT) + (f"; used by {', '.join(on)}" if on else ""))
    else:
        row(False, "codex (Codex)", "without it: " + CODEX_WITHOUT + (f"; used by {', '.join(on)}" if on else ""))
    row(bool(shutil.which("ssh")), "ssh", "asks the machines" if shutil.which("ssh") else "without it: no machine can be watched")
    browser = next((b for b in ("chromium", "chromium-browser", "google-chrome", "chrome") if shutil.which(b)), None)
    row(bool(browser), "a Chromium browser", (browser + "; the Painter takes pictures of pages with it") if browser else "without it: the Painter (look review) cannot take pictures of pages")
    im = shutil.which("magick") or (shutil.which("convert") and shutil.which("identify"))
    row(bool(im), "ImageMagick", "makes portraits (`lab portraits`)" if im else "without it: `lab portraits` cannot make your own portraits")
    if not lab:
        print("No Lab folder was named, so no project was checked:  lab doctor <Lab folder>")
        return
    lab = use_lab(lab)
    import cast
    import project
    import server
    cfg = project.config()
    print(f"Project: {cfg['project'] or '(no name in lab.json)'}")
    row(None, "Lab folder", f"{project.LAB}   (top of the project: {project.ROOT}; port {cfg['port']})")
    for p in cfg["problems"]:
        row(False, "lab.json", p)
    home = read(os.path.join(lab, "state", "lab_home"))
    row(bool(home) and os.path.realpath(home.strip()) == os.path.realpath(APP), "state/lab_home", (home or "not written").strip() + ("" if home and os.path.realpath(home.strip()) == os.path.realpath(APP) else f"   (this app is {APP}; `lab serve` writes it)"))
    reg, missing = cast.registry(), []
    for cid, c in reg.items():
        for k in ("instruction", "lessons", "agent"):
            if c.get(k) and not os.path.isfile(os.path.join(project.ROOT, c[k])):
                missing.append(f"{cid}: {c[k]}")
        if not server.portraits()[0].get(server.stem(c.get("portrait", ""))) and not os.path.isfile(os.path.join(project.PAGES, "assets", "cast", str(c.get("portrait")))):
            missing.append(f"{cid}: no portrait named {c.get('portrait')}")
    row(not missing, "cast", f"{len(reg)} characters" + ("; missing files:" + "".join("\n" + " " * 35 + m for m in missing) if missing else ", every file they name is there"))
    print("Machines:" + ("" if cfg["machines"] else " none in lab.json (the Lab then shows no machines)"))
    for m in cfg["machines"]:
        err = "no ssh on this computer"
        for alias in m["ssh"] if shutil.which("ssh") else []:
            try:
                out = server.ssh(alias, server.probe_cmd(m))
                r = server.probe_box(out) if m["kind"] == "box" else server.probe_slurm(out)
                what = (f"{len(r['gpus'])} GPUs, {r['cores']} cores" if m["kind"] == "box" else
                        ", ".join(f"{p}: {d['free']} of {d['total']} GPUs free" for p, d in r["parts"].items()) or "no partition with GPUs reported")
                row(True, f"{m['name']} ({m['kind']})", f"answers through {alias}: {what}"); break
            except Exception as e:  # noqa: BLE001
                err = f"{alias}: {str(e)[:120]}"
        else:
            row(False, f"{m['name']} ({m['kind']})", "does not answer; " + err)


def cmd_portraits(a):
    sys.path.insert(0, os.path.join(APP, "tools"))
    import portraits
    if a.app:
        folder, out = (a.lab or a.folder), os.path.join(APP, "app", "assets", "cast")
    else:
        if not a.folder and a.lab and os.environ.get("LAB_DIR"):
            a.lab, a.folder = None, a.lab
        if not a.folder:
            sys.exit("Usage: lab portraits <Lab folder> <folder of pictures>    or    lab portraits --app <folder of pictures>")
        folder, out = a.folder, os.path.join(use_lab(a.lab), "pages", "assets", "cast")
    if not folder or not os.path.isdir(folder):
        sys.exit(f"{folder} is not a folder of pictures.")
    lines, bad = portraits.make(folder, out, a.quality)
    print("\n".join(lines)); print(f"Written to {out}. A running Lab shows them within a few seconds; reload the page.")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="lab", description="Research Lab: a local web app that keeps the record of one research project.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn, text in (("init", cmd_init, "create the Lab folder of a project"), ("update", cmd_update, "refresh what belongs to the app in a project")):
        p = sub.add_parser(name, help=text); p.set_defaults(fn=fn)
        p.add_argument("root", help="the top folder of the research project (its git repository)")
        p.add_argument("--dir", default="lab", help="the Lab folder inside the project (default: lab)")
    sub.choices["init"].add_argument("--name", default=None, help="the project's name as shown in the bar (default: the folder's name)")
    sub.choices["init"].add_argument("--force", action="store_true", help="replace files that differ from the template")
    sub.choices["update"].add_argument("--take", nargs="+", metavar="FILE", help="template files to copy over the project's, as listed by update")
    for name, fn, text in (("serve", cmd_serve, "run the web app"), ("check", cmd_check, "render every page and report broken links"), ("doctor", cmd_doctor, "report optional tools and machines")):
        p = sub.add_parser(name, help=text); p.set_defaults(fn=fn)
        p.add_argument("lab", nargs="?", help="the Lab folder of the project (or set LAB_DIR)")
    sub.choices["serve"].add_argument("--port", type=int, default=None, help="instead of the port in lab.json")
    sub.choices["serve"].add_argument("--dev", action="store_true", help="for work on the app: serve app.js and app.css as they are on disk at each request (by default they are read once, at the start)")
    p = sub.add_parser("portraits", help="make portraits in four sizes from a folder of square pictures"); p.set_defaults(fn=cmd_portraits)
    p.add_argument("lab", nargs="?"); p.add_argument("folder", nargs="?")
    p.add_argument("--app", action="store_true", help="write the pictures that come with the app, not those of one project")
    p.add_argument("--quality", type=int, default=80)
    a = ap.parse_args()
    a.fn(a)
