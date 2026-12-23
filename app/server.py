"""The Research Lab: a small local web app for one research project. A dashboard (the machines of the project, what
is running), the cast of agents, and the pages of the project's Lab folder rendered from Markdown with search. No
build step: a page is rendered when it is opened.

Started through the `lab` command at the top of this repository:

    lab serve <Lab folder>     serve at http://127.0.0.1:<port of lab.json>
    lab check <Lab folder>     render every page and report broken links, then exit

Everything that belongs to the project (pages, cast.json, lab.json, state) is read from the Lab folder, see
tools/project.py. This folder holds only what is the same for every project.
"""
import html
import json
import mimetypes
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import markdown

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(APP, "tools"))
import cast as castlib  # noqa: E402  the registry of characters, their lessons and the log of their runs (tools/cast.py)
import cards  # noqa: E402  the cards of families of scripts and their flags (tools/cards.py)
import experiment  # noqa: E402  the state of an experiment and what a launch needs (tools/experiment.py)
import rules  # noqa: E402  the queue of rule runs (tools/rules.py)
import send as joblib  # noqa: E402  the jobs the Archmage hands to the Lab (tools/send.py)
import line as lines  # noqa: E402  lines of inquiry: lines.json and the Line: rows of experiment pages (tools/line.py)
import commit as commitlib  # noqa: E402  the changes of the project's repository, the proposal, the two buttons (tools/commit.py)
import chatelaine as chat  # noqa: E402  the open items, her daily looks, the briefing and the daily log (tools/chatelaine.py)
import project  # noqa: E402  the Lab folder that is served and its lab.json (tools/project.py)
from dates import eu_date, eu_text, eu_when  # noqa: E402  dates as a person reads them: 28.11.2026 (tools/dates.py)
from project import LABREL, PAGES, ROOT, STATE  # noqa: E402
import ownernote  # noqa: E402  the note for the owner that closes a review: verdict, effect, todo, level (tools/ownernote.py)
import notation_web  # noqa: E402  the change sets of the notation page: their pages, the log, the owner's buttons (app/notation_web.py, tools/notation.py)
import findings_web  # noqa: E402  the findings: a page per finding, their list, the owner's confirmation of a level (app/findings_web.py)

ASSETS = os.path.join(HERE, "assets")
WORK_TOOL = os.path.join(APP, "tools", "work.py")
GUARD = os.path.join(APP, "app", "guard.py")
SECTIONS = [("findings", "Findings"), ("experiments", "Experiments"), ("log", "Log"), ("reviews", "Reviews"), ("cards", "Cards"), ("library", "Library"), ("guide", "Guide")]
POLL_S = project.POLL_S
BOX_CMD = r'''echo "#me"; echo "$USER"
echo "#gpu"; nvidia-smi --query-gpu=index,uuid,name,memory.used,memory.total,utilization.gpu --format=csv,noheader,nounits
echo "#apps"; nvidia-smi --query-compute-apps=pid,used_memory,gpu_uuid --format=csv,noheader,nounits | while IFS=, read p m u; do echo "$(ps -o user= -p $p 2>/dev/null),$p,$m,$u"; done
echo "#load"; cat /proc/loadavg; nproc; free -g | sed -n 2p
echo "#mine"; ps -u "$USER" -o pid=,etime=,pcpu=,rss=,args= --sort=-pcpu | grep -v "ps -u\|sshd\|bash -c\|sed -n\|grep\|/usr/bin/pro " | grep "python\|\.sh" | head -n 12
echo "#end"'''
SLURM_CMD = r'''echo "#jobs"; squeue -u "$USER" -h -o "%i|%j|%T|%M|%l|%P|%b|%C|%m|%R"
echo "#nodes"; sinfo -h -N PARTS -O "Partition:14,NodeList:10,StateCompact:10,Gres:24,GresUsed:40"
echo "#done"; sacct -u "$USER" -S today -n -P -o JobID,JobName,State,Elapsed,Timelimit,ReqMem,MaxRSS,AllocCPUS,TotalCPU,Partition
echo "#end"'''
STATUS = {"hosts": {}, "updated": 0}
LOCK = threading.Lock()


# ------------------------------------------------------------------ portraits: square WebP files in several sizes
CAST_APP = os.path.join(ASSETS, "cast")
CAST_OWN = os.path.join(PAGES, "assets", "cast")   # a project's own portraits; for a name found here, only these are used
PORTRAIT = re.compile(r"([A-Za-z0-9_]+)-(\d+)\.webp")
_PORTRAITS = dict(t=0, sizes={}, files={})


def portraits():
    """({name: sizes in pixels, ascending}, {(name, size): file}); the folders are listed again at most every five seconds."""
    if time.time() - _PORTRAITS["t"] > 5:
        sizes, files = {}, {}
        for d in (CAST_APP, CAST_OWN):   # the project's folder second: its pictures replace the app's of the same name, all sizes together
            found = {}
            for f in os.listdir(d) if os.path.isdir(d) else []:
                m = PORTRAIT.fullmatch(f)
                if m:
                    found.setdefault(m.group(1), {})[int(m.group(2))] = os.path.join(d, f)
            for name, by_size in found.items():
                sizes[name] = sorted(by_size)
                files = {k: v for k, v in files.items() if k[0] != name}
                files.update({(name, z): f for z, f in by_size.items()})
        _PORTRAITS.update(t=time.time(), sizes=sizes, files=files)
    return _PORTRAITS["sizes"], _PORTRAITS["files"]


def stem(name):
    return os.path.splitext(str(name))[0]


def portrait_src(name, px):
    """(src, srcset or "") of a portrait shown px wide: the smallest file that is large enough, and the next for a dense screen."""
    z = portraits()[0].get(stem(name))
    if not z:   # no sized files under this name: the file as it is named, from the project's pages/assets/cast
        return "/assets/cast/" + str(name), ""
    pick = lambda w: next((v for v in z if v >= w), z[-1])  # noqa: E731
    a, b = pick(px), pick(2 * px)
    url = lambda v: f"/assets/cast/{stem(name)}-{v}.webp"  # noqa: E731
    return url(a), (f"{url(a)} 1x, {url(b)} 2x" if b != a else "")


def pic(name, px, attrs='alt=""'):
    """A portrait as an <img> with its sizes. The one place where the server writes such a tag; assets/app.js has the same for the browser."""
    src, srcset = portrait_src(name, px)
    return f'<img src="{E(src)}"' + (f' srcset="{E(srcset)}"' if srcset else "") + f' width="{px}" height="{px}" {attrs}>'


MD_IMG = re.compile(r"<img\b[^>]*>")
MD_SRC = re.compile(r'src="[^"]*assets/cast/([A-Za-z0-9_]+?)(?:-\d+)?\.(?:jpe?g|png|webp)"')


def portraits_in(body):
    """In a rendered page, give each portrait written as assets/cast/<name>.jpg (or .webp) its sized files, by its width."""
    def fix(m):
        tag = m.group(0); s = MD_SRC.search(tag)
        if not s or s.group(1) not in portraits()[0]:
            return tag
        w = re.search(r'width="(\d+)"', tag); px = int(w.group(1)) if w else 256
        src, srcset = portrait_src(s.group(1), px)
        tag = tag.replace(s.group(0), f'src="{E(src)}"' + (f' srcset="{E(srcset)}"' if srcset else ""))
        return tag if not w or "height=" in tag else tag.replace(w.group(0), w.group(0) + f' height="{px}"')
    return MD_IMG.sub(fix, body)


def machines_cfg():
    return project.config()["machines"]


def probe_cmd(m):
    """The one command sent to a machine. The partition names come from lab.json and were checked there (tools/project.py)."""
    if m["kind"] == "box":
        return BOX_CMD
    return SLURM_CMD.replace("PARTS", ("-p " + ",".join(m["partitions"])) if m["partitions"] else "")


# ------------------------------------------------------------------ compute status
def ssh(alias, cmd, timeout=20):
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "RemoteCommand=none", "-o", "RequestTTY=no", "-o", "ForwardX11=no", alias, cmd],
                       capture_output=True, text=True, timeout=timeout)
    if "#end" not in r.stdout:
        raise RuntimeError((r.stderr or r.stdout).strip().splitlines()[-1] if (r.stderr or r.stdout).strip() else "no answer")
    return r.stdout


def blocks(out):
    b, cur = {}, None
    for ln in out.splitlines():
        if ln.startswith("#"):
            cur = ln[1:].strip(); b[cur] = []
        elif cur and ln.strip():
            b[cur].append(ln)
    return b


def secs(s):
    """Slurm and ps durations: [D-]HH:MM:SS or MM:SS(.fff)."""
    if not s or s in ("UNLIMITED", "Partition_Limit"):
        return 0.0
    d = 0
    if "-" in s:
        d, s = s.split("-", 1)
    p = [float(x) for x in s.split(":")]
    while len(p) < 3:
        p.insert(0, 0.0)
    return int(d) * 86400 + p[0] * 3600 + p[1] * 60 + p[2]


def mem_gb(s):
    m = re.match(r"([\d.]+)([KMGT]?)", s or "")
    return float(m.group(1)) * {"K": 1 / 1048576, "M": 1 / 1024, "G": 1, "T": 1024, "": 1 / 1073741824}[m.group(2)] if m else 0.0


def probe_box(out):
    b = blocks(out)
    gpus, by_uuid = [], {}
    for ln in b.get("gpu", []):
        i, uuid, name, mu, mt, ut = [x.strip() for x in ln.split(",")]
        g = dict(index=int(i), name=name.replace("NVIDIA ", "").replace("GeForce ", ""), mem_used=float(mu) / 1024, mem_total=float(mt) / 1024, util=float(ut), users=[])
        gpus.append(g); by_uuid[uuid] = g
    for ln in b.get("apps", []):
        u, pid, m, uuid = [x.strip() for x in ln.split(",")]
        if uuid in by_uuid:
            by_uuid[uuid]["users"].append(dict(user=u or "?", gb=float(m) / 1024))
    ld = b.get("load", ["0 0 0", "1", "Mem: 0 0 0"])
    load1 = float(ld[0].split()[0]); cores = int(ld[1]); mem = ld[2].split()
    mine = []
    for ln in b.get("mine", []):
        p = ln.split(None, 4)
        if len(p) == 5:
            mine.append(dict(pid=p[0], elapsed=p[1], cpu=float(p[2]), gb=float(p[3]) / 1048576, cmd=re.sub(r"^\S*/(python\S*)\s+(-u\s+)?", "", p[4])[:90]))
    free = [g for g in gpus if g["mem_used"] < 1.0 and g["util"] < 10]
    me = (b.get("me") or [""])[0].strip()
    for g in gpus:
        for u in g["users"]:
            u["mine"] = u["user"] == me
    my_work = any(p["cpu"] >= 10 and secs(p["elapsed"]) >= 60 for p in mine) or any(u["mine"] for g in gpus for u in g["users"])
    all_free = len(free) == len(gpus) and load1 < 0.25 * cores
    state = "free" if all_free else ("partly free" if free else "busy")
    dot = "mine" if my_work else ("free" if all_free else "other")
    say = "running my work" if my_work else ("free" if all_free else ("partly free: " + f"{len(free)} of {len(gpus)} GPUs" if free else "busy with other people's work"))
    return dict(ok=True, gpus=gpus, load=load1, cores=cores, mem_total=float(mem[1]), mem_used=float(mem[2]), mine=mine, state=state, dot=dot, say=say, free_gpus=len(free))


def probe_slurm(out):
    b = blocks(out)
    jobs = []
    for ln in b.get("jobs", []):
        p = ln.split("|")
        jobs.append(dict(id=p[0], name=p[1], state=p[2].lower(), elapsed=p[3], limit=p[4], partition=p[5], gres=p[6].replace("gres/", ""), cpus=p[7], mem=p[8], where=p[9]))
    parts = {}
    for ln in b.get("nodes", []):
        p = ln.split()
        if len(p) < 5:
            continue
        part, node, st, gres, used = p[0].rstrip("*"), p[1], p[2], p[3], p[4]
        tot = sum(int(x) for x in re.findall(r"gpu:[^:,(]*:?(\d+)", gres)); us = sum(int(x) for x in re.findall(r"gpu:[^:,(]*:?(\d+)", used))
        d = parts.setdefault(part, dict(total=0, free=0, nodes=0))
        d["nodes"] += 1
        if not any(s in st for s in ("down", "drain", "maint", "resv")):
            d["total"] += tot; d["free"] += max(tot - us, 0)
    done, cur = [], None
    for ln in b.get("done", []):
        p = ln.split("|")
        if len(p) < 10:
            continue
        if "." not in p[0]:
            cur = dict(id=p[0], name=p[1], state=p[2].split()[0].lower(), elapsed=p[3], limit=p[4], req_gb=mem_gb(p[5]), max_gb=0.0, cpus=int(p[7] or 1), cpu_s=secs(p[8]), partition=p[9])
            done.append(cur)
        elif cur is not None:
            cur["max_gb"] = max(cur["max_gb"], mem_gb(p[6]))
    for j in done:
        el, lim = secs(j["elapsed"]), secs(j["limit"])
        j["mem_frac"] = j["max_gb"] / j["req_gb"] if j["req_gb"] else None
        j["time_frac"] = el / lim if lim else None
        j["cpu_frac"] = j["cpu_s"] / (el * j["cpus"]) if el * j["cpus"] else None
        j["flags"] = []
        if j["state"] == "completed" and el > 120:
            if j["mem_frac"] is not None and j["max_gb"] > 0 and j["mem_frac"] < 0.35:
                j["flags"].append(f"asked {j['req_gb']:.0f} GB, used {j['max_gb']:.1f}")
            if j["time_frac"] is not None and j["time_frac"] < 0.35:
                j["flags"].append(f"asked {j['limit']}, ran {j['elapsed']}")
            if j["cpu_frac"] is not None and j["cpus"] > 1 and j["cpu_frac"] < 0.35:
                j["flags"].append(f"{j['cpus']} cores asked, {j['cpu_frac'] * j['cpus']:.1f} used")
    done = [j for j in done if j["state"] not in ("running", "pending")][-14:][::-1]
    run = sum(j["state"] == "running" for j in jobs)
    free_g = sum(d["free"] for d in parts.values())
    dot = "mine" if jobs else ("free" if free_g else "other")
    say = (f"{run} of my jobs running" + (f", {len(jobs) - run} waiting" if len(jobs) > run else "")) if jobs else (f"{free_g} GPUs free" if free_g else "no GPU free")
    return dict(ok=True, jobs=jobs, parts=parts, done=done, dot=dot, say=say, state=f"{run} of my jobs running" if run else "no jobs of mine", gpus_in_use=sum(int(re.search(r"(\d+)$", j["gres"]).group(1)) if re.search(r"(\d+)$", j["gres"]) else 0 for j in jobs if j["state"] == "running"))


def work_file():
    """Entries written by agents with tools/work.py: running ones, and those that ended today."""
    try:
        items = json.load(open(os.path.join(STATE, "work.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out, today = [], time.strftime("%Y-%m-%d")
    past, logs = {}, {}

    def origin(w):
        """Who started it and why: from the entry, else from the record of the run in the log (the chat writes it there)."""
        if w.get("sent_by") or not w.get("run") or not re.fullmatch(r"[a-z]+", str(w.get("who") or "")):
            return {}
        if w["who"] not in logs:
            logs[w["who"]] = {r.get("run"): r for r in castlib.log_read(w["who"])}
        r = logs[w["who"]].get(w["run"]) or {}
        return {k: r[k] for k in ("sent_by", "because", "page") if r.get(k)}
    for w in items:
        if w.get("ended") and w.get("status") == "done":
            past.setdefault(w["name"], []).append(w["ended"] - (w.get("started") or w["ended"]))
    for w in items:
        st, en = w.get("started") or 0, w.get("ended")
        if en is not None and time.strftime("%Y-%m-%d", time.localtime(en)) != today:
            continue
        mins = ((en or time.time()) - st) / 60
        dur = f"{mins:.0f} min" if mins < 90 else f"{mins / 60:.1f} h"
        w = dict(w, since=(f"ran {dur}, ended " + time.strftime("%H:%M", time.localtime(en))) if en else ("since " + time.strftime("%H:%M", time.localtime(st)) + f", {dur}"))
        w["typical"] = sum(past[w["name"]]) / len(past[w["name"]]) if past.get(w["name"]) else 300
        w.update(origin(w))
        out.append(w)
    return out[::-1]


NEWS_FILE = os.path.join(STATE, "news.json")
PREV = {}


def news_today():
    """What the Herald has announced today: machine and job events found between two checks."""
    try:
        items = json.load(open(NEWS_FILE, encoding="utf-8"))
    except (OSError, ValueError):
        return []
    today = time.strftime("%Y-%m-%d")
    return [n for n in items if time.strftime("%Y-%m-%d", time.localtime(n.get("ended", 0))) == today]


def snapshot(h):
    if not h.get("ok"):
        return dict(ok=False)
    if h.get("kind") == "slurm":
        return dict(ok=True, kind="slurm", jobs={j["id"]: j["name"] for j in h["jobs"]})
    return dict(ok=True, kind="box", busy={p["pid"]: (p["cmd"], p["elapsed"]) for p in h["mine"] if p["cpu"] >= 10}, pids={p["pid"] for p in h["mine"]})


def news_update(prev, hosts):
    """Compare the last check with this one and return sentences for what changed."""
    out = []
    for name, h in hosts.items():
        p, c = prev.get(name), snapshot(h)
        if p is None:
            continue
        if p["ok"] and not c["ok"]:
            out.append((name, f"{name} does not answer since {time.strftime('%H:%M')}."))
        elif not p["ok"] and c["ok"]:
            out.append((name, f"{name} answers again."))
        elif c["ok"] and c.get("kind") == "slurm":
            gone = [i for i in p.get("jobs", {}) if i not in c["jobs"]]
            done = {j["id"]: j for j in h.get("done", [])}
            if len(gone) == 1:
                j = done.get(gone[0])
                t = f"The job {p['jobs'][gone[0]]} on {name} has ended" + (f": {j['state']}, after {j['elapsed']}." if j else ".")
                if j and j.get("flags"):
                    t += " It asked for more than it used (" + "; ".join(j["flags"]) + "). The Vaultwarden has the details."
                out.append((name, t))
            elif gone:
                st = [done[i]["state"] for i in gone if i in done]
                bad = sum(x != "completed" for x in st)
                out.append((name, f"{len(gone)} jobs on {name} have ended: {len(st) - bad} completed" + (f", {bad} did not" if bad else "") + "."))
        elif c["ok"]:
            for pid, (cmd, el) in p.get("busy", {}).items():
                if pid not in c["pids"] and secs(el) >= 120:
                    out.append((name, f"A job on {name} has ended after {el}: {cmd[:70]}"))
    return out


def poll_once():
    machines = machines_cfg()

    def one(h):
        err = "not reachable"
        for alias in h["ssh"]:
            try:
                out = ssh(alias, probe_cmd(h))
                r = probe_box(out) if h["kind"] == "box" else probe_slurm(out)
                r.update(kind=h["kind"], via=alias, fallback=alias != h["ssh"][0], checked=time.time())
                with LOCK:
                    STATUS["hosts"][h["name"]] = r
                return
            except Exception as e:  # noqa: BLE001
                err = str(e)[:140]
        with LOCK:
            old = STATUS["hosts"].get(h["name"], {})
            STATUS["hosts"][h["name"]] = dict(ok=False, kind=h["kind"], error=err, checked=time.time(), last_ok=old.get("checked") if old.get("ok") else old.get("last_ok"))
    ts = [threading.Thread(target=one, args=(h,), daemon=True) for h in machines]
    [t.start() for t in ts]; [t.join() for t in ts]
    with LOCK:
        for gone in set(STATUS["hosts"]) - {h["name"] for h in machines}:   # taken out of lab.json since the last check
            del STATUS["hosts"][gone]; PREV.pop(gone, None)
        STATUS["updated"] = time.time()
        hosts = dict(STATUS["hosts"])
    try:
        events = news_update(PREV, hosts)
        PREV.update({n: snapshot(h) for n, h in hosts.items()})
        if events:
            now = time.time()
            items = news_today() + [dict(name="News", kind="news", who="herald", where=w, status="done", started=now + k * 0.001, ended=now, say=t) for k, (w, t) in enumerate(events)]
            castlib.write_atomic(NEWS_FILE, json.dumps(items[-40:], indent=1))
    except Exception:  # noqa: BLE001
        pass


def poller():
    while True:
        try:
            poll_once()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(POLL_S)


# ------------------------------------------------------------------ pages
def title_of(path):
    try:
        for ln in open(path, encoding="utf-8"):
            if ln.startswith("# "):
                return ln[2:].strip()
    except OSError:
        pass
    return os.path.basename(os.path.dirname(path)) if path.endswith("index.md") else os.path.basename(path)[:-3]


def section_pages(sec):
    """(url, title) of the pages of a section: files and folders with an index.md; newest first where names start with a date."""
    d = os.path.join(PAGES, sec); out = []
    for n in sorted(os.listdir(d), reverse=True) if os.path.isdir(d) else []:
        p = os.path.join(d, n)
        if n == "index.md" or n.startswith("."):
            continue
        if os.path.isdir(p) and os.path.exists(os.path.join(p, "index.md")):
            out.append((f"/{sec}/{n}/index.md", title_of(os.path.join(p, "index.md"))))
        elif n.endswith(".md"):
            out.append((f"/{sec}/{n}", title_of(p)))
    if not re.match(r"\d{4}-", out[0][0].split("/")[2]) if out else False:
        out.sort(key=lambda t: t[1])
    return out


# ------------------------------------------------------------------ the left panel: a map of the project, grouped by line of inquiry
# One shape per state, so that color is not the only sign (the marks of the design page "Today first").
MARK = {
    "approval": '<path d="M6 .6 11.4 6 6 11.4 .6 6z" fill="currentColor"/>',
    "ready": '<path d="M6 1.4 10.6 6 6 10.6 1.4 6z" fill="none" stroke="currentColor" stroke-width="1.5"/>',
    "running": '<circle cx="6" cy="6" r="4.6" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M6 6V1.4A4.6 4.6 0 0 1 10.6 6z" fill="currentColor"/>',
    "ran": '<circle cx="6" cy="6" r="4.6" fill="none" stroke="currentColor" stroke-width="1.6"/><circle cx="6" cy="6" r="1.9" fill="currentColor"/>',
    "scored": '<circle cx="6" cy="6" r="3.9" fill="currentColor"/>',
    "audited": '<circle cx="6" cy="6" r="5.6" fill="currentColor"/><path class="cut" d="M3.3 6.2 5.2 8.1 8.8 4.2" fill="none" stroke-width="1.7"/>',
    "problems": '<path d="M6 .8 11.5 10.9H.5z" fill="currentColor"/><path class="cut" d="M6 4.4v3.2M6 8.9v.4" fill="none" stroke-width="1.5"/>',
    "failed": '<path d="M2.2 2.2 9.8 9.8M9.8 2.2 2.2 9.8" fill="none" stroke="currentColor" stroke-width="2.1"/>',
    "notstarted": '<circle cx="6" cy="6" r="4.2" fill="none" stroke="currentColor" stroke-width="1.4" stroke-dasharray="2.2 1.6"/>',
    "doc": '<path d="M2.7 1.2h4.4l2.2 2.2v7.4H2.7z" fill="none" stroke="currentColor" stroke-width="1.2"/><path d="M4.4 6h3.2M4.4 8h3.2" fill="none" stroke="currentColor" stroke-width="1"/>',
    "belief": '<path d="M6 .9 7.5 4.3l3.7.4-2.8 2.5.8 3.7L6 9l-3.2 1.9.8-3.7L.8 4.7l3.7-.4z" fill="currentColor"/>',
    "chev": '<path d="M4 2.5 8.5 6 4 9.5z" fill="currentColor"/>',
    "srch": '<circle cx="5.2" cy="5.2" r="3.4" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M7.8 7.8 11 11" fill="none" stroke="currentColor" stroke-width="1.6"/>',
    "now": '<circle cx="6" cy="6" r="4.9" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M6 3.2V6l2 1.4" fill="none" stroke="currentColor" stroke-width="1.4"/>',
    "lines": '<path d="M2 2.5h8M2 6h8M2 9.5h5" fill="none" stroke="currentColor" stroke-width="1.5"/>',
    "log": '<rect x="1.6" y="2.4" width="8.8" height="8" rx="1" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M1.6 5h8.8M4 1v2.4M8 1v2.4" fill="none" stroke="currentColor" stroke-width="1.3"/>',
    "prop": '<path d="M2 2.5h5M2 6h3.5M2 9.5h3" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M7.6 6.3c0-1.3 2.6-1.1 2.6-2.6 0-.9-.6-1.4-1.4-1.4-.7 0-1.2.4-1.4 1" fill="none" stroke="currentColor" stroke-width="1.3"/><circle cx="8.9" cy="9.6" r=".85" fill="currentColor"/>',
    "free": '<path d="M2.7 1.2h4.4l2.2 2.2v7.4H2.7z" fill="none" stroke="currentColor" stroke-width="1.2" stroke-dasharray="1.6 1.2"/>',
    "closed": '<rect x="1.2" y="2" width="9.6" height="2.6" rx=".6" fill="none" stroke="currentColor" stroke-width="1.2"/><path d="M2.2 4.6v5.6h7.6V4.6M4.6 6.8h2.8" fill="none" stroke="currentColor" stroke-width="1.2"/>',
    "ref": '<path d="M1.2 2.4h3.4c.7 0 1.1.3 1.4.8.3-.5.7-.8 1.4-.8h3.4v7.6H7.2c-.6 0-1 .2-1.2.6-.2-.4-.6-.6-1.2-.6H1.2z" fill="none" stroke="currentColor" stroke-width="1.2"/>',
    # the four research tabs of the panel and the gear of the Lab's own pages
    # an investigation: a path forks, one lead is crossed off, the other reaches its answer (the dot); it opens downward, clear of the badge
    "inv": '<path d="M6 1V4.6L8.3 6.9M6 4.6 4.3 6.3" fill="none" stroke="currentColor" stroke-width="1.25" stroke-linecap="round" stroke-linejoin="round"/>'
           '<path d="M1.6 8l2.2 2.2M3.8 8l-2.2 2.2" fill="none" stroke="currentColor" stroke-width="1.15" stroke-linecap="round"/><circle cx="9.2" cy="9.1" r="1.8" fill="currentColor"/>',
    "flask": '<path d="M4.4 1h3.2M4.9 1v3.3L1.6 10c-.3.5 0 1 .6 1h7.6c.6 0 .9-.5.6-1L7.1 4.3V1" fill="none" stroke="currentColor" stroke-width="1.2" stroke-linejoin="round" stroke-linecap="round"/>'
             '<path d="M2.9 7.8h6.2l1.3 2.3c.1.3 0 .5-.4.5H2c-.4 0-.5-.2-.4-.5z" fill="currentColor" opacity=".55"/>',
    "bulb": '<path d="M6 .9a3.6 3.6 0 0 0-2.2 6.5c.4.3.6.7.6 1.1v.4h3.2v-.4c0-.4.2-.8.6-1.1A3.6 3.6 0 0 0 6 .9z" fill="none" stroke="currentColor" stroke-width="1.15" stroke-linejoin="round"/>'
            '<path d="M4.5 10.2h3M5 11.3h2" fill="none" stroke="currentColor" stroke-width="1.1" stroke-linecap="round"/>',
    "book": '<path d="M2 1.3h6.8c.4 0 .7.3.7.7v8.9H2.9c-.5 0-.9-.4-.9-.9z" fill="none" stroke="currentColor" stroke-width="1.15" stroke-linejoin="round"/>'
            '<path d="M2 10c0-.5.4-.9.9-.9h6.6M4.2 1.3v7.8" fill="none" stroke="currentColor" stroke-width="1.1"/>',
    "gear": '<path d="M6 .8l.8 1.3 1.5-.3.3 1.5 1.3.8-.6 1.4.6 1.4-1.3.8-.3 1.5-1.5-.3L6 10.2l-.8-1.3-1.5.3-.3-1.5-1.3-.8.6-1.4-.6-1.4 1.3-.8.3-1.5 1.5.3z" transform="translate(0 .5)" fill="none" stroke="currentColor" stroke-width="1.1" stroke-linejoin="round"/>'
            '<circle cx="6" cy="6" r="1.6" fill="none" stroke="currentColor" stroke-width="1.1"/>',
    # the toggles of the left panel and of the chat: a window with its pane on that side
    "pane-l": '<rect x="1" y="1.8" width="10" height="8.4" rx="1.6" fill="none" stroke="currentColor" stroke-width="1.1"/><path d="M4.4 2.2v7.6" stroke="currentColor" stroke-width="1.1"/><path d="M1.6 2.4h2.8v7.2H1.6z" fill="currentColor" opacity=".35"/>',
    "pane-r": '<rect x="1" y="1.8" width="10" height="8.4" rx="1.6" fill="none" stroke="currentColor" stroke-width="1.1"/><path d="M7.6 2.2v7.6" stroke="currentColor" stroke-width="1.1"/><path d="M7.6 2.4h2.8v7.2H7.6z" fill="currentColor" opacity=".35"/>',
}
STATE_WORDS = {"approval": "waits for your approval", "ready": "declared ready, waits for the Judge or a flag", "running": "running", "ran": "ran, not scored yet",
               "scored": "scored, not yet audited", "audited": "audited", "problems": "the audit found problems", "failed": "the start command failed",
               "notstarted": "not started", "older": "scored before the Lab kept a record"}
STATE_SHORT = {"approval": "waits for you", "ready": "ready", "running": "running", "ran": "ran", "scored": "scored", "audited": "audited", "problems": "problems found",
               "failed": "failed", "notstarted": "not started", "older": "scored"}
_EXPX = dict(key=None, value=None)


def mark(kind, cls=""):
    k = "scored" if kind == "older" else kind
    return f'<svg class="m m-{k}{" " + cls if cls else ""}" viewBox="0 0 12 12" aria-hidden="true">{MARK[k]}</svg>'


def _mt(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0


def exp_sig():
    """What the index of experiments is computed from: it is computed again when any of it changed."""
    sig = [_mt(lines.FILE), _mt(experiment.FILE), _mt(rules.FILE), _mt(os.path.join(PAGES, "experiments", "index.md")), time.strftime("%Y-%m-%d")]
    sig += [(n, _mt(lines.page_path(n))) for n in lines.experiments()]
    logd = os.path.dirname(castlib.log_path("x"))
    sig += [(f, _mt(os.path.join(logd, f))) for f in (sorted(os.listdir(logd)) if os.path.isdir(logd) else []) if f.endswith(".jsonl")]
    return tuple(sig)


def first_sentence(text, n=220):
    t = " ".join(re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", re.sub(r"[*_`]", "", text or "")).split())
    m = re.match(r"(.+?[.?!])(\s|$)", t)
    t = m.group(1) if m else t
    return t if len(t) <= n else t[:n - 1].rstrip() + "…"


def clip(text, n):
    """The text on one line, cut at about n characters on a word boundary."""
    t = " ".join((text or "").split())
    if len(t) <= n:
        return t
    cut = t[:n + 1].rsplit(" ", 1)[0] if " " in t[:n + 1] else t[:n]
    return cut.rstrip(",;:–—-( ") + "…"


def sentences(text):
    """The sentences of a short text without markdown, in order."""
    t = " ".join(re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", re.sub(r"[*_`]", "", text or "")).split())
    return [s for s in re.split(r"(?<=[.?!])\s+(?=[A-Z0-9“\"(\[])", t) if s]


def one_line(text, n):
    """The first sentence of a text, cut at about n characters on a word boundary."""
    s = sentences(text)
    return clip(s[0] if s else "", n)


def head_rest(text, k=2):
    """The first k sentences of a text, and the rest (empty when there is none)."""
    s = sentences(text)
    return " ".join(s[:k]), " ".join(s[k:])


def fold_text(text, k=2, label="Read the whole reply"):
    """A reply shown by its first k sentences, with the rest under a closed fold."""
    h, r = head_rest(text, k)
    return f"<p>{E(h)}</p>" + (f'<details class="more"><summary>{E(label)}</summary><p>{E(r)}</p></details>' if r else "")


def exp_index():
    """Every experiment page as the panel and the line pages need it, by folder name: title, state, line, the times
    of its last change and of a ruling "flag" or "return", what it asked and how it ended. Computed again only when
    a page, the record of experiments, a log of the reviewers or lines.json changed."""
    key = exp_sig()
    if _EXPX["key"] == key:
        return _EXPX["value"]
    d, recs, reg = lines.load(), experiment.load(), castlib.registry()
    by_page = {}
    for cid, c in reg.items():
        if c.get("kind") == "reviewer":
            for r in castlib.log_read(cid):
                if r.get("page"):
                    by_page.setdefault(r["page"], []).append(r)
    outcomes = {u: o for _, u, _, o in experiment_rows()}
    today = time.strftime("%Y-%m-%d")
    out = {}
    for name in lines.experiments():
        page = f"experiments/{name}/index.md"
        text = read_text(os.path.join(PAGES, page))
        title = next((ln[2:].strip() for ln in text.splitlines() if ln.startswith("# ")), name)
        rec = recs.get(name) if isinstance(recs.get(name), dict) else {}
        ln, rd, scored = rec.get("launch") or {}, rec.get("ready") or {}, rec.get("scored")
        revs = sorted(by_page.get(page, []), key=lambda r: r.get("ended") or 0)
        ruled = [r for r in revs if r.get("ended") and r.get("ruling")]
        audit = next((r for r in reversed(ruled) if r.get("who") == "audit" and r["ruling"] in ("fine", "flag", "return") and scored and r["ended"] >= scored), None)
        older, sline = False, None
        if rec.get("withdrawn") and not scored:   # withdrawn (experiment.py withdraw): out of the queue, not in flight
            state = "notstarted"
        elif rd and not rd.get("done"):
            try:
                est = experiment.status(name)
                state, sline = ("approval" if est["offer"] else "ready"), experiment.state_line(est)
            except Exception:  # noqa: BLE001
                state = "ready"
        elif ln and not rec.get("ended"):
            state = "running"
        elif ln and ln.get("exit") not in (0, None) and not scored:
            state = "failed"
        elif scored:
            state = "audited" if audit and audit["ruling"] == "fine" else "problems" if audit else "scored"
        elif (not rec and (experiment.section(text, "Scored") or experiment.section(text, "Results"))) or (not ln and not rd and experiment.section(text, "Scored")):
            state, older = "older", True
        elif ln:
            state = "ran"
        else:
            state = "notstarted"
        corr = _mt(os.path.join(PAGES, page)) if re.search(r"^## +Corrections?\b", text, re.M) else 0
        changed = max([scored or 0, ln.get("t") or 0, rec.get("ended") or 0, ln.get("exit_t") or 0, corr] + [r["ended"] for r in ruled])
        problem_t = max([r["ended"] for r in ruled if r["ruling"] in ("flag", "return")] or [0])
        pl = lines.page_lines(d, name, text)
        prop = pl["proposed"] or {}
        lead = next((p for p in re.split(r"\n\s*\n", text.split("\n## ", 1)[0]) if p.strip() and not p.lstrip().startswith(("#", "Line", "Also", "Repeats", "*Repeats", "**Repeats"))), "")
        asked = next((s.strip() for s in re.findall(r"[^.?!]*\?", re.sub(r"\s+", " ", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", experiment.section(text, "Question"))))), "")
        if sline is None and rec.get("withdrawn") and not scored:   # withdrawn (experiment.py withdraw): out of the queue, not in flight
            sline = "withdrawn: " + str((rec.get("withdrawn") or {}).get("reason") or "no reason given")
        if sline is None:   # one line of state (experiment.state_line); read in full only where it says more than the state
            try:
                sline = experiment.state_line(experiment.status(name)) if state in ("running", "ran", "failed") else "being prepared" if state == "notstarted" else "scored"
            except Exception:  # noqa: BLE001
                sline = STATE_WORDS.get(state, state)
        out[name] = dict(name=name, url="/" + page, page=page, title=title, state=state, older=older, sline=sline, date=name[:10] if re.match(r"\d{4}-\d\d-\d\d", name) else "",
                         changed=changed, problem_t=problem_t, scored=scored, scored_today=bool(scored and time.strftime("%Y-%m-%d", time.localtime(scored)) == today),
                         audit=None if older or not scored else ("ok" if audit and audit["ruling"] == "fine" else "bad" if audit else "none"),
                         line=pl["line"], also=pl["also"], line_row=pl["line_row"], also_row=pl["also_row"], pline=prop.get("line"), palso=prop.get("also"),
                         repeats=experiment.repeats_of(text), launched=ln.get("t") or 0, flags=[e.get("id") for e in rd.get("flags") or []],
                         asked=first_sentence(asked or title), outcome=outcomes.get("/" + page) or first_sentence(re.sub(r"^\*\*[^*]*\*\*\s*", "", lead.strip()), 240))
    _EXPX.update(key=key, value=out)
    return out


def exp_order(names, X):
    """Newest first: by the date in the folder name, then by the launch."""
    return sorted(names, key=lambda n: (X[n]["date"], X[n]["launched"] or X[n]["scored"] or 0, n), reverse=True)


def with_repeats(names, X):
    """(name, indented) in order: a run, then the runs that repeat it right under it, indented."""
    have, kids = set(names), {}
    for n in names:
        r = X[n]["repeats"]
        if r and r in have and r != n:
            kids.setdefault(r, []).append(n)
    out, done = [], set()

    def put(n, depth):
        if n in done:
            return
        done.add(n); out.append((n, depth))
        for k in exp_order(kids.get(n, []), X):
            put(k, depth + 1)
    for n in exp_order(names, X):
        if not (X[n]["repeats"] in have and X[n]["repeats"] != n):
            put(n, 0)
    for n in exp_order(names, X):   # a cycle of repeats: shown flat
        put(n, 0)
    return out


def placed(e):
    """The line a page is shown under in the panel: its own row, else what is proposed for it. (main, second, main is proposed)."""
    return (e["line"] or e["pline"]), (e["also"] or e["palso"]), not e["line"] and bool(e["pline"])


def nav_row(e, cur, cls="", tag="", sub=None, tip=""):
    on = " on" if e["url"] == cur else ""
    st = "older" if e["older"] else e["state"]
    d = f'<span class="d">{sub}</span>' if sub else ""
    day = f' data-date="{eu_date(e["date"], year=False)}"' if e.get("date") else ""
    return (f'<a class="r{on}{" " + cls if cls else ""}{" two" if sub else ""}" href="{E(e["url"])}" title="{E(e["title"])} ({E(STATE_WORDS[st])}){E(tip)}" data-t="{E(e["title"].lower())}" '
            f'data-ch="{e["changed"]:.0f}" data-pb="{e["problem_t"]:.0f}"{day}>{mark(st)}<span class="t">{E(e["title"])}</span><span class="x">{tag}<i class="u" hidden></i></span>{d}</a>')


def q_hue(d):
    """The hue of each question (0..7, by its place in the list of questions): the small squares of the panel."""
    return {x["id"]: i % 8 for i, x in enumerate(d["lines"])}


def day_words(day):
    """28.11.2026: the header of a day in the Experiments tab (the group's name, so always with the year)."""
    return eu_date(day)


def lib_key(title, url):
    """The order of the Library: by first author, then year (titles read "Author Year: ...")."""
    m = re.match(r"\s*([^\W\d][\w'-]*)\D*?(\d{4})", title)
    return (m.group(1).lower(), m.group(2)) if m else (os.path.basename(url).lower(), "")


def research_tabs(X, L, hue, cur, cur_name):
    """The sections of the tabs Experiments, Findings and Library.
    An experiment row here repeats one of the Questions tab (class dup): the filter shows it there, not here."""
    def qsq(qid):
        x = L.get(qid)
        return f'<i class="qsq" style="--qh: var(--q{hue[qid]})" title="Investigation: {E(x["title"])}"></i>' if x else ""
    out = []
    # Experiments: by day, newest first; a day's diary linked from its header
    by_day = {}
    for n, e in X.items():
        by_day.setdefault(e["date"] or "", []).append(n)
    diaries = {m.group(1): u for u, _ in section_pages("log") for m in [re.fullmatch(r"/log/(\d{4}-\d\d-\d\d)\.md", u)] if m}
    days = sorted(set(by_day) | set(diaries), key=lambda d: d or "0", reverse=True)
    newest = next((d for d in days if d and by_day.get(d)), "")   # the newest day that has experiments
    cur_day = X[cur_name]["date"] if cur_name in X else next((d for d, u in diaries.items() if u == cur), None)
    groups = []
    for d in days:
        names = by_day.get(d, [])
        rows = []
        for n, depth in with_repeats(names, X):
            e = X[n]
            q = placed(e)[0]
            rows.append(nav_row(e, cur, "dup" + (" sub" if depth else ""), qsq(q), tip=f' · investigation: {L[q]["title"]}' if q in L else " · not in an investigation yet"))
        label = day_words(d) if d else "Undated"
        di = diaries.get(d)
        dl = (f'<a class="dy{" on" if di == cur else ""}" href="{E(di)}" title="The diary of {E(label)}" aria-label="The diary of {E(label)}">diary</a>') if di else ""
        here = d == cur_day
        opened = " data-cur open" if here else " open" if d == newest else ""
        groups.append(f'<details class="lg sg day{"" if names else " empty"}" data-k="day:{E(d or "none")}"{opened}><summary class="lh" title="{E(label)}: {len(names)} experiment{"s" if len(names) != 1 else ""}">'
                      f'{mark("chev", "fold")}<span class="t" data-t="{E(label.lower())} diary">{E(label)}</span><span class="x">{dl}<i class="u" hidden></i><span class="cnt">{len(names)}</span></span></summary>'
                      f'<div class="lb">{"".join(rows)}</div></details>')
    out.append(f'<section class="ng" id="nav-exps" data-sec="experiments"><div class="gh">{mark("flask")}<span>Experiments</span><i>{len(X)}</i></div>{"".join(groups)}</section>')
    # Findings: one row each, with the question(s) whose answer it holds
    of = {}
    for x in L.values():
        if x.get("findings"):
            of.setdefault("/" + x["findings"], []).append(x["id"])
    rows = findings_web.nav_rows(cur) or []
    fd_on = bool(rows)
    for u, t in section_pages("findings") if not fd_on else [(u, t) for u, t in section_pages("findings") if not findings_web.read(u.rsplit("/", 1)[-1][:-3]) and not u.endswith("/order.md")]:
        qs = of.get(u, [])
        tip = (" · investigation: " + "; ".join(L[q]["title"] for q in qs)) if qs else ""
        sub = (E(L[qs[0]]["title"]) + (f" +{len(qs) - 1}" if len(qs) > 1 else "")) if qs else ""
        rows.append(f'<a class="r fdr{" on" if u == cur else ""}{" two" if qs else ""}" href="{E(u)}" title="{E(t)}{E(tip)}" data-t="{E(t.lower())} {E(sub.lower())}" data-ch="{_mt(os.path.join(PAGES, u.lstrip("/"))):.0f}">'
                    f'{mark("belief")}<span class="t">{E(t)}</span><span class="x">{"".join(qsq(q) for q in qs)}<i class="u" hidden></i></span>'
                    + (f'<span class="d">{sub}</span>' if qs else "") + "</a>")
    out.append(f'<section class="ng" id="nav-finds" data-sec="findings"><div class="gh">{mark("bulb")}<span><a href="/findings/index.md">Findings</a></span><i>{len(rows)}</i></div>'
               + ("".join(rows) or '<p class="nav-none">No findings page yet.</p>') + "</section>")
    # Library: the Librarian's notes, by first author then year
    notes = sorted(section_pages("library"), key=lambda p: lib_key(p[1], p[0]))
    rows = [f'<a class="r lf{" on" if cur == "/library/index.md" else ""}" href="/library/index.md" title="The front page of the Library" data-t="library front page">{mark("book")}<span class="t">Library front page</span><span class="x"></span></a>']
    rows += [f'<a class="r{" on" if u == cur else ""}" href="{E(u)}" title="{E(t)}" data-t="{E(t.lower())}">{mark("doc")}<span class="t">{E(t)}</span><span class="x"></span></a>' for u, t in notes]
    out.append(f'<section class="ng" id="nav-lib" data-sec="library"><div class="gh">{mark("book")}<span>Library</span><i>{len(notes)}</i></div>{"".join(rows)}</section>')
    return out


def nav_html(cur):
    """The left panel. From the top: the one search, the row of tabs (Now when something is in flight, Questions,
    Experiments, Findings, Library) over the card of the chosen tab, and at the bottom the link to /settings, where the
    Lab's own pages are. Which groups are folded is remembered in the browser."""
    X, d = exp_index(), lines.load()
    L = {x["id"]: x for x in d["lines"]}
    hue = q_hue(d)
    cur_name = experiment.name_of(cur.lstrip("/"))
    cur_lines = set()
    if cur_name in X:
        m, a, _ = placed(X[cur_name])
        cur_lines |= {m, a} - {None}
    lm = re.fullmatch(r"/line/([a-z0-9-]+)", cur)
    if lm:
        cur_lines.add(lm.group(1))
    cur_lines |= {x["id"] for x in d["lines"] if x.get("findings") and "/" + x["findings"] == cur}
    main_of, also_of = {}, {}
    for n, e in X.items():
        m, a, _ = placed(e)
        if m in L:
            main_of.setdefault(m, []).append(n)
        if a in L and a != m:
            also_of.setdefault(a, []).append(n)
    o = [f'<label class="flt" title="Search the titles of the panel; Enter searches inside all pages (keys: / or f)">{mark("srch")}<input id="nav-q" type="search" placeholder="Search pages" autocomplete="off" aria-label="Search pages"><kbd>f</kbd></label>']
    # Now: what is in flight today, as places to go to; the bar holds what needs you
    rank = {"running": 0, "approval": 1, "ready": 2, "scored": 3}
    live = [e for e in X.values() if e["state"] in ("approval", "ready", "running") or (e["state"] == "scored" and e["scored_today"])]
    live = sorted(live, key=lambda e: (rank[e["state"]], -(e["launched"] or e["changed"])))[:5]
    if live:
        rows = "".join(nav_row(e, cur, "calm", sub=E(e.get("sline") or STATE_SHORT[e["state"]]) + " · " + E((L.get(placed(e)[0]) or {}).get("title") or "not in an investigation yet")) for e in live)
        o.append(f'<section class="ng" id="nav-now" data-sec="now"><div class="gh">{mark("now")}<span>Now</span></div>{rows}</section>')

    # The Investigations tab: one entry per investigation and nothing that unfolds. An entry is its square, its full
    # name (up to two lines) and one small line: the status word, the number of experiments, and what waits for the
    # owner on it. A click opens the investigation's page, where its map leads to the experiments. No group headings:
    # each entry carries its status; the order is those with something waiting first, then open, suggested, closed.
    def entry(x):
        names = main_of.get(x["id"], []) + [n for n in also_of.get(x["id"], []) if n not in main_of.get(x["id"], [])]
        st = inv_status_word(x)
        wait = inv_wait_n(x, names, X)
        n = len(names)
        bits = [f'<em class="iv-st {INV_STATUS_CLS.get(st, "open")}">{E(st)}</em>', f'{n} experiment{"s" if n != 1 else ""}']
        wait_h = f'<span class="iv-w">{wait} thing{"s wait" if wait != 1 else " waits"} for you</span>' if wait else ""
        here = x["id"] in cur_lines
        cls = " proposed" if x["state"] == "proposed" else " closed" if x["state"] == "closed" else ""
        tip = ("Closed " + eu_text(x["closed"]) + ". " if x["state"] == "closed" and x.get("closed") else "") + x["title"] + ": " + main_question(x)
        cur_attr = ' aria-current="page"' if cur == f'/line/{x["id"]}' else ""
        return wait, (f'<a class="r iv{" on" if here else ""}{cls}" href="/line/{E(x["id"])}" data-q="{hue[x["id"]]}" style="--qh: var(--q{hue[x["id"]]})" title="{E(tip)}" '
                      f'data-t="{E(x["title"].lower())}"{cur_attr}><span class="sq" aria-hidden="true"></span><span class="t">{E(x["title"])}</span>'
                      f'<span class="d">{" · ".join(bits)}{wait_h}</span></a>')
    opens = [x for x in d["lines"] if x["state"] == "open"]
    props = [x for x in d["lines"] if x["state"] == "proposed"]
    st_rank = {"open": 1, "proposed": 2, "closed": 3}
    ents = sorted(((entry(x), st_rank.get(x["state"], 3), i) for i, x in enumerate(d["lines"])), key=lambda t: (0 if t[0][0] else t[1], t[2]))
    rows = "".join(h for (_, h), _, _ in ents) or '<p class="nav-none">None yet.</p>'
    free = [n for n, e in X.items() if placed(e)[0] not in L]
    if free:   # the pages under no investigation: one row that leads to their list
        rows += (f'<a class="r ivfree{" on" if cur_name in free else ""}" href="/line/#not-in-one" title="Experiments that belong to no investigation yet: their list" data-t="not in an investigation yet">'
                 f'{mark("doc")}<span class="t">Not in an investigation yet</span><span class="x"><span class="cnt">{len(free)}</span></span></a>')
    o.append(f'<section class="ng" id="nav-lines" data-sec="questions"><div class="gh">{mark("inv")}<span><a href="/line/">Investigations</a></span><i>{len(d["lines"])}</i></div>{rows}</section>')
    # the tabs Experiments, Findings and Library; the Lab's own pages are behind the link to /settings at the bottom
    o.extend(research_tabs(X, L, hue, cur, cur_name))
    # (key, icon, tooltip, badge, section): the badge is the number of suggested questions
    tabs = ([("now", "now", "Now", len(live), "nav-now")] if live else []) + [
        ("questions", "inv", f"Investigations ({len(props)} to confirm)" if props else "Investigations", len(props), "nav-lines"),
        ("experiments", "flask", "Experiments, by day", 0, "nav-exps"), ("findings", "bulb", "Findings", 0, "nav-finds"), ("library", "book", "Library", 0, "nav-lib")]
    # the folded panel (a wide drawer, a narrow screen): the search, the tabs and the settings as icons
    tog = lambda: f'<button type="button" class="side-tog" data-side-tog title="Hide the panel ([)" aria-label="Hide the panel" aria-expanded="true" aria-controls="side">{mark("pane-l")}</button>'  # noqa: E731
    strip = tog() + "".join(f'<button type="button" data-strip="{sid}" title="{tt}" aria-label="{tt}">{mark(icon)}</button>' for k, icon, tt, n, sid in [("q", "srch", "Search pages", 0, "nav-q")] + tabs)
    strip += f'<a class="strip-gear" href="/settings" title="Lab settings and manual" aria-label="Lab settings and manual">{mark("gear")}</a>'
    if cur_name in X:
        cur_sec = "@qe"   # Questions or Experiments, whichever the reader used last
    elif cur.startswith(("/findings/", "/finding/")):
        cur_sec = "findings"
    elif cur.startswith("/library/"):
        cur_sec = "library"
    elif re.fullmatch(r"/log/\d{4}-\d\d-\d\d\.md", cur):
        cur_sec = "experiments"
    elif lm:
        cur_sec = "questions"
    else:
        cur_sec = None
    # the row of tabs; the chosen one and the card under it are one shape
    o.insert(1, '<div class="pv-tabrow"><div class="pv-tabs" role="tablist" aria-label="Sections of the panel">' + "".join(
        f'<button type="button" role="tab" id="tab-{k}" data-tab="{k}" aria-controls="{sid}" aria-selected="false" tabindex="-1" title="{tt}" aria-label="{tt}">{mark(icon)}'
        + (f'<span class="tb-n" aria-hidden="true">{n}</span>' if n else "") + "</button>" for k, icon, tt, n, sid in tabs) + "</div>" + tog() + "</div>")
    # the last row of the one search: the rows above are filtered as it is typed; this row (or Enter) searches inside every page
    o.append(f'<a class="pv-all" id="nav-all" href="/search">{mark("srch")}<span class="t">Type to filter the titles; Enter searches inside all pages</span><kbd>Enter</kbd></a>')
    # the bottom bar, in view at the foot of the panel: the Lab's settings and manual
    gear_on = ' aria-current="page"' if cur == "/settings" else ""
    o.append(f'<div class="side-foot"><a class="foot-set" href="/settings" title="Lab settings and manual"{gear_on}>{mark("gear")}<span>Settings</span></a></div>')
    return f'<nav class="strip-i" aria-label="Sections">{strip}</nav><div class="side-full" data-cur-sec="{cur_sec or ""}"{" data-has-q" if opens else ""}>{"".join(o)}</div>'


SNIP = re.compile(r'^--8<--\s+"([^"]+)"\s*$', re.M)


def inside(path, base):
    """True when path is base or lies under it, after links are followed."""
    path, base = os.path.realpath(path), os.path.realpath(base)
    return path == base or path.startswith(base + os.sep)


def in_pages(rel):
    """The file of the pages folder that a page includes; a path that leaves the folder is refused."""
    full = os.path.join(PAGES, rel)
    if not inside(full, PAGES):
        raise ValueError("a page may include only files of the pages folder: " + rel)
    return full


MATH = re.compile(r"\\\(.+?\\\)|\\\[.+?\\\]", re.S)


def with_math(src, convert):
    """Markdown takes the backslash of \\( and \\[ for an escape and would drop it, so a formula would reach the
    browser without its marks. Each formula is set aside before the text is converted and put back after."""
    kept = []

    def hold(m):
        kept.append(m.group(0))
        return f"zzmath{len(kept) - 1}zz"
    out = convert(MATH.sub(hold, src))
    return re.sub(r"zzmath(\d+)zz", lambda m: html.escape(kept[int(m.group(1))], quote=False), out)


MDL_TOKEN = re.compile(r"(`+)(.+?)\1|\[([^\]\n]+)\]\(([^)\s]+)\)|(https?://[^\s<>()]+[^\s<>().,;:!?'\"])")
MDL_LIST = re.compile(r"^\s{0,3}(?:([-*+])|(\d{1,3})[.)])\s+(.*)$")


def md_inline(text):
    """One run of stored prose as safe HTML: `code`, [links](url), **bold**, *italics*; everything else escaped.
    ISO dates in the prose are written as 28.11.2026, but not inside code spans, links or paths (eu_text skips paths)."""
    out, pos = [], 0

    def prose(s):
        s = E(eu_text(s))
        s = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"(?<![\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])", r"<i>\1</i>", s)
        s = re.sub(r"(?<![\w_])_(?=\S)([^_\n]+?)(?<=\S)_(?![\w_])", r"<i>\1</i>", s)
        return s.replace("**", "")   # a pair cut in two by a shortened text: drop the lone marks rather than show them
    for m in MDL_TOKEN.finditer(text):
        out.append(prose(text[pos:m.start()])); pos = m.end()
        if m.group(1):
            out.append(f"<code>{E(m.group(2).strip())}</code>")
        else:
            label, url = (m.group(3), m.group(4)) if m.group(3) else (m.group(5), m.group(5))
            ok = re.match(r"(https?://|/|#)", url) and not url.startswith("//")
            out.append(f'<a href="{E(url)}">{md_inline(label) if m.group(3) else E(label)}</a>' if ok else E(m.group(0)))
    out.append(prose(text[pos:]))
    return "".join(out)


def md_light(text):
    """Stored prose (a request, a reply, a note) as the light Markdown the chat shows: paragraphs, line breaks, lists,
    bold, italics, code spans and links, all escaped safely. Not for whole pages."""
    blocks, para, items, kind = [], [], [], None

    def flush():
        nonlocal para, items, kind
        if para:
            blocks.append("<p>" + "<br>".join(md_inline(x) for x in para) + "</p>")
        if items:
            blocks.append(f"<{kind}>" + "".join(f"<li>{md_inline(x)}</li>" for x in items) + f"</{kind}>")
        para, items, kind = [], [], None
    for ln in str(text or "").replace("\r", "").split("\n"):
        m = MDL_LIST.match(ln)
        if not ln.strip():
            flush()
        elif m:
            k = "ul" if m.group(1) else "ol"
            if para or (kind and kind != k):
                flush()
            kind = k; items.append(m.group(3))
        elif items and ln.startswith("  "):
            items[-1] += " " + ln.strip()
        else:
            if items:
                flush()
            para.append(re.sub(r"^#{1,6}\s+", "", ln))
    flush()
    return "".join(blocks)


def md_chat(text):
    """A reply in a chat as HTML."""
    return with_math(text, lambda t: markdown.markdown(t, extensions=["tables", "fenced_code"]))


def render_md(rel):
    src = open(os.path.join(PAGES, rel), encoding="utf-8").read()
    src = SNIP.sub(lambda m: open(in_pages(m.group(1)), encoding="utf-8").read().strip(), src)
    md = markdown.Markdown(extensions=["tables", "admonition", "md_in_html", "attr_list", "footnotes", "fenced_code", "toc"], extension_configs={"toc": {"permalink": False}})
    body = portraits_in(with_math(src, md.convert))
    toc = [(t["id"], t["name"]) for t in (md.toc_tokens[0]["children"] if md.toc_tokens else [])]
    body, wid = words_fold(body)
    return body, [t for t in toc if not wid or t[0] != wid], title_of(os.path.join(PAGES, rel))


# The list of words at the end of a page ("## Words used on this page", then "- **Term**: definition"): folded into a
# details element, which app.js reads to show each definition where its term is first used in every section.
WORDS = re.compile(r'<h([23])(?: id="([^"]*)")?>(Words used[^<]*)</h\1>\s*<ul>(.*?)</ul>', re.S)


def words_fold(body):
    """The page with its list of words folded, and the id its heading had (to leave it out of the contents)."""
    m = WORDS.search(body)
    if not m or "<strong>" not in m.group(4):
        return body, None
    idattr = f' id="{m.group(2)}"' if m.group(2) else ""
    box = f'<details class="words"{idattr}><summary>{m.group(3).strip()} · {m.group(4).count("<li>")}</summary><ul>{m.group(4)}</ul></details>'
    return body[:m.start()] + box + body[m.end():], m.group(2)


# In the head, before anything is drawn: the left panel hidden or shown as the reader left it (?panel=closed|open for a
# picture, not remembered), so that it does not flash open and then close.
READ_JS = """<script>(function(){var s=null;try{s=localStorage.getItem("nb-side");}catch(e){}try{var p=new URLSearchParams(location.search).get("panel");if(p==="closed"||p==="open")s=p;}catch(e){}
if(s==="closed")document.documentElement.setAttribute("data-side","closed");})();</script>"""


# Before the page is drawn: the groups of the panel as the reader left them folded, and the size of the drawer that
# will open, so that nothing jumps when the script of the app has loaded.
PANEL_JS = """<script>(function(){try{var f=JSON.parse(localStorage.getItem("nb-fold")||"{}");document.querySelectorAll("#side details[data-k]").forEach(function(d){if(!d.hasAttribute("data-cur")&&d.dataset.k in f)d.open=!!f[d.dataset.k];});
var qs=new URLSearchParams(location.search),o=document.body.dataset.chat?document.body.dataset.chat:qs.has("shot")||qs.get("chat")==="closed"?null:JSON.parse(localStorage.getItem("nb-chat")||"{}").open||null,z=JSON.parse(localStorage.getItem("nb-size")||"{}"),s=document.body.dataset.chat?"full":o?(z[o]||(o==="adv:proof"?"half":"narrow")):"";
if(o){document.body.classList.add("drawer-open","dw-"+s);if(s!=="narrow"&&document.documentElement.getAttribute("data-side")!=="closed")document.body.classList.add("side-strip");}}catch(e){}
var sf=document.querySelector("#side .side-full");if(sf){window.nbTab=function(k,keep){var bs=sf.querySelectorAll(".pv-tabs [data-tab]"),ok=false,i;for(i=0;i<bs.length;i++)if(bs[i].getAttribute("data-tab")===k)ok=true;if(!ok)return false;
for(i=0;i<bs.length;i++){var on=bs[i].getAttribute("data-tab")===k;bs[i].setAttribute("aria-selected",on?"true":"false");bs[i].tabIndex=on?0:-1;if(on)sf.setAttribute("data-tab-i",i);}
var ss=sf.querySelectorAll(".ng[data-sec]");for(i=0;i<ss.length;i++)ss[i].classList.toggle("tab-on",ss[i].getAttribute("data-sec")===k);sf.setAttribute("data-tab",k);
if(keep){try{localStorage.setItem("nb-tab",k);if(k==="questions"||k==="experiments")localStorage.setItem("nb-tab-qe",k);}catch(e){}}return true;};
var k=sf.getAttribute("data-cur-sec"),has=function(x){return !!x&&!!sf.querySelector('.pv-tabs [data-tab="'+x+'"]');},p=null,keep=false;try{p=new URLSearchParams(location.search).get("tab");}catch(e){}
if(has(p)){k=p;keep=true;}else if(k==="@qe"){try{k=localStorage.getItem("nb-tab-qe");}catch(e){k=null;}if(!has(k))k="questions";}else if(!has(k)){try{k=localStorage.getItem("nb-tab");}catch(e){k=null;}}
if(!has(k))k="questions";window.nbTab(k,keep);}})();</script>"""


def shell(title, cur, body, toc=(), extra="", chat=None):
    """The frame of every page: the bar, the drawer, the left panel, the page. chat: the id of the chat that this page
    shows by itself (/chat/<id>), which then fills the window."""
    pname = project.config()["project"]
    lab = dict(project=pname, machines=machines_client(), poll=POLL_S, portraits=portraits()[0])
    reg = castlib.registry(); face_of = lambda cid, default: (reg.get(cid) or {}).get("portrait") or default  # noqa: E731
    adv = castlib.advisors()
    short = lambda c: c["name"][4:] if c["name"].startswith("The ") else c["name"]  # noqa: E731
    advisors_bar = "".join(f'<button class="pp adv" data-open="adv:{cid}" data-adv="{cid}" type="button" style="--c:{E(c.get("color", ""))}" title="Talk with {E(c["name"][0].lower() + c["name"][1:])}">{pic(c["portrait"], 44)}'
                           f'<span class="count" hidden></span><span class="shield" hidden></span><span class="pp-t">{E(short(c))}<small>idle</small></span></button>' for cid, c in talkers().items() if castlib.in_bar(c))
    sel_words = {"citations": "Ask the Librarian", "proof": "Discuss with the Arithmancer", "skeptic": "Test this with the Duelist"}
    sel_more = "".join(f'<button type="button" data-sel="{cid}">{pic(c["portrait"], 18)}{E(sel_words.get(cid, "Ask " + c["name"]))}</button>' for cid, c in reversed(list(adv.items())))
    seen = {}   # a name that appears twice ("Corrections") is numbered in the list from its second time, so the entries can be told apart

    def toc_name(n):
        seen[n] = seen.get(n, 0) + 1
        return n if seen[n] == 1 else f"{n} ({seen[n]})"
    wp = writer_page_of(cur) if not chat and WRITER in reg else None
    if wp:   # on a content page: a thread with the Writer about this page
        body = (f'<div class="talk-w"><button type="button" class="talk-writer" data-writer-page="{E(wp)}" data-title="{E(title)}" title="Ask the Writer what this page says, or to reword a passage">'
                f'{pic(reg[WRITER]["portrait"], 22, FACE18)}Talk with the Writer about this page</button></div>') + body
    tocs = (f'<nav class="toc" aria-label="On this page"><div class="toc-h">On this page</div>' + "".join(f'<a href="#{i}">{html.escape(toc_name(n))}</a>' for i, n in toc) + "</nav>") if toc else ""
    return f"""<!doctype html><html lang="en" data-theme="dark" data-colors="{E(project.config()["colors"])}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}{" · " + html.escape(pname) if pname else ""} · Research Lab</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Space+Grotesk:wght@500;600&family=JetBrains+Mono:wght@400;500&display=swap">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css">
<link rel="icon" type="image/svg+xml" href="/assets/favicon.svg">
<link rel="stylesheet" href="/assets/app.css?v={asset_v()}">
{READ_JS}
</head>
<body{f' class="chat-page" data-chat="{E(chat)}"' if chat else ""}><header class="bar"><a class="brand" href="/">Research <span>Lab</span></a>{'<span class="proj">' + html.escape(pname) + "</span>" if pname else ""}
<span class="grow"></span><span id="need"></span>
<button class="pb" id="working" data-open="work" type="button" title="Background work" hidden></button><span id="next-end" class="chip" hidden></span><i class="sep"></i>
<button class="pp round" data-open="news" type="button" style="--c:#7cc4ee" title="News and messages">{pic(face_of("herald", "herald"), 44)}<span class="badge" id="news-n" hidden></span><span class="pp-t">Herald<small id="news-s">no news</small></span></button>
<button class="pp" id="pp-arch" data-open="archmage" type="button" style="--c:#8fb4ff" title="Talk with the Archmage, the main agent">{pic(face_of("main", "archmage"), 44)}<span class="shield" id="arch-shield" hidden></span><span class="pp-t">Archmage<small id="arch-s">talk</small></span></button>
<button class="bar-mt" id="bar-mt" type="button" aria-expanded="false" aria-controls="bar-more" title="The advisors and the owl" aria-label="More: the advisors and the owl" hidden><span aria-hidden="true">•••</span></button><span class="bar-more" id="bar-more">{advisors_bar}<button class="pp round" data-open="owl" type="button" title="Ask the owl to explain something">{pic(face_of("owl", "owl"), 44)}<span class="pp-t">Owl<small>ask</small></span></button></span></header>
<aside id="drawer" class="drawer" hidden><header><h2 id="drawer-t"></h2><span class="dw-b"><a id="drawer-tab" target="_blank" rel="opener" hidden title="Open this chat in a tab of its own, for a second window or monitor"><span class="w">Own tab </span>↗</a><button id="drawer-size" type="button">Half</button><button id="drawer-x" class="chat-tog" type="button" title="Hide the chat (])" aria-label="Hide the chat" aria-expanded="true" aria-controls="drawer">{mark("pane-r")}</button></span></header><div id="drawer-b"></div></aside>
<button id="chat-handle" class="chat-tog" type="button" title="Show the chat (])" aria-label="Show the chat" aria-expanded="false" aria-controls="drawer">{mark("pane-r")}</button><div id="owl-sel" class="sel-menu" hidden><button type="button" data-sel="owl">{pic(face_of("owl", "owl"), 18, 'class="round" alt=""')}Ask the owl</button>{sel_more}</div>
<div class="frame"><aside class="side" id="side">{nav_html(cur)}</aside>{PANEL_JS}<main class="main{' wide' if not toc else ''}">{body}</main>{tocs}</div>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js"></script>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/contrib/auto-render.min.js"></script>
<script>window.NB_CAST = {json.dumps(cast_client()).replace("</", "<\\/")}; window.NB_LAB = {json.dumps(lab).replace("</", "<\\/")};</script>
<script defer src="/assets/app.js?v={asset_v()}"></script>{extra}</body></html>"""


def machines_client():
    """The machines as the browser needs them (assets/app.js): name, label, kind and the cap, in the order of lab.json."""
    return [dict(name=m["name"], label=m["label"], kind=m["kind"], gpu_cap=m["gpu_cap"]) for m in machines_cfg()]


def all_pages():
    for root, _, files in os.walk(PAGES):
        for f in files:
            if f.endswith(".md"):
                yield os.path.relpath(os.path.join(root, f), PAGES)


def plain(src):
    src = SNIP.sub("", src)
    src = re.sub(r"<[^>]+>", " ", src)
    return re.sub(r"[#*_`|>\[\]]+", " ", re.sub(r"\]\([^)]*\)", "] ", src))


def search(q):
    terms = [t for t in re.findall(r"\w+", q.lower()) if len(t) > 1]
    res = []
    for rel in all_pages():
        txt = plain(open(os.path.join(PAGES, rel), encoding="utf-8").read()); low = txt.lower()
        if not terms or not all(t in low for t in terms):
            continue
        score = sum(low.count(t) for t in terms) + 20 * sum(t in title_of(os.path.join(PAGES, rel)).lower() for t in terms)
        snips = []
        for m in re.finditer("|".join(re.escape(t) for t in terms), low):
            a, b = max(m.start() - 70, 0), min(m.end() + 90, len(txt))
            if snips and a < snips[-1][1]:
                continue
            snips.append((a, b))
            if len(snips) == 3:
                break
        hl = lambda s: re.sub("(" + "|".join(re.escape(t) for t in terms) + ")", r"<mark>\1</mark>", html.escape(" ".join(s.split())), flags=re.I)  # noqa: E731
        res.append((score, rel, title_of(os.path.join(PAGES, rel)), [hl(txt[a:b]) for a, b in snips]))
    return sorted(res, reverse=True)


def experiment_rows():
    """(date, url, title, outcome) from the table of experiments/index.md. The date cell may be written 28.11.2026 or
    2026-11-28; it is given back as 2026-11-28."""
    out = []
    for ln in read_text(os.path.join(PAGES, "experiments", "index.md")).splitlines():
        m = re.match(r"\|\s*(\d{4}-\d\d-\d\d|\d{1,2}\.\d{1,2}\.\d{4})\s*\|\s*\[([^\]]+)\]\(([^)]+)\)\s*\|\s*(.*?)\s*\|\s*$", ln)
        if m:
            d = m.group(1)
            if "." in d:
                dd, mm, yy = d.split(".")
                d = f"{yy}-{int(mm):02d}-{int(dd):02d}"
            out.append((d, "/experiments/" + m.group(3), m.group(2), m.group(4)))
    return out


def dashboard():
    src = read_text(os.path.join(PAGES, "index.md"))
    sec = lambda name: (re.search(rf"## {name}\n(.*?)(?=\n## |\Z)", src, re.S) or [None, ""])[1]  # noqa: E731
    stand = markdown.markdown(sec("Where things stand"), extensions=["tables"])
    attn = markdown.markdown(sec("Needs your attention"), extensions=["tables"])
    exps = "".join(f'<li><div><a href="{u}">{html.escape(t)}</a><p>{html.escape(o)}</p></div><span>{eu_date(d)}</span></li>' for d, u, t, o in experiment_rows()[:8])
    problems = "".join(f"<li>{html.escape(p)}</li>" for p in project.config()["problems"])
    pl, pp, pc = lines.pending()   # a quiet item: what the Archmage proposed about lines of inquiry
    links = lambda xs: ", ".join(f'<a href="/line/{E(x["id"])}">{E(x["title"])}</a>' for x in xs)  # noqa: E731
    quiet = [f"{len(pl)} new investigation{'s' if len(pl) != 1 else ''}: {links(pl)}"] if pl else []
    if pp:
        d = lines.load()
        quiet.append(f"{len(pp)} page{'s' if len(pp) != 1 else ''} for open investigations, on the pages of " + links({x["id"]: x for n in pp for k in ("line", "also") for x in [lines.find(d, d["proposed"][n].get(k))] if x and x["state"] == "open"}.values()))
    if pc:
        quiet.append(f"closing {links(pc)}")
    quiet_h = f'<p class="quiet-item">{mark("approval", "calm")} The Archmage suggests ' + "; ".join(quiet) + ". Confirm or decline on each investigation's page.</p>" if quiet else ""
    try:   # the experiments in flight, each with its one line of state (experiment.state_line)
        X = exp_index() if os.path.isdir(os.path.join(PAGES, "experiments")) else {}
    except Exception:  # noqa: BLE001  the front page must not fail on the list
        X = {}
    fl = sorted([e for e in X.values() if e["state"] in ("approval", "ready", "running", "ran", "failed")], key=lambda e: (-(e["launched"] or 0), e["name"]), reverse=False)
    flight = "".join(f'<li class="fl-{"stuck" if (e.get("sline") or "").startswith("stuck") else "need" if e["state"] == "approval" else "on"}"><div><a href="{E(e["url"])}">{E(e["title"])}</a>'
                     f'<p class="fl-state">{E((e.get("sline") or "")[:1].upper() + (e.get("sline") or "")[1:])}</p></div><span>{eu_date(e["date"]) if e.get("date") else ""}</span></li>' for e in fl)
    flight_h = f'<section><h2>Experiments in flight</h2><ul class="list recent flight">{flight}</ul></section>' if flight else ""
    bd = chat.briefings()
    brief_h = f'<p class="brief-link">{mark("doc")} <a href="/briefing">The briefing of {E(eu_date(bd[0]))}</a></p>' if bd else ""
    body = f"""<h1>{html.escape(project.config()["project"] or "Research Lab")}</h1>{f'<div class="admonition warning"><p class="admonition-title">lab.json</p><ul>{problems}</ul></div>' if problems else ""}
<section><h2>Where things stand</h2><div class="prose lead">{stand}</div></section>
{brief_h}<section><h2>Needs your attention</h2><div class="prose" id="attention">{attn}</div>{quiet_h}<div id="attention-live"></div></section>
{flight_h}<section><h2>What changed recently</h2><ul class="list recent">{exps}</ul></section>"""
    return shell("Home", "/", body)


def machines():
    ms = machines_cfg()
    if not ms:
        body = f"""<h1>Machines</h1><p>No machine is configured for this project. To watch a Linux machine or a Slurm cluster, add it to
<code>{html.escape(LABREL)}/lab.json</code> under <code>machines</code>; the form is described in the README of the Research Lab.</p>"""
        return shell("Machines", "/machines", body)
    slurm = [m["label"] for m in ms if m["kind"] == "slurm"]
    done = (f"""<h2>Finished on {html.escape(" and ".join(slurm))} today</h2><p class="muted small">A job is flagged when it used less than about a third of what it asked for.</p><div id="done" class="card"></div>"""
            if slurm else "")
    body = f"""<h1>Machines</h1><p class="muted">Asked over ssh every {POLL_S} seconds. <button id="refresh" type="button">Check now</button> <span id="upd" class="muted"></span></p>
<div id="hosts" class="hosts"></div>{done}"""
    return shell("Machines", "/machines", body)


OWL_RUN = []   # start times of the questions being answered at this moment


def brief(cid):
    """The instruction of a character, read from its file at every call: an edit takes effect on the next call."""
    try:
        return open(os.path.join(ROOT, castlib.registry()[cid]["instruction"]), encoding="utf-8").read().strip()
    except (OSError, KeyError):
        return ""


def with_lessons(cid, text):
    ls = castlib.lessons_text(cid)
    return text + ("\n\n" + ls if ls else "")


def ask_owl(page, selection, question, history):
    """One answer, read-only, nothing kept on the other side. The engine follows her family in cast.json: "claude" runs
    the claude command line (model and effort from her settings, only the tools that read), "chatgpt" runs Codex."""
    parts = [with_lessons("owl", brief("owl"))]
    if page:
        parts.append(f"The scientist is reading this page of the Lab: {LABREL}/pages/{page}\nRead it first.")
    if history:
        parts.append("The conversation so far:\n" + "\n".join(("Scientist: " if h.get("role") == "you" else "You: ") + str(h.get("text", ""))[:3000] for h in history[-8:]))
    if selection:
        parts.append("They selected this passage on the page:\n<<<\n" + selection[:4000] + "\n>>>")
    parts.append("Their question now:\n" + (question or "Explain this passage."))
    if (castlib.registry().get("owl") or {}).get("family") == "claude":
        return ask_owl_claude("\n\n".join(parts))
    problem = castlib.codex_problem()
    if problem:   # said in her chat; no run is recorded, because nothing ran
        return None, problem
    out = os.path.join(STATE, f"owl_{threading.get_ident()}.md")
    t0, r, status = time.time(), None, "failed"
    OWL_RUN.append(t0)
    try:
        r = subprocess.run(["codex", "exec", "-s", "read-only", "--ephemeral", "--color", "never", "--json", "-C", ROOT, *castlib.codex_args("owl"), "-o", out, "\n\n".join(parts)],
                           capture_output=True, text=True, timeout=240, stdin=subprocess.DEVNULL)
        text = open(out, encoding="utf-8").read().strip() if os.path.exists(out) else ""
        if not text:
            return None, castlib.codex_error(r.stdout, r.stderr)
        status = "done"
        return text, None
    except FileNotFoundError:
        return None, "Codex is not installed on this computer."
    except subprocess.TimeoutExpired:
        return None, "No answer within four minutes."
    finally:
        OWL_RUN.remove(t0)
        if os.path.exists(out):
            os.remove(out)
        try:   # the log holds the time and the tokens only: her chats are not saved, so never the question or the answer
            tin, tout = castlib.codex_usage(r.stdout if r else "")
            castlib.log_put(castlib.record(run=castlib.new_run(), who="owl", name="Question", started=t0, ended=time.time(), status=status,
                                           model=castlib.codex_model("owl"), tokens_in=tin, tokens_out=tout))
        except Exception:  # noqa: BLE001
            pass


def ask_owl_claude(prompt):
    """The owl through `claude -p`: the tools that only read, no session kept, one JSON answer; (text, None) or (None, the problem in plain words)."""
    s = (castlib.registry().get("owl") or {}).get("settings") or {}
    want = str(s.get("model") or "") or "opus"
    cmd = ["claude", "-p", prompt, "--model", want, "--tools", "Read,Grep,Glob", "--allowed-tools", "Read,Grep,Glob",
           "--permission-mode", "dontAsk", "--no-session-persistence", "--output-format", "json"]
    if s.get("effort") in castlib.EFFORTS:
        cmd += ["--effort", s["effort"]]
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}   # a call from inside Claude Code is otherwise refused as nested
    t0, status, model, tin, tout = time.time(), "failed", want, None, None
    OWL_RUN.append(t0)
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=240, stdin=subprocess.DEVNULL, cwd=ROOT, env=env)
        try:
            ev = json.loads((r.stdout or "").strip().splitlines()[-1])
        except (ValueError, IndexError):
            ev = {}
        if not isinstance(ev, dict):
            ev = {}
        mu = ev.get("modelUsage") or {}
        model = max(mu, key=lambda m: mu[m].get("outputTokens") or 0) if mu else want
        tin, tout = claude_usage(ev)
        text = str(ev.get("result") or "").strip()
        if ev.get("is_error") or not text:
            why = (text or str(ev.get("subtype") or "") or ((r.stderr or "").strip().splitlines() or ["no answer"])[-1])[:300]
            if re.search(r"usage limit|rate limit|limit reached|out of extra usage", why, re.I):
                return None, "Claude is over its usage limit; ask again later. (" + why + ")"
            return None, "Claude gave no answer: " + why
        status = "done"
        return text, None
    except FileNotFoundError:
        return None, "The claude command line is not installed on this computer."
    except subprocess.TimeoutExpired:
        return None, "No answer within four minutes."
    finally:
        OWL_RUN.remove(t0)
        try:   # the log holds the time and the tokens only: her chats are not saved, so never the question or the answer
            castlib.log_put(castlib.record(run=castlib.new_run(), who="owl", name="Question", started=t0, ended=time.time(), status=status,
                                           model=model, tokens_in=tin, tokens_out=tout))
        except Exception:  # noqa: BLE001
            pass


# ------------------------------------------------------------------ the Herald: every message goes through her
HERALD_FILE = os.path.join(STATE, "herald.json")
HERALD_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["items"], "properties": {"items": {"type": "array", "items": {
    "type": "object", "additionalProperties": False, "required": ["key", "importance", "headline", "text", "needs_you"],
    "properties": {"key": {"type": "string"}, "importance": {"type": "string", "enum": ["now", "later", "skip"]}, "headline": {"type": "string"},
                   "text": {"type": "string"}, "needs_you": {"type": "boolean"}}}}}}
HERALD_RUN = dict(busy=False, since=0, n=0)
HERALD_LOCK = threading.Lock()   # herald.json is written by her loop and by the verdict buttons of her page


def may_interrupt(who):
    """The check box "may interrupt me" on a character's page. Off: nothing from that source is ever marked "now"."""
    return bool(((castlib.registry().get(who) or {}).get("settings") or {}).get("may_interrupt", True))


def item_key(w):
    return f"{w.get('name', '')}|{int((w.get('started') or 0) * 1000)}"


def herald_load():
    try:
        return json.load(open(HERALD_FILE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def herald_today():
    today = time.strftime("%Y-%m-%d")
    return sorted((d for d in herald_load().values() if time.strftime("%Y-%m-%d", time.localtime(d.get("t", 0))) == today), key=lambda d: -d.get("t", 0))


def herald_once():
    """Hand every message not yet judged to the Herald in one call, and keep what she wrote. The engine follows
    her family in cast.json: "claude" runs the claude command line, "chatgpt" runs Codex."""
    her = castlib.registry().get("herald") or {}
    family, s = her.get("family"), her.get("settings") or {}
    digests = herald_load()
    raw = news_today() + [a for a in work_file() if a.get("ended") and a.get("who") != "main" and (a.get("say") or a.get("link"))]
    pend = [w for w in raw if item_key(w) not in digests]
    if not pend:
        return
    names = {cid: "the " + c["name"][4:] for cid, c in castlib.registry().items() if c.get("kind") == "reviewer"}
    names["herald"] = "the machines"
    items = [dict(key=item_key(w), source=names.get(w.get("who"), w.get("name", "")), what=w.get("name", ""), status=w.get("status", ""), where=w.get("where", ""),
                  message=w.get("say") or w.get("note") or "", report_file=(LABREL + "/pages" + w["link"]) if str(w.get("link", "")).startswith("/") and str(w.get("link")).endswith(".md") else "") for w in pend]
    try:
        matters = open(os.path.join(PAGES, "guide", "what-matters.md"), encoding="utf-8").read()
    except OSError:
        matters = "(no page)"
    if castlib.family_problem(family):   # she cannot judge without her command line: every message is passed on as it is, at once
        new = {item_key(w): dict(key=item_key(w), importance="now" if w.get("urgent") and may_interrupt(w.get("who")) else "later", headline=w.get("name", ""), text=w.get("say") or w.get("note") or "",
                                 needs_you=bool(w.get("urgent")) or (w.get("who") == castlib.ADVISORS["arithmancer"] and w.get("ruling") == "return") or scribe_return_on_file(w), unjudged=True,
                                 source=w.get("who"), link=w.get("link"), page=w.get("page"), t=w.get("ended") or time.time(), raw=w.get("say") or "", run=None) for w in pend}
        with HERALD_LOCK:
            digests = herald_load(); digests.update(new)
            castlib.write_atomic(HERALD_FILE, json.dumps(digests, indent=1))
        return
    sch, out = os.path.join(STATE, "herald_schema.json"), os.path.join(STATE, "herald_out.json")
    json.dump(HERALD_SCHEMA, open(sch, "w"))
    prompt = with_lessons("herald", brief("herald") + "\n\nTheir own statement of what matters, which you follow:\n\n" + matters) + "\n\nItems:\n" + json.dumps(items, indent=1)
    got, r, a, run, t0 = {}, None, None, castlib.new_run(), time.time()
    HERALD_RUN.update(busy=True, since=t0, n=len(pend))
    try:
        if family == "claude":   # her items may name report files: the tools that only read
            a = castlib.claude_json(prompt, HERALD_SCHEMA, s.get("model"), s.get("effort"), read=True, timeout=300)
            got = {d["key"]: d for d in (a["answer"] or {}).get("items", [])}
        else:
            r = subprocess.run(["codex", "exec", "-s", "read-only", "--ephemeral", "--color", "never", "--json", "-C", ROOT, *castlib.codex_args("herald"), "--output-schema", sch, "-o", out, prompt],
                               capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
            got = {d["key"]: d for d in json.load(open(out, encoding="utf-8")).get("items", [])}
    except Exception:  # noqa: BLE001
        got = {}
    finally:
        HERALD_RUN.update(busy=False)
        for f in (out,):
            if os.path.exists(f):
                os.remove(f)
    for w in pend:   # enforced here, after her answer, and not left to the prompt
        k, d = item_key(w), got.get(item_key(w))
        if d is None:
            continue
        if w.get("urgent"):   # the Librarian found a work that already does what we thought was new (tools/library.py found): told at once
            d = got[k] = dict(d, importance="now", needs_you=True)
        if w.get("who") == castlib.ADVISORS["arithmancer"] and w.get("ruling") == "return":   # nothing she finds is changed without the owner
            d = got[k] = dict(d, needs_you=True, importance="later" if d.get("importance") == "skip" else d.get("importance"))
        if scribe_return_on_file(w):   # the Scribe says a text that leaves the Lab should not go out as it is: it holds nothing, and the owner is told
            d = got[k] = dict(d, needs_you=True, importance="later" if d.get("importance") == "skip" else d.get("importance"))
        if d.get("importance") == "now" and not may_interrupt(w.get("who")):
            got[k] = dict(d, importance="later", held=True)
    try:
        tin, tout = (a["tokens_in"], a["tokens_out"]) if a else castlib.codex_usage(r.stdout if r else "")
        n = {i: sum(d.get("importance") == i for d in got.values()) for i in ("now", "later", "skip")}
        castlib.log_put(castlib.record(run=run, who="herald", name="Judging", asked=f"{len(pend)} message{'s' if len(pend) != 1 else ''}", started=t0, ended=time.time(),
                                       status="done" if got else "failed", result=f"{n['now']} now, {n['later']} later, {n['skip']} left out" if got else "no answer" + (": " + a["error"] if a and a["error"] else ""),
                                       model=a["model"] if a else castlib.codex_model("herald"), tokens_in=tin, tokens_out=tout, keys=[item_key(w) for w in pend if item_key(w) in got]))
    except Exception:  # noqa: BLE001
        pass
    new = {}
    for w in pend:
        k, d = item_key(w), got.get(item_key(w))
        if d is None:   # she could not be reached: pass the message on as it is, for later
            tries = HERALD_TRIES.get(k, 0) + 1; HERALD_TRIES[k] = tries
            if tries < 2:
                continue
            d = dict(key=k, importance="now" if w.get("urgent") and may_interrupt(w.get("who")) else "later", headline=w.get("name", ""), text=w.get("say") or w.get("note") or "",
                     needs_you=bool(w.get("urgent")) or (w.get("who") == castlib.ADVISORS["arithmancer"] and w.get("ruling") == "return") or scribe_return_on_file(w), unjudged=True)
        new[k] = dict(d, source=w.get("who"), link=w.get("link"), page=w.get("page"), t=w.get("ended") or time.time(), raw=w.get("say") or "", run=None if d.get("unjudged") else run)
    if new:
        with HERALD_LOCK:   # read again: a verdict may have been set while she was judging
            digests = herald_load(); digests.update(new)
            castlib.write_atomic(HERALD_FILE, json.dumps(digests, indent=1))


HERALD_TRIES = {}


def scribe_return_on_file(w):
    """Is this the Scribe's "return" on a watched file (one that leaves the Lab)?"""
    if w.get("who") != "editor" or w.get("ruling") != "return" or not w.get("rule_run"):
        return False
    return bool(next((i.get("file") for i in rules.load() if i.get("id") == w["rule_run"]), None))


def herald_view():
    """Today's messages of the Herald for the browser, each with the group it is shown in: the line of inquiry of
    its experiment when the page has one, else the experiment, else where it came from."""
    X = exp_index() if os.path.isdir(os.path.join(PAGES, "experiments")) else {}
    L = {x["id"]: x["title"] for x in lines.load()["lines"]}
    out = []
    for d in herald_today():
        name = experiment.name_of(experiment.page_of(d.get("page") or "") or "") if d.get("page") else None
        m = re.match(r"/experiments/([^/]+)/", str(d.get("link") or ""))
        name = name or (m.group(1) if m else None)
        e = X.get(name) if name else None
        if e and (e.get("line") or e.get("pline")) in L:
            lid = e.get("line") or e.get("pline")
            g, gk = "Investigation: " + L[lid], "line:" + lid
        elif e:
            g, gk = "Experiment: " + e["title"], "exp:" + name
        elif d.get("source") in (None, "herald", "news"):
            g, gk = "Machines and jobs", "machines"
        else:
            c = castlib.registry().get(d.get("source")) or {}
            g, gk = "Other: " + (c.get("name") or "the cast"), "other"
        out.append(dict(d, group=g, gkey=gk))
    return out


# ------------------------------------------------------------------ what needs the owner, as one list for the bar
NEEDS_FILE = os.path.join(STATE, "needs.json")   # {"dismissed": {key: time}}: what the owner dismissed from the list
WAIT_FOR_LAUNCH = re.compile(r"(Approval cancelled|Approval|Stuck|Request|Flag [^:]+): ([A-Za-z0-9][A-Za-z0-9_-]*)$")


def needs_load():
    try:
        d = json.load(open(NEEDS_FILE, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def needs_view():
    """Every item that waits for the owner: what it is, when, where it leads, and whether it is older than a day.
    An item that waited for a launch is cleared when the experiment was launched by any route; a failed rule run
    that was started again and then succeeded is cleared; what the owner dismissed is left out."""
    now, dis = time.time(), needs_load().get("dismissed") or {}
    rl = {i["id"]: i for i in rules.load()}
    X, reg, out = experiment.load(), castlib.registry(), []
    for w in work_file():
        st, key = w.get("status") or "", "w|" + item_key(w)
        if st == "waiting":
            m = WAIT_FOR_LAUNCH.match(w.get("name") or "")
            if m:
                ln = (X.get(m.group(2)) or {}).get("launch") or {}
                gone = ln.get("t", 0) >= (w.get("started") or 0) - 5
                if not gone and m.group(1) in ("Approval", "Approval cancelled", "Stuck"):
                    try:
                        gone = not experiment.item_needed(m.group(1), m.group(2))
                    except Exception:  # noqa: BLE001
                        gone = False
                if gone:
                    experiment.item_close(w["name"], "launched" if ln else "no longer waits for approval")
                    continue
            level = "warn"
        elif "fail" in st or "time" in st:
            e = rl.get(w.get("rule_run") or "")
            if (e or {}).get("retried"):
                continue   # started again: the second run stands for it (cleared when it succeeds, shown when it fails too)
            if e and any(i.get("status") == "done" and (i.get("who"), i.get("page"), i.get("because")) == (e.get("who"), e.get("page"), e.get("because"))
                         and (i.get("queued") or 0) > (e.get("queued") or 0) for i in rl.values()):
                continue   # a later run of the same reviewer, on the same page and by the same rule, succeeded
            level = "bad"
        else:
            continue
        link = w.get("link") if str(w.get("link") or "").startswith("/") else ("/" + w["page"]) if w.get("page") else None
        out.append(dict(key=key, who=w.get("who") or "main", title=w.get("name") or "", what=w.get("note") or ("is waiting for you" if level == "warn" else "did not finish"),
                        t=w.get("started") if level == "warn" else (w.get("ended") or w.get("started")), link=link, level=level,
                        open="page:" + link if link else ("archmage" if (w.get("who") or "main") == "main" else "work")))
    for d in herald_today():
        if d.get("needs_you"):
            out.append(dict(key="h|" + d["key"], who=d.get("source") or "herald", title=d.get("headline") or "", what=d.get("text") or "", t=d.get("t"), link=d.get("link"),
                            level="warn", open="page:" + d["link"] if str(d.get("link") or "").startswith("/") else "news"))
    out += notation_web.needs()   # a change set of the notation page that waits for the owner's Agree or Decline
    out += flag_needs()   # a flag of a card whose cost so far has reached the cost of its fix (experiment.flag_histories)
    gone = set(dis) | set(needs_load().get("handed") or {})
    out = [dict(x, old=now - (x.get("t") or now) > 86400, who=x["who"] if x["who"] in reg else "herald") for x in out if x["key"] not in gone]
    out = sorted(out, key=lambda x: (x["old"], x["level"] != "bad", -(x.get("t") or 0)))
    seen, one = set(), []   # one item per thing that waits: two open entries of the same name (an approval raised twice) show as the newest
    for x in sorted(out, key=lambda x: -(x.get("t") or 0)):
        k = (x["level"], x.get("title")) if x["level"] == "warn" and x["key"].startswith("w|") and WAIT_FOR_LAUNCH.match(x.get("title") or "") else x["key"]
        if k not in seen:
            seen.add(k); one.append(x["key"])
    keep = set(one)
    return [x for x in out if x["key"] in keep]


def needs_handed():
    """What the owner handed to the Archmage with "Have it finished" in the last day, newest first."""
    now = time.time()
    h = needs_load().get("handed") or {}
    return sorted((dict(v, key=k) for k, v in h.items() if isinstance(v, dict) and now - (v.get("handed") or 0) < 86400), key=lambda v: -(v.get("handed") or 0))


def needs_finish_text(it, facts, byline=None):
    """The message the Archmage gets when the owner clicks "Have it finished" on an item that did not finish."""
    reg = castlib.registry()
    who = (reg.get(it.get("who")) or {}).get("name") or it.get("who") or "someone"
    who = who[0].lower() + who[1:] if re.match(r"(A|An|The) ", who) else who
    when = time.strftime("%H:%M on %-d.%-m.%Y", time.localtime(it["t"])) if it.get("t") else "a time not recorded"
    lines = [f"The owner clicked “Have it finished” on a notification. Work that did not finish: {it.get('title') or 'not named'} ({byline or who + ', ' + when}).",
             f"What the Lab recorded: {(it.get('what') or 'did not finish').rstrip('.')}."]
    lines += [f"- {f}" for f in facts]
    lines.append("Find out what was left undone and have it completed; if nothing is left to do, say so in one line.")
    return "\n".join(lines)


def needs_finish_facts(key):
    """The item of the list with this key (it must not have finished) and what the Lab knows about it, as lines."""
    it = next((x for x in needs_view() if x["key"] == key), None)
    if not it or it.get("level") != "bad":
        return None, []
    facts = []
    if key.startswith("w|"):
        w = next((w for w in work_file() if "w|" + item_key(w) == key), None) or {}
        facts.append(f"Work entry: “{w.get('name')}”, run {w.get('run')}, status {w.get('status')}" + (f", sent by {w.get('sent_by')}" if w.get("sent_by") else "")
                     + (f" ({w['because']})" if w.get("because") else "") + ".")
        if w.get("asked"):
            facts.append(f"It was asked: {' '.join(str(w['asked']).split())[:400]}")
        if w.get("page"):
            facts.append(f"Page: {LABREL}/pages/{w['page']}")
        rl = {i["id"]: i for i in rules.load()}
        e = rl.get(w.get("rule_run") or w.get("job") or "")
        if not e and w.get("sent_by") == "rule":   # failed by the server itself: the run of the same reviewer, page and rule that ended with it
            e = next((i for i in rl.values() if i.get("who") == w.get("who") and i.get("page") == w.get("page") and i.get("because") == w.get("because")
                      and abs((i.get("ended") or 0) - (w.get("ended") or 0)) < 30), None)
        if w.get("job") or (e and e.get("kind") == "job"):
            jid = w.get("job") or e["id"]
            rep = os.path.join(joblib.DIR, jid + ".md")
            facts.append(f"Job {jid} (sent with send.py); its report: {os.path.relpath(rep, ROOT)}" + ("" if os.path.exists(rep) else " (not written)") + f"; `python3 {LABREL}/tools/send.py status {jid}` shows how it stands.")
        elif e:
            logs = [os.path.join(RULE_DIR, e["id"] + s) for s in (".failed.jsonl", ".failed.jsonl.err", ".jsonl", ".jsonl.err")]
            got = [os.path.relpath(f, ROOT) for f in logs if os.path.exists(f)]
            facts.append(f"Rule run {e['id']} ({e.get('who')}, rule: {e.get('because')}, status {e.get('status')})" + (f"; its log: {', '.join(got)}" if got else "; no log was kept")
                         + (f"; error: {e['error']}" if e.get("error") else "") + ".")
    if it.get("link") and not any(f.endswith("/pages" + it["link"]) for f in facts):
        facts.append(f"Leads to: {it['link']}")
    return it, facts


def needs_finish(key, local=None):
    """The owner's "Have it finished": the item goes to the Archmage as a message (at once, or waiting for the end of his
    turn) and leaves the list, recorded as handed. local: the facts of a failed cluster job, which only the browser lists."""
    if not isinstance(key, str) or not key or len(key) > 300:
        return dict(error="no item named")
    with LOCK:
        h = needs_load().get("handed") or {}
    if key in h:
        return dict(error="This was already handed to the Archmage at " + time.strftime("%H:%M", time.localtime(h[key].get("handed") or 0)) + ".")
    m = re.fullmatch(r"job\|([A-Za-z0-9_.-]+)\|([0-9_]+)", key)
    if m:   # a cluster job: what the server's last look at the machine says, else what the browser sent
        mc = next((x for x in machines_client() if x["name"] == m.group(1)), None)
        if not mc:
            return dict(error="There is no such machine in lab.json.")
        j = next((j for j in (STATUS["hosts"].get(m.group(1)) or {}).get("done") or [] if str(j.get("id")) == m.group(2)), None)
        lo = local if isinstance(local, dict) else {}
        name = str((j or {}).get("name") or lo.get("name") or "a job")[:120]
        state = str((j or {}).get("state") or lo.get("state") or "did not complete")[:60].replace("_", " ")
        if j is None and not lo:
            return dict(error="The Lab does not know this job.")
        it = dict(key=key, who="herald", title=f"{name} on {mc['label']}", what=state, t=time.time(), level="bad")
        facts = [f"Cluster job {m.group(2)} on {mc['label']} (ssh alias {m.group(1)}), named {name}, ended {state}"
                 + (f" after {j['elapsed']} of {j['limit']} asked, partition {j.get('partition')}" if j else "") + ".",
                 f"`sacct -j {m.group(2)}` on {m.group(1)} shows its record; its output files are where its script writes them."]
    else:
        it, facts = needs_finish_facts(key)
        if not it:
            return dict(error="This item is no longer on the list, or it is not one that did not finish.")
    text = needs_finish_text(it, facts, ("a cluster job, found ended by the Lab's look at the machine at " + time.strftime("%H:%M on %-d.%-m.%Y")) if m else None)
    with LOCK:
        d = needs_load()
        if key in (d.get("handed") or {}):
            return dict(error="This was already handed to the Archmage.")
        d.setdefault("handed", {})[key] = dict(handed=time.time(), title=it.get("title") or "", who=it.get("who"), what=it.get("what") or "", t=it.get("t"))
        cut = time.time() - 14 * 86400
        d["handed"] = {k: v for k, v in d["handed"].items() if (v.get("handed") or 0) > cut}
        castlib.write_atomic(NEEDS_FILE, json.dumps(d, indent=1) + "\n")
    w = arch_message(text, mark=dict(via="finish", headline=f"Have it finished: {it.get('title') or 'an item'}"))
    return dict(ok=True, waits=bool(w), text=text)


def needs_dismiss(key):
    def put(d):
        d.setdefault("dismissed", {})[key] = time.time()
        cut = time.time() - 14 * 86400
        d["dismissed"] = {k: t for k, t in d["dismissed"].items() if t > cut}
    with LOCK:
        d = needs_load(); put(d)
        castlib.write_atomic(NEEDS_FILE, json.dumps(d, indent=1) + "\n")


def herald_loop():
    while True:
        try:
            herald_once()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(8)


# ------------------------------------------------------------------ the Archmage: a chat with Claude Code
ARCH_FILE = os.path.join(STATE, "archmage.json")
ARCH_LOCK = threading.Lock()
ARCH_RUN = dict(busy=False, activity="", partial="", proc=None, since=0, trace=[], activity_t=0)
ARCH_MODES = ("auto", "acceptEdits", "plan")


def arch_state():
    try:
        d = json.load(open(ARCH_FILE, encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d.setdefault("session", None); d.setdefault("started", False); d.setdefault("chat", [])
    return d


def arch_save(d):
    os.makedirs(os.path.dirname(ARCH_FILE), exist_ok=True)
    json.dump(d, open(ARCH_FILE, "w", encoding="utf-8"), indent=1)


def arch_work(verb, note=None, asked=None, rule=None):
    cmd = [sys.executable, WORK_TOOL, verb, "Archmage", "--who", "main"] + (["--note", note] if note else []) + (["--asked", asked] if asked else []) + (["--sent-by", "rule", "--because", rule] if rule else [])
    subprocess.run(cmd, capture_output=True)


def arch_start(text, summon=None, rule=None, mark=None):
    """Start one turn in the background. Returns a sentence if he is busy, else None.
    summon: the character the owner asked for from its page; its run in this turn is marked as sent by "you".
    rule: the name of the rule that starts this turn, when the owner did not write the message; the turn is then
    marked as started by a rule in the chat, in the list of work and in his history. The guard holds as in any turn.
    mark: for an owner's message sent by a button rather than typed: {via, headline}, shown with it in the chat."""
    with ARCH_LOCK:
        if ARCH_RUN["busy"]:
            return "The Archmage is still working on the last message."
        ARCH_RUN.update(busy=True, activity="", partial="", since=time.time(), stopped=False, trace=[], refused=0, activity_t=time.time())
    threading.Thread(target=arch_run, args=(text, summon, rule, [dict(mark, text=text)] if mark else None), daemon=True).start()
    return None


def arch_message(text, mark=None):
    """A message of the owner from the chat. When he is in a turn (or messages already wait), it waits and is delivered
    when the turn ends; else it starts a turn. Returns the waiting entry, or None when a turn was started.
    mark: {via, headline} for a message that a button of the owner wrote (via "finish": "Have it finished" on the list)."""
    import uuid
    w = dict(id=uuid.uuid4().hex[:10], text=text, t=time.time(), **({k: str(v) for k, v in mark.items() if k in ("via", "headline")} if mark else {}))
    with ARCH_LOCK:
        d = arch_state()
        if ARCH_RUN["busy"] or d.get("waiting"):
            d.setdefault("waiting", []).append(w); arch_save(d)
            queued = True
        else:
            queued = False
    if not queued and arch_start(text, mark=mark):   # he started a turn of a rule in between: the message waits after all
        with ARCH_LOCK:
            d = arch_state(); d.setdefault("waiting", []).append(w); arch_save(d)
        queued = True
    if queued and not ARCH_RUN["busy"]:
        arch_inbox()
    return w if queued else None


def arch_unwait(wid):
    """The owner takes back a message that still waits. True when it was removed (it had not been delivered)."""
    with ARCH_LOCK:
        d = arch_state()
        left = [w for w in d.get("waiting") or [] if w.get("id") != wid]
        if len(left) == len(d.get("waiting") or []):
            return False
        d["waiting"] = left; arch_save(d)
        return True


# What happened in one turn of the chat, in order: the rows shown under a reply. Built from the events that
# `claude -p --output-format stream-json` prints (checked against Claude Code 2.1):
#   {"type": "assistant", "parent_tool_use_id": null, "message": {"content": [{"type": "tool_use", "id", "name", "input"}]}}
#       a step of the Archmage himself; for a helper the tool is "Agent" with input {description, subagent_type, prompt, run_in_background}
#   {"type": "user", "parent_tool_use_id": null, "message": {"content": [{"type": "tool_result", "tool_use_id", "content", "is_error"}]}}
#       how that step ended; a step the guard refused ends with is_error and the guard's text ("Refused by the Lab")
#   {"type": "system", "subtype": "task_started", "task_id", "tool_use_id", "subagent_type", "description", "is_backgrounded"}
#       Claude Code 2.1.3xx starts helpers in the background: the tool result comes at once ("Async agent launched"), the helper ends with a task_notification
#   {"type": "system", "subtype": "task_progress", "task_id", "description", "last_tool_name"}        what the helper is doing
#   {"type": "system", "subtype": "task_notification", "task_id", "status", "usage": {"total_tokens", "duration_ms"}}
#   {"type": "system", "subtype": "permission_denied", "tool_use_id", "tool_name", "agent_id"?}        refused by Claude Code's own check
# Events of a helper's own steps carry "parent_tool_use_id" and "agent_id" and are not rows.
TRACE_READS = {"Read", "Grep", "Glob", "LS", "NotebookRead", "WebFetch", "WebSearch"}
TRACE_QUIET = {"TodoWrite", "TaskCreate", "TaskUpdate", "TaskList", "TaskGet", "ToolSearch", "ListAgents", "Skill", "EnterPlanMode", "ExitPlanMode", "AskUserQuestion",
               "StructuredOutput", "EndConversation", "SendMessage", "TaskStop", "TaskOutput", "Yield", "BashOutput", "LSP"}
TRACE_KEEP = ("k", "n", "what", "tool", "by", "who", "sub", "desc", "name", "task", "status", "seconds", "sent_by", "because", "ruling", "reason", "link", "page", "doing", "run", "t",
              "why", "agent", "private")


def result_text(b):
    c = b.get("content")
    return c if isinstance(c, str) else " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict)) if isinstance(c, list) else ""


class Trace:
    """owner: whose turn it is, as written in "sent_by" of what it starts: "archmage", or the id of an advisor."""

    def __init__(self, turn, t0, summon=None, owner="archmage"):
        self.turn, self.t0, self.summon, self.items, self.by_id, self.tasks, self.linked, self.owner = turn, t0, summon, [], {}, {}, 0, owner

    def tool(self, b):
        """A step of the Archmage himself."""
        name, i, now = str(b.get("name") or ""), b.get("input") or {}, time.time()
        what = str(i.get("file_path") or i.get("pattern") or i.get("query") or i.get("url") or i.get("path") or i.get("command") or i.get("subagent_type") or "")
        last = self.items[-1] if self.items else None
        short = what = os.path.relpath(what, ROOT) if os.path.isabs(what) and inside(what, ROOT) else what   # a file of the project: as written from its top
        if name in ("Agent", "Task") and i.get("subagent_type") == "web-fetch":   # how Claude Code 2.1.3xx opens a web page for a session: shown as the read it is
            name, short = "WebFetch", " ".join(str(i.get("description") or "a web page").split())
            m = re.search(r"https?://\S+", str(i.get("prompt") or ""))
            short = what = m.group(0).rstrip(".,)") if m else short
        if name in TRACE_READS:
            if last and last["k"] == "read":
                row = last; row["n"] += 1; row["what"].append(short[:120])
            else:
                row = dict(k="read", n=1, what=[short[:120]], t=now); self.items.append(row)
            self.by_id[b.get("id")] = dict(k="did", tool=name, what=short[:300], t=now, hide=True, grp=row)   # a refusal of a read gets its own row
            return
        if name in ("Agent", "Task"):
            sub = str(i.get("subagent_type") or "")
            who = next((cid for cid, c in castlib.registry().items() if c.get("subagent") == sub), None)
            row = dict(k="sent", sub=sub, who=who, desc=" ".join(str(i.get("description") or "").split())[:160], status="running", t=now, bg=bool(i.get("run_in_background")),
                       sent_by="you" if who and who == self.summon else self.owner, because="asked for from its page" if who and who == self.summon else None, tool=name, what=sub)
            if who == "searcher":   # a Searcher has no shell and cannot announce itself: the Lab does it, from this event
                searcher_start(row, self.turn)
            kind = re.search(r"kind of work:?\W*(code|experiment|search|figure|other)\b", str(i.get("prompt") or ""), re.I)   # the color of a Hand, until its own record says it
            if kind and who == "worker":
                row["task"] = kind.group(1).lower()
        elif name == "Bash" and re.search(r"(^|[\s/])tools/write\.py(\s|$)", what):
            w, _ = guard_words(what)
            row = dict(k="writer", who="writer", desc=" ".join(str(w[2] if w and len(w) > 2 else "").split())[:160], status="running", t=now, sent_by=self.owner, tool=name, what=what[:300])
        elif name == "Bash" and re.search(r"(^|[\s/])tools/send\.py\s+(hand|continue)\s", what):   # a job handed to the Lab
            w, _ = guard_words(what)
            row = dict(k="job", tool=name, what=w[2] if w and len(w) > 2 else "", desc=" ".join(str(w[3] if w and len(w) > 3 else "").split())[:160], t=now)
        elif name == "Bash":
            row = dict(k="ran", tool=name, what=what[:300], t=now)
        else:
            row = dict(k="did", tool=name, what=what[:300], t=now, hide=name in TRACE_QUIET)
        self.items.append(row); self.by_id[b.get("id")] = row

    def refuse(self, tid, by):
        row = self.by_id.get(tid)
        if row is None or row.get("k") == "refused":
            return
        if row.get("hide") and row not in self.items:   # one of a group of reads: it was not read, so it leaves the group
            grp = row.pop("grp", None)
            if grp and row.get("what", "")[:120] in grp["what"]:
                grp["what"].remove(row["what"][:120]); grp["n"] -= 1
                if grp["n"] <= 0 and grp in self.items:
                    self.items.remove(grp)
            self.items.append(row)
        if row.get("who") == "searcher" and row.get("run"):
            searcher_end(row, "failed", "refused")
        for k in ("status", "who", "sub", "desc", "sent_by", "because", "bg", "run", "task"):
            row.pop(k, None)
        row.update(k="refused", by=by, hide=False)

    def result(self, b):
        """How a step of his ended."""
        row, text = self.by_id.get(b.get("tool_use_id")), result_text(b)
        if row is None:
            return
        if b.get("is_error") and "Refused by the Lab" in text:
            return self.refuse(b.get("tool_use_id"), "lab")
        if row["k"] == "sent" and not b.get("is_error") and text.lstrip().startswith("Async agent launched"):   # Claude Code started the helper in the background: it ends with a task_notification
            row["bg"] = True
        if row["k"] in ("sent", "writer") and row.get("status") == "running" and not (row.get("bg") and not b.get("is_error")):
            row.update(status="failed" if b.get("is_error") else "done", seconds=round(time.time() - row["t"], 1))
            row.pop("doing", None)
            if row.get("who") == "searcher":
                searcher_end(row, row["status"])

    def system(self, ev):
        st = ev.get("subtype")
        if st == "permission_denied" and not ev.get("agent_id"):
            self.refuse(ev.get("tool_use_id"), "claude")
        elif st == "task_started" and ev.get("tool_use_id") in self.by_id:
            self.tasks[ev.get("task_id")] = self.by_id[ev["tool_use_id"]]
            if ev.get("is_backgrounded") and self.by_id[ev["tool_use_id"]].get("k") == "sent":
                self.by_id[ev["tool_use_id"]]["bg"] = True
        elif st == "task_progress" and ev.get("task_id") in self.tasks:
            if self.tasks[ev["task_id"]].get("status") == "running":
                self.tasks[ev["task_id"]]["doing"] = " ".join(str(ev.get("description") or "").split())[:120]
        elif st == "task_notification" and ev.get("task_id") in self.tasks:
            row, ms = self.tasks[ev["task_id"]], (ev.get("usage") or {}).get("duration_ms")
            if row.get("k") == "sent":
                row.update(status="done" if ev.get("status") == "completed" else str(ev.get("status") or "ended"), seconds=round(ms / 1000, 1) if ms else round(time.time() - row["t"], 1))
                row.pop("doing", None)
                if row.get("who") == "searcher":
                    searcher_end(row, "done" if row["status"] == "done" else "failed", tokens=(ev.get("usage") or {}).get("total_tokens"))

    def link(self, force=False):
        """Find the run in the log that belongs to each helper (the helper writes it itself with work.py), mark that run
        as sent from the chat if it does not say so, and add the helpers that a rule started during this turn."""
        if not force and time.time() - self.linked < 2:
            return
        self.linked = time.time()
        claimed, logs = {r.get("run") for r in self.items if r.get("run")}, {}
        log = lambda cid: logs.setdefault(cid, castlib.log_read(cid))  # noqa: E731
        for row in self.items:
            if row.get("k") not in ("sent", "writer") or not row.get("who") or row["who"] == "searcher":   # a Searcher's record is written by the Lab itself
                continue
            rec = next((r for r in log(row["who"]) if r.get("run") == row["run"]), None) if row.get("run") else \
                next((r for r in log(row["who"]) if r.get("run") not in claimed and (r.get("started") or 0) >= row["t"] - 2 and r.get("turn") in (None, self.turn)), None)
            if rec is None:
                continue
            if not row.get("run"):
                row["run"] = rec["run"]; claimed.add(rec["run"])
                if rec.get("sent_by") is None or rec.get("turn") is None:
                    try:
                        castlib.log_change(row["who"], rec["run"], lambda old: dict(old, sent_by=old.get("sent_by") or row["sent_by"], because=old.get("because") or row.get("because"), turn=self.turn))
                    except Exception:  # noqa: BLE001
                        pass
            row.update({k: rec[k] for k in ("name", "task", "ruling", "reason", "link", "page") if rec.get(k)})
            row.update({k: rec[k] for k in ("sent_by", "because") if rec.get(k)})
        for cid in castlib.registry() if self.owner == "archmage" else ():   # what a rule started meanwhile is shown in the Archmage's chat only
            for rec in log(cid):
                if cid != "main" and rec.get("sent_by") == "rule" and (rec.get("started") or 0) >= self.t0 and rec.get("run") not in claimed:
                    claimed.add(rec["run"])
                    self.items.append(dict(k="started", who=cid, run=rec["run"], t=rec["started"], sent_by="rule"))
        for row in self.items:
            if row.get("k") == "started":
                rec = next((r for r in log(row["who"]) if r.get("run") == row["run"]), None) or {}
                row.update({k: rec[k] for k in ("name", "task", "because", "ruling", "reason", "link", "page", "status", "seconds") if rec.get(k) is not None})

    def close(self, notes):
        """The turn is over: what still says "running" was left working; refusals the guard noted and no event showed are added."""
        self.link(force=True)
        seen = sum(1 for r in self.items if r.get("k") == "refused" and r.get("by") == "lab")
        mine = [d for d in notes if not d.get("agent")]
        for row, d in zip([r for r in self.items if r.get("k") == "refused" and r.get("by") == "lab"], mine):   # the reason, as the check wrote it down
            row.update({k: d[k] for k in ("why", "private") if d.get(k)})
        for d in mine[seen:] + [d for d in notes if d.get("agent")]:   # a helper's refused step shows in no event of the turn itself
            self.items.append({k: v for k, v in dict(k="refused", by="lab", tool=d.get("blocked"), what=d.get("what"), t=d.get("t"), why=d.get("why"), agent=d.get("agent"), private=d.get("private")).items() if v is not None})
        for row in self.items:
            if row.get("k") in ("sent", "writer") and row.get("status") == "running":
                row["status"] = "still working" if row.get("bg") else "not finished"
                if row.get("who") == "searcher":
                    searcher_end(row, "failed", "the turn ended before it reported")
            row.pop("doing", None)

    def rows(self):
        return [{k: r[k] for k in TRACE_KEEP if r.get(k) is not None} for r in sorted(self.items, key=lambda r: r.get("t") or 0) if not r.get("hide")]

    def refused(self):
        """The refused steps, as counted on the shield. A helper's step refused by the rule that only the owner commits
        is shown in the trace but not counted: the shield counts what the character itself, or a Searcher it sent, tried."""
        return sum(1 for r in self.items if r.get("k") == "refused" and not (r.get("agent") and str(r.get("why") or "").startswith("git: ")))


def work_put(entry):
    """Add an entry to the list of background work, or change the one of the same run."""
    import work as worklib   # tools/work.py
    with WORK_LOCK:
        items = worklib.load()
        old = next((w for w in items if w.get("run") == entry.get("run")), None)
        if old is not None:
            old.update(entry)
        else:
            items.append(entry)
        worklib.save(items)


def searcher_start(row, turn):
    """A Searcher was sent: put it into the list of background work and into its log, as an amber Hand sent by the advisor."""
    row.update(run=castlib.new_run(), task="search")
    name = row.get("desc") or "A search"
    try:
        work_put(dict(name=name, kind="agent", where="local", who="searcher", task="search", status="running", started=row["t"], ended=None, run=row["run"], sent_by=row.get("sent_by"), turn=turn, asked=name))
        castlib.log_put(castlib.record(run=row["run"], who="searcher", name=name, asked=name, started=row["t"], status="running", sent_by=row.get("sent_by"), turn=turn, task="search"))
    except Exception:  # noqa: BLE001
        pass


def searcher_end(row, status, note=None, tokens=None):
    if not row.get("run") or row.get("closed"):
        if tokens and row.get("run"):
            castlib.log_change("searcher", row["run"], lambda old: dict(old, tokens_total=int(tokens)))
        return
    row["closed"] = True
    now = time.time()
    try:
        work_put(dict(run=row["run"], status=status, ended=now, **(dict(note=note) if note else {})))
        castlib.log_change("searcher", row["run"], lambda old: castlib.record(**dict(old, ended=now, seconds=None, status=status, result=note or ("reported back" if status == "done" else "did not finish"),
                                                                                    **(dict(tokens_total=int(tokens)) if tokens else {}))))
    except Exception:  # noqa: BLE001
        pass


def claude_follow(cmd, env, run, trace, notes, unarmed):
    """Run Claude Code for one turn of a chat and follow its events to the end. `run` is the dict the browser is shown
    from while the turn goes (activity, partial, trace, refused, proc). `notes` is the notes file of the guard, or None
    when the turn runs without it; `unarmed` is what to say when Claude Code did not load the guard, in which case the
    turn is stopped before its first step. Returns dict(answer, err, model, tin, tout, cost)."""
    answer, err, checked = "", None, False
    dump = open(os.environ["LAB_STREAM_DUMP"], "a", encoding="utf-8") if os.environ.get("LAB_STREAM_DUMP") else None   # for looking at the events
    model, tin, tout, cost, tasks = None, None, None, None, {}
    try:
        if not shutil.which("claude"):
            raise FileNotFoundError("claude")
        proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        run.update(proc=proc)
        for ln in proc.stdout:
            if dump:
                dump.write(ln); dump.flush()
            try:
                ev = json.loads(ln)
            except ValueError:
                continue
            try:   # the trace of the turn; a mistake in it must not stop the turn
                if ev.get("type") in ("assistant", "user") and not ev.get("parent_tool_use_id") and not ev.get("agent_id"):
                    for b in ev.get("message", {}).get("content", []) if isinstance(ev.get("message", {}).get("content"), list) else []:
                        if b.get("type") == "tool_use" and ev["type"] == "assistant":
                            trace.tool(b)
                        elif b.get("type") == "tool_result" and ev["type"] == "user":
                            trace.result(b)
                elif ev.get("type") == "system":
                    trace.system(ev)
                trace.link()
                run.update(trace=trace.rows(), refused=trace.refused())
            except Exception:  # noqa: BLE001
                pass
            if notes and not checked and ev.get("type") in ("assistant", "user"):
                # the first step: by now the session has started, so the guard must have written its line
                checked = True
                if not guard_notes(notes)[0]:
                    err = unarmed
                    proc.kill()
                    break
            if ev.get("type") == "assistant" and not ev.get("parent_tool_use_id"):
                for b in ev.get("message", {}).get("content", []):
                    if b.get("type") == "text" and b.get("text", "").strip():
                        run.update(partial=b["text"])
                    elif b.get("type") == "tool_use":
                        i = b.get("input") or {}
                        what = i.get("description") or i.get("file_path") or i.get("pattern") or i.get("query") or i.get("url") or i.get("command") or i.get("subagent_type") or i.get("summary") or ""
                        run.update(activity=(b.get("name", "") + ": " + str(what))[:140], activity_t=time.time())
            elif ev.get("type") == "user" and not ev.get("parent_tool_use_id") and not ev.get("agent_id") and isinstance((ev.get("message") or {}).get("content"), list) \
                    and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in ev["message"]["content"]):
                run.update(activity="thinking", activity_t=time.time())   # his step came back: he is no longer on it
            elif ev.get("type") == "system" and ev.get("subtype") == "init":
                model = ev.get("model") or model
            elif ev.get("type") == "system" and ev.get("subtype") == "task_started":
                tasks[ev.get("task_id")] = (ev.get("subagent_type"), time.time())
            elif ev.get("type") == "system" and ev.get("subtype") == "task_notification" and ev.get("task_id") in tasks:
                try:
                    if tasks[ev["task_id"]][0] != "searcher":   # a Searcher's tokens are put on its record by the trace
                        subagent_tokens(*tasks[ev["task_id"]], (ev.get("usage") or {}).get("total_tokens"))
                except Exception:  # noqa: BLE001
                    pass
            elif ev.get("type") == "result":
                # the numbers of the last result event count the whole turn, the subagents included
                tin, tout = claude_usage(ev)
                cost = ev.get("total_cost_usd", cost)
                answer = ev.get("result") or ""
                if ev.get("is_error"):
                    err = answer or ev.get("subtype") or "ended with an error"
        proc.wait()
        if not answer and not err:
            err = (proc.stderr.read() or "no answer").strip().splitlines()[-1][:300] if proc.returncode else (run["partial"] and None)
            answer = answer or run["partial"]
    except FileNotFoundError:
        err = "Claude Code is not installed on this computer, so there is no answer. Install it and sign in (run `claude` once in a terminal), then send the message again."
    except Exception as e:  # noqa: BLE001
        err = repr(e)[:300]
    if dump:
        dump.close()
    return dict(answer=answer, err=err, model=model, tin=tin, tout=tout, cost=cost)


def guard_words(cmd):
    """The words of a shell command as the guard reads them (app/guard.py)."""
    import importlib.util
    if "mod" not in _GUARD:
        spec = importlib.util.spec_from_file_location("lab_guard", GUARD); _GUARD["mod"] = importlib.util.module_from_spec(spec); spec.loader.exec_module(_GUARD["mod"])
    return _GUARD["mod"].words(cmd)


_GUARD = {}


def subagent_tokens(sub_type, since, total):
    """Claude Code reports how many tokens a subagent used when it ends. Put that on the subagent's own run in the log:
    the newest run of that character that began after it was started and has no token count yet."""
    who = next((cid for cid, c in castlib.registry().items() if c.get("subagent") == sub_type), None)
    if not who or not total:
        return
    for r in reversed(castlib.log_read(who)):
        if (r.get("started") or 0) >= since - 5 and r.get("tokens_total") is None and r.get("tokens_in") is None:
            castlib.log_change(who, r["run"], lambda old: dict(old, tokens_total=int(total)))
            return


GUARD_HOOK = dict(path=GUARD)   # the copy of guard.py that hooks run; serve() makes it


def stable_python():
    """A Python for programs that must outlive this server, such as the guard that Claude Code runs before every step
    of a rule run. The server itself runs in a short-lived environment that `uv` deletes when the server stops; a hook
    that named that Python failed after a restart, and Claude Code then refused every step of the runs still going
    (26 November 2026). The guard needs only the standard library, so the base Python of that environment serves."""
    for p in (getattr(sys, "_base_executable", None), shutil.which("python3", path=child_env().get("PATH")), sys.executable):
        if p and os.access(os.path.realpath(p), os.X_OK) and ".tmp" not in os.path.realpath(p).split(os.sep)[-3]:
            return os.path.realpath(p)
    return sys.executable


def guard_install():
    """Copy guard.py into the state folder, whole and at once: a hook then never reads a half-edited guard.py while the
    app is being changed. In --dev mode the hook runs app/guard.py itself."""
    if dev_mode():
        GUARD_HOOK["path"] = GUARD; return
    dst = os.path.join(STATE, "guard_run.py")
    castlib.write_atomic(dst, open(GUARD, encoding="utf-8").read())
    GUARD_HOOK["path"] = dst


def arch_guard(sid, profile="archmage"):
    """What is added to the command of Claude Code so that the Archmage cannot do the work himself: (arguments, notes
    file). A hook, given for this run only and written to no settings file, runs app/guard.py before every tool call.
    The guard lets the calls of subagents pass and refuses the main agent's own calls except reading, starting
    subagents and a few commands. It writes "armed" into the notes file when the session starts and one line for
    each call it refused."""
    notes = os.path.join(STATE, f"guard_{sid}.jsonl")
    os.makedirs(STATE, exist_ok=True)
    if os.path.exists(notes):
        os.remove(notes)
    # a check that fails blocks: Claude Code lets a call through when a hook ends with any code other than 2, unless the
    # hook says onFailure "block" (checked with Claude Code 2.1.332); the "|| exit 2" holds the same if that field is ever dropped
    hook = dict(type="command", command=" ".join(shlex.quote(x) for x in (stable_python(), GUARD_HOOK["path"], ROOT, LABREL, notes, profile)) + " || exit 2", timeout=30)
    return ["--settings", json.dumps(dict(hooks=dict(PreToolUse=[dict(matcher="*", hooks=[dict(hook, onFailure="block")])], SessionStart=[dict(hooks=[hook])])))], notes


def guard_notes(notes):
    """(armed, the refused calls in order) from the notes file of the guard."""
    armed, blocked = False, []
    for ln in read_text(notes).splitlines() if notes else []:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        armed = armed or bool(d.get("armed"))
        if d.get("blocked"):
            blocked.append(d)
    return armed, blocked


def arch_run(text, summon=None, rule=None, shown=None, headline=None):
    """One turn: run Claude Code without a terminal, in the lasting session of the Lab, and follow its steps.
    shown: the owner's messages as shown in the chat, when several waiting ones are delivered in this one turn;
    headline: for a turn started by a rule, a short line shown above its (folded) text."""
    import uuid
    with ARCH_LOCK:
        d = arch_state()
        if not d["session"]:
            d["session"], d["started"] = str(uuid.uuid4()), False
        now = time.time()
        if shown:   # each a text, or a waiting entry (with via and headline when a button wrote it)
            d["chat"] += [dict(role="you", t=now, delivered=True, **({k: x[k] for k in ("text", "via", "headline") if x.get(k)} if isinstance(x, dict) else dict(text=x))) for x in shown]
        else:
            d["chat"].append(dict(role="you", text=text, t=now, **(dict(rule=rule) if rule else {}), **(dict(headline=headline) if headline else {})))
        arch_save(d)
        sid, started = d["session"], d["started"]
    st = (castlib.registry().get("main") or {}).get("settings") or {}
    mode = st.get("permission_mode") if st.get("permission_mode") in ARCH_MODES else "auto"
    cmd = ["claude", "-p", text, "--output-format", "stream-json", "--verbose", "--permission-mode", mode, "--append-system-prompt", with_lessons("main", brief("main"))]
    if re.fullmatch(r"[A-Za-z0-9._\[\]-]+", str(st.get("model") or "")):
        cmd += ["--model", st["model"]]
    cmd += ["--resume", sid] if started else ["--session-id", sid]
    notes, blocked = None, None
    if not st.get("may_work"):   # the default: he plans and delegates, and the program holds him to it
        extra, notes = arch_guard(sid)
        cmd += extra
    else:   # his instruction says that the Lab refuses his own steps; with the setting on, only the steps of git that the owner takes are refused
        extra, notes = arch_guard(sid, "open")
        cmd += extra
        cmd[cmd.index("--append-system-prompt") + 1] += ("\n\nFor now the owner has switched on \u201cMay do the work himself\u201d on your page: you may edit files and run commands yourself where that is quicker than sending a Hand. "
                                                         "The Lab still refuses, for you and your helpers, every step of git that commits, pushes, stages files or throws work away: the owner commits on the commit page.")
    env = child_env()
    t0 = time.time()
    turn = castlib.new_run()
    trace = Trace(turn, t0, summon)
    # every tool a helper runs in this turn sees who started it (tools/cast.py, origin)
    env.update(LAB_SENT_BY="archmage", LAB_TURN=turn, LAB_SUMMON=summon or "")
    arch_work("start", "thinking", asked=text, rule=rule)
    got = claude_follow(cmd, env, ARCH_RUN, trace, notes,
                        "The rule that I do not do the work myself could not be switched on (Claude Code did not load the Lab's check), so I stopped before doing anything. "
                        "This can happen after an update of Claude Code. To run without the rule, turn on \u201cMay do the work himself\u201d on my page.")
    answer, err, model, tin, tout, cost = (got[k] for k in ("answer", "err", "model", "tin", "tout", "cost"))
    if err and err.startswith("Claude Code is not installed"):
        err = "Claude Code is not installed on this computer, so the Archmage cannot answer. Install it and sign in (run `claude` once in a terminal), then send the message again."
    stopped = ARCH_RUN.get("stopped")
    refusals = []
    if notes:
        refusals = guard_notes(notes)[1]; blocked = sum(1 for r in refusals if not r.get("agent"))   # his own; a helper's refused step is in the trace
        if os.path.exists(notes):
            os.remove(notes)
    try:
        trace.close(refusals)
    except Exception:  # noqa: BLE001
        pass
    kept = dict(trace=trace.rows(), refused=trace.refused(), turn=turn, seconds=round(time.time() - t0, 1))   # stored with the reply
    # Claude Code counts tokens and cost over the whole session; for a resumed one this turn's share is the growth since the last turn
    use = dict(tin=tin, tout=tout, cost=cost)
    with ARCH_LOCK:
        was = (arch_state().get("usage") or {}) if started else {}
    was = was if was.get("session") == sid else {}
    tin, tout, cost = ((v - was[k] if was.get(k) is not None and v >= was[k] else v) if v is not None else None for k, v in use.items())
    with ARCH_LOCK:
        d = arch_state(); d["started"] = True
        if d.get("session") == sid:
            d["usage"] = dict({k: v if v is not None else was.get(k) for k, v in use.items()}, session=sid)
        if stopped:
            d["chat"].append(dict(kept, role="archmage", text="Stopped." + (" Before stopping I had written:\n\n" + ARCH_RUN["partial"] if ARCH_RUN["partial"] else ""), t=time.time()))
        elif err:
            d["chat"].append(dict(kept, role="archmage", text="I could not finish: " + str(err), error=True, t=time.time()))
        else:
            d["chat"].append(dict(kept, role="archmage", text=answer, t=time.time()))
        arch_save(d)
    long = time.time() - t0 > 60
    cmdw = [sys.executable, WORK_TOOL, "fail" if err and not stopped else "done", "Archmage", "--who", "main", "--note", "stopped" if stopped else ("answered in the chat" if not err else "did not finish")]
    if long and answer and not stopped:
        cmdw += ["--say", (answer.strip().split("\n\n")[0])[:320]]
    cmdw += ["--result", "stopped" if stopped else (str(err)[:400] if err else " ".join(answer.split())[:400])]
    for flag, v in (("--tokens-in", tin), ("--tokens-out", tout), ("--cost", cost), ("--model", model), ("--blocked", blocked)):
        if v is not None:
            cmdw += [flag, str(v)]
    cmdw += ["--usage-scope", "turn", "--session", sid]
    subprocess.run(cmdw, capture_output=True)
    ARCH_RUN.update(busy=False, activity="", partial="", proc=None, stopped=False, trace=[], refused=0)
    try:   # what waited for the end of this turn: the owner's messages, then the reports of jobs that ended
        arch_inbox()
    except Exception as e:  # noqa: BLE001  the rules loop tries again
        print(f"archmage: inbox: {e!r}", flush=True)


def arch_view():
    with ARCH_LOCK:
        d = arch_state()
    chat = [dict(m, html=md_chat(m["text"]) if m["role"] != "you" else None) for m in d["chat"][-60:]]
    busy, trace = ARCH_RUN["busy"], ARCH_RUN.get("trace") or [] if ARCH_RUN["busy"] else []
    activity, act_t = ARCH_RUN["activity"], ARCH_RUN.get("activity_t") or ARCH_RUN["since"]
    held = [r for r in trace if r.get("k") == "sent" and r.get("status") == "running"]
    if busy and held:   # his turn waits for a helper he started inside it: say so, and for how long
        r = held[0]
        who = "a Hand" if r.get("who") == "worker" else ((castlib.registry().get(r.get("who")) or {}).get("name") or "a helper")
        activity, act_t = f"waiting for {who}" + (f": {r['desc']}" if r.get("desc") else "") + (f" ({r['doing']})" if r.get("doing") else ""), r.get("t") or act_t
    return dict(chat=chat, busy=busy, activity=activity, activity_t=act_t, since=ARCH_RUN["since"], trace=trace,
                partial=md_chat(ARCH_RUN["partial"]) if busy and ARCH_RUN["partial"] else "", waiting=d.get("waiting") or [], jobs=jobs_view(), now=time.time())


def arch_refused():
    """How many of his own steps were refused in the turn that is running, or in his latest reply until the next message."""
    if ARCH_RUN["busy"]:
        return ARCH_RUN.get("refused") or 0
    chat = arch_state()["chat"]
    return (chat[-1].get("refused") or 0) if chat and chat[-1].get("role") == "archmage" else 0


# ------------------------------------------------------------------ the advisors: the Librarian and the Arithmancer
# An advisor is a character with conversations of its own. Each message of a thread is one run of Claude Code, as for
# the Archmage: `claude -p <message> --append-system-prompt <the advisor's instruction and lessons>`, in the session of
# that thread, with the stream read live. The run is the advisor itself (the session, not a helper of somebody), so
# the Librarian can start helpers: his Searchers. Every run gets the guard (app/guard.py) with the advisor's profile.
# A thread is one topic with its own session: the owner's threads (kind "owner") are listed in the drawer; a question
# asked with tools/ask.py is a thread of the kind "consult", listed under Consultations on the advisor's page.
ADV_DIR = os.path.join(STATE, "advisors")
ADV_LOCK = threading.Lock()
ADV_RUNS = {}   # id of a thread: what the browser is shown while a run of that thread goes
ADV_MAX = 4     # runs of advisors at once, all threads together
ADV_PROFILE = {v: k for k, v in castlib.ADVISORS.items()}   # the id in cast.json: the name of the profile in the guard
ADV_DEPTH = {"shelf": "From the shelf only: answer from your Library and the files of the project. Do not search the web and send no Searcher.",
             "search": "At most a search: start at the shelf; if it does not answer, you may search the web yourself or send one or two Searchers.",
             "survey": "A survey: start at the shelf, then send several Searchers, write a Library note for every work read, and end with a page in the Library that the index lists."}
ADV_FRAME = """You are run by the Research Lab, a local web app, as {name}. Today is {date}. Your reply is read as Markdown in a narrow
side panel (or printed to whoever asked through ask.py): the conclusion first, short, and they will ask for more.
Formulas are written as \\( ... \\) and \\[ ... \\]. Dates are written 28.11.2026, or 28.11. where the year is clear
(file names and a cited work's own dates keep their form). Nobody can approve steps here and nobody watches them.

The Lab checks each of your steps before it runs and refuses what is not on your list; a refused step is counted and
shown to the owner. Do not look for a way around a refusal. Your list: {can}

Your instruction follows. It also describes the check you do as a reviewer when a rule starts you; in this
conversation you are asked directly, so the parts about a report page and about work.py do not apply.

"""
ADV_CAN = {"citations": "read files, and search them with grep, rg, find, cat, head, tail, wc; WebSearch, and WebFetch (when WebFetch is not offered to you directly, open a page through a helper of the "
                        "subagent type \"web-fetch\"); never with the owner's name, the project's name or unpublished text of ours; start Searchers (the subagent type \"searcher\") and no "
                        "other helper; write Markdown files inside {lab}/pages/library/ only; run python3 {lab}/tools/library.py, discuss.py, ask.py and work.py, and git status, git log, git diff, "
                        "git show, ls, pwd, each as one plain command without pipes or redirection.",
           "skeptic": "read files, and search them with grep, rg, find, cat, head, tail, wc; run python3 {lab}/tools/propose.py (to record the smallest run that would settle a rival), discuss.py, "
                      "ask.py and work.py, and git status, git log, git diff, git show, ls, pwd, each as one plain command without pipes or redirection. You cannot edit any file, use the web or "
                      "start helpers; a proposal is only a proposal and becomes an experiment through a page, the Judge and the owner's approval.",
           "proof": "read files, and search them with grep, rg, find, cat, head, tail, wc; run python3 {lab}/tools/discuss.py, ask.py and work.py, and git status, git log, git diff, git show, ls, pwd, "
                    "each as one plain command without pipes or redirection. You cannot edit "
                    "any file, use the web or start helpers, with one exception: you may write Markdown drafts of the notation page inside {lab}/state/drafts/notation/ and run "
                    "python3 {lab}/tools/notation.py (draft, check, propose, list, show). The notation page is written by the Lab when the owner presses Adopt on a line you "
                    "propose, or Agree on a change set you propose with notation.py."}
NOTATION = os.path.join(PAGES, "guide", "notation.md")
NOTATION_HEAD = "| Symbol | Meaning | How it is written | Where it was settled |\n|---|---|---|---|\n"
PROPOSAL = re.compile(r"^```notation[ \t]*\n(.*?)^```[ \t]*$", re.M | re.S)


def adv_file(cid):
    return os.path.join(ADV_DIR, cid + ".json")


def adv_state(cid):
    try:
        d = json.load(open(adv_file(cid), encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d.setdefault("threads", [])
    return d


def adv_change(cid, fn):
    """Apply fn(state) under the lock and write it back; the return value of fn is passed on."""
    with ADV_LOCK:
        d = adv_state(cid)
        out = fn(d)
        castlib.write_atomic(adv_file(cid), json.dumps(d, indent=1, ensure_ascii=False) + "\n")
    return out


def adv_thread(d, tid):
    return next((t for t in d["threads"] if t.get("id") == tid), None)


def adv_new(cid, title="", kind="owner", **more):
    import uuid
    now = time.time()
    t = dict(id=castlib.new_run()[:10], kind=kind, title=" ".join(str(title).split())[:100] or "New thread", session=str(uuid.uuid4()), started=False, chat=[], created=now, updated=now, archived=False)
    t.update({k: v for k, v in more.items() if v})
    adv_change(cid, lambda d: d["threads"].append(t))
    return t


def adv_busy(tid):
    return bool((ADV_RUNS.get(tid) or {}).get("busy"))


def who_words(by):
    """Who asked, in words, from the id that was recorded."""
    reg = castlib.registry()
    if by in (None, "", "you"):
        return "the owner"
    if by == "archmage" or by == "main":
        return "the Archmage, or a helper in a turn of his"
    if by in reg:
        return {"worker": "a Hand"}.get(by, reg[by]["name"])
    return {"terminal": "someone at a terminal", "rule": "a run that a rule started"}.get(by, str(by)[:40])


def adv_prompt(cid, t, text):
    """The message as the advisor receives it: in the first message of a thread, who asks and what the thread is about."""
    if t.get("started"):
        return text
    parts = []
    if t["kind"] == "consult":
        depth = t.get("depth")
        parts.append(f"You are consulted through the Lab's tool ask.py by {who_words(t.get('by'))}. Only your final message is returned to them, so it must stand alone: the answer first, "
                     "then what it rests on. If the question is the owner's to decide, put it on your list with discuss.py and say that you did.")
        if cid == "citations":
            parts.append("Depth asked for: " + (ADV_DEPTH[depth] if depth in ADV_DEPTH else "not named. Start at the shelf; go as far as a search (one or two Searchers) only if the shelf does not answer; no survey."))
    else:
        parts.append(f"The owner of the project writes to you in your chat in the Lab. The thread is called “{t['title']}”.")
    if t.get("preface"):
        parts.append("This thread was opened from your list of things to discuss with the owner. The item, as it is shown to the owner as your first message:\n<<<\n" + t["preface"] + "\n>>>")
    if t.get("page"):
        parts.append(writer_about(t["page"]) if cid == WRITER else f"It is about this page of the Lab: {LABREL}/pages/{t['page']}\nRead it first.")
    if t.get("paper"):
        parts.append("This thread is the discussion of the paper of that note, shown at the end of the note's page in the Library; every later message of the owner "
                     "here is about this paper. Keep your note as it is unless the owner asks you to change it.")
    if t.get("quote"):
        parts.append("They selected this passage on the page:\n<<<\n" + t["quote"][:6000] + "\n>>>")
    return "\n\n".join(parts) + "\n\nTheir message:\n" + text


def adv_start(cid, tid, text, by="you", depth=None):
    """Start one run of an advisor in a thread, in the background. Returns a sentence when it cannot start, else None.
    depth: for this message only, one of ADV_DEPTH (a paper's thread in the Library chooses it per message)."""
    c = talkers().get(cid)
    if not c:
        return "There is no such advisor."
    with ADV_LOCK:
        if adv_thread(adv_state(cid), tid) is None:
            return "There is no such thread."
        if adv_busy(tid):
            return f"{c['name']} is still working on the last message of this thread."
        if sum(1 for r in ADV_RUNS.values() if r.get("busy")) >= ADV_MAX:
            return f"{ADV_MAX} runs of the advisors are going at once, which is the most. Try again when one has ended."
        ADV_RUNS[tid] = dict(busy=True, who=cid, activity="", partial="", proc=None, since=time.time(), stopped=False, trace=[], refused=0)
    threading.Thread(target=adv_run, args=(cid, tid, text, by, depth if depth in ADV_DEPTH else None), daemon=True).start()
    return None


def adv_run(cid, tid, text, by, depth=None):
    """One run: Claude Code without a terminal, in the session of the thread, under the advisor's profile of the guard."""
    run, c, t0, turn = ADV_RUNS[tid], castlib.registry()[cid], time.time(), castlib.new_run()

    def begin(d):
        t = adv_thread(d, tid)
        prompt = adv_prompt(cid, t, text)
        if depth:
            prompt += "\n\nDepth asked for this message: " + ADV_DEPTH[depth]
        t["chat"].append({k: v for k, v in dict(role="you", text=text, t=t0, by=None if by == "you" else by, quote=None if t.get("started") else t.get("quote"),
                                                page=None if t.get("started") else t.get("page"), depth=depth).items() if v})
        t["updated"] = t0
        return dict(t), prompt
    t, prompt = adv_change(cid, begin)
    if cid == WRITER:   # the tools that only read, as for the owl: no guard is needed, since he can neither edit nor run anything
        chat_brief = next((os.path.join(ROOT, x["path"]) for x in c.get("also") or [] if str(x.get("path", "")).endswith("/writer_chat.md")), WRITER_BRIEF)   # editable on his page
        system = (WRITER_FRAME.format(date=eu_date(time.localtime()), lab=LABREL) + read_text(chat_brief).strip() + "\n\n" + with_lessons(cid, brief(cid))
                  + "\n\n" + read_text(os.path.join(PAGES, "guide", "writing.md")).strip())
        cmd = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose", "--tools", "Read,Grep,Glob", "--allowed-tools", "Read,Grep,Glob",
               "--permission-mode", "dontAsk", "--append-system-prompt", system]
        s = c.get("settings") or {}
        cmd += ["--model", str(s.get("model") or "opus")] + (["--effort", s["effort"]] if s.get("effort") in castlib.EFFORTS else [])
        cmd += ["--resume", t["session"]] if t.get("started") else ["--session-id", t["session"]]
        notes = None
    else:
        frame = ADV_FRAME.format(name=c["name"], date=eu_date(time.localtime()), can=ADV_CAN.get(cid, "").format(lab=LABREL))
        cmd = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose", "--permission-mode", "auto", "--append-system-prompt", frame + with_lessons(cid, brief(cid))]
        m = agent_model(c)   # the setting on the advisor's page
        cmd += (["--model", m] if m != "inherit" else []) + (["--resume", t["session"]] if t.get("started") else ["--session-id", t["session"]])
        extra, notes = arch_guard(t["session"], ADV_PROFILE[cid])
        cmd += extra
    env = {k: v for k, v in child_env().items() if k not in ("LAB_SUMMON", "LAB_RULE_RUN", "LAB_BECAUSE")}
    env.update(LAB_SENT_BY=cid, LAB_TURN=turn, LAB_ADVISOR=cid, LAB_THREAD=tid, LAB_ASK_DEPTH="1" if t["kind"] == "consult" else "0")
    trace = Trace(turn, t0, owner=cid)
    name = "Consultation" if t["kind"] == "consult" else "Chat"
    castlib.log_put(castlib.record(run=turn, who=cid, name=name, asked=text[:2000], started=t0, status="running", asked_by=by, thread=tid))
    got = claude_follow(cmd, env, run, trace, notes,
                        f"The Lab's check of my steps could not be switched on (Claude Code did not load it), so I stopped before doing anything. This can happen after an update of Claude Code.")
    answer, err, stopped = got["answer"], got["err"], run.get("stopped")
    refusals = guard_notes(notes)[1]
    if notes and os.path.exists(notes):
        os.remove(notes)
    try:
        trace.close(refusals)
    except Exception:  # noqa: BLE001
        pass
    kept = dict(trace=trace.rows(), refused=trace.refused(), turn=turn, seconds=round(time.time() - t0, 1), role="advisor", t=time.time())
    if stopped:
        kept.update(text="Stopped." + (" Before stopping I had written:\n\n" + run["partial"] if run["partial"] else ""))
    elif err:
        kept.update(text="I could not finish: " + str(err), error=True)
    else:
        kept.update(text=answer)

    # Claude Code counts tokens and cost over the whole session of a thread; this run's share is the growth since the last one
    use = dict(tin=got["tin"], tout=got["tout"], cost=got["cost"])
    was = t.get("usage") or {}
    share = {k: (v - was[k] if was.get(k) is not None and v >= was[k] else v) if v is not None else None for k, v in use.items()}

    def end(d):
        th = adv_thread(d, tid)
        if th is not None:
            th["chat"].append(kept); th["updated"] = time.time()
            th["usage"] = {k: v if v is not None else was.get(k) for k, v in use.items()}
            th["started"] = th.get("started") or not (err and not got["model"])   # a run that never began leaves no session to resume
    adv_change(cid, end)
    castlib.log_put(castlib.record(run=turn, who=cid, name=name, asked=text[:2000], started=t0, ended=time.time(), status="stopped" if stopped else "failed" if err else "done",
                                   result="stopped" if stopped else (str(err)[:400] if err else " ".join(answer.split())[:400]), model=got["model"], tokens_in=share["tin"], tokens_out=share["tout"],
                                   cost_usd=share["cost"], blocked=len(refusals) or None, asked_by=by, thread=tid))
    run.update(busy=False, activity="", partial="", proc=None, trace=[])


def proposals(text):
    """The lines for the notation page that a reply proposes: [{latex, meaning, status}], in order. A proposal is a
    fenced block marked `notation` with one `key: value` per line; `latex` and `meaning` are needed."""
    out = []
    for m in PROPOSAL.finditer(text or ""):
        d = {}
        for ln in m.group(1).splitlines():
            k, sep, v = ln.partition(":")
            if sep and k.strip().lower() in ("latex", "meaning", "status"):
                d[k.strip().lower()] = " ".join(v.split())
        latex = d.get("latex", "").strip("$").replace("\\(", "").replace("\\)", "").replace("`", "").strip().replace("\\|", "\\Vert ").replace("|", "\\vert ")
        meaning = d.get("meaning", "").replace("|", "∣")
        out.append(dict(latex=" ".join(latex.split()), meaning=meaning, status=d.get("status", "")[:80], ok=bool(latex and meaning)))
    return out


def notation_rows():
    """(lines of the page, {latex: (index of its line, meaning)}) for the rows of the table of the notation page."""
    lines, rows = read_text(NOTATION).splitlines(), {}
    for i, ln in enumerate(lines):
        cells = [c.strip() for c in ln.strip().strip("|").split(" | ")] if ln.startswith("|") else []
        m = re.fullmatch(r"`(.+)`", cells[2]) if len(cells) == 4 else None
        if m:
            rows[m.group(1)] = (i, cells[1], cells[3])
    return lines, rows


def notation_adopt(p, where):
    """Add the proposed line to the notation page, or replace the line of the same symbol. The rows that the template
    ships as examples go when the first line is adopted."""
    lines, rows = notation_rows()
    row = f"| \\({p['latex']}\\) | {p['meaning']} | `{p['latex']}` | {where} |"
    if p["latex"] in rows:
        lines[rows[p["latex"]][0]] = row
    else:
        last = max((i for i, _, _ in rows.values()), default=None)
        if last is None:
            lines += ([""] if lines and lines[-1].strip() else []) + NOTATION_HEAD.strip("\n").split("\n") + [row]
        else:
            lines.insert(last + 1, row)
    lines = [ln for i, ln in enumerate(lines) if not any(i == j and w.startswith("Example") and k != p["latex"] for k, (j, _, w) in rows.items())]
    castlib.write_atomic(NOTATION, "\n".join(lines).rstrip("\n") + "\n")


def proposal_html(p, i, k):
    """A proposed line as a card with its Adopt button; what the notation page says now is shown beside it."""
    if not p["ok"]:
        return '<div class="prop bad"><p class="why">A proposal for the notation page that cannot be read: it needs a line <code>latex:</code> and a line <code>meaning:</code>.</p></div>'
    _, rows = notation_rows()
    now = rows.get(p["latex"])
    if now and now[1] == p["meaning"]:
        foot = '<span class="pill good">on the notation page</span>'
    else:
        old = f'<p class="prop-old"><span class="why">The notation page now says:</span>{md_chat(now[1])}</p>' if now and not now[2].startswith("Example") else ""
        foot = old + f'<button type="button" class="adopt" data-msg="{i}" data-k="{k}">{"Adopt in its place" if old else "Adopt"}</button><span class="form-msg small"></span>'
    return (f'<div class="prop"><div class="prop-h"><span class="prop-s">\\({E(p["latex"])}\\)</span><code>{E(p["latex"])}</code></div><div class="prop-m">{md_chat(p["meaning"])}</div>'
            + (f'<p class="why">{E(p["status"])}</p>' if p["status"] else "") + f'<div class="prop-f">{foot}</div></div>')


def adv_html(text, i):
    """A reply of an advisor as HTML; each proposal for the notation page becomes a card."""
    props, cards_nc = proposals(text), notation_web.chat_cards(text)   # a link to a change set of the notation page becomes a card too
    if not props:
        return md_chat(text) + cards_nc
    n = iter(range(len(props)))
    body = md_chat(PROPOSAL.sub(lambda m: f"\n\nzzprop{next(n)}zz\n\n", text))
    return re.sub(r"(?:<p>)?zzprop(\d+)zz(?:</p>)?", lambda m: proposal_html(props[int(m.group(1))], i, int(m.group(1))), body) + cards_nc


def adv_thread_row(t):
    return dict(id=t["id"], title=t["title"], kind=t["kind"], by=t.get("by"), updated=t.get("updated"), created=t.get("created"), n=len(t["chat"]), archived=bool(t.get("archived")), busy=adv_busy(t["id"]),
                depth=t.get("depth"), page=t.get("page"))


def adv_view(cid):
    """An advisor for the drawer and for its page: the threads, newest first, and the list of things to discuss."""
    import discuss
    c = castlib.registry()[cid]
    ts = sorted(adv_state(cid)["threads"], key=lambda t: -(t.get("updated") or 0))
    return dict(id=cid, name=c["name"], threads=[adv_thread_row(t) for t in ts if t["kind"] != "consult"], consults=[adv_thread_row(t) for t in ts if t["kind"] == "consult"][:40],
                discuss=[dict(i, when=f_when(i.get("added")), by_words=who_words(i.get("by")) if i.get("by") else "") for i in discuss.open_items(cid)][::-1])


def adv_thread_view(cid, tid):
    t = adv_thread(adv_state(cid), tid)
    if t is None:
        return dict(error="There is no such thread.")
    run, c = ADV_RUNS.get(tid) or {}, castlib.registry()[cid]
    busy = bool(run.get("busy"))
    chat = [dict({k: v for k, v in m.items() if k != "rewrites"}, html=(writer_html(m["text"], i, m.get("rewrites")) if cid == WRITER else adv_html(m["text"], i)) if m["role"] != "you" else None)
            for i, m in enumerate(t["chat"])][-80:]
    return dict(id=tid, advisor=cid, name=c["name"], title=t["title"], kind=t["kind"], by=who_words(t.get("by")) if t["kind"] == "consult" else None, archived=bool(t.get("archived")), chat=chat,
                pending=None if t.get("started") or t["chat"] and t["chat"][0]["role"] == "you" else {k: t[k] for k in ("quote", "page") if t.get(k)} or None,
                busy=busy, activity=run.get("activity") or "" if busy else "", since=run.get("since") or 0, trace=run.get("trace") or [] if busy else [],
                partial=md_chat(run["partial"]) if busy and run.get("partial") else "")


def advisors_now():
    """For the bar: per advisor, whether a run is going and on what, how many things wait to be discussed, and the steps the Lab refused in the latest reply."""
    import discuss
    out = {}
    for cid in talkers():
        runs = [(tid, r) for tid, r in ADV_RUNS.items() if r.get("who") == cid and r.get("busy")]
        th = {t["id"]: t for t in adv_state(cid)["threads"]}
        own = [(tid, r) for tid, r in runs if (th.get(tid) or {}).get("kind") != "consult"]
        first = (own or runs or [(None, {})])[0]
        last = max((t for t in th.values() if t["chat"] and t["kind"] != "consult"), key=lambda t: t.get("updated") or 0, default=None)
        refused = first[1].get("refused") or 0 if runs else ((last["chat"][-1].get("refused") or 0) if last and last["chat"][-1].get("role") == "advisor" else 0)
        what = ("answering " + who_words((th.get(first[0]) or {}).get("by")) if first[0] and (th.get(first[0]) or {}).get("kind") == "consult" else first[1].get("activity") or "thinking") if runs else ""
        out[cid] = dict(busy=bool(runs), n=len(runs), activity=what, since=min((r.get("since") or 0 for _, r in runs), default=0), discuss=len(discuss.open_items(cid)), refused=refused, thread=first[0])
    return out


def adv_post(cid, act, q):
    """What the browser and tools/ask.py may ask of an advisor. Each returns a dict; {"error": ...} when refused."""
    import discuss
    c = talkers().get(cid)
    if not c:
        return dict(error="There is no such advisor.")
    tid = str(q.get("thread") or "")
    if act == "new":   # a new thread: from the box in the drawer, from a selected passage, or from an item of the list to discuss
        page = os.path.normpath(str(q.get("page") or "").lstrip("/"))
        page = page if page.endswith(".md") and not page.startswith("..") and os.path.exists(os.path.join(PAGES, page)) else None
        quote, title = str(q.get("quote") or "").strip()[:6000], str(q.get("title") or "").strip()
        if q.get("discuss"):
            item = next((i for i in discuss.open_items(cid) if i.get("id") == q["discuss"]), None)
            if item is None:
                return dict(error="That item is no longer on the list.")
            first = f"**{item['title']}**\n\n{item['about']}" + (f"\n\nIt concerns the page [{item['page']}](/{item['page']})." if item.get("page") else "")
            t = adv_new(cid, item["title"], preface=first, page=item.get("page") if item.get("page") and os.path.exists(os.path.join(PAGES, str(item["page"]))) else None, discuss=item["id"])
            adv_change(cid, lambda d: adv_thread(d, t["id"])["chat"].append(dict(role="advisor", text=first, t=time.time(), opened=True)))
            discuss.change(lambda items: [i.update(thread=t["id"]) for i in items if i.get("id") == item["id"]])
        else:
            t = adv_new(cid, title or (" ".join(quote.split())[:60] if quote else ""), quote=quote, page=page)
        text = str(q.get("text") or "").strip()
        if text:
            err = adv_start(cid, t["id"], text)
            if err:
                return dict(error=err, thread=t["id"])
        return dict(ok=True, thread=t["id"])
    if act == "paper":   # the box at the end of a note of the Library: the one thread of that paper, made at its first message
        page = os.path.normpath(str(q.get("page") or "").lstrip("/")).replace(os.sep, "/")
        if cid != LIBRARIAN or not re.fullmatch(r"library/[^/]+\.md", page) or page == "library/index.md" or not os.path.exists(os.path.join(PAGES, page)):
            return dict(error="There is no such note in the Library.")
        text = str(q.get("text") or "").strip()
        if not text:
            return dict(error="The message is empty.")
        t = lib_threads().get(page) or adv_new(cid, "Paper: " + lib_note(page)["title"], page=page, paper=page)
        err = adv_start(cid, t["id"], text[:20000], depth=q.get("depth"))
        return dict(error=err, thread=t["id"]) if err else dict(ok=True, thread=t["id"])
    if act == "ask":   # tools/ask.py: a consultation, in a thread of its own
        text, depth, by = str(q.get("question") or "").strip(), q.get("depth"), re.sub(r"[^a-z]", "", str(q.get("by") or "terminal").lower())[:20] or "terminal"
        if not text:
            return dict(error="The question is empty.")
        page = os.path.normpath(str(q.get("page") or "").lstrip("/"))
        page = (page[len(LABREL) + 7:] if page.startswith(LABREL + "/pages/") else page[6:] if page.startswith("pages/") else page)
        t = adv_new(cid, text[:80], kind="consult", by=by, depth=depth if depth in ADV_DEPTH else None, page=page if page.endswith(".md") and not page.startswith("..") and os.path.exists(os.path.join(PAGES, page)) else None)
        err = adv_start(cid, t["id"], text[:20000], by=by)
        if err:
            adv_change(cid, lambda d: d["threads"].remove(adv_thread(d, t["id"])))
            return dict(error=err)
        return dict(ok=True, thread=t["id"])
    if act == "discuss":   # the owner marks an item of the list as done
        done = discuss.change(lambda items: [i.update(status="done", closed=time.time()) for i in items if i.get("id") == q.get("id") and i.get("advisor") == cid])
        return dict(ok=True) if done else dict(error="That item is no longer on the list.")
    if adv_thread(adv_state(cid), tid) is None:
        return dict(error="There is no such thread.")
    if act == "send":
        text = str(q.get("text") or "").strip()
        if not text:
            return dict(error="The message is empty.")
        err = adv_start(cid, tid, text[:20000])
        return dict(error=err) if err else dict(ok=True, thread=tid)
    if act == "stop":
        run = ADV_RUNS.get(tid) or {}
        if run.get("busy"):
            run["stopped"] = True
            if run.get("proc"):
                run["proc"].terminate()
        return dict(ok=True)
    if act == "rename":
        title = " ".join(str(q.get("title") or "").split())[:100]
        if not title:
            return dict(error="The title is empty.")
        adv_change(cid, lambda d: adv_thread(d, tid).update(title=title))
        return dict(ok=True)
    if act == "archive":
        adv_change(cid, lambda d: adv_thread(d, tid).update(archived=bool(q.get("archived", True))))
        return dict(ok=True)
    if act == "adopt":   # the owner's click: the Lab writes the proposed line into the notation page. Nothing of the line comes from the request.
        if ADV_PROFILE.get(cid) != "arithmancer":
            return dict(error="Only a line proposed by the Arithmancer can be adopted.")
        t = adv_thread(adv_state(cid), tid)
        try:
            m = t["chat"][int(q.get("msg"))]
            p = proposals(m["text"])[int(q.get("k"))] if m.get("role") == "advisor" else None
        except (IndexError, TypeError, ValueError):
            p = None
        if not p or not p["ok"]:
            return dict(error="There is no such proposal in this thread.")
        where = f"Proposed by the Arithmancer in the thread “{t['title'].replace('|', '/')}”, adopted {eu_date(time.localtime())}" + (f"; {p['status'].replace('|', '/')}" if p["status"] else "")
        before = read_text(NOTATION)
        notation_adopt(p, where)
        notation_web.after_adopt(before, read_text(NOTATION), p["latex"], t)   # the log of the notation page: a change of one line, agreed at once
        return dict(ok=True, latex=p["latex"])
    if act in ("place", "undo", "dismiss"):   # the owner's buttons on a rewording the Writer proposed
        if cid != WRITER:
            return dict(error="Only a rewording proposed by the Writer can be placed.")
        try:
            i, k = int(q.get("msg")), int(q.get("k"))
        except (TypeError, ValueError):
            return dict(error="There is no such proposal in this thread.")
        return rw_act(tid, i, k, act)
    return dict(error="No such action.")


# ------------------------------------------------------------------ the Writer in a chat: talks about a page, proposes rewordings
# The Writer is talked with in the same threads as the advisors (state/advisors/writer.json, the drawer, /chat/writer),
# but each turn runs `claude -p` with the tools that only read, as the owl does: he cannot edit a file or run a
# command. A rewording is a fenced block `rewrite` in his reply (page, the exact old passage, the new one); the chat
# shows it as a card, and only the owner's click on "Place on the page" changes the file. The Lab, not the model,
# replaces the passage, after the guards of rw_refusal().
WRITER = "writer"
WRITER_BRIEF = os.path.join(PAGES, "guide", "briefs", "writer_chat.md")
WRITER_FRAME = """You are run by the Research Lab, a local web app, as the Writer, in a chat with the owner of the project. Today is {date}.
Your reply is read as Markdown in a narrow side panel. Formulas are written as \\( ... \\). You can read and search the
files of the project (Read, Grep, Glob) and nothing else: you cannot edit a file or run a command. The pages of the
Lab are under {lab}/pages/.

Your instruction for this chat follows, then how the Writer writes and the writing guide.

"""
REWRITE = re.compile(r"^(`{3,5})rewrite[ \t]*\n(.*?)^\1[ \t]*$", re.M | re.S)
RW_PROTECT = re.compile(r"^[ \t]*(?:#|--8<--|<figure|</figure|<figcaption|</figcaption|<img|!\[)", re.M)


def talkers():
    """The characters the owner talks with in threads: the advisors, and the Writer."""
    reg = castlib.registry()
    return {**castlib.advisors(), **({WRITER: reg[WRITER]} if WRITER in reg else {})}


def rw_rel(page):
    """A page named in a proposal, as a path under pages/ ("lab/pages/x.md", "pages/x.md", "/x.md" and "x.md" all mean x.md), or None."""
    p = str(page or "").strip().strip("`\"'").replace("\\", "/")
    if os.path.isabs(p) and os.path.exists(p):   # a full path: only one inside the pages counts
        return os.path.relpath(os.path.realpath(p), os.path.realpath(PAGES)).replace(os.sep, "/") if inside(p, PAGES) else None
    for pre in (LABREL + "/pages/", "pages/", "/"):
        if p.startswith(pre):
            p = p[len(pre):]
    p = os.path.normpath(p).replace(os.sep, "/") if p else ""
    return p if p and not p.startswith("..") and not p.startswith("/") else None


def rewrites(text):
    """The rewordings a reply of the Writer proposes: [{page, old, new, ok}], in order."""
    out = []
    for m in REWRITE.finditer(text or ""):
        g = re.match(r"\s*page:[ \t]*(\S[^\n]*)\n-{3}[ \t]*old[ \t]*\n(.*?)\n-{3}[ \t]*new[ \t]*\n(.*)\Z", m.group(2), re.S)
        if not g:
            out.append(dict(page="", old="", new="", ok=False))
            continue
        old, new = g.group(2).strip("\n"), g.group(3).strip("\n")
        rel = rw_rel(g.group(1))
        out.append(dict(page=rel or g.group(1).strip(), old=old, new=new, ok=bool(old.strip() and new.strip()), inside=bool(rel)))
    return out


def rw_numbers(s):
    """The number tokens of a text: 0.014, 7.12.2026, 1.12, 32, 11 (a date counts as a number; a sentence's final period does not)."""
    return re.findall(r"\d+(?:[.,:]\d+)*", s or "")


def rw_protected(s):
    """What a rewording must keep as it is: figure blocks, and lines that are headings, snippet includes or pictures."""
    blocks = re.findall(r"<figure\b.*?</figure>", s or "", re.S | re.I)
    rest = re.sub(r"<figure\b.*?</figure>", "\n", s or "", flags=re.S | re.I)
    return blocks + [ln.strip() for ln in rest.splitlines() if RW_PROTECT.match(ln)]


def rw_sections(text, heads=("Bars", "Setup")):
    """(start, end) in text of each section `## <head>` named, its heading included, up to the next heading of level two."""
    out = []
    for h in heads:
        m = re.search(rf"^## +{h}\b[^\n]*\n", text, re.M)
        if m:
            n = re.search(r"^## ", text[m.end():], re.M)
            out.append((m.start(), m.end() + n.start() if n else len(text)))
    return out


def rw_refusal(rel, old, new):
    """Why this rewording may not be placed, as words for the card, or None. Returns (reason, text of the file, the old
    passage as it stands in the file, its start)."""
    rel = rw_rel(rel)
    if not rel or not rel.endswith(".md"):
        return "only Markdown pages under lab/pages/ can be changed here", None, None, None
    full = os.path.realpath(os.path.join(PAGES, rel))
    if not inside(full, os.path.realpath(PAGES)) or inside(full, os.path.realpath(STATE)):
        return "only pages under lab/pages/ can be changed here", None, None, None
    if rel.split("/")[0] == "guide":
        return "the guide is not changed from a chat", None, None, None
    if not os.path.isfile(full):
        return "there is no such page", None, None, None
    if not str(new or "").strip():
        return "the new passage is empty", None, None, None
    text = read_text(full)
    found = passage_now({}, dict(where=old), text)
    if found is None:
        n = checklib.occurrences(text, (old or "").strip())
        return (f"the passage occurs {n} times on the page as it is now, not once" if n > 1 else "the passage was not found on the page as it is now"), text, None, None
    at = text.find(found)
    if re.fullmatch(r"experiments/[^/]+/index\.md", rel) and any(at < e and at + len(found) > s for s, e in rw_sections(text)):
        return "the passage is in the Bars or the Setup of the experiment, which are never reworded", text, found, at
    have = set(rw_numbers(found))
    fresh = [x for x in dict.fromkeys(rw_numbers(new)) if x not in have]
    if fresh:
        return "the new passage has a number the old one does not: " + ", ".join(fresh[:5]), text, found, at
    if rw_protected(found) != rw_protected(new):
        return "a heading, a figure block or a snippet include in the passage was changed", text, found, at
    return None, text, found, at


def rw_record(rel, tid, what):
    """The placing (or its undo) in the list of work and the Writer's log, as the owner's act."""
    page = experiment.name_of(rel) or rel
    cmd = [sys.executable, WORK_TOOL, "done", f"Rewording placed: {rel}" if what == "place" else f"Rewording undone: {rel}", "--who", WRITER, "--sent-by", "you", "--page", page,
           "--link", f"/chat/{WRITER}/{tid}", "--note", ("The owner placed a rewording by the Writer on " if what == "place" else "The owner undid a rewording by the Writer on ") + rel + ".",
           "--asked", "The owner's click in the chat with the Writer", "--result", "placed" if what == "place" else "undone"]
    try:
        subprocess.run(cmd, capture_output=True, env=child_env(), timeout=30)
    except Exception:  # noqa: BLE001  the record must not undo the change
        pass


def rw_act(tid, i, k, act):
    """The owner's buttons on a proposal: place it, undo the placing, or set it aside. Nothing of the passage comes from the request."""
    t = adv_thread(adv_state(WRITER), tid)
    try:
        m = t["chat"][i]
        p = rewrites(m["text"])[k] if m.get("role") != "you" else None
    except (IndexError, TypeError, KeyError):
        p = None
    if not p:
        return dict(error="There is no such proposal in this thread.")
    st = ((m.get("rewrites") or {}).get(str(k)) or {})
    put = lambda v: adv_change(WRITER, lambda d: adv_thread(d, tid)["chat"][i].setdefault("rewrites", {}).update({str(k): v}))  # noqa: E731
    if act == "dismiss":
        if st.get("status") == "placed":
            return dict(error="It is on the page; undo it first.")
        put(dict(status="dismissed", t=time.time()))
        return dict(ok=True)
    with RW_LOCK:
        if act == "place":
            if st.get("status") == "placed":
                return dict(error="It is already on the page.")
            why, text, found, at = rw_refusal(p["page"], p["old"], p["new"])
            if why:
                put(dict(status="refused", why=why, t=time.time()))
                return dict(error="Nothing was placed: " + why + ".", why=why)
            pre, post = text[max(0, at - 50):at], text[at + len(found):at + len(found) + 50]
            full = os.path.join(PAGES, rw_rel(p["page"]))
            castlib.write_atomic(full, text[:at] + p["new"] + text[at + len(found):])
            rel = rw_rel(p["page"])
            warn = [w for w in short_warnings(rel) if " words, more than " in w] if rel.endswith("/" + SHORT_FILE) else []
            put(dict(status="placed", t=time.time(), page=rel, before=found, after=p["new"], before_ctx=pre + found + post, after_ctx=pre + p["new"] + post, warn=warn))
            rw_record(rel, tid, "place")
            return dict(ok=True, warn=warn)
        if act == "undo":
            if st.get("status") != "placed":
                return dict(error="It is not on the page.")
            full = os.path.join(PAGES, st["page"])
            text = read_text(full)
            if checklib.occurrences(text, st["after_ctx"]) == 1:
                text = text.replace(st["after_ctx"], st["before_ctx"], 1)
            elif checklib.occurrences(text, st["after"]) == 1:
                text = text.replace(st["after"], st["before"], 1)
            else:
                return dict(error="The new passage is no longer on the page as it was placed, so nothing was undone.")
            castlib.write_atomic(full, text)
            put(dict(st, status="undone", undone=time.time()))
            rw_record(st["page"], tid, "undo")
            return dict(ok=True)
    return dict(error="No such action.")


RW_LOCK = threading.Lock()


def rw_diff(old, new):
    """The old and the new passage as HTML, the words that differ marked."""
    import difflib
    a, b = re.split(r"(\s+)", old), re.split(r"(\s+)", new)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    if sm.ratio() < 0.5:   # mostly rewritten: marks on nearly every word would only make both harder to read
        return E(old), E(new)
    o, n = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        x, y = E("".join(a[i1:i2])), E("".join(b[j1:j2]))
        o.append(x if tag == "equal" else f"<del>{x}</del>" if x.strip() else x)
        n.append(y if tag == "equal" else f"<ins>{y}</ins>" if y.strip() else y)
    return "".join(o), "".join(n)


def rewrite_html(p, i, k, st):
    """A proposed rewording as a card: the page, the old and the new passage, and the owner's buttons or what became of it."""
    if not p["ok"]:
        return '<div class="prop rw bad"><p class="why">A proposed rewording that cannot be read: it needs a line <code>page:</code>, then <code>--- old</code> and <code>--- new</code>.</p></div>'
    old, new = rw_diff(p["old"], p["new"])
    s = st.get("status")
    if s == "placed":
        foot = (f'<span class="pill good">placed at {E(time.strftime("%H:%M", time.localtime(st["t"])))}</span>'
                f'<button type="button" class="rw-b quiet" data-rw="undo" data-msg="{i}" data-k="{k}">Undo</button><span class="form-msg small"></span>'
                + "".join(f'<p class="why rw-warn">Note: the page now has {E(w.split(") ", 1)[-1])}.</p>' for w in st.get("warn") or []))
    elif s == "dismissed":
        foot = '<span class="muted small">Set aside.</span>'
    else:
        now = rw_refusal(p["page"], p["old"], p["new"])[0]
        was = f'<span class="pill">undone at {E(time.strftime("%H:%M", time.localtime(st["undone"])))}</span>' if s == "undone" else ""
        foot = was + (f'<p class="why rw-no">{E(now[0].upper() + now[1:])}.</p>' if now else "") + \
            (f'<button type="button" class="rw-b" data-rw="place" data-msg="{i}" data-k="{k}">Place on the page</button>' if not now else "") + \
            f'<button type="button" class="rw-b quiet" data-rw="dismiss" data-msg="{i}" data-k="{k}">Not this</button><span class="form-msg small"></span>'
    where = f'<a href="/{E(p["page"])}">{E(p["page"])}</a>' if p.get("inside") else f"<code>{E(p['page'])}</code>"
    return (f'<div class="prop rw"><div class="prop-h"><span class="why">Rewording for</span> {where}</div>'
            f'<div class="rw-o"><span class="rw-l">Now</span><div class="rw-t">{old}</div></div><div class="rw-n"><span class="rw-l">Proposed</span><div class="rw-t">{new}</div></div>'
            f'<div class="prop-f">{foot}</div></div>')


def writer_html(text, i, sts):
    """A reply of the Writer as HTML; each proposed rewording becomes a card."""
    props = rewrites(text)
    if not props:
        return md_chat(text)
    n = iter(range(len(props)))
    body = md_chat(REWRITE.sub(lambda m: f"\n\nzzrw{next(n)}zz\n\n", text))
    return re.sub(r"(?:<p>)?zzrw(\d+)zz(?:</p>)?", lambda m: rewrite_html(props[int(m.group(1))], i, int(m.group(1)), (sts or {}).get(m.group(1)) or {}), body)


def writer_page_of(cur):
    """The page a "Talk with the Writer" control on this address is about (a path under pages/), or None: an
    experiment's short page (or its full record when it has none), a finding, an investigation."""
    c = (cur or "").strip("/")
    m = re.fullmatch(r"experiments/([^/]+)(?:/index\.md)?", c)
    if m:
        s = f"experiments/{m.group(1)}/{SHORT_FILE}"
        return s if os.path.isfile(os.path.join(PAGES, s)) else (f"experiments/{m.group(1)}/index.md" if os.path.isfile(os.path.join(PAGES, "experiments", m.group(1), "index.md")) else None)
    m = re.fullmatch(r"finding/([a-z0-9-]+)", c) or re.fullmatch(r"findings/([a-z0-9-]+)\.md", c)
    if m and m.group(1) not in ("index", "order") and os.path.isfile(os.path.join(PAGES, "findings", m.group(1) + ".md")):
        return f"findings/{m.group(1)}.md"
    m = re.fullmatch(r"line/([a-z0-9-]+)", c)
    if m:
        return inv_rel(m.group(1))
    return None


def writer_about(page):
    """What the Writer is told, in the first message of a thread, about the page it is tied to."""
    out = f"This thread is about the page {LABREL}/pages/{page}. Read it first."
    m = re.fullmatch(r"experiments/([^/]+)/[^/]+\.md", page)
    if m:
        d = f"{LABREL}/pages/experiments/{m.group(1)}"
        out += (f" It is an experiment page. {d}/{SHORT_FILE} is what the owner reads (the short page); {d}/index.md (the full record, with the exact Bars and Setup), "
                f"the scoring output and the data in {d}/ are its sources. Read them when a question needs them. The Bars and Setup of index.md are never reworded.")
    elif page.startswith("findings/"):
        out += " It is a finding page: what we currently believe, with the experiments it rests on linked from it; read those when a question needs them."
    elif page.startswith("investigations/"):
        out += " It is an investigation page: a main question and the experiments that narrow it down, linked from it."
    return out


# ------------------------------------------------------------------ the cast: one page per character
PER_PAGE = 30
AGENT_MODELS = ("inherit", "opus", "sonnet", "haiku")
CODEX_MODELS = dict(t=0, items=[])
E = html.escape


def cast_client():
    """The cast as the browser needs it (assets/app.js): name, short label, the name of the portrait, color, by id."""
    return {cid: dict(name=c["name"], job=c.get("label", ""), img=c["portrait"], col=c.get("color", "#8d8c84"), plain=bool(c.get("plain")),
                      gpt=c.get("family") == "chatgpt", does=c.get("job", ""), kind=c.get("kind", ""), tier=castlib.tier(c)) for cid, c in castlib.registry().items()}


def cast_files(c):
    """The instruction files of a character that can be edited in the browser: (label, path from the top of the repository, body only)."""
    out = [("Standing instruction", c["instruction"], c.get("agent") == c["instruction"])] if c.get("instruction") else []
    return out + [(a["label"], a["path"], False) for a in c.get("also", [])]


def cast_path(c, rel):
    """The absolute path of a file the app may write for this character. Only a file that the character's entry in
    cast.json names, and only Markdown under the two folders where such files live: the pages of the Lab folder and
    the agent definitions of the project."""
    named = {c.get("instruction"), c.get("lessons"), c.get("agent")} | {a["path"] for a in c.get("also", [])}
    full = os.path.realpath(os.path.join(ROOT, str(rel)))
    inside = any(full.startswith(os.path.realpath(os.path.join(ROOT, d)) + os.sep) for d in (LABREL + "/pages", ".claude/agents"))
    if not rel or rel not in named or os.path.isabs(rel) or ".." in rel.split("/") or not rel.endswith(".md") or not inside:
        raise ValueError("not a file of this character")
    return full


def split_front(text):
    """(frontmatter with its two rules, body) of an agent definition; ("", text) if there is none."""
    m = re.match(r"---\n.*?\n---\n", text, re.S)
    return (m.group(0), text[m.end():].lstrip("\n")) if m else ("", text)


def read_text(path):
    try:
        return open(path, encoding="utf-8").read()
    except OSError:
        return ""


def agent_model(c):
    m = re.search(r"^model:\s*(\S+)\s*$", split_front(read_text(os.path.join(ROOT, c["agent"])))[0], re.M) if c.get("agent") else None
    return m.group(1) if m else "inherit"


def codex_models():
    """The models Codex offers (the visible ones), asked at most every ten minutes."""
    if time.time() - CODEX_MODELS["t"] > 600:
        try:
            r = subprocess.run(["codex", "debug", "models"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL)
            CODEX_MODELS.update(t=time.time(), items=[m["slug"] for m in json.loads(r.stdout)["models"] if m.get("visibility") == "list"])
        except Exception:  # noqa: BLE001
            CODEX_MODELS.update(t=time.time() - 540)
    return CODEX_MODELS["items"]


def cast_now():
    """What each character is doing at this moment: {id: [{what, since}]}; an empty list means idle."""
    out = {cid: [] for cid in castlib.registry()}
    for w in work_file():
        if w.get("ended") is None and w.get("who") in out and not (w["who"] == "main" and w.get("name") == "Archmage"):
            out[w["who"]].append(dict(what=("waiting: " if w.get("status") == "waiting" else "") + w.get("name", "") + (": " + w["note"] if w.get("note") else ""), since=w.get("started") or 0))
    for i in rules.load():
        if i.get("status") == "waiting" and i.get("who") in out and i.get("kind") == "job":
            out[i["who"]].append(dict(what=f"waiting to start: {i.get('name')} (a job sent with send.py)", since=i.get("queued") or 0))
        elif i.get("status") == "waiting" and i.get("who") in out:
            out[i["who"]].append(dict(what=f"waiting to start (rule: {i.get('because')})" + (f", not before {f_when(i['not_before'])}" if (i.get("not_before") or 0) > time.time() else ""), since=i.get("queued") or 0))
    if ARCH_RUN["busy"] and "main" in out:
        out["main"].insert(0, dict(what="answering in the chat" + (": " + ARCH_RUN["activity"] if ARCH_RUN["activity"] else ""), since=ARCH_RUN["since"]))
    if HERALD_RUN["busy"] and "herald" in out:
        out["herald"].append(dict(what=f"judging {HERALD_RUN['n']} message{'s' if HERALD_RUN['n'] != 1 else ''}", since=HERALD_RUN["since"]))
    if "owl" in out:
        out["owl"] += [dict(what="answering a question", since=t) for t in list(OWL_RUN)]
    for tid, r in list(ADV_RUNS.items()):
        if r.get("busy") and r.get("who") in out:
            out[r["who"]].insert(0, dict(what="answering in a thread" + (": " + r["activity"] if r.get("activity") else ""), since=r.get("since") or 0))
    return out


def f_dur(s):
    return "–" if s is None else f"{max(1, round(s))} s" if s < 90 else f"{s / 60:.0f} min" if s < 5400 else f"{s / 3600:.1f} h"


def f_tok(n):
    return "–" if n is None else str(n) if n < 1000 else f"{n / 1000:.1f}k" if n < 1e6 else f"{n / 1e6:.2f}M"


def f_usd(x):
    return "–" if x is None else f"${x:.2f}" if x >= 1 else f"${x:.3f}"


def f_when(t):
    lt = time.localtime(t or 0)
    return time.strftime("%H:%M", lt) if time.strftime("%Y-%m-%d", lt) == time.strftime("%Y-%m-%d") else eu_when(lt, year="auto")


def now_html(items):
    return "; ".join(f"{E(i['what'])}, for {f_dur(time.time() - i['since'])}" for i in items) if items else "idle"


def face(c, size=44):
    return pic(c["portrait"], size, f'class="cface{" gpt" if c.get("family") == "chatgpt" else ""}" style="--c:{E(c.get("color", ""))}" alt=""')


def runs_today(recs):
    today = time.strftime("%Y-%m-%d")
    return [r for r in recs if time.strftime("%Y-%m-%d", time.localtime(r.get("started") or 0)) == today]


def cost_html(recs):
    marked = [r for r in recs if session_total(r)]
    recs = [r for r in recs if not session_total(r)]

    def known(rs, k):
        v = [r[k] for r in rs if r.get(k) is not None]
        return sum(v) if v else None

    def row(label, rs):
        return (f'<tr><th>{label}</th><td class="num">{len(rs)}</td><td class="num">{f_dur(known(rs, "seconds"))}</td><td class="num">{f_tok(known(rs, "tokens_in"))}</td>'
                f'<td class="num">{f_tok(known(rs, "tokens_out"))}</td><td class="num">{f_usd(known(rs, "cost_usd"))}</td></tr>')
    ended = [r for r in recs if r.get("ended")]
    only_total = [r for r in ended if r.get("tokens_total") is not None and r.get("tokens_in") is None]
    counted = sum(1 for r in ended if r.get("tokens_in") is not None or r.get("tokens_total") is not None)
    notes = []
    if only_total:
        notes.append(f"For {len(only_total)} run{'s' if len(only_total) != 1 else ''} only the total is known: {f_tok(sum(r['tokens_total'] for r in only_total))} tokens, not counted in the two token columns.")
    if ended:
        notes.append(f"A token count is known for {counted} of {len(ended)} finished run{'s' if len(ended) != 1 else ''}. A dash means the number is not known.")
    if marked:
        notes.append(f"{len(marked)} earlier turn{'s' if len(marked) != 1 else ''} of the Archmage {'are' if len(marked) != 1 else 'is'} left out: {'their' if len(marked) != 1 else 'its'} numbers may be the total of the conversation up to that turn, "
                     "so they cannot be added up. They are marked in the list.")
    return ('<table class="cost"><tr><th></th><th>Runs</th><th>Time</th><th>Tokens in</th><th>Tokens out</th><th>Cost</th></tr>' + row("Today", runs_today(recs)) + row("All time", recs) + "</table>"
            + f'<p class="muted small">{" ".join(notes)} Tokens in include what was read from a cache.</p>')


def verdict_html(v, note, lesson):
    v = v if v in ("useful", "not useful") else "none"
    return (f'<div class="run-f" data-verdict="{v}"><button type="button" class="vb" data-v="useful">useful</button><button type="button" class="vb" data-v="not useful">not useful</button>'
            f'<input class="v-note" type="text" placeholder="why (optional)" value="{E(note or "")}" aria-label="Note on this verdict">'
            f'<button type="button" class="vl" data-lesson="{E(lesson)}">make a lesson of this</button></div>')


def session_total(r):
    """A turn of the Archmage recorded before 26 November 2026: its tokens and cost may be the total of the whole
    conversation up to that turn, since Claude Code reports the total for a resumed session."""
    return r.get("who") == "main" and r.get("usage_scope") is None and (r.get("tokens_in") is not None or r.get("cost_usd") is not None)


def tokens_of(r):
    if session_total(r):
        return (f"{f_tok(r.get('tokens_in'))} in, {f_tok(r.get('tokens_out'))} out" + (f", {f_usd(r['cost_usd'])}" if r.get("cost_usd") is not None else "")
                + " (may be the total of the conversation up to this turn)")
    if r.get("tokens_in") is not None or r.get("tokens_out") is not None:
        t = f"{f_tok(r.get('tokens_in'))} in, {f_tok(r.get('tokens_out'))} out"
    elif r.get("tokens_total") is not None:
        t = f"{f_tok(r['tokens_total'])} tokens"
    else:
        t = "tokens –"
    return t + (f", {f_usd(r['cost_usd'])}" if r.get("cost_usd") is not None else "")


def pill(status):
    cls = "mid" if re.search("running|working", status or "") else "good" if re.search("completed|done", status or "") else "warn" if re.search("pending|waiting", status or "") else "bad"
    return f'<span class="pill {cls}">{E(status or "")}</span>'


def run_html(c, r):
    asked = r.get("asked")
    if c["id"] == "owl":
        ask_h = '<p class="run-a muted">A question. Her chats are not saved, so only the time and the tokens are kept.</p>'
    else:
        ask_h = f'<div class="run-a md-l">{md_light(asked)}</div><button type="button" class="run-more" hidden>Show all</button>' if asked else ""
        if r.get("asked_by"):
            ask_h = f'<p class="why">Asked by {E(who_words(r["asked_by"]))}</p>' + ask_h
    res = (md_inline(r["result"]) + ("…" if len(r["result"]) >= 400 and not r["result"].rstrip().endswith((".", "!", "?", "…")) else "") if r.get("result") else "")   # results are kept to 400 characters + (f' <a href="{E(r["link"])}">Open the result</a>' if r.get("link") else "")
    nb = r.get("blocked") or 0
    tried = f'<p class="run-r small">{pill_raw("warn", ("tried to do the work himself: " if c["id"] == "main" else "steps off the list: ") + str(nb) + (" time" if nb == 1 else " times"))} The Lab refused each of these steps.</p>' if nb else ""
    lesson = f"About the run of {f_when(r.get('started'))}" + (f' ("{" ".join(str(asked).split())[:70]}")' if asked and c["id"] != "owl" else "") + ": "
    return (f'<li class="run" id="run-{E(r.get("run") or "")}" data-run="{E(r.get("run") or "")}"><div class="run-h"><span class="num muted">{f_when(r.get("started"))}</span><b>{E(r.get("name") or "")}</b>{pill(r.get("status"))}'
            f'<span class="muted small num run-n">{f_dur(r.get("seconds"))} · {tokens_of(r)}</span></div>{ask_h}{f"<p class=\'run-r small\'>{res}</p>" if res else ""}{tried}'
            + verdict_html(r.get("verdict"), r.get("verdict_note"), lesson) + "</li>")


IMPORTANCE = {"now": ("mid", "told you at once"), "later": ("good", "kept for later"), "skip": ("warn", "left out")}


def msg_html(d, calls, reg):
    """One message the Herald judged: what was reported beside what she wrote."""
    src = reg.get(d.get("source")) or reg["herald"]
    cls, word = IMPORTANCE.get(d.get("importance"), ("warn", str(d.get("importance"))))
    call = calls.get(d.get("run"))
    cost = f"{f_dur(call.get('seconds'))} · {tokens_of(call)}" + (f", with {len(call['keys']) - 1} more" if len(call.get("keys") or []) > 1 else "") if call else "time and tokens –"
    marks = pill_raw(cls, word) + (pill_raw("warn", "needs you") if d.get("needs_you") else "") + (pill_raw("warn", "held back: may not interrupt") if d.get("held") else "") \
        + (pill_raw("bad", "not judged: passed on as it was") if d.get("unjudged") else "")
    who = "the machines" if d.get("source") == "herald" else src["name"]
    lesson = f'About "{" ".join(str(d.get("headline", "")).split())[:70]}" ({word}, {f_when(d.get("t"))}): '
    return (f'<li class="run msg" data-key="{E(d.get("key", ""))}"><div class="run-h"><span class="num muted">{f_when(d.get("t"))}</span>{marks}<span class="muted small num run-n">{cost}</span></div>'
            f'<div class="msg-2"><div><h4>{face(src, 22)} Reported by {E(who)}</h4><div class="md-l">{md_light(d.get("raw") or "(no message; she read the report file)")}</div></div>'
            f'<div><h4>{face(reg["herald"], 22)} What she wrote</h4><p><b>{md_inline(d.get("headline", ""))}</b></p><div class="md-l">{md_light(d.get("text", ""))}</div></div></div>'
            + (f'<p class="run-r small"><a href="{E(d["link"])}">Open the full report</a></p>' if d.get("link") else "") + verdict_html(d.get("verdict"), d.get("verdict_note"), lesson) + "</li>")


def pill_raw(cls, text):
    return f'<span class="pill {cls}">{E(text)}</span>'


def model_words(c, recs):
    s, last = c.get("settings") or {}, next((r["model"] for r in reversed(recs) if r.get("model")), None)
    if c.get("family") == "chatgpt":
        return f"ChatGPT, through the Codex command line: {E(s.get('model') or 'the default model of Codex')}, thinking effort {E(str(s.get('effort') or 'default'))}."
    if c.get("kind") == "main":
        return f"Claude, through Claude Code: {E(s.get('model') or 'the default model')}" + (f" (the last run used {E(last)})" if last and not s.get("model") else "") + "."
    if claude_cli(c):
        return (f"Claude, through the claude command line: {E(s.get('model') or claude_default(c)[1])}" + (f" (the last run used {E(last)})" if last and not s.get("model") else "")
                + f", thinking effort {E(str(s.get('effort') or 'default'))}.")
    m = agent_model(c)
    if castlib.tier(c) == "advisor":
        return "Claude, through Claude Code: " + ("the default model" + (f" (the last run used {E(last)})" if last else "") if m == "inherit" else E(m)) + "."
    return "Claude: " + ("the same model as the session that starts it." if m == "inherit" else f"{E(m)}.")


def claude_cli(c):
    """A Claude character with no agent file that the Lab calls with `claude -p` itself (the Writer, the Herald, the owl): its model and effort are in cast.json."""
    return c.get("family") == "claude" and not c.get("agent") and c.get("kind") != "main"


def claude_default(c):
    """The model of such a character when its settings name none: (what is passed on, in words)."""
    return (project.CLAUDE_MODEL, project.CLAUDE_MODEL) if c.get("kind") == "herald" else ("opus", "opus, the newest Opus")


def settings_html(c):
    s, o = c.get("settings") or {}, []
    sel = lambda name, cur, opts: f'<select name="{name}">' + "".join(f'<option value="{E(v)}"{" selected" if v == cur else ""}>{E(t)}</option>' for v, t in opts) + "</select>"  # noqa: E731
    if c.get("family") == "chatgpt":
        ms = codex_models(); cur = str(s.get("model") or "")
        o.append("<label>Model" + sel("model", cur, [("", "default of Codex")] + [(m, m) for m in ms] + ([(cur, cur + " (not in the list of Codex)")] if cur and cur not in ms else [])) + "</label>")
        o.append("<label>Thinking effort" + sel("effort", s.get("effort") or "medium", [(e, e) for e in castlib.EFFORTS]) + "</label>")
        note = "Used from the next call. The models are those that Codex lists on this machine."
    elif claude_cli(c):
        o.append(f'<label>Model<input name="model" type="text" value="{E(str(s.get("model") or ""))}" placeholder="{claude_default(c)[0]}" list="claude-models" autocomplete="off"><datalist id="claude-models"><option value="opus"><option value="sonnet"><option value="claude-opus-5-6"><option value="claude-opus-5-5"></datalist></label>')
        o.append("<label>Thinking effort" + sel("effort", s.get("effort") or "medium", [(e, e) for e in castlib.EFFORTS]) + "</label>")
        note = "Used from the next call. Leave the model empty for " + ("the alias opus, the newest Opus." if claude_default(c)[0] == "opus" else claude_default(c)[1] + ".")
    elif c.get("kind") == "main":
        o.append(f'<label>Model<input name="model" type="text" value="{E(str(s.get("model") or ""))}" placeholder="default" list="claude-models" autocomplete="off"><datalist id="claude-models"><option value="opus"><option value="sonnet"><option value="haiku"></datalist></label>')
        o.append("<label>Permission mode" + sel("permission_mode", s.get("permission_mode") or "auto", [("auto", "auto: an automatic check approves his steps"), ("acceptEdits", "acceptEdits: file edits pass, other steps that need approval are refused"), ("plan", "plan: he reads and plans, and changes nothing")]) + "</label>")
        o.append(f'<label class="check"><input type="checkbox" name="may_work"{" checked" if s.get("may_work") else ""}> May do the work himself</label>')
        note = ("Used from his next message in the chat. Leave the model empty for the default of Claude Code. When \u201cMay do the work himself\u201d is off, he can read files, start Hands and reviewers, "
                "call the Writer and look at the state of git, and the Lab refuses any step of his own that changes a file or runs another command.")
    else:
        o.append("<label>Model" + sel("agent_model", agent_model(c), [("inherit", "inherit: the same as the session that starts it")] + [(m, m) for m in AGENT_MODELS[1:]]) + "</label>")
        note = f"This is the <code>model:</code> line of <code>{E(c['agent'])}</code>. It applies to sessions started afterwards; a session that is already running keeps what it read."
        if castlib.tier(c) == "advisor":
            note += " The advisor's chat and consultations use the same model; “inherit” there means the default model of Claude Code."
    if c.get("kind") not in ("main", "owl"):
        o.append(f'<label class="check"><input type="checkbox" name="may_interrupt"{" checked" if s.get("may_interrupt", True) else ""}> may interrupt me</label>')
        note += " When “may interrupt me” is off, the Herald keeps this character's messages for later and never shows them at once."
    return f'<form id="settings-form" class="cform">{"".join(o)}<div class="cform-f"><button type="submit">Save settings</button><span class="form-msg muted small"></span></div></form><p class="muted small">{note}</p>'


def cast_page(cid, page=0):
    reg = castlib.registry(); c = reg[cid]
    recs = castlib.log_read(cid)
    gpt = c.get("family") == "chatgpt"
    who = (f'<section id="who" class="who" style="--c:{E(c.get("color", ""))}">' + pic(c["portrait"], 168, f'class="portrait{" gpt" if gpt else ""}" alt="Portrait of {E(c["name"])}"')
           +
           f'<div><p class="muted small"><a href="/cast">The cast</a></p><h1>{E(c["name"])}</h1><p class="lead">{E(c.get("job", ""))}</p><p class="muted">{model_words(c, recs)}</p></div></section>')
    now = f'<section><h2 id="now">Now</h2><p class="now" data-now="{cid}">{now_html(cast_now()[cid])}</p></section>'
    cost = f'<section><h2 id="cost">Cost</h2>{cost_html(recs)}</section>'
    if c.get("kind") == "herald":
        digests = sorted(herald_load().values(), key=lambda d: -d.get("t", 0)); calls = {r["run"]: r for r in recs}
        rows, total = [msg_html(d, calls, reg) for d in digests[page * PER_PAGE:(page + 1) * PER_PAGE]], len(digests)
        intro = '<p class="muted small">Every message she judged, newest first: what was reported, what she wrote, and what she did with it, including those she left out.</p>'
        empty = "She has judged nothing yet."
    else:
        rs = recs[::-1]
        rows, total = [run_html(c, r) for r in rs[page * PER_PAGE:(page + 1) * PER_PAGE]], len(rs)
        intro, empty = "", "No run has been recorded yet."
    pager = "".join([f'<a href="/cast/{cid}?p={page - 1}#history">newer</a>' if page > 0 else "", f'<a href="/cast/{cid}?p={page + 1}#history">older</a>' if (page + 1) * PER_PAGE < total else ""])
    hist = (f'<section><h2 id="history">History</h2>{intro}' + (f'<ul class="runs">{"".join(rows)}</ul>' if rows else f'<p class="muted">{empty}</p>')
            + (f'<p class="pager">{pager}<span class="muted small">{page * PER_PAGE + 1} to {min((page + 1) * PER_PAGE, total)} of {total}</span></p>' if pager else "") + "</section>")
    ls = castlib.lessons(cid)
    lessons = ('<section><h2 id="lessons">Lessons</h2><p class="muted small">Read before every run. One lesson per line, with its date.</p>'
               + (f'<ul class="lessons">{"".join(f"<li><span>{E(x)}</span><button type=button data-del-lesson=\"{E(x)}\" title=\"Delete this lesson\">Delete</button></li>" for x in ls)}</ul>' if ls else '<p class="muted">No lessons yet.</p>')
               + '<form id="lesson-form" class="cform"><textarea id="lesson-in" rows="2" placeholder="A lesson for the next run, in one or two sentences"></textarea><div class="cform-f"><button type="submit">Add lesson</button><span class="form-msg muted small"></span></div></form>'
               + f'<p class="muted small">File: <code>{E(c["lessons"])}</code></p></section>')
    instr = ['<section><h2 id="instruction">Instruction</h2>']
    for k, (label, rel, body_only) in enumerate(cast_files(c)):
        text = read_text(os.path.join(ROOT, rel)); text = split_front(text)[1] if body_only else text
        link = f' <a href="/{E(rel[len(LABREL) + 7:])}">Read it as a page</a>.' if rel.startswith(LABREL + "/pages/") else ""
        extra = " Only the text under the header of the file is shown and changed." if body_only else ""
        extra += " This is the brief the reviewer is told to read first, together with the rules for every reviewer." if c.get("kind") == "reviewer" else ""
        instr.append((f"<h3>{E(label)}</h3>" if len(cast_files(c)) > 1 else "") + f'<form class="cform instr-form" data-which="{k}"><textarea rows="{min(26, max(8, text.count(chr(10)) + 2))}" spellcheck="false">{E(text)}</textarea>'
                     f'<div class="cform-f"><button type="submit">Save</button><span class="form-msg muted small"></span></div></form><p class="muted small">File: <code>{E(rel)}</code>. A change is used from the next run.{extra}{link}</p>')
    instr.append("</section>")
    settings = f'<section><h2 id="settings">Settings</h2>{settings_html(c)}</section>'
    summon, toc = "", [("now", "Now"), ("cost", "Cost"), ("history", "History"), ("lessons", "Lessons"), ("instruction", "Instruction"), ("settings", "Settings")]
    if c.get("kind") in ("reviewer", "worker"):
        ph = "What to do" if c["kind"] == "worker" else "What to look at"
        summon = (f'<section><h2 id="summon">Summon</h2><form id="summon-form" class="cform"><textarea rows="3" placeholder="{ph}"></textarea><div class="cform-f"><button type="submit">Ask the Archmage to send {E(c["name"][0].lower() + c["name"][1:])}</button>'
                  '<span class="form-msg muted small"></span></div></form><p class="muted small">This writes a message to the Archmage in his chat and opens it. He starts the character and tells you what comes back.</p></section>')
        toc.append(("summon", "Summon"))
    talk = ""
    if castlib.tier(c) == "advisor":
        talk = adv_sections(cid)
        toc[1:1] = [("threads", "Threads"), ("discuss", "To discuss"), ("consultations", "Consultations")]
    elif cid == WRITER:
        talk = adv_sections(cid, threads_only=True)
        toc[1:1] = [("threads", "Threads")]
    elif c.get("kind") == "searcher":
        summon = ""
    chk = checks_html(cid)
    if chk:
        toc.insert(1, ("checks", "Checks"))
    body = f'<div class="cast-page" data-cast="{cid}">{who}{now}{talk}{chk}{cost}{hist}{lessons}{"".join(instr)}{settings}{summon}</div>'
    return shell(c["name"], "/cast", body, toc)


def adv_sections(cid, threads_only=False):
    """On an advisor's page: the owner's threads, the list of things to discuss, and the questions others asked. On
    the Writer's page: the threads only, each about a page."""
    v, c = adv_view(cid), castlib.registry()[cid]
    short = c["name"][0].lower() + c["name"][1:]
    row = lambda t, extra="": (f'<li><a href="#" data-adv="{cid}" data-thread="{E(t["id"])}">{E(t["title"])}</a>{" " + pill("working") if t["busy"] else ""}'  # noqa: E731
                               f'<span class="muted small">{extra}{f_when(t["updated"])} · {t["n"]} message{"s" if t["n"] != 1 else ""}{" · archived" if t["archived"] else ""}</span></li>')
    threads = "".join(row(t) for t in v["threads"]) or ""
    items = "".join(f'<li><div><b>{E(i["title"])}</b><p class="small">{E(i["about"][:400])}{"…" if len(i["about"]) > 400 else ""}</p><span class="muted small">{i["when"]}{" · from " + E(i["by_words"]) if i["by_words"] else ""}'
                    f'{" · " + E(i["page"]) if i.get("page") else ""}</span></div><span class="disc-b"><button type="button" data-adv="{cid}" data-discuss="{E(i["id"])}">Discuss</button>'
                    f'<button type="button" class="quiet" data-adv="{cid}" data-discuss-done="{E(i["id"])}">Done</button></span></li>' for i in v["discuss"])
    cons = "".join(row(t, f"asked by {E(who_words(t['by']))}{' · depth ' + E(t['depth']) if t.get('depth') else ''} · ") for t in v["consults"])
    if threads_only:
        return (f'<section><h2 id="threads">Threads</h2><p class="muted small">Your conversations with {E(short)}, newest first, each about the page it was started from. '
                "Start one with “Talk with the Writer about this page” at the top of an experiment, finding or investigation page. He explains and proposes rewordings; "
                "only your click on “Place on the page” changes the page.</p>"
                + (f'<ul class="list threads">{threads}</ul>' if threads else '<p class="muted">No thread yet.</p>') + "</section>")
    return (f'<section><h2 id="threads">Threads</h2><p class="muted small">Your conversations with {E(short)}, one per topic, newest first. <a href="#" data-adv="{cid}">Open the chat</a> to start a new one.</p>'
            + (f'<ul class="list threads">{threads}</ul>' if threads else '<p class="muted">No thread yet.</p>') + "</section>"
            f'<section><h2 id="discuss">To discuss</h2><p class="muted small">What {E(short)} wants to talk through with you. It never interrupts; the count on the portrait in the bar says how many wait. '
            "“Discuss” opens a thread with the item as the first message.</p>"
            + (f'<ul class="list disc">{items}</ul>' if items else '<p class="muted">Nothing waits.</p>') + "</section>"
            f'<section><h2 id="consultations">Consultations</h2><p class="muted small">Questions others asked with <code>{E(LABREL)}/tools/ask.py</code>, each with who asked. Click one to read the answer.</p>'
            + (f'<ul class="list threads">{cons}</ul>' if cons else '<p class="muted">Nobody has asked yet.</p>') + "</section>")


DIAGRAM = """<figure class="cast-map"><svg viewBox="0 0 780 250" role="img" aria-label="Who calls whom: you talk with the Archmage, who sends Hands and starts reviewers; Hands ask the Writer for text; anyone may ask an advisor (the Librarian, the Arithmancer, the Duelist) at any time, and the Librarian sends Searchers; everything is reported to the Herald, who tells you; you ask the owl.">
<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z"/></marker>
<marker id="ahv" class="adv" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z"/></marker></defs>
<g class="edges">
<path d="M124 120 H206" marker-start="url(#ah)" marker-end="url(#ah)"/><text x="165" y="112">talk</text>
<path d="M70 96 V58" marker-end="url(#ah)"/><text x="78" y="81" class="l">ask</text>
<path class="adv" d="M122 104 L206 46" marker-end="url(#ahv)"/><path class="adv" d="M270 96 V58" marker-end="url(#ahv)"/><path class="adv" d="M426 40 H334" marker-end="url(#ahv)"/>
<path class="adv" d="M445 96 V84 H392 V40"/><text x="380" y="30" class="adv">anyone may ask</text>
<path d="M330 110 L426 58" marker-end="url(#ah)"/><text x="364" y="74">sends</text>
<path d="M330 126 H426" marker-end="url(#ah)"/><text x="378" y="143">starts</text>
<path d="M540 50 H636" marker-end="url(#ah)"/><text x="588" y="42">ask for text</text>
<path class="rep" d="M485 140 V186" marker-end="url(#ah)"/>
<path class="rep" d="M540 62 H580 V202 H544" marker-end="url(#ah)"/>
<path class="rep" d="M695 100 V216 H544" marker-end="url(#ah)"/><text x="622" y="232">everything is reported</text>
<path d="M430 210 H70 V144" marker-end="url(#ah)"/><text x="250" y="202">tells you now, later or not at all</text>
</g>
<g class="nodes">
<rect class="you" x="20" y="100" width="100" height="40" rx="8"/><text x="70" y="125">You</text>
<a href="/cast/owl"><rect class="OWL_CLS" x="20" y="14" width="100" height="40" rx="OWL_RX"/><text x="70" y="39">The owl</text></a>
<a href="/cast/main"><rect x="210" y="100" width="120" height="40" rx="8"/><text x="270" y="125">The Archmage</text></a>
<a href="#advisors"><rect class="adv" x="210" y="14" width="120" height="40" rx="8"/><text x="270" y="39">The advisors</text></a>
<a href="/cast/worker"><rect x="430" y="30" width="110" height="40" rx="8"/><text x="485" y="55">Hands</text></a>
<a href="#reviewers"><rect x="430" y="100" width="110" height="40" rx="8"/><text x="485" y="125">N_REVIEWERS</text></a>
<a href="/cast/writer"><rect class="WRITER_CLS" x="640" y="30" width="110" height="40" rx="WRITER_RX"/><text x="695" y="55">The Writer</text></a>
<a href="/machines"><rect class="you" x="640" y="100" width="110" height="40" rx="8"/><text x="695" y="125">Machines</text></a>
<a href="/cast/herald"><rect class="HERALD_CLS" x="430" y="190" width="110" height="40" rx="HERALD_RX"/><text x="485" y="215">The Herald</text></a>
</g></svg><figcaption>Who calls whom. A solid arrow is a call; a dashed arrow is a report; a brown arrow is a question to an advisor (the Librarian, the Arithmancer or the Duelist), which you, the Archmage, a Hand or a reviewer may ask at any time. WHO_RUNS_ON</figcaption></figure>"""


def diagram(reg):
    """The figure of who calls whom, with a round box for each of the owl, the Writer and the Herald that runs on ChatGPT."""
    out, gpt = DIAGRAM, [cid for cid in ("owl", "writer", "herald") if (reg.get(cid) or {}).get("family") == "chatgpt"]
    for cid in ("owl", "writer", "herald"):
        out = out.replace(cid.upper() + "_CLS", "gpt" if cid in gpt else "").replace(cid.upper() + "_RX", "20" if cid in gpt else "8")
    return out.replace("WHO_RUNS_ON", "Round boxes run on ChatGPT, square boxes on Claude." if gpt else "All of them run on Claude.")


def cast_index():
    reg, now = castlib.registry(), cast_now()

    def card(c):
        n = len(runs_today(castlib.log_read(c["id"])))
        return (f'<a class="cast-card" href="/cast/{c["id"]}" style="--c:{E(c.get("color", ""))}">{face(c, 72)}<span><b>{E(c["name"])}</b><span class="small">{E(c.get("job", ""))}</span>'
                f'<span class="small cc-now" data-busy="{1 if now[c["id"]] else 0}"><b>Now:</b> <span data-now="{c["id"]}">{now_html(now[c["id"]])}</span></span>'
                f'<span class="small muted">{"" if now[c["id"]] else "idle · "}{n} run{"s" if n != 1 else ""} today</span></span></a>')
    by_tier = {k: [c for c in reg.values() if castlib.tier(c) == k] for k, _ in castlib.TIERS}
    bar = list(castlib.advisors().values())   # the order of the bar: the Librarian, then the Arithmancer
    by_tier["advisor"] = bar + [c for c in by_tier["advisor"] if c not in bar]
    nrev = len(by_tier["reviewer"])
    words = dict(main="He plans, decides who does what, and checks what comes back. You talk with him.",
                 advisor="Anyone may ask them at any time: you in a chat with a thread per topic, the Archmage, a Hand or a reviewer with one command. Each keeps something that grows: the Librarian the "
                         '<a href="/library/index.md">Library</a>, the Arithmancer the <a href="/guide/notation.md">notation page</a>, the Duelist the list of <a href="/proposals">proposed runs</a>. '
                         "All three also check, as reviewers do. The Duelist is not in the bar: you reach her from her page and from a selected passage (“Test this with the Duelist”).",
                 worker="They do one piece of work and are gone. A Hand is sent by the Archmage; a Searcher, who only reads and searches the web, by the Librarian.",
                 reviewer='Each is started, reads something, rules, and is gone. Their reports are under <a href="/reviews/index.md">Reviews</a>.',
                 voice="They speak to you: the Writer writes the text you read, the Herald brings the news, the owl explains.")
    grids = "".join(f'<h2 id="{k}s">{E(name)}</h2><p class="muted">{words[k]}</p><div class="cast-grid">{"".join(card(c) for c in by_tier[k])}</div>' for k, name in castlib.TIERS if by_tier[k])
    body = ('<h1>The cast</h1><p class="lead">Who does what in this project. Each is an agent or a part of the Lab. A page per character shows what it does, what it did and what it cost, and lets you change its instruction, its lessons and its settings.</p>'
            + diagram(reg).replace("N_REVIEWERS", f"{nrev} reviewer{'s' if nrev != 1 else ''}") + grids)
    return shell("The cast", "/cast", body)


def cast_post(cid, act, q):
    """The changes that can be made from a character's page. Each returns a dict; {"error": ...} when refused."""
    c = castlib.registry().get(cid)
    if not c:
        return dict(error="No such character.")
    if act == "instruction":
        files, text = cast_files(c), str(q.get("text") or "").replace("\r\n", "\n").strip("\n") + "\n"
        k = q.get("which", 0)
        if not isinstance(k, int) or not 0 <= k < len(files):
            return dict(error="No such file.")
        if not text.strip():
            return dict(error="The text is empty, so nothing was saved.")
        if len(text) > 200000:
            return dict(error="The text is too long.")
        _, rel, body_only = files[k]
        full = cast_path(c, rel)
        castlib.write_atomic(full, (split_front(read_text(full))[0] + "\n" + text) if body_only else text)
        return dict(ok=True, file=rel)
    if act == "lesson":
        full = cast_path(c, c["lessons"])
        text = read_text(full) or f"# Lessons for {c['name'][0].lower() + c['name'][1:]}\n\n"
        if q.get("add"):
            line = " ".join(str(q["add"]).split())[:1000]
            if not line:
                return dict(error="The lesson is empty.")
            base = text.rstrip("\n")
            text = base + ("\n" if base.splitlines()[-1:] and base.splitlines()[-1].startswith("- ") else "\n\n" if base else "") + f"- {eu_date(time.localtime())}: {line}\n"
        elif q.get("delete"):
            lines, gone = text.splitlines(), False
            for i, ln in enumerate(lines):
                if ln.startswith("- ") and ln[2:].strip() == str(q["delete"]).strip():
                    del lines[i]; gone = True; break
            if not gone:
                return dict(error="That lesson is no longer in the file.")
            text = "\n".join(lines).rstrip("\n") + "\n"
        else:
            return dict(error="Nothing to do.")
        castlib.write_atomic(full, text)
        return dict(ok=True, lessons=castlib.lessons(cid))
    if act == "verdict":
        v, note = q.get("verdict"), " ".join(str(q.get("note") or "").split())[:500]
        if v not in ("useful", "not useful", "none"):
            return dict(error="A verdict is useful, not useful or none.")
        note = note if v != "none" else ""
        if q.get("key") and c.get("kind") == "herald":   # a message she judged: kept with the message, in state/herald.json
            with HERALD_LOCK:
                d = herald_load()
                if q["key"] not in d:
                    return dict(error="No such message.")
                d[q["key"]].update(verdict=v, verdict_note=note)
                castlib.write_atomic(HERALD_FILE, json.dumps(d, indent=1))
            return dict(ok=True, verdict=v)
        if not castlib.log_change(cid, str(q.get("run") or ""), lambda old: dict(old, verdict=v, verdict_note=note)):
            return dict(error="No such run.")
        return dict(ok=True, verdict=v)
    if act == "settings":
        new = {}
        if c.get("family") == "chatgpt":
            if "model" in q:
                if q["model"] and q["model"] not in codex_models():
                    return dict(error="Codex does not list that model.")
                new["model"] = q["model"] or ""
            if "effort" in q:
                if q["effort"] not in castlib.EFFORTS:
                    return dict(error="The effort is low, medium or high.")
                new["effort"] = q["effort"]
        elif claude_cli(c):
            if "model" in q:
                if q["model"] and not re.fullmatch(r"[A-Za-z0-9._\[\]-]{1,60}", str(q["model"])):
                    return dict(error="That is not the name of a model.")
                new["model"] = q["model"] or ""
            if "effort" in q:
                if q["effort"] not in castlib.EFFORTS:
                    return dict(error="The effort is low, medium or high.")
                new["effort"] = q["effort"]
        elif c.get("kind") == "main":
            if "model" in q:
                if q["model"] and not re.fullmatch(r"[A-Za-z0-9._\[\]-]{1,60}", str(q["model"])):
                    return dict(error="That is not the name of a model.")
                new["model"] = q["model"] or ""
            if "permission_mode" in q:
                if q["permission_mode"] not in ARCH_MODES:
                    return dict(error="The permission mode is auto, acceptEdits or plan.")
                new["permission_mode"] = q["permission_mode"]
            if "may_work" in q:
                new["may_work"] = bool(q["may_work"])
        elif "agent_model" in q:
            if q["agent_model"] not in AGENT_MODELS or not c.get("agent"):
                return dict(error="The model is inherit, opus, sonnet or haiku.")
            full = cast_path(c, c["agent"]); front, body = split_front(read_text(full))
            if not front:
                return dict(error="The agent file has no header.")
            front = re.sub(r"^model:.*\n", "", front, flags=re.M)
            if q["agent_model"] != "inherit":
                front = front[:-4] + f"model: {q['agent_model']}\n---\n"
            castlib.write_atomic(full, front + "\n" + body)
        if "may_interrupt" in q and c.get("kind") not in ("main", "owl"):
            new["may_interrupt"] = bool(q["may_interrupt"])
        if new:
            castlib.set_settings(cid, new)
        return dict(ok=True, settings=(castlib.registry()[cid].get("settings") or {}), agent_model=agent_model(c) if c.get("agent") else None)
    if act == "summon":
        text = str(q.get("text") or "").strip()
        if c.get("kind") not in ("reviewer", "worker"):   # a Searcher is sent by the Librarian only
            return dict(error="This character is not started this way.")
        if not text:
            return dict(error="Say what to look at or what to do.")
        err = arch_start(f"Send {c['name'][0].lower() + c['name'][1:]} (the subagent type \"{c['subagent']}\") on the task below, and tell me what comes back.\n\n{text[:6000]}", summon=cid)
        return dict(error=err + " Wait until he has finished, or stop him in his chat.") if err else dict(ok=True)
    return dict(error="No such action.")


# ------------------------------------------------------------------ rule runs: reviewers the Lab starts by itself when a rule fires
# A rule run is an entry of state/rules.json (tools/rules.py), put there by a tool: experiment.py does at `ready`, at a
# launch and at `score`. The loop below starts each as a run of Claude Code of its own: `claude -p <request> --agent
# <the reviewer's subagent type>`, in the top folder of the project, in the permission mode auto, without a turn of
# the chat. The run is the reviewer itself, not the Archmage, so the guard is not used. Its environment says who
# started it (LAB_SENT_BY=rule, LAB_BECAUSE=<the rule>, LAB_RULE_RUN=<id of the entry>): work.py, which the reviewer
# calls, keeps these with the run, and the Lab shows the gold "§" with the name of the rule.
# At most RULE_MAX run at once; the rest wait. A run that passes its time limit is stopped and recorded as "ran out of
# time". The output of Claude Code goes to a file and the process is its own session, so a restart of the server
# neither stops a running reviewer nor loses a waiting one: the loop takes both up again from the file.
def child_env():
    """The environment for a program the Lab starts (Claude Code for a turn or a rule run, the start command of an
    experiment): the server's own without the variables of Claude Code, and without the server's own Python. The
    server runs in a short-lived environment that `uv` puts first in PATH and removes when the server stops; a
    reviewer or an experiment must find the Python it would find in a terminal, and keep it over a restart."""
    mine = {os.path.realpath(sys.prefix)} | {os.path.realpath(p).split(os.sep + "lib" + os.sep)[0] for p in sys.path if os.sep + "lib" + os.sep in p and "site-packages" in p}
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") and k not in ("UV_RUN_RECURSION_DEPTH", "LAB_RULE_STUB", "LAB_RULE_KEEP", "LAB_STREAM_DUMP", "LAB_DEV", "LAB_RULE_MODEL")}
    env["PATH"] = os.pathsep.join(d for d in env.get("PATH", "").split(os.pathsep) if os.path.realpath(os.path.dirname(d.rstrip(os.sep))) not in mine)
    if os.path.realpath(env.get("VIRTUAL_ENV") or os.sep) in mine:
        env.pop("VIRTUAL_ENV", None); env.pop("VIRTUAL_ENV_PROMPT", None)
    return env


WORK_LOCK = threading.Lock()   # the list of background work, when several rule runs end together
COMMIT_LOCK = threading.Lock()   # one press of Commit or Push at a time
RULE_MAX = 3
RULE_DIR = os.path.join(STATE, "rules")
RULE_LIVE = {}   # id of an entry: the thread that follows it


def pid_alive(pid, token=None):
    """Is this process running? With a token, it must also carry the token in its environment (Linux), so that a
    process id that was given to another program after a restart is not taken for ours."""
    try:
        os.kill(int(pid), 0)
    except (OSError, TypeError, ValueError):
        return False
    try:
        if b" Z " in open(f"/proc/{int(pid)}/stat", "rb").read()[:400]:
            return False   # ended and not yet collected
        return token is None or token.encode() in open(f"/proc/{int(pid)}/environ", "rb").read()
    except OSError:
        return True


def stop_group(pid):
    """End a process we started as its own session, with everything it started: ask first, then insist."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(int(pid), sig)
        except (OSError, TypeError, ValueError):
            return
        for _ in range(50):
            if not pid_alive(pid):
                return
            time.sleep(0.1)


def claude_usage(ev):
    """(tokens in, tokens out) of a "result" event of Claude Code; the subagents of the run are counted in."""
    mu, u = ev.get("modelUsage") or {}, ev.get("usage") or {}
    if mu:
        return (sum((m.get("inputTokens") or 0) + (m.get("cacheReadInputTokens") or 0) + (m.get("cacheCreationInputTokens") or 0) for m in mu.values()), sum(m.get("outputTokens") or 0 for m in mu.values()))
    if u:
        return (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0), u.get("output_tokens") or 0
    return None, None


def rule_output(path):
    """What the file with the events of a rule run says: model, tokens in and out, cost, the last message, an error."""
    out = dict(model=None, tokens_in=None, tokens_out=None, cost_usd=None, answer="", error=None)
    for ln in read_text(path).splitlines():
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "system" and ev.get("subtype") == "init":
            out["model"] = ev.get("model") or out["model"]
        elif ev.get("type") == "result":
            out["tokens_in"], out["tokens_out"] = claude_usage(ev)
            out.update(cost_usd=ev.get("total_cost_usd"), answer=str(ev.get("result") or ""))
            if ev.get("is_error"):
                out["error"] = (out["answer"] or str(ev.get("subtype") or "ended with an error"))[:300]
    return out


def rule_cmd(item, c):
    stub = os.environ.get("LAB_RULE_STUB")   # for testing the queue: a command that stands in for Claude Code
    if stub:
        return shlex.split(stub) + [item["who"], str(item.get("page") or ""), item["request"]]
    cmd = ["claude", "-p", item["request"], "--agent", c["subagent"], "--permission-mode", "auto", "--output-format", "stream-json", "--verbose"]
    m = os.environ.get("LAB_RULE_MODEL") or item.get("model") or agent_model(c)   # a rule may name the model (the scoring Hand: the strongest); else the setting on the reviewer's page; LAB_RULE_MODEL is for testing
    cmd += ["--model", m] if m != "inherit" else []
    if item.get("kind") == "job" and item.get("session"):   # a job of send.py: a session of its own, which a follow-up resumes
        cmd += ["--resume", item["session"]] if item.get("resume") else ["--session-id", item["session"]]
    # every rule run gets the guard: an advisor checks as a reviewer under its own limits (the profile for a check);
    # any other reviewer may do what its definition lets it do, except the steps of git that only the owner takes.
    # A job gets the same guard as a Hand the Archmage starts inside his turn: everything but those steps of git.
    cmd += arch_guard("rule_" + item["id"], item.get("profile") or (ADV_PROFILE[c["id"]] + "-check" if c.get("id") in ADV_PROFILE else "open"))[0]
    return cmd


def rule_notes(item, c):
    """The notes file of the guard for a rule run (None for a stand-in command in tests, which runs without it)."""
    return os.path.join(STATE, f"guard_rule_{item['id']}.jsonl") if not os.environ.get("LAB_RULE_STUB") else None


# ------------------------------------------------------------------ jobs: work the Archmage hands to the Lab (tools/send.py)
# A job is an entry of the queue of rule runs with kind "job", put there by tools/send.py. It runs as a Hand of its own
# (`claude -p <brief> --agent hand`), so the turn of the chat that sent it can end at once. Its events go to
# state/jobs/<id>.jsonl; the current step shown in the chat is read from them while it runs. When it ends, its final
# report is kept in state/jobs/<id>.md and the entry is marked wake="pending"; arch_inbox() then starts a turn of the
# Archmage with the reports of all jobs that ended, as soon as he is not in a turn (after the owner's waiting messages).
JOB_MAX = 4          # jobs at once; rule runs have their own RULE_MAX
JOB_KEEP = 60        # the event files of this many ended jobs are kept
JOB_LIVE = {}        # id of a running job: {step, step_t, pos} read from its events
JOB_STOP = {}        # id of a job: who stopped it ("the owner")
RULE_JOB_END = "a job he sent ended"


def job_watch(jid, out):
    """Read the new events of a running job and keep its current step (and since when) for the chat."""
    st = JOB_LIVE.setdefault(jid, dict(step=None, step_t=time.time(), pos=0, bg={}))
    try:
        with open(out, "rb") as f:
            f.seek(st["pos"]); data = f.read()
    except OSError:
        return
    cut = data.rfind(b"\n")
    if cut < 0:
        return
    st["pos"] += cut + 1
    step = joblib.step_of(data[:cut].decode("utf-8", "replace").splitlines(), st["bg"])
    if step and step != st["step"]:
        st.update(step=step, step_t=time.time())


def job_close(item, out, timeout, err):
    """Write down how a job ended and mark it for the Archmage's wake-up."""
    import work as worklib
    jid, now, got = item["id"], time.time(), rule_output(out)
    stopped = JOB_STOP.pop(jid, None) or item.get("stop")
    has_result = any('"type":"result"' in ln.replace('": "', '":"') for ln in read_text(out).splitlines()[-5:])
    if stopped:
        status, why = "stopped", f"stopped by {stopped}"
    elif timeout:
        status, why = "ran out of time", f"stopped after {f_dur(item.get('limit_s') or 0)}, the limit of the job"
    elif err or got.get("error") or not has_result:
        status = "failed"
        why = err or (f"Claude Code ended with an error: {got['error'][:200]}" if got.get("error") else failure_words(out, out + ".err", got, None))
    else:
        status, why = "done", None
    report = (got.get("answer") or "").strip()
    os.makedirs(joblib.DIR, exist_ok=True)
    castlib.write_atomic(joblib.report_file(jid), report + "\n")
    secs = round(now - (item.get("started") or now), 1)
    use = {k: got[k] for k in ("tokens_in", "tokens_out", "cost_usd") if got.get(k) is not None}
    rules.change(lambda items: [i.update(status=status, ended=now, seconds=secs, note=why, wake="pending", report=report[:400], **use, **({"model_used": got["model"]} if got.get("model") else {}))
                                for i in items if i.get("id") == jid])
    with WORK_LOCK:   # an entry the Hand opened in the list of work and could not close (stopped, out of time, crashed)
        items = worklib.load()
        for w in items:
            if w.get("job") == jid and w.get("ended") is None:
                w.update(ended=now, status="failed" if status != "done" else "done", note=why or "ended with its job")
        worklib.save(items)
    for f in (out, out + ".err"):
        if os.path.exists(f) and not os.environ.get("LAB_RULE_KEEP") and f.endswith(".err") and status == "done":
            os.remove(f)
    old = sorted((os.path.join(joblib.DIR, f) for f in os.listdir(joblib.DIR) if f.endswith(".jsonl")), key=_mt)
    for f in old[:-JOB_KEEP]:
        for g in (f, f + ".err"):
            if os.path.exists(g):
                os.remove(g)
    JOB_LIVE.pop(jid, None)
    try:
        arch_inbox()
    except Exception as e:  # noqa: BLE001  the next look of the rules loop tries again
        print(f"jobs: wake-up: {e!r}", flush=True)


def job_stop(jid, by="the owner"):
    """Stop a job that waits or runs. Returns None, or why it could not be stopped."""
    it = joblib.find(jid)
    if it is None:
        return "There is no such job."
    if it.get("status") == "waiting":
        now = time.time()
        changed = rules.change(lambda items: [i.update(status="stopped", ended=now, seconds=0, note=f"stopped by {by} before it started", stop=by, wake="pending")
                                              for i in items if i.get("id") == jid and i.get("status") == "waiting"])
        if changed:
            arch_inbox()
            return None
        it = joblib.find(jid)
    if it.get("status") != "running":
        return "The job has already ended."
    JOB_STOP[jid] = by
    rules.change(lambda items: [i.update(stop=by) for i in items if i.get("id") == jid])
    if it.get("pid"):
        threading.Thread(target=stop_group, args=(it["pid"],), daemon=True).start()
    return None


def jobs_view():
    """The jobs that run or wait, for the chat: name, since when, the current step and since when."""
    out = []
    import work as worklib
    items = joblib.jobs()
    work = {w.get("job"): w for w in worklib.load() if w.get("job")} if any(i.get("status") in joblib.LIVE for i in items) else {}
    for i in items:
        if i.get("status") not in joblib.LIVE:
            continue
        live = JOB_LIVE.get(i["id"]) or {}
        out.append(dict(id=i["id"], name=i.get("name"), status=i["status"], queued=i.get("queued"), started=i.get("started"), step=live.get("step") or ("starting" if i["status"] == "running" else None),
                        step_t=live.get("step_t"), task=(work.get(i["id"]) or {}).get("task") or i.get("task"), stopping=bool(i.get("stop") or JOB_STOP.get(i["id"])),
                        follow=bool(i.get("resume")), limit_s=i.get("limit_s")))
    return out


def job_wake_text(items):
    """The message of the turn that the Lab starts when jobs have ended."""
    one = len(items) == 1
    parts = ["The Lab started this turn by a rule; the owner did not write it.\n\n" + ("A job you sent has ended." if one else f"{len(items)} jobs you sent have ended.")]
    for i in items:
        secs = i.get("seconds") if i.get("seconds") is not None else (i.get("ended") or 0) - (i.get("started") or i.get("ended") or 0)
        try:
            report = open(joblib.report_file(i["id"]), encoding="utf-8").read().strip()
        except OSError:
            report = ""
        report = report if len(report) <= 12000 else report[:12000] + f"\n\n[... cut; the whole report: python3 {LABREL}/tools/send.py status {i['id']}]"
        st = i.get("status")
        by = "" if i.get("sent_by") in (None, "archmage") else f" It was not sent by you but by {'the owner, from a terminal' if i.get('sent_by') == 'you' else i.get('sent_by')}."
        parts.append(f"## Job {i['id']}: {i.get('name')}\n\nStatus: {st} after {f_dur(secs)}" + (f" ({i['note']})" if i.get("note") and st != "done" else "") + "." + by + "\n\n"
                     + (f"The Hand's final report:\n\n{report}" if report else "The Hand left no final report."))
    parts.append("Check the result as your brief says (a short look only; anything longer goes out as another job). Then write the owner a short message: "
                 "the answer first, one topic, a few lines, at most one decision. If the same Hand should go on, use "
                 f"`python3 {LABREL}/tools/send.py continue <job id> '<message>'`.")
    return "\n\n".join(parts)


def arch_inbox():
    """When the Archmage is not in a turn: deliver what waits for him. First the owner's waiting messages, all of them
    in one turn; else the jobs that ended and were not yet reported to him, all of them in one turn (rule RULE_JOB_END)."""
    with ARCH_LOCK:
        if ARCH_RUN["busy"]:
            return
        d = arch_state()
        waiting = d.get("waiting") or []
        if waiting:
            d["waiting"] = []; arch_save(d)
            ARCH_RUN.update(busy=True, activity="", partial="", since=time.time(), stopped=False, trace=[], refused=0, activity_t=time.time())
    if waiting:
        texts = [w["text"] for w in waiting]
        text = texts[0] if len(texts) == 1 else (f"The owner wrote these {len(texts)} messages while you were busy, in this order:\n\n" + "\n\n---\n\n".join(texts))
        threading.Thread(target=arch_run, args=(text, None, None, waiting), daemon=True).start()
        return
    due = [i for i in joblib.jobs() if i.get("wake") == "pending"]
    if not due:
        return
    ids = {i["id"] for i in due}
    with ARCH_LOCK:
        if ARCH_RUN["busy"]:
            return
        ARCH_RUN.update(busy=True, activity="", partial="", since=time.time(), stopped=False, trace=[], refused=0, activity_t=time.time())
    rules.change(lambda items: [i.update(wake="told", told_t=time.time()) for i in items if i.get("id") in ids])
    names = ", ".join(f"{i.get('name')} ({i.get('status')}, {f_dur(i.get('seconds') or 0)})" for i in due)
    threading.Thread(target=arch_run, args=(job_wake_text(due), None, RULE_JOB_END if len(due) == 1 else "jobs he sent ended", None, names), daemon=True).start()


def rule_follow(item, adopt=False):
    """Start one rule run (or take up one that a server before this one started) and follow it to its end."""
    rid, c = item["id"], castlib.registry().get(item["who"]) or {}
    job = item.get("kind") == "job"
    out, proc, err, timeout, pid = os.path.join(joblib.DIR if job else RULE_DIR, rid + ".jsonl"), None, None, False, item.get("pid")
    try:
        if not adopt:
            if not c.get("subagent"):
                err = "there is no such reviewer in cast.json"
            elif not os.environ.get("LAB_RULE_STUB") and not shutil.which("claude"):
                err = "Claude Code is not installed on this computer"
            else:
                os.makedirs(os.path.dirname(out), exist_ok=True)
                env = {k: v for k, v in child_env().items() if k not in ("LAB_TURN", "LAB_SUMMON")}
                if job:   # a job of send.py: its tools see who sent it, as a Hand started inside a turn does
                    env.update(LAB_SENT_BY=item.get("sent_by") or "archmage", LAB_TURN=str(item.get("turn") or ""), LAB_BECAUSE="sent as a job", LAB_JOB=rid)
                else:
                    env.update(LAB_SENT_BY="rule", LAB_BECAUSE=str(item.get("because") or ""), LAB_RULE_RUN=rid, **(dict(LAB_ADVISOR=c["id"]) if c.get("id") in ADV_PROFILE else {}))
                with open(out, "w") as fo, open(out + ".err", "w") as fe:
                    proc = subprocess.Popen(rule_cmd(item, c), cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=fo, stderr=fe, start_new_session=True)
                pid = proc.pid
                rules.change(lambda items: [i.update(pid=pid) for i in items if i.get("id") == rid])
        deadline = (item.get("started") or time.time()) + (item.get("limit_s") or 1200)
        notes, armed = rule_notes(item, c), False
        while err is None:
            if not (proc.poll() is None if proc else pid_alive(pid, ("LAB_JOB=" if job else "") + rid)):
                break
            if notes and not armed and '"type":"assistant"' in read_text(out).replace('": "', '":"'):   # its first step: the guard must have written its line by now
                armed = guard_notes(notes)[0]
                if not armed:
                    err = "the Lab's check of the steps of this run could not be switched on (Claude Code did not load it), so the run was stopped before its first step"
                    stop_group(pid)
                    break
            if job:
                job_watch(rid, out)
            if time.time() > deadline:
                timeout = True
                stop_group(pid)
                break
            time.sleep(1)
        if proc:
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
    except Exception as e:  # noqa: BLE001
        err = repr(e)[:300]
    try:
        if job:
            notes = rule_notes(item, c)
            if notes and os.path.exists(notes):
                os.remove(notes)
            job_close(item, out, timeout, err)
        else:
            rule_close(item, c, out, timeout, err)
    finally:
        RULE_LIVE.pop(rid, None)


RULE_KEEP_FAILED = 20   # the output of this many failed rule runs is kept in state/rules/, to read why they failed


def failure_words(out, err_file, got, blocked):
    """Why a rule run ended without a ruling, in words a person can act on, from the file of its events, what Claude
    Code wrote to standard error, and the steps the Lab's check refused."""
    evs, hook_errs, tool_errs = [], [], []
    for ln in read_text(out).splitlines():
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        if isinstance(ev, dict):
            evs.append(ev)
            for b in ((ev.get("message") or {}).get("content") or []) if ev.get("type") == "user" else []:
                if isinstance(b, dict) and b.get("type") == "tool_result" and b.get("is_error"):
                    t = result_text(b)
                    broken = re.search(r"hook", t, re.I) and "Refused by the Lab" not in t and re.search(r"not found|No such file|Traceback|SyntaxError|Error:|timed out|Permission denied", t)
                    (hook_errs if broken else tool_errs).append(" ".join(t.split())[:240])
    tail = [x for x in read_text(err_file).strip().splitlines() if x.strip()][-1:]
    if not evs:
        return ("Claude Code wrote nothing, so it probably did not start: " + tail[0][:200] if tail else
                "Claude Code wrote nothing, so it probably did not start. Check that `claude -p hello` works in a terminal of this computer.")
    if hook_errs and len(hook_errs) >= max(1, len(tool_errs)):
        first = hook_errs[0]
        cause = ("The Python or the file that runs the check was missing; this happened when a restart of the Lab removed the Python the check ran with, and the check now runs with a Python that outlives the server."
                 if re.search(r"not found|No such file", first) else
                 "The check itself failed, as when app/guard.py is read while it is being edited; the Lab now runs a copy made when the server starts." if re.search(r"Traceback|SyntaxError|Error:", first) else
                 "The check took too long or could not be started.")
        return f"the Lab's check of each step could not be run, so Claude Code refused {len(hook_errs)} of its steps and the run gave up. The first refusal said: {first}. {cause}"
    if got.get("error"):
        return f"Claude Code ended with an error: {got['error'][:200]}"
    if not any(ev.get("type") == "result" for ev in evs):
        return ("it stopped before it finished: Claude Code ended without its final message (the process was stopped from outside, or it crashed)"
                + (f"; the last line it wrote on ending: {cut_words(tail[0], 160)}" if tail else ""))
    if blocked:
        return f"the Lab refused {blocked} of its steps (see the run on the reviewer's page), and it did not record a ruling"
    if tail:
        return f"Claude Code wrote this on ending: {cut_words(tail[0], 200)}"
    last = cut_words(got.get("answer"), 200)
    return "it finished without recording its ruling with work.py done" + (f"; its last message was: {last}" if last else "")


def rule_retry(item, why):
    """Queue the same run once more, half a minute later. Returns the id of the new entry, or None."""
    if item.get("retry_of") or item.get("no_retry"):
        return None
    new = dict(item, id=castlib.new_run(), status="waiting", queued=time.time(), not_before=time.time() + 30, started=None, ended=None, pid=None, retry_of=item["id"], note=None, error=None)
    for k in ("tokens_in", "tokens_out", "cost_usd", "model_used", "retried", "reason"):
        new.pop(k, None)

    def add(items):
        items.append(new)
        for i in items:
            if i.get("id") == item["id"]:
                i["retried"] = new["id"]
    rules.change(add)
    return new["id"]


def rule_close(item, c, out, timeout, err):
    """Write down how a rule run ended: its tokens and cost on the reviewer's own record of the run, a record of its
    own when the reviewer wrote none, and the end in the queue."""
    import work as worklib   # the list of background work (tools/work.py)
    rid, who, now, got = item["id"], item["who"], time.time(), rule_output(out)
    err = err or got["error"]
    limit = f_dur(item.get("limit_s") or 0)
    why = f"ran out of time: stopped after {limit}, the limit of a rule run" if timeout else (f"did not finish: {err}" if err else None)
    use = {k: got[k] for k in ("model", "tokens_in", "tokens_out", "cost_usd") if got[k] is not None}
    notes = rule_notes(item, c)
    if notes:   # an advisor's run: how many of its steps the guard refused
        nb = len(guard_notes(notes)[1])
        use.update(dict(blocked=nb) if nb else {})
        if os.path.exists(notes):
            os.remove(notes)
    rec = next((r for r in reversed(castlib.log_read(who)) if r.get("rule_run") == rid), None) if re.fullmatch(r"[a-z]+", who or "") else None
    status = "ran out of time" if timeout else "failed"
    if not timeout and not (rec and rec.get("ended")):   # it ended without a ruling: say why in words, and try it once more
        why = why or failure_words(out, out + ".err", got, use.get("blocked"))
        again = rule_retry(item, why)
        if again:
            why = why.rstrip(".") + ". It was started again once (entry " + again + ")."
    if rec and rec.get("ended"):
        status = rec.get("status") or "done"
        why = why or (None if status == "done" else (rec.get("result") or rec.get("note") or "it ended its entry as failed")[:400])
        castlib.log_change(who, rec["run"], lambda old: dict(old, **use))
    elif rec:   # it opened its entry and did not close it
        why = why or "ended without closing its entry, so no ruling was given"
        castlib.log_change(who, rec["run"], lambda old: castlib.record(**dict(old, **use, ended=now, seconds=None, status=status, result=why)))
        with WORK_LOCK:
            items = worklib.load()
            for w in items:
                if w.get("run") == rec["run"] and w.get("ended") is None:
                    w.update(ended=now, status="failed", note=why)
            worklib.save(items)
    elif re.fullmatch(r"[a-z]+", who or "") and c:
        why = why or "ended without reporting into the Lab, so no ruling was given"
        castlib.log_put(castlib.record(run=castlib.new_run(), who=who, name=(c.get("label") or who).capitalize(), asked=item.get("request"), started=item.get("started"), ended=now,
                                       status=status, result=why, sent_by="rule", because=item.get("because"), page=item.get("page"), rule_run=rid, **use))
        subprocess.run([sys.executable, WORK_TOOL, "fail", f"{c['name']}: {item.get('because')}", "--who", who, "--no-log", "--sent-by", "rule", "--because", str(item.get("because") or ""),
                        "--note", why] + (["--page", item["page"]] if item.get("page") else []), capture_output=True)
    tail = read_text(out + ".err").strip().splitlines()[-1:] if status != "done" else []
    rules.change(lambda items: [i.update(status=status, ended=now, note=why, error=(tail[0][:300] if tail else None), **{k: v for k, v in use.items() if k != "blocked"}) for i in items if i.get("id") == rid])
    for f in (out, out + ".err"):
        if not os.path.exists(f) or os.environ.get("LAB_RULE_KEEP"):
            continue
        if status == "done":
            os.remove(f)
        else:   # kept, to read why it failed: <id>.failed.jsonl and <id>.failed.jsonl.err, the newest few
            os.replace(f, f.replace(".jsonl", ".failed.jsonl"))
    kept = sorted((os.path.join(RULE_DIR, f) for f in os.listdir(RULE_DIR) if ".failed.jsonl" in f), key=_mt) if os.path.isdir(RULE_DIR) else []
    for f in kept[:-2 * RULE_KEEP_FAILED]:
        os.remove(f)


def rules_tick():
    """Start what may start, and take up again what a server before this one left running."""
    open(rules.ALIVE, "w").close()
    now, items = time.time(), rules.load()
    running = [i for i in items if i.get("status") == "running"]
    due = [i for i in items if i.get("status") == "waiting" and (i.get("not_before") or 0) <= now]
    lost = [i for i in running if i["id"] not in RULE_LIVE]
    cap = lambda i: JOB_MAX if i.get("kind") == "job" else RULE_MAX  # noqa: E731  jobs of send.py and rule runs each have their own limit
    is_job = lambda i: i.get("kind") == "job"  # noqa: E731
    if not lost and not any(sum(1 for r in running if is_job(r) == is_job(i)) < cap(i) for i in due):
        return
    start, adopt = [], []

    def pick(items):
        n = {True: 0, False: 0}
        for i in items:
            if i.get("status") == "running":
                n[is_job(i)] += 1
        for i in items:
            if i.get("status") == "running" and i["id"] not in RULE_LIVE:
                if i.get("pid"):
                    adopt.append(dict(i))
                else:   # the server stopped between taking the entry and starting it
                    i.update(status="waiting", started=None); n[is_job(i)] -= 1
        for i in sorted(items, key=lambda i: i.get("queued") or 0):
            if i.get("status") == "waiting" and (i.get("not_before") or 0) <= now and n[is_job(i)] < cap(i):
                i.update(status="running", started=now); n[is_job(i)] += 1; start.append(dict(i))
    rules.change(pick)
    for i, ad in [(i, False) for i in start] + [(i, True) for i in adopt]:
        if i["id"] not in RULE_LIVE:
            t = threading.Thread(target=rule_follow, args=(i, ad), daemon=True)
            RULE_LIVE[i["id"]] = t
            t.start()


# The watch rule. A page of the Lab, a figure under the pages, or a file that an entry of "watch" in lab.json names,
# that has changed and then stayed as it is for ten minutes starts the characters named for it:
#   - any page that cites (a line under a heading "References", or a link to a note of the Library): the Librarian;
#   - a findings page: also the Scribe, the Arithmancer when it has a formula, and the Duelist on the statements that
#     changed;
#   - a picture file under the pages or a fig.py: the Painter, on the page of its folder;
#   - a watched file: the characters its entry names (by id or by name): the Scribe on the text, the Arithmancer
#     when it has a displayed equation, the Duelist on the changed sentences that state a result, the Painter on a PDF.
# What was seen is kept in state/watch.json (with the text of each watched text in state/watch_text/, to tell what
# changed), so a file is taken once per change, also over a restart. The first look of a Lab folder, and the first
# look after the rule gained its characters (version 2 of the file), only note how the files are and start nothing.
WATCH_FILE = os.path.join(STATE, "watch.json")
WATCH_QUIET_S = 600
WATCH_SKIP = ("library", "reviews", "guide", "cards", "assets")   # the Librarian's own notes and reports, and pages that cite nothing of the research
FIG_SKIP = ("assets", "reviews", "library", "guide", "cards")
RULE_CITES = "something that cites was changed"
WATCH_V = 2
WATCH_LOCK = threading.Lock()
SNAP_DIR = os.path.join(STATE, "watch_text")


def cites(text):
    """Does this page cite? A non-empty line under a heading "References", or a link to a note of the Library."""
    if re.search(r"\]\((?:[^)\s]*/)?library/[^)\s]+\.md", text):
        return True
    m = re.search(r"^#{1,6}[ \t]*References[ \t]*$\n(.*?)(?=^#{1,6}[ \t]|\Z)", text, re.M | re.S | re.I)
    return bool(m and m.group(1).strip())


def snap_file(key):
    import hashlib
    return os.path.join(SNAP_DIR, hashlib.sha1(key.encode()).hexdigest()[:20] + ".txt")


def snap_write(key, text):
    try:
        castlib.write_atomic(snap_file(key), text)
    except OSError:
        pass


def snap_read(key):
    p = snap_file(key)
    return read_text(p) if os.path.exists(p) else None


def watch_entries():
    """Every file the rule watches: key: (file, ids of the characters, reason of the entry, page under pages/, path from the top)."""
    import glob as globlib
    out = {}
    for rel in all_pages():
        top = rel.split(os.sep)[0]
        if top not in WATCH_SKIP:
            who = ["citations"] + (["editor", "proof", "skeptic"] if top == "findings" else [])
            out["page:" + rel] = (os.path.join(PAGES, rel), who, "", rel.replace(os.sep, "/"), None)
    for d, dirs, files in os.walk(PAGES):
        reld = os.path.relpath(d, PAGES)
        if reld.split(os.sep)[0] in FIG_SKIP:
            dirs[:] = []
            continue
        for f in files:
            if f.lower().endswith(IMAGE_EXT) or f == "fig.py":
                page = os.path.normpath(os.path.join(reld, "index.md")).replace(os.sep, "/")
                full = os.path.join(d, f)
                out["fig:" + os.path.relpath(full, PAGES).replace(os.sep, "/")] = (full, ["viewer"], "", page if os.path.exists(os.path.join(PAGES, page)) else None,
                                                                                    os.path.relpath(full, ROOT).replace(os.sep, "/"))
    for w in project.config()["watch"]:
        who = castlib.resolve(w["who"])
        for f in globlib.glob(os.path.join(ROOT, w["glob"]), recursive=True):
            if os.path.isfile(f) and inside(f, ROOT):
                rel = os.path.relpath(f, ROOT).replace(os.sep, "/")
                was = out.get("file:" + rel)
                if was:   # two entries name the same file: all their characters, the reasons together
                    out["file:" + rel] = (f, was[1] + [x for x in who if x not in was[1]], "; ".join(x for x in (was[2], w["reason"]) if x), None, rel)
                else:
                    out["file:" + rel] = (f, who, w["reason"], None, rel)
    return out


def watch_tick():
    quiet = float(os.environ.get("LAB_WATCH_QUIET_S") or WATCH_QUIET_S)   # the variable is for testing the rule
    entries, fire = watch_entries(), []
    with WATCH_LOCK:
        first = not os.path.exists(WATCH_FILE)
        try:
            state = json.load(open(WATCH_FILE, encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        upgrade = state.get("_v") != WATCH_V   # the first look with this version: every file as it is now counts as seen
        now, changed = time.time(), first or upgrade
        for key, e in entries.items():
            try:
                mt = os.path.getmtime(e[0])
            except OSError:
                continue
            if upgrade or key not in state:
                state[key] = mt if (first or upgrade) else 0; changed = True   # after the first look, a file that appears counts as changed
                if first or upgrade:
                    if e[0].endswith(TEXT_EXT) and ({"skeptic"} & set(e[1])):
                        snap_write(key, read_text(e[0]))
                    continue
            if mt == state[key] or now - mt < quiet:
                continue
            state[key] = mt; changed = True
            fire.append((key, e, mt))
        for key in [k for k in state if k != "_v" and k not in entries]:
            del state[key]; changed = True
        state["_v"] = WATCH_V
        if changed:
            castlib.write_atomic(WATCH_FILE, json.dumps(state, indent=1) + "\n")
    for key, e, mt in fire:
        try:
            watch_fire(key, e, mt)
        except Exception as ex:  # noqa: BLE001
            print(f"watch: {key}: {ex!r}", flush=True)


def watch_fire(key, e, mt):
    full, who, reason, page, rel = e
    textual = full.endswith(TEXT_EXT)
    text = read_text(full) if textual else ""
    old = snap_read(key)
    if textual and "skeptic" in who:
        snap_write(key, text)
    reg = castlib.registry()
    path = rel or f"{LABREL}/pages/{page}"
    target = rel if rel else f"{LABREL}/pages/{page}"
    for cid in who:
        if not (reg.get(cid) or {}).get("subagent"):
            continue
        if cid == "citations":
            if page and not cites(text):
                continue
            rules.put(cid, RULE_CITES, page, f"The Lab started you by a rule ({RULE_CITES}): the file {path} was changed at {time.strftime('%H:%M', time.localtime(mt))} and has not changed since. "
                      "Nobody reads your last message; what is kept is your ruling, its reason, your note for the owner (--verdict, --effect, --todo, --level), the message of --say and your report. " + f"Do the citation check of this one file, as your brief describes it: {path}"
                      + (f". Why the owner has this file watched: {reason}" if reason else "") + ". Name the file in the title of your entry and in your report.", file=None if page else rel)
        elif cid == "editor":
            if textual:
                text_start(target, RULE_FINDINGS if page else RULE_WATCHED, page=page)
        elif cid == "proof":
            if textual and has_formula(text, "findings" if page else "report"):
                proof_start(target, RULE_FINDINGS if page else RULE_WATCHED, page=page, report=not page)
        elif cid == "skeptic":
            if textual:
                sents = changed_sentences(old, text, tex=full.endswith(".tex"), claims_only=not page)
                if sents:
                    duel_start(sents[:3], RULE_TO_FINDINGS if page else RULE_TO_REPORT, page=page, file=None if page else rel, left=max(0, len(sents) - 3))
        elif cid == "viewer":
            if key.startswith("fig:"):
                if page and not open_check("look", page=page):
                    look_start("figure", RULE_FIGURE, page=page, target=rel)
            elif full.lower().endswith(".pdf"):
                look_start("pdf", RULE_PDF, target=rel)
            elif full.lower().endswith(IMAGE_EXT):
                look_start("figure", RULE_FIGURE, target=rel)
        else:
            because = reason or RULE_WATCHED
            rules.put(cid, because, page, f"The Lab started you by a rule ({because}): the file {path} was changed at {time.strftime('%H:%M', time.localtime(mt))} and has not changed since. "
                      "Nobody reads your last message; what is kept is your ruling, its reason, your note for the owner (--verdict, --effect, --todo, --level), the message of --say and your report. " + f"Do your check of this one file, as your brief describes it: {path}"
                      + (f". Why the owner has this file watched: {reason}" if reason else "") + ". Name the file in the title of your entry and in your report.", file=None if page else rel)


def rules_view():
    """The queue for the browser: what waits and what runs, and what ended today."""
    today = time.strftime("%Y-%m-%d")
    keep = ("id", "who", "because", "page", "file", "status", "queued", "not_before", "started", "ended", "note")
    return [{k: i.get(k) for k in keep} for i in rules.load() if i.get("kind") != "job" and (i.get("status") in ("waiting", "running") or time.strftime("%Y-%m-%d", time.localtime(i.get("ended") or 0)) == today)]


def rules_loop():
    k = 0
    while True:
        for step in (rules_tick, exp_tick, arch_inbox) + ((exp_returns,) if k % 3 == 0 else ()) + ((watch_tick,) if k % 5 == 0 else ()) + ((builder_daily,) if k % 30 == 0 else ()) + ((chat_tick,) if k % 15 == 0 else ()) \
                + ((checks_tick,) if k % 2 == 0 else ()) + ((moments_tick,) if k % 5 == 2 else ()):
            try:
                step()
            except Exception as e:  # noqa: BLE001
                print(f"rules: {step.__name__}: {e!r}", flush=True)
        k += 1
        time.sleep(2)


# ------------------------------------------------------------------ experiments: the Lab starts a stored command, and passes on a "return"
EXP_LOCK = threading.Lock()
EXP_PROCS = {}   # folder name: the start command this server started and still follows
RULE_RETURN = "a reviewer returned a run"


def news_add(where, text):
    """One piece of news from the Lab itself; the Herald judges it like the news from the machines."""
    now = time.time()
    with LOCK:
        castlib.write_atomic(NEWS_FILE, json.dumps((news_today() + [dict(name="News", kind="news", who="herald", where=where, status="done", started=now, ended=now, say=text)])[-40:], indent=1))


def lab_launch(name):
    """Start the command stored for this experiment if nothing is missing for a launch. The command is the one that
    `experiment.py ready` (or `relaunch`) stored in state/experiments.json, run exactly as stored, from the top of the
    project: one word through `bash -c`, several words as they are. Nothing of a web request reaches this function
    but the folder name. Returns True when it started the command."""
    with EXP_LOCK:
        st = experiment.status(name)
        argv = (st["ready"] or {}).get("argv")
        if not st["exists"] or not st["pending"] or not argv or not all(isinstance(x, str) for x in argv) or name in EXP_PROCS:
            return False
        rec = experiment.load().get(name) or {}
        miss, force = experiment.missing(st)[0], (st["ready"] or {}).get("force") or None   # force: `experiment.py launch --force "<reason>"` asked for the stored command
        if (miss and not force) or (rec.get("launch") and not rec.get("ended")):
            return False
        os.makedirs(experiment.state_dir(name), exist_ok=True)
        log = open(experiment.run_log(name), "ab")
        log.write(f"# {time.strftime('%Y-%m-%d %H:%M:%S')} the Lab starts{' (launched without approval: ' + force['reason'] + ')' if force and miss else ''}: {st['command']}\n".encode()); log.flush()
        if force:
            experiment.launch_record(name, st, where=force.get("where"), job=force.get("job"), minutes=force.get("minutes"), force=force["reason"], miss=miss, by="lab")
        else:
            experiment.launch_record(name, st, by="lab")
        env = {k: v for k, v in child_env().items() if k not in ("LAB_SENT_BY", "LAB_BECAUSE", "LAB_TURN", "LAB_SUMMON", "LAB_RULE_RUN")}
        env["LAB_EXPERIMENT"] = name   # a program the Lab started: it cannot approve (see approve_refusal)
        try:
            proc = subprocess.Popen(argv if len(argv) > 1 else ["bash", "-c", argv[0]], cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as e:
            log.write(f"# the command could not be started: {e!r}\n".encode()); log.close()
            exp_exited(name, 127)
            return False
        finally:
            if not log.closed:
                log.close()
        EXP_PROCS[name] = proc

        def pid(d):
            d[name]["launch"]["pid"] = proc.pid
        experiment.change(pid)
    threading.Thread(target=lambda: exp_exited(name, proc.wait()), daemon=True).start()
    return True


def exp_exited(name, code):
    """The start command has ended. For a job on another machine that says little; when the page was declared ready
    with --until-exit, it is the end of the run. A code other than 0 waits for the Archmage's attention."""
    now = time.time()
    EXP_PROCS.pop(name, None)

    def put(d):
        rec = d.get(name) or {}
        ln = rec.get("launch") or {}
        if not ln or ln.get("exit_t"):
            return None
        ln.update(exit=code, exit_t=now)
        if (rec.get("ready") or {}).get("until_exit") and not rec.get("ended"):
            rec["ended"] = now
        return dict(ln, ended=rec.get("ended"))
    ln = experiment.change(put)
    if not ln:
        return
    if ln.get("ended"):   # the rule "a run has ended": a Hand scores the page, or reports what the log says after an error
        experiment.queue_scoring(name, code)
    took = f_dur(now - ln["t"])
    news_add(ln.get("where") or "local", f"The start command of the experiment {name} ended after {took}" + (f" with code {code}." if code is not None else "; the Lab was not running then, so its code is not known.")
             + (" The run is recorded as ended." if ln.get("ended") else ""))
    if code not in (0, None):
        last = " ".join(read_text(experiment.run_log(name))[-600:].splitlines()[-3:])
        experiment.item_wait(experiment.item_name(name, "Start command"), "main", f"experiments/{name}/index.md", "the start command of an experiment failed",
                             f"For the Archmage: the start command of {name} ended with code {code} after {took}. The last lines of its output: {last}")


def exp_tick():
    for name, rec in experiment.load().items():
        if not isinstance(rec, dict):
            continue
        rd, ln = rec.get("ready"), rec.get("launch")
        if isinstance(rd, dict) and not rd.get("done"):
            try:   # the Judge again on a changed text, the Hand that answers a "not yet", "stuck", the approval offered or cancelled
                experiment.settle(name)
            except Exception as e:  # noqa: BLE001  the next look tries again
                print(f"rules: settle {name}: {e!r}", flush=True)
            if rd.get("argv"):
                lab_launch(name)
        if isinstance(ln, dict) and ln.get("by") == "lab" and ln.get("pid") and not ln.get("exit_t") and name not in EXP_PROCS and not pid_alive(ln["pid"]):
            exp_exited(name, None)   # started by a server before this one, and gone


def exp_returns():
    """A "return" of the Clockwright or the Vaultwarden on a running experiment is a message, and stops nothing. For
    a run expected to take under an hour it goes to the Archmage, as a turn of his chat that the Lab starts; for a
    longer one, or one whose length was not given, it waits for the owner."""
    reg = castlib.registry()
    for name, rec in experiment.load().items():
        ln = rec.get("launch") if isinstance(rec, dict) else None
        if not isinstance(ln, dict) or rec.get("scored") or (rec.get("ended") and time.time() - rec["ended"] > 3600):
            continue
        page, seen = f"experiments/{name}/index.md", {x.get("run") for x in rec.get("returns") or []}
        for who in ("speed", "resources"):
            for r in castlib.log_read(who):
                if r.get("page") != page or r.get("ruling") != "return" or not r.get("ended") or r["ended"] < ln["t"] or r.get("run") in seen:
                    continue
                who_name = (reg.get(who) or {}).get("name") or who
                save, mins = r.get("saving_min"), ln.get("minutes")
                save_w = f"about {save:g} min" if save is not None else "not given as a number; see the reason"
                report = "time.md" if who == "speed" else "resources.md"
                if rec.get("ended") and rec["ended"] <= r["ended"]:
                    action = "ended"   # the run was over when the ruling came: the reason stands on the page for the next run
                elif mins is not None and mins < 60:
                    cmd = ln.get("command") or "started by hand"
                    err = arch_start(f"The Lab started this turn by a rule; the owner did not write it.\n\n{who_name} returns the running experiment {name} ({LABREL}/pages/{page}).\n\n"
                                     f"Reason: {r.get('reason') or 'none given'}\n\nEstimated saving: {save_w}.\n\n"
                                     f"The run was launched at {f_when(ln['t'])}" + (f" on {ln['where']}" if ln.get("where") else "") + f" and is expected to take {mins:g} min, so the decision is yours. "
                                     f"Start command: {cmd}. The report is {LABREL}/pages/experiments/{name}/{report}, if it is written.\n\n"
                                     f"No reviewer and no rule stops a job. If you agree, send a Hand to stop the job, make the fix, and launch it again with "
                                     f"`python3 {LABREL}/tools/experiment.py relaunch {name}` (the bars and the approval stay). If you do not agree, say why in one sentence.", rule=RULE_RETURN)
                    if err:
                        continue   # he is in a turn: the next look tries again
                    action = "archmage"
                else:
                    action = "owner"
                    experiment.item_wait(experiment.item_name(name, "Returned"), who, page, RULE_RETURN,
                                         f"Needs you: {who_name} returns the running experiment {name}. {r.get('reason') or ''} Estimated saving: {save_w}. The run is "
                                         + (f"expected to take {mins:g} min" if mins is not None else "of a length that was not given") + ", so stopping it and launching it again is your decision.")

                def put(d, r=r, action=action):
                    d[name].setdefault("returns", []).append(dict(run=r.get("run"), who=who, t=time.time(), action=action))
                experiment.change(put)
                seen.add(r.get("run"))


# ------------------------------------------------------------------ experiments: the header of an experiment page
RULING_CLS = {"fine": "good", "may launch": "good", "flag": "warn", "not yet": "warn", "return": "bad"}
REPORTS = {("speed", "running"): ("time.md", "Report on time"), ("resources", "running"): ("resources.md", "Report on resources"),
           ("referee", "after"): ("protocol.md", "Report"), ("audit", "after"): ("audit.md", "Report")}


def origin_html(r):
    """Who started a run and why, in words."""
    by, why = r.get("sent_by"), E(str(r.get("because") or ""))
    if by == "rule":
        return f"rule: <b>{why or 'not named'}</b>"
    if by == "archmage":
        return "sent by the Archmage" + (f": {why}" if why else "")
    if by == "you":
        return "you asked for it"
    return ""


def exp_time(t):
    return f_when(t)


def exp_running():
    """The experiments recorded as running, with the time each is expected to end (for "next ends" in the bar): the
    Clockwright's estimate when he has recorded one for this run, else the length given at the launch."""
    out = []
    for name, rec in experiment.load().items():
        ln = rec.get("launch") if isinstance(rec, dict) else None
        if ln and not rec.get("ended"):
            est = rec.get("estimate") or {}
            ends = est["ends"] if est.get("ends") and (est.get("t") or 0) >= ln["t"] else ln["t"] + ln["minutes"] * 60 if ln.get("minutes") else None
            out.append(dict(name=name, page=f"/experiments/{name}/index.md", started=ln.get("t"), where=ln.get("where"), ends=ends, estimated=bool(est.get("ends") and (est.get("t") or 0) >= ln["t"])))
    return out


def flag_html(f, pending):
    """One flag that applies to the page, as a box: what it is, how it was found, what it would save, and how it stands."""
    if f.get("state") == "fixed":
        cls, word = "", pill_raw("good", "fixed") + (" " + E(f.get("reason") or ""))
    elif f.get("put_off_here"):
        cls, word = "", pill_raw("warn", "not now") + " " + E(f["put_off_here"].get("reason") or "")
    elif f["blocks"]:
        cls, word = " hold", pill_raw("bad", "holds the launch" if pending else "was open at the launch")
    elif f.get("how") in ("imports", "unknown"):
        return (f'<div class="exp-flag"><div><b>Flag <a href="{E(cards.page_url(f["family"]))}">{E(f["id"])}</a></b> {pill_raw("", "listed, holds nothing")}</div>'
                f'<div class="muted">{E((f.get("why") or "")[:1].upper() + (f.get("why") or "")[1:])}. {E(f.get("what") or "")[:200]}</div></div>')
    else:
        cls, word = "", pill_raw("warn", "open") + " under 10 minutes, so it does not hold the launch"
    return (f'<div class="exp-flag{cls}"><div><b>Flag <a href="{E(cards.page_url(f["family"]))}">{E(f["id"])}</a></b> {word}</div><div>{E(f.get("what") or "")}</div>'
            f'<div class="muted">Found {"in the code" if f.get("how") == "code" else "by a model that read the script"}: {E(f.get("why") or "")}. It would save about {f["saving"]:.0f} min on this run.</div></div>')


# The top of an experiment page, built from data: one meta line (question, date, machine, length), a badge with how far
# it got, what a person must act on, and one block "Steps and reviews": four stages across (Plan, Run, Write-up, Check),
# each with a dot and a short note, and under each stage the reviews made in it, as tags named by what was checked. A
# tag opens its finding under the block.
SR_STAGES = (("plan", "Plan"), ("run", "Run"), ("write", "Write-up"), ("check", "Check"))
# the reviews of an experiment: (reviewer, moment, stage, name in the block by what was checked, who checked it when it
# is not the reviewer's own name). These names are for this block only; lists, cards and settings keep their own.
SR_REVIEWS = (("referee", "before", "plan", "Bars and setup", ""), ("speed", "running", "run", "Time", ""),
              ("resources", "running", "run", "Computing", ""), ("referee", "after", "write", "Bars followed", "the Judge again"),
              ("editor", "after", "write", "Text", ""), ("proof", "after", "write", "Formulas", ""),
              ("audit", "after", "check", "Numbers traced", ""), ("skeptic", "after", "check", "Second opinion", ""))
# a reviewer the list above does not hold, if the records name one on an experiment page: its stage and plain name
SR_OTHER = {"viewer": ("write", "Figures"), "citations": ("write", "Citations"), "maintainability": ("check", "Code"), "steward": ("check", "Open items")}
SR_NOT_YET = {("referee", "before"): "No ruling yet.", ("referee", "after"): "The protocol has not been checked yet.", ("audit", "after"): "Not yet audited.",
              ("speed", "running"): "Not looked at.", ("resources", "running"): "Not looked at."}
XT_NUMW = {"no": 0, "none": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
# "Six bars: 4 hold (K, G1, G3, G4), 2 fail (G2, G5), none not decidable." in the Scored section
XT_SUM = re.compile(r"(?im)^\W*(\w+) bars?: (\w+) holds?\b[^\n]*?\b(\w+) fails?\b(?:[^\n]*?\b(\w+) (?:not decidable|undecidable))?")
# "- **G1 (the edges ...): holds.**", "- **K (consistency)**: holds.", "- **P1 holds.**", "- **B1** (...): **fails**."
XT_BUL = re.compile(r"^- \*\*([A-Z][A-Za-z0-9-]*)(?: \([^*]*?\))?:?(?: (holds|fails)[.:]?)?\*\*(?: \([^*]*?\))?:?\s*(?:\*\*)?(?:(holds|fails)(?=[.:;,*]))?", re.M)
XT_BARID = re.compile(r"^- \*\*([A-Z][A-Za-z0-9-]*)\b", re.M)


def bars_count(text):
    """(bars that held, bars in all) as the Scored section of the page states them, or None when it cannot be read
    without guessing. Read from a summary line ("Six bars: 4 hold ..., 2 fail ...") whose parts add up, or else from
    one bullet per bar with a single verdict, holds or fails, whose names are exactly those of the Bars section."""
    sc = experiment.section(text or "", "Scored") or ""
    if not sc.strip():
        return None
    num = lambda w: int(w) if w.isdigit() else XT_NUMW.get(w.lower())  # noqa: E731
    m = XT_SUM.search(sc)
    if m:
        tot, held, failed, nd = num(m.group(1)), num(m.group(2)), num(m.group(3)), num(m.group(4)) if m.group(4) else 0
        return (held, tot) if None not in (tot, held, failed, nd) and held + failed + nd == tot else None
    got = {}
    for m in XT_BUL.finditer(sc):
        v = m.group(2) or m.group(3)
        if not v or (m.group(2) and m.group(3)) or m.group(1) in got:
            return None
        got[m.group(1)] = v
    if not got or set(got) != set(XT_BARID.findall(experiment.section(text, "Bars") or "")):
        return None
    return sum(v == "holds" for v in got.values()), len(got)


def first_sentence_md(path):
    """The first sentence of a Markdown report: past its title, with the marks of emphasis and links taken out."""
    text = read_text(path) or ""
    for para in re.split(r"\n\s*\n", text):
        p = para.strip()
        if not p or p.startswith(("#", "|", "```", "<")):
            continue
        p = re.sub(r"\*\*Ruling:[^*]*\*\*\s*", "", p)
        p = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", p)
        p = re.sub(r"[*_`]+", "", p).replace("\n", " ").strip()
        if p:
            m = re.match(r"(.+?[.!?])(\s|$)", p)
            return m.group(1) if m else p
    return ""


def xt_path(name):
    """The line above the title of an experiment page: where it belongs, read as a path. The investigation's square
    and name; when the experiment sits on the investigation's map, the round (or lane), linked to that place on the
    investigation's page, and the chip's label (the first chip by map order); at the right end the previous and the
    next experiment in map order. A page under no investigation says so, with a link to the list of such pages."""
    X = exp_index()
    e = X.get(name)
    if not e:
        return ""
    d = lines.load()
    L, hue = {x["id"]: x for x in d["lines"]}, q_hue(d)
    main, also, prop = placed(e)
    open_ = '<nav class="xt-path" aria-label="Where this experiment belongs">'
    if main not in L:
        if e["line_row"]:
            return open_ + f'<span class="xp-inv">{E(e["line_row"])}</span> <span class="xt-tag warn">no investigation of this name</span></nav>'
        return open_ + '<a class="xp-none" href="/line/#not-in-one">Not in an investigation yet</a></nav>'
    x = L[main]
    sep = '<span class="xp-sep" aria-hidden="true">›</span>'
    tag = ("suggested" if x["state"] == "proposed" else "closed" if x["state"] == "closed" else "not yet confirmed" if prop else "")
    sug = lambda lid: " proposed" if L[lid]["state"] == "proposed" else ""   # noqa: E731  a suggested one: hollow square, as in the panel
    o = [f'<span class="xp-step"><a class="qlink xp-inv{sug(main)}" href="/line/{E(main)}" style="--qh: var(--q{hue[main]})" title="The investigation this experiment belongs to">{E(x["title"])}</a>'
         + (f' <span class="xt-tag">{tag}</span>' if tag else "") + "</span>"]
    places = [(n, p) for n, p in inv_map_places(main) if n in X]
    idx = {n: i for i, (n, _) in enumerate(places)}
    if name in idx:
        p = places[idx[name]][1]
        o.append(f'<span class="xp-step">{sep}<a href="/line/{E(main)}#{E(p["anchor"])}" title="This place on the investigation\'s map">{E(p["step"])}</a></span>')
        o.append(f'<span class="xp-step">{sep}<span class="xp-chip">{E(p["chip"])}</span></span>')
    if also in L and also != main:
        o.append(f'<span class="xp-step xp-also">also <a class="qlink{sug(also)}" href="/line/{E(also)}" style="--qh: var(--q{hue[also]})">{E(L[also]["title"])}</a></span>')
    if name in idx and len(places) > 1:
        i = idx[name]

        def arrow(j, word, sym):
            if not 0 <= j < len(places):
                return f'<span class="xp-a off" aria-hidden="true">{sym}</span>'
            n, p = places[j]
            return f'<a class="xp-a" data-noaud href="{E(X[n]["url"])}" title="{word} on the map: {E(p["chip"])} · {E(X[n]["title"])}" aria-label="{word} on the map: {E(p["chip"])}">{sym}</a>'
        o.append(f'<span class="xp-nav">{arrow(i - 1, "Previous", "←")}{arrow(i + 1, "Next", "→")}</span>')
    return open_ + "".join(o) + "</nav>"


XT_PATH = re.compile(r'<nav class="xt-path"[^>]*>.*?</nav>', re.S)


def sr_the(name):
    """A character's name as it is said inside a sentence: "the Judge"."""
    return "the " + name[4:] if name.startswith("The ") else name


def sr_key(name):
    """The key of a tag, from its name: "Numbers traced" -> numbers-traced (also what ?review= takes)."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


SR_LEVEL_MARK = {"fine": "good", "next": "next", "result": "warn"}   # the level of an owner note: the color of its tag


def sr_level(r, on, word):
    """(mark, tag text) of a review that has a note for the owner: by its level; a return, or the Judge's "not yet",
    keeps its strong color and its word."""
    if r.get("ruling") == "return":
        return "bad", "returned"
    if r.get("ruling") == "not yet":
        return "warn", "not yet"
    return SR_LEVEL_MARK[on["level"]], ownernote.LEVELS[on["level"]]


# a check that can still be asked for after its moment has passed: the owner's button sends the reviewer through the
# existing route (the Summon of a character: the Archmage sends it). The checks of a running run, and the Judge's
# look before a launch, cannot be made once the moment is over.
SR_AGAIN = {("referee", "after"): "Check the experiment page {page} against the bars as they were approved, as your brief describes for the check after scoring",
            ("audit", "after"): "Audit the experiment page {page} as your brief describes",
            ("editor", "after"): "Check the text of the Reading section of the experiment page {page} as your brief describes",
            ("proof", "after"): "Check the equations and symbols of the experiment page {page} as your brief describes",
            ("skeptic", "after"): "Test the main conclusion of the experiment page {page} as your brief describes"}
SR_TOO_LATE = {"before": "This check can no longer be made: the run has started.", "running": "This check can no longer be made: the run has ended.", "after": ""}


def sr_past(st, moment, text):
    """Has the experiment gone past the step that this kind of check belongs to?"""
    ran = bool(st["launch"] and not st["pending"]) or bool(st["older"] and (experiment.section(text, "Results") or experiment.section(text, "Scored")))
    scored = bool(st["scored"] or st["scored_on_page"])
    return {"before": ran or bool(st["older"]), "running": bool(st["ended"]) or scored or (bool(st["older"]) and ran), "after": scored}[moment]


def sr_summon(who, moment, name, c):
    """The owner's "send the reviewer" button: the character and the text the Summon form sends."""
    page = f"{LABREL}/pages/experiments/{name}/index.md"
    return dict(who=who, text=SR_AGAIN[(who, moment)].format(page=page) + f". Name the page with --page experiments/{name} when you start and when you end.")


def sr_reviews(name, st, reg):
    """The reviews of one experiment page, as tags of the block: a dict each with its stage, key, name, who checked,
    mark (good, warn, bad, now, info, none), the verdict word, the finding in full and the link to the report."""
    ln, pending, older = st["launch"], st["pending"], st["older"]
    expected_pairs = {(w, m) for w, m, _ in experiment.EXPECTED}
    waiting = [i for i in rules.load() if i.get("status") == "waiting" and i.get("page") == st["page"]]
    tags, text = [], read_text(os.path.join(PAGES, st["page"])) or ""

    def finding_of(r, url):
        return re.sub(r"\s+", " ", str(r.get("reason") or "")).strip() or (first_sentence_md(os.path.join(PAGES, url.lstrip("/"))) if url and url.endswith(".md") else "")

    for who, moment, stage, label, by in SR_REVIEWS:
        c = reg.get(who)
        if not c:
            continue
        mine = [r for r in st["reviews"] if r.get("who") == who]
        expected = (who, moment) in expected_pairs
        if who == "referee":
            before = lambda r: r.get("ruling") in experiment.BEFORE or (not r.get("ruling") and (r.get("because") == experiment.RULE_BEFORE or not (ln and (r.get("started") or 0) >= ln["t"])))  # noqa: E731
            mine = [r for r in mine if before(r) == (moment == "before")]
        elif expected and ln:   # of this run
            mine = [r for r in mine if (r.get("started") or 0) >= ln["t"] - 5] or ([] if moment == "running" else mine)
        r = mine[-1] if mine else None
        if r and r.get("ended") and not r.get("ruling"):   # a run that ended without a ruling does not hide the ruling before it
            r = next((x for x in reversed(mine) if x.get("ruling")), r)
        rep = REPORTS.get((who, moment))
        rep_url = f"/experiments/{name}/{rep[0]}" if rep and os.path.exists(os.path.join(PAGES, "experiments", name, rep[0])) else None
        link = str((r or {}).get("link") or "")
        url = link if link.startswith("/") else rep_url
        mark = word = finding = on = again = None
        past, can = sr_past(st, moment, text), SR_AGAIN.get((who, moment))
        if who == "skeptic" and not r:
            du = duelist_reports([name])
            if du:
                url, mark, word = du[0][0], "info", "report"
                finding = re.sub(r"\s+", " ", str(du[0][2] or "")).strip() or first_sentence_md(os.path.join(PAGES, url.lstrip("/")))
        waits = next((i for i in waiting if i.get("who") == who), None) if expected and (r is None or r.get("ended")) else None
        if waits and (r is None or (r.get("ended") or 0) < (waits.get("queued") or 0)):
            late = (waits.get("not_before") or 0) > time.time()
            mark, word, finding = "notyet", "queued", ("Starts about " + exp_time(waits["not_before"]) if late else "Waits for a free place") + "."
        elif r is None and mark is None:
            if past and not (who == "proof" and not re.search(r"\\\(|\$\$|\\\[", text)):   # a page without formulas has nothing for the Arithmancer
                mark, word = "never", "never checked"
                finding = f"{sr_the(c['name'])[:1].upper() + sr_the(c['name'])[1:]} never looked at this page." + ("" if can else " " + SR_TOO_LATE[moment])
                again = sr_summon(who, moment, name, c) if can else None
            elif expected and not past:
                mark, word, finding = "notyet", "not yet", SR_NOT_YET.get((who, moment), "Not yet.")
            else:
                continue
        elif r is not None:
            if not r.get("ended"):
                mark, word, finding = "notyet", "running", f"Running since {exp_time(r.get('started'))}."
            elif not r.get("ruling"):   # failed, ran out of time, or ended without a ruling, and no earlier run ruled
                why = " ".join(str(r.get("result") or r.get("note") or "it ended without a ruling").split())
                mark, word = "failed", "review failed"
                finding = f"It {'ran out of time' if r.get('status') == 'ran out of time' else 'failed'} on {eu_when(r.get('ended'))}: {why[:1].lower() + why[1:]}" + ("" if why.endswith(".") else ".") + ("" if can else " " + SR_TOO_LATE[moment])
                url = f"/cast/{who}#run-{r.get('run')}"
                again = sr_summon(who, moment, name, c) if can else None
            else:
                mark, word = {"good": "good", "warn": "warn", "bad": "bad"}.get(RULING_CLS.get(r["ruling"], "mid"), "info"), r["ruling"]
                if st["stale"] and moment == "before" and r is st["judge"] and not ln:
                    word += ", older text"
                finding = finding_of(r, url)
                on = ownernote.of(r, STATE)
                if on:
                    mark, word = sr_level(r, on, word)
                    if st["stale"] and moment == "before" and r is st["judge"] and not ln:
                        word += ", older text"
        tags.append(dict(stage=stage, key=sr_key(label), name=label, by=by or sr_the(c["name"]), mark=mark, word=word, finding=finding or "", url=url, on=on, again=again,
                         title=finding if mark in ("notyet", "never", "failed") else f"{label}, by {by or sr_the(c['name'])}: {word}"))

    # a reviewer the list does not hold: in the stage where it happened, by its plain name
    known = {w for w, *_ in SR_REVIEWS}
    last = {}
    for r in st["reviews"]:
        if r.get("who") not in known and r.get("who") in reg:
            last[r["who"]] = r
    for who, r in last.items():
        c = reg[who]
        stage, label = SR_OTHER.get(who, (None, sr_the(c["name"])[4:] if c["name"].startswith("The ") else c["name"]))
        if stage is None:
            t = r.get("started") or 0
            stage = "plan" if not ln or t < ln["t"] else "run" if not st["ended"] or t < st["ended"] else "check"
        link = str(r.get("link") or "")
        url = link if link.startswith("/") else None
        on = None
        if not r.get("ended"):
            mark, word, finding = "notyet", "running", f"Running since {exp_time(r.get('started'))}."
        elif not r.get("ruling") and r.get("status") != "done":
            why = " ".join(str(r.get("result") or "it ended without a ruling").split())
            mark, word, finding, url = "failed", "review failed", f"It failed on {eu_when(r.get('ended'))}: {why[:1].lower() + why[1:]}", f"/cast/{who}#run-{r.get('run')}"
        else:
            mark = {"good": "good", "warn": "warn", "bad": "bad"}.get(RULING_CLS.get(r.get("ruling") or "", ""), "info")
            word, finding = r.get("ruling") or "no ruling", finding_of(r, url)
            on = ownernote.of(r, STATE)
            if on:
                mark, word = sr_level(r, on, word)
        tags.append(dict(stage=stage, key=sr_key(label), name=label, by=sr_the(c["name"]), mark=mark, word=word, finding=finding or "", url=url, on=on,
                         title=f"{label}, by {sr_the(c['name'])}: {word}"))

    # the open flags on the card of the family of scripts: notes the reviewers left on the shared code
    open_f = [f for f in st["flags"] if f.get("state") == "open" and not f.get("put_off_here") and not (f["blocks"] and pending)]
    off_f = [f for f in st["flags"] if f.get("state") != "open" or f.get("put_off_here")]
    if open_f or off_f:
        fam = st["family"]
        url = cards.page_url(fam) if fam else None
        finding = (f"{len(open_f)} open on the card of this family, none holds the launch" if open_f else "None open") + (f"; {len(off_f)} put off or fixed" if off_f else "") + "."
        on = sr_flags_note(open_f, off_f)
        tags.append(dict(stage="check", key="open-flags", name="Open flags", by="reviewers' notes on the shared code", mark=SR_LEVEL_MARK[on["level"]],
                         word=ownernote.LEVELS[on["level"]], finding=finding, url=url, title="Open flags: what could make runs of this family faster", card=True, on=on,
                         items=[sr_flag_title(f) for f in open_f]))
    return tags


# ---- card flags that cost runs (experiment.flag_histories): their history where a note names them, the owner's decision
FLAG_H = {"t": 0, "d": {}}


def flag_hist():
    """The history of every flag, at most 15 s old."""
    if time.time() - FLAG_H["t"] > 15:
        try:
            FLAG_H.update(t=time.time(), d=experiment.flag_histories())
        except Exception:  # noqa: BLE001  a broken record must not break a page
            FLAG_H["t"] = time.time()
    return FLAG_H["d"]


def flag_plain(f):
    """What a flag is, in one plain sentence when the reviewer gave one, else the first clause of what he wrote."""
    return f.get("plain") or sr_flag_title(f)


def flag_track(fid, name=None):
    """One muted line on a flag a note names: how long it is open, how many runs named it, what it cost so far. A fixed
    flag says when it was fixed; one put off for this page says why."""
    f, h = cards.flag(fid), flag_hist().get(fid)
    if not f or not h:
        return None
    if f.get("state") == "fixed":
        return "Fixed " + eu_date(f.get("t_fixed"), year=False) if f.get("t_fixed") else "Fixed"
    po = cards.put_off_for(f, name) if name else None
    if po:
        return "Put off for this run: " + re.split(r"[;:]\s|\.\s", " ".join(str(po.get("reason") or "").split()), maxsplit=1)[0].rstrip(".")
    n, parts = len(h["runs"]), ["Tracked", "open since " + eu_date(h["since"], year=False)]
    if f.get("state") == "to fix":
        parts.append("you asked for it to be fixed before the next run")
    parts.append(("named by at least " if h["unsure"] else "named by ") + (f"{n} later run" + ("s" if n != 1 else "") if n else "no later run yet"))
    if h["per"]:
        parts.append(f"about {h['per']:g} min per run")
    if h["lost"]:
        parts.append(f"about {h['lost']:g} min so far")
    if h["fix"]:
        parts.append(f"the fix about {h['fix']:g} min")
    return " · ".join(parts)


FLAG_RAISED = os.path.join(STATE, "flag_raised.json")   # when each flag was first raised to the owner, by the key of its item


def flag_needs():
    """Items for the list "needs you": each flag the rule raises (experiment.flag_histories: due). The time of an item
    is when it was first raised, not when the runs were, so that a new item is not filed among the old ones."""
    out = []
    try:
        seen = json.load(open(FLAG_RAISED, encoding="utf-8"))
    except (OSError, ValueError):
        seen = {}
    new = False
    for h in flag_hist().values():
        if not h["due"]:
            continue
        f = cards.flag(h["id"]) or {}
        n, lost = h["runs_since_decision"], h["lost_since_decision"]
        what = (f"{flag_plain(f).rstrip('.…')}: about {lost:g} min lost over {n} runs" + (f", against about {h['fix']:g} min to fix it." if h["fix"] else "; no estimate of the fix's cost."))
        out.append(dict(key=f"fl|{h['id']}|{n}", who=f.get("by") if f.get("by") in ("speed", "resources") else "speed",
                        title="A slow step has cost more than its fix" if h["fix"] else "A slow step keeps costing runs", what=what,
                        t=seen.get(f"fl|{h['id']}|{n}"), link=f"/flag/{h['id']}", level="warn", open=f"page:/flag/{h['id']}"))
        if out[-1]["t"] is None:
            out[-1]["t"] = seen[out[-1]["key"]] = time.time()
            new = True
    if new:
        castlib.write_atomic(FLAG_RAISED, json.dumps(seen, indent=1) + "\n")
    return out


def flag_page(fid):
    """The page of one flag (/flag/<id>): what it is, its history, and the owner's two buttons."""
    f, h = cards.flag(fid), flag_hist().get(fid)
    if not f or not h:
        return None
    rows = "".join(f'<tr><td class="num">{E(eu_date(t, year=False))}</td><td><a href="/experiments/{E(n)}/index.md">{E(n)}</a></td>'
                   f'<td class="num">about {h["per"]:g} min</td></tr>' for n, t in h["runs"])
    n = len(h["runs"])
    hist = (f'<p>Recorded {E(eu_when(h["since"]))} by {E(sr_the((castlib.registry().get(f.get("by")) or {}).get("name") or f.get("by") or "a reviewer"))}. '
            + (f"Since then, {n} run{'s' if n != 1 else ''} of these scripts named it in their time or resources review" if n else "No later run has named it yet")
            + (f", each losing about {h['per']:g} min: about {h['lost']:g} min in all." if n and h["lost"] is not None else ".")
            + (f" The review of {', '.join(h['unsure'])} also names it although it was put off for that page, so the count is not certain and no sum is given." if h["unsure"] else "")
            + (f" Fixing it is estimated at about {h['fix']:g} min." if h["fix"] else " No estimate of what the fix costs was given.") + "</p>"
            + (f'<table class="card-t"><tr><th>Launched</th><th>Experiment</th><th>Lost</th></tr>{rows}</table>' if rows else ""))
    decs = "".join(f'<li>{E(eu_when(d.get("t")))}: {"you asked for it to be fixed before the next run" if d.get("what") == "fix" else "you put it off"}'
                   + (f" ({E(d['reason'])})" if d.get("reason") else "") + (f'; open item <a href="/open-items.md">{E(d["item"])}</a>' if d.get("item") else "") + "</li>" for d in f.get("decisions") or [])
    state = {"open": "Open", "fixed": "Fixed " + (eu_when(f.get("t_fixed")) if f.get("t_fixed") else ""), "to fix": "To be fixed before the next run", "not now": "Put off"}.get(f.get("state"), f.get("state") or "")
    if f.get("state") == "open":
        tok = approve_token("flag:" + fid)
        decide = (f'<section class="nc-decide fl-decide" id="decide" data-flag="{E(fid)}" data-token="{E(tok)}"><h2>Your decision</h2>'
                  '<div class="cform-f"><button type="button" data-act="fix">Fix before the next run</button></div>'
                  '<p class="small muted">The next launch of these scripts then waits until the flag is marked fixed, unless it is launched with a stated reason; an open item asks an agent to fix it.</p>'
                  '<div class="cform-f"><input type="text" id="fl-reason" placeholder="Why it can wait" aria-label="Why it can wait"><button type="button" data-act="putoff">Put off</button>'
                  '<span class="form-msg muted small"></span></div>'
                  '<p class="small muted">Put off: it stays open and is raised again only by runs after today.</p></section>')
    else:
        decide = ""
    body = (f'<h1>{E(flag_plain(f))}</h1><p class="muted small">Flag {E(fid)} on the card <a href="{E(cards.page_url(f["family"]))}#flag-{E(fid)}">{E(f["family"])}</a> · {E(state)}</p>'
            f'<h2>What the reviewer wrote</h2><p>{E(f.get("what") or "")}</p><h2>History</h2>{hist}' + (f"<h2>Decisions</h2><ul>{decs}</ul>" if decs else "") + decide)
    return shell(f"Flag {fid}", "", body)


def flag_post(handler, fid, act, q):
    """The owner's two buttons on a flag's page. Refused unless it is the owner's own click with the page's token."""
    err = owner_refusal(handler)
    if err:
        return dict(error=err)
    got = APPROVE_TOKENS.pop(q.get("token"), None) if isinstance(q.get("token"), str) and q.get("token") else None
    if not got or got[0] != "flag:" + fid or time.time() - got[1] > 86400:
        return dict(error="Refused: the request does not carry the token of the page as it was shown in a browser. Load the page again and press the button.")
    f = cards.flag(fid)
    if not f or f.get("state") != "open":
        return dict(error="This flag is not open, so there is nothing to decide.")
    reason = " ".join(str(q.get("reason") or "").split())[:500]
    if act == "fix":
        item = chat.item_add(f"Fix flag {fid} ({flag_plain(f).rstrip('.…')}) before the next run of the scripts of the family {f['family']}; the owner asked for it on its page.",
                             f"[the page of the flag](/flag/{fid}), from the owner's button", f"Fix it, then mark it fixed: python3 {LABREL}/tools/experiment.py flag {fid} fixed \"<what was changed>\"")
        cards.flag_decide(fid, "fix", reason, item=item)
    elif act == "putoff":
        if not reason:
            return dict(error="Say in a few words why it can wait.")
        cards.flag_decide(fid, "put off", reason)
    else:
        return dict(error="No such action.")
    FLAG_H["t"] = 0
    return dict(ok=True)


SR_NUMW = ("No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten")


def sr_flag_title(f):
    """A flag as one short line: the first clause of what it says, at most 14 words."""
    t = re.split(r"(?<=[a-z0-9)])[.:;](?:\s|$)", " ".join(str(f.get("what") or f.get("id") or "").split()), maxsplit=1)[0]
    w = t.split()
    return " ".join(w[:14]) + ("…" if len(w) > 14 else "")


def sr_flags_note(open_f, off_f):
    """The note of the cell "Open flags", composed from the flags: they are notes on how to make the runs of a family of
    scripts faster or lighter, so none bears on a result."""
    n = len(open_f)
    nw = (SR_NUMW[n] if n < len(SR_NUMW) else str(n))
    if not n:
        k = len(off_f)
        return dict(verdict="No notes open on the shared code.", level="fine", todo="Nothing.",
                    effect=f"{SR_NUMW[k] if k < len(SR_NUMW) else k} put off or fixed; they are about speed, not about the numbers of this result.")
    kinds = sorted({"running time" if f.get("by") == "speed" else "computing resources" if f.get("by") == "resources" else "speed" for f in open_f})
    return dict(verdict=f"{nw} note{'s' if n > 1 else ''} open on the shared code.", level="next",
                effect=f"{'They are' if n > 1 else 'It is'} about {' and '.join(kinds)}, not about the numbers; this result is not affected.",
                todo="Fix or put off before the next run of these scripts.")


SR_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December")


def sr_forced(t):
    """The reason given for a launch without approval, said to the owner: its first clause, dates as 28.11.2026, and
    "the owner ... their" as "you ... your"."""
    t = re.split(r";\s", " ".join(str(t).split()), maxsplit=1)[0].strip().rstrip(".")
    t = re.sub(r"\b(\d{1,2}) (" + "|".join(SR_MONTHS) + r") (\d{4})\b", lambda m: f"{int(m.group(1))}.{SR_MONTHS.index(m.group(2)) + 1}.{m.group(3)}", eu_text(t))
    if re.match(r"(?i)the owner\b", t):
        t = re.sub(r"(?i)^the owner (\w+)", r"you \1", t)
        t = re.sub(r"\btheir\b", "your", re.sub(r"\bthey are\b", "you are", t))
    return t[:1].upper() + t[1:]


def sr_missing(m):
    """What was missing at a launch, said to the owner."""
    m = str(m).split(";  python3")[0].strip()
    if m.startswith("the owner has not approved the bars and the setup"):
        return "your approval of the bars and the setup" + ("; you had not seen them" if "not been seen" in m else "")
    return eu_text(m)


def exp_header(name):
    """The top of an experiment page: (the header under the title, the run record for the end of the page)."""
    st, reg = experiment.status(name), castlib.registry()
    ln, j, seen, rd, pending = st["launch"], st["judge"], st["seen"], st["ready"] or {}, st["pending"]
    live = bool(ln and not st["ended"] and not pending)
    scored = bool(st["scored"] or st["scored_on_page"])
    older = st["older"]
    text = read_text(os.path.join(PAGES, st["page"])) or ""
    record, act = [], []   # lines of the run record; notes a person acts on
    aud = st["audit"]
    cnt = bars_count(text) if scored else None
    end = None
    if live:
        end = (st["estimate"] or {}).get("ends") if st["estimate"] and (st["estimate"].get("t") or 0) >= ln["t"] else (ln["t"] + ln["minutes"] * 60 if ln.get("minutes") else None)
    tags = sr_reviews(name, st, reg)
    sline = experiment.state_line(st)

    # ---- the four stages: (state, note, title); state is good, warn, bad, now, todo (not reached) or na (older than the records)
    na = "Not recorded: this page is older than the reviews and the record of runs."
    S, why, why_note = {}, "", None
    was = seen if pending else (ln or {}).get("seen") or seen
    if older:
        S["plan"] = ("na", "Older than the records", na)
    elif not st["bars"]:
        S["plan"] = ("now", "Being written", "The page has no Bars section yet.")
    elif ln and not pending:
        if st["bars_changed"]:
            S["plan"] = ("warn", "Bars changed after launch", "The Bars section is not the text this run was launched on.")
        elif ln.get("forced") and not was:
            S["plan"] = ("warn", "Launched without your approval", "Launched without your approval; the reason given is shown under the block.")
            why = ("Reason given: " + ln["forced"].strip().rstrip(".") + "." + (" Missing at the launch: " + "; ".join(ln.get("missing") or []) + "." if ln.get("missing") else ""))
            why_note = dict(verdict="Launched without your approval.", effect="Reason given: " + sr_forced(ln["forced"]) + ".",
                            todo=("Missing at the launch: " + "; ".join(sr_missing(m) for m in ln.get("missing") or []) + ".") if ln.get("missing") else "Nothing.")
        elif was:
            S["plan"] = ("good", f"Seen by you {eu_date(was.get('t'), year=False)}", f"You approved the bars and the setup on {eu_when(was.get('t'))}"
                         + ("." if was.get("own") else f", on the page {was['of']}, which this one repeats."))
        else:
            S["plan"] = ("good", f"Launched {eu_date(ln['t'], year=False)}", "Launched; no approval of yours is recorded for it.")
    elif st["stuck"]:
        S["plan"] = ("warn", "Stuck", st["stuck"]["text"])
    elif j and j["ruling"] == "not yet" and st["judge_here"]:
        S["plan"] = ("warn", "Judge: not yet", sline[:1].upper() + sline[1:] + ". " + "; ".join(st["blocking"] or [j.get("reason") or ""]))
    elif not st["judge_ok"]:
        S["plan"] = ("now", "Waiting for the Judge",
                     ("He ruled on an older text of the Bars or the Setup; a new ruling is needed." if j else "He has not ruled on the bars and the setup yet.")
                     + (" Your approval is asked for after his ruling." if st["needs_approval"] else ""))
    elif st["needs_approval"]:
        S["plan"] = ("now", "Waiting for your approval", "The Judge ruled “may launch”; the launch waits for your approval of the bars and the cost.")
    else:
        S["plan"] = ("good", "Ready to launch", "The Judge ruled “may launch”" + (f" and you approved the bars and the cost on {eu_when(was.get('t'))}." if was else ".")
                     + (f" The cost went down since ({', '.join(seen['lowered'])}); your approval still covers it." if seen and seen.get("lowered") else ""))
    holds = experiment.to_fix(st) if not older else []
    if holds:   # the owner asked for a flag of these scripts to be fixed before the next run
        S["plan"] = ("warn", "Waits for a fix you asked for", "You asked for " + "; ".join(flag_plain(f).rstrip(".…") for f in holds) + " to be fixed before the next run of these scripts.")
    if older:
        S["run"] = ("na", "Ran before the records" if scored or experiment.section(text, "Results") else "Older than the records", na)
    elif live:
        S["run"] = ("now", f"Running, ends about {exp_time(end)}" if end else "Running", f"Running since {eu_when(ln['t'])}" + (f" on {ln['where']}" if ln.get("where") else "") + ".")
    elif ln and not pending:
        took = f"{f_dur(st['ended'] - ln['t'])}" + (f" on {ln['where']}" if ln.get("where") else "") if st["ended"] else ""
        if st["returned"]:
            r = st["returned"][-1]
            S["run"] = ("bad", f"Returned by {sr_the((reg.get(r['who']) or {}).get('name') or r['who'])}", r.get("reason") or "")
        elif st.get("stopped"):
            S["run"] = ("warn", "Stopped" + (f" after {took}" if took else ""), str(st["stopped"]))
        elif ln.get("exit") not in (0, None):
            S["run"] = ("warn", f"Failed, exit code {ln['exit']}", f"The start command ended {eu_when(ln.get('exit_t'))} with code {ln['exit']}.")
        else:
            S["run"] = ("good", took or "Ran", f"Launched {eu_when(ln['t'])}" + (f", ended {eu_when(st['ended'])}" if st["ended"] else "") + ".")
    else:
        S["run"] = ("todo", "Not launched", "")
    if scored:
        S["write"] = ("good", f"{cnt[0]} of {cnt[1]} bars held" if cnt else "Scored", f"Scored on {eu_when(st['scored'])}." if st["scored"] else "Scored on the page.")
    elif older:
        S["write"] = ("na", "Not scored on the page", na)
    elif ln and st["ended"] and not pending:
        S["write"] = (("todo", f"Attempt {st['attempt']} ended", f"Attempt {st['attempt']} ended {eu_when(st['ended'])}; further attempts were declared possible, so the page is scored after the last one.")
                      if (st.get("attempts") or {}).get("open") else ("warn", "Not yet scored", f"The run ended {eu_when(st['ended'])}; the page is not yet scored against its bars."))
    else:
        S["write"] = ("todo", "Not yet scored", "")
    if older:
        S["check"] = ("na", "Older than the records", na)
    elif aud:
        aon = ownernote.of(aud, STATE)
        if aon and aud["ruling"] != "return":   # by the level of the Tracker's note
            S["check"] = {"fine": ("good", "Nothing found"), "next": ("good", "Sound; notes for next time"), "result": ("warn", "Touches the result")}[aon["level"]] + (aon["verdict"],)
        else:
            S["check"] = (("good", "Nothing found") if aud["ruling"] == "fine" else ("bad", "Returned") if aud["ruling"] == "return" else ("warn", "Problems found")) + (aud.get("reason") or "",)
    elif any(t["key"] == "numbers-traced" and t["mark"] == "notyet" and t["word"] in ("running", "queued") for t in tags):
        S["check"] = ("now", "Being checked", "The Tracker is tracing the numbers of the page.")
    elif any(t["key"] == "numbers-traced" and t["mark"] == "failed" for t in tags):
        S["check"] = ("bad", "Audit failed", "The Tracker's run on this page failed, and no later run succeeded.")
    elif any(t["key"] == "numbers-traced" and t["mark"] == "never" for t in tags):   # past its step, and never made: not the look of a step not reached
        S["check"] = ("na", "Never checked", "The page is scored, and the Tracker never looked at it.")
    else:
        S["check"] = ("todo", "Not yet checked", "")

    # ---- the badge: the one line of state (experiment.state_line), the same words as on the front page and in `status`
    cap = lambda t: t[:1].upper() + t[1:]  # noqa: E731
    if older:
        badge = ("todo", "Ran, not scored on the page", "") if not scored else ("scored", "Scored", f"{cnt[0]} of {cnt[1]} bars held" if cnt else "")
    elif sline.startswith("stuck: "):
        badge = ("stuck", "Stuck", "")
        act.append(f'<p class="exp-note warn"><b>{E(sline[len("stuck: "):])}</b> No Hand answers the Judge any more; this needs you.</p>')
    elif sline == "scored":
        badge = ("scored", "Scored", f"{cnt[0]} of {cnt[1]} bars held" if cnt else "")
    else:
        badge = ({"waiting for your approval": "need", "ended, being scored": "ran", "starting": "now"}.get(sline, "now" if sline.startswith("running") else "ready" if pending else "todo"), cap(sline), "")
    if sline == "being prepared" and not pending:
        badge = ("todo", "Being prepared", "bars written" if st["bars"] else "")
    badge_h = (f'<span class="xt-badge {badge[0]}"><i></i><b>{E(badge[1])}</b>' + (f'<span class="xt-out">{E(badge[2])}</span>' if badge[2] else "") + "</span>")

    # ---- what a person acts on, in full, between the badge and the block
    if pending:
        # the Judge's "not yet" and the approval are shown in their own boxes, with the badge: not repeated here
        miss = [m for m in experiment.missing(st)[0] if not m.startswith(("the open flag", "the owner has not approved", "the latest ruling of the Judge is \"not yet\""))]
        if miss:
            act.append(f'<p class="exp-note {"warn" if ln else "act"}">A launch waits for: ' + E("; ".join(m.split(";  python3")[0] for m in miss)) + ".</p>")
    elif st["bars"] and not ln and not older:
        if not st["setup"]:
            act.append('<p class="exp-note warn">The page has no Setup section; a launch needs one.</p>')
        elif st["setup_lacks"]:
            act.append(f'<p class="exp-note warn">{E("The Setup section does not name: " + ", ".join(st["setup_lacks"]) + ".")}</p>')

    # ---- the run record, at the end of the page
    if st["command"]:
        by_lab = bool(ln and ln.get("by") == "lab" and not pending)
        record.append(("cmd", ("Start command, started by the Lab: " if by_lab else "Start command, stored: ") + f"<code>{E(st['command'])}</code>"
                       + (" The Lab starts it when nothing is missing." if pending else "") + (" It was not shown to you, because this page repeats an approved one." if pending and seen and not seen.get("own") else "")))
    elif pending:
        record.append(("", "Declared ready without a start command: the run is started by hand."))
    if st["request"]:
        record.append(("warn", pill_raw("warn", "asks for more than the card says") + " " + E("; ".join(st["request"]) + ".")
                       + (f' <a href="{E(cards.page_url(st["family"]))}">The card</a>.' if st["family"] else "") + " This does not hold the launch."))
    if rd and st["reading"] and st["reading"].startswith(("left out", "the reading check")):
        record.append(("warn", E("Looking for flags by reading the script: " + st["reading"] + ". Flags were looked for in the code only.")))
    for i, h in enumerate(st.get("earlier") or [], 1):   # the earlier attempts of the same page, each with its outcome
        hl = h["launch"]
        bad = hl.get("exit") not in (0, None) or h.get("stopped")
        record.append(("warn" if bad else "", E(f"Attempt {i}: launched {eu_when(hl['t'])}" + (f" on {hl['where']}" if hl.get("where") else "")
                                               + (f", ended {eu_when(h['ended'])}, after {f_dur(h['ended'] - hl['t'])}" if h.get("ended") else ", end not recorded")
                                               + (f"; the start command ended with code {hl['exit']}" if hl.get("exit") not in (0, None) else "") + (f"; {h['stopped']}" if h.get("stopped") else "")
                                               + ("; scored" if h.get("scored") else "; not scored") + ".")))
    at = st.get("attempts") or {}
    if at.get("open"):
        record.append(("warn", E(f"Further attempts were declared possible on {eu_when(at['t'])}: the end of a run is not scored until the last attempt is named "
                                 f"(experiment.py complete {name}).")))
    if ln:
        lend = ln["t"] + ln["minutes"] * 60 if ln.get("minutes") else None
        est = st["estimate"] if st["estimate"] and st["estimate"].get("t", 0) >= ln["t"] else None
        t = (f"Attempt {st['attempt']}: launched " if st.get("earlier") else "Launched ") + f"{eu_when(ln['t'])}" + (f" on {ln['where']}" if ln.get("where") else "") + (f", job {ln['job']}" if ln.get("job") else "") + (f", by {'the Lab' if ln.get('by') == 'lab' else 'hand'}" if ln.get("by") else "")
        if st["ended"]:
            t += f"; ended {eu_when(st['ended'])}, after {f_dur(st['ended'] - ln['t'])}" + (f" (expected {f_dur(ln['minutes'] * 60)})" if ln.get("minutes") else "") + (f"; {st['stopped']}" if st.get("stopped") else "")
        elif lend:
            t += f"; expected to take {f_dur(ln['minutes'] * 60)}, until about {exp_time(lend)}"
        t = E(t)
        if est and not st["ended"]:
            who = (reg.get(est.get("by")) or {}).get("name")
            t += f"; <b>{E(who) if who else 'the estimate'}{' estimates' if who else ''} the end at {exp_time(est['ends'])}</b>"
        t += "." + (f" Scored {eu_when(st['scored'])}." if st["scored"] else "") + (f" It is a {E(ln['note'])}." if ln.get("note") else "")
        if ln.get("exit_t") and not (st["ended"] and abs(st["ended"] - ln["exit_t"]) < 2):
            t += f" The start command ended {eu_when(ln['exit_t'])}" + (f" with code {ln['exit']}" if ln.get("exit") is not None else "") + "."
        record.append(("", t))
        rw = experiment.record_words(ln.get("record"))
        if rw:
            record.append(("", f'<a href="/launch/{E(name)}">{E(rw[:1].upper() + rw[1:])}</a>.' + (" " + pill_raw("warn", "uncommitted changes") if (ln.get("record") or {}).get("changed") else "")))
        if ln.get("forced"):
            record.append(("warn", pill_raw("warn", "launched without approval") + " " + E(f"Reason given: {ln['forced']}. Missing at the launch: {'; '.join(ln.get('missing') or [])}.")))
    if st["family"]:
        record.append(("", f'Family of similar scripts: <a href="{E(cards.page_url(st["family"]))}">{E(st["family"])}</a>.'))
    shown_f = [f for f in st["flags"] if pending or f["blocks"] or f.get("put_off_here")]
    flags_up = "".join(flag_html(f, pending) for f in shown_f if f["blocks"] and pending)
    flags_rec = "".join(flag_html(f, pending) for f in shown_f if not (f["blocks"] and pending))

    # ---- a returned run, a ruling that holds the launch, and the approval: in full, as before
    back = ""
    for r in st["returned"]:
        c = reg.get(r["who"]) or {}
        actn = next((x.get("action") for x in reversed((experiment.load().get(name) or {}).get("returns") or []) if x.get("run") == r.get("run")), None)
        what = {"archmage": "The Archmage was told and decides; no job was stopped by this.", "owner": "It waits for you: the run is long, so stopping it is your decision.",
                "ended": "The run had ended by then; the reason stands for the next run."}.get(actn, "The Lab is passing it on.")
        back += (f'<div class="exp-back"><h3>Returned by {E(c.get("name") or r["who"])}</h3><p>{E(r.get("reason") or "")}</p>'
                 + (f'<p>Estimated saving: about {r["saving_min"]:g} min.</p>' if r.get("saving_min") is not None else "") + f'<p class="muted small">{what}</p></div>')
    cards_up = []
    for r in st["reviews"]:
        if r is j and r.get("ended") and r.get("ruling") in ("not yet", "return") and (pending or not ln) and not (pending and st["judge_here"]):   # a "not yet" on the page as it is now: shown in full below, with its blocking points
            c = reg.get(r["who"]) or {}
            o = origin_html(r)
            cards_up.append(f'<div class="rev">{pic(c.get("portrait") or r["who"], 36, "alt=\"\"")}<div><b><a href="/cast/{r["who"]}">{E(c.get("name") or r["who"])}</a></b><div class="v">{pill_raw(RULING_CLS.get(r["ruling"], "mid"), r["ruling"])}</div>'
                            f'<div class="why">may it launch?{" · " + o if o else ""}</div>' + (f'<div class="muted">{E(r["reason"])}</div>' if r.get("reason") else "") + "</div></div>")
    ask = ""
    cost = st["cost"]
    cw = experiment.cost_words(cost)
    cost_h = f'<h4>Cost</h4><p class="exp-cost">{E(cw[:1].upper() + cw[1:])}.</p>'
    if st["offer"]:
        md = lambda t: with_math(t, lambda x: markdown.markdown(x, extensions=["tables", "fenced_code"]))  # noqa: E731  formulas kept for KaTeX, as in the page
        if st["differs"] is None:
            shown = ('<p>This is a new experiment, and you have not seen its bars. The Judge ruled “may launch”; a launch waits for you.</p><h4>Bars</h4><div class="exp-shown">' + md(st["bars_text"]) + "</div>"
                     + cost_h + '<h4>Setup</h4><div class="exp-shown">' + (md(st["setup_text"]) if st["setup"] else '<p class="muted">The page has no Setup section yet.</p>') + "</div>")
        else:
            ls = st["last_seen"]
            lead = (f'It repeats <a href="/experiments/{E(ls["of"])}/index.md">{E(ls["of"])}</a>, which you approved on {E(experiment.day(ls["t"]))}, with these changes'
                    if ls["of"] != name else f"The bars or the cost changed since you approved them on {E(experiment.day(ls['t']))}")
            shown = f'<p>{lead}. Old value, then new value:</p><ul class="exp-diff">' + "".join(f"<li>{E(x)}</li>" for x in st["differs"]) + "</ul>" + cost_h
        if pending and st["command"]:
            shown += (f'<h4>Start command</h4><pre class="exp-cmd">{E(st["command"])}</pre><p class="small">Pressing the button lets the Lab run this command, exactly as written, from the top of the project. '
                      "The Judge has ruled “may launch”, so it starts at once unless an open flag holds it.</p>")
        ask = (f'<div class="exp-ask"><h3>Needs your approval</h3>{shown}<div class="cform-f"><button type="button" id="exp-approve" data-name="{E(name)}" data-bars="{E(st["marks"]["bars_hash"] or "")}" '
               f'data-cost="{E(st["marks"]["cost_hash"] or "")}" data-token="{E(approve_token(name))}">{"I approve the bars and the cost: start it" if pending and st["command"] else "I approve the bars and the cost: it may launch"}</button><span class="form-msg muted small"></span></div>'
               '<p class="muted small">You approve the bars and the cost, once. A change to a bar, a higher cost or another machine or partition cancels it, and the page then shows what changed; a cost that only goes down (fewer cores, less memory, a shorter time limit) keeps it. '
               'Other corrections of the Setup need a new ruling of the Judge, not a new approval.</p></div>')
    elif st["needs_approval"] and st["differs"] and st["last_seen"] and st["last_seen"]["of"] == name and pending:
        ls = st["last_seen"]
        ask = (f'<div class="exp-judge block"><h3>Your approval of {E(experiment.day(ls["t"]))} was cancelled</h3><p>A bar or the cost changed since. Old value, then new value:</p>'
               '<ul class="exp-diff">' + "".join(f"<li>{E(x)}</li>" for x in st["differs"]) + "</ul><p class=\"muted small\">You are asked again once the Judge has ruled “may launch” on the new text.</p></div>")
    # ---- the Judge before a launch: his blocking points, and his notes to fix, which do not block
    judge_h = ""
    if pending and j and st["judge_here"] and j["ruling"] == "not yet":
        judge_h += (f'<div class="exp-judge block"><h3>The Judge ruled “not yet” ({E(eu_when(j.get("ended")))})</h3><ul>' + "".join(f"<li>{E(x)}</li>" for x in st["blocking"] or [j.get("reason") or ""]) + "</ul>"
                    + ('<p class="muted small">Stuck: no further round is started today.</p></div>' if st["stuck"] or sline.startswith("stuck") else
                       f'<p class="muted small">{E(cap(sline))}. The Hand fixes these against the records; it changes no bar, may only lower the cost, and you are asked only if it gets stuck.</p></div>'))
    if st["judge_notes"]:
        judge_h += ('<div class="exp-judge notes"><h3>Notes from the Judge, to fix</h3><ul>' + "".join(f"<li>{E(x['text'])}</li>" for x in st["judge_notes"]) + "</ul>"
                    + '<p class="muted small">' + ("They do not hold the launch. The Tracker checks after the run that each was fixed." if pending or not ln else "Given before the run; they did not hold the launch. The Tracker checks after the run that each was fixed.") + "</p></div>")

    # ---- the block: four stages, the reviews of each, the opened finding under them
    if why:
        tags.append(dict(stage="plan", key="why", name="The launch", by="the record of the launch", mark="warn", word="no approval",
                         finding=why, url="#run-record", note=True, on=why_note))
    order = [t for k, _ in SR_STAGES for t in tags if t["stage"] == k]
    aud_tag = next((t for t in tags if t["key"] == "numbers-traced"), None)
    open_k = next((t["key"] for t in order if t["mark"] in ("bad", "failed")), "") or next((t["key"] for t in order if (t.get("on") or {}).get("level") == "result" and not t.get("note")), "")
    if not open_k and aud and aud["ruling"] != "fine" and aud_tag and not aud_tag.get("on"):   # an audit without a note: as before
        open_k = "numbers-traced"

    def tag_h(t):
        return (f'<button type="button" class="sr-t {t["mark"]}{" lv" if t.get("on") else ""}" data-k="{E(t["key"])}" aria-expanded="{"true" if t["key"] == open_k else "false"}" '
                f'aria-controls="sr-f-{E(t["key"])}" title="{E(t["title"])}"><i class="sr-m" aria-hidden="true"></i><span>{E(t["name"])}</span></button>')

    def find_h(t):
        more = ("Read the card →" if t.get("card") else "Run record →" if t.get("note") else "The failed run →" if t["mark"] == "failed" else "Read the review →")
        on = t.get("on")
        if on:
            todo = on["todo"].strip()
            none = todo.lower().rstrip(".") == "nothing"
            items = "".join(f"<li>{E(x)}</li>" for x in t.get("items") or [])
            fl = on.get("flag")
            track = "".join(f'<p class="sr-tr"><a href="/flag/{E(x)}">{E(w)}</a></p>' for x in ([fl] if isinstance(fl, str) else fl or []) for w in [flag_track(x, name)] if w)
            body = (f'<p class="sr-vd">{E(on["verdict"])}</p><p class="sr-ef">{E(on["effect"])}</p>' + (f'<ul class="sr-items">{items}</ul>' if items else "")
                    + (f'<p class="sr-td{" none" if none else ""}">' + ("Left to do: nothing" if none else
                       E(todo) if todo.startswith("Missing at the launch") else "Left to do: " + E(todo[:1].lower() + todo[1:] if not re.match(r"[A-Z]{2}|I\b", todo) else todo)) + "</p>") + track)
        else:
            body = f'<p>{E(t["finding"])}</p>'
        if t.get("again"):
            g = t["again"]
            body += (f'<div class="sr-go"><button type="button" data-who="{E(g["who"])}" data-text="{E(g["text"])}">{"Run again" if t["mark"] == "failed" else "Send the reviewer"}</button>'
                     '<span class="form-msg muted small">The Archmage sends him.</span></div>')
        return (f'<div class="sr-f {t["mark"]}{" lv" if on else ""}" id="sr-f-{E(t["key"])}" data-k="{E(t["key"])}"{"" if t["key"] == open_k else " hidden"}>'
                f'<div class="sr-fh"><span class="sr-fn"><b>{E(t["name"])}</b><span class="sr-by"> · {E(t["by"])}</span></span><span class="vh">: </span><span class="sr-v">{E(t["word"])}</span></div>'
                + body + (f'<a href="{E(t["url"])}">{more}</a>' if t["url"] else "") + "</div>")

    cells = []
    for k, label in SR_STAGES:
        cls, note, title = S[k]
        if k == "plan" and why:
            note_h = (f'<button type="button" class="sr-note sr-why" data-k="why" aria-expanded="{"true" if open_k == "why" else "false"}" aria-controls="sr-f-why">'
                      f'{E(note)}<span class="sr-wm">why ▸</span></button>')
        else:
            note_h = f'<span class="sr-note">{E(note)}</span>'
        mine = "".join(tag_h(t) for t in tags if t["stage"] == k and not t.get("note"))
        cells.append(f'<div class="sr-st"><div class="sr-h {cls}"' + (f' title="{E(title)}"' if title else "") + f'><div class="sr-hr"><i class="sr-dot" aria-hidden="true"></i>'
                     f'<span class="sr-n">{E(label)}</span></div>{note_h}</div>' + (f'<div class="sr-b">{mine or "<span class=sr-empty>–</span>"}</div>' if tags else "") + "</div>")
    legend = ('<p class="sr-lg" aria-hidden="true"><span><i class="good"></i>fine</span><span><i class="next"></i>for next time</span>'
              '<span><i class="warn"></i>touches the result</span><span><i class="notyet"></i>not yet</span>'
              '<span><i class="never"></i>never checked</span><span><i class="failed"></i>review failed</span></p>') if tags else ""
    block = (f'<div class="sr"><div class="sr-cap">Steps and reviews</div><div class="sr-grid{"" if tags else " bare"}">{"".join(cells)}</div>{legend}'
             + ("".join(find_h(t) for t in tags) if tags else '<p class="sr-none">' + ("No reviews: this page is older than the reviews and the record of runs." if older
                                                                                     else "No reviews yet: they start when the bars are written.") + "</p>") + "</div>")

    # ---- the parts put together
    when_t = (ln or {}).get("t") or rd.get("t")
    date = eu_date(when_t) if when_t else eu_date(name[:10]) if re.match(r"\d{4}-\d\d-\d\d", name) else ""
    where = (ln or {}).get("where") or rd.get("where")
    if ln and st["ended"] and not pending:
        dur = f"ran {f_dur(st['ended'] - ln['t'])}"
    elif live:
        dur = f"running for {f_dur(time.time() - ln['t'])}" + (f" of about {f_dur(ln['minutes'] * 60)}" if ln.get("minutes") else "")
    elif rd.get("minutes") and pending:
        dur = f"expected {f_dur(rd['minutes'] * 60)}"
    else:
        dur = ""
    bits = [x for x in (E(date), (f'on {E(where)}' if where else ""), E(dur)) if x]   # the investigation is on the line above the title (xt_path)
    meta = '<div class="xt-meta">' + "".join(f"<span>{b}</span>" for b in bits) + "</div>"
    head = (f'<section class="exp-head xt" data-exp="{E(name)}">{meta}<!--xt-prov--><div class="xt-row">{badge_h}</div>'
            + "".join(act) + flags_up + back + judge_h + ask + (f'<div class="reviews">{"".join(cards_up)}</div>' if cards_up else "") + block + "</section>")
    rec = "".join(f'<p class="exp-note {cls}">{h}</p>' for cls, h in record) + flags_rec
    return head, rec


XT_PROV = re.compile(r'<p>\s*<(strong|em)>\s*(Prepared|Ran|Run|Moved|Written|Declared|Launched)\b.*?</p>\s*', re.S)
XT_NOT_LAUNCHED = re.compile(r"\s*(?<=[>.]|\s)[^.<>]*\bnot (?:yet )?launched\b[^.<>]*\.?", re.I)   # "Declared ready, not launched."
XT_WORDS = re.compile(r'(?:<h3[^>]*>\s*Words used on this page\.?\s*</h3>|<p>\s*Words used on this page\.?\s*</p>)\s*(?=<ul>)')


def close_of(html_, i, tag):
    """The index just past the tag that closes the one opened at i (nested ones counted)."""
    depth, pat = 0, re.compile(rf"<(/?){tag}\b[^>]*>")
    for m in pat.finditer(html_, i):
        depth += -1 if m.group(1) else 1
        if depth == 0:
            return m.end()
    return len(html_)


def xt_question(body):
    """The Question section as the opening of the page: wrapped, so that it can be styled, with its list of words used
    folded under one closed line."""
    m = re.search(r'<h2 id="question">', body)
    if not m:
        return body
    nxt = body.find("<h2", m.end())
    nxt = len(body) if nxt < 0 else nxt
    sec = body[m.start():nxt]
    w = XT_WORDS.search(sec)
    if w:
        end = close_of(sec, w.end(), "ul")
        lst = sec[w.end():end]
        depth = n = 0
        for x in re.finditer(r"<(/?)(ul|ol|li)\b", lst):   # the items of the list itself, not of lists inside it
            if x.group(2) != "li":
                depth += -1 if x.group(1) else 1
            elif not x.group(1) and depth == 1:
                n += 1
        sec = sec[:w.start()] + f'<details class="xt-words"><summary>Words used on this page ({n})</summary>{lst}</details>' + sec[end:]
    return body[:m.start()] + f'<section class="exp-q">{sec}</section>' + body[nxt:]


def exp_page(rel, body, out=None):
    """The rendered page of an experiment with its header placed under the title, the Question as its opening and the
    run record at its end (or in its Record section). out, if given, receives an entry for the list "On this page"."""
    name = experiment.name_of(rel.replace(os.sep, "/"))
    if not name:
        return body
    head, rec = exp_header(name)
    top, h2, rest = body.partition("<h2")
    top = LINE_ROW.sub("", top)   # the Line: and Also: rows are shown in the header, as links
    prov = ""
    after = top.split("</h1>", 1)
    if len(after) == 2:
        m = XT_PROV.match(after[1].lstrip())
        if m:
            prov = '<p class="xt-prov">' + m.group(0).strip()[3:]
            after[1] = after[1].lstrip()[m.end():]
            st = experiment.status(name)
            if st["launch"] and not st["pending"]:   # the records say it ran: a "not launched" of the page text is out of date
                prov = XT_NOT_LAUNCHED.sub("", prov)
                if not re.sub(r"<[^>]+>|\s", "", prov):
                    prov = ""
            top = after[0] + "</h1>" + after[1]
    head = head.replace("<!--xt-prov-->", prov)
    fl = findings_web.exp_line(name)   # the findings that rest on this experiment, derived from their pages
    if fl and head.rstrip().endswith("</section>"):
        k = head.rstrip().rfind("</section>")
        head = head[:k] + fl + head[k:]
    body = xt_question(top + h2 + rest)
    body = body.replace("</h1>", "</h1>" + head, 1) if "</h1>" in body else head + body
    path = xt_path(name)
    body = re.sub(r"<h1\b", lambda m: path + m.group(0), body, count=1) if "<h1" in body else path + body
    if rec:
        box = f'<details class="exp-run xt-rr" id="run-record"><summary>Run record <span class="muted">· start command, launch and end, commit</span></summary>{rec}</details>'
        m = re.search(r'<h2 id="record">[^<]*</h2>', body)
        if m:
            body = body[:m.end()] + box + body[m.end():]
        else:
            body += box
            if out is not None:
                out.setdefault("toc", []).append(("run-record", "Run record"))
    return body


# ------------------------------------------------------------------ the short page: what the owner reads first, with the full record folded under it
# An experiment folder may hold short.md beside index.md: the owner's page, written twice, as a proposal at planning and
# as the result after scoring (pages/guide/experiments.md, "The page"). Whenever it exists, the experiment's address
# shows the header of the experiment, the short page as the body, and the full record (index.md, rendered as it always
# is) in one closed fold under it, labelled by the stage. While the page waits for approval, the approval box is moved
# under the short page and holds that fold above its controls (which are not changed), so the exact text is shown once. This is
# display only: the Bars and Setup, the approval, the scoring, the audit and the page check read index.md, never this.
SHORT_FILE = "short.md"
FULL_ID = "full-record"
FULL_LABEL = "The full record: every number, the setup and the bars as approved"
PLAN_LABEL = "The exact bars and setup you approve, and the whole plan"   # before a launch: the fold holds the text the approval is given on


def short_of(rel):
    """The short page beside an experiment's full record (pages-relative), or None."""
    name = experiment.name_of(rel.replace(os.sep, "/"))
    if not name:
        return None
    s = f"experiments/{name}/{SHORT_FILE}"
    return s if os.path.isfile(os.path.join(PAGES, s)) else None


def exp_combined(rel, srel):
    """The page at an experiment's address when it has a short page: (title, body, list "On this page"), or None
    when the full record has no header to put on top."""
    fbody, _, ftitle = render_md(rel)
    full = page_extras(rel, fbody, {})   # the full record exactly as it is shown without a short page
    i = full.find('<section class="exp-head xt"')
    if i < 0:
        return None
    j = close_of(full, i, "section")
    fh1, head, record = full[:i], full[i:j], full[j:]
    pm = XT_PATH.search(fh1)
    path, fh1 = (pm.group(0), fh1[:pm.start()] + fh1[pm.end():]) if pm else ("", fh1)   # the line above the title goes above the short page's title
    sbody, stoc, stitle = render_md(srel)
    sbody = audit_links(srel, sbody)
    m = re.match(r"\s*<h1[^>]*>.*?</h1>", sbody, re.S)
    sh1, sbody = (m.group(0), sbody[m.end():]) if m else (f"<h1>{E(ftitle)}</h1>", sbody)
    top, h2, rest = sbody.partition("<h2")
    sbody = LINE_ROW.sub("", top) + h2 + rest   # a Line: row is shown in the header already
    # its links to the full record stay on this page: they open the fold (assets/app.js opens a fold that holds the target)
    sbody = re.sub(r'href="(?:\./)?index\.md(#[^"]*)?"', lambda x: f'href="{x.group(1) or "#" + FULL_ID}"', sbody)
    # an id the full record uses too (the list of words, a "Corrections") is renamed on the short page; the record keeps its own
    taken = set(re.findall(r'\bid="([^"]+)"', record)) | {FULL_ID}
    dup = {k for k in re.findall(r'\bid="([^"]+)"', sbody) if k in taken}
    if dup:
        sbody = re.sub(r'\b(id|href)="(#?)([^"]+)"', lambda x: f'{x.group(1)}="{x.group(2)}s-{x.group(3)}"' if x.group(3) in dup and (x.group(1) == "id" or x.group(2)) else x.group(0), sbody)
        stoc = [("s-" + k if k in dup else k, n) for k, n in stoc]
    rt, st = (re.sub(r"<[^>]+>", "", x).strip() for x in (fh1, sh1))
    es = experiment.status(experiment.name_of(rel.replace(os.sep, "/")))
    plan = not es["older"] and (not es["launch"] or es["pending"])   # not launched yet, or declared ready for a new launch
    fold = (f'<details class="xs-full{" xs-plan" if plan else ""}" id="{FULL_ID}"><summary>{E(PLAN_LABEL if plan else FULL_LABEL)}</summary><div class="xs-body words-scope">'
            + (f'<p class="xs-rt">{E(rt)}</p>' if rt and rt != st else "") + record + "</div></details>")
    a = head.find('<div class="exp-ask">')
    if a >= 0:   # waiting for the owner: the approval box goes under the short text and holds the exact text, folded, above its controls
        b = close_of(head, a, "div")
        box, head = head[a:b], head[:a] + head[b:]
        c = box.find('<div class="cform-f">')
        intro, controls = box[len('<div class="exp-ask">'):c], box[c:-len("</div>")]
        h = re.match(r"\s*<h3>.*?</h3>", intro, re.S)
        title, shown = (h.group(0), intro[h.end():]) if h else ("<h3>Needs your approval</h3>", intro)
        shown = re.sub(r'<h4>Bars</h4>.*?(?=<h4>Start command</h4>|\Z)', "", shown, flags=re.S)   # the bars and setup are in the fold, shown once
        cmd = shown.find("<h4>Start command</h4>")
        before, after = (shown[:cmd], shown[cmd:]) if cmd >= 0 else (shown, "")
        fold = (f'<div class="exp-ask xs-ask" id="approve-box">{title}<p class="xs-ask-lead">You approve the exact bars below and the cost; the text above is a summary of them. The Setup is in the same fold, for reading: the Judge has checked it.</p>'
                + before + fold + after + controls + "</div>")
        k = head.find('<span class="xt-badge need">')
        if k >= 0:   # the pill "Waiting for your approval" leads to the box
            e = close_of(head, k, "span")
            head = head[:k] + '<a class="xt-badge need" href="#approve-box">' + head[k + len('<span class="xt-badge need">'):e - len("</span>")] + "</a>" + head[e:]
    return stitle, path + sh1 + head + f'<div class="xs-short words-scope">{sbody}</div>' + fold, list(stoc) + [(FULL_ID, "The exact bars and setup" if plan else "The full record")]


# The two shapes of a short page (guide/experiments.md, "The page"), told apart by their headings: a proposal, written at
# planning ("What we will run"), and a result, written after scoring ("The answer"). For each: its sections in their
# fixed order, by a word of each heading, and its length in words.
SHORT_SHAPES = {
    "result": dict(mark="the answer", words=900, order=(("question", "the question"), ("answer", "the answer"), ("bars", "the bars"), ("what it means", "what it means"),
                                                        ("what next", "what next"), ("words used", "the words used"))),
    "proposal": dict(mark="what we will run", words=600, order=(("question", "the question"), ("what we will run", "what we will run"), ("what would count", "what would count as an answer"),
                                                                ("what each answer", "what each answer would change"), ("cost", "the cost"), ("words used", "the words used")))}
COUNT_WORDS = r"\b(?:\d+|no|none|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b"


def short_warnings(srel):
    """What a short page lacks of its fixed shape, as sentences; noticed by the page check, never counted as problems."""
    text = read_text(os.path.join(PAGES, srel))
    out, heads = [], [h.strip().lower() for h in re.findall(r"^## +(.+?)\s*$", text, re.M)]
    kind = next((k for k, v in SHORT_SHAPES.items() if any(h.startswith(v["mark"]) for h in heads)), None)
    if not kind:
        return ["neither shape: no heading starting \"The answer\" (a result) or \"What we will run\" (a proposal)"]
    shape = SHORT_SHAPES[kind]
    at = [next((i for i, h in enumerate(heads) if key in h), None) for key, _ in shape["order"]]
    miss = [name for (_, name), i in zip(shape["order"], at) if i is None]
    if miss:
        out.append(f"({kind}) no section for " + ", ".join(miss))
    found = [i for i in at if i is not None]
    if found != sorted(found):
        out.append(f"({kind}) the sections are not in the fixed order (" + ", ".join(n for _, n in shape["order"]) + ")")
    if not re.search(r"\]\((?:\./)?index\.md(?:#[^)]*)?\)", text):
        out.append(f"({kind}) no link to the full record (index.md)")
    body = text
    if kind == "proposal":   # the guide's proposal limit counts the text only: no figure captions, no list of words
        body = re.sub(r"<figure\b.*?</figure>", " ", body, flags=re.S | re.I)
        body = re.sub(r"^## +Words used\b.*?(?=^## |\Z)", "", body, flags=re.M | re.S | re.I)
    plain = re.sub(r"\]\([^)]*\)", "]", re.sub(r"<[^>]+>", " ", SNIP.sub("", body)))
    n = len(re.findall(r"[^\W_]\S*", plain))
    if n > shape["words"]:
        what = "figure captions and the list of words not counted" if kind == "proposal" else "figure captions and the list of words counted"
        out.append(f"({kind}) {n} words, more than {shape['words']} ({what})")
    m = re.search(r"^## +[^\n]*\bbars\b[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S | re.I) if kind == "result" else None
    if m:
        paras = [p.strip() for p in re.split(r"\n\s*\n", re.sub(r"<figure.*?</figure>", "", m.group(1), flags=re.S)) if p.strip()]
        last = paras[-1] if paras else ""
        if not (re.fullmatch(r"(\*|_)[^*_].*[^*_]\1\.?", last, re.S) and re.search(COUNT_WORDS, last, re.I)):
            out.append("(result) the bars section does not end with the count of the bars, in italics")
    out += short_question_warnings(text, kind)
    return out


def short_plain(md):
    """The prose of a piece of a short page without its markup: no figures, snippets, tags, emphasis or link targets."""
    t = re.sub(r"<figure\b.*?</figure>", " ", md or "", flags=re.S | re.I)
    t = re.sub(r"<[^>]+>", " ", SNIP.sub("", t))
    t = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", t)   # a link keeps its text
    t = re.sub(r"[*_`]+", "", t)
    return " ".join(t.split())


def short_question_warnings(text, kind):
    """The question and its answer on a short page (guide/experiments.md, "The page"): the title is a question, "The
    question" ends with it, and a result's answer starts with Yes, No or Not settled, not with "Yes, but" or "No, but"."""
    out = []
    h1 = re.search(r"^# +(.+?)\s*$", text, re.M)
    if not h1 or not short_plain(h1.group(1)).endswith("?"):
        out.append(f"({kind}) the title does not end with \"?\"; it should be one question in everyday words")
    q = re.search(r"^## +The question\b[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S | re.I)
    if q and not short_plain(q.group(1)).endswith("?"):
        out.append(f"({kind}) \"The question\" does not end with the question itself, with a question mark")
    a = re.search(r"^## +The answer\b[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S | re.I) if kind == "result" else None
    if a:
        lead = short_plain(a.group(1))
        if re.match(r"(?:Yes|No)\s*,?\s+but\b", lead, re.I):
            out.append("(result) \"The answer\" starts with \"Yes, but\" or \"No, but\"; if the \"but\" carries the news, the question may be the wrong one")
        elif not re.match(r"(?:Yes|No|Not settled)\b", lead):
            out.append("(result) \"The answer\" does not start with Yes, No or Not settled")
    return out


def leftover_warnings(rel):
    """What a placing step left behind on an experiment page, as sentences; noticed by the page check, never counted as
    problems: a note of the Writer on unaudited sources ("[The audit found problems in: ...]"), a paragraph of 30 words
    or more that stands twice, a sentence of 15 words or more that stands twice, and more than one Corrections heading."""
    text = re.sub(r"^(```|~~~).*?^\1", "", read_text(os.path.join(PAGES, rel)), flags=re.M | re.S)   # code is not prose
    out = []
    n = len(writelib.MARK.findall(text))
    if n:
        out.append(f"{n} leftover note{'s' if n != 1 else ''} of the Writer on unaudited sources (\u201c[The audit found problems in: \u2026]\u201d or \u201c[Not yet audited: \u2026]\u201d)")
    flat = lambda t: " ".join(writelib.strip_mark(t).split())
    paras = [flat(p) for p in re.split(r"\n[ \t]*\n", text) if p.strip() and not re.match(r"\s*(\||<|#|!\[)", p)]
    seen, twice = set(), []
    for p in paras:
        if len(p.split()) >= 30:
            (twice.append(p) if p in seen and p not in twice else seen.add(p))
    for p in twice:
        out.append(f"the same paragraph stands {paras.count(p)} times (\u201c{' '.join(p.split()[:10])} \u2026\u201d)")
    sents = [x for p in paras for x in re.split(r"(?<=[.!?])\s+(?=[A-Z*])", p.lstrip("-* ")) if len(x.split()) >= 15]
    again = [x for x in dict.fromkeys(sents) if sents.count(x) > 1 and not any(x in p for p in twice)]
    for x in again:
        out.append(f"the same sentence stands {sents.count(x)} times (\u201c{' '.join(x.split()[:10])} \u2026\u201d)")
    k = len(re.findall(r"^## +Corrections?\s*$", text, re.M))
    if k > 1:
        out.append(f"{k} headings \u201cCorrections\u201d; their entries belong under one")
    return out


# ------------------------------------------------------------------ cards, and the audit mark after a link to an experiment
A_TAG = re.compile(r'<a\b[^>]*?\bhref="([^"#?]+)[^"]*"[^>]*>.*?</a>', re.S)
EXP_LINK = re.compile(r"experiments/([^/]+)(?:/(?:index\.md)?)?")
AUDIT_MARK = {"ok": '<span class="aud ok" title="Audited by the Tracker: every number and statement was traced.">✓</span>',
              "none": '<span class="aud none" title="Scored, and the Tracker has not audited it yet.">not yet audited</span>',
              "bad": '<span class="aud bad" title="The Tracker ruled flag or return on this page.">audit found problems</span>'}


def audit_links(rel, body):
    """After each link of a page that leads to an experiment page, a small mark of where its audit stands. An
    experiment that was scored before the record of runs existed gets none."""
    marks = experiment.audit_marks()
    if not marks:
        return body
    here = os.path.dirname(rel.replace(os.sep, "/"))

    def fix(m):
        href = urllib.parse.unquote(m.group(1))
        if re.match(r"[a-z]+:", href):
            return m.group(0)
        target = href.lstrip("/") if href.startswith("/") else os.path.normpath(os.path.join(here, href)).replace(os.sep, "/")
        x = EXP_LINK.fullmatch(target)
        if not x or x.group(1) not in marks or target.rstrip("/").removesuffix("/index.md") == here or " data-noaud" in m.group(0).split(">", 1)[0]:   # data-noaud: a link that is a control (the arrows of xt_path)
            return m.group(0)
        return m.group(0) + AUDIT_MARK[marks[x.group(1)]]
    return A_TAG.sub(fix, body)


def card_page(rel, body):
    """A card with the tables the Lab adds under its text: the flags of the family, what its runs need, and its runs."""
    m = re.fullmatch(r"cards/([a-z0-9][a-z0-9_-]*)\.md", rel.replace(os.sep, "/"))
    if not m or m.group(1) not in cards.families():
        return body
    fam = m.group(1); d = cards.load(fam)
    o = ["<h2>Flags</h2>"]
    if d["flags"]:
        o.append('<table class="card-t"><tr><th>Flag</th><th>State</th><th>What, and where it was seen</th><th>How to recognize it elsewhere</th><th>Saves per run</th></tr>')
        for f in sorted(d["flags"], key=lambda f: (f.get("state") == "fixed", -(f.get("saving_min") or 0))):
            state = pill_raw({"open": "warn", "fixed": "good", "to fix": "bad"}.get(f.get("state"), "mid"), f.get("state") or "open") + (f'<div class="muted small">{E(f["reason"])}</div>' if f.get("reason") else "")
            where = (f'<div class="muted small"><code>{E(f["file"])}{"::" + E(f["function"]) if f.get("function") else ""}</code></div>' if f.get("file") else "")
            who = (castlib.registry().get(f.get("by")) or {}).get("name")
            tr = flag_track(f["id"])
            o.append(f'<tr id="flag-{E(f["id"])}"><td class="mono"><a href="/flag/{E(f["id"])}">{E(f["id"])}</a></td><td>{state}</td><td>{E(f.get("what") or "")}<div class="muted small">Seen: {E(f.get("seen") or "")}{" · " + E(who) if who else ""}</div>{where}'
                     + (f'<div class="small sr-tr">{E(tr)}</div>' if tr and f.get("state") != "fixed" else "") + '</td>'
                     f'<td>{E(f.get("recognize") or "")}</td><td class="num">{f.get("saving_min") or 0:g} min{f" ({f["share"]:.0%} of a run)" if f.get("share") else ""}</td></tr>')
        o.append("</table>")
    else:
        o.append('<p class="muted">No flags have been recorded for this family.</p>')
    n = d["needs"]
    o.append("<h2>What the runs need</h2>" + (f"<p>Ask for this next time: <b>{E(cards.needs_words(n))}</b>." + (f" {E(n['note'])}" if n.get("note") else "")
                                                + f' <span class="muted small">Recorded {f_when(n.get("t"))}{" by " + E((castlib.registry().get(n.get("by")) or {}).get("name") or "") if n.get("by") else ""}. '
                                                "A request above about twice this is shown on the experiment page.</span></p>" if cards.needs_words(n) else '<p class="muted">Not recorded yet.</p>'))
    runs = []
    for name, rec in experiment.load().items():
        if isinstance(rec, dict) and (rec.get("family") or (rec.get("ready") or {}).get("family")) == fam:
            for r in (rec.get("history") or []) + [rec]:
                if r.get("launch"):
                    runs.append((r["launch"]["t"], name, r))
    o.append("<h2>Runs</h2>")
    if runs:
        o.append('<table class="card-t"><tr><th>Launched</th><th>Experiment</th><th>Machine</th><th>Expected</th><th>Took</th></tr>')
        for t, name, r in sorted(runs, key=lambda x: -x[0]):
            ln = r["launch"]
            took = f_dur(r["ended"] - t) + (" (stopped)" if r.get("stopped") else "") if r.get("ended") else "running"
            o.append(f'<tr><td class="num">{f_when(t)}</td><td><a href="/experiments/{E(name)}/index.md">{E(name)}</a></td><td>{E(ln.get("where") or "–")}</td>'
                     f'<td class="num">{f_dur(ln["minutes"] * 60) if ln.get("minutes") else "–"}</td><td class="num">{took}</td></tr>')
        o.append("</table>")
    else:
        o.append('<p class="muted">No run of this family has been recorded.</p>')
    if d["scripts"]:
        o.append('<p class="muted small">Scripts of the family: ' + ", ".join(f"<code>{E(x)}</code>" for x in d["scripts"]) + ".</p>")
    return body + '<section class="card-auto">' + "".join(o) + "</section>"


def page_extras(rel, body, out=None):
    """What the server adds to a rendered page: the header of an experiment, the tables of a card, the audit marks.
    out, if given, receives what goes beside the page (see exp_page)."""
    return notation_web.page_extras(rel, audit_links(rel, card_page(rel, exp_page(rel, body, out))))   # the notation page: its banner and the links to its log


# ------------------------------------------------------------------ lines of inquiry: a page per line, and what the owner decides on it
LINE_ROW = re.compile(r"<p>\s*(Line|Also)\s*:.*?</p>\s*", re.S)


def line_note(name):
    """For the header of an experiment page: the line it belongs to (and its second line), or what is proposed."""
    e = exp_index().get(name)
    if not e:
        return None
    d = lines.load()
    L = {x["id"]: x for x in d["lines"]}
    hue = q_hue(d)
    link = lambda lid: f'<a class="qlink" href="/line/{E(lid)}" style="--qh: var(--q{hue[lid]})">{E(L[lid]["title"])}</a>' + (" " + pill_raw("mid", "suggested investigation") if L[lid]["state"] == "proposed" else "") + (" (closed)" if L[lid]["state"] == "closed" else "")  # noqa: E731
    parts = []
    if e["line"] in L:
        parts.append("Part of the investigation: " + link(e["line"]))
    elif e["line_row"]:
        parts.append(f"Part of the investigation: {E(e['line_row'])} " + pill_raw("warn", "no investigation of this name"))
    if e["also"] in L:
        parts.append("also " + link(e["also"]))
    prop = [(k, e[k]) for k in ("pline", "palso") if e[k] in L]
    if prop:
        parts.append("suggested for " + " and ".join(link(v) + (" as its second investigation" if k == "palso" else "") for k, v in prop) + ", not yet confirmed")
    if not parts:
        return ("", 'Not part of an investigation yet. <a href="/line/">The investigations</a>.')
    return ("", "; ".join(parts) + ".")


def findings_lead(rel):
    """The lead of a findings page: what stands under its title before the first section, as HTML."""
    text = read_text(os.path.join(PAGES, rel))
    if not text:
        return ""
    head = text.split("\n## ", 1)[0]
    head = "\n".join(ln for ln in head.splitlines() if not ln.startswith("# "))
    if not head.strip():   # no lead: the first section
        m = re.search(r"\n## [^\n]*\n(.*?)(?=\n## |\Z)", text, re.S)
        head = m.group(1) if m else ""
    paras = [p for p in re.split(r"\n\s*\n", head.strip()) if p.strip()][:3]
    html_ = with_math("\n\n".join(paras), lambda t: markdown.markdown(t, extensions=["tables"]))
    return re.sub(r'href="(?![a-z]+:|/|#)([^"]+)"', lambda m: f'href="/{os.path.normpath(os.path.join(os.path.dirname(rel), m.group(1))).replace(os.sep, "/")}"', html_)


def open_items_for(names, lid=None):
    """The open items of pages/open-items.md that belong to this line or link to one of these experiment pages: (title, text) each."""
    text = read_text(os.path.join(PAGES, "open-items.md"))
    if "```item" in text:
        out = []
        for it in chat.items(text):
            if chat.state_of(it)[0] not in ("open", "kept"):
                continue
            body = " ".join(str(it.get(k) or "") for k in ("what", "where", "next"))
            if (lid and it.get("line") == lid) or any(re.search(rf"experiments/{re.escape(n)}(?:/|\)|\b)", body) for n in names):
                out.append((first_sentence(it.get("what") or it.get("id"), 120), "Next: " + first_sentence(it.get("next") or "", 220)))
        return out
    out, cur = [], None
    for ln in text.splitlines() + [""]:
        if re.match(r"\s{0,3}(\d+[.)]|[-*])\s+", ln) and not ln.startswith("   "):
            if cur:
                out.append(cur)
            cur = [ln]
        elif cur is not None and (ln.startswith(" ") or ln.strip() and not ln.startswith("#")) and ln.strip():
            cur.append(ln)
        else:
            if cur:
                out.append(cur)
            cur = None
    found = []
    for item in out:
        body = "\n".join(item)
        if any(re.search(rf"experiments/{re.escape(n)}(?:/|\)|\b)", body) for n in names):
            t = re.search(r"\*\*(.+?)\*\*", body)
            found.append((t.group(1).rstrip(".") if t else first_sentence(re.sub(r"^\s*(\d+[.)]|[-*])\s+", "", item[0]), 120), first_sentence(re.sub(r"\*\*.+?\*\*", "", body).replace("\n", " "), 260)))
    return found


FACE18 = 'class="cface" alt=""'


def line_threads(pages):
    """The threads of the advisors that were opened from one of these pages: (advisor, thread) each, newest first."""
    out = []
    for cid in castlib.advisors():
        for t in adv_state(cid)["threads"]:
            if t.get("page") in pages:
                out.append((cid, t))
    return sorted(out, key=lambda x: -(x[1].get("updated") or 0))


# ------------------------------------------------------------------ the Library: a card per paper, and a thread with the Librarian on each note
LIBRARIAN = "citations"   # the Librarian's id in cast.json


def lib_section(text, name):
    m = re.search(rf"^## +{re.escape(name)}[ \t]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1).strip() if m else ""


def lib_names(authors):
    """'A, B and C' as written in a citation: the list of names; [] when it does not look like names."""
    parts = [p.strip() for p in re.split(r",\s*(?:and\s+)?|\s+and\s+", authors) if p.strip()]
    return parts if parts and all(len(p.split()) <= 5 and not re.search(r"\d", p) for p in parts) else []


def lib_note(rel):
    """What a card shows of one note, read from the note itself. A field that cannot be read is None, never guessed."""
    text = read_text(os.path.join(PAGES, rel))
    head = next((ln[2:].strip() for ln in text.splitlines() if ln.startswith("# ")), os.path.basename(rel)[:-3])
    hm = re.match(r"(.+?)\s+((?:19|20)\d\d):\s*(.+)", head)
    cit = " ".join(lib_section(text, "Citation").split())
    cm = re.match(r"(.+?),\s*[\"“](.+?)[\"”][.,]?\s*(.*)", cit)
    n = dict(rel=rel, url="/" + rel, key=os.path.basename(rel)[:-3], head=head, title=hm.group(3) if hm else head, year=hm.group(2) if hm else None,
             names=[], venue=None, link=None, parsed=bool(hm and cm))
    if cm:
        n["names"] = lib_names(cm.group(1))
        rest = re.sub(r"^(?:Presented at|Published in|In)\s+", "", cm.group(3).replace("*", ""))
        if rest.startswith("arXiv"):
            c = re.search(r"comment:\s*([^;)]+)", rest)
            n["venue"] = "arXiv" + (", " + c.group(1).strip() if c else "")
        else:
            v = re.split(r",\s|;\s|\s\(", rest)[0]
            v = re.sub(r"\s+\d+(?:\(\d+\))?(?::\d+[-–]\d+)?$", "", v)
            v = re.sub(r"\s+(?:19|20)\d\d$", "", v).strip(" .")
            n["venue"] = v or None
        if not n["year"]:
            y = re.search(r"\b(?:19|20)\d\d\b", cm.group(3))
            n["year"] = y.group(0) if y else None
        n["parsed"] = bool(n["names"] and n["year"])
    r = re.search(r"[Rr]ead at\s+(https?://\S+)", cit)
    d = re.search(r"\bDOI\s+(10\.\d{4,9}/[^\s,;()]+)", cit)
    n["link"] = r.group(1).rstrip(".,;)") if r else ("https://doi.org/" + d.group(1).rstrip(".")) if d else None
    does = lib_section(text, "What it does")
    b = re.search(r"^[-*]\s+(.*?)(?=^[-*]\s|\Z)", does, re.M | re.S)
    first = b.group(1) if b else re.split(r"\n\s*\n", does)[0]   # the first bullet, or the first paragraph where the note has no list
    what = clip(re.sub(r"[*`]", "", first), 160)
    k = what.rfind("\\(")
    if k >= 0 and what.find("\\)", k) < 0:   # never cut inside a formula
        what = what[:k].rstrip(" ,;:") + "…"
    n["what"] = what
    n["text"] = text
    return n


def lib_notes():
    """Every note of the Library, newest year first, then first author."""
    ns = [lib_note(u.lstrip("/")) for u, _ in section_pages("library") if u.endswith(".md") and not u.endswith("/index.md")]
    return sorted(ns, key=lambda n: (-int(n["year"] or 0), (n["names"][0].split()[-1] if n["names"] else n["head"]).lower()))


def lib_questions(notes):
    """{key of a note: [ids of questions]} from real links only: a page of a question (its findings page, its experiments)
    that links to the note, or a link (or a path in backticks) in the note to one of those pages."""
    d, X = lines.load(), exp_index()
    out = {n["key"]: [] for n in notes}
    page_q = {}
    for x in d["lines"]:
        names = [k for k, e in X.items() if x["id"] in placed(e)[:2]]
        for p in [X[k]["page"] for k in names] + ([x["findings"]] if x.get("findings") else []):
            page_q.setdefault(p, []).append(x["id"])
    for p, qs in page_q.items():
        text = read_text(os.path.join(PAGES, p))
        for n in notes:
            if re.search(rf"library/{re.escape(n['key'])}(?:\.md)?\b", text):
                out[n["key"]] += [q for q in qs if q not in out[n["key"]]]
    for n in notes:
        refs = re.findall(r"\]\(([^)\s]+)\)", n["text"]) + re.findall(r"`([^`\s]+)`", n["text"])
        for r in refs:
            r = re.sub(r"^(?:\.\./)+|^/|^(?:lab/)?pages/", "", r.split("#")[0])
            m = re.match(r"(experiments/[^/]+)", r)
            cands = ([f"{m.group(1)}/index.md"] if m else []) + [r]
            for c in cands:
                out[n["key"]] += [q for q in page_q.get(c, []) if q not in out[n["key"]]]
    return out


def lib_threads():
    """{page of a note: its thread with the Librarian}."""
    if LIBRARIAN not in castlib.advisors():
        return {}
    return {t["paper"]: t for t in adv_state(LIBRARIAN)["threads"] if t.get("paper")}


def lib_authors(names):
    return " and ".join(names) if len(names) <= 2 else ", ".join(names[:2]) + f" and {len(names) - 2} others" if len(names) > 3 else f"{names[0]}, {names[1]} and {names[2]}"


SVG_TALK = '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M2.5 3h11v7.5H7l-3 2.5v-2.5H2.5z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>'


def library_front(body):
    """The front page of the Library: a card per note, made from the notes; the hand-written index below, folded."""
    notes = lib_notes()
    qs, th = lib_questions(notes), lib_threads()
    d = lines.load()
    L, hue = {x["id"]: x for x in d["lines"]}, q_hue(d)
    cards = []
    for n in notes:
        meta = [E(lib_authors(n["names"]))] if n["names"] else []
        meta += [E(n["year"])] if n["year"] else []
        meta += [E(n["venue"])] if n["venue"] else []
        chips = "".join(f'<a class="lib-q" href="/line/{E(q)}" style="--qh: var(--q{hue[q]})" title="Investigation: {E(main_question(L[q]))}"><i></i>{E(L[q]["title"])}</a>' for q in qs.get(n["key"], []) if q in L)
        t = th.get(n["rel"])
        talk = (f'<a class="lib-talk" href="{E(n["url"])}#discuss" title="{len(t["chat"])} message{"s" if len(t["chat"]) != 1 else ""} with the Librarian on this paper">{SVG_TALK}{len(t["chat"])}</a>') if t and t["chat"] else ""
        title = E(n["title"]) if n["parsed"] else E(n["head"])
        cards.append(f'<article class="lib-card" data-t="{E((n["head"] + " " + " ".join(n["names"]) + " " + (n["venue"] or "")).lower())}">'
                     f'<h2 class="lib-t"><a href="{E(n["url"])}">{title}</a></h2>'
                     + (f'<p class="lib-by">{" · ".join(meta)}</p>' if n["parsed"] and meta else "")
                     + (f'<p class="lib-what">{E(n["what"])}</p>' if n["what"] else "")
                     + (f'<div class="lib-qs">{chips}</div>' if chips else "")
                     + f'<div class="lib-act"><a class="lib-read" href="{E(n["url"])}">Read the note</a>'
                     + (f'<a class="lib-open" href="{E(n["link"])}" target="_blank" rel="noopener">Open the paper <span aria-hidden="true">↗</span></a>' if n["link"] else "")
                     + f'{talk}</div></article>')
    # the hand-written index: its title goes, its first paragraph stays as the lead, the rest under a fold
    rest = re.sub(r"^\s*<h1[^>]*>.*?</h1>\s*", "", body, flags=re.S)
    lead = ""
    m = re.match(r"\s*(<p>.*?</p>)", rest, re.S)
    if m:
        lead, rest = m.group(1).replace("<p>", '<p class="lead">', 1), rest[m.end():]
    return (f'<h1>Library</h1>{lead}<div class="lib-bar"><input type="search" id="lib-q" placeholder="Filter by title or author" autocomplete="off" aria-label="Filter the papers by title or author">'
            f'<span class="muted small" id="lib-n">{len(notes)} paper{"s" if len(notes) != 1 else ""}</span></div>'
            f'<div class="lib-grid">{"".join(cards)}</div><p class="muted small" id="lib-none" hidden>No paper matches.</p>'
            f'<details class="lib-index"><summary>The Librarian’s index, by topic</summary><div class="lib-index-b">{rest}</div></details>')


def paper_msgs(t, busy):
    """The messages of a paper's thread, oldest first, as HTML (assets/app.js draws the same from the thread's JSON)."""
    c = castlib.registry().get(LIBRARIAN) or {}
    o = []
    for i, m in enumerate((t or {}).get("chat") or []):
        when = eu_when(m.get("t") or 0)
        if m["role"] == "you":
            o.append(f'<div class="pd-m you"><div class="pd-h"><b>You</b>{" · looked up again" if m.get("depth") == "search" else ""}<span>{E(when)}</span></div><div class="pd-b">{E(m["text"])}</div></div>')
        else:
            o.append(f'<div class="pd-m adv{" err" if m.get("error") else ""}">{pic(c.get("portrait", "librarian"), 30, FACE18)}<div><div class="pd-h"><b>{E(c.get("name", "The Librarian"))}</b><span>{E(when)}</span></div>'
                     f'<div class="pd-b prose">{adv_html(m["text"], i)}</div></div></div>')
    if busy:
        o.append(f'<div class="pd-m adv busy">{pic(c.get("portrait", "librarian"), 30, FACE18)}<div class="pd-h"><i class="ring on"></i><b>{E(c.get("name", "The Librarian"))} is reading…</b></div></div>')
    return "".join(o)


def library_discussion(rel):
    """At the end of a note: the thread with the Librarian on this paper, and the box for the owner's next message."""
    if LIBRARIAN not in castlib.advisors():
        return ""
    t = lib_threads().get(rel)
    busy = bool(t and adv_busy(t["id"]))
    log = paper_msgs(t, busy) or '<p class="muted small pd-none">No messages yet. The Librarian answers from this note and the project’s files; choose “look it up again” to let him read the paper anew.</p>'
    return (f'<section class="paper-disc" data-paper="{E(rel)}" data-thread="{E(t["id"]) if t else ""}" data-busy="{1 if busy else 0}">'
            f'<h2 id="discuss">Discuss this paper with the Librarian</h2><div class="pd-log" aria-live="polite">{log}</div>'
            f'<form class="pd-form"><textarea name="text" rows="3" placeholder="Your message to the Librarian about this paper" aria-label="Your message"></textarea>'
            f'<div class="pd-f"><span class="pd-msg small"></span><label class="small">Depth <select name="depth"><option value="shelf">from the note</option><option value="search">look it up again</option></select></label>'
            f'<button type="submit"{" disabled" if busy else ""}>Send</button></div></form></section>')


def library_extras(rel, body, toc):
    """The Library's pages: the front page made of cards; a note with its thread at the end."""
    if rel == "library/index.md":
        return library_front(body), []
    if rel.startswith("library/") and rel.count("/") == 1:
        disc = library_discussion(rel)
        return body + disc, list(toc) + ([("discuss", "Discuss this paper")] if disc else [])
    return body, toc


def duelist_reports(names):
    """The Duelist's reports that name one of these experiment pages: (link, title, result) each."""
    out, seen = [], set()
    for r in reversed(castlib.log_read("skeptic") if "skeptic" in castlib.registry() else []):
        link = str(r.get("link") or "")
        if not link.startswith("/") or link in seen or not link.endswith(".md"):
            continue
        seen.add(link)
        text = read_text(os.path.join(PAGES, link.lstrip("/")))
        if any(re.search(rf"experiments/{re.escape(n)}\b", text or "") or r.get("page") in (f"experiments/{n}/index.md", f"experiments/{n}") for n in names):
            out.append((link, title_of(os.path.join(PAGES, link.lstrip("/"))), r.get("result") or r.get("reason") or "", r.get("ended")))
    return out


# ------------------------------------------------------------------ the page of an investigation, written by hand
# An investigation (a "line" in the code) may have a page of its own, pages/investigations/<id>.md, in a fixed form
# (guide/investigations.md): a title (its name), "Last revised", then sections in this order. When the file exists,
# /line/<id> shows it, with the map drawn from its fenced `map` block, and the Lab's generated record folded under it.
INV_DIR = "investigations"
INV_ORDER = (("main question", "Main question"), ("short status", "Short status"), ("why we", "Why we are looking into this"),
             ("what is going on", "What is going on"), ("how it went", "How it went"), ("narrowing", "Narrowing down"),
             ("how to close", "What is missing, and how to close it"), ("words used", "Words used on this page"))
INV_END_HEAD = "What is missing, and how to close it"
INV_TWO_END = ("What is missing to conclude", "What you can do now")   # the end in two sections, on the morning of 1.12.2026: shown in the new layout, the check calls them outdated
INV_OLD_END = (("still open", "Still open", "still-open"), ("what next", "What next", "what-next"))   # the two last sections until 1.12.2026: still shown as before, the check calls them outdated
INV_ALIAS = {"short status": ("short status", "conclusion so far")}   # the heading the short status had until 1.12.2026
INV_MOVABLE = "how it went"   # the story in time: right after "Why …" or right before the map
INV_STATUS = ("Partly concluded", "Concluded", "Open")   # "Partly concluded" before "Concluded": the first that matches wins
INV_LIMITS = {"short status": 70, "why we": 120, "what is going on": 160, "how it went": 280, "still open": 100, "what next": 60}
INV_FIGS = {"why we": 1, "what is going on": 2}   # at most this many figures in the section
INV_TOTAL, INV_NUMBERS, INV_CAPTION = 880, 10, 25   # words between the folds (about 750), numbers in the running text, words per caption
INV_MARKS = {"x": "dead", "+": "win", "?": "open", "~": "part", ">": "plan"}
INV_MARK_TXT = {"win": "survived", "dead": "crossed out", "open": "not settled", "part": "helps in part", "plan": "next, or not looked at yet"}
_INVC = {}


def inv_rel(lid):
    rel = f"{INV_DIR}/{lid}.md"
    return rel if re.fullmatch(r"[a-z0-9-]+", lid or "") and os.path.isfile(os.path.join(PAGES, rel)) else None


def inv_read(lid):
    """The page file of an investigation, parsed (cached by its time of change), or None when there is none:
    title, revised (ISO date or None), secs [(heading, text)], sec(key) -> text of the first heading holding key."""
    rel = inv_rel(lid)
    if not rel:
        return None
    full = os.path.join(PAGES, rel)
    key = (rel, _mt(full))
    if _INVC.get(lid, (None,))[0] == key:
        return _INVC[lid][1]
    text = read_text(full)
    head, *rest = re.split(r"^## +", text, flags=re.M)
    secs = []
    for part in rest:
        h, _, body = part.partition("\n")
        secs.append((h.strip(), body.strip()))
    title = next((ln[2:].strip() for ln in head.splitlines() if ln.startswith("# ")), lid)
    rv = re.search(r"[Ll]ast revised\s+(\d{1,2})\.(\d{1,2})\.(\d{4})", head)
    inv = dict(rel=rel, text=text, title=title, revised=f"{rv.group(3)}-{int(rv.group(2)):02d}-{int(rv.group(1)):02d}" if rv else None, secs=secs)
    inv["sec"] = lambda k, secs=secs: next((b for h, b in secs if any(a in h.lower() for a in INV_ALIAS.get(k, (k,)))), None)
    mq = " ".join((inv["sec"]("main question") or "").split())
    inv["main_q"] = re.sub(r"[*_`]", "", mq)
    _INVC[lid] = (key, inv)
    return inv


def main_question(x):
    """The main question of an investigation: from its page file when it has one, else the question in lines.json."""
    inv = inv_read(x["id"])
    return (inv and inv["main_q"]) or x.get("question") or ""


def inv_map_parse(src):
    """The map block of an investigation page (form in guide/investigations.md) as a plan to draw: rounds, an optional
    split into lanes, "not on the map" lines, and what could not be read."""
    m = dict(rows=[], split=None, lanes=[], off=[], problems=[])
    cur = None
    for i, ln in enumerate(src.splitlines(), 1):
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        f = [x.strip() for x in ln.strip().split("|")]
        r = re.match(r"(\d+)\.\s+(.*)", f[0])
        if r and not ln[0].isspace():
            cur = dict(n=r.group(1), ask=r.group(2), when=f[1] if len(f) > 1 else "", chips=[])
            m["rows"].append(cur)
            continue
        r = re.match(r"split:\s*(.*)", f[0])
        if r:
            m["split"] = dict(ask=r.group(1), when=f[1] if len(f) > 1 else "")
            continue
        r = re.match(r"lane(?:\s+(solved|open))?:\s*(.*)", f[0])
        if r:
            cur = dict(kind=r.group(1) or "", name=r.group(2), chips=[])
            m["lanes"].append(cur)
            continue
        r = re.match(r"off:\s*(.*)", f[0])
        if r:
            m["off"].append((r.group(1).strip(), f[1] if len(f) > 1 else ""))
            continue
        r = re.match(r"\s+([x+?~>])\s+(.*)", ln.split("|")[0])
        if r and cur is not None:
            note, ex = (f[1] if len(f) > 1 else ""), (f[2] if len(f) > 2 else "")
            if len(f) == 2 and re.fullmatch(r"\s*\d{4}-\d\d-\d\d-[\w-]+(?:\s*,\s*\d{4}-\d\d-\d\d-[\w-]+)*\s*", note):
                note, ex = "", note   # "<label> | <folders>": the note left out
            exps = [e.strip() for e in ex.split(",") if e.strip()]
            cur["chips"].append(dict(st=INV_MARKS[r.group(1)], label=r.group(2).strip(), note=note, exps=exps))
            continue
        m["problems"].append(f"map line {i} is not in the form: {ln.strip()[:60]}")
    return m


def inv_answer(name, X):
    """One sentence on what an experiment found, for the panel under a chip: the first sentence of "The answer" of its
    short page (with the next one when the first is a bare "Yes." or "Partly."); else what state it is in."""
    e = X.get(name)
    short = os.path.join(PAGES, "experiments", name, SHORT_FILE)
    text = read_text(short) if os.path.isfile(short) else ""
    m = re.search(r"^## +The answer[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    if m:
        body = re.sub(r"<figure.*?</figure>", "", m.group(1), flags=re.S)
        s = sentences(re.sub(r"<[^>]+>", "", body))
        if s:
            return " ".join(s[:2]) if len(s[0].split()) <= 3 and len(s) > 1 else s[0]
    if e and e["state"] in ("approval", "ready", "running", "ran", "notstarted", "failed"):
        return STATE_WORDS[e["state"]].capitalize() + "."
    return first_sentence((e or {}).get("outcome") or "", 260)


def inv_md(text, rel):
    """A section of an investigation page as HTML, with its relative links made absolute. Figures are included as on
    an experiment page: a line `--8<-- "<path under pages>"` inside a <figure class="nb-fig">."""
    src = SNIP.sub(lambda m: open(in_pages(m.group(1)), encoding="utf-8").read().strip(), text or "")
    h = with_math(src, lambda t: markdown.markdown(t, extensions=["tables", "md_in_html", "attr_list"]))
    return re.sub(r'href="(?![a-z]+:|/|#)([^"]+)"', lambda m: f'href="/{os.path.normpath(os.path.join(os.path.dirname(rel), m.group(1))).replace(os.sep, "/")}"', h)


def inv_map_html(m, X):
    """The map as HTML: a row per round with its chips; a chip that rests on experiments opens a panel under its row."""
    k = [0]

    def chips(cs):
        bs, ps = [], []
        for c in cs:
            k[0] += 1
            mk = {"win": "✓", "open": "?", "plan": "→", "part": "", "dead": ""}[c["st"]]
            inner = (f'<span class="mk {c["st"]}" aria-hidden="true">{mk}</span>' if c["st"] not in ("dead",) else "") + f'<span class="ct"><span class="cl">{E(c["label"])}</span>' + (f' <small>{E(c["note"])}</small>' if c["note"] else "") + "</span>"
            sr = f'<span class="vh">{INV_MARK_TXT[c["st"]]}: </span>'
            if c["exps"]:
                pid = f"inv-p{k[0]}"
                n = len(c["exps"])
                bs.append(f'<button type="button" class="chip {c["st"]}" aria-expanded="false" aria-controls="{pid}" title="{n} experiment{"s" if n != 1 else ""}: show">{sr}{inner}<span class="cn" aria-hidden="true">{n}</span></button>')
                rows = []
                for name in c["exps"]:
                    e = X.get(name)
                    if not e:
                        rows.append(f'<li><span class="muted">{E(name)}: no such experiment</span></li>')
                        continue
                    st = "older" if e["older"] else e["state"]
                    rows.append(f'<li>{mark(st)}<div><a href="{E(e["url"])}">{E(e["title"])}</a> <span class="muted small">{E(eu_date(e["date"], year=False))}</span>'
                                f'<p>{E(inv_answer(name, X))}</p></div></li>')
                ps.append(f'<div class="inv-pan" id="{pid}" hidden><p class="inv-pan-h"><b>{E(c["label"])}</b> <span class="muted">· {INV_MARK_TXT[c["st"]]}</span></p><ul>{"".join(rows)}</ul></div>')
            else:
                bs.append(f'<span class="chip {c["st"]}">{sr}{inner}</span>')
        return f'<div class="chips">{"".join(bs)}</div>' + "".join(ps)
    o = []
    for i, r in enumerate(m["rows"]):
        if i:
            o.append('<div class="down" aria-hidden="true">↓</div>')
        o.append(f'<div class="lvl" id="round-{E(r["n"])}"><p class="ask"><span>{E(r["n"])} · {E(r["ask"])}</span>' + (f' <small>{E(r["when"])}</small>' if r["when"] else "") + f'</p>{chips(r["chips"])}</div>')
    if m["lanes"]:
        sp = m["split"] or {}
        o.append(f'<div class="down">↓' + (f' <span>{E(sp.get("ask", ""))}</span>' if sp.get("ask") else "") + (f' <small>{E(sp["when"])}</small>' if sp.get("when") else "") + "</div>")
        o.append('<div class="split">' + "".join(
            f'<div class="lane {L["kind"]}" id="lane-{i}"><h3>{E(L["name"])}' + (f' <small>{"solved" if L["kind"] == "solved" else "open"}</small>' if L["kind"] else "") + f'</h3><div class="lvl">{chips(L["chips"])}</div></div>' for i, L in enumerate(m["lanes"], 1)) + "</div>")
    legend = ('<p class="inv-legend"><span><span class="chip-s win"><span class="mk win">✓</span></span> survived</span><span><span class="chip-s dead">struck</span> crossed out</span>'
              '<span><span class="mk part"></span> helps in part</span><span><span class="mk open">?</span> not settled</span><span><span class="mk plan">→</span> next, or not looked at yet</span>'
              '<span class="muted">A chip with a number opens its experiments.</span></p>')
    return legend + f'<div class="inv-map">{"".join(o)}</div>'


def inv_map_of(inv):
    src = inv["sec"]("narrowing") or ""
    b = re.search(r"^```map[ \t]*\n(.*?)^```", src, re.M | re.S)
    return inv_map_parse(b.group(1) if b else ""), (src[:b.start()] + src[b.end():]).strip() if b else src


INV_STATUS_CLS = {"Partly concluded": "part", "Concluded": "done", "Open": "open", "Suggested": "sug", "Closed": "closed"}


def inv_status_of(inv):
    """The status word an investigation page opens its short status with ("Open", "Partly concluded", "Concluded"), or None."""
    con = inv["sec"]("short status") or ""
    return next((w for w in INV_STATUS if re.match(rf"\s*\*\*{re.escape(w)}\.?\*\*", con)), None)


def inv_status_word(x):
    """The status word of an investigation in the panel: from its page file when it has one; otherwise "Suggested"
    while it is suggested, else its state in the data ("Open" or "Closed")."""
    inv = inv_read(x["id"])
    return (inv and inv_status_of(inv)) or {"proposed": "Suggested", "closed": "Closed"}.get(x["state"], "Open")


_IVW = {}


def inv_wait_n(x, names, X):
    """How many things wait for the owner on an investigation: the rows "Also waiting for you" of its page would hold
    (inv_waiting), one more while it is still suggested, and one more when closing it is suggested. The panel asks on
    every page, so the count is kept until a page, the record of experiments or lines.json changes, and at most 10 s."""
    key = (x["id"], x["state"], bool(x.get("close_proposal")), tuple(names), exp_sig(), int(time.time() // 10))
    if _IVW.get(x["id"], (None,))[0] == key:
        return _IVW[x["id"]][1]
    try:
        n = len(inv_waiting(x, names, X, inv_read(x["id"]) or dict(revised=None)))
    except Exception:  # noqa: BLE001  a help in the panel, never a reason for a page to fail
        n = 0
    n += (x["state"] == "proposed") + bool(x.get("close_proposal"))
    _IVW[x["id"]] = (key, n)
    return n


def inv_map_places(lid):
    """Where the experiments of an investigation sit on its map, in map order (the rounds, then the lanes), each
    experiment once, at its first chip: [(folder, dict(anchor, step, chip))]. Empty when there is no page or no map."""
    inv = inv_read(lid)
    if not inv:
        return []
    m, _ = inv_map_of(inv)
    out, seen = [], set()
    groups = [(f"round-{r['n']}", f"{r['n']} · {r['ask']}", r["chips"]) for r in m["rows"]] + [(f"lane-{i}", L["name"], L["chips"]) for i, L in enumerate(m["lanes"], 1)]
    for anchor, step, chips in groups:
        for c in chips:
            for n in c["exps"]:
                if n not in seen:
                    seen.add(n)
                    out.append((n, dict(anchor=anchor, step=step, chip=c["label"])))
    return out


def inv_facts(names, X):
    """The line the app writes under the status word: how many experiments, the last scored, any not scored yet."""
    sc = [X[n]["scored"] or 0 for n in names if X[n]["scored"]]
    older = [X[n]["date"] for n in names if X[n]["older"]]
    cands = ([time.strftime("%Y-%m-%d", time.localtime(max(sc)))] if sc else []) + older
    last = max(cands) if cands else ""
    waiting = [n for n in names if X[n]["state"] in ("approval", "ready", "running", "ran", "notstarted")]
    parts = [f"{len(names)} experiment{'s' if len(names) != 1 else ''}"]
    if last:
        parts.append("the last scored " + eu_date(last))
    if waiting:
        parts.append(f"{len(waiting)} not scored yet")
    return " · ".join(parts)


# ---- the end of an investigation page, since 1.12.2026 (guide/investigations.md): one section "What is missing, and
# how to close it" with a checklist (a fenced block `checklist`) and the ways forward (a fenced block `options`). Each
# way forward is shown as a row under the checklist item it aims at; what else waits for the owner is generated under
# the checklist, with the ways forward that aim at no item and the stop option last. A way forward without an
# experiment carries the owner's button "Have this planned": it puts an open item in front of the Archmage (as the flag
# page's "Fix before the next run" does) and is kept in state/plan_requests.json, {line id: {option key: {t, title,
# item}}}, so the row says it was asked after a restart.
INV_CHECK_KINDS = ("done", "not yet", "accepted")
INV_OPT_FIELDS = {"option": "title", "recommended": "recommended", "do": "do", "closes": "closes", "cost": "cost", "if it works": "works",
                  "if not": "fails", "open": "open", "experiment": "experiment", "kind": "kind"}
INV_FIELD_WORDS, INV_OPT_MAX, INV_END_WORDS = 30, 4, 40   # words per field of an option; options at most; words of free text in the section, outside its blocks
PLAN_FILE = os.path.join(STATE, "plan_requests.json")
PLAN_LOCK = threading.Lock()


def inv_block_of(src, kind):
    """(the body of the first fenced block marked `kind`, the text around it)."""
    b = re.search(rf"^```{kind}[ \t]*\n(.*?)^```[ \t]*$", src or "", re.M | re.S)
    return (b.group(1), (src[:b.start()] + src[b.end():]).strip()) if b else ("", (src or "").strip())


def inv_check_parse(src):
    """The checklist block: one line per item, "done: …", "not yet: …" or "accepted: …" (a limit accepted for now);
    an item may end with "| <a short note>"."""
    c = dict(items=[], accepted=[], problems=[])
    for i, ln in enumerate((src or "").splitlines(), 1):
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        m = re.match(r"\s*(done|not yet|accepted)\s*:\s*(.+)", ln, re.I)
        if not m:
            c["problems"].append(f"checklist line {i} does not start with done:, not yet: or accepted: ({ln.strip()[:50]})")
            continue
        kind, (text, _, note) = m.group(1).lower(), m.group(2).partition("|")
        if kind == "accepted":
            c["accepted"].append(text.strip())
        else:
            c["items"].append(dict(done=kind == "done", text=text.strip(), note=note.strip()))
    return c


def inv_opt_key(title):
    return re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")[:60] or "option"


def inv_options_parse(src):
    """The options block: each option starts with "option: <title>"; then "field: text" lines (do, closes, cost,
    if it works, if not, recommended, open, experiment, kind); a line indented by two spaces continues the field above.
    Returns (options, problems)."""
    opts, probs, cur, last = [], [], None, None
    for i, ln in enumerate((src or "").splitlines(), 1):
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        if ln[:1] in (" ", "\t") and cur is not None and last:
            cur[last] = (cur[last] + " " + ln.strip()).strip()
            continue
        m = re.match(r"([A-Za-z ]+?)\s*:\s*(.*)", ln.strip())
        k = INV_OPT_FIELDS.get(m.group(1).lower()) if m else None
        if not k:
            probs.append(f"options line {i} is not “field: text” with a known field ({ln.strip()[:50]})")
            last = None
            continue
        if k == "title":
            cur = dict(title=m.group(2).strip())
            opts.append(cur)
        elif cur is None:
            probs.append(f"options line {i} comes before the first “option:”")
            continue
        else:
            cur[k] = m.group(2).strip()
        last = k
    for o in opts:
        o["key"], o["rec"], o["stop"] = inv_opt_key(o["title"]), "recommended" in o, (o.get("kind") or "").lower() == "stop"
    return opts, probs


def plan_load():
    try:
        d = json.load(open(PLAN_FILE, encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def inv_link_md(text, rel):
    """Markdown of one field with links (an "Open:" field) as inline HTML, its relative links made absolute."""
    h = inv_md(text, rel).strip()
    return re.sub(r"^<p>(.*)</p>$", r"\1", h, flags=re.S)


def inv_item_touches(it, names, lid):
    """Does an open item belong to this investigation: its line, a folder it names, or a folder pattern like
    experiments/2026-11-27-* that matches one?"""
    body = " ".join(str(it.get(k) or "") for k in ("what", "where", "next"))
    if it.get("line") == lid or any(re.search(rf"experiments/{re.escape(n)}\b", body) for n in names):
        return True
    return any(n.startswith(p) for p in re.findall(r"experiments/([\w-]+?)-?\*", body) for n in names)


def inv_ends(t):
    return ("about " + f_when(t)) if t else "at a time not given"


def inv_end_src(inv):
    """The end of an investigation page: (form, checklist block, options block, the free text around them, heading).
    form is "new" (one section "What is missing, and how to close it" holding both blocks, since 1.12.2026), "two"
    (the two sections of the morning of 1.12.2026, still shown in the new layout), "old" ("Still open" and "What next",
    shown as before) or None."""
    sec = inv["sec"]
    one = sec("how to close")
    if one is not None:
        ck, rest = inv_block_of(one, "checklist")
        op, rest = inv_block_of(rest, "options")
        return "new", ck, op, rest, INV_END_HEAD
    miss, can = sec("missing to conclude"), sec("what you can do")
    if miss is not None or can is not None:
        ck, r1 = inv_block_of(miss or "", "checklist")
        op, r2 = inv_block_of(can or "", "options")
        return "two", ck, op, "\n\n".join(r for r in (r1, r2) if r), INV_END_HEAD
    if any(sec(k) for k, _, _ in INV_OLD_END):
        return "old", "", "", "", ""
    return None, "", "", "", ""


def inv_waiting(x, names, X, inv):
    """"Also waiting for you": what in this investigation only the owner can move, one line each with the one place
    where it is done. Generated, never written by hand. (The controls to confirm a suggested investigation are not
    here: they stand at the top of the section.)"""
    rows, used = [], set()

    def row(text, href, label, go=False):
        used.add(href.split("#")[0])
        rows.append(f'<li class="inv-w"><span class="inv-w-t">{text}</span><span class="inv-w-a"><a class="inv-btn{" go" if go else ""}" href="{E(href)}">{E(label)}</a></span></li>')
    for n in exp_order([n for n in names if X[n]["state"] == "approval"], X):
        e = X[n]
        row(f'Waits for your approval: <b>{E(e["title"])}</b>', e["url"] + ("#approve-box" if short_of(e["page"]) else ""), "Read and approve", go=True)
    recs = experiment.load()
    unseen = [n for n in names if isinstance(recs.get(n), dict) and (recs[n].get("launch") or {}).get("t") and not (recs[n].get("launch") or {}).get("seen")]
    if unseen:
        its = [it for it in chat.items(read_text(chat.PAGE)) if chat.state_of(it)[0] in ("open", "kept") and it.get("who") == "owner"
               and re.search(r"not seen|seen by owner|without (?:the owner's )?approval|approval button|before (?:you|the owner) saw", " ".join(str(it.get(k) or "") for k in ("what", "next")), re.I) and inv_item_touches(it, unseen, x["id"])]
        if its:
            k = len(unseen)
            row(f'{k} experiment{"s" if k != 1 else ""} ran before you saw {"their" if k != 1 else "its"} tests; say whether {"each" if k != 1 else "its"} score stands',
                f"/open-items.md#{its[0]['id']}", "Look at the scores")
    fl = {}
    for n in names:
        for fid in X[n]["flags"]:
            f = cards.flag(fid)
            if f and f.get("state") == "open" and not cards.put_off_for(f, n):
                fl.setdefault(fid, f)
    if len(fl) == 1:
        fid, f = next(iter(fl.items()))
        row(f"A flag on its experiments: {E(flag_plain(f).rstrip('.…'))}", f"/flag/{fid}", "Decide")
    elif fl:
        row(f"{len(fl)} flags on its experiments", "#inv-flags", "Decide")
        used.update(f"/flag/{fid}" for fid in fl)   # the list of what needs the owner may name them again
    run = {r["name"]: r for r in exp_running()}
    for n in exp_order([n for n in names if X[n]["state"] == "running"], X):
        row(f'Running, ends {E(inv_ends((run.get(n) or {}).get("ends")))}: <b>{E(X[n]["title"])}</b>', X[n]["url"], "See the run")
    if inv["revised"]:
        for n in exp_order([n for n in names if X[n]["scored"] and time.strftime("%Y-%m-%d", time.localtime(X[n]["scored"])) > inv["revised"]], X):
            row(f'New result, not yet on this page: <b>{E(X[n]["title"])}</b>', X[n]["url"], "Read the result")
    try:   # what the Lab's list "needs you" holds for these pages and is not above (a request that waits, a flag that costs runs)
        pages = {X[n]["url"] for n in names} | {f"/flag/{fid}" for fid in fl}
        for it in needs_view():
            ln = str(it.get("link") or "").split("#")[0]
            if ln in pages and ln not in used and not str(it.get("title") or "").startswith("Approval:"):
                row(f'{E(it.get("title") or "")}: {E(it.get("what") or "")}', it["link"], "Look at it")
    except Exception:  # noqa: BLE001  the list is a help here, never a reason for the page to fail
        pass
    return rows


def inv_opt_state(name, X, inv, lid, rec=False):
    """The action of a way forward whose proposal exists: the state of its experiment in a few words, and one link."""
    e = X.get(name)
    if not e:
        return f'<span class="inv-act-st st-bad">No experiment {E(name)}</span>'
    st, url, g = e["state"], e["url"], " go" if rec else ""

    def act(cls, words, label, href=url, go=g):
        return f'<span class="inv-act-st {cls}">{words}</span><a class="inv-btn{go}" href="{E(href)}">{E(label)}</a>'
    if st == "approval":
        return act("st-need", "Proposal ready", "Read and approve", url + ("#approve-box" if short_of(e["page"]) else ""), " go")
    if st == "ready":
        return act("", "The Judge reads it first", "Read the proposal")
    if st == "notstarted":
        return act("", "A proposal is being written", "Read the draft")
    if st == "running":
        r = next((r for r in exp_running() if r["name"] == name), {})
        return act("st-run", f"Running, ends {E(inv_ends(r.get('ends')))}", "See the run")
    if st == "ran":
        return act("", "Ended, being scored", "See the run")
    if st == "failed":
        return act("st-bad", "The run failed", "Read why")
    late = inv["revised"] and e["scored"] and time.strftime("%Y-%m-%d", time.localtime(e["scored"])) > inv["revised"]
    return act("st-good", "Scored" + ("; not yet on this page" if late else ""), "Read the result")


def inv_cost_short(cost):
    """The cost in a few words, for the row: the part before the first semicolon, without its full stop."""
    return (cost or "").split(";")[0].strip().rstrip(".")


def inv_act_row(x, o, X, rel, asked, lead=""):
    """One way forward as a compact row: its title and cost, the action on the right; a click on the row (not on the
    action) opens the rest. The stop option gets the Lab's button that closes the investigation."""
    lid, key = x["id"], o["key"]
    det = []
    if o["stop"]:
        t = o["title"]
        name = "Or " + (t[0].lower() + t[1:] if len(t) > 1 and t[1].islower() else t)
        if o.get("do"):
            det.append(("", md_inline(o["do"])))
        stays = re.sub(r"^\s*none\s*:\s*", "", o.get("closes") or "", flags=re.I)
        if stays:
            stays = stays[0].upper() + stays[1:]
            det.append(("What stays open", md_inline(stays if stays.rstrip()[-1:] in ".!?" else stays + ".")))
        if x["state"] == "open":
            act = (f'<span class="cform-f"><button type="button" class="la inv-btn" data-act="close" data-token="{E(approve_token(f"line:{lid}:close"))}">Stop here</button>'
                   '<span class="form-msg muted small"></span></span>')
            det.append(("", '<span class="muted">“Stop here” closes the investigation; it moves to the closed ones, and you can open it again on this page.</span>'))
        elif x["state"] == "closed":
            act = (f'<span class="inv-act-st">Closed' + (f' {E(eu_text(x["closed"]))}' if x.get("closed") else "") + '</span>'
                   f'<span class="cform-f"><button type="button" class="la inv-btn" data-act="open" data-token="{E(approve_token(f"line:{lid}:open"))}">Open it again</button>'
                   '<span class="form-msg muted small"></span></span>')
        else:
            act = '<span class="inv-act-st">Confirm the investigation first, at the top</span>'
        cost = ""
    else:
        t = o["title"]
        name = (f'<span class="inv-act-lead">{E(lead)}</span> ' + E(t[0].lower() + t[1:] if len(t) > 1 and t[1].islower() else t)) if lead else E(t)
        cost = inv_cost_short(o.get("cost"))
        if o.get("do"):
            det.append(("What we would do", md_inline(o["do"])))
        cl = o.get("closes") or ""
        if re.match(r"\s*none\b", cl, re.I):
            det.append(("Aims at", md_inline(re.sub(r"^\s*none\s*:\s*", "", cl, flags=re.I) or "nothing on the list")))
        for k, lab in (("works", "If it works"), ("fails", "If not"), ("recommended", "Why recommended"), ("cost", "Cost")):
            if o.get(k):
                det.append((lab, md_inline(o[k])))
        g = " go" if o["rec"] else ""
        if o.get("experiment"):
            act = inv_opt_state(o["experiment"].strip(), X, inv_read(lid), lid, o["rec"])
        elif key in asked:
            r = asked[key]
            act = f'<span class="inv-act-st st-asked">Asked on {E(eu_when(r.get("t")))}</span>'
            det.append(("", "A proposal will appear here; nothing runs until you approve it."
                        + (f' <a href="/open-items.md#{E(r["item"])}">The request in the open items</a>.' if r.get("item") else "")))
        else:
            act = (f'<span class="cform-f"><button type="button" class="inv-btn{g}" data-plan="{E(key)}" data-token="{E(approve_token(f"plan:{lid}:{key}"))}">Have this planned</button>'
                   '<span class="form-msg muted small"></span></span>')
            det.append(("", '<span class="muted">“Have this planned” asks the Archmage for a proposal with its tests; nothing runs until you approve it.</span>'))
    if o.get("open"):
        det.append(("Open", inv_link_md(o["open"], rel)))
    dl = "".join((f'<div><dt>{E(k)}</dt><dd>{v}</dd></div>' if k else f'<div class="wide"><dd>{v}</dd></div>') for k, v in det)
    tag = '<span class="inv-act-tag">Recommended</span>' if o["rec"] else ""
    return (f'<div class="inv-act{" rec" if o["rec"] else ""}{" stop" if o["stop"] else ""}" id="opt-{E(key)}"><div class="inv-act-h">'
            f'<button type="button" class="inv-act-t" aria-expanded="false" aria-controls="optd-{E(key)}">{tag}<span class="inv-act-n">{name}</span>'
            + (f' <span class="inv-act-c">· {E(cost)}</span>' if cost else "") + '<span class="inv-act-more" aria-hidden="true"></span></button>'
            f'<div class="inv-act-a">{act}</div></div><dl class="inv-act-d" id="optd-{E(key)}" hidden>{dl}</dl></div>')


def inv_end_html(x, inv, names, X, rel):
    """The section "What is missing, and how to close it": the controls to confirm a suggested investigation on top;
    the checklist, each item with the ways forward that aim at it; the limits accepted for now; then what else waits
    for the owner, the ways forward that aim at no item, and the stop option last."""
    lid = x["id"]
    form, ck, op, rest, _ = inv_end_src(inv)
    c = inv_check_parse(ck)
    opts = inv_options_parse(op)[0]
    asked = plan_load().get(lid) or {}
    o = []
    if x["state"] == "proposed":
        n = sum(1 for m in names if m in X)
        o.append('<div class="inv-sugg no-words" id="to-confirm"><p class="inv-sugg-t"><b>This is still a suggested investigation.</b> '
                 '<span>Nothing on it can be closed before you confirm it. Declining removes it' + (f", and its {n} page{'s go' if n != 1 else ' goes'} back to “not in an investigation yet”" if n else "") + ".</span></p>"
                 '<div class="cform-f"><button type="button" class="la inv-btn go" data-act="confirm">Confirm</button><button type="button" class="la inv-btn" data-act="decline">Decline</button>'
                 '<span class="form-msg muted small"></span></div></div>')
    if rest:
        o.append(inv_md(rest, rel))
    by_item, loose, stop = {}, [], []
    items = {it["text"].rstrip(".").lower(): i for i, it in enumerate(c["items"])}
    for op_ in sorted(opts, key=lambda q: not q["rec"]):
        if op_["stop"]:
            stop.append(op_)
            continue
        i = items.get((op_.get("closes") or "").rstrip(".").lower())
        (by_item.setdefault(i, []) if i is not None else loose).append(op_)
    if c["items"]:
        lis = []
        for i, it in enumerate(c["items"]):
            acts = "".join(inv_act_row(x, q, X, rel, asked, "Firm it up:" if it["done"] else "") for q in by_item.get(i, []))
            if not acts and not it["done"]:
                acts = '<p class="inv-none">Nothing aims at this yet.</p>'
            lis.append(f'<li class="{"done" if it["done"] else "todo"}"><span class="ck" aria-hidden="true">{"✓" if it["done"] else ""}</span>'
                       f'<span class="vh">{"done" if it["done"] else "not yet"}: </span><span class="ct">{md_inline(it["text"])}'
                       + (f' <small>{md_inline(it["note"])}</small>' if it["note"] else "") + "</span>"
                       + f'<span class="cw" aria-hidden="true">{"done" if it["done"] else "not yet"}</span>'
                       + (f'<div class="inv-acts">{acts}</div>' if acts else "") + "</li>")
        n = sum(1 for it in c["items"] if it["done"])
        o.append(f'<p class="inv-check-n">{n} of {len(c["items"])} done</p><ul class="inv-check">{"".join(lis)}</ul>')
    else:
        o.append('<p class="muted">No checklist written yet.</p>')
    if c["accepted"]:
        o.append('<p class="inv-limits"><b>Limits we accept for now:</b> ' + "; ".join(md_inline(a.rstrip(".")) for a in c["accepted"]) + ".</p>")
    also = []
    if x.get("close_proposal"):
        cp = x["close_proposal"]
        who = {"archmage": "The Archmage", "you": "You", "worker": "A Hand"}.get(cp.get("by"), "The Archmage")
        also.append(f'<li class="inv-w"><span class="inv-w-t">{E(who)} suggests closing this investigation: {E(cp.get("reason") or "")}</span>'
                    f'<span class="inv-w-a cform-f"><button type="button" class="la inv-btn" data-act="close" data-token="{E(approve_token(f"line:{lid}:close"))}">Close it</button>'
                    '<button type="button" class="la inv-btn" data-act="keep">Keep it open</button><span class="form-msg muted small"></span></span></li>')
    also += inv_waiting(x, names, X, inv)
    also += [f'<li class="inv-w-opt">{inv_act_row(x, q, X, rel, asked)}</li>' for q in loose]
    also += [f'<li class="inv-w-opt">{inv_act_row(x, q, X, rel, asked)}</li>' for q in stop]
    if also:
        o.append(f'<div class="inv-also no-words"><h3>Also waiting for you</h3><ul>{"".join(also)}</ul></div>')
    return f'<h2 id="missing">{INV_END_HEAD}</h2><div class="inv-end">' + "".join(o) + "</div>"


def plan_post(handler, lid, q):
    """The owner's "Have this planned" on an option of an investigation page: an open item for the Archmage, and the
    request kept in state/plan_requests.json. Refused unless it is the owner's own click with the token of the page."""
    err = owner_refusal(handler)
    if err:
        return dict(error=err)
    key = str(q.get("key") or "")
    got = APPROVE_TOKENS.pop(q.get("token"), None) if isinstance(q.get("token"), str) and q.get("token") else None
    if not got or got[0] != f"plan:{lid}:{key}" or time.time() - got[1] > 86400:
        return dict(error="Refused: the request does not carry the token of the page as it was shown in a browser. Load the page again and press the button.")
    x = next((y for y in lines.load()["lines"] if y["id"] == lid), None)
    inv = inv_read(lid) if x else None
    if not inv:
        return dict(error="This investigation has no page.")
    opts, _ = inv_options_parse(inv_end_src(inv)[2])
    o = next((o for o in opts if o["key"] == key), None)
    if not o:
        return dict(error="This option is no longer on the page. Load the page again.")
    if o.get("experiment") or o["stop"]:
        return dict(error="This option has no plan to ask for. Load the page again.")
    with PLAN_LOCK:
        d = plan_load()
        if key in (d.get(lid) or {}):
            return dict(error="This was asked already.")
        one = lambda v: " ".join(str(v or "").split())  # noqa: E731
        item = chat.item_add(f"**Have this planned: {one(o['title'])}.** The owner pressed “Have this planned” on the page of the investigation “{one(x['title'])}”: {one(o.get('do'))}"
                             + (f" It aims at: {one(o.get('closes'))}." if o.get("closes") else ""),
                             f"[the investigation's page](/line/{lid}#opt-{key}), the option “{one(o['title'])}”, from the owner's button",
                             f"Have a proposal written as for any experiment: a page with its question, bars and setup, the short proposal `short.md` written through the Writer and checked against `index.md`, the Judge, then `experiment.py ready`. Then add the line "
                             f"`experiment: <its folder>` to this option in {LABREL}/pages/investigations/{lid}.md. Nothing is launched without the owner's approval on the experiment page.",
                             who="agent", line=lid)
        d.setdefault(lid, {})[key] = dict(t=time.time(), title=o["title"], item=item)
        castlib.write_atomic(PLAN_FILE, json.dumps(d, indent=1, ensure_ascii=False) + "\n")
    return dict(ok=True, item=item)


def inv_page(x, inv, names, X, d, meta_h, asks, record):
    """The page of an investigation that has a page file: name, main question, short status, the story (why we look
    into it, what is going on, how it went), the map, what is missing and how to close it; the Lab's record of it (experiments,
    flags, discussions) in one fold; the words used."""
    rel, sec, lid = inv["rel"], inv["sec"], x["id"]
    record = record.replace("<h2>The main question</h2>", "<h2>The question as first suggested</h2>", 1)   # the main question is at the top
    hue = q_hue(d)[lid]
    o = [f'<article class="prose inv" data-line="{E(lid)}" style="--qh: var(--q{hue})">']
    kick = f'<span class="sq" aria-hidden="true"></span>Investigation · {E(x["title"])}'
    if x["state"] == "proposed":
        kick += ' · <a href="#to-confirm">suggested, to confirm</a>'
    elif x["state"] == "closed":
        kick += " · closed"
    o.append(f'<p class="inv-kick">{kick}</p><h1 class="inv-q">{E(inv["main_q"] or x["question"])}</h1>')
    o.append('<div class="words-scope">')
    con = sec("short status") or ""
    st = inv_status_of(inv)
    body = re.sub(r"^\s*\*\*[^*]+\*\*\s*", "", con) if st else con
    paras = [p for p in re.split(r"\n\s*\n", body.strip()) if p.strip()]
    when = [p for p in paras if re.match(r"\s*[*_]Concluded when\b", p)]
    paras = [p for p in paras if p not in when]
    cls = {"Partly concluded": "part", "Concluded": "done", "Open": "open"}.get(st, "open")
    o.append('<h2 class="inv-lbl" id="short-status">Short status</h2>'
             f'<div class="inv-concl {cls}"><p class="inv-st"><b>{E(st or "Status not written")}</b> <span>· {E(inv_facts(names, X))}</span></p>'
             + inv_md("\n\n".join(paras), rel) + (f'<div class="inv-when">{inv_md(when[0], rel)}</div>' if when else "") + "</div>")
    # the story, in the order of the file: why we look into it, what is going on, how it went (and an old "Background")
    story_ids = {"why we": "why", "what is going on": "going-on", "how it went": "how-it-went"}
    story = []
    for h, b in inv["secs"]:
        k = next((k for k in story_ids if k in h.lower()), None)
        if k:
            o.append(f'<h2 id="{story_ids[k]}">{E(h)}</h2><div class="inv-story">{inv_md(b, rel)}</div>')
            story.append((story_ids[k], h))
        elif "background" in h.lower():
            o.append(f'<div class="inv-bg">{inv_md(b, rel)}</div>')
    m, rest = inv_map_of(inv)
    o.append('<h2 id="narrowing-down">Narrowing down</h2>' + (inv_md(rest, rel) if rest else "") + inv_map_html(m, X))
    end_toc = []
    if inv_end_src(inv)[0] in ("new", "two"):   # the end of the page since 1.12.2026: the checklist carries the ways forward
        o.append(inv_end_html(x, inv, names, X, rel))
        end_toc.append(("missing", INV_END_HEAD))
    else:   # a page still written with "Still open" and "What next": shown as before
        for key, h, hid in INV_OLD_END:
            t = sec(key)
            if t:
                o.append(f'<h2 id="{hid}">{h}</h2>' + inv_md(t, rel))
                end_toc.append((hid, h))
        if asks:
            o.append(f'<div id="to-confirm" class="no-words">{asks}</div>')
    belief = (f'<p class="inv-belief">{mark("belief")} <a href="/{E(x["findings"])}">The fuller write-up of what we believe</a>'
              f' <span class="muted small">· {E(title_of(os.path.join(PAGES, x["findings"])))}</span></p>') if x.get("findings") else ""
    o.append(f'<details class="xs-full inv-all no-words" id="all-experiments"><summary>All experiments and flags of this investigation</summary><div class="xs-body">{meta_h}{belief}{record}'
             f'<p class="muted small">This page is written by hand in <code>{E(LABREL)}/pages/{E(rel)}</code>' + (f", last revised {E(eu_date(inv['revised']))}" if inv["revised"] else "") + ".</p></div></details>")
    wd = sec("words used")
    if wd:
        w_h, _ = words_fold(f'<h2>Words used on this page</h2>{inv_md(wd, rel)}')
        o.append(w_h)
    o.append("</div></article>")
    toc = [("short-status", "Short status")] + story + [("narrowing-down", "Narrowing down")] + end_toc + [("all-experiments", "All experiments and flags")]
    return shell(x["title"], f"/line/{lid}", "".join(o), toc)


def inv_words(text):
    plain = re.sub(r"\]\([^)]*\)", "]", re.sub(r"<[^>]+>", " ", text or ""))
    return len(re.findall(r"[^\W_]\S*", plain))


def inv_numbers(text):
    """The numbers in running text: dates (28.11.2026, 28.11., 24.–27.11.) and link targets do not count."""
    t = re.sub(r"\]\([^)]*\)", "]", text or "")
    t = re.sub(r"\b\d{1,2}\.(?:[–-]\d{1,2}\.)?\d{1,2}\.(?:\d{4})?", " ", t)
    return re.findall(r"(?<![\w.])[−-]?\d+(?:[.,]\d+)?", t)


def inv_warnings(lid):
    """What an investigation page lacks of its fixed form, as sentences; noticed by the page check, never counted."""
    inv = inv_read(lid)
    if not inv:
        return []
    d, X = lines.load(), exp_index()
    x = next((y for y in d["lines"] if y["id"] == lid), None)
    if not x:
        return [f"no investigation {lid} in lines.json"]
    out = []
    heads = [h.lower() for h, _ in inv["secs"]]
    at = [next((i for i, h in enumerate(heads) if any(a in h for a in INV_ALIAS.get(k, (k,)))), None) for k, _ in INV_ORDER]
    miss = [n for (_, n), i in zip(INV_ORDER, at) if i is None]
    for olds in ([h for _, h, _ in INV_OLD_END], list(INV_TWO_END)):   # a page with older last sections: one sentence for them, not "no section for" the new one
        old_end = [h for h in olds if any(h.lower() in x for x in heads)]
        if old_end and INV_END_HEAD in miss:
            miss = [n for n in miss if n != INV_END_HEAD]
            out.append("the section" + ("s " if len(old_end) > 1 else " ") + " and ".join(f"“{h}”" for h in old_end) + (" are" if len(old_end) > 1 else " is")
                       + f" outdated: put the checklist and the ways forward together under one heading, “{INV_END_HEAD}”")
    if miss:
        out.append("no section for " + ", ".join(miss))
    pos = dict(zip((k for k, _ in INV_ORDER), at))
    found = [i for (k, _), i in zip(INV_ORDER, at) if i is not None and k != INV_MOVABLE]
    mv, lo, hi = pos[INV_MOVABLE], pos["why we"], pos["narrowing"]
    if found != sorted(found) or (mv is not None and ((lo is not None and mv < lo) or (hi is not None and mv > hi))):
        out.append("the sections are not in the fixed order (" + ", ".join(n for _, n in INV_ORDER) + "; “How it went” may also stand right after “Why we are looking into this”)")
    if pos["short status"] is not None and "short status" not in heads[pos["short status"]]:
        out.append(f"the heading “{inv['secs'][pos['short status']][0]}” is outdated: call it “Short status”")
    if any("background" in h for h in heads):
        out.append("the section “Background” is outdated: its content belongs in “Why we are looking into this” and “What is going on”")
    if inv["title"] != x["title"]:
        out.append(f"the title “{inv['title']}” is not the investigation's name in lines.json, “{x['title']}”")
    if inv["main_q"] and not inv["main_q"].rstrip().endswith("?"):
        out.append("the main question does not end with a question mark")
    con = inv["sec"]("short status") or ""
    if not any(re.match(rf"\s*\*\*{re.escape(w)}\.?\*\*", con) for w in INV_STATUS):
        out.append("the short status does not start with its status word in bold (Open, Partly concluded or Concluded)")
    if not re.search(r"^\s*[*_]Concluded when\b", con, re.M):
        out.append("the short status has no line “Concluded when …” in italics")
    if not inv["revised"]:
        out.append("no “Last revised <date>” under the title")
    figs = lambda t: re.findall(r"<figure\b.*?</figure>", t or "", re.S)  # noqa: E731
    prose = lambda t: re.sub(r"<figure\b.*?</figure>", " ", t or "", flags=re.S)  # noqa: E731   figures and captions are not counted
    for k, n in INV_LIMITS.items():
        t = prose(inv["sec"](k))
        if k == "short status":
            t = re.sub(r"^\s*\*\*[^*]+\*\*", "", "\n\n".join(p for p in re.split(r"\n\s*\n", t) if not re.match(r"\s*[*_]Concluded when\b", p)))
        w = inv_words(t)
        if w > n:
            out.append(f"“{inv['secs'][pos[k]][0] if pos.get(k) is not None else next((h for h, _ in inv['secs'] if k in h.lower()), k)}” has {w} words, more than {n}")
    for k, n in INV_FIGS.items():
        if len(figs(inv["sec"](k))) > n:
            out.append(f"“{inv['secs'][pos[k]][0]}” has {len(figs(inv['sec'](k)))} figures, more than {n}")
    for h, b in inv["secs"]:
        for f in figs(b):
            cap = re.search(r"<figcaption>(.*?)</figcaption>", f, re.S)
            if not cap:
                out.append(f"a figure in “{h}” has no caption")
            elif inv_words(cap.group(1)) > INV_CAPTION:
                out.append(f"a caption in “{h}” has {inv_words(cap.group(1))} words, more than {INV_CAPTION}")
    text_between = "\n\n".join(prose(inv["sec"](k)) for k in ("short status", "why we", "what is going on", "how it went", "background", "still open", "what next"))
    text_between += "\n\n" + inv_end_src(inv)[3]   # the blocks are not counted
    m, rest = inv_map_of(inv)
    text_between += "\n\n" + prose(rest)
    total = inv_words(text_between)
    if total > INV_TOTAL:
        out.append(f"{total} words between the folds (the map and the captions not counted), more than {INV_TOTAL}")
    nums = inv_numbers(text_between)
    if len(nums) > INV_NUMBERS:
        out.append(f"{len(nums)} numbers in the running text, more than {INV_NUMBERS} (dates not counted): " + ", ".join(nums[:12]))
    out += m["problems"]
    if not m["rows"] and not m["lanes"]:
        out.append("no map: the section “Narrowing down” has no fenced block marked map")
    mine = {n for n, e in X.items() if lid in placed(e)[:2]}
    on_map = {n for r in m["rows"] + m["lanes"] for c in r["chips"] for n in c["exps"]}
    off = {n for n, _ in m["off"]}
    for n in sorted(on_map | off):
        if n not in X:
            out.append(f"the map names {n}, which is no experiment folder")
        elif n not in mine:
            out.append(f"the map names {n}, which is not an experiment of this investigation")
    for n, why in m["off"]:
        if not why:
            out.append(f"“not on the map” gives no reason for {n}")
    for n in sorted(mine - on_map - off):
        out.append(f"{n} is an experiment of this investigation and is neither on the map nor in an “off:” line with a reason")
    if inv["revised"]:
        late = [n for n in mine if X[n]["scored"] and time.strftime("%Y-%m-%d", time.localtime(X[n]["scored"])) > inv["revised"]]
        for n in sorted(late):
            out.append(f"{n} was scored after the page was last revised ({eu_date(inv['revised'])}): the page may be behind")
    out += inv_end_warnings(inv, mine, X, con)
    return out


def inv_end_warnings(inv, mine, X, con):
    """What the last section lacks: the checklist and the ways forward (form in guide/investigations.md)."""
    out = []
    form, ck, op, rest, head = inv_end_src(inv)
    if form not in ("new", "two"):
        return out
    c = inv_check_parse(ck)
    out += c["problems"]
    if not c["items"]:
        out.append(f"“{head}” has no fenced block marked checklist with done: or not yet: lines")
    if inv_words(rest) > INV_END_WORDS:
        out.append(f"“{head}” has {inv_words(rest)} words outside its two blocks, more than {INV_END_WORDS}")
    st = next((w for w in INV_STATUS if re.match(rf"\s*\*\*{re.escape(w)}\.?\*\*", con or "")), None)
    if c["items"] and all(i["done"] for i in c["items"]) and st and st != "Concluded":
        out.append(f"every item of the checklist is done, but the status word is “{st}”, not “Concluded”")
    if c["items"] and not all(i["done"] for i in c["items"]) and st == "Concluded":
        out.append("the status word is “Concluded”, but the checklist has items not yet done")
    for i in c["items"] + [dict(text=a, note="") for a in c["accepted"]]:
        w = inv_words(i["text"] + " " + i["note"])
        if w > INV_FIELD_WORDS:
            out.append(f"a checklist line has {w} words, more than {INV_FIELD_WORDS}: {i['text'][:50]}")
    opts, probs = inv_options_parse(op)
    out += probs
    if not opts:
        out.append(f"“{head}” has no way forward: a fenced block marked options, each option starting with “option: <title>”")
    elif not any(o["rec"] for o in opts):
        out.append("no option is marked recommended (a line “recommended: <why>”)")
    elif sum(o["rec"] for o in opts) > 1:
        out.append("more than one option is marked recommended")
    if len(opts) > INV_OPT_MAX:
        out.append(f"{len(opts)} options, more than {INV_OPT_MAX}")
    items = {i["text"].rstrip(".").lower() for i in c["items"]}
    keys = [o["key"] for o in opts]
    for o in opts:
        if keys.count(o["key"]) > 1:
            out.append(f"two options have the title “{o['title']}”")
        for k in ("title", "recommended", "do", "closes", "cost", "works", "fails"):
            w = inv_words(o.get(k) or "")
            if w > INV_FIELD_WORDS:
                out.append(f"the option “{o['title'][:40]}”: its field “{k}” has {w} words, more than {INV_FIELD_WORDS}")
        if not o["stop"]:
            for k in ("do", "closes", "cost", "works", "fails"):
                if not o.get(k):
                    out.append(f"the option “{o['title'][:40]}” has no field “{ {'works': 'if it works', 'fails': 'if not'}.get(k, k) }”")
        cl = (o.get("closes") or "").rstrip(".").lower()
        if cl and not cl.startswith("none") and cl not in items:
            out.append(f"the option “{o['title'][:40]}” closes “{o['closes'][:50]}”, which is no item of the checklist (copy an item exactly, or write “none: …”)")
        n = (o.get("experiment") or "").strip()
        if n and n not in X:
            out.append(f"the option “{o['title'][:40]}” names {n}, which is no experiment folder")
        elif n and n not in mine:
            out.append(f"the option “{o['title'][:40]}” names {n}, which is not an experiment of this investigation")
    return out


def line_list_page():
    d, X = lines.load(), exp_index()
    o = ['<h1>Investigations</h1><p class="lead">An investigation is several experiments that lead to a conclusion: a short name, and a main question it tries to answer. The Archmage suggests an investigation when an experiment fits none, '
         "and suggests closing one when its findings page has an answer; you confirm.</p>"]
    for st, head in (("open", "Open"), ("proposed", "Suggested by the Archmage"), ("closed", "Closed")):
        xs = [x for x in d["lines"] if x["state"] == st]
        if not xs:
            continue
        o.append(f"<h2>{head}</h2><ul class=\"list\">")
        for x in xs:
            n = sum(1 for e in X.values() if placed(e)[0] == x["id"])
            o.append(f'<li><div><a href="/line/{E(x["id"])}">{E(x["title"])}</a><p>{E(main_question(x))}</p></div><span>{n} page{"s" if n != 1 else ""}</span></li>')
        o.append("</ul>")
    free = [e for e in X.values() if placed(e)[0] not in {x["id"] for x in d["lines"]}]
    if free:
        o.append("<h2 id=\"not-in-one\">Not in an investigation yet</h2><ul class=\"list\">" + "".join(f'<li><div><a href="{E(e["url"])}">{E(e["title"])}</a></div><span>{E(eu_date(e["date"]))}</span></li>' for e in [X[n] for n in exp_order([e["name"] for e in free], X)]) + "</ul>")
    if not d["lines"]:
        o.append(f'<p class="muted">No investigation yet. The Archmage suggests one with <code>python3 {E(LABREL)}/tools/line.py propose "&lt;title&gt;" --question "&lt;the question&gt;"</code>.</p>')
    return shell("Investigations", "/line/", "\n".join(o))


def line_page(lid):
    """The page of one line: the question, what we currently believe, its experiments, what is open, the discussions
    with the advisors about it, and what the Duelist said. Where the Archmage proposed something, the buttons for the owner."""
    d, X = lines.load(), exp_index()
    x = next((y for y in d["lines"] if y["id"] == lid), None)
    if not x:
        return None
    L = {y["id"]: y for y in d["lines"]}
    mine = [n for n, e in X.items() if placed(e)[0] == lid]
    sec = [n for n, e in X.items() if placed(e)[1] == lid and n not in mine]
    names = mine + sec
    who = lambda by: {"archmage": "the Archmage", "you": "you", "worker": "a Hand"}.get(by, by or "the Archmage")  # noqa: E731
    o = []
    meta = [pill_raw({"open": "good", "proposed": "mid", "closed": "warn"}[x["state"]], {"open": "open", "proposed": "suggested", "closed": "closed"}[x["state"]])]
    meta.append(f"{'on' if x['state'] == 'proposed' else 'suggested'} {E(eu_text(x.get('created') or ''))} by {who(x.get('proposed_by'))}" if x.get("created") else "")
    if x.get("opened"):
        meta.append(f"confirmed {E(eu_text(x['opened']))}")
    if x.get("closed"):
        meta.append(f"closed {E(eu_text(x['closed']))}")
    for m in x.get("merged_from") or []:
        meta.append(f"“{E(m.get('title') or m.get('id') or '')}” merged into it {E(eu_text(m.get('merged') or ''))}")
    meta_h = '<p class="line-meta">' + " · ".join(m for m in meta if m) + "</p>"
    if x["state"] == "proposed":
        pages = [n for n in names if n in X]
        o.append(f'<div class="line-ask"><h3>To confirm</h3><p>A new investigation, suggested by {who(x.get("proposed_by"))}'
                 + (f", with {len(pages)} page{'s' if len(pages) != 1 else ''} put under it" if pages else "") + ". When you confirm it, it moves to the open investigations and the Lab writes the "
                 "<code>Line:</code> row into each of its pages. When you decline it, it disappears and its pages go back to “not in an investigation yet”.</p>"
                 + (f'<p class="muted small">{E(x["why"])}</p>' if x.get("why") else "")
                 + '<div class="cform-f"><button type="button" class="la go" data-act="confirm">Confirm</button><button type="button" class="la" data-act="decline">Decline</button><span class="form-msg muted small"></span></div></div>')
    if x.get("close_proposal"):
        cp = x["close_proposal"]
        o.append(f'<div class="line-ask"><h3>{who(cp.get("by")).capitalize()} suggests closing this investigation</h3><p>{E(cp.get("reason") or "")}</p>'
                 f'<div class="cform-f"><button type="button" class="la go" data-act="close" data-token="{E(approve_token(f"line:{lid}:close"))}">Close this investigation</button><button type="button" class="la" data-act="keep">Keep it open</button><span class="form-msg muted small"></span></div></div>')
    asks, o = o, []
    o.append(f'<h2>The main question</h2><p class="line-q">{E(x["question"])}</p>')
    o.append("<h2>What we currently believe</h2>")
    if x.get("findings"):
        o.append(f'<div class="prose line-lead">{findings_lead(x["findings"])}</div><p class="small">From <a href="/{E(x["findings"])}">{E(title_of(os.path.join(PAGES, x["findings"])))}</a>'
                 + (f", {E(x['findings_note'])}" if x.get("findings_note") else "") + ".</p>")
    else:
        o.append('<p class="muted">No findings page holds the answer to this investigation yet; what is known stands on the experiment pages below.</p>')
    o.append("<h2>Experiments</h2>")
    if names:
        opens = [y for y in d["lines"] if y["state"] == "open"]
        rows = []
        for n, depth in with_repeats(names, X):
            e = X[n]
            st = "older" if e["older"] else e["state"]
            aud = {"ok": AUDIT_MARK["ok"] + " audited", "none": AUDIT_MARK["none"], "bad": AUDIT_MARK["bad"], None: '<span class="muted">–</span>'}[e["audit"]]
            role = "second investigation" if n in sec else ""
            prop_here = x["state"] == "open" and ((n in mine and not e["line"]) or (n in sec and not e["also"]))
            act = ""
            if prop_here:
                act = ('<div class="la-row"><span class="pill mid">suggested for this investigation</span> <button type="button" class="la small go" data-act="confirm-page" data-page="' + E(n) + '">Confirm</button>'
                       f'<button type="button" class="la small" data-act="decline-page" data-page="{E(n)}">Decline</button></div>')
            elif x["state"] == "open" and n in sec and e["also"] == lid:
                act = f'<button type="button" class="la small" data-act="unassign" data-page="{E(n)}">Remove as second investigation</button>'
            role_h = f' <span class="muted small">({role})</span>' if role else ""
            rep_h = f'<div class="muted small">repeats {E(e["repeats"])}</div>' if depth else ""
            # one line each; the question and the whole outcome are on the linked page
            rows.append(f'<tr class="{"rep" if depth else ""}"><td><a href="{E(e["url"])}" title="{E(e["asked"])}">{E(clip(e["title"], 120))}</a>{role_h}{rep_h}{act}</td>'
                        f'<td class="small">{E(one_line(e["outcome"], 160))}</td><td class="nowrap">{mark(st)} {E(STATE_SHORT[st])}</td><td class="nowrap">{aud}</td></tr>')
        o.append('<table class="line-t"><tr><th>Experiment</th><th>How it ended</th><th>State</th><th>Audit</th></tr>' + "".join(rows) + "</table>"
                 '<p class="muted small">The question and the whole outcome of each are on its page.</p>')
    else:
        o.append('<p class="muted">No experiment page is under this investigation yet.</p>')
    # what is open: in flight, open flags, open items
    inflight = [X[n] for n in names if X[n]["state"] in ("approval", "ready", "running", "ran") or X[n]["audit"] == "none"]
    flags = {}   # each distinct flag once: id -> (flag, [(experiment, the put-off record for it or None)])
    for n in names:
        for fid in X[n]["flags"]:
            f = cards.flag(fid)
            if f and f.get("state") != "fixed":
                po = cards.put_off_for(f, n) or (dict(reason=f.get("reason")) if f.get("state") == "not now" and not f.get("put_off") else None)
                if n not in [m for m, _ in flags.setdefault(fid, (f, []))[1]]:
                    flags[fid][1].append((n, po))
    items = open_items_for(names, lid)
    o.append("<h2>What is open</h2>")
    if not (inflight or flags or items):
        o.append('<p class="muted">Nothing: no experiment of this investigation is in flight, no flag on them is open, and the open items name none of its pages.</p>')
    if inflight:
        o.append("<ul>" + "".join(f'<li>{mark("older" if e["older"] else e["state"])} <a href="{E(e["url"])}">{E(e["title"])}</a>: {E(STATE_WORDS["older" if e["older"] else e["state"]])}'
                                  + (" (scored, not yet audited)" if e["audit"] == "none" and e["state"] != "scored" else "") + "</li>" for e in inflight) + "</ul>")
    def flag_row(f, on):
        """One flag on one line (id, title, on how many experiments); its text and its experiments open on a click."""
        off = [(n, po) for n, po in on if po]
        live = [n for n, po in on if not po]
        cnt = f"on {len(on)} experiment{'s' if len(on) != 1 else ''}" + (f", put off on {len(off)}" if off and live else "")
        exps = "".join(f'<li><a href="{E(X[n]["url"])}">{E(clip(X[n]["title"], 120))}</a>'
                       + (f' {pill_raw("warn", "not now")} <span class="muted">{E(po.get("reason") or "")}</span>' if po else "") + "</li>" for n, po in on)
        return (f'<details class="one"><summary><span class="mono">{E(f["id"])}</span> {E(one_line(f.get("what") or "", 120))} <span class="muted">· {cnt}</span></summary>'
                f'<div class="one-b"><p>{E(f.get("what") or "")}</p><p class="small">State: {E(f.get("state") or "open")}. <a href="/flag/{E(f["id"])}">Decide on its page</a>. '
                f'On <a href="{E(cards.page_url(f["family"]))}">the card of {E(f["family"])}</a>.</p><ul class="small">{exps}</ul></div></details>')
    live_f = [(f, on) for f, on in flags.values() if any(not po for _, po in on)]
    off_f = [(f, on) for f, on in flags.values() if all(po for _, po in on)]
    if live_f:
        o.append(f'<p class="small" id="inv-flags">Open flags on its experiments ({len(live_f)}); each is decided on its own page:</p>' + "".join(flag_row(f, on) for f, on in live_f))
    if items:
        o.append('<p class="small">From <a href="/open-items.md">the open items</a>:</p>'
                 + "".join(f'<details class="one"><summary>{E(clip(t, 120))}</summary><div class="one-b"><p>{E(t)}</p><p>{E(s)}</p></div></details>' for t, s in items))
    if off_f:
        o.append(f'<details class="one off"><summary>Flags put off for now ({len(off_f)})</summary><div class="one-b">' + "".join(flag_row(f, on) for f, on in off_f) + "</div></details>")
    # the discussions with the advisors, opened from one of its pages
    pages = {X[n]["page"] for n in names} | ({x["findings"]} if x.get("findings") else set())
    th = line_threads(pages)
    o.append("<h2>Discussions with the advisors</h2>")
    if th:
        reg = castlib.registry()
        o.append('<ul class="list threads">' + "".join(f'<li><div>{pic(reg[cid]["portrait"], 18, FACE18)} <a href="/chat/{E(cid)}/{E(t["id"])}">{E(t["title"])}</a> '
                                                       f'<span class="muted small">with {E(reg[cid]["name"].replace("The ", "the "))}, from {E(title_of(os.path.join(PAGES, t["page"])))}</span></div>'
                                                       f'<span>{E(f_when(t.get("updated")))} · {len(t["chat"])} message{"s" if len(t["chat"]) != 1 else ""}</span></li>' for cid, t in th) + "</ul>")
    else:
        o.append('<p class="muted">None yet. A thread started from a selected passage on one of its pages is listed here.</p>')
    # the Duelist
    du = duelist_reports([n for n in names])
    duel = castlib.registry().get("skeptic") or {}
    o.append(f"<h2>What {E(duel.get('name', 'the Duelist').replace('The ', 'the '))} said</h2>")
    if du:
        o.append('<ul class="list said">' + "".join(f'<li><div><a href="{E(u)}">{E(t)}</a>{fold_text(r)}</div><span>{E(f_when(w)) if w else ""}</span></li>' for u, t, r, w in du) + "</ul>")
    else:
        o.append('<p class="muted">No report of hers names a page of this investigation.</p>')
    pr = proposals_for(names)
    if pr:
        # each proposal by its question on one line; the whole question and its bar open on a click
        o.append(f'<h3>Her proposals for runs ({len(pr)})</h3>' + "".join(
            f'<details class="one"><summary>{E(one_line(i["question"], 160))} <span class="muted">· {E(f_when(i.get("t")))}</span></summary>'
            f'<div class="one-b"><p>{E(i["question"])}</p><p class="small">Bar: {E(i["bar"])} · about {i["minutes"]:g} min</p></div></details>' for i in pr) + '<p class="muted small">All proposals are on <a href="/proposals">Proposals</a>. A proposal becomes an experiment only through a page, the Judge and your approval.</p>')
    # what the owner can change here
    if x["state"] != "proposed":
        o.append('<h2>Change this investigation</h2><form class="cform line-ren"><label class="small muted">Title</label><input type="text" name="title" value="' + E(x["title"]) + '">'
                 '<label class="small muted">Its question</label><textarea name="question" rows="2">' + E(x["question"]) + '</textarea>'
                 '<div class="cform-f"><button type="submit">Save</button>' + (f'<button type="button" class="la" data-act="close" data-token="{E(approve_token(f"line:{lid}:close"))}">Close this investigation</button>' if x["state"] == "open" and not x.get("close_proposal") else "")
                 + (f'<button type="button" class="la" data-act="open" data-token="{E(approve_token(f"line:{lid}:open"))}">Open it again</button>' if x["state"] == "closed" else "") + '<span class="form-msg muted small"></span></div></form>')
        own = [n for n in mine if X[n]["line"] == lid]
        others = [y for y in d["lines"] if y["state"] == "open" and y["id"] != lid]
        if x["state"] == "open" and own and others:
            o.append('<form class="cform line-mv"><label class="small muted">Move a page of this investigation to another investigation</label><div class="cform-f">'
                     '<select name="page">' + "".join(f'<option value="{E(n)}">{E(X[n]["title"])}</option>' for n in exp_order(own, X)) + "</select>"
                     '<select name="to">' + "".join(f'<option value="{E(y["id"])}">{E(y["title"])}</option>' for y in others) + '</select>'
                     '<label class="small"><input type="checkbox" name="also"> as its second investigation</label><button type="submit">Move</button><span class="form-msg muted small"></span></div></form>')
    inv = inv_read(lid)
    if inv:
        return inv_page(x, inv, names, X, d, meta_h, "".join(asks), "".join(o))
    return shell(x["title"], f"/line/{lid}", f'<div class="line-page" data-line="{E(lid)}"><h1>{E(x["title"])}</h1>' + meta_h + "".join(asks) + "".join(o) + "</div>")


def line_post(handler, lid, act, q):
    """What the owner decides on a line's page. Each returns a dict; {"error": ...} when refused. Nothing but the
    line, the page folder and the new title or question comes from the request. Closing and opening again are the
    owner's own click only, as "Have this planned" is: the checks of owner_refusal and a one-time token that the
    server writes into the page it serves to a browser, bound to this line and this act."""
    page = str(q.get("page") or "")
    if act in ("close", "open"):
        err = owner_refusal(handler)
        if err:
            return dict(error=err)
        got = APPROVE_TOKENS.pop(q.get("token"), None) if isinstance(q.get("token"), str) and q.get("token") else None
        if not got or got[0] != f"line:{lid}:{act}" or time.time() - got[1] > 86400:
            return dict(error="Refused: the request does not carry the token of the page as it was shown in a browser. Load the page again and press the button.")
    if page and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", page):
        return dict(error="No such experiment page.")
    try:
        if act == "confirm":
            lines.confirm(lid)
        elif act == "decline":
            lines.decline(lid)
        elif act == "close":
            lines.set_state(lid, "closed")
        elif act == "open":
            lines.set_state(lid, "open")
        elif act == "keep":
            lines.keep_open(lid)
        elif act == "rename":
            lines.rename(lid, str(q.get("title") or ""), str(q.get("question") or "") or None)
        elif act == "move":
            lines.move(page, str(q.get("to") or ""), also=bool(q.get("also")))
        elif act == "unassign":
            lines.unassign(page, "also")
        elif act == "confirm-page":
            lines.confirm_page(page)
        elif act == "decline-page":
            lines.decline_page(page)
        else:
            return dict(error="No such action.")
    except ValueError as e:
        return dict(error=str(e))
    _EXPX["key"] = None
    return dict(ok=True)


# ------------------------------------------------------------------ the commit page: the owner commits, the Lab runs git
# A Hand prepares a proposal (tools/commit.py propose); the page lists what is changed in groups, marks in amber what
# should not go in without a look, and shows the message and the Builder's findings. The two buttons are the only
# place where the Lab runs `git add`, `git commit` and `git push`, and they run exactly what the page shows: the
# ticked files, the message in the box, the current branch to its upstream. No model takes part at the click.
def f_size(n):
    return f"{n} B" if n < 1000 else f"{n / 1e3:.0f} KB" if n < 1e6 else f"{n / 1e6:.1f} MB"


COMMIT_KIND_CLS = {"code": "k-code", "pages": "k-pages", "settings": "k-set", "report": "k-rep", "other": "k-oth"}


def builder_html(p):
    """The Builder's part of the page: his findings for this proposal, or that he is still reading."""
    c = castlib.registry().get("maintainability") or {}
    face_h = pic(c["portrait"], 36, 'alt=""') if c.get("portrait") else ""
    name = E(c.get("name") or "The Builder")
    if not p:
        return ""
    if not p.get("builder_files"):
        return f'<div class="cm-builder">{face_h}<div><b>{name}</b><p class="muted small">No code file is in this proposal, so he was not called.</p></div></div>'
    rid = p.get("builder_run")
    item = next((i for i in rules.load() if i.get("id") == rid), None) if rid else None
    fs = commitlib.findings_of(rid) if rid else []
    st = (item or {}).get("status") or ("done" if fs else "not queued")
    n = len(p["builder_files"])
    if st in ("waiting", "running"):
        head = pill_raw("mid", "reading" if st == "running" else "queued") + f" He is {'reading' if st == 'running' else 'about to read'} the {n} code file{'s' if n != 1 else ''} of this proposal. His findings appear here; they do not hold the commit."
    elif st == "done":
        rec = next((r for r in reversed(castlib.log_read("maintainability")) if r.get("rule_run") == rid), None)
        head = (pill_raw(RULING_CLS.get((rec or {}).get("ruling"), "good"), (rec or {}).get("ruling") or "done") + f" He read the {n} code file{'s' if n != 1 else ''} and recorded {len(fs)} finding{'s' if len(fs) != 1 else ''}."
                + (f' <a href="{E(rec["link"])}">His report</a>.' if rec and str(rec.get("link") or "").startswith("/") else "") + (f' {E(rec["reason"])}' if rec and rec.get("reason") else ""))
    else:
        head = pill_raw("warn", st) + " " + E((item or {}).get("note") or "His run did not finish, so there are no findings for this proposal.")
    rows = "".join(f'<li><div><b>{E(f["title"])}</b> <span class="pill {"warn" if f.get("results") else "good"}">could change results: {"yes" if f.get("results") else "no"}</span> '
                   f'<span class="pill mid">{E(commitlib.SIZES.get(f.get("size"), f.get("size") or ""))}</span>' + (' <span class="pill mid">copies</span>' if f.get("copies") else "")
                   + f'</div><div class="mono small">{E(f.get("where") or "")}</div><div class="small">{E(f.get("what") or "")}</div>'
                   + (f'<div class="small muted">Suggested: {E(f["fix"])}</div>' if f.get("fix") else "") + "</li>" for f in fs)
    return (f'<div class="cm-builder" id="cm-builder" data-state="{E(st)}">{face_h}<div><b><a href="/cast/maintainability">{name}</a></b><p class="small">{head}</p>'
            + (f'<ol class="cm-find">{rows}</ol>' if rows else "") + "</div></div>")


def commit_row(f, child=False):
    marks = "".join(f'<span class="pill warn">{E(m)}</span>' for m in f["marks"])
    diff = (f'<details class="cm-diff" data-path="{E(f["path"])}"><summary>diff</summary><pre class="mono">loading…</pre></details>' if f["text"] else
            '<span class="muted small">no diff shown (not text, or large)</span>' if f["status"] != "deleted" else "")
    inn = f' data-in="{E(f["folder"])}"' if child else ""
    return (f'<li class="cm-f{" amber" if f["marks"] else ""}"><label><input type="checkbox" class="cm-tick" value="{E(f["path"])}"{" checked" if f["tick"] else ""}{inn}>'
            f'<span class="pill {"bad" if f["status"] == "deleted" else "good" if f["status"] in ("new", "added") else "mid"}">{E(f["status"])}</span> <span class="mono cm-p">{E(f["path"])}</span></label>'
            f'<span class="num muted small">{f_size(f["size"]) if f["status"] != "deleted" else ""}</span>{marks}{diff}</li>')


def commit_page():
    ch = commitlib.changes()
    d = commitlib.load()
    p = d.get("proposal")
    include = (p or {}).get("include")
    if include:   # the proposal names what it is about: only that is ticked (the amber marks still win)
        for f in ch["files"]:
            f["tick"] = f["tick"] and any(f["path"] == x or f["path"].startswith(x.rstrip("/") + "/") for x in include)
    fold = {fo["path"]: fo for fo in ch["folders"]}
    head = (f'<p class="lead">For the repository <code>{E(ch["repo"])}</code>, on the branch <b>{E(ch["branch"] or "(not on a branch)")}</b> at <code>{E(ch["short"] or "no commit yet")}</code>. '
            "Ticked files go into the commit: the Lab runs <code>git add</code> for exactly those and <code>git commit</code> with the message below. Nothing is staged until you press Commit.</p>")
    warn = ""
    if ch["busy"]:
        warn += f'<p class="cm-warn">{pill_raw("bad", "cannot commit")} {E(ch["busy"][:1].upper() + ch["busy"][1:])}. Finish or abort it in a terminal first.</p>'
    if ch["staged"]:
        warn += (f'<div class="cm-warn" id="cm-staged"><p>{pill_raw("warn", "already staged")} The index already holds staged changes that this page did not make ({len(ch["staged"])} file{"s" if len(ch["staged"]) != 1 else ""}):</p>'
                 '<ul class="mono small">' + "".join(f"<li>{E(s)}</li>" for s in ch["staged"][:30]) + (f"<li>and {len(ch['staged']) - 30} more</li>" if len(ch["staged"]) > 30 else "") + "</ul>"
                 '<label><input type="radio" name="cm-staged" value="include"> include them in this commit</label> <label><input type="radio" name="cm-staged" value="leave"> leave them staged, and commit only the ticked files</label></div>')
    if p:
        who = castlib.registry().get(p.get("by") or "worker") or {}
        prop = (f'<p class="small">Proposed by {E(who.get("name") or p.get("by") or "a Hand")} at {exp_time(p["t"])}.' + (f" {E(p['group'])}" if p.get("group") else "")
                + (f' Only the files under {E(", ".join(include))} are ticked.' if include else "") + "</p>")
        if p.get("head") and p["head"] != ch["head"]:
            prop += f'<p class="small cm-warn-t">The branch has moved since the proposal (it was made at <code>{E(p["head"][:7])}</code>).</p>'
    else:
        prop = '<p class="muted small">No commit has been proposed. You can still tick files and write a message here.</p>'
    groups = []
    for g in ch["groups"]:
        rows = "".join(commit_row(f) for f in g["files"])
        for path in g["folders"]:
            fo = fold[path]
            kids = [f for f in ch["files"] if f["folder"] == path]
            rows += (f'<li class="cm-f amber cm-folder"><label><input type="checkbox" class="cm-fold" data-folder="{E(path)}"> <span class="pill warn">new folder</span> <span class="mono cm-p">{E(path)}/</span></label>'
                     f'<span class="pill warn">added for the first time: {fo["n"]} file{"s" if fo["n"] != 1 else ""}, {f_size(fo["bytes"])}</span>'
                     f'<details><summary>the files</summary><ul class="cm-list">{"".join(commit_row(k, child=True) for k in kids)}</ul></details></li>')
        n = len(g["files"]) + sum(fold[x]["n"] for x in g["folders"])
        groups.append(f'<section class="cm-g {COMMIT_KIND_CLS[g["kind"]]}"><h3><label><input type="checkbox" class="cm-all"> {E(g["label"])} · <span class="mono">{E(g["area"])}</span></label>'
                      f' <span class="muted small">{n} file{"s" if n != 1 else ""}</span></h3><ul class="cm-list">{rows}</ul></section>')
    nothing = '<p class="muted">Nothing is changed: there is nothing to commit.</p>' if not ch["files"] else ""
    marked = sum(1 for f in ch["files"] if f["marks"] or f["folder"])
    legend = (f'<p class="small">{len(ch["files"])} changed or new file{"s" if len(ch["files"]) != 1 else ""}. '
              + (f'{pill_raw("warn", "amber")} {marked} of them {"are" if marked != 1 else "is"} unticked because {"they need" if marked != 1 else "it needs"} a look: larger than {commitlib.large_mb():g} MB, '
                 'in a new folder, a result, data or model file, or a file git would ignore.' if marked else "") + "</p>") if ch["files"] else ""
    last = d.get("last_commit")
    ps = commitlib.push_state() if last else None
    push = ""
    if last and ps and not ps.get("error") and ps.get("ahead") and last.get("hash") and commitlib.git("merge-base", "--is-ancestor", last["hash"], "HEAD")[0] == 0 \
            and commitlib.git("merge-base", "--is-ancestor", last["hash"], "@{u}")[0] != 0:
        push = (f'<div class="cm-push" id="cm-push"><h3>Push</h3><p>Your commit <code>{E(last["hash"][:7])}</code> “{E(last.get("summary") or "")}” is not pushed yet. Push sends the branch <b>{E(ps["branch"])}</b> to '
                f'<b>{E(ps["upstream"])}</b>: {ps["ahead"]} commit{"s" if ps["ahead"] != 1 else ""} would go.</p><div class="cform-f"><button type="button" id="cm-push-b">Push {ps["ahead"]} commit{"s" if ps["ahead"] != 1 else ""} to {E(ps["upstream"])}</button>'
                '<span class="form-msg muted small"></span></div></div>')
    elif last and ps and ps.get("error") and last.get("hash") and commitlib.git("merge-base", "--is-ancestor", last["hash"], "HEAD")[0] == 0:
        push = f'<div class="cm-push" id="cm-push"><h3>Push</h3><p class="small">{E(ps["error"])}</p><div class="cform-f"><button type="button" id="cm-push-b">Push</button><span class="form-msg muted small"></span></div></div>'
    msg = (p or {}).get("message") or ""
    form = (f'<div class="cm-form" id="cm-form" data-token="{E(ch["token"])}"><h3>Message</h3><textarea id="cm-msg" rows="{max(6, min(18, msg.count(chr(10)) + 3))}" spellcheck="true">{E(msg)}</textarea>'
            f'<p class="muted small">A short subject line, an empty line, then what and why. It is used exactly as written; no line is added to it.</p>'
            f'<div class="cform-f"><button type="button" id="cm-commit"{" disabled" if ch["busy"] or not ch["files"] else ""}>Commit the ticked files</button><span class="muted small" id="cm-count"></span>'
            '<span class="form-msg muted small"></span></div><div id="cm-done"></div></div>') if ch["files"] else ""
    body = (f'<h1>Commit</h1>{head}{warn}{prop}{builder_html(p)}{legend}{nothing}{"".join(groups)}{form}{push}'
            f'<p class="muted small">Only you commit and push, with these buttons. Agents prepare a proposal with <code>python3 {E(LABREL)}/tools/commit.py propose</code>; the Lab refuses '
            '<code>git commit</code>, <code>git push</code> and <code>git add</code> in every run it starts.</p>')
    return shell("Commit", "/commit", f'<article class="commit">{body}</article>')


def launch_page(name):
    """The record of what produced each run of an experiment page: command, folder, machine, commit, uncommitted changes, versions, Setup."""
    rec = experiment.load().get(name) or {}
    runs = [h.get("launch") for h in rec.get("history") or [] if isinstance(h, dict) and h.get("launch")] + ([rec["launch"]] if rec.get("launch") else [])
    if not runs:
        return shell("Not found", "", f'<h1>No launch</h1><p>No launch of {E(name)} is recorded. <a href="/experiments/{E(name)}/index.md">The page</a>.</p>'), 404
    out = []
    for k, ln in reversed(list(enumerate(runs, 1))):
        r = ln.get("record") or {}
        if not r:
            out.append(f'<section><h2>Run {k}, launched {exp_time(ln.get("t"))}</h2><p class="muted">This launch was recorded before the Lab kept a record of what produced a run.</p></section>'); continue
        ch = r.get("changed") or []
        diff = (f' <a href="/launch/{E(name)}/diff?file={urllib.parse.quote(r["diff_file"])}">The diff as stored</a>' + (" (cut at the size limit)" if r.get("diff_cut") else "") + "."
                if r.get("diff_file") else "")
        pk = r.get("packages") or {}
        rows = [("Command", f'<code>{E(r.get("command") or "not given (started by hand)")}</code>'), ("Started by", E({"lab": "the Lab", "hand": "hand, recorded with experiment.py launch"}.get(r.get("by"), r.get("by") or ""))),
                ("Working folder", f'<code>{E(r.get("cwd") or "")}</code>'), ("Machine", E((r.get("machine") or "local") + (f" (recorded on {r['host']})" if r.get("host") else ""))),
                ("Time", E(experiment.when(r.get("t")))),
                ("Commit", (f'<code>{E(r["commit"])}</code>' + (f' on {E(r["branch"])}' if r.get("branch") else "")) if r.get("commit") else "not in a git repository, or no commit yet"),
                ("Uncommitted changes", (f'{len(ch)} file{"s" if len(ch) != 1 else ""}; hash of the full diff <code>{E((r.get("diff_sha") or "")[:16])}</code>.{diff}<ul class="mono small">'
                                         + "".join(f"<li>{E(c)}</li>" for c in ch[:200]) + (f"<li>and {len(ch) - 200} more</li>" if len(ch) > 200 else "") + "</ul>") if ch else "none"),
                ("Python", E(r.get("python") or "not read")),
                ("Packages", (", ".join(f"{E(m)} {E(v)}" for m, v in sorted(pk.items())) or "none found") + (f' <span class="muted small">({E(r["packages_note"])})</span>' if r.get("packages_note") else ""))]
        setup = r.get("setup") or ""
        out.append(f'<section><h2>Run {k}, launched {exp_time(ln.get("t"))}</h2><table class="cm-rec">' + "".join(f"<tr><th>{a}</th><td>{b}</td></tr>" for a, b in rows) + "</table>"
                   f'<h3>Setup {"as approved" if r.get("setup_from") == "approval" else "as on the page at the launch, as the Judge ruled on it"}</h3>'
                   + (markdown.markdown(setup, extensions=["tables", "fenced_code"]) if setup else '<p class="muted">The page had no Setup section.</p>') + "</section>")
    body = (f'<h1>What produced the runs of {E(name)}</h1><p class="lead">Recorded by the Lab at each launch, so every run can be traced. Versions of Python and packages are read on the computer '
            f'that launched the run; a job on another machine may use others. <a href="/experiments/{E(name)}/index.md">The experiment page</a>.</p>' + "".join(out))
    return shell(f"Launch record: {name}", "", f'<article class="prose">{body}</article>'), 200


def builder_daily():
    why = commitlib.daily_tick()
    if why:
        print(f"rules: the Builder's evening look: {why}", flush=True)


# ------------------------------------------------------------------ the Chatelaine: the page of open items, the old items, the briefing
WHO_WORDS = {"owner": "Needs your decision", "agent": "An agent can do it"}


def item_html(it, extra=""):
    md = lambda t: markdown.markdown(str(t or ""), extensions=["tables"])  # noqa: E731
    s, until = chat.state_of(it)
    a = chat.age_days(it)
    age = ("raised " + E(eu_text(it.get("raised") or "")) + (f", {a} day{'s' if a != 1 else ''} ago" if a is not None else "")) if it.get("raised") else ""
    pills = (pill_raw("warn", "older than 7 days") if chat.is_old(it) else "") + (pill_raw("", f"kept until {eu_date(until)}") if s == "kept" else "") + (pill_raw("good", s) if s in ("done", "dropped") else "")
    return (f'<li class="oi" id="{E(it.get("id") or "")}"><div class="oi-h"><span class="mono small">{E(it.get("id") or "")}</span> {pills}</div><div class="oi-w">{md(it.get("what"))}</div>'
            f'<div class="oi-n"><b>Next:</b> {md(it.get("next"))}</div><div class="muted small oi-where">Where: {md(it.get("where"))}<span>{age}</span></div>{extra}</li>')


def open_items_page():
    """pages/open-items.md as a readable page: the text above the items, then the items grouped by line of inquiry and
    by who must act, oldest first; items done or dropped folded at the end."""
    text = read_text(chat.PAGE)
    its = chat.items(text)
    if not its:
        return None
    head, tail = text[:its[0]["_span"][0]], text[its[-1]["_span"][1]:]
    titled = bool(re.match(r"\s*# ", head))
    intro = markdown.markdown(head, extensions=["tables"])
    L = {x["id"]: x for x in lines.load()["lines"]}
    live = [it for it in its if chat.state_of(it)[0] in ("open", "kept")]
    gone = [it for it in its if chat.state_of(it)[0] in ("done", "dropped")]
    order = [x["id"] for x in L.values() if x["state"] == "open"] + [x["id"] for x in L.values() if x["state"] == "proposed"] + [None]
    groups = {}
    for it in live:
        groups.setdefault(it.get("line") if it.get("line") in L else None, []).append(it)
    key = lambda it: (chat.raised_date(it) or __import__("datetime").date.max)  # noqa: E731
    o = [intro]
    probs = chat.problems(text)
    if probs:
        o.append('<div class="admonition warning"><p class="admonition-title">Not in the fixed form</p><ul>' + "".join(f"<li>{E(p)}</li>" for p in probs) + "</ul></div>")
    old_n = sum(1 for it in live if chat.is_old(it))
    o.append(f'<p class="oi-sum">{len(live)} open: {sum(1 for it in live if it.get("who") == "owner")} need your decision, {sum(1 for it in live if it.get("who") != "owner")} an agent can do. '
             + (f'{old_n} {"are" if old_n != 1 else "is"} older than seven days: <a href="/open-items/old">choose for each</a>. ' if old_n else "")
             + '<button type="button" class="quiet" id="oi-look">Ask her to look now</button><span class="form-msg muted small"></span></p>')
    for lid in order:
        rows = groups.get(lid)
        if not rows:
            continue
        x = L.get(lid)
        o.append(f'<section class="oi-line"><h2>' + (f'<a href="/line/{E(lid)}">{E(x["title"])}</a>' + (" <small>(suggested investigation)</small>" if x["state"] == "proposed" else "") if x else "Not part of an investigation") + "</h2>")
        for who in ("owner", "agent"):
            mine = sorted([it for it in rows if (it.get("who") == who) or (who == "agent" and it.get("who") != "owner")], key=key)
            if mine:
                o.append(f'<h3>{WHO_WORDS[who]}</h3><ol class="oi-list">' + "".join(item_html(it) for it in mine) + "</ol>")
        o.append("</section>")
    if gone:
        o.append(f'<details><summary>{len(gone)} done or dropped</summary><ol class="oi-list">' + "".join(item_html(it) for it in gone) + "</ol></details>")
    if tail.strip():   # free text after the items: shown after them
        o.append(markdown.markdown(tail, extensions=["tables"]))
    o.append(f'<p class="muted small">This page is kept by the Chatelaine in <code>{E(LABREL)}/pages/open-items.md</code>, one block per item in a fixed form (see <code>{E(LABREL)}/tools/chatelaine.py</code>). '
             "She looks each morning and when asked; she decides nothing and does none of the items.</p>")
    return shell("Open items", "/open-items.md", '<article class="prose oi-page">' + ("" if titled else "<h1>Open items</h1>") + "".join(o) + "</article>")


def old_items_page():
    """The quiet page of old items: open for more than seven days, put to the owner once a day, three choices each."""
    b = chat.old_batch()
    its = {it["id"]: it for it in chat.items()}
    rows = []
    for i in b.get("ids") or []:
        it, ch = its.get(i), (b.get("choices") or {}).get(i)
        if not it:
            continue
        done = ""
        if ch:
            done = {"now": "Sent to the Archmage as a request.", "drop": "Dropped.", "keep": f"Kept until {eu_text(ch.get('until'))}."}.get(ch["act"], "")
        later = (__import__("datetime").date.today() + __import__("datetime").timedelta(days=14)).isoformat()
        rows.append(item_html(it, (f'<p class="oi-done">{pill_raw("good", "chosen")} {E(done)}</p>' if ch else
                                   f'<div class="oi-act" data-oi="{E(i)}"><button type="button" data-oi-act="now">Do it now</button><button type="button" data-oi-act="drop">Drop it</button>'
                                   f'<span><button type="button" data-oi-act="keep">Keep it until</button> <input type="date" value="{later}" aria-label="date to look again"></span><span class="form-msg muted small"></span></div>')))
    body = ('<h1>Old open items</h1><p class="lead">Items open for more than seven days, put to you once a day. For each: do it now (it goes to the Archmage as a request in his chat, '
            'marked as coming from this page), drop it, or keep it with a date to look again.</p>'
            + (f'<ol class="oi-list">{"".join(rows)}</ol>' if rows else '<p class="muted">No item is older than seven days today.</p>')
            + f'<p class="muted small">Batch of {E(eu_text(b.get("day") or ""))}. <a href="/open-items.md">All open items</a>.</p>')
    return shell("Old open items", "/open-items.md", f'<article class="prose oi-page">{body}</article>')


def briefing_page(day=None):
    days = chat.briefings()
    day = day or (days[0] if days else None)
    if not day or day not in days:
        return shell("Briefing", "/briefing", '<h1>Briefing</h1><p class="muted">No briefing has been written yet. The first comes after the Chatelaine\'s morning look.</p>'), 404 if day else 200
    text = read_text(os.path.join(chat.BRIEF_DIR, day + ".md"))
    st = chat.load().get("briefing") or {}
    by = "Written by the Herald from the Chatelaine's list and the records." if not text.lstrip().startswith("*The Herald could not") else "A plain list made by the Lab."
    others = "".join(f'<a href="/briefing/{d}">{E(eu_date(d))}</a> ' for d in days if d != day)[:4000]
    body = (f'<h1>Briefing of {E(eu_date(day))}</h1><p class="muted small">{by} <a href="/">Home</a> · <a href="/open-items.md">Open items</a></p>'
            + markdown.markdown(text, extensions=["tables"]) + (f'<p class="muted small">Earlier briefings: {others}</p>' if others else ""))
    return shell("Briefing", "/briefing", f'<article class="prose">{body}</article>'), 200


CHAT_BUSY = dict(briefing=False, log=False)


def chat_tick():
    """The Chatelaine's day: her look in the morning (a rule run), then the briefing and the batch of old items; the
    daily log in the evening. Each once a day; a Lab started after the hour does it at the start."""
    (mh, mm), (eh, em) = chat.times()
    now, day, d = time.localtime(), chat.today(), chat.load()
    if (now.tm_hour, now.tm_min) >= (mh, mm) and (d.get("morning") or {}).get("day") != day:
        q = chat.queue_look(chat.RULE_MORNING)
        chat.change(lambda x: x.update(morning=dict(day=day, t=time.time(), run=(q or {}).get("id"))))
        return
    mo = chat.load().get("morning") or {}
    if mo.get("day") == day and (d.get("briefing") or {}).get("day") != day and not CHAT_BUSY["briefing"]:
        run = next((i for i in rules.load() if i.get("id") == mo.get("run")), None)
        if run is None or run.get("status") not in ("waiting", "running") or time.time() - (mo.get("t") or 0) > 3600:
            CHAT_BUSY["briefing"] = True
            threading.Thread(target=chat_briefing, daemon=True).start()
    if (now.tm_hour, now.tm_min) >= (eh, em) and (d.get("evening") or {}).get("day") != day and not CHAT_BUSY["log"]:
        CHAT_BUSY["log"] = True
        threading.Thread(target=chat_log, args=(day,), daemon=True).start()
    for req in list(d.get("to_archmage") or []):   # "do it now" while he was busy: tried again
        if not arch_start(req["text"], rule="do it now, chosen on the open-items page"):
            chat.change(lambda x: x.update(to_archmage=[r for r in x.get("to_archmage") or [] if r.get("t") != req["t"]]))


def chat_briefing():
    try:
        path, by = chat.write_briefing()
        b = chat.old_batch()
        open_ids = [i for i in b.get("ids") or [] if i not in (b.get("choices") or {})]
        if open_ids and not b.get("item"):
            subprocess.run([sys.executable, WORK_TOOL, "wait", "Old open items", "--who", "steward", "--no-log", "--sent-by", "rule", "--because", "open items older than seven days",
                            "--link", "/open-items/old", "--note", f"{len(open_ids)} open item{'s' if len(open_ids) != 1 else ''} older than seven days: do it now, drop it, or keep it until a date"], capture_output=True)
            chat.change(lambda x: x.setdefault("old", {}).update(item=True))
        news_add("local", "The morning briefing is written" + (" by the Herald." if by == "herald" else ", as a plain list: the Herald could not be reached."))
    except Exception as e:  # noqa: BLE001
        print(f"rules: the briefing: {e!r}", flush=True)
        chat.change(lambda x: x.update(briefing=dict(day=chat.today(), t=time.time(), by="failed", why=repr(e)[:200])))
    finally:
        CHAT_BUSY["briefing"] = False


def chat_log(day):
    try:
        subprocess.run([sys.executable, WORK_TOOL, "start", "The daily log", "--who", "steward", "--no-log", "--sent-by", "rule", "--because", "the evening log", "--note", f"gathering what happened on {eu_date(day)}"], capture_output=True)
        path, words = chat.write_log(day)
        subprocess.run([sys.executable, WORK_TOOL, "done", "The daily log", "--who", "steward", "--no-log", "--note", (f"the log of {eu_date(day)}: {words}" if path else words)]
                       + (["--link", "/log/" + day + ".md"] if path else []), capture_output=True)
        chat.change(lambda x: x.update(evening=dict(day=day, t=time.time(), page=os.path.relpath(path, ROOT) if path else None, note=words)))
    except Exception as e:  # noqa: BLE001
        subprocess.run([sys.executable, WORK_TOOL, "fail", "The daily log", "--who", "steward", "--no-log", "--note", f"the log of {day} was not written: {e}"[:300]], capture_output=True)
        chat.change(lambda x: x.update(evening=dict(day=day, t=time.time(), error=repr(e)[:300])))
    finally:
        CHAT_BUSY["log"] = False


def open_items_post(handler, q):
    """The owner's choice on an old item (now, drop, keep), or asking her to look now. Refused for the Lab's agents."""
    try:
        pid = peer_pid(handler.client_address[1], handler.server.server_address[1]) if sys.platform.startswith("linux") else None
    except Exception:  # noqa: BLE001
        pid = None
    who = agent_origin(pid) if pid else None
    if who:
        return dict(error=f"Refused: only the owner chooses here ({who}).")
    act = q.get("act")
    if act == "look":
        got = chat.queue_look(chat.RULE_ASKED)
        return dict(ok=True, note="She is queued and looks within a few minutes." if got else "She is already waiting to look.")
    err, msg = chat.old_choice(str(q.get("id") or ""), act, q.get("until"))
    if err:
        return dict(error=err)
    if msg and arch_start(msg, rule="do it now, chosen on the open-items page"):
        chat.change(lambda x: x.setdefault("to_archmage", []).append(dict(text=msg, t=time.time())))
    b = chat.old_batch()
    if all(i in (b.get("choices") or {}) for i in b.get("ids") or []):
        experiment.item_close("Old open items", "chosen for each")
    return dict(ok=True)


# ------------------------------------------------------------------ checks in rounds: the Scribe, the Arithmancer, the Painter; the Duelist's moments
# A check (tools/checks.py) is made here when a rule fires, and its reviewer is queued with the id of the check in the
# request. The reviewer records what it finds with tools/edit.py or tools/look.py; when its run has ended, checks_tick
# moves the check on. The Scribe's mechanical fixes are applied to a page of the Lab, or prepared as a change for the
# owner for a file that leaves the Lab (the report); a passage that needs judgment goes to the Writer once and comes
# back to her for one second look. The Arithmancer's equations of a report file get a second derivation by the second
# model (second_model in lab.json). The Painter's findings with one right answer on a figure made by a script go to a Hand once and come back to
# her for one second look. There is no step in the program that opens a third round: what still fails is shown to
# the owner on the report page of the check (/text/<id>, /proof/<id>, /look/<id>) and raised as a quiet item.
import checks as checklib  # noqa: E402  the checks in rounds (tools/checks.py)
import write as writelib  # noqa: E402  the Writer's tool: its note on unaudited sources, taken off before text is placed (tools/write.py)

RULE_FINDINGS = "a findings page was changed"
RULE_WATCHED = "a watched file was changed"
RULE_REWRITE = "the Writer rewrote a passage"
RULE_SURPRISE = "a result is surprising"
RULE_TO_FINDINGS = "before a conclusion goes onto a findings page"
RULE_TO_REPORT = "before a claim goes into the report"
RULE_FIGURE = "a figure was changed"
RULE_FIG_HAND = "a Hand worked on a figure"
RULE_PDF = "the report's PDF was rebuilt"
RULE_APP = "the app changed"
RULE_FIG_BACK = "a figure was sent back"
RULE_FIG_AGAIN = "a Hand fixed a figure"
CHECK_BUSY = set()   # checks that a thread of this server is moving on (the Writer, the second derivation, pictures)
CHECK_SEEN = os.path.join(STATE, "checks", "seen.json")   # scorings and Hands already looked at; made on the first look, which starts nothing
IMAGE_EXT = (".png", ".svg", ".jpg", ".jpeg", ".webp", ".gif")
TEXT_EXT = (".md", ".tex", ".txt")
SERVER = dict(port=None)
WRITE_TOOL = os.path.join(APP, "tools", "write.py")
FIX_MODEL = "sonnet"   # the Hand that fixes a figure: easy work, the middle model
DISPLAY = re.compile(r"\\begin\{(?:equation|align|gather|multline|eqnarray|displaymath)\*?\}|\\\[|\$\$")
INLINE = re.compile(r"\\\(.+?\\\)", re.S)


def has_formula(text, where):
    """Does the text hold a formula of the kind a rule asks for? "report": a displayed equation; "findings": any
    formula; "experiment": a displayed formula outside the Bars section."""
    if where == "experiment":
        span = checklib.section_span(text, "Bars")
        text = text[:span[0]] + text[span[1]:] if span else text
    return bool(DISPLAY.search(text) or (where == "findings" and INLINE.search(text)))


def prose_sentences(text, tex=False):
    """The sentences of a text, without headings, tables, code, comments and markup that is not prose."""
    if tex:
        text = re.sub(r"(?<!\\)%.*", "", text)
        text = re.sub(r"\\begin\{(figure|table|equation|align|gather)\*?\}.*?\\end\{\1\*?\}", " ", text, flags=re.S)
        text = re.sub(r"\\(?:cite|ref|label|eqref)\{[^}]*\}", "", text)
        text = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?\{([^}]*)\}", r"\1", text)
    text = re.sub(r"^```.*?^```", " ", text, flags=re.M | re.S)
    keep = [ln for ln in text.splitlines() if not re.match(r"\s*(#|\||<|!\[|---|\*Last revised|\*Support)", ln)]
    out = []
    for para in re.split(r"\n\s*\n", "\n".join(keep)):
        para = " ".join(para.split())
        para = re.sub(r"^(?:[-*]|\d+\.)\s+", "", para)
        for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\\(\[*])", para):
            s = s.strip(" *")
            if len(s.split()) >= 6:
                out.append(s)
    return out


CLAIM = re.compile(r"\b(?:than|faster|slower|better|worse|higher|lower|improv\w*|reduc\w*|increas\w*|decreas\w*|outperform\w*|beats?|holds?|fails?|errors?|accura\w*|match\w*|"
                   r"within|below|above|times|we (?:find|found|show|observe|measure)\w*)\b|%|\u00d7", re.I)


def changed_sentences(old, new, tex=False, claims_only=False):
    """The sentences of `new` that are not in `old`. For a file that leaves the Lab, only those that state a result:
    a sentence with a number in it and a word of comparison or measurement (than, faster, lower, error, holds, fails,
    within, times, %, "we find" and the like). The rule is kept narrow on purpose: a changed sentence without a number
    does not start the Duelist."""
    norm = lambda s: re.sub(r"\W+", " ", s).strip().lower()  # noqa: E731
    before = {norm(s) for s in prose_sentences(old or "", tex)}
    out = [s for s in prose_sentences(new, tex) if norm(s) not in before]
    if claims_only:
        return [s for s in out if re.search(r"\d", s) and CLAIM.search(s)]
    rank = lambda s: 0 if re.search(r"\d", s) and CLAIM.search(s) else 1 if CLAIM.search(s) or re.search(r"\d", s) else 2  # noqa: E731
    return sorted(out, key=rank)   # what states a result first, in the order of the page within each kind


def first_sentence_of(text):
    s = prose_sentences(text)
    return s[0] if s else ""


def lab_rel(path):
    """The path under pages/ of a file of the Lab's pages, or None."""
    full = os.path.realpath(os.path.join(ROOT, path))
    return os.path.relpath(full, PAGES).replace(os.sep, "/") if inside(full, PAGES) else None


def cut_words(text, n):
    """The text in one line, at most n characters, cut after a whole word with an ellipsis when it is longer."""
    t = " ".join(str(text or "").split())
    return t if len(t) <= n else t[:n - 1].rsplit(" ", 1)[0].rstrip(",;:\"'(") + "…"


def short_note(say, n=200):
    """The note of a list line: the whole text when it is short, else its first sentences that fit, else the words
    that fit and an ellipsis, so that a line never ends in the middle of a sentence ("nothing was sent to")."""
    say = " ".join(str(say or "").split())
    if len(say) <= n:
        return say
    ends = [m.end() for m in re.finditer(r"[.!?](?=\s)", say[:n + 1])]
    return say[:ends[-1]] if ends and ends[-1] >= n // 3 else say[:n - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"


def tell(who, name, say, link=None, page=None, ruling=None, reason=None, because=None):
    """A message from the Lab on behalf of a character, as an ended entry of the list of work: the Herald judges it by
    what matters to the owner, as every message. The name is not that of the character's own entry, so that entry
    is not closed by it."""
    cmd = [sys.executable, WORK_TOOL, "done", name, "--no-log", "--sent-by", "rule", "--say", say[:1500], "--note", short_note(say)]
    cmd += (["--who", who] if who in castlib.registry() else []) + (["--link", link] if link else []) + (["--page", page] if page else [])
    cmd += (["--ruling", ruling] if ruling else []) + (["--reason", reason[:300]] if reason else []) + (["--because", because] if because else [])
    subprocess.run(cmd, capture_output=True, env=child_env())


def run_ended(rid):
    """Has this rule run ended, with the run it was retried as? (ended, the last entry of the chain)."""
    items = {i["id"]: i for i in rules.load()}
    it = items.get(rid)
    while it and it.get("retried") and it["retried"] in items:
        it = items[it["retried"]]
    if it is None:
        return True, None
    return it.get("status") not in ("waiting", "running"), it


def run_ruling(who, rid):
    """The reviewer's own record of a rule run (its ruling, reason and link), from its log."""
    _, it = run_ended(rid)
    ids = {rid} | ({it["id"]} if it else set())
    return next((r for r in reversed(castlib.log_read(who)) if r.get("rule_run") in ids), None) or {}


def check_open_round(c, n, because, request):
    """Open round n of a check and queue its reviewer. The round is open before the run is queued, so that the
    reviewer's first finding finds it. Returns the entry of the queue, or None."""
    checklib.change(c["id"], lambda d: (d.update(round=n, state="open" if n == 1 else "again"), d["rounds"].append(dict(n=n, rule_run=None, opened=time.time()))))
    item = rules.put(c["who"], because, c.get("page"), request, file=None if c.get("page") else c.get("target"))
    if item is None:
        checklib.change(c["id"], lambda d: d.update(round=None, state="failed", note="a run of the same reviewer by the same rule already waits for this file"))
        return None
    checklib.change(c["id"], lambda d: d["rounds"][-1].update(rule_run=item["id"]))
    return item


def check_close_round(c):
    def put(d):
        d["round"] = None
        if d["rounds"]:
            d["rounds"][-1]["closed"] = time.time()
    checklib.change(c["id"], put)


def open_check(kind, **match):
    return next((c for c in checklib.all_checks(kind) if c.get("state") not in ("closed", "failed") and all(c.get(k) == v for k, v in match.items())), None)


# ---- the Scribe
def text_start(target, because, page=None, scope="file"):
    """Start the Scribe on a text: a page of the Lab (her mechanical fixes are applied) or a file that leaves the
    Lab (they are prepared as a change for the owner). scope: the whole file, or the name of the one section."""
    if open_check("text", target=target):
        return None
    c = checklib.new("text", who="editor", target=target, page=page, scope=scope, because=because, apply=bool(page), tex=target.endswith(".tex"), applied=[], proposed=[], passages=[])
    return check_open_round(c, 1, because, text_request(c, 1))


def text_request(c, n):
    tool, path = f"python3 {LABREL}/tools/edit.py", c["target"]
    scope = "" if c["scope"] == "file" else f", only its section \u201c{c['scope']}\u201d"
    name = f"Edit review: {os.path.basename(path) if not c.get('page') else c['page']}"
    pg = f" --page {c['page']}" if c.get("page") else ""
    close = (f"Start with `python3 {LABREL}/tools/work.py start \"{name}\" --who editor --note \"...\"{pg}`"
             f" and close the same entry with `python3 {LABREL}/tools/work.py done \"{name}\" --who editor --link /text/{c['id']} --ruling fine|flag|return --reason \"<one sentence>\" --verdict \"<at most 6 words>\" --effect \"<one sentence, at most 25 words>\" --todo \"<at most 15 words, or Nothing.>\" --level fine|next|result --say \"<two or three sentences>\"{pg}`"
             ". Nobody reads your last message; what is kept is what you record, your ruling and its reason.")
    if n == 1:
        what = "Its mechanical fixes are applied to the page by the Lab" if c["apply"] else "This file leaves the Lab: nothing is applied to it; the Lab prepares your fixes as a change the owner applies with one button"
        return (f"The Lab started you by a rule ({c['because']}). This is check {c['id']}: read {path}{scope} against the writing guide, as your brief says. "
                f"Do not edit the file and write no report page: record every finding with the Lab's tool, and the Lab writes your report at /text/{c['id']}. {what}. "
                "What needs judgment goes to the Writer once, and you get one second look at the rewrite.\n\n"
                f"A mechanical finding (a British spelling, a word from the list not to write, a missing unit, a number format), one exact text and its exact replacement, the text occurring once{' in that section' if scope else ''}:\n"
                f"    {tool} finding {c['id']} --mechanical --rule \"<rule>\" --old '<exact text>' --new '<replacement>'\n"
                "A finding that needs judgment (an undefined term, the conclusion not first, a guess stated as a measurement, a failed bar described softly, a symbol used before it is introduced or against the notation page):\n"
                f"    {tool} finding {c['id']} --judgment --rule \"<rule>\" --where '<the exact passage, whole sentences>' --aim \"<what a rewrite must achieve>\"\n"
                "Put a text in single quotes when it has a backslash or a dollar sign. The tool says at once when a text does not occur exactly once.\n\n" + close)
    parts = [f"The Lab started you by a rule ({RULE_REWRITE}). This is check {c['id']}, your second look at {path}: the Writer rewrote the passages below after your first look. "
             "Read each rewrite against your note only. For a passage that still breaks a rule, record it with --passage and its number, quoting from the rewrite:\n"
             f"    {tool} finding {c['id']} --passage <k> --judgment --rule \"<rule>\" --where '<exact text of the rewrite>' --aim \"<what is still missing>\"\n"
             f"    {tool} finding {c['id']} --passage <k> --mechanical --rule \"<rule>\" --old '<exact text of the rewrite>' --new '<replacement>'\n"
             "For a passage that is now fine, record nothing. This is the last look: the Lab sends nothing back to the Writer again, and what still fails goes to the owner.\n"]
    for p in c.get("passages") or []:
        if p.get("rewrite"):
            parts.append(f"Passage {p['k']}. Your note: rule \u201c{p['rule']}\u201d; a rewrite must achieve: {p['aim']}\nThe rewrite:\n<<<\n{p['rewrite']}\n>>>\n")
    lost = [p for p in c.get("passages") or [] if p.get("status") == "not found"]
    if lost:
        parts.append("Not sent to the Writer, because the text you quoted was not found on the page exactly once (passage not found): "
                     + "; ".join(f"passage {p['k']} (\u201c{cut_words(p.get('where'), 80)}\u201d)" for p in lost)
                     + ". Record nothing for them; say in your reason, plainly, which passages were not found.\n")
    return "\n".join(parts) + "\n" + close


def watch_seen(full):
    """The Lab itself changed this file (a fix of the Scribe, an undo, the owner's button): the watch rule takes the
    change as seen, so that the file does not start its reviewers again."""
    rel = os.path.relpath(full, ROOT).replace(os.sep, "/")
    keys = ["file:" + rel] + (["page:" + os.path.relpath(full, PAGES)] if inside(full, PAGES) else [])
    with WATCH_LOCK:
        try:
            state = json.load(open(WATCH_FILE, encoding="utf-8"))
        except (OSError, ValueError):
            return
        try:
            mt = os.path.getmtime(full)
        except OSError:
            return
        for k in keys:
            if k in state:
                state[k] = mt
                if full.endswith(TEXT_EXT):
                    snap_write(k, read_text(full))
        castlib.write_atomic(WATCH_FILE, json.dumps(state, indent=1) + "\n")


def proposed_text(c, text):
    """The file as it would be with the prepared change: (text, problems). Each replacement must occur exactly once."""
    out, problems = text, []
    for p in c.get("proposed") or []:
        if p.get("dropped"):
            continue
        n = checklib.occurrences(out, p["before"])
        if n != 1:
            problems.append(f"{p['before'][:60]!r} occurs {n} times")
            continue
        out = out.replace(p["before"], p["after"], 1)
    return out, problems


def text_change(c, old, new, kind, ref):
    """Apply one replacement of a text that occurs exactly once (a page of the Lab), or add it to the change prepared
    for the owner (a file that leaves the Lab). Returns (status, reason)."""
    full = os.path.join(ROOT, c["target"])
    text = read_text(full)
    if not c.get("apply"):
        cur, _ = proposed_text(c, text)
        span = checklib.scope_of(c, cur)
        n = checklib.occurrences(cur[span[0]:span[1]], old) if span else 0
        if n != 1:
            return "refused", f"the text occurs {n} times in what the check is about, not once"
        checklib.change(c["id"], lambda d: d["proposed"].append(dict(k=len(d["proposed"]) + 1, kind=kind, ref=ref, before=old, after=new)))
        return "proposed", ""
    span = checklib.scope_of(c, text)
    if not span:
        return "refused", f"the section \u201c{c['scope']}\u201d is no longer in the file"
    part = text[span[0]:span[1]]
    n = checklib.occurrences(part, old)
    if n != 1:
        return "refused", f"the text occurs {n} times, not once"
    i = span[0] + part.find(old)
    pre, post = text[max(0, i - 50):i], text[i + len(old):i + len(old) + 50]
    castlib.write_atomic(full, text[:i] + new + text[i + len(old):])
    watch_seen(full)
    checklib.change(c["id"], lambda d: d["applied"].append(dict(k=len(d["applied"]) + 1, kind=kind, ref=ref, before=old, after=new, before_ctx=pre + old + post, after_ctx=pre + new + post, t=time.time())))
    return "applied", ""


def text_undo(cid, k):
    """Put back what one applied change replaced. Refused when the text is no longer there exactly once."""
    c = checklib.load(cid)
    a = next((a for a in (c or {}).get("applied") or [] if a.get("k") == k), None)
    if not c or not a:
        return dict(error="There is no such change in this check.")
    if a.get("undone"):
        return dict(error="This change was already undone.")
    full = os.path.join(ROOT, c["target"])
    text = read_text(full)
    if checklib.occurrences(text, a["after_ctx"]) == 1:
        text = text.replace(a["after_ctx"], a["before_ctx"], 1)
    elif checklib.occurrences(text, a["after"]) == 1:
        text = text.replace(a["after"], a["before"], 1)
    else:
        return dict(error="The changed text is no longer in the file exactly once, so it was not undone. Change it by hand.")
    castlib.write_atomic(full, text)
    watch_seen(full)
    checklib.change(cid, lambda d: next(x for x in d["applied"] if x["k"] == k).update(undone=time.time()))
    return dict(ok=True)


def text_apply_proposed(cid):
    """The owner's button: apply the change prepared for a file that leaves the Lab, all of it or nothing."""
    c = checklib.load(cid)
    if not c or c.get("kind") != "text" or c.get("apply"):
        return dict(error="There is no prepared change in this check.")
    if c.get("owner_applied"):
        return dict(error="This change was already applied.")
    if c.get("state") not in ("closed", "failed"):
        return dict(error="The check is not finished; wait until the Scribe's second look has ended.")
    full = os.path.join(ROOT, c["target"])
    new, problems = proposed_text(c, read_text(full))
    if problems:
        return dict(error="The file changed since the change was prepared, so nothing was applied: " + "; ".join(problems[:3]) + ".")
    castlib.write_atomic(full, new)
    watch_seen(full)
    checklib.change(cid, lambda d: d.update(owner_applied=time.time()))
    return dict(ok=True)


def writer_sources(passage):
    """(task, files) of the draft the passage was taken from, when write.py --out kept them; else (None, [])."""
    try:
        d = json.load(open(os.path.join(STATE, "writer_sources.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return None, []
    want = " ".join(passage.split())
    for out, v in sorted(d.items(), key=lambda kv: -(kv[1].get("t") or 0)):
        if want and want in " ".join(read_text(out).split()):
            return v.get("task"), [s for s in v.get("sources") or [] if os.path.exists(os.path.join(ROOT, s))]
    return None, []


def text_round1(c):
    """The Scribe's first look has ended: apply or prepare the mechanical fixes, and send what needs judgment to the Writer."""
    check_close_round(c)
    rec = run_ruling("editor", c["rounds"][-1]["rule_run"])
    checklib.change(c["id"], lambda d: d.update(ruling=rec.get("ruling"), reason=rec.get("reason")))
    found = [f for f in checklib.load(c["id"])["findings"] if f["round"] == 1]
    for f in found:
        if f["kind"] == "mechanical":
            st, why = text_change(checklib.load(c["id"]), f["old"], f["new"], "mechanical", f["k"])
            checklib.change(c["id"], lambda d, k=f["k"], st=st, why=why: next(x for x in d["findings"] if x["k"] == k).update(status=st, why=why))
    judg = [f for f in found if f["kind"] == "judgment"]
    if not judg:
        return text_close(c["id"])
    checklib.change(c["id"], lambda d: d.update(state="writer", passages=[dict(k=i + 1, finding=f["k"], where=f["where"], rule=f["rule"], aim=f["aim"]) for i, f in enumerate(judg)]))
    text_writer(c["id"])


NOT_FOUND = "passage not found"


def passage_now(c, p, text):
    """The passage p as it stands now in text (the file, with the prepared change for a file that leaves the Lab),
    or None. The Scribe's quote is tried as it is, then with the mechanical fixes of the first look applied to it
    (they may have changed words inside it), then with any whitespace between its words (a quote that spans lines
    or a table row written with other spacing). Only a text that occurs exactly once counts."""
    where = (p.get("where") or "").strip()
    if not where:
        return None
    cands = [where]
    fixed = where
    for f in [f for f in c.get("findings") or [] if f.get("round") == 1 and f.get("kind") == "mechanical" and f.get("status") in ("applied", "proposed")]:
        if f["old"] in fixed:
            fixed = fixed.replace(f["old"], f["new"], 1)
    cands.append(fixed)
    for s in cands:
        if checklib.occurrences(text, s) == 1:
            return s
    for s in cands:
        words = s.split()
        ms = list(re.finditer(r"\s+".join(re.escape(w) for w in words), text)) if words else []
        if len(ms) == 1:
            return ms[0].group(0)
    return None


def writer_task(c, p, passage, task0):
    """The Writer's task for one passage. The passage's own text must be in it: a task without it is refused here
    (ValueError), so that the Writer is never asked to guess which words are meant."""
    markup = "LaTeX" if c.get("tex") else "Markdown"
    if not (passage or "").strip():
        raise ValueError("the passage text is empty")
    task = (f"Rewrite one passage of the file {c['target']} so that it meets the note below. Change only what the note names: keep every other sentence, every number, unit, "
            f"symbol, citation and piece of markup as it is. Return only the rewritten passage, in the {markup} of the file, ready to put in its place. "
            "The passage sits inside a longer text that stays as it is around it: return only what replaces these exact words, with no blank line in it unless the passage has one, "
            f"and do not repeat what the sentences before or after it already say.\n\nThe passage:\n<<<\n{passage}\n>>>\n\n"
            f"The note of the Scribe, who reads texts against the writing guide: the rule \u201c{p['rule']}\u201d is broken; a rewrite must achieve: {p['aim']}\n\n"
            + (f"The passage was written for this task: {task0[:1500]}\nIts sources are named with --from." if task0 else "Its sources are not known; use the file itself."))
    if f"<<<\n{passage}\n>>>" not in task or re.search(r"\{p\[|\{passage\}", task):
        raise ValueError("the passage text is not in the task")
    return task


def text_writer(cid):
    """Each passage that needs judgment goes to the Writer once, with the Scribe's notes and the sources it was written
    from when they are known. A passage whose text is no longer found on the page is not sent: it is recorded as not
    found, and the second look and the owner are told so."""
    c = checklib.load(cid)
    d = os.path.join(checklib.DIR, cid)
    os.makedirs(d, exist_ok=True)
    now = read_text(os.path.join(ROOT, c["target"]))
    now = now if c.get("apply") else proposed_text(c, now)[0]
    span = checklib.scope_of(c, now)
    part = now[span[0]:span[1]] if span else ""
    for p in c["passages"]:
        if p.get("rewrite") or p.get("error"):
            continue
        found = passage_now(c, p, part)
        try:
            task0, src = writer_sources(found) if found else (None, [])
            task = writer_task(c, p, found, task0) if found else None
        except ValueError:
            task = None
        if not task:
            checklib.change(cid, lambda dd, k=p["k"]: next(x for x in dd["passages"] if x["k"] == k).update(
                status="not found", error=NOT_FOUND + ": the text the Scribe quoted is not on the page exactly once, so it was not sent to the Writer"))
            continue
        checklib.change(cid, lambda dd, k=p["k"], found=found: next(x for x in dd["passages"] if x["k"] == k).update(found=found))
        out = os.path.join(d, f"rewrite-{p['k']}.md")
        r = subprocess.run([sys.executable, WRITE_TOOL, task, "--from", c["target"], *src, "--out", out, "--no-mark"], capture_output=True, text=True, timeout=1000, cwd=ROOT, env=child_env())
        text = writelib.strip_mark(read_text(out)) if r.returncode == 0 else ""   # the note on unaudited sources is never text for the page
        checklib.change(cid, lambda dd, k=p["k"], text=text, err=(r.stderr or r.stdout).strip()[-300:], src=src: next(x for x in dd["passages"] if x["k"] == k).update(
            rewrite=text or None, error=None if text else ("the Writer returned nothing: " + err), sources=src))
    c = checklib.load(cid)
    if any(p.get("rewrite") for p in c["passages"]):
        check_open_round(c, 2, RULE_REWRITE, text_request(c, 2))
    else:
        text_close(cid)


def rewrite_problem(page, where, new):
    """Why a rewrite that passed the second look must still not be placed in place of `where`, or "": it would split the
    paragraph the passage sits in, it is far longer than the passage (it restates the text around it), or it repeats
    a sentence that is already on the page outside the passage."""
    if re.search(r"\n[ \t]*\n", new.strip()) and not re.search(r"\n[ \t]*\n", where):
        return "not placed: the rewrite is several paragraphs, where the passage was part of one"
    nw, ow = len(new.split()), len(where.split())
    if nw > max(3 * ow, ow + 60):
        return f"not placed: the rewrite has {nw} words for a passage of {ow}, so it likely restates the text around the passage"
    flat = lambda t: " ".join(t.split())
    rest = flat(page.replace(where, " ", 1))
    for sent in re.split(r"(?<=[.!?])\s+", flat(new)):
        if len(sent.split()) >= 10 and sent not in flat(where) and sent in rest:
            return f"not placed: the rewrite repeats a sentence that is already on the page (\u201c{sent[:80]}\u2026\u201d)"
    return ""


def text_round2(c):
    """The second look has ended. A rewrite that passed is placed (or added to the prepared change); what still
    fails goes to the owner. Nothing is sent back again: the program has no step for a third round."""
    check_close_round(c)
    c = checklib.load(c["id"])
    two = [f for f in c["findings"] if f["round"] == 2]
    for p in c["passages"]:
        if not p.get("rewrite"):
            continue
        final, notes = p["rewrite"], []
        for f in [f for f in two if f.get("passage") == p["k"]]:
            if f["kind"] == "mechanical" and checklib.occurrences(final, f["old"]) == 1:
                final = final.replace(f["old"], f["new"], 1)
            elif f["kind"] == "judgment":
                notes.append(f["k"])
        if notes:
            checklib.change(c["id"], lambda d, k=p["k"], notes=notes, final=final: next(x for x in d["passages"] if x["k"] == k).update(passed=False, remaining=notes, final=final))
            continue
        where = p["where"]   # the passage as it stands now: a mechanical fix of the first look may have changed words in it
        for f in [f for f in c["findings"] if f["round"] == 1 and f["kind"] == "mechanical" and f.get("status") in ("applied", "proposed")]:
            if f["old"] in where:
                where = where.replace(f["old"], f["new"], 1)
        cur = checklib.load(c["id"])
        now = read_text(os.path.join(ROOT, cur["target"]))
        now = now if cur.get("apply") else proposed_text(cur, now)[0]
        old = next((s for s in (p.get("found"), p["where"]) if s and checklib.occurrences(now, s) == 1), where)
        final = writelib.strip_mark(final)
        why = rewrite_problem(now, old, final)
        st, why = ("refused", why) if why else text_change(cur, old, final, "rewrite", p["k"])
        checklib.change(c["id"], lambda d, k=p["k"], st=st, why=why, final=final: next(x for x in d["passages"] if x["k"] == k).update(passed=True, final=final, status=st, why=why))
    text_close(c["id"])


def text_close(cid):
    def put(d):
        d.update(state="closed", round=None, closed=time.time())
    checklib.change(cid, put)
    c = checklib.load(cid)
    still = [p for p in c.get("passages") or [] if p.get("passed") is False or p.get("error") or p.get("status") == "refused"]
    if still:
        n = len(still)
        lost = [p["k"] for p in still if p.get("status") == "not found"]
        tell("editor", f"After one round: {os.path.basename(c['target'])}",
             f"{n} passage{'s' if n != 1 else ''} of {c['target']} still {'break' if n != 1 else 'breaks'} the writing guide, or {'were' if n != 1 else 'was'} not placed, after one round with the Writer. "
             + (f"Passage not found on the page, so not sent to the Writer: {', '.join(map(str, lost))}. " if lost else "") +
             f"The Lab sends nothing back again; the passage, both versions and the Scribe's notes are on the page of the check for you to decide.", link=f"/text/{cid}", page=c.get("page"))


# ---- the Arithmancer
def proof_start(target, because, page=None, report=False):
    if open_check("proof", target=target):
        return None
    c = checklib.new("proof", who="proof", target=target, page=page, scope="file", because=because, report=report, equations=[], symbols=[], second=[])
    return check_open_round(c, 1, because, proof_request(c))


def proof_request(c):
    tool, name = f"python3 {LABREL}/tools/edit.py", f"Proof check: {os.path.basename(c['target']) if not c.get('page') else c['page']}"
    return (f"The Lab started you by a rule ({c['because']}). This is check {c['id']}: do the proof check of your instruction on {c['target']}. Record every displayed equation you check, "
            "and only after you derived it yourself:\n"
            f"    {tool} equation {c['id']} --label \"<its number or label>\" --written '<the equation exactly as the file has it>' --derived '<the result of your derivation, as one LaTeX equation>' --agrees yes|no --note \"<the steps, in one or two sentences>\"\n"
            "and each symbol that disagrees with the notation page as the corrected line:\n"
            f"    {tool} symbol {c['id']} --old '<the line as written>' --new '<the line with the symbol as the notation page writes it>' --why \"<one sentence>\"\n"
            "Put each text in single quotes. Nothing you record is applied; the owner decides. "
            + (f"After your check the Lab asks {castlib.second_words()} to derive each equation you recorded again, on its own, and shows the three side by side. " if c.get("report") else "")
            + f"Write no report page: the Lab writes it at /proof/{c['id']}. Start with `python3 {LABREL}/tools/work.py start \"{name}\" --who proof --note \"...\"` and close the same entry with "
            f"`python3 {LABREL}/tools/work.py done \"{name}\" --who proof --link /proof/{c['id']} --ruling fine|flag|return --reason \"<one sentence>\" --verdict \"<at most 6 words>\" --effect \"<one sentence, at most 25 words>\" --todo \"<at most 15 words, or Nothing.>\" --level fine|next|result --say \"<two or three sentences>\"`. "
            "Nobody reads your last message.")


SECOND_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["derived", "agrees", "reason"],
                 "properties": {"derived": {"type": "string"}, "agrees": {"type": "boolean"}, "reason": {"type": "string"}}}
SAME_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["same", "reason"], "properties": {"same": {"type": "boolean"}, "reason": {"type": "string"}}}


def second_json(prompt, schema, effort):
    """One call of the second model (second_model in lab.json: ChatGPT through Codex, or Claude), read-only, in an
    empty folder so that it sees nothing of the project but what the prompt holds. Returns (answer as a dict or None, tokens in, tokens out, error).
    The derivation was designed as a check by another model family; on Claude it is a fresh, separate call of the same
    family as the Arithmancer, which is a weaker form of independence."""
    import tempfile
    if castlib.second_model()["family"] == "claude":
        a = castlib.claude_json(prompt, schema, castlib.second_model()["model"], effort, timeout=900)
        return a["answer"], a["tokens_in"], a["tokens_out"], a["error"]
    d = tempfile.mkdtemp(prefix="lab-second-")
    sch, out = os.path.join(d, "schema.json"), os.path.join(d, "out.json")
    json.dump(schema, open(sch, "w"))
    r = None
    try:
        r = subprocess.run(["codex", "exec", "-s", "read-only", "--ephemeral", "--skip-git-repo-check", "--color", "never", "--json", "-C", d, *castlib.second_codex_args(), "-c", f'model_reasoning_effort="{effort}"',
                            "--output-schema", sch, "-o", out, prompt], capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL)
        got = json.load(open(out, encoding="utf-8"))
        return got, *castlib.codex_usage(r.stdout), None
    except Exception as e:  # noqa: BLE001
        return None, *castlib.codex_usage(r.stdout if r else ""), (castlib.codex_error(r.stdout, r.stderr) if r else repr(e))[:300]
    finally:
        shutil.rmtree(d, ignore_errors=True)


def bare_math(x):
    """A formula without the delimiters around it (\\( \\), \\[ \\], $), so that the page can put its own."""
    t = str(x or "").strip()
    for a, b in (("\\(", "\\)"), ("\\[", "\\]"), ("$$", "$$"), ("$", "$")):
        if t.startswith(a) and t.endswith(b) and len(t) > len(a) + len(b):
            t = t[len(a):-len(b)].strip()
    return t


def loose_end(text, needle):
    """The index in text just after needle, matched with any whitespace between its characters; None if not found."""
    chars = [ch for ch in needle if not ch.isspace()]
    if not chars:
        return None
    m = re.search(r"\s*".join(re.escape(ch) for ch in chars), text)
    return m.end() if m else None


def second_derivation(cid):
    """For a report file: each equation she recorded is derived again by the second model, from the text up to and
    including the equation and the notation page, without her derivation; then the three are compared."""
    c = checklib.load(cid)
    text, notation = read_text(os.path.join(ROOT, c["target"])), read_text(NOTATION)
    second, words = castlib.second_model(), castlib.second_words()
    problem = castlib.family_problem(second["family"])
    checklib.change(cid, lambda d: d.update(second_by=words))
    if problem:
        checklib.change(cid, lambda d: d.update(second_skipped=f"The second derivation was skipped: {problem}"))
    else:
        def one(eq):
            end = loose_end(text, eq["written"])
            if end is None:
                return dict(k=eq["k"], error="the equation as she recorded it was not found in the file, so there was no text up to it to give")
            env = re.search(r"\\end\{(?:equation|align|gather|multline|eqnarray|displaymath)\*?\}|\\\]|\$\$", text[end:end + 400])
            upto = text[:end + (env.end() if env else 0)][-40000:]
            prompt = ("You check one equation of a research report on your own. Below are the project's notation page and the text of the report up to and including the "
                      "equation. Derive the equation yourself from the definitions that come before it; do not take it as given. Then say whether your derivation gives the "
                      "equation as written (the same up to notation that means the same thing).\n\nAnswer with: derived (your result as one LaTeX expression), agrees (true or "
                      "false), reason (one or two sentences: where it differs, or what it rests on).\n\nThe equation to check:\n<<<\n" + eq["written"] + "\n>>>\n\nThe notation page:\n<<<\n"
                      + notation[:12000] + "\n>>>\n\nThe text up to and including the equation:\n<<<\n" + upto + "\n>>>")
            got, tin, tout, err = second_json(prompt, SECOND_SCHEMA, "high")
            row = dict(k=eq["k"], tokens_in=tin, tokens_out=tout)
            if not got:
                return dict(row, error=words + " gave no answer: " + str(err))
            row.update(derived=bare_math(got.get("derived")), agrees=bool(got.get("agrees")), reason=str(got.get("reason") or ""))
            if not eq["agrees"] and not row["agrees"]:   # neither gives the equation as written: do the two derivations agree with each other?
                same, t2, o2, _ = second_json("Two people derived the same equation of a report on their own, from the same definitions. Do they reach the same result, that is, equal "
                                             "for every value of the symbols, up to rearrangement and notation that means the same thing? The first may be written partly in words; compare the "
                                             "results, not the wording. Answer with: same (true or false), reason (one sentence).\n\nThe definitions, as the text gives them:\n<<<\n"
                                             + upto[-3000:] + "\n>>>\n\nThe equation as the text writes it:\n" + eq["written"] + "\n\nThe first derivation:\n" + eq["derived"]
                                             + "\n\nThe second derivation:\n" + row["derived"], SAME_SCHEMA, "low")
                row.update(hers_same=bool(same and same.get("same")), same_reason=str((same or {}).get("reason") or ""), tokens_in=(tin or 0) + (t2 or 0), tokens_out=(tout or 0) + (o2 or 0))
            return row
        rows, threads = {}, []
        for eq in c["equations"]:
            t = threading.Thread(target=lambda eq=eq: rows.__setitem__(eq["k"], one(eq)), daemon=True)
            threads.append(t); t.start()
        for t in threads:
            t.join(timeout=1000)
        checklib.change(cid, lambda d: d.update(second=[rows[e["k"]] for e in d["equations"] if e["k"] in rows]))
        tin = sum(r.get("tokens_in") or 0 for r in rows.values()); tout = sum(r.get("tokens_out") or 0 for r in rows.values())
        castlib.log_put(castlib.record(run=castlib.new_run(), who="proof", name="Second derivation", asked=f"{len(rows)} equation{'s' if len(rows) != 1 else ''} of {c['target']}, by {words}",
                                       started=c["rounds"][-1].get("closed"), ended=time.time(), status="done", result=", ".join(verdict(e, rows.get(e["k"]))[0] for e in c["equations"]),
                                       model=(second["model"] if second["family"] == "claude" else "ChatGPT through Codex" + (f" ({second['model']})" if second["model"] else "")) + ", high effort", tokens_in=tin or None, tokens_out=tout or None, link=f"/proof/{cid}", sent_by="rule", because=c["because"]))
    proof_close(cid)


def verdict(eq, sec):
    """("all agree" | "two agree: ..." | "all differ" | ..., the class for the page) for one equation."""
    if not sec or sec.get("error"):
        return ("as written and her derivation agree; no second derivation" if eq["agrees"] else "her derivation differs from the equation as written; no second derivation"), ("good" if eq["agrees"] else "bad")
    if eq["agrees"] and sec["agrees"]:
        return "all agree", "good"
    if eq["agrees"]:
        return "two agree: as written and hers; the second derivation differs", "warn"
    if sec["agrees"]:
        return "two agree: as written and the second derivation; hers differs", "warn"
    if sec.get("hers_same"):
        return "two agree: hers and the second derivation; the equation as written differs", "bad"
    return "all differ", "bad"


def proof_round(c):
    check_close_round(c)
    rec = run_ruling("proof", c["rounds"][-1]["rule_run"])
    checklib.change(c["id"], lambda d: d.update(ruling=rec.get("ruling"), reason=rec.get("reason")))
    c = checklib.load(c["id"])
    if c.get("report") and c.get("equations"):
        checklib.change(c["id"], lambda d: d.update(state="second"))
        second_derivation(c["id"])
    else:
        proof_close(c["id"])


def proof_close(cid):
    checklib.change(cid, lambda d: d.update(state="closed", closed=time.time()))
    c = checklib.load(cid)
    sec = {r["k"]: r for r in c.get("second") or []}
    bad = [(e, verdict(e, sec.get(e["k"]))[0]) for e in c.get("equations") or [] if verdict(e, sec.get(e["k"]))[1] != "good" or not e["agrees"]]
    if bad and c.get("ruling") != "return":   # an equation she or the second derivation cannot confirm: "needs you", with both versions on the page
        e, v = bad[0]
        tell("proof", f"Equations to decide: {os.path.basename(c['target'])}",
             f"{len(bad)} equation{'s' if len(bad) != 1 else ''} of {c['target']} could not be confirmed ({e['label']}: {v}). The equation as written, her derivation"
             + (" and the second derivation" if c.get("report") else "") + " are side by side on the page of the check; nothing is changed without you.",
             link=f"/proof/{cid}", page=c.get("page"), ruling="return", reason=f"{e['label']}: {v}")
        checklib.change(cid, lambda d: d.update(raised=time.time()))


# ---- the Painter
def chromium():
    return shutil.which("chromium") or shutil.which("chromium-browser") or shutil.which("google-chrome")


def shoot(url, out, width, height):
    """A picture of a page of this Lab, as headless Chromium draws it at this size. Returns an error in words or None."""
    import tempfile
    exe = chromium()
    if not exe:
        return "no Chromium browser is installed (chromium, chromium-browser or google-chrome)"
    prof = tempfile.mkdtemp(prefix="lab-shot-")
    try:
        r = subprocess.run([exe, "--headless", "--disable-gpu", "--hide-scrollbars", "--no-first-run", "--no-default-browser-check", f"--user-data-dir={prof}", f"--window-size={width},{height}",
                            "--virtual-time-budget=6000", f"--screenshot={out}", with_shot(url)], capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL)
        return None if os.path.isfile(out) else ("Chromium made no picture: " + (r.stderr.strip().splitlines() or ["no message"])[-1][:200])
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"Chromium did not finish: {e!r}"[:200]
    finally:
        shutil.rmtree(prof, ignore_errors=True)


def with_shot(url):
    """The address with ?shot=1: the app then reports the page's height and shows no passing message over it."""
    base, hsh = (url.split("#", 1) + [""])[:2]
    return base + ("&" if "?" in base else "?") + "shot=1" + ("#" + hsh if hsh else "")


def page_height(url, width):
    """The height of the page in pixels at this width, as the app reports it for a picture (?shot=1)."""
    import tempfile
    exe = chromium()
    prof = tempfile.mkdtemp(prefix="lab-shot-")
    try:
        r = subprocess.run([exe, "--headless", "--disable-gpu", "--no-first-run", f"--user-data-dir={prof}", f"--window-size={width},1100", "--virtual-time-budget=6000", "--dump-dom",
                            with_shot(url)], capture_output=True, text=True, timeout=90, stdin=subprocess.DEVNULL)
        m = re.search(r'data-shot-h="(\d+)"', r.stdout or "")
        return int(m.group(1)) if m else 2200
    except (OSError, subprocess.TimeoutExpired):
        return 2200
    finally:
        shutil.rmtree(prof, ignore_errors=True)


def take_pictures(cid, rnd):
    """The pictures of one round of a look check, taken by the Lab: pages at the owner's screen width (cut into pieces
    of 1100 pixels), single screens, image files, and the pages of a PDF. Each is listed in the check."""
    c = checklib.load(cid)
    d = os.path.join(checklib.DIR, cid)
    os.makedirs(d, exist_ok=True)
    width, base, pics, notes = project.config()["screen_width"], f"http://127.0.0.1:{SERVER['port']}", [], []
    n = 0

    def add(path, what, url=None):
        nonlocal n
        name = f"r{rnd}-{n + 1:02d}.png"
        os.replace(path, os.path.join(d, name)); n += 1
        pics.append(dict(name=name, path=os.path.join(d, name), what=what, url=url, round=rnd))
    for spec in c["specs"]:
        kind, ref, what = spec["kind"], spec["ref"], spec["what"]
        tmp = os.path.join(d, "tmp.png")
        if kind == "shot":
            err = shoot(base + ref, tmp, width, spec.get("h") or 1000)
            (notes.append(f"{what}: {err}") if err else add(tmp, what, ref))
        elif kind == "page":
            h = min(page_height(base + ref, width), spec.get("max_h") or 6600)
            err = shoot(base + ref, tmp, width, h)
            if err:
                notes.append(f"{what}: {err}"); continue
            if shutil.which("magick") and h > 1300:
                subprocess.run(["magick", tmp, "-crop", f"{width}x1100", "+repage", os.path.join(d, "tile-%02d.png")], capture_output=True, timeout=60)
                os.remove(tmp)
                tiles = sorted(f for f in os.listdir(d) if f.startswith("tile-"))
                for i, t in enumerate(tiles):
                    add(os.path.join(d, t), f"{what}, part {i + 1} of {len(tiles)} (from {i * 1100} px down)", ref)
            else:
                add(tmp, what, ref)
        elif kind == "image":
            full = os.path.join(ROOT, ref)
            if ref.lower().endswith(".png"):
                shutil.copyfile(full, tmp); add(tmp, what)
            elif shutil.which("magick") and not ref.lower().endswith(".svg"):
                subprocess.run(["magick", full, tmp], capture_output=True, timeout=60)
                (add(tmp, what) if os.path.isfile(tmp) else notes.append(f"{what}: the picture could not be converted"))
            else:   # an SVG: drawn by the browser from the page's folder
                rel = lab_rel(ref)
                err = shoot(base + "/" + rel, tmp, width, 1100) if rel else "it is not under the pages of the Lab"
                (notes.append(f"{what}: {err}") if err else add(tmp, what, "/" + rel))
        elif kind == "pdf":
            if not shutil.which("pdftoppm"):
                notes.append("pdftoppm is not installed (it comes with poppler), so the pages of the PDF were not drawn and not looked at"); continue
            subprocess.run(["pdftoppm", "-r", "80", "-png", "-l", str(spec.get("pages") or 40), os.path.join(ROOT, ref), os.path.join(d, "pdf")], capture_output=True, timeout=300)
            pages = sorted(f for f in os.listdir(d) if f.startswith("pdf-") and f.endswith(".png"))
            if not pages:
                notes.append(f"{what}: pdftoppm drew no page")
            for i, f in enumerate(pages):
                add(os.path.join(d, f), f"{what}, page {i + 1}")

    def put(dd):
        dd["pictures"] = [p for p in dd.get("pictures") or [] if p.get("round") != rnd] + pics
        dd.setdefault("picture_notes", {})[str(rnd)] = notes
    checklib.change(cid, put)
    return pics, notes


def look_start(kind, because, page=None, target=None, specs=None, script=None):
    """Start the Painter on a figure, a page, the report's PDF or a tour of the Lab's screens. The pictures are taken
    first, in a thread; her run is queued when they are ready."""
    if kind != "tour" and open_check("look", page=page, target=target, look=kind):
        return None
    if kind == "tour" and open_check("look", look="tour"):
        return None
    if specs is None:
        specs = []
        if page:
            specs.append(dict(kind="page", ref="/" + page, what=f"the page /{page} at the owner's screen width"))
        if target and target.lower().endswith(IMAGE_EXT):
            specs.append(dict(kind="image", ref=target, what=f"the picture {target}"))
        if target and target.lower().endswith(".pdf"):
            specs.append(dict(kind="pdf", ref=target, what=f"the PDF {target}"))
    if script is None and page:
        f = os.path.join(PAGES, os.path.dirname(page), "fig.py")
        script = os.path.relpath(f, ROOT) if os.path.isfile(f) else None
    c = checklib.new("look", who="viewer", look=kind, page=page, target=target, because=because, specs=specs, script=script, pictures=[], state="pictures")
    CHECK_BUSY.add(c["id"])   # taken before the thread starts, so that the loop of checks does not start a second one
    threading.Thread(target=look_round_start, args=(c["id"], 1), daemon=True).start()
    return c


def look_round_start(cid, rnd):
    CHECK_BUSY.add(cid)
    try:
        pics, notes = take_pictures(cid, rnd)
        c = checklib.load(cid)
        if not pics:
            checklib.change(cid, lambda d: d.update(state="failed", note="no picture could be taken: " + "; ".join(notes)[:400]))
            return
        check_open_round(c, rnd, c["because"] if rnd == 1 else RULE_FIG_AGAIN, look_request(c, rnd))
    finally:
        CHECK_BUSY.discard(cid)


def look_request(c, rnd):
    tool = f"python3 {LABREL}/tools/look.py"
    what = {"figure": f"a figure that changed on the page /{c.get('page')}" if c.get("page") else f"the figure {c.get('target')}", "page": f"the page /{c.get('page')}, which a Hand of the kind \u201cfigure\u201d worked on",
            "pdf": f"the pages of the report's PDF {c.get('target')}", "tour": "the Lab's own screens, after the app was changed"}[c["look"]]
    name = f"Look review: {c.get('page') or os.path.basename(c.get('target') or '') or 'the Lab'}" if c["look"] != "tour" else "Look review: the Lab's screens"
    pics = [p for p in c["pictures"] if p["round"] == rnd]
    lst = "\n".join(f"- {p['name']}: {p['what']}. File: {p['path']}" for p in pics)
    notes = (checklib.load(c["id"]).get("picture_notes") or {}).get(str(rnd)) or []
    head = (f"The Lab started you by a rule ({c['because'] if rnd == 1 else RULE_FIG_AGAIN}). This is check {c['id']}: {what}. The Lab took these pictures at the owner's screen width "
            f"({project.config()['screen_width']} pixels) or, for a PDF, of its pages. Open each with the Read tool and look at it as a reader would:\n{lst}\n"
            + ("Pictures that could not be taken: " + "; ".join(notes) + "\n" if notes else ""))
    rec = (f"Record each finding:\n    {tool} finding {c['id']} --kind right --picture <name> --region \"<x>,<y>,<width>,<height>\" --what \"<what you see, with the words of the labels>\" --rule \"<rule of the figure guide>\"\n"
           f"    {tool} finding {c['id']} --kind judgment --picture <name> --region \"<x>,<y>,<width>,<height>\" --what \"<one sentence>\"\n"
           "right: it has one right answer (text that overlaps, a label or title cut off, text too small or too faint, a table wider than the page, a missing picture, raw markup). "
           "judgment: it needs the owner (the figure says nothing, it disagrees with its caption or with the numbers in the text). ")
    if rnd == 2:
        sent = [f for f in c["findings"] if f["round"] == 1 and f.get("sent")]
        rec = ("This is your second look, after a Hand changed the script of the figure. Look again at your findings of the first look, only these:\n"
               + "\n".join(f"- finding {f['k']}: {f['what']} (first seen on {f['picture']}, region {','.join(map(str, f['region']))})" for f in sent)
               + f"\nFor each that still fails, record it again on the new picture with --of and its number:\n    {tool} finding {c['id']} --of <k> --kind right --picture <name> --region \"<x>,<y>,<width>,<height>\" --what \"<what you see>\"\n"
               "For one that is fixed, record nothing. This is the last look: the Lab sends nothing back to a Hand again, and what still fails goes to the owner with its picture. ")
    script = f"The figure is made by the script {c['script']}. " if c.get("script") else ""
    return (head + rec + script + f"Write no report page: the Lab writes it at /look/{c['id']} with the pictures. Start with `python3 {LABREL}/tools/work.py start \"{name}\" --who viewer --note \"...\"` and close the "
            f"same entry with `python3 {LABREL}/tools/work.py done \"{name}\" --who viewer --link /look/{c['id']} --ruling fine|flag|return --reason \"<one sentence>\" --verdict \"<at most 6 words>\" --effect \"<one sentence, at most 25 words>\" --todo \"<at most 15 words, or Nothing.>\" --level fine|next|result --say \"<two or three sentences>\"`. "
            "Nobody reads your last message.")


def look_round1(c):
    check_close_round(c)
    rec = run_ruling("viewer", c["rounds"][-1]["rule_run"])
    checklib.change(c["id"], lambda d: d.update(ruling=rec.get("ruling"), reason=rec.get("reason")))
    c = checklib.load(c["id"])
    right = [f for f in c["findings"] if f["round"] == 1 and f["kind"] == "right"]
    scripted = [f for f in right if c["look"] in ("figure", "page") and (f.get("script") or c.get("script"))]
    if not scripted:
        return look_close(c["id"])
    script = scripted[0].get("script") or c["script"]
    checklib.change(c["id"], lambda d: [f.update(sent=True) for f in d["findings"] if f["k"] in {x["k"] for x in scripted}])
    pics = {p["name"]: p for p in c["pictures"]}
    items = "\n".join(f"- {f['what']}" + (f" (rule: {f['rule']})" if f.get("rule") else "") + f". Picture: {pics[f['picture']]['path']}, region x,y,width,height = {','.join(map(str, f['region']))}" for f in scripted)
    page = c.get("page") or ""
    req = (f"The Lab started you by a rule ({RULE_FIG_BACK}). The Painter looked at a figure and found what has one right answer:\n{items}\n\n"
           f"The figure is made by the script {script}. Open the pictures with the Read tool, then change the script so that these findings are gone, and change nothing else: not the data, "
           "not the numbers, not the page's text. Run the script to make the figure again (it is small; it runs on this computer). "
           f"Announce yourself with `python3 {LABREL}/tools/work.py start \"Fixing a figure: {page or script}\" --who worker --task figure --note \"...\"` and close the same entry with "
           f"`python3 {LABREL}/tools/work.py done \"Fixing a figure: {page or script}\" --who worker --note \"<what you changed>\"`. The Painter then looks once more; nothing is sent back again.")
    item = rules.put("worker", RULE_FIG_BACK, page or None, req, model=FIX_MODEL, limit_s=20 * 60)
    checklib.change(c["id"], lambda d: d.update(state="hand", hand_run=item["id"] if item else None, script=script))
    if item is None:
        look_close(c["id"])


def look_after_hand(c):
    """The Hand has ended: what it changed is taken as seen by the watch rule, and the Painter looks once more."""
    folder = os.path.join(ROOT, os.path.dirname(c["script"]))
    for f in os.listdir(folder) if os.path.isdir(folder) else []:
        watch_seen(os.path.join(folder, f))
    with WATCH_LOCK:   # the figure files are watched as "fig:" keys
        try:
            state = json.load(open(WATCH_FILE, encoding="utf-8"))
            for k in list(state):
                if k.startswith("fig:") and os.path.exists(os.path.join(PAGES, k[4:])) and inside(os.path.join(PAGES, k[4:]), folder):
                    state[k] = os.path.getmtime(os.path.join(PAGES, k[4:]))
            castlib.write_atomic(WATCH_FILE, json.dumps(state, indent=1) + "\n")
        except (OSError, ValueError):
            pass
    checklib.change(c["id"], lambda d: d.update(state="pictures"))
    look_round_start(c["id"], 2)


def look_round2(c):
    check_close_round(c)
    c = checklib.load(c["id"])
    again = {f.get("of") for f in c["findings"] if f["round"] == 2 and f.get("of")}
    checklib.change(c["id"], lambda d: [f.update(status="still fails" if f["k"] in again else "fixed") for f in d["findings"] if f["round"] == 1 and f.get("sent")])
    look_close(c["id"])


def look_close(cid):
    checklib.change(cid, lambda d: d.update(state="closed", round=None, closed=time.time()))
    c = checklib.load(cid)
    owner = [f for f in c["findings"] if f["kind"] == "judgment" or (f["round"] == 1 and not f.get("sent")) or f.get("status") == "still fails" or (f["round"] == 2 and not f.get("of"))]
    if c["look"] == "tour":
        if c["findings"]:
            n = len(c["findings"])
            tell("viewer", "The Lab's screens", f"The Painter looked at the Lab's screens after the app was changed and found {n} thing{'s' if n != 1 else ''} that cannot be read or understood. "
                 "They are listed with the pictures on the page of the check; nothing was sent to a Hand.", link=f"/look/{cid}")
        return
    if owner:
        n = len(owner)
        tell("viewer", f"Figures to decide: {c.get('page') or os.path.basename(c.get('target') or '')}",
             f"{n} finding{'s' if n != 1 else ''} of the Painter on {c.get('page') or c.get('target')} {'are' if n != 1 else 'is'} for you to decide, each with its picture"
             + (" (what a Hand could not fix in its one round, and what needs judgment)." if any(f.get("sent") for f in c["findings"]) else "."), link=f"/look/{cid}", page=c.get("page"))


def tour_specs():
    """The fixed tour of the Lab's screens: the main pages, and each drawer in its three sizes."""
    pages = [("/?home=1", "the home page"), ("/cast", "the cast"), ("/cast/main", "a character page (the Archmage)"), ("/commit", "the commit page")]
    X = exp_index() if os.path.isdir(os.path.join(PAGES, "experiments")) else {}
    if X:
        n = sorted(X)[-1]
        pages.insert(1, ("/" + X[n]["page"], "an experiment page"))
    ls = lines.load()["lines"]
    if ls:
        pages.append((f"/line/{ls[0]['id']}", "the page of an investigation"))
    specs = [dict(kind="page", ref=u, what=w, max_h=2200) for u, w in pages]
    drawers = ["archmage", "owl", "news", "work", "needs"] + ["adv:" + cid for cid in castlib.advisors()] + [m["name"] for m in machines_client()[:1]]
    for dr in drawers:
        for z in ("narrow", "half", "full"):
            specs.append(dict(kind="shot", ref=f"/?home=1&size={z}#{urllib.parse.quote(dr)}", what=f"the drawer \u201c{dr}\u201d, {z}"))
    return specs


def app_version():
    import hashlib
    h = hashlib.sha256()
    for f in ("app/server.py", "app/guard.py", "app/assets/app.js", "app/assets/app.css"):
        h.update(open(os.path.join(APP, f), "rb").read() if os.path.exists(os.path.join(APP, f)) else b"")
    return h.hexdigest()[:12]


def app_tour_due():
    """At the start of the server: has the app changed since the Painter last looked at its screens? The first start
    with this rule only notes the version and starts nothing."""
    f, v = os.path.join(STATE, "checks", "app_seen.json"), app_version()
    try:
        was = json.load(open(f, encoding="utf-8")).get("version")
    except (OSError, ValueError):
        was = None
    castlib.write_atomic(f, json.dumps(dict(version=v, t=time.time(), first=was is None)) + "\n")
    return was is not None and was != v


# ---- the Duelist
def duel_start(claims, because, page=None, file=None, left=0, surprises=()):
    """Queue the Duelist on conclusions: their text and the page or file they stand on, and nothing of the reasoning of
    whoever wrote them. Returns the entry of the queue, or None."""
    if not claims or "skeptic" not in castlib.registry():
        return None
    where = f"{LABREL}/pages/{page}" if page else file
    one = len(claims) == 1
    conc = "\n".join(f"Conclusion{'' if one else ' ' + str(i + 1)}: \u201c{s}\u201d" for i, s in enumerate(claims))
    sur = ("\nBars that came out against the expectation written before the run, as the scoring recorded them:\n" + "\n".join(f"- {s}" for s in surprises) + "\n") if surprises else ""
    name = f"Second opinion: {page or os.path.basename(file or '')}"
    req = (f"The Lab started you by a rule ({because}). Test {'this conclusion' if one else 'these conclusions, each on its own'} as your brief says. You are given "
           f"{'the conclusion' if one else 'the conclusions'} and the {'page' if page else 'file'} {'it stands' if one else 'they stand'} on, and deliberately not the reasoning of whoever wrote "
           f"{'it' if one else 'them'}: read the page, its data and its code yourself.\n\n{conc}\n{sur}\nIt stands on: {where}\n"
           + (f"({left} more changed statement{'s' if left != 1 else ''} were left out; the Lab gives you at most three at once.)\n" if left else "")
           + f"\nWrite your report as your brief says, and record each smallest run that would settle an untested rival with `python3 {LABREL}/tools/propose.py experiment ... --by skeptic`. "
           f"Start with `python3 {LABREL}/tools/work.py start \"{name}\" --who skeptic --note \"...\"" + (f" --page {page}" if page else "")
           + f"`, and close the same entry with `work.py done` with --link to your report, --ruling, --reason, the note for the owner (--verdict, --effect, --todo, --level, as in the common rules of the reviewers) and --say" + (f" and --page {page}" if page else "") + ". Nobody reads your last message.")
    return rules.put("skeptic", because, page, req, file=None if page else file)


def seen_load():
    try:
        d = json.load(open(CHECK_SEEN, encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def moments_tick():
    """The moments that start a reviewer outside the watch rule: a page was scored (the Scribe on its Reading, the
    Arithmancer when it brings a formula of its own, the Duelist when a bar came out against the expectation), and a
    Hand of the kind "figure" ended its work on a page (the Painter). The first look notes what is there and starts nothing."""
    seen = seen_load()
    first = seen is None
    seen = seen or {}
    sc, hands = seen.setdefault("scored", {}), set(seen.setdefault("hands", []))
    for name, rec in experiment.load().items():
        t = rec.get("scored") if isinstance(rec, dict) else None
        if not t or (sc.get(name) or 0) >= t:
            continue
        sc[name] = t
        if first:
            continue
        page = f"experiments/{name}/index.md"
        target = f"{LABREL}/pages/{page}"
        text = read_text(os.path.join(PAGES, page))
        span = checklib.section_span(text, "Reading")
        if span and text[span[0]:span[1]].strip():
            text_start(target, experiment.RULE_AFTER, page=page, scope="Reading")
        if has_formula(text, "experiment"):
            proof_start(target, experiment.RULE_AFTER, page=page)
        sur = [s["text"] for s in rec.get("surprises") or [] if (s.get("t") or 0) >= t - 5]
        conc = first_sentence_of(text[span[0]:span[1]]) if span else ""
        if sur and conc:
            duel_start([conc], RULE_SURPRISE, page=page, surprises=sur)
    for w in work_file():
        if w.get("who") != "worker" or w.get("task") != "figure" or not w.get("ended") or w.get("run") in hands:
            continue
        hands.add(w.get("run"))
        if first or w.get("status") != "done" or w.get("because") in (RULE_FIG_BACK,) or not w.get("page"):
            continue
        page = w["page"] if str(w["page"]).endswith(".md") else f"{w['page'].rstrip('/')}/index.md"
        if os.path.exists(os.path.join(PAGES, page)):
            look_start("page", RULE_FIG_HAND, page=page)
    seen["hands"] = sorted(hands)[-400:]
    castlib.write_atomic(CHECK_SEEN, json.dumps(seen, indent=1) + "\n")


def checks_tick():
    """Move each open check on when the run it waits for has ended."""
    for c in checklib.all_checks():
        if c["id"] in CHECK_BUSY or c.get("state") in ("closed", "failed"):
            continue
        st = c.get("state")
        if c.get("round") is not None and c["rounds"] and c["rounds"][-1].get("rule_run"):
            ended, it = run_ended(c["rounds"][-1]["rule_run"])
            if not ended:
                continue
            step = {("text", 1): text_round1, ("text", 2): text_round2, ("proof", 1): proof_round, ("look", 1): look_round1, ("look", 2): look_round2}.get((c["kind"], c["round"]))
        elif st == "writer":
            step = lambda c: text_writer(c["id"])  # noqa: E731  a server before this one stopped while the Writer wrote
        elif st == "second":
            step = lambda c: second_derivation(c["id"])  # noqa: E731
        elif st == "hand" and c.get("hand_run"):
            if not run_ended(c["hand_run"])[0]:
                continue
            step = look_after_hand
        elif st == "pictures":
            step = lambda c: look_round_start(c["id"], 1 if not c["rounds"] else c["rounds"][-1]["n"] + 1)  # noqa: E731
        else:
            continue

        def go(c=c, step=step):
            try:
                step(c)
            except Exception as e:  # noqa: BLE001
                print(f"checks: {c['id']}: {e!r}", flush=True)
                checklib.change(c["id"], lambda d: d.update(state="failed", note=repr(e)[:300]))
            finally:
                CHECK_BUSY.discard(c["id"])
        CHECK_BUSY.add(c["id"])
        threading.Thread(target=go, daemon=True).start()


# ---- the report pages of the checks, with the owner's buttons
CHECK_STATE = {"open": "the reviewer is reading", "again": "in the second look", "writer": "the Writer is rewriting the passages that need judgment", "second": "the equations are derived again", "hand": "a Hand is fixing the figure",
               "pictures": "the Lab is taking the pictures", "closed": "finished", "failed": "did not finish"}


def check_state(state, other=""):
    """A state of a check in words; the second derivation names the model that is configured."""
    return f"{castlib.second_words()} derives the equations again" if state == "second" else CHECK_STATE.get(state, other)


def check_head(c, title):
    reg = castlib.registry()
    who = reg.get(c["who"]) or {}
    rul = c.get("ruling")
    target = f'<a href="/{E(c["page"])}">{E(c["page"])}</a>' if c.get("page") else f"<code>{E(c.get('target') or '')}</code>"
    return (f'<p class="muted small"><a href="/cast/{E(c["who"])}">{E(who.get("name", c["who"]))}</a> · check {E(c["id"])} · started {E(f_when(c.get("created")))} by the rule \u201c{E(c.get("because") or "")}\u201d</p>'
            f'<h1>{E(title)}</h1><p class="lead">{target}' + (f' · section \u201c{E(c["scope"])}\u201d' if c.get("scope") not in (None, "file") else "") + "</p>"
            + f'<p>{pill_raw("good" if c.get("state") == "closed" else "bad" if c.get("state") == "failed" else "mid", check_state(c.get("state"), c.get("state") or ""))}'
            + (pill_raw(RULING_CLS.get(rul, "warn"), "ruling: " + rul) if rul else "") + (f' <span class="small">{E(c.get("reason") or "")}</span>' if c.get("reason") else "")
            + (f' <span class="small bad">{E(c.get("note") or "")}</span>' if c.get("note") else "") + "</p>")


def mark_in(text, part):
    """The text with one passage marked, escaped for HTML."""
    i = text.find(part) if part else -1
    return E(text) if i < 0 else E(text[:i]) + "<mark>" + E(part) + "</mark>" + E(text[i + len(part):])


def text_page(cid):
    import difflib
    c = checklib.load(cid)
    if not c or c.get("kind") != "text":
        return None
    o = ['<div class="check-page">', check_head(c, "Edit review" + (": proposed change" if not c.get("apply") else ""))]
    mech = [f for f in c["findings"] if f["kind"] == "mechanical" and f["round"] == 1]
    ps = c.get("passages") or []
    applied = {(a["kind"], a["ref"]): a for a in c.get("applied") or []}
    passed = [p for p in ps if p.get("passed")]
    still = [p for p in ps if p.get("passed") is False or p.get("error")]
    o.append("<h2>In short</h2><p>" + (f"{len(mech)} mechanical fix{'es' if len(mech) != 1 else ''} " + ("applied to the page" if c.get("apply") else "prepared for you; nothing was applied to the file")
                                       + f"; {len(ps)} passage{'s' if len(ps) != 1 else ''} went to the Writer once: {len(passed)} passed her second look, {len(still)} still fail{'s' if len(still) == 1 else ''} and "
                                       + ("are" if len(still) != 1 else "is") + " yours to decide.") + "</p>")
    o.append('<p class="muted small">The Lab gives a passage one round: the Writer rewrites it once and the Scribe looks once more. What still fails is shown here and is not sent back again.</p>')
    o.append("<h2>Mechanical fixes</h2>")
    if mech:
        rows = []
        for f in mech:
            a = applied.get(("mechanical", f["k"]))
            act = ""
            if a and not a.get("undone"):
                act = f'<button type="button" class="chk-act" data-act="undo" data-k="{a["k"]}">Undo</button>'
            elif a:
                act = '<span class="pill warn">undone</span>'
            elif f.get("status") == "proposed":
                act = '<span class="pill mid">in the proposed change</span>'
            elif f.get("status"):
                act = f'<span class="pill bad">{E(f["status"])}</span> <span class="small">{E(f.get("why") or "")}</span>'
            rows.append(f'<tr><td class="small">{E(f["rule"])}</td><td><del>{E(f["old"])}</del></td><td><ins>{E(f["new"])}</ins></td><td>{act}</td></tr>')
        o.append('<table class="chk"><tr><th>Rule</th><th>Before</th><th>After</th><th></th></tr>' + "".join(rows) + "</table>")
    else:
        o.append('<p class="muted">None.</p>')
    o.append("<h2>Passages sent to the Writer</h2>")
    if not ps:
        o.append('<p class="muted">None: nothing needed judgment.</p>')
    for p in ps:
        two = {f["k"]: f for f in c["findings"] if f["round"] == 2 and f.get("passage") == p["k"]}
        state = ('<span class="pill good">passed the second look</span>' + (" applied to the page" if p.get("status") == "applied" and c.get("apply") else " in the proposed change" if p.get("status") == "proposed" else f" {E(p.get('why') or '')}")
                 if p.get("passed") else '<span class="pill bad">still fails: yours to decide</span>' if p.get("passed") is False else f'<span class="pill bad">{E(p["error"])}</span>' if p.get("error") else '<span class="pill mid">waiting</span>')
        a = applied.get(("rewrite", p["k"]))
        undo = f' <button type="button" class="chk-act" data-act="undo" data-k="{a["k"]}">Undo</button>' if a and not a.get("undone") else ""
        rest = "".join(f'<li><b>{E(f["rule"])}</b>: {E(f.get("aim") or "")} <span class="small muted">(marked in the rewrite)</span></li>' for f in two.values() if f["kind"] == "judgment")
        marked = p.get("final") or p.get("rewrite") or ""
        for f in two.values():
            if f["kind"] == "judgment":
                marked_html = mark_in(marked, f["where"]); break
        else:
            marked_html = E(marked)
        o.append(f'<section class="chk-p"><h3>Passage {p["k"]} {state}{undo}</h3><p class="small">The Scribe\'s note: <b>{E(p["rule"])}</b>. A rewrite must achieve: {E(p["aim"])}</p>'
                 + (f'<p class="small muted">Written from: {E(", ".join(p["sources"]))}</p>' if p.get("sources") else "")
                 + f'<div class="chk-2"><div><h4>As it was</h4><pre class="chk-t">{E(p["where"])}</pre></div><div><h4>The Writer\'s rewrite</h4><pre class="chk-t">{marked_html}</pre></div></div>'
                 + (f'<p class="small">What still fails after the second look:</p><ul>{rest}</ul>' if rest else "") + "</section>")
    if not c.get("apply"):
        full = os.path.join(ROOT, c["target"])
        cur = read_text(full)
        new, problems = proposed_text(c, cur)
        diff = "".join(difflib.unified_diff(cur.splitlines(True), new.splitlines(True), fromfile=c["target"] + " (now)", tofile=c["target"] + " (with the change)", n=2))
        o.append("<h2>The proposed change to the file</h2><p>The file stays as it is until you press the button. " + ("" if c.get("state") in ("closed", "failed") else "The check is not finished yet. "))
        if c.get("owner_applied"):
            o.append(f'</p><p>{pill_raw("good", "applied by you at " + f_when(c["owner_applied"]))}</p>')
        else:
            o.append("</p>" + (f'<p class="bad small">{E("; ".join(problems))}</p>' if problems else "")
                     + (f'<pre class="chk-diff">{diff_html(diff)}</pre>' if diff else '<p class="muted">Nothing to change.</p>')
                     + (f'<p><button type="button" class="chk-act" data-act="apply">Apply this change to the file</button></p>' if diff and c.get("state") in ("closed", "failed") else ""))
    o.append(f'<p class="form-msg small" id="chk-msg"></p></div>')
    return shell("Edit review", "/text/" + cid, "".join(o), extra=f'<script>window.NB_CHECK = {json.dumps(dict(id=cid, kind="text"))};</script>')


def diff_html(diff):
    return "".join(f'<span class="{"d-add" if ln.startswith("+") and not ln.startswith("+++") else "d-del" if ln.startswith("-") and not ln.startswith("---") else "d-ctx"}">{E(ln)}</span>' for ln in diff.splitlines(True))


def proof_page(cid):
    c = checklib.load(cid)
    if not c or c.get("kind") != "proof":
        return None
    sec = {r["k"]: r for r in c.get("second") or []}
    o = ['<div class="check-page">', check_head(c, "Proof check"), "<h2>Equations</h2>"]
    if c.get("second_skipped"):
        o.append(f'<p class="warn">{E(c["second_skipped"])}</p>')
    elif not c.get("report"):
        o.append('<p class="muted small">This is not a file of the report, so no second derivation was asked for.</p>')
    elif c.get("second_by"):
        o.append(f'<p class="muted small">The second derivation is by {E(c["second_by"])}, in a separate call that sees the text and not her derivation.'
                 + (" It is of the same model family as the Arithmancer, so it is a weaker check than one by another family." if c["second_by"].startswith("Claude") else "") + "</p>")
    eqs = c.get("equations") or []
    if eqs:
        head = "<tr><th>Equation</th><th>As written</th><th>Her derivation</th>" + ("<th>Second derivation</th>" if c.get("report") else "") + "<th>Verdict</th></tr>"
        rows = []
        for e in eqs:
            s = sec.get(e["k"]) or {}
            v, cls = verdict(e, s if c.get("report") else None)
            col3 = ""
            if c.get("report"):
                col3 = f'<td>{("\\(" + E(s["derived"]) + "\\)") if s.get("derived") else ""}<p class="small muted">{E(s.get("reason") or s.get("error") or ("waiting" if c.get("state") != "closed" else ""))}</p></td>'
            rows.append(f'<tr><td>{E(e["label"])}</td><td>\\({E(bare_math(e["written"]))}\\)</td><td>\\({E(bare_math(e["derived"]))}\\)<p class="small muted">{E(e.get("note") or "")}</p></td>{col3}<td>{pill_raw(cls, v)}</td></tr>')
        o.append('<table class="chk eq">' + head + "".join(rows) + "</table>")
    else:
        o.append('<p class="muted">She recorded no equation.</p>')
    o.append("<h2>Symbols against the notation page</h2>")
    sy = c.get("symbols") or []
    o.append(('<table class="chk"><tr><th>As written</th><th>Proposed line</th><th>Why</th></tr>' + "".join(f'<tr><td><del>{E(s["old"])}</del></td><td><ins>{E(s["new"])}</ins></td><td class="small">{E(s["why"])}</td></tr>' for s in sy) + "</table>"
              '<p class="muted small">Nothing she finds is changed without you: these lines are proposals.</p>') if sy else '<p class="muted">None.</p>')
    o.append("</div>")
    return shell("Proof check", "/proof/" + cid, "".join(o))


def png_size(path):
    """(width, height) of a PNG file from its header, or None."""
    import struct
    try:
        with open(path or "", "rb") as fh:
            hd = fh.read(24)
    except OSError:
        return None
    return struct.unpack(">II", hd[16:24]) if hd[:8] == b"\x89PNG\r\n\x1a\n" else None


def look_region(region, size):
    """A finding's region as integers (x, y, w, h) in the picture's pixels, clamped to the picture; None when there is
    none or it cannot be read. The region is stored as a list [x, y, w, h], in older checks also as the string
    "[x, y, w, h]" or an object {x, y, w, h}."""
    r = region
    if isinstance(r, str):
        r = re.findall(r"-?\d+(?:\.\d+)?", r)
    elif isinstance(r, dict):
        r = [r.get(k, r.get(k2)) for k, k2 in (("x", "left"), ("y", "top"), ("w", "width"), ("h", "height"))]
    try:
        x, y, w, h = (int(round(float(v))) for v in r)
    except (TypeError, ValueError):
        return None
    if not size:
        return None
    W, H = size
    x0, y0, x1, y1 = max(0, min(x, W)), max(0, min(y, H)), max(0, min(x + w, W)), max(0, min(y + h, H))
    return (x0, y0, x1 - x0, y1 - y0) if x1 - x0 >= 2 and y1 - y0 >= 2 else None


LOOK_MARGIN = 120   # pixels of context around a finding's region in its crop


def look_page(cid):
    c = checklib.load(cid)
    if not c or c.get("kind") != "look":
        return None
    pics = {p["name"]: p for p in c.get("pictures") or [] if p.get("name")}
    for f in c.get("findings") or []:   # a finding may name a picture that the list does not hold (an older check)
        if f.get("picture") and f["picture"] not in pics:
            pics[f["picture"]] = dict(name=f["picture"], path=os.path.join(checklib.DIR, cid, f["picture"]), what="")
    sizes = {n: png_size(p.get("path") or os.path.join(checklib.DIR, cid, n)) for n, p in pics.items()}
    title = {"tour": "Look review: the Lab's screens", "pdf": "Look review: the report's PDF"}.get(c.get("look"), "Look review")
    src = lambda n: f"/checks/{E(cid)}/{E(n)}"  # noqa: E731
    reg = castlib.registry()
    who = reg.get(c.get("who") or "viewer") or {}
    fs = sorted(c.get("findings") or [], key=lambda f: (0 if f.get("kind") == "right" else 1, f.get("round") or 1, f.get("k") or 0))
    nr, nj = sum(f.get("kind") == "right" for f in fs), sum(f.get("kind") != "right" for f in fs)
    looked = ({"tour": "the Lab's screens (fixed tour)"}.get(c.get("look"))
              or (f'<a href="/{E(c["page"])}">{E(c["page"])}</a>' if c.get("page") else f"<code>{E(c.get('target') or '')}</code>" if c.get("target") else "not recorded"))
    rul = c.get("ruling")
    st = c.get("state")
    stat = lambda k, v, cls="": f'<div class="lk-stat {cls}"><span>{k}</span><b>{v}</b></div>'  # noqa: E731
    o = ['<div class="check-page look-page">',
         f'<p class="muted small"><a href="/cast/{E(c.get("who") or "viewer")}">{E(who.get("name", c.get("who") or "the Painter"))}</a> · check {E(cid)}'
         + (f' · started by the rule \u201c{E(c["because"])}\u201d' if c.get("because") else "") + "</p>",
         f"<h1>{E(title)}</h1>",
         '<div class="lk-head">' + stat("Looked at", looked, "wide") + stat("When", E(eu_when(c.get("created"), year=True)) if c.get("created") else "not recorded")
         + stat("Pictures", str(len(pics))) + stat("One right answer", str(nr), "right" if nr else "") + stat("Your judgment", str(nj), "judgment" if nj else "")
         + stat("Ruling", E(rul) if rul else "none yet", "rul-" + RULING_CLS.get(rul, "mid") if rul else "")
         + "</div>",
         '<p class="lk-sub">' + pill_raw("good" if st == "closed" else "bad" if st == "failed" else "mid", check_state(st, st or "state not recorded"))
         + (f' <span>{E(c.get("reason") or "")}</span>' if c.get("reason") else "") + (f' <span class="small bad">{E(c.get("note") or "")}</span>' if c.get("note") else "") + "</p>"]
    for rnd, notes in sorted((c.get("picture_notes") or {}).items()):
        if notes:
            o.append(f'<p class="warn small">Pictures of round {E(rnd)} that could not be taken: {E("; ".join(notes))}</p>')
    words = {"right": "one right answer", "judgment": "your judgment"}
    data_f = []
    o.append(f'<h2 id="findings">Findings</h2>' + ("" if fs else '<p class="muted">None.</p>'))
    if fs:
        o.append('<p class="muted small">Each finding shows the part of the picture it is about, outlined. Click it to see the whole picture.</p><div class="lk-list">')
    for i, f in enumerate(fs):
        n = f.get("picture") or ""
        p, size = pics.get(n) or {}, sizes.get(n)
        kind = "right" if f.get("kind") == "right" else "judgment"
        r = look_region(f.get("region"), size)
        data_f.append(dict(k=f.get("k"), kind=kind, picture=n, region=list(r) if r else None, what=f.get("what") or "", rule=f.get("rule") or ""))
        if not size:
            crop = f'<span class="lk-none">The picture {E(n)} is not kept.</span>'
        elif r:
            x, y, w, h = r
            W, H = size
            x0, y0 = max(0, x - LOOK_MARGIN), max(0, y - LOOK_MARGIN)
            cw, ch = min(W, x + w + LOOK_MARGIN) - x0, min(H, y + h + LOOK_MARGIN) - y0
            pc = lambda a, b: f"{100 * a / b:.3f}%"  # noqa: E731
            crop = (f'<span class="lk-cv" style="aspect-ratio:{cw}/{ch};width:min(100%,{cw}px,calc(20rem*{cw / ch:.4f}))">'
                    f'<img src="{src(n)}" alt="" loading="lazy" style="width:{pc(W, cw)};left:{pc(-x0, cw)};top:{pc(-y0, ch)}">'
                    f'<span class="lk-box" style="left:{pc(x - x0, cw)};top:{pc(y - y0, ch)};width:{pc(w, cw)};height:{pc(h, ch)}"></span></span>')
        else:
            crop = f'<span class="lk-cv lk-full" style="aspect-ratio:{size[0]}/{size[1]}"><img src="{src(n)}" alt="" loading="lazy"></span><span class="lk-nor small">no region marked</span>'
        stx = f.get("status") or ("sent to a Hand" if f.get("sent") else "")
        own = f.get("owner")
        btn = (f'<span class="pill {"good" if own == "agreed" else "warn"}">{E(own)}</span>' + (f' <span class="small">{E(f.get("owner_why") or "")}</span>' if f.get("owner_why") else "") if own else
               f'<span class="look-v"><button type="button" class="chk-act" data-act="agreed" data-k="{f.get("k")}">agreed</button><input class="look-why" type="text" placeholder="why it is not a problem (one line)" aria-label="Why it is not a problem"><button type="button" class="chk-act quiet" data-act="notproblem" data-k="{f.get("k")}">not a problem</button></span>')
        meta = [f"{E(n)}" + (f": {E(p.get('what'))}" if p.get("what") else "")]
        if (f.get("round") or 1) > 1:
            meta.append(f"round {f['round']}")
        if f.get("of"):
            meta.append(f"of finding {f['of']}")
        o.append(f'<article class="lk-card {kind}" id="finding-{E(str(f.get("k")))}"><button type="button" class="lk-crop" data-lb-f="{i}" aria-label="Open the whole picture {E(n)} for finding {E(str(f.get("k")))}">{crop}</button>'
                 f'<div class="lk-txt"><p class="lk-tags"><span class="lk-tag {kind}">{words[kind]}</span>'
                 + (f" {pill_raw('good' if stx == 'fixed' else 'bad' if stx == 'still fails' else 'mid', stx)}" if stx else "") + f'<span class="lk-k">#{E(str(f.get("k")))}</span></p>'
                 f'<p class="lk-what">{E(f.get("what") or "")}</p>'
                 + (f'<p class="lk-rule"><span>Rule</span> {E(f["rule"])}</p>' if f.get("rule") else "")
                 + f'<p class="small muted">{" · ".join(meta)}</p>{btn}</div></article>')
    if fs:
        o.append("</div>")
    marks = {}
    for f in data_f:
        marks.setdefault(f["picture"], []).append(f["kind"])
    data_p = [dict(name=n, src=f"/checks/{cid}/{n}", what=p.get("what") or "", url=p.get("url"), w=(sizes.get(n) or (0, 0))[0], h=(sizes.get(n) or (0, 0))[1]) for n, p in pics.items()]
    o.append('<h2 id="pictures">All pictures</h2><p class="muted small">' + f"{len(pics)} picture{'s' if len(pics) != 1 else ''}; a mark shows how many findings a picture has. "
             "Kept with the check in the Lab's state, not in git.</p><div class=\"lk-grid\">")
    for i, (n, p) in enumerate(pics.items()):
        m = marks.get(n) or []
        badge = (f'<span class="lk-badge {"right" if "right" in m else "judgment"}" title="{len(m)} finding{"s" if len(m) != 1 else ""}">{len(m)}</span>' if m else "")
        o.append(f'<button type="button" class="lk-th{" has" if m else ""}" data-lb-p="{i}" aria-label="Open {E(n)}">'
                 + (f'<img src="{src(n)}" alt="" loading="lazy">' if sizes.get(n) else '<span class="lk-none">not kept</span>')
                 + f'{badge}<span class="small"><b>{E(n[:-4] if n.endswith(".png") else n)}</b> {E(p.get("what") or "")}</span></button>')
    o.append("</div>")
    o.append('<p class="form-msg small" id="chk-msg"></p></div>')
    look = json.dumps(dict(pics=data_p, finds=data_f)).replace("</", "<\\/")
    return shell(title, "/look/" + cid, "".join(o), toc=[("findings", "Findings"), ("pictures", "All pictures")] if fs else (),
                 extra=f'<script>window.NB_CHECK = {json.dumps(dict(id=cid, kind="look"))}; window.NB_LOOK = {look};</script>')


def look_verdict(cid, k, v, why):
    """The owner's word on one finding of the Painter. "not a problem" needs one line of why, which becomes a dated
    line of the figure guide under "Learned from reviews" and a lesson of the Painter."""
    c = checklib.load(cid)
    f = next((f for f in (c or {}).get("findings") or [] if f.get("k") == k), None)
    if not f:
        return dict(error="There is no such finding.")
    if v not in ("agreed", "not a problem"):
        return dict(error="The word is agreed or not a problem.")
    why = " ".join(str(why or "").split())[:300]
    if v == "not a problem":
        if not why:
            return dict(error="Say in one line why it is not a problem.")
        day = eu_date(time.localtime())
        guide = os.path.join(PAGES, "guide", "figures.md")
        text = read_text(guide).rstrip("\n")
        line = f"- {day}: {why} (the Painter had flagged: {f['what'][:160].rstrip('.')})"
        text = (text + "\n" if re.search(r"^## Learned from reviews[ \t]*$", text, re.M) else text + "\n\n## Learned from reviews\n\nWhat the owner said was not a problem in a finding of the Painter, one line each.\n\n") + line + "\n"
        castlib.write_atomic(guide, text)
        viewer = castlib.registry().get("viewer") or {}
        if viewer.get("lessons"):
            les = os.path.join(ROOT, viewer["lessons"])
            base = read_text(les).rstrip("\n") or "# Lessons for the Painter"
            castlib.write_atomic(les, base + ("\n" if base.splitlines()[-1].startswith("- ") else "\n\n") + f"- {day}: Not a problem: {f['what'][:160].rstrip('.')}. Why: {why}\n")
    checklib.change(cid, lambda d: next(x for x in d["findings"] if x["k"] == k).update(owner=v, owner_why=why or None, owner_t=time.time()))
    return dict(ok=True)


def owner_refusal(handler):
    """None when this request may be the owner's own click, else the reason: the same checks as the other buttons
    only the owner presses (the Lab's own address, no agent of the Lab above the sender, a page of the Lab)."""
    try:
        pid = peer_pid(handler.client_address[1], handler.server.server_address[1]) if sys.platform.startswith("linux") else None
    except Exception:  # noqa: BLE001
        pid = None
    who = agent_origin(pid) if pid else None
    if who:
        return f"Refused: only the owner does this ({who})."
    if (handler.headers.get("Sec-Fetch-Site") or "") != "same-origin":
        return "Refused: the request was not sent by a browser from the Lab's own page. Press the button on the page."
    return None


def check_post(handler, kind, cid, act, q):
    err = owner_refusal(handler)
    if err:
        return dict(error=err)
    if kind == "text" and act == "undo":
        return text_undo(cid, q.get("k"))
    if kind == "text" and act == "apply":
        return text_apply_proposed(cid)
    if kind == "look" and act in ("agreed", "notproblem"):
        return look_verdict(cid, q.get("k"), "agreed" if act == "agreed" else "not a problem", q.get("why"))
    return dict(error="No such action.")


def checks_html(who):
    """On a reviewer's page: the latest checks of this reviewer, with links to their pages."""
    kind = {"editor": "text", "proof": "proof", "viewer": "look"}.get(who)
    if not kind:
        return ""
    cs = checklib.all_checks(kind)[:25]
    url = {"text": "/text/", "proof": "/proof/", "look": "/look/"}[kind]
    rows = "".join(f'<li><a href="{url}{E(c["id"])}">{E(c.get("page") or c.get("target") or c.get("look") or c["id"])}</a> {pill_raw("good" if c.get("state") == "closed" else "bad" if c.get("state") == "failed" else "mid", check_state(c.get("state"), ""))}'
                   f'<span class="muted small">{E(f_when(c.get("created")))} · {E(c.get("because") or "")}</span></li>' for c in cs)
    return ('<section><h2 id="checks">Checks</h2><p class="muted small">The checks the Lab started by a rule, newest first. Each page shows what was found and what the Lab did with it.</p>'
            + (f'<ul class="list threads">{rows}</ul>' if rows else '<p class="muted">None yet.</p>') + "</section>")


def settings_page():
    """/settings, the link at the bottom of the left panel: the Lab's own pages, which the panel does not list (the
    cast, the rules and the guide, reviews and cards, open items)."""
    ex = lambda rel: os.path.exists(os.path.join(PAGES, rel))  # noqa: E731

    def items(pairs):
        return '<ul class="set-l">' + "".join(f'<li><a href="{E(u)}">{E(t)}</a>' + (f' <span class="muted">{E(n)}</span>' if n else "") + "</li>" for u, t, n in pairs) + "</ul>"

    def md_in(folder):
        d = os.path.join(PAGES, folder)
        return sorted(((f"/{folder}/{n}", title_of(os.path.join(d, n)), "") for n in os.listdir(d) if n.endswith(".md") and n != "index.md"), key=lambda x: x[1].lower()) if os.path.isdir(d) else []
    reg = castlib.registry()
    cast = [("/cast", "The cast", "every character, its portrait and lessons")] + ([("/guide/cast.md", "Who does what", "the guide's page on the cast")] if ex("guide/cast.md") else [])
    cast += sorted(((f"/cast/{cid}", c["name"], "") for cid, c in reg.items()), key=lambda x: x[1].lower())
    guide = ([("/guide/index.md", title_of(os.path.join(PAGES, "guide/index.md")), "the front page of the guide")] if ex("guide/index.md") else []) + md_in("guide")
    o = ['<h1>Lab settings and manual</h1><p class="lead muted">The pages of the Lab itself: who works here, the rules they follow, what the reviewers wrote. The panel on the left keeps to the research.</p>']
    o.append('<div class="set-grid"><section><h2 id="cast">The cast</h2>' + items(cast) + "</section>")
    o.append('<section><h2 id="guide">Rules and guide</h2>' + items(guide) + "".join(f"<h3>{head}</h3>" + items(md_in(sub)) for sub, head in (("guide/briefs", "Briefs"), ("guide/lessons", "Lessons")) if md_in(sub)) + "</section>")
    rv = ([("/reviews/index.md", "Reviews", "the front page")] if ex("reviews/index.md") else []) + [(u, t, "") for u, t in section_pages("reviews")]
    cd = ([("/cards/index.md", "Cards", "the front page")] if ex("cards/index.md") else []) + [(u, t, "") for u, t in section_pages("cards")]
    nflags = len(cards.open_flags())
    o.append('<section><h2 id="reviews">Reviews and cards</h2>' + items(rv) + "<h3>Cards</h3>" + items(cd) + (f'<p class="muted small">{nflags} open flag{"s" if nflags != 1 else ""} on the cards.</p>' if nflags else "") + "</section>")
    oi = ([("/open-items.md", "Open items", "what is still to be done")] if ex("open-items.md") else []) + [("/open-items/old", "Old items", "the owner's three choices"), ("/proposals", "Proposals", "runs proposed by the Duelist and others")]
    o.append('<section><h2 id="open">Open items</h2>' + items(oi) + "</section>")
    other = [("/experiments/index.md", "All experiments", ""), ("/findings/index.md", "Findings, front page", ""), ("/log/index.md", "The diary, front page", ""),
             ("/line/", "All investigations", ""), ("/notation/log", "Notation changes", "the log of the notation page"), ("/commit", "Commit", "proposed commits"), ("/machines", "Machines", "")]
    o.append('<section><h2 id="other">Other pages of the Lab</h2>' + items([x for x in other if not x[0].endswith(".md") or ex(x[0].lstrip("/"))]) + "</section></div>")
    return shell("Lab settings and manual", "/settings", '<div class="set-page">' + "".join(o) + "</div>")


def proposals_page():
    import propose
    items = propose.load()[::-1]
    rows = []
    for i in items:
        page = i.get("page") or ""
        link = f'<a href="/{E(page)}">{E(title_of(os.path.join(PAGES, page)) if page.endswith(".md") else page)}</a>' if os.path.exists(os.path.join(PAGES, page)) and page else E(page)
        rows.append(f'<tr><td class="num small">{E(f_when(i.get("t")))}</td><td><b>{E(i["question"])}</b>' + (f'<p class="small muted">Rival: {E(i["rival"])}</p>' if i.get("rival") else "")
                    + f'</td><td class="small">{E(i["bar"])}</td><td class="num">{i["minutes"]:g} min</td><td class="small"><code>{E(i["script"])}</code></td><td class="small">{link}</td>'
                    f'<td>{pill_raw("mid", i.get("state") or "proposed")}</td></tr>')
    body = ('<h1>Proposals</h1><p class="lead">The smallest runs that would settle a rival explanation, as the Duelist names them. A proposal is only a proposal: it becomes an experiment '
            'through the usual page, the Judge and your approval.</p>'
            + ('<table class="chk"><tr><th>When</th><th>What it would settle</th><th>Bar</th><th>Length</th><th>Script</th><th>Page</th><th></th></tr>' + "".join(rows) + "</table>" if rows else
               '<p class="muted">No proposal yet.</p>') + f'<p class="muted small">Recorded with <code>{E(LABREL)}/tools/propose.py</code>; kept in <code>{E(LABREL)}/state/proposals.json</code>.</p>')
    return shell("Proposals", "/proposals", body)


def proposals_for(names):
    """The proposals that concern one of these experiment pages (folder names), for the page of a line."""
    import propose
    pages = {f"experiments/{n}/index.md" for n in names}
    return [i for i in propose.load()[::-1] if i.get("page") in pages]


# ------------------------------------------------------------------ only the owner's own click approves
# The approve button of an experiment page is the owner's act. The endpoint refuses what can be told to come from
# anyone else: (1) a request whose sending process, or any process above it, was started by the Lab or carries the
# Lab's agent environment (LAB_SENT_BY, LAB_RULE_RUN, LAB_TURN, LAB_ADVISOR, LAB_EXPERIMENT, LAB_JOB), read from /proc on Linux
# by the port the request came from; (2) a request without a one-time token that the server writes only into an
# experiment page it serves to a browser (a request for a page that a browser sends as a document), bound to that
# page and good for one use within a day; (3) a request that a browser did not send from the Lab's own page
# (Sec-Fetch-Site: same-origin). A program that pretends to be a browser and runs outside the Lab is not caught by
# (1) to (3): the terminal session of Claude Code is not bound by these rules yet. The override with a stated reason
# (`experiment.py launch --force "<reason>"`) is the only other route, and it shows on the page in amber.
REQ = threading.local()
APPROVE_TOKENS = {}   # token: (experiment folder, time given)
AGENT_MARKS = (b"LAB_SENT_BY=", b"LAB_RULE_RUN=", b"LAB_TURN=", b"LAB_ADVISOR=", b"LAB_EXPERIMENT=", b"LAB_JOB=")


def approve_token(name):
    """A token for the approve button of this page, or "" when the page is not being served to a browser."""
    if not getattr(REQ, "browser", False):
        return ""
    import secrets
    now = time.time()
    for k in [k for k, (_, t) in APPROVE_TOKENS.items() if now - t > 86400]:
        APPROVE_TOKENS.pop(k, None)
    while len(APPROVE_TOKENS) > 500:
        APPROVE_TOKENS.pop(next(iter(APPROVE_TOKENS)))
    tok = secrets.token_urlsafe(18)
    APPROVE_TOKENS[tok] = (name, now)
    return tok


def peer_pid(client_port, server_port):
    """The process that holds the client end of a connection to this server, from /proc (Linux); None if not found."""
    want_l, want_r, inode = f":{client_port:04X}", f":{server_port:04X}", None
    for f in ("/proc/net/tcp", "/proc/net/tcp6"):
        for ln in read_text(f).splitlines()[1:]:
            parts = ln.split()
            if len(parts) > 9 and parts[1].endswith(want_l) and parts[2].endswith(want_r):
                inode = parts[9]; break
        if inode:
            break
    if not inode or inode == "0":
        return None
    target = f"socket:[{inode}]"
    for pid in (d for d in os.listdir("/proc") if d.isdigit()):
        try:
            for fd in os.listdir(f"/proc/{pid}/fd"):
                if os.readlink(f"/proc/{pid}/fd/{fd}") == target:
                    return int(pid)
        except OSError:
            continue
    return None


def agent_origin(pid):
    """Words naming the Lab's agent above this process, or None: the process or one above it carries the Lab's
    agent environment, or is a run the Lab started."""
    started = {ARCH_RUN["proc"].pid} if ARCH_RUN.get("proc") else set()
    started |= {i.get("pid") for i in rules.load() if i.get("status") == "running" and i.get("pid")}
    seen = 0
    while pid and pid > 1 and seen < 64:
        seen += 1
        try:
            env = open(f"/proc/{pid}/environ", "rb").read()
            stat = open(f"/proc/{pid}/stat", "rb").read().decode("utf-8", "replace")
        except OSError:
            return None
        hit = next((m.decode()[:-1] for m in AGENT_MARKS if env.startswith(m) or b"\0" + m in env), None)
        if hit or pid in started:
            return f"process {pid} " + (f"carries the Lab's agent environment ({hit})" if hit else "is a run the Lab started")
        pid = int(stat.rsplit(")", 1)[1].split()[1])
    return None


def approve_refusal(handler, name, token):
    """None when this request may approve, else the reason in words. See the comment above."""
    try:
        pid = peer_pid(handler.client_address[1], handler.server.server_address[1]) if sys.platform.startswith("linux") else None
    except Exception:  # noqa: BLE001
        pid = None
    who = agent_origin(pid) if pid else None
    if who:
        return ("Refused: this request comes from an agent of the Lab (" + who + "). Only the owner's own click on the page approves. "
                "An agent reports that the page waits for approval and stops; the only other route is the override with a stated reason, "
                "experiment.py launch --force \"<reason>\", which shows on the page in amber.")
    got = APPROVE_TOKENS.pop(token, None) if isinstance(token, str) and token else None
    if not got or got[0] != name or time.time() - got[1] > 86400:
        return "Refused: the request does not carry the token of the page as it was shown in a browser. Load the page again and press the button."
    if (handler.headers.get("Sec-Fetch-Site") or "") != "same-origin":
        return "Refused: the request was not sent by a browser from the Lab's own page. Press the button on the page."
    return None


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, ctype="text/html; charset=utf-8", code=200, keep=0):
        """keep: for how many seconds the browser may use its copy; 0 for everything that can change at any moment."""
        b = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", f"max-age={keep}" if keep else "no-store"); self.end_headers(); self.wfile.write(b)

    def local(self):
        """Only a browser on this computer that opened the Lab by its own address is answered: the Host header must be
        the Lab's address (a page of another site that reaches 127.0.0.1 through its own name is refused), and a
        request that names an Origin must name the Lab too."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        origin = self.headers.get("Origin")
        if host not in ("127.0.0.1", "localhost") or (origin and urllib.parse.urlparse(origin).hostname not in ("127.0.0.1", "localhost")):
            self.send(json.dumps(dict(error="not allowed")), "application/json", code=403)
            return False
        return True

    def do_POST(self):
        if not self.local():
            return
        path = urllib.parse.urlparse(self.path).path
        m = re.fullmatch(r"/api/cast/([a-z]+)/([a-z]+)", path)
        x = re.fullmatch(r"/api/experiment/([A-Za-z0-9][A-Za-z0-9_-]*)/approve", path)
        v = re.fullmatch(r"/api/advisor/([a-z]+)/([a-z]+)", path)
        lp = re.fullmatch(r"/api/line/([a-z0-9-]+)/([a-z-]+)", path)
        ckp = re.fullmatch(r"/api/check/(text|look)/([a-z0-9]+)/([a-z]+)", path)
        ncp = re.fullmatch(r"/api/notation/([a-z0-9-]{6,40})/([a-z]+)", path)
        flp = re.fullmatch(r"/api/flag/([a-z0-9][a-z0-9_-]*-\d+)/(fix|putoff)", path)
        plp = re.fullmatch(r"/api/line/([a-z0-9-]+)/plan", path)
        fdp = re.fullmatch(r"/api/finding/([a-z0-9-]+)/(confirm|plan)", path)
        if fdp:   # the owner's two buttons on a finding page: confirm its level, have a test of an objection planned
            try:
                q = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0) or b"{}")
                q = q if isinstance(q, dict) else {}
                r = (findings_web.confirm_post if fdp.group(2) == "confirm" else findings_web.plan_post)(self, fdp.group(1), q)
            except Exception as e:  # noqa: BLE001
                r = dict(error=repr(e)[:300])
            return self.send(json.dumps(r), "application/json", code=403 if str(r.get("error") or "").startswith("Refused") else 200)
        if plp:   # the owner's "Have this planned" on an option of an investigation page
            try:
                q = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0) or b"{}")
                r = plan_post(self, plp.group(1), q if isinstance(q, dict) else {})
            except Exception as e:  # noqa: BLE001
                r = dict(error=repr(e)[:300])
            return self.send(json.dumps(r), "application/json", code=403 if str(r.get("error") or "").startswith("Refused") else 200)
        if flp:   # the owner's two buttons on the page of a flag
            try:
                q = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0) or b"{}")
                r = flag_post(self, flp.group(1), flp.group(2), q if isinstance(q, dict) else {})
            except Exception as e:  # noqa: BLE001
                r = dict(error=repr(e)[:300])
            return self.send(json.dumps(r), "application/json", code=403 if str(r.get("error") or "").startswith("Refused") else 200)
        if ncp:   # the owner's buttons on the page of a notation change set: agree, decline, undo, write back to her
            try:
                q = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0) or b"{}")
                r = notation_web.post(self, ncp.group(1), ncp.group(2), q if isinstance(q, dict) else {})
            except Exception as e:  # noqa: BLE001
                r = dict(error=repr(e)[:300])
            return self.send(json.dumps(r), "application/json", code=403 if str(r.get("error") or "").startswith("Refused") else 200)
        if ckp:   # the owner's buttons on the page of a check: undo a fix, apply the prepared change, agreed or not a problem
            try:
                q = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0) or b"{}")
                r = check_post(self, ckp.group(1), ckp.group(2), ckp.group(3), q if isinstance(q, dict) else {})
            except Exception as e:  # noqa: BLE001
                r = dict(error=repr(e)[:300])
            return self.send(json.dumps(r), "application/json", code=403 if str(r.get("error") or "").startswith("Refused") else 200)
        js = re.fullmatch(r"/api/jobs/(j[0-9a-f]{7})/stop", path)
        if path not in ("/api/ask", "/api/archmage", "/api/archmage/new", "/api/archmage/stop", "/api/archmage/unwait", "/api/commit", "/api/commit/push", "/api/needs/dismiss", "/api/needs/finish", "/api/open-items") and not m and not x and not v and not lp and not js:
            return self.send("not found", code=404)
        try:
            q = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0) or b"{}")
            if path == "/api/commit":   # the owner pressed Commit: exactly the ticked files, with the message in the box
                q = q if isinstance(q, dict) else {}
                files = q.get("files") if isinstance(q.get("files"), list) else []
                with COMMIT_LOCK:
                    r = commitlib.do_commit([f for f in files if isinstance(f, str)], q.get("message") if isinstance(q.get("message"), str) else "", q.get("staged") if q.get("staged") in ("include", "leave") else None,
                                            q.get("token") if isinstance(q.get("token"), str) else None)
                return self.send(json.dumps(r), "application/json")
            if path == "/api/needs/dismiss":   # the owner takes an item off the list of what needs them
                try:
                    pid = peer_pid(self.client_address[1], self.server.server_address[1]) if sys.platform.startswith("linux") else None
                except Exception:  # noqa: BLE001
                    pid = None
                who = agent_origin(pid) if pid else None
                if who:
                    return self.send(json.dumps(dict(error=f"Refused: only the owner dismisses an item ({who}).")), "application/json", code=403)
                key = q.get("key") if isinstance(q, dict) else None
                if not isinstance(key, str) or not key:
                    return self.send(json.dumps(dict(error="no item named")), "application/json")
                needs_dismiss(key)
                return self.send(json.dumps(dict(ok=True)), "application/json")
            if path == "/api/needs/finish":   # the owner's "Have it finished" on an item that did not finish: to the Archmage, as their message
                try:
                    pid = peer_pid(self.client_address[1], self.server.server_address[1]) if sys.platform.startswith("linux") else None
                except Exception:  # noqa: BLE001
                    pid = None
                who = agent_origin(pid) if pid else None
                if who:
                    return self.send(json.dumps(dict(error=f"Refused: only the owner hands an item to the Archmage ({who}).")), "application/json", code=403)
                q = q if isinstance(q, dict) else {}
                r = needs_finish(q.get("key"), q.get("job") if isinstance(q.get("job"), dict) else None)
                return self.send(json.dumps(r), "application/json")
            if path == "/api/open-items":   # the owner's choice on an old item, or asking the Chatelaine to look now
                return self.send(json.dumps(open_items_post(self, q if isinstance(q, dict) else {})), "application/json")
            if path == "/api/commit/push":   # the second button: the current branch to its upstream, nothing else
                with COMMIT_LOCK:
                    r = commitlib.do_push()
                return self.send(json.dumps(r), "application/json")
            if x:   # the owner has seen the bars and the setup of this page as they were shown, and lets it start
                q = q if isinstance(q, dict) else {}
                err = approve_refusal(self, x.group(1), q.get("token"))
                if err:
                    print(f"approve {x.group(1)}: {err[:160]}", flush=True)
                    return self.send(json.dumps(dict(error=err)), "application/json", code=403)
                err = experiment.approve(x.group(1), dict(bars_hash=q.get("bars_hash") or None, cost_hash=q.get("cost_hash") or None))
                if not err:   # the command stored by `experiment.py ready`, never anything of this request, starts if nothing else is missing
                    try:
                        lab_launch(x.group(1))
                    except Exception:  # noqa: BLE001  the next look at the experiments tries again
                        pass
                return self.send(json.dumps(dict(error=err) if err else dict(ok=True)), "application/json")
            if lp:   # the owner decides on a line of inquiry, on its page
                r = line_post(self, lp.group(1), lp.group(2), q if isinstance(q, dict) else {})
                return self.send(json.dumps(r), "application/json", code=403 if str(r.get("error") or "").startswith("Refused") else 200)
            if m:
                return self.send(json.dumps(cast_post(m.group(1), m.group(2), q if isinstance(q, dict) else {})), "application/json")
            if v:
                return self.send(json.dumps(adv_post(v.group(1), v.group(2), q if isinstance(q, dict) else {})), "application/json")
            if path == "/api/archmage":   # a message of the owner: a turn now, or it waits for the end of the current one
                text = str(q.get("text") or "").strip()
                if not text:
                    return self.send(json.dumps(dict(error="empty message")), "application/json")
                arch_message(text)
                time.sleep(0.15)
                return self.send(json.dumps(arch_view()), "application/json")
            if path == "/api/archmage/unwait":   # the owner takes back a message that still waits
                ok = arch_unwait(str(q.get("id") or ""))
                return self.send(json.dumps(dict(arch_view(), **({} if ok else dict(error="That message was already delivered.")))), "application/json")
            if js:   # the owner's Stop on a job in the chat
                try:
                    pid = peer_pid(self.client_address[1], self.server.server_address[1]) if sys.platform.startswith("linux") else None
                except Exception:  # noqa: BLE001
                    pid = None
                who = agent_origin(pid) if pid else None
                if who:
                    return self.send(json.dumps(dict(error=f"Refused: only the owner stops a job from the chat ({who}).")), "application/json", code=403)
                err = job_stop(js.group(1))
                return self.send(json.dumps(dict(error=err) if err else dict(ok=True)), "application/json")
            if path == "/api/archmage/stop":
                ARCH_RUN["stopped"] = True
                if ARCH_RUN.get("proc"):
                    ARCH_RUN["proc"].terminate()
                return self.send(json.dumps(dict(ok=True)), "application/json")
            if path == "/api/archmage/new":
                if ARCH_RUN["busy"]:
                    return self.send(json.dumps(dict(error="Stop him first.")), "application/json")
                with ARCH_LOCK:
                    arch_save(dict(session=None, started=False, chat=[], waiting=[]))
                return self.send(json.dumps(arch_view()), "application/json")
            page = os.path.normpath(str(q.get("page") or "").lstrip("/"))
            if page.startswith("..") or not page.endswith(".md") or not os.path.exists(os.path.join(PAGES, page)):
                page = ""
            text, err = ask_owl(page, str(q.get("selection") or ""), str(q.get("question") or ""), q.get("history") or [])
            if err:
                return self.send(json.dumps(dict(error=err)), "application/json")
            return self.send(json.dumps(dict(text=text, html=md_chat(text))), "application/json")
        except Exception as e:  # noqa: BLE001
            return self.send(json.dumps(dict(error=repr(e)[:300])), "application/json")

    def do_GET(self):
        if not self.local():
            return
        u = urllib.parse.urlparse(self.path); path = urllib.parse.unquote(u.path); qs = urllib.parse.parse_qs(u.query)
        REQ.browser = (self.headers.get("Sec-Fetch-Dest") or "") == "document" and "Mozilla/" in (self.headers.get("User-Agent") or "")
        try:
            if path == "/":   # the first visit of the day opens the briefing, once it is written
                day = chat.today()
                if day in chat.briefings() and f"lab_briefing={day}" not in (self.headers.get("Cookie") or "") and "home" not in qs:
                    self.send_response(302); self.send_header("Location", "/briefing"); self.send_header("Content-Length", "0"); self.end_headers(); return
                return self.send(dashboard())
            bm = re.fullmatch(r"/briefing(?:/(\d{4}-\d\d-\d\d))?/?", path)
            if bm:
                body, code = briefing_page(bm.group(1))
                b = body.encode("utf-8")
                self.send_response(code); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(b))); self.send_header("Cache-Control", "no-store")
                self.send_header("Set-Cookie", f"lab_briefing={chat.today()}; Path=/; Max-Age=172800; SameSite=Strict"); self.end_headers(); self.wfile.write(b)
                return
            if path in ("/open-items.md", "/open-items", "/open-items/"):
                page = open_items_page()
                if page:
                    return self.send(page)
            if path.rstrip("/") == "/open-items/old":
                return self.send(old_items_page())
            if path == "/api/status":
                if "refresh" in qs:
                    poll_once()
                with LOCK:
                    return self.send(json.dumps(dict(STATUS, machines=machines_client(), agents=work_file(), news=news_today(), digest=herald_view(), needs=needs_view(), handed=needs_handed(), arch=dict(busy=ARCH_RUN["busy"], activity=ARCH_RUN["activity"], since=ARCH_RUN["since"], refused=arch_refused()), experiments=exp_running(), rules=rules_view(), cast_now=cast_now(), advisors=advisors_now(), now=time.time())), "application/json")
            if path == "/api/archmage":
                return self.send(json.dumps(arch_view()), "application/json")
            v = re.fullmatch(r"/api/advisor/([a-z]+)(?:/thread/([a-z0-9]+))?", path)
            if v:
                if v.group(1) not in talkers():
                    return self.send(json.dumps(dict(error="There is no such advisor.")), "application/json", code=404)
                return self.send(json.dumps(adv_thread_view(v.group(1), v.group(2)) if v.group(2) else adv_view(v.group(1))), "application/json")
            if path.startswith("/notation"):   # a change set of the notation page (/notation/change/<id>) and their log (/notation/log)
                got = notation_web.get(path, qs)
                if got:
                    return self.send(got[0], code=got[1])
            fp = re.fullmatch(r"/flag/([a-z0-9][a-z0-9_-]*-\d+)/?", path)
            if fp:   # the page of one flag of a card: what it is, what it cost, the owner's decision
                page = flag_page(fp.group(1))
                return self.send(page) if page else self.send(shell("Not found", "", "<h1>Not found</h1><p>No such flag.</p>"), code=404)
            if path == "/machines":
                return self.send(machines())
            ck = re.fullmatch(r"/(text|proof|look)/([a-z0-9]+)/?", path)
            if ck:   # the report page of a check (tools/checks.py)
                page = {"text": text_page, "proof": proof_page, "look": look_page}[ck.group(1)](ck.group(2))
                return self.send(page) if page else self.send(shell("Not found", "", "<h1>Not found</h1><p>No such check.</p>"), code=404)
            cp = re.fullmatch(r"/checks/([a-z0-9]+)/([a-z0-9-]+\.png)", path)
            if cp:   # a picture the Painter looked at, kept with its check in the state folder
                full = os.path.join(checklib.DIR, cp.group(1), cp.group(2))
                return self.send(open(full, "rb").read(), "image/png") if os.path.isfile(full) else self.send("not found", code=404)
            if path.rstrip("/") == "/proposals":
                return self.send(proposals_page())
            if path.rstrip("/") == "/settings":
                return self.send(settings_page())
            im = re.fullmatch(r"/investigations/([a-z0-9-]+)(?:\.md)?/?", path)
            if im and inv_rel(im.group(1)) and any(x["id"] == im.group(1) for x in lines.load()["lines"]):
                self.send_response(302); self.send_header("Location", f"/line/{im.group(1)}"); self.send_header("Content-Length", "0"); self.end_headers(); return
            fm = re.fullmatch(r"/(?:line|investigations)/([a-z0-9-]+)(?:\.md)?/?", path)   # the id of an investigation merged into another
            if fm and not any(x["id"] == fm.group(1) for x in lines.load()["lines"]) and not (path.startswith("/investigations/") and inv_rel(fm.group(1))):
                into = lines.merged_into(lines.load(), fm.group(1))
                if into:
                    self.send_response(302); self.send_header("Location", f"/line/{into['id']}"); self.send_header("Content-Length", "0"); self.end_headers(); return
            if path.rstrip("/") == "/line":
                return self.send(line_list_page())
            fdm = re.fullmatch(r"/finding/([a-z0-9-]+)/?", path)
            if fdm:   # the page of one finding
                page = findings_web.finding_page(fdm.group(1))
                return self.send(page) if page else self.send(shell("Not found", "/findings/index.md", '<h1>Not found</h1><p>No such finding. <a href="/findings/index.md">The findings</a>.</p>'), code=404)
            fdr = re.fullmatch(r"/findings/([a-z0-9-]+)\.md", path)
            if fdr and findings_web.read(fdr.group(1)):   # the address of a finding's file leads to its page
                self.send_response(302); self.send_header("Location", f"/finding/{fdr.group(1)}"); self.send_header("Content-Length", "0"); self.end_headers(); return
            if path in ("/findings", "/findings/", "/findings/index.md"):   # the list of findings, once there are finding pages
                page = findings_web.list_page()
                if page:
                    return self.send(page)
            lm = re.fullmatch(r"/line/([a-z0-9-]+)/?", path)
            if lm:
                page = line_page(lm.group(1))
                return self.send(page) if page else self.send(shell("Not found", "/line/", '<h1>Not found</h1><p>No such investigation. <a href="/line/">The investigations</a>.</p>'), code=404)
            cm = re.fullmatch(r"/chat/([a-z]+)(?:/([a-z0-9]+))?/?", path)
            if cm:
                cid, tid = cm.group(1), cm.group(2)
                if cid not in ("archmage", "owl") and cid not in talkers():
                    return self.send(shell("Not found", "", "<h1>Not found</h1><p>No such chat.</p>"), code=404)
                key = cid if cid in ("archmage", "owl") else "adv:" + cid
                name = {"archmage": "The Archmage", "owl": "The owl"}.get(cid) or castlib.registry()[cid]["name"]
                return self.send(shell(name, f"/chat/{cid}", f'<div id="chat-page" data-open="{E(key)}" data-thread="{E(tid or "")}"></div>', chat=key))
            if path.rstrip("/") == "/commit":
                return self.send(commit_page())
            if path == "/api/commit/diff":
                rel = qs.get("path", [""])[0]
                if rel not in {f["path"] for f in commitlib.changes()["files"]}:
                    return self.send(json.dumps(dict(error="not a changed file")), "application/json", code=404)
                text, more = commitlib.diff_of(rel)
                return self.send(json.dumps(dict(text=text, more=more)), "application/json")
            if path == "/api/commit/builder":
                return self.send(json.dumps(dict(html=builder_html(commitlib.load().get("proposal")))), "application/json")
            lr = re.fullmatch(r"/launch/([A-Za-z0-9][A-Za-z0-9_-]*)(/diff)?", path.rstrip("/"))
            if lr:
                if lr.group(2):
                    fn = os.path.basename(qs.get("file", [""])[0])
                    full = os.path.join(experiment.state_dir(lr.group(1)), fn)
                    if not re.fullmatch(r"launch-[0-9-]+\.diff", fn) or not os.path.isfile(full):
                        return self.send("not found", code=404)
                    return self.send(open(full, "rb").read(), "text/plain; charset=utf-8")
                body, code = launch_page(lr.group(1))
                return self.send(body, code=code)
            if path == "/api/cast":
                return self.send(json.dumps(dict(cast=castlib.registry(), now=cast_now())), "application/json")
            if path.rstrip("/") == "/cast":
                return self.send(cast_index())
            if path.startswith("/cast/"):
                cid = path[6:].strip("/")
                if cid not in castlib.registry():
                    return self.send(shell("Not found", "/cast", "<h1>Not found</h1><p>No such character. <a href=\"/cast\">The cast</a>.</p>"), code=404)
                pg = qs.get("p", ["0"])[0]
                return self.send(cast_page(cid, int(pg) if pg.isdigit() else 0))
            if path == "/search":
                q = qs.get("q", [""])[0]; res = search(q)
                items = "".join(f'<li><a href="/{r}">{html.escape(t)}</a><span class="muted">{html.escape(r)}</span>' + "".join(f"<p>… {s} …</p>" for s in sn) + "</li>" for _, r, t, sn in res)
                return self.send(shell(f"Search: {q}", "", f'<h1>Search</h1><p class="muted">{len(res)} page{"s" if len(res) != 1 else ""} for “{html.escape(q)}”</p><ul class="results">{items}</ul>'))
            m = re.fullmatch(r"/assets/cast/([A-Za-z0-9_]+?)(?:-(\d+))?\.(?:jpe?g|png|webp)", path)
            if m and m.group(1) in portraits()[0]:   # a portrait: the size asked for, or a middle size for a page that names only the picture
                z, files = portraits()
                size = int(m.group(2)) if m.group(2) else next((v for v in z[m.group(1)] if v >= 256), z[m.group(1)][-1])
                if (m.group(1), size) in files:
                    return self.send(open(files[(m.group(1), size)], "rb").read(), "image/webp", keep=600)
            rel = os.path.normpath(path.lstrip("/"))
            full = os.path.join(PAGES, rel)
            if rel.startswith("..") or not inside(full, PAGES):
                return self.send("not found", code=404)
            if rel in APP_ONLY and not dev_mode():   # as it was when the server started
                if rel not in ASSET_MEM:
                    asset_load()
                return self.send(ASSET_MEM[rel], mimetypes.guess_type(rel)[0] or "application/octet-stream", keep=3600 if "v" in qs else 0)
            if rel.startswith("assets" + os.sep):   # the app's own script, look and portraits; a project may put its own portraits in pages/assets/cast
                own = os.path.join(ASSETS, rel[7:])
                if os.path.isfile(own) and inside(own, ASSETS) and (rel in APP_ONLY or not os.path.isfile(full)):
                    full = own
            sm = re.fullmatch(r"(experiments/[^/]+)/short(?:\.md)?", rel.replace(os.sep, "/"))
            if sm and short_of(sm.group(1) + "/index.md"):   # the short page is shown at the experiment's own address
                self.send_response(302); self.send_header("Location", "/" + sm.group(1) + "/" + (("?" + u.query) if u.query else ""))
                self.send_header("Content-Length", "0"); self.end_headers(); return
            if os.path.isdir(full):
                rel = os.path.join(rel, "index.md"); full = os.path.join(PAGES, rel)
            srel = short_of(rel) if rel.endswith(".md") and os.path.exists(full) else None
            got = exp_combined(rel, srel) if srel else None
            if got:
                return self.send(shell(got[0], "/" + rel, f'<article class="prose xs">{got[1]}</article>', got[2]))
            if rel.endswith(".md") and os.path.exists(full):
                body, toc, title = render_md(rel)
                body, toc = library_extras(rel, body, toc)
                out = {}
                body = page_extras(rel, body, out)
                return self.send(shell(title, "/" + rel, f'<article class="prose">{body}</article>', list(toc) + out.get("toc", [])))
            if os.path.isfile(full):
                return self.send(open(full, "rb").read(), mimetypes.guess_type(full)[0] or "application/octet-stream")
            return self.send(shell("Not found", "", "<h1>Not found</h1><p>No such page.</p>"), code=404)
        except Exception as e:  # noqa: BLE001
            return self.send(shell("Error", "", f"<h1>Error</h1><pre>{html.escape(repr(e))}</pre>"), code=500)


APP_ONLY = (os.path.join("assets", "app.js"), os.path.join("assets", "app.css"))   # never taken from the project
# The app's script and style sheet are read once, when the server starts, and served from memory: a page and its
# script then always come from the same version of the app, also while its files are being edited. `lab serve --dev`
# (or LAB_DEV=1) reads them from disk at every request instead, for work on the app itself.
ASSET_MEM = {}


def dev_mode():
    return os.environ.get("LAB_DEV") == "1"


def asset_load():
    """Read app.js and app.css into memory, with a stamp of their text for the address (so a browser never mixes versions)."""
    import hashlib
    for rel in APP_ONLY:
        b = open(os.path.join(ASSETS, rel[7:]), "rb").read()
        ASSET_MEM[rel] = b
    ASSET_MEM["v"] = hashlib.sha256(b"".join(ASSET_MEM[r] for r in APP_ONLY)).hexdigest()[:10]


def asset_v():
    """The stamp put after /assets/app.js and /assets/app.css in every page."""
    if dev_mode():
        return str(int(max(_mt(os.path.join(ASSETS, r[7:])) for r in APP_ONLY)))
    if "v" not in ASSET_MEM:
        asset_load()
    return ASSET_MEM["v"]


def link_ok(rel, href):
    """Does a relative link or picture of the page rel lead to a file of the pages folder, or to one that comes with the app?"""
    target = os.path.normpath(os.path.join(PAGES, os.path.dirname(rel), urllib.parse.unquote(href)))
    own = os.path.join(PAGES, "assets")
    if os.path.exists(target) or not inside(target, own):
        return os.path.exists(target)
    in_app = os.path.join(ASSETS, os.path.relpath(target, own))
    m = PORTRAIT.fullmatch(os.path.basename(target)) if os.path.dirname(target) == CAST_OWN else None
    return os.path.exists(in_app) or bool(m and int(m.group(2)) in portraits()[0].get(m.group(1), [])) or (os.path.dirname(target) == CAST_OWN and stem(os.path.basename(target)) in portraits()[0])


def check():
    bad = 0
    for p in project.config()["problems"]:
        print(f"CONFIG {LABREL}/lab.json: {p}"); bad += 1
    for rel in sorted(all_pages()):
        try:
            body, _, _ = render_md(rel)
            page_extras(rel, body)   # the header of an experiment page, the tables of a card and the audit marks must render too
        except Exception as e:  # noqa: BLE001
            print(f"FAIL {rel}: {e!r}"); bad += 1; continue
        for href in re.findall(r'href="([^"#]+)(?:#[^"]*)?"', body):
            if re.match(r"[a-z]+:", href) or href.startswith("/"):
                continue
            if not link_ok(rel, href):
                print(f"BROKEN LINK in {rel}: {href}"); bad += 1
        for src in re.findall(r'<img\b[^>]*?\bsrc="([^"#?]+)"', body):
            if not re.match(r"[a-z]+:", src) and not src.startswith("/") and not link_ok(rel, src):
                print(f"MISSING PICTURE in {rel}: {src}"); bad += 1
    try:   # the pages of the lines of inquiry must render too; a Line: row that names no line is noticed, not counted
        for x in lines.load()["lines"]:
            line_page(x["id"])
        line_list_page()
        for n, e in exp_index().items():
            for k in ("line_row", "also_row"):
                if e[k] and not e[k.split("_")[0]]:
                    print(f"NOTE experiments/{n}: the {'Line' if k == 'line_row' else 'Also'} row names no investigation (line) of lines.json: {e[k]}")
    except Exception as e:  # noqa: BLE001
        print(f"FAIL the pages of the investigations: {e!r}"); bad += 1
    try:   # the Chatelaine's pages render too; an item not in the fixed form is noticed, not counted
        open_items_page(); briefing_page()
        for p in chat.problems() if "```item" in read_text(chat.PAGE) else []:
            print(f"NOTE open-items.md: {p}")
    except Exception as e:  # noqa: BLE001
        print(f"FAIL the page of open items or the briefing: {e!r}"); bad += 1
    try:   # noticed, not counted: a note of the Library that is not in the fixed form
        import library
        for line in library.problems():
            print("NOTE " + line)
    except Exception as e:  # noqa: BLE001
        print(f"NOTE the Library could not be checked: {e!r}")
    warned = 0
    for rel in sorted(all_pages()):   # a short page: its view with the full record must render (counted); its shape is noticed (not counted)
        if not rel.replace(os.sep, "/").endswith("/" + SHORT_FILE) or not experiment.name_of(os.path.dirname(rel).replace(os.sep, "/") + "/index.md"):
            continue
        full_rel = os.path.join(os.path.dirname(rel), "index.md")
        if not os.path.isfile(os.path.join(PAGES, full_rel)):
            print(f"WARN {rel}: a short page without a full record (index.md) beside it is shown as a page of its own"); warned += 1
            continue
        try:
            if exp_combined(full_rel, rel) is None:
                print(f"WARN {rel}: the full record beside it has no experiment header, so the short page is not shown at the experiment's address"); warned += 1
        except Exception as e:  # noqa: BLE001
            print(f"FAIL {rel} shown with its full record: {e!r}"); bad += 1
        for w in short_warnings(rel):
            print(f"WARN {rel}: {w}"); warned += 1
    for x in lines.load()["lines"]:   # an investigation's own page: its fixed form is noticed, not counted
        try:
            for w in inv_warnings(x["id"]):
                print(f"WARN {INV_DIR}/{x['id']}.md: {w}"); warned += 1
        except Exception as e:  # noqa: BLE001
            print(f"FAIL {INV_DIR}/{x['id']}.md: {e!r}"); bad += 1
    try:   # the finding pages: their fixed form is noticed, not counted; that they render is counted
        fw, _ = findings_web.check_lines()
        for w in fw:
            print(w); warned += 1
    except Exception as e:  # noqa: BLE001
        print(f"FAIL the finding pages: {e!r}"); bad += 1
    for rel in sorted(all_pages()):   # an investigation page that names no investigation of lines.json
        r = rel.replace(os.sep, "/")
        if r.startswith(INV_DIR + "/") and r.count("/") == 1 and r.endswith(".md") and r[len(INV_DIR) + 1:-3] not in {x["id"] for x in lines.load()["lines"]} and not r.endswith("/index.md"):
            print(f"WARN {r}: no investigation of lines.json has the id {r[len(INV_DIR) + 1:-3]}, so the page is shown only at its own address"); warned += 1
    for rel in sorted(all_pages()):   # an experiment's full record: what a placing step left behind is noticed, not counted
        r = rel.replace(os.sep, "/")
        if r.startswith("experiments/") and r.endswith("/index.md"):
            for w in leftover_warnings(rel):
                print(f"WARN {rel}: {w}"); warned += 1
    for name, rec in sorted(experiment.load().items()):   # noticed, not counted: a run that ended without the two reports
        if isinstance(rec, dict) and rec.get("launch") and rec.get("ended"):
            for f, who in (("time.md", "the Clockwright's report on time"), ("resources.md", "the Vaultwarden's report on resources")):
                if not os.path.exists(os.path.join(PAGES, "experiments", name, f)):
                    print(f"NOTE experiments/{name}: the run ended and {who} ({f}) is not in its folder")
    print(f"{sum(1 for _ in all_pages())} pages checked, {bad} problem{'s' if bad != 1 else ''}" + (f", {warned} warning{'s' if warned != 1 else ''} (not counted)" if warned else ""))
    return bad


def serve(port=None):
    port = port or project.config()["port"]
    os.makedirs(STATE, exist_ok=True)
    for p in project.config()["problems"]:
        print(f"lab.json: {p}")
    httpd = ThreadingHTTPServer(("127.0.0.1", port), H)   # this computer only
    SERVER["port"] = port
    if not dev_mode():
        asset_load()
    guard_install()
    castlib.write_atomic(os.path.join(STATE, "server.json"), json.dumps(dict(port=port, pid=os.getpid(), started=time.time())) + "\n")   # tools/ask.py finds the running Lab by it
    threading.Thread(target=poller, daemon=True).start()
    threading.Thread(target=herald_loop, daemon=True).start()
    threading.Thread(target=rules_loop, daemon=True).start()
    if app_tour_due():   # the app changed since the Painter last looked at the Lab's screens: she looks at a fixed tour, once the server answers
        threading.Thread(target=lambda: (time.sleep(20), look_start("tour", RULE_APP, specs=tour_specs())), daemon=True).start()
    print(f"Research Lab for {project.config()['project'] or ROOT} at http://127.0.0.1:{port}  (Ctrl-C to stop)", flush=True)
    httpd.serve_forever()
