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
import project  # noqa: E402  the Lab folder that is served and its lab.json (tools/project.py)
from project import LABREL, PAGES, ROOT, STATE  # noqa: E402

ASSETS = os.path.join(HERE, "assets")
WORK_TOOL = os.path.join(APP, "tools", "work.py")
GUARD = os.path.join(APP, "app", "guard.py")
SECTIONS = [("findings", "Findings"), ("experiments", "Experiments"), ("log", "Log"), ("reviews", "Reviews"), ("cards", "Cards"), ("guide", "Guide")]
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


def nav_html(cur):
    o = [f'<a class="nav-top{" on" if cur == "/" else ""}" href="/">Home</a>', f'<a class="nav-top{" on" if cur.startswith("/cast") else ""}" href="/cast">Cast</a>']
    for sec, name in SECTIONS:
        o.append(f'<div class="nav-sec"><a class="nav-h{" on" if cur == f"/{sec}/index.md" else ""}" href="/{sec}/index.md">{name}</a>')
        for url, t in section_pages(sec):
            o.append(f'<a class="nav-i{" on" if cur == url else ""}" href="{url}">{html.escape(t)}</a>')
        o.append("</div>")
    return "".join(o)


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


def render_md(rel):
    src = open(os.path.join(PAGES, rel), encoding="utf-8").read()
    src = SNIP.sub(lambda m: open(in_pages(m.group(1)), encoding="utf-8").read().strip(), src)
    md = markdown.Markdown(extensions=["tables", "admonition", "md_in_html", "attr_list", "footnotes", "fenced_code", "toc"], extension_configs={"toc": {"permalink": False}})
    body = portraits_in(md.convert(src))
    toc = [(t["id"], t["name"]) for t in (md.toc_tokens[0]["children"] if md.toc_tokens else [])]
    return body, toc, title_of(os.path.join(PAGES, rel))


def shell(title, cur, body, toc=(), extra=""):
    pname = project.config()["project"]
    lab = dict(project=pname, machines=machines_client(), poll=POLL_S, portraits=portraits()[0])
    reg = castlib.registry(); face_of = lambda cid, default: (reg.get(cid) or {}).get("portrait") or default  # noqa: E731
    tocs = ('<nav class="toc"><div class="toc-h">On this page</div>' + "".join(f'<a href="#{i}">{html.escape(n)}</a>' for i, n in toc) + "</nav>") if toc else ""
    return f"""<!doctype html><html lang="en" data-theme="dark"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}{" · " + html.escape(pname) if pname else ""} · Research Lab</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Space+Grotesk:wght@500;600&family=JetBrains+Mono:wght@400;500&display=swap">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css">
<link rel="stylesheet" href="/assets/app.css">
</head>
<body><header class="bar"><a class="brand" href="/">Research <span>Lab</span></a>{'<span class="proj">' + html.escape(pname) + "</span>" if pname else ""}
<form class="search" action="/search" method="get"><input id="q" name="q" type="search" placeholder="Search every page" autocomplete="off"></form>
<span class="grow"></span><span id="need"></span>
<button class="pb" id="working" data-open="work" type="button" title="Background work" hidden></button><span id="next-end" class="chip" hidden></span><i class="sep"></i>
<button class="pp round" data-open="news" type="button" style="--c:#7cc4ee" title="News and messages">{pic(face_of("herald", "herald"), 44)}<span class="badge" id="news-n" hidden></span><span class="pp-t">Herald<small id="news-s">no news</small></span></button>
<button class="pp" id="pp-arch" data-open="archmage" type="button" style="--c:#8fb4ff" title="Talk with the Archmage, the main agent">{pic(face_of("main", "archmage"), 44)}<span class="shield" id="arch-shield" hidden></span><span class="pp-t">Archmage<small id="arch-s">talk</small></span></button>
<button class="pp round" data-open="owl" type="button" title="Ask the owl to explain something">{pic(face_of("owl", "owl"), 44)}<span class="pp-t">Owl<small>ask</small></span></button></header>
<aside id="drawer" class="drawer" hidden><header><h2 id="drawer-t"></h2><button id="drawer-x" type="button" aria-label="Close">Close</button></header><div id="drawer-b"></div></aside><button id="owl-sel" type="button" hidden>{pic(face_of("owl", "owl"), 18)}Ask the owl</button>
<div class="frame"><aside class="side">{nav_html(cur)}</aside><main class="main{' wide' if not toc else ''}">{body}</main>{tocs}</div>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js"></script>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/contrib/auto-render.min.js"></script>
<script>window.NB_CAST = {json.dumps(cast_client()).replace("</", "<\\/")}; window.NB_LAB = {json.dumps(lab).replace("</", "<\\/")};</script>
<script defer src="/assets/app.js"></script>{extra}</body></html>"""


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
    """(date, url, title, outcome) from the table of experiments/index.md."""
    out = []
    for ln in read_text(os.path.join(PAGES, "experiments", "index.md")).splitlines():
        m = re.match(r"\|\s*(\d{4}-\d\d-\d\d)\s*\|\s*\[([^\]]+)\]\(([^)]+)\)\s*\|\s*(.*?)\s*\|\s*$", ln)
        if m:
            out.append((m.group(1), "/experiments/" + m.group(3), m.group(2), m.group(4)))
    return out


def dashboard():
    src = read_text(os.path.join(PAGES, "index.md"))
    sec = lambda name: (re.search(rf"## {name}\n(.*?)(?=\n## |\Z)", src, re.S) or [None, ""])[1]  # noqa: E731
    stand = markdown.markdown(sec("Where things stand"), extensions=["tables"])
    attn = markdown.markdown(sec("Needs your attention"), extensions=["tables"])
    exps = "".join(f'<li><div><a href="{u}">{html.escape(t)}</a><p>{html.escape(o)}</p></div><span>{d}</span></li>' for d, u, t, o in experiment_rows()[:8])
    problems = "".join(f"<li>{html.escape(p)}</li>" for p in project.config()["problems"])
    body = f"""<h1>{html.escape(project.config()["project"] or "Research Lab")}</h1>{f'<div class="admonition warning"><p class="admonition-title">lab.json</p><ul>{problems}</ul></div>' if problems else ""}
<section><h2>Where things stand</h2><div class="prose lead">{stand}</div></section>
<section><h2>Needs your attention</h2><div class="prose" id="attention">{attn}</div><div id="attention-live"></div></section>
<section><h2>What changed recently</h2><ul class="list recent">{exps}</ul></section>"""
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
    """One answer from Codex (signed in with the ChatGPT plan), read-only, nothing kept on its side."""
    parts = [with_lessons("owl", brief("owl"))]
    if page:
        parts.append(f"The scientist is reading this page of the Lab: {LABREL}/pages/{page}\nRead it first.")
    if history:
        parts.append("The conversation so far:\n" + "\n".join(("Scientist: " if h.get("role") == "you" else "You: ") + str(h.get("text", ""))[:3000] for h in history[-8:]))
    if selection:
        parts.append("They selected this passage on the page:\n<<<\n" + selection[:4000] + "\n>>>")
    parts.append("Their question now:\n" + (question or "Explain this passage."))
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
    """Hand every message not yet judged to Codex in one call, and keep what she wrote."""
    digests = herald_load()
    raw = news_today() + [a for a in work_file() if a.get("ended") and a.get("who") != "main" and (a.get("say") or a.get("link"))]
    pend = [w for w in raw if item_key(w) not in digests]
    if not pend:
        return
    names = {cid: "the " + c["name"][4:] for cid, c in castlib.registry().items() if c.get("kind") == "reviewer"}
    names["herald"] = "the machines"
    items = [dict(key=item_key(w), source=names.get(w.get("who"), w.get("name", "")), what=w.get("name", ""), status=w.get("status", ""), where=w.get("where", ""),
                  message=w.get("say") or w.get("note") or "", report_file=(LABREL + "/pages" + w["link"]) if str(w.get("link", "")).startswith("/") else "") for w in pend]
    try:
        matters = open(os.path.join(PAGES, "guide", "what-matters.md"), encoding="utf-8").read()
    except OSError:
        matters = "(no page)"
    if castlib.codex_problem():   # she cannot judge without Codex: every message is passed on as it is, at once
        new = {item_key(w): dict(key=item_key(w), importance="later", headline=w.get("name", ""), text=w.get("say") or w.get("note") or "", needs_you=False, unjudged=True,
                                 source=w.get("who"), link=w.get("link"), t=w.get("ended") or time.time(), raw=w.get("say") or "", run=None) for w in pend}
        with HERALD_LOCK:
            digests = herald_load(); digests.update(new)
            castlib.write_atomic(HERALD_FILE, json.dumps(digests, indent=1))
        return
    sch, out = os.path.join(STATE, "herald_schema.json"), os.path.join(STATE, "herald_out.json")
    json.dump(HERALD_SCHEMA, open(sch, "w"))
    prompt = with_lessons("herald", brief("herald") + "\n\nTheir own statement of what matters, which you follow:\n\n" + matters) + "\n\nItems:\n" + json.dumps(items, indent=1)
    got, r, run, t0 = {}, None, castlib.new_run(), time.time()
    HERALD_RUN.update(busy=True, since=t0, n=len(pend))
    try:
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
    for k, d in got.items():   # enforced here, after her answer, and not left to the prompt
        src = next((w.get("who") for w in pend if item_key(w) == k), None)
        if d.get("importance") == "now" and not may_interrupt(src):
            got[k] = dict(d, importance="later", held=True)
    try:
        tin, tout = castlib.codex_usage(r.stdout if r else "")
        n = {i: sum(d.get("importance") == i for d in got.values()) for i in ("now", "later", "skip")}
        castlib.log_put(castlib.record(run=run, who="herald", name="Judging", asked=f"{len(pend)} message{'s' if len(pend) != 1 else ''}", started=t0, ended=time.time(),
                                       status="done" if got else "failed", result=f"{n['now']} now, {n['later']} later, {n['skip']} left out" if got else "no answer",
                                       model=castlib.codex_model("herald"), tokens_in=tin, tokens_out=tout, keys=[item_key(w) for w in pend if item_key(w) in got]))
    except Exception:  # noqa: BLE001
        pass
    new = {}
    for w in pend:
        k, d = item_key(w), got.get(item_key(w))
        if d is None:   # she could not be reached: pass the message on as it is, for later
            tries = HERALD_TRIES.get(k, 0) + 1; HERALD_TRIES[k] = tries
            if tries < 2:
                continue
            d = dict(key=k, importance="later", headline=w.get("name", ""), text=w.get("say") or w.get("note") or "", needs_you=False, unjudged=True)
        new[k] = dict(d, source=w.get("who"), link=w.get("link"), t=w.get("ended") or time.time(), raw=w.get("say") or "", run=None if d.get("unjudged") else run)
    if new:
        with HERALD_LOCK:   # read again: a verdict may have been set while she was judging
            digests = herald_load(); digests.update(new)
            castlib.write_atomic(HERALD_FILE, json.dumps(digests, indent=1))


HERALD_TRIES = {}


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
ARCH_RUN = dict(busy=False, activity="", partial="", proc=None, since=0, trace=[])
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


def arch_start(text, summon=None, rule=None):
    """Start one turn in the background. Returns a sentence if he is busy, else None.
    summon: the character the owner asked for from its page; its run in this turn is marked as sent by "you".
    rule: the name of the rule that starts this turn, when the owner did not write the message; the turn is then
    marked as started by a rule in the chat, in the list of work and in his history. The guard holds as in any turn."""
    with ARCH_LOCK:
        if ARCH_RUN["busy"]:
            return "The Archmage is still working on the last message."
        ARCH_RUN.update(busy=True, activity="", partial="", since=time.time(), stopped=False, trace=[], refused=0)
    threading.Thread(target=arch_run, args=(text, summon, rule), daemon=True).start()
    return None


# What happened in one turn of the chat, in order: the rows shown under a reply. Built from the events that
# `claude -p --output-format stream-json` prints (checked against Claude Code 2.1):
#   {"type": "assistant", "parent_tool_use_id": null, "message": {"content": [{"type": "tool_use", "id", "name", "input"}]}}
#       a step of the Archmage himself; for a helper the tool is "Agent" with input {description, subagent_type, prompt, run_in_background}
#   {"type": "user", "parent_tool_use_id": null, "message": {"content": [{"type": "tool_result", "tool_use_id", "content", "is_error"}]}}
#       how that step ended; a step the guard refused ends with is_error and the guard's text ("Refused by the Lab")
#   {"type": "system", "subtype": "task_started", "task_id", "tool_use_id", "subagent_type", "description"}
#   {"type": "system", "subtype": "task_progress", "task_id", "description", "last_tool_name"}        what the helper is doing
#   {"type": "system", "subtype": "task_notification", "task_id", "status", "usage": {"total_tokens", "duration_ms"}}
#   {"type": "system", "subtype": "permission_denied", "tool_use_id", "tool_name", "agent_id"?}        refused by Claude Code's own check
# Events of a helper's own steps carry "parent_tool_use_id" and "agent_id" and are not rows.
TRACE_READS = {"Read", "Grep", "Glob", "LS", "NotebookRead", "WebFetch", "WebSearch"}
TRACE_QUIET = {"TodoWrite", "TaskCreate", "TaskUpdate", "TaskList", "TaskGet", "ToolSearch", "ListAgents", "Skill", "EnterPlanMode", "ExitPlanMode", "AskUserQuestion",
               "StructuredOutput", "EndConversation", "SendMessage", "TaskStop", "TaskOutput", "Yield", "BashOutput", "LSP"}
TRACE_KEEP = ("k", "n", "what", "tool", "by", "who", "sub", "desc", "name", "task", "status", "seconds", "sent_by", "because", "ruling", "reason", "link", "page", "doing", "run", "t")


def result_text(b):
    c = b.get("content")
    return c if isinstance(c, str) else " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict)) if isinstance(c, list) else ""


class Trace:
    def __init__(self, turn, t0, summon=None):
        self.turn, self.t0, self.summon, self.items, self.by_id, self.tasks, self.linked = turn, t0, summon, [], {}, {}, 0

    def tool(self, b):
        """A step of the Archmage himself."""
        name, i, now = str(b.get("name") or ""), b.get("input") or {}, time.time()
        what = str(i.get("file_path") or i.get("pattern") or i.get("query") or i.get("url") or i.get("path") or i.get("command") or i.get("subagent_type") or "")
        last = self.items[-1] if self.items else None
        short = what = os.path.relpath(what, ROOT) if os.path.isabs(what) and inside(what, ROOT) else what   # a file of the project: as written from its top
        if name in TRACE_READS:
            if last and last["k"] == "read":
                row = last; row["n"] += 1; row["what"].append(short[:120])
            else:
                row = dict(k="read", n=1, what=[short[:120]], t=now); self.items.append(row)
            self.by_id[b.get("id")] = dict(k="did", tool=name, what=short[:300], t=now, hide=True)   # a refusal of a read gets its own row
            return
        if name in ("Agent", "Task"):
            sub = str(i.get("subagent_type") or "")
            who = next((cid for cid, c in castlib.registry().items() if c.get("subagent") == sub), None)
            row = dict(k="sent", sub=sub, who=who, desc=" ".join(str(i.get("description") or "").split())[:160], status="running", t=now, bg=bool(i.get("run_in_background")),
                       sent_by="you" if who and who == self.summon else "archmage", because="asked for from its page" if who and who == self.summon else None, tool=name, what=sub)
            kind = re.search(r"kind of work:?\W*(code|experiment|search|figure|other)\b", str(i.get("prompt") or ""), re.I)   # the color of a Hand, until its own record says it
            if kind and who == "worker":
                row["task"] = kind.group(1).lower()
        elif name == "Bash" and re.search(r"(^|[\s/])tools/write\.py(\s|$)", what):
            w, _ = guard_words(what)
            row = dict(k="writer", who="writer", desc=" ".join(str(w[2] if w and len(w) > 2 else "").split())[:160], status="running", t=now, sent_by="archmage", tool=name, what=what[:300])
        elif name == "Bash":
            row = dict(k="ran", tool=name, what=what[:300], t=now)
        else:
            row = dict(k="did", tool=name, what=what[:300], t=now, hide=name in TRACE_QUIET)
        self.items.append(row); self.by_id[b.get("id")] = row

    def refuse(self, tid, by):
        row = self.by_id.get(tid)
        if row is None or row.get("k") == "refused":
            return
        if row.get("hide") and row not in self.items:   # one of a group of reads
            self.items.append(row)
        for k in ("status", "who", "sub", "desc", "sent_by", "because", "bg"):
            row.pop(k, None)
        row.update(k="refused", by=by, hide=False)

    def result(self, b):
        """How a step of his ended."""
        row, text = self.by_id.get(b.get("tool_use_id")), result_text(b)
        if row is None:
            return
        if b.get("is_error") and "Refused by the Lab" in text:
            return self.refuse(b.get("tool_use_id"), "lab")
        if row["k"] in ("sent", "writer") and row.get("status") == "running" and not (row.get("bg") and not b.get("is_error")):
            row.update(status="failed" if b.get("is_error") else "done", seconds=round(time.time() - row["t"], 1))
            row.pop("doing", None)

    def system(self, ev):
        st = ev.get("subtype")
        if st == "permission_denied" and not ev.get("agent_id"):
            self.refuse(ev.get("tool_use_id"), "claude")
        elif st == "task_started" and ev.get("tool_use_id") in self.by_id:
            self.tasks[ev.get("task_id")] = self.by_id[ev["tool_use_id"]]
        elif st == "task_progress" and ev.get("task_id") in self.tasks:
            if self.tasks[ev["task_id"]].get("status") == "running":
                self.tasks[ev["task_id"]]["doing"] = " ".join(str(ev.get("description") or "").split())[:120]
        elif st == "task_notification" and ev.get("task_id") in self.tasks:
            row, ms = self.tasks[ev["task_id"]], (ev.get("usage") or {}).get("duration_ms")
            if row.get("k") == "sent":
                row.update(status="done" if ev.get("status") == "completed" else str(ev.get("status") or "ended"), seconds=round(ms / 1000, 1) if ms else round(time.time() - row["t"], 1))
                row.pop("doing", None)

    def link(self, force=False):
        """Find the run in the log that belongs to each helper (the helper writes it itself with work.py), mark that run
        as sent from the chat if it does not say so, and add the helpers that a rule started during this turn."""
        if not force and time.time() - self.linked < 2:
            return
        self.linked = time.time()
        claimed, logs = {r.get("run") for r in self.items if r.get("run")}, {}
        log = lambda cid: logs.setdefault(cid, castlib.log_read(cid))  # noqa: E731
        for row in self.items:
            if row.get("k") not in ("sent", "writer") or not row.get("who"):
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
        for cid in castlib.registry():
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
        for d in notes[seen:]:
            self.items.append(dict(k="refused", by="lab", tool=d.get("blocked"), what=d.get("what"), t=d.get("t")))
        for row in self.items:
            if row.get("k") in ("sent", "writer") and row.get("status") == "running":
                row["status"] = "still working" if row.get("bg") else "not finished"
            row.pop("doing", None)

    def rows(self):
        return [{k: r[k] for k in TRACE_KEEP if r.get(k) is not None} for r in sorted(self.items, key=lambda r: r.get("t") or 0) if not r.get("hide")]

    def refused(self):
        return sum(1 for r in self.items if r.get("k") == "refused")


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


def arch_guard(sid):
    """What is added to the command of Claude Code so that the Archmage cannot do the work himself: (arguments, notes
    file). A hook, given for this run only and written to no settings file, runs app/guard.py before every tool call.
    The guard lets the calls of subagents pass and refuses the main agent's own calls except reading, starting
    subagents and a few commands. It writes "armed" into the notes file when the session starts and one line for
    each call it refused."""
    notes = os.path.join(STATE, f"guard_{sid}.jsonl")
    os.makedirs(STATE, exist_ok=True)
    if os.path.exists(notes):
        os.remove(notes)
    hook = dict(type="command", command=" ".join(shlex.quote(x) for x in (sys.executable, GUARD, ROOT, LABREL, notes)), timeout=30)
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


def arch_run(text, summon=None, rule=None):
    """One turn: run Claude Code without a terminal, in the lasting session of the Lab, and follow its steps."""
    import uuid
    with ARCH_LOCK:
        d = arch_state()
        if not d["session"]:
            d["session"], d["started"] = str(uuid.uuid4()), False
        d["chat"].append(dict(role="you", text=text, t=time.time(), **(dict(rule=rule) if rule else {}))); arch_save(d)
        sid, started = d["session"], d["started"]
    st = (castlib.registry().get("main") or {}).get("settings") or {}
    mode = st.get("permission_mode") if st.get("permission_mode") in ARCH_MODES else "auto"
    cmd = ["claude", "-p", text, "--output-format", "stream-json", "--verbose", "--permission-mode", mode, "--append-system-prompt", with_lessons("main", brief("main"))]
    if re.fullmatch(r"[A-Za-z0-9._\[\]-]+", str(st.get("model") or "")):
        cmd += ["--model", st["model"]]
    cmd += ["--resume", sid] if started else ["--session-id", sid]
    notes, checked, blocked = None, False, None
    if not st.get("may_work"):   # the default: he plans and delegates, and the program holds him to it
        extra, notes = arch_guard(sid)
        cmd += extra
    else:   # his instruction says that the Lab refuses his own steps; with the setting on, it does not
        cmd[cmd.index("--append-system-prompt") + 1] += "\n\nFor now the owner has switched on \u201cMay do the work himself\u201d on your page: the Lab refuses none of your steps, and you may edit files and run commands yourself where that is quicker than sending a Hand."
    env = child_env()
    answer, err, t0 = "", None, time.time()
    turn = castlib.new_run()
    trace = Trace(turn, t0, summon)
    # every tool a helper runs in this turn sees who started it (tools/cast.py, origin)
    env.update(LAB_SENT_BY="archmage", LAB_TURN=turn, LAB_SUMMON=summon or "")
    dump = open(os.environ["LAB_STREAM_DUMP"], "a", encoding="utf-8") if os.environ.get("LAB_STREAM_DUMP") else None   # for looking at the events
    model, tin, tout, cost, tasks = None, None, None, None, {}
    arch_work("start", "thinking", asked=text, rule=rule)
    try:
        if not shutil.which("claude"):
            raise FileNotFoundError("claude")
        proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        ARCH_RUN.update(proc=proc)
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
                ARCH_RUN.update(trace=trace.rows(), refused=trace.refused())
            except Exception:  # noqa: BLE001
                pass
            if notes and not checked and ev.get("type") in ("assistant", "user"):
                # his first step: by now the session has started, so the guard must have written its line
                checked = True
                if not guard_notes(notes)[0]:
                    err = ("The rule that I do not do the work myself could not be switched on (Claude Code did not load the Lab's check), so I stopped before doing anything. "
                           "This can happen after an update of Claude Code. To run without the rule, turn on \u201cMay do the work himself\u201d on my page.")
                    proc.kill()
                    break
            if ev.get("type") == "assistant" and not ev.get("parent_tool_use_id"):
                for b in ev.get("message", {}).get("content", []):
                    if b.get("type") == "text" and b.get("text", "").strip():
                        ARCH_RUN.update(partial=b["text"])
                    elif b.get("type") == "tool_use":
                        i = b.get("input") or {}
                        what = i.get("description") or i.get("file_path") or i.get("pattern") or i.get("command") or i.get("subagent_type") or ""
                        ARCH_RUN.update(activity=(b.get("name", "") + ": " + str(what))[:140])
            elif ev.get("type") == "system" and ev.get("subtype") == "init":
                model = ev.get("model") or model
            elif ev.get("type") == "system" and ev.get("subtype") == "task_started":
                tasks[ev.get("task_id")] = (ev.get("subagent_type"), time.time())
            elif ev.get("type") == "system" and ev.get("subtype") == "task_notification" and ev.get("task_id") in tasks:
                try:
                    subagent_tokens(*tasks[ev["task_id"]], (ev.get("usage") or {}).get("total_tokens"))
                except Exception:  # noqa: BLE001
                    pass
            elif ev.get("type") == "result":
                # the numbers of the last result event count the whole turn, the subagents included
                mu, u = ev.get("modelUsage") or {}, ev.get("usage") or {}
                if mu:
                    tin = sum((m.get("inputTokens") or 0) + (m.get("cacheReadInputTokens") or 0) + (m.get("cacheCreationInputTokens") or 0) for m in mu.values())
                    tout = sum(m.get("outputTokens") or 0 for m in mu.values())
                elif u:
                    tin = (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0)
                    tout = u.get("output_tokens") or 0
                cost = ev.get("total_cost_usd", cost)
                answer = ev.get("result") or ""
                if ev.get("is_error"):
                    err = answer or ev.get("subtype") or "ended with an error"
        proc.wait()
        if not answer and not err:
            err = (proc.stderr.read() or "no answer").strip().splitlines()[-1][:300] if proc.returncode else (ARCH_RUN["partial"] and None)
            answer = answer or ARCH_RUN["partial"]
    except FileNotFoundError:
        err = "Claude Code is not installed on this computer, so the Archmage cannot answer. Install it and sign in (run `claude` once in a terminal), then send the message again."
    except Exception as e:  # noqa: BLE001
        err = repr(e)[:300]
    stopped = ARCH_RUN.get("stopped")
    if dump:
        dump.close()
    refusals = []
    if notes:
        refusals = guard_notes(notes)[1]; blocked = len(refusals)
        if os.path.exists(notes):
            os.remove(notes)
    try:
        trace.close(refusals)
    except Exception:  # noqa: BLE001
        pass
    kept = dict(trace=trace.rows(), refused=trace.refused(), turn=turn, seconds=round(time.time() - t0, 1))   # stored with the reply
    with ARCH_LOCK:
        d = arch_state(); d["started"] = True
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
    subprocess.run(cmdw, capture_output=True)
    ARCH_RUN.update(busy=False, activity="", partial="", proc=None, stopped=False, trace=[], refused=0)


def arch_view():
    with ARCH_LOCK:
        d = arch_state()
    chat = [dict(m, html=markdown.markdown(m["text"], extensions=["tables", "fenced_code"]) if m["role"] != "you" else None) for m in d["chat"][-60:]]
    return dict(chat=chat, busy=ARCH_RUN["busy"], activity=ARCH_RUN["activity"], since=ARCH_RUN["since"], trace=ARCH_RUN.get("trace") or [] if ARCH_RUN["busy"] else [],
                partial=markdown.markdown(ARCH_RUN["partial"], extensions=["tables", "fenced_code"]) if ARCH_RUN["busy"] and ARCH_RUN["partial"] else "")


def arch_refused():
    """How many of his own steps were refused in the turn that is running, or in his latest reply until the next message."""
    if ARCH_RUN["busy"]:
        return ARCH_RUN.get("refused") or 0
    chat = arch_state()["chat"]
    return (chat[-1].get("refused") or 0) if chat and chat[-1].get("role") == "archmage" else 0


# ------------------------------------------------------------------ the cast: one page per character
PER_PAGE = 30
AGENT_MODELS = ("inherit", "opus", "sonnet", "haiku")
CODEX_MODELS = dict(t=0, items=[])
E = html.escape


def cast_client():
    """The cast as the browser needs it (assets/app.js): name, short label, the name of the portrait, color, by id."""
    return {cid: dict(name=c["name"], job=c.get("label", ""), img=c["portrait"], col=c.get("color", "#8d8c84"), plain=bool(c.get("plain")),
                      gpt=c.get("family") == "chatgpt", does=c.get("job", ""), kind=c.get("kind", "")) for cid, c in castlib.registry().items()}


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
        if i.get("status") == "waiting" and i.get("who") in out:
            out[i["who"]].append(dict(what=f"waiting to start (rule: {i.get('because')})" + (f", not before {f_when(i['not_before'])}" if (i.get("not_before") or 0) > time.time() else ""), since=i.get("queued") or 0))
    if ARCH_RUN["busy"] and "main" in out:
        out["main"].insert(0, dict(what="answering in the chat" + (": " + ARCH_RUN["activity"] if ARCH_RUN["activity"] else ""), since=ARCH_RUN["since"]))
    if HERALD_RUN["busy"] and "herald" in out:
        out["herald"].append(dict(what=f"judging {HERALD_RUN['n']} message{'s' if HERALD_RUN['n'] != 1 else ''}", since=HERALD_RUN["since"]))
    if "owl" in out:
        out["owl"] += [dict(what="answering a question", since=t) for t in list(OWL_RUN)]
    return out


def f_dur(s):
    return "–" if s is None else f"{max(1, round(s))} s" if s < 90 else f"{s / 60:.0f} min" if s < 5400 else f"{s / 3600:.1f} h"


def f_tok(n):
    return "–" if n is None else str(n) if n < 1000 else f"{n / 1000:.1f}k" if n < 1e6 else f"{n / 1e6:.2f}M"


def f_usd(x):
    return "–" if x is None else f"${x:.2f}" if x >= 1 else f"${x:.3f}"


def f_when(t):
    lt = time.localtime(t or 0)
    return time.strftime("%H:%M", lt) if time.strftime("%Y-%m-%d", lt) == time.strftime("%Y-%m-%d") else time.strftime("%-d %b %H:%M", lt)


def now_html(items):
    return "; ".join(f"{E(i['what'])}, for {f_dur(time.time() - i['since'])}" for i in items) if items else "idle"


def face(c, size=44):
    return pic(c["portrait"], size, f'class="cface{" gpt" if c.get("family") == "chatgpt" else ""}" style="--c:{E(c.get("color", ""))}" alt=""')


def runs_today(recs):
    today = time.strftime("%Y-%m-%d")
    return [r for r in recs if time.strftime("%Y-%m-%d", time.localtime(r.get("started") or 0)) == today]


def cost_html(recs):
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
    return ('<table class="cost"><tr><th></th><th>Runs</th><th>Time</th><th>Tokens in</th><th>Tokens out</th><th>Cost</th></tr>' + row("Today", runs_today(recs)) + row("All time", recs) + "</table>"
            + f'<p class="muted small">{" ".join(notes)} Tokens in include what was read from a cache.</p>')


def verdict_html(v, note, lesson):
    v = v if v in ("useful", "not useful") else "none"
    return (f'<div class="run-f" data-verdict="{v}"><button type="button" class="vb" data-v="useful">useful</button><button type="button" class="vb" data-v="not useful">not useful</button>'
            f'<input class="v-note" type="text" placeholder="why (optional)" value="{E(note or "")}" aria-label="Note on this verdict">'
            f'<button type="button" class="vl" data-lesson="{E(lesson)}">make a lesson of this</button></div>')


def tokens_of(r):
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
        ask_h = f'<p class="run-a">{E(asked)}</p>' if asked else ""
    res = (E(r["result"]) if r.get("result") else "") + (f' <a href="{E(r["link"])}">Open the result</a>' if r.get("link") else "")
    nb = r.get("blocked") or 0
    tried = f'<p class="run-r small">{pill_raw("warn", "tried to do the work himself: " + str(nb) + (" time" if nb == 1 else " times"))} The Lab refused each of these steps.</p>' if nb else ""
    lesson = f"About the run of {f_when(r.get('started'))}" + (f' ("{" ".join(str(asked).split())[:70]}")' if asked and c["id"] != "owl" else "") + ": "
    return (f'<li class="run" data-run="{E(r.get("run") or "")}"><div class="run-h"><span class="num muted">{f_when(r.get("started"))}</span><b>{E(r.get("name") or "")}</b>{pill(r.get("status"))}'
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
            f'<div class="msg-2"><div><h4>{face(src, 22)} Reported by {E(who)}</h4><p>{E(d.get("raw") or "(no message; she read the report file)")}</p></div>'
            f'<div><h4>{face(reg["herald"], 22)} What she wrote</h4><p><b>{E(d.get("headline", ""))}</b></p><p>{E(d.get("text", ""))}</p></div></div>'
            + (f'<p class="run-r small"><a href="{E(d["link"])}">Open the full report</a></p>' if d.get("link") else "") + verdict_html(d.get("verdict"), d.get("verdict_note"), lesson) + "</li>")


def pill_raw(cls, text):
    return f'<span class="pill {cls}">{E(text)}</span>'


def model_words(c, recs):
    s, last = c.get("settings") or {}, next((r["model"] for r in reversed(recs) if r.get("model")), None)
    if c.get("family") == "chatgpt":
        return f"ChatGPT, through the Codex command line: {E(s.get('model') or 'the default model of Codex')}, thinking effort {E(str(s.get('effort') or 'default'))}."
    if c.get("kind") == "main":
        return f"Claude, through Claude Code: {E(s.get('model') or 'the default model')}" + (f" (the last run used {E(last)})" if last and not s.get("model") else "") + "."
    m = agent_model(c)
    return "Claude: " + ("the same model as the session that starts it." if m == "inherit" else f"{E(m)}.")


def settings_html(c):
    s, o = c.get("settings") or {}, []
    sel = lambda name, cur, opts: f'<select name="{name}">' + "".join(f'<option value="{E(v)}"{" selected" if v == cur else ""}>{E(t)}</option>' for v, t in opts) + "</select>"  # noqa: E731
    if c.get("family") == "chatgpt":
        ms = codex_models(); cur = str(s.get("model") or "")
        o.append("<label>Model" + sel("model", cur, [("", "default of Codex")] + [(m, m) for m in ms] + ([(cur, cur + " (not in the list of Codex)")] if cur and cur not in ms else [])) + "</label>")
        o.append("<label>Thinking effort" + sel("effort", s.get("effort") or "medium", [(e, e) for e in castlib.EFFORTS]) + "</label>")
        note = "Used from the next call. The models are those that Codex lists on this machine."
    elif c.get("kind") == "main":
        o.append(f'<label>Model<input name="model" type="text" value="{E(str(s.get("model") or ""))}" placeholder="default" list="claude-models" autocomplete="off"><datalist id="claude-models"><option value="opus"><option value="sonnet"><option value="haiku"></datalist></label>')
        o.append("<label>Permission mode" + sel("permission_mode", s.get("permission_mode") or "auto", [("auto", "auto: an automatic check approves his steps"), ("acceptEdits", "acceptEdits: file edits pass, other steps that need approval are refused"), ("plan", "plan: he reads and plans, and changes nothing")]) + "</label>")
        o.append(f'<label class="check"><input type="checkbox" name="may_work"{" checked" if s.get("may_work") else ""}> May do the work himself</label>')
        note = ("Used from his next message in the chat. Leave the model empty for the default of Claude Code. When \u201cMay do the work himself\u201d is off, he can read files, start Hands and reviewers, "
                "call the Writer and look at the state of git, and the Lab refuses any step of his own that changes a file or runs another command.")
    else:
        o.append("<label>Model" + sel("agent_model", agent_model(c), [("inherit", "inherit: the same as the session that starts it")] + [(m, m) for m in AGENT_MODELS[1:]]) + "</label>")
        note = f"This is the <code>model:</code> line of <code>{E(c['agent'])}</code>. It applies to sessions started afterwards; a session that is already running keeps what it read."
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
    body = f'<div class="cast-page" data-cast="{cid}">{who}{now}{cost}{hist}{lessons}{"".join(instr)}{settings}{summon}</div>'
    return shell(c["name"], "/cast", body, toc)


DIAGRAM = """<figure class="cast-map"><svg viewBox="0 0 780 250" role="img" aria-label="Who calls whom: you talk with the Archmage, who sends Hands and starts reviewers; Hands ask the Writer for text; everything is reported to the Herald, who tells you; you ask the owl.">
<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z"/></marker></defs>
<g class="edges">
<path d="M124 120 H206" marker-start="url(#ah)" marker-end="url(#ah)"/><text x="165" y="112">talk</text>
<path d="M70 96 V58" marker-end="url(#ah)"/><text x="78" y="81" class="l">ask</text>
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
<a href="/cast/owl"><rect class="gpt" x="20" y="14" width="100" height="40" rx="20"/><text x="70" y="39">The owl</text></a>
<a href="/cast/main"><rect x="210" y="100" width="120" height="40" rx="8"/><text x="270" y="125">The Archmage</text></a>
<a href="/cast/worker"><rect x="430" y="30" width="110" height="40" rx="8"/><text x="485" y="55">Hands</text></a>
<a href="#reviewers"><rect x="430" y="100" width="110" height="40" rx="8"/><text x="485" y="125">N_REVIEWERS</text></a>
<a href="/cast/writer"><rect class="gpt" x="640" y="30" width="110" height="40" rx="20"/><text x="695" y="55">The Writer</text></a>
<a href="/machines"><rect class="you" x="640" y="100" width="110" height="40" rx="8"/><text x="695" y="125">Machines</text></a>
<a href="/cast/herald"><rect class="gpt" x="430" y="190" width="110" height="40" rx="20"/><text x="485" y="215">The Herald</text></a>
</g></svg><figcaption>Who calls whom. A solid arrow is a call; a dashed arrow is a report. Round boxes run on ChatGPT, square boxes on Claude.</figcaption></figure>"""


def cast_index():
    reg, now = castlib.registry(), cast_now()

    def card(c):
        n = len(runs_today(castlib.log_read(c["id"])))
        return (f'<a class="cast-card" href="/cast/{c["id"]}" style="--c:{E(c.get("color", ""))}">{face(c, 72)}<span><b>{E(c["name"])}</b><span class="small">{E(c.get("job", ""))}</span>'
                f'<span class="small muted"><span data-now="{c["id"]}">{now_html(now[c["id"]])}</span> · {n} run{"s" if n != 1 else ""} today</span></span></a>')
    nrev = sum(c.get("kind") == "reviewer" for c in reg.values())
    first = "".join(card(c) for c in reg.values() if c.get("kind") != "reviewer"); revs = "".join(card(c) for c in reg.values() if c.get("kind") == "reviewer")
    body = ('<h1>The cast</h1><p class="lead">Who does what in this project. Each is an agent or a part of the Lab. A page per character shows what it does, what it did and what it cost, and lets you change its instruction, its lessons and its settings.</p>'
            + DIAGRAM.replace("N_REVIEWERS", f"{nrev} reviewer{'s' if nrev != 1 else ''}") + f'<div class="cast-grid">{first}</div><h2 id="reviewers">The reviewers</h2><p class="muted">Each reads something and reports what should change. Their reports are under <a href="/reviews/index.md">Reviews</a>.</p><div class="cast-grid">{revs}</div>')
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
            text = base + ("\n" if base.splitlines()[-1:] and base.splitlines()[-1].startswith("- ") else "\n\n" if base else "") + f"- {time.strftime('%Y-%m-%d')}: {line}\n"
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
        if c.get("kind") not in ("reviewer", "worker"):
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
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") and k not in ("UV_RUN_RECURSION_DEPTH", "LAB_RULE_STUB", "LAB_RULE_KEEP", "LAB_STREAM_DUMP")}
    env["PATH"] = os.pathsep.join(d for d in env.get("PATH", "").split(os.pathsep) if os.path.realpath(os.path.dirname(d.rstrip(os.sep))) not in mine)
    if os.path.realpath(env.get("VIRTUAL_ENV") or os.sep) in mine:
        env.pop("VIRTUAL_ENV", None); env.pop("VIRTUAL_ENV_PROMPT", None)
    return env


WORK_LOCK = threading.Lock()   # the list of background work, when several rule runs end together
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
    m = agent_model(c)   # the setting on the reviewer's page: the `model:` line of its definition
    return cmd + (["--model", m] if m != "inherit" else [])


def rule_follow(item, adopt=False):
    """Start one rule run (or take up one that a server before this one started) and follow it to its end."""
    rid, c = item["id"], castlib.registry().get(item["who"]) or {}
    out, proc, err, timeout, pid = os.path.join(RULE_DIR, rid + ".jsonl"), None, None, False, item.get("pid")
    try:
        if not adopt:
            if not c.get("subagent"):
                err = "there is no such reviewer in cast.json"
            elif not os.environ.get("LAB_RULE_STUB") and not shutil.which("claude"):
                err = "Claude Code is not installed on this computer"
            else:
                os.makedirs(RULE_DIR, exist_ok=True)
                env = {k: v for k, v in child_env().items() if k not in ("LAB_TURN", "LAB_SUMMON")}
                env.update(LAB_SENT_BY="rule", LAB_BECAUSE=str(item.get("because") or ""), LAB_RULE_RUN=rid)
                with open(out, "w") as fo, open(out + ".err", "w") as fe:
                    proc = subprocess.Popen(rule_cmd(item, c), cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=fo, stderr=fe, start_new_session=True)
                pid = proc.pid
                rules.change(lambda items: [i.update(pid=pid) for i in items if i.get("id") == rid])
        deadline = (item.get("started") or time.time()) + (item.get("limit_s") or 1200)
        while err is None:
            if not (proc.poll() is None if proc else pid_alive(pid, rid)):
                break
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
        rule_close(item, c, out, timeout, err)
    finally:
        RULE_LIVE.pop(rid, None)


def rule_close(item, c, out, timeout, err):
    """Write down how a rule run ended: its tokens and cost on the reviewer's own record of the run, a record of its
    own when the reviewer wrote none, and the end in the queue."""
    import work as worklib   # the list of background work (tools/work.py)
    rid, who, now, got = item["id"], item["who"], time.time(), rule_output(out)
    err = err or got["error"]
    limit = f_dur(item.get("limit_s") or 0)
    why = f"ran out of time: stopped after {limit}, the limit of a rule run" if timeout else (f"did not finish: {err}" if err else None)
    use = {k: got[k] for k in ("model", "tokens_in", "tokens_out", "cost_usd") if got[k] is not None}
    rec = next((r for r in reversed(castlib.log_read(who)) if r.get("rule_run") == rid), None) if re.fullmatch(r"[a-z]+", who or "") else None
    status = "ran out of time" if timeout else "failed"
    if rec and rec.get("ended"):
        status = rec.get("status") or "done"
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
    rules.change(lambda items: [i.update(status=status, ended=now, note=why, error=(tail[0][:300] if tail else None), **use) for i in items if i.get("id") == rid])
    for f in (out, out + ".err"):
        if os.path.exists(f) and not os.environ.get("LAB_RULE_KEEP"):
            os.remove(f)


def rules_tick():
    """Start what may start, and take up again what a server before this one left running."""
    open(rules.ALIVE, "w").close()
    now, items = time.time(), rules.load()
    running = [i for i in items if i.get("status") == "running"]
    due = [i for i in items if i.get("status") == "waiting" and (i.get("not_before") or 0) <= now]
    lost = [i for i in running if i["id"] not in RULE_LIVE]
    if not lost and not (due and len(running) < RULE_MAX):
        return
    start, adopt = [], []

    def pick(items):
        n = sum(1 for i in items if i.get("status") == "running")
        for i in items:
            if i.get("status") == "running" and i["id"] not in RULE_LIVE:
                if i.get("pid"):
                    adopt.append(dict(i))
                else:   # the server stopped between taking the entry and starting it
                    i.update(status="waiting", started=None); n -= 1
        for i in sorted(items, key=lambda i: i.get("queued") or 0):
            if i.get("status") == "waiting" and (i.get("not_before") or 0) <= now and n < RULE_MAX:
                i.update(status="running", started=now); n += 1; start.append(dict(i))
    rules.change(pick)
    for i, ad in [(i, False) for i in start] + [(i, True) for i in adopt]:
        if i["id"] not in RULE_LIVE:
            t = threading.Thread(target=rule_follow, args=(i, ad), daemon=True)
            RULE_LIVE[i["id"]] = t
            t.start()


def rules_view():
    """The queue for the browser: what waits and what runs, and what ended today."""
    today = time.strftime("%Y-%m-%d")
    keep = ("id", "who", "because", "page", "status", "queued", "not_before", "started", "ended", "note")
    return [{k: i.get(k) for k in keep} for i in rules.load() if i.get("status") in ("waiting", "running") or time.strftime("%Y-%m-%d", time.localtime(i.get("ended") or 0)) == today]


def rules_loop():
    k = 0
    while True:
        for step in (rules_tick, exp_tick) + ((exp_returns,) if k % 3 == 0 else ()):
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
        if experiment.missing(st)[0] or (rec.get("launch") and not rec.get("ended")):
            return False
        os.makedirs(experiment.state_dir(name), exist_ok=True)
        log = open(experiment.run_log(name), "ab")
        log.write(f"# {time.strftime('%Y-%m-%d %H:%M:%S')} the Lab starts: {st['command']}\n".encode()); log.flush()
        experiment.launch_record(name, st, by="lab")
        env = {k: v for k, v in child_env().items() if k not in ("LAB_SENT_BY", "LAB_BECAUSE", "LAB_TURN", "LAB_SUMMON", "LAB_RULE_RUN")}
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
        if isinstance(rd, dict) and rd.get("argv") and not rd.get("done"):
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
    else:
        cls, word = "", pill_raw("warn", "open") + " under 10 minutes, so it does not hold the launch"
    return (f'<div class="exp-flag{cls}"><div><b>Flag <a href="{E(cards.page_url(f["family"]))}">{E(f["id"])}</a></b> {word}</div><div>{E(f.get("what") or "")}</div>'
            f'<div class="muted">Found {"in the code" if f.get("how") == "code" else "by a model that read the script"}: {E(f.get("why") or "")}. It would save about {f["saving"]:.0f} min on this run.</div></div>')


def exp_header(name):
    """What the server puts at the top of an experiment page: the state of the experiment as a row of steps, the stored
    start command, the flags that apply, what the owner has to approve, a returned run, and its reviews as cards."""
    st, reg = experiment.status(name), castlib.registry()
    ln, j, seen, rd, pending = st["launch"], st["judge"], st["seen"], st["ready"] or {}, st["pending"]
    steps, notes = [], []   # a note: (class, html)
    step = lambda label, cls="", title="": steps.append(f'<span class="{cls}"' + (f' title="{E(title)}"' if title else "") + f">{label}</span>")  # noqa: E731
    step("bars written", "on" if st["bars"] else "")
    if (ln and ln.get("judge") and not pending) or st["judge_ok"]:
        step("Judge: may launch", "on")
    elif j and j["ruling"] == "not yet" and (pending or not ln):
        step("Judge: not yet", "warn", j.get("reason") or "")
    elif st["stale"]:
        step("Judge: may launch", "warn", "The ruling was given on an older text of the Bars or the Setup."); notes.append(("warn", "The Bars or the Setup section changed after the Judge ruled, so a new ruling is needed."))
    else:
        step("Judge: may launch")
    was = seen if pending else (ln or {}).get("seen") or seen
    if was:
        step("seen by you" + ("" if was.get("own") else f' <small>same as <a href="/experiments/{E(was["of"])}/index.md">{E(was["of"])}</a></small>'), "on", "Approved " + exp_time(was.get("t")))
    else:
        step("seen by you", "warn" if st["needs_approval"] else "")
    live = bool(ln and not st["ended"] and not pending)
    if live:
        step("running", "now")
    else:
        step("running" if not ln or pending else "ran", "on" if ln and not pending else "")
    step("scored", "on" if st["scored"] or st["scored_on_page"] else "")
    aud = st["audit"]
    step("audited" if not aud or aud["ruling"] == "fine" else "audited: problems found", ("on" if aud["ruling"] == "fine" else "warn") if aud else "warn" if st["scored"] else "",
         "" if aud or not st["scored"] else "Scored, and the Tracker has not ruled yet.")
    if st["bars"] and not ln and not st["older"]:
        if not st["setup"]:
            notes.append(("warn", "The page has no Setup section; a launch needs one."))
        elif st["setup_lacks"]:
            notes.append(("warn", E("The Setup section does not name: " + ", ".join(st["setup_lacks"]) + ".")))
    if st["command"]:
        by_lab = bool(ln and ln.get("by") == "lab" and not pending)
        notes.append(("cmd", ("Start command, started by the Lab: " if by_lab else "Start command, stored: ") + f"<code>{E(st['command'])}</code>"
                      + (" The Lab starts it when nothing is missing." if pending else "") + (" It was not shown to you, because this page repeats an approved one." if pending and seen and not seen.get("own") else "")))
    elif pending:
        notes.append(("", "Declared ready without a start command: the run is started by hand."))
    if pending:
        miss = [m for m in experiment.missing(st)[0] if not m.startswith("the open flag")]
        if miss:
            notes.append(("warn" if ln else "", "A launch waits for: " + E("; ".join(m.split(";  python3")[0] for m in miss)) + "."))
    if st["request"]:
        notes.append(("warn", pill_raw("warn", "asks for more than the card says") + " " + E("; ".join(st["request"]) + ".") + (f' <a href="{E(cards.page_url(st["family"]))}">The card</a>.' if st["family"] else "") + " This does not hold the launch."))
    if rd and st["reading"] and st["reading"].startswith(("left out", "the reading check")):
        notes.append(("warn", E("Looking for flags by reading the script: " + st["reading"] + ". Flags were looked for in the code only.")))
    if ln:
        end = ln["t"] + ln["minutes"] * 60 if ln.get("minutes") else None
        est = st["estimate"] if st["estimate"] and st["estimate"].get("t", 0) >= ln["t"] else None
        t = f"Launched {exp_time(ln['t'])}" + (f" on {ln['where']}" if ln.get("where") else "") + (f", job {ln['job']}" if ln.get("job") else "")
        if st["ended"]:
            t += f"; ended {exp_time(st['ended'])}, after {f_dur(st['ended'] - ln['t'])}" + (f" (expected {f_dur(ln['minutes'] * 60)})" if ln.get("minutes") else "") + (f"; {st['stopped']}" if st.get("stopped") else "")
        elif end:
            t += f"; expected to take {f_dur(ln['minutes'] * 60)}, until about {exp_time(end)}"
        t = E(t)
        if est and not st["ended"]:
            who = (reg.get(est.get("by")) or {}).get("name")
            t += f"; <b>{E(who) if who else 'the estimate'}{' estimates' if who else ''} the end at {exp_time(est['ends'])}</b>"
        t += "." + (f" Scored {exp_time(st['scored'])}." if st["scored"] else "") + (f" It is a {E(ln['note'])}." if ln.get("note") else "")
        if ln.get("exit_t") and not (st["ended"] and abs(st["ended"] - ln["exit_t"]) < 2):
            t += f" The start command ended {exp_time(ln['exit_t'])}" + (f" with code {ln['exit']}" if ln.get("exit") is not None else "") + "."
        notes.append(("", t))
        if ln.get("forced"):
            notes.append(("warn", pill_raw("warn", "launched without approval") + " " + E(f"Reason given: {ln['forced']}. Missing at the launch: {'; '.join(ln.get('missing') or [])}.")))
        if st["bars_changed"] and not pending:
            notes.append(("warn", "The Bars section is not the text this run was launched on."))
    if st["scored"] and not st["audit"]:
        notes.append(("", pill_raw("mid", "not yet audited") + " The Tracker has not ruled since the scoring; links to this page carry the same mark."))
    elif st["audit"] and st["audit"]["ruling"] != "fine":
        notes.append(("warn", pill_raw("warn", "audit found problems") + " " + E(st["audit"].get("reason") or "")))
    if st["family"]:
        notes.append(("", f'Family of similar scripts: <a href="{E(cards.page_url(st["family"]))}">{E(st["family"])}</a>.'))
    if st["older"]:
        notes.append(("", "This page is older than the reviews: no launch and no review was recorded for it."))
    notes_h = "".join(f'<p class="exp-note {cls}">{t}</p>' for cls, t in notes)
    flags_h = "".join(flag_html(f, pending) for f in st["flags"] if pending or f["blocks"] or f.get("put_off_here"))
    back = ""
    for r in st["returned"]:
        c = reg.get(r["who"]) or {}
        act = next((x.get("action") for x in reversed((experiment.load().get(name) or {}).get("returns") or []) if x.get("run") == r.get("run")), None)
        what = {"archmage": "The Archmage was told and decides; no job was stopped by this.", "owner": "It waits for you: the run is long, so stopping it is your decision.",
                "ended": "The run had ended by then; the reason stands for the next run."}.get(act, "The Lab is passing it on.")
        back += (f'<div class="exp-back"><h3>Returned by {E(c.get("name") or r["who"])}</h3><p>{E(r.get("reason") or "")}</p>'
                 + (f'<p>Estimated saving: about {r["saving_min"]:g} min.</p>' if r.get("saving_min") is not None else "") + f'<p class="muted small">{what}</p></div>')
    ask = ""
    if st["needs_approval"]:
        md = lambda t: markdown.markdown(t, extensions=["tables", "fenced_code"])  # noqa: E731
        if st["differs"] is None:
            shown = ('<p>This is a new experiment, and you have not seen its bars. A launch waits for you.</p><h4>Bars</h4><div class="exp-shown">' + md(st["bars_text"]) + "</div>"
                     + '<h4>Setup</h4><div class="exp-shown">' + (md(st["setup_text"]) if st["setup"] else '<p class="muted">The page has no Setup section yet.</p>') + "</div>")
        else:
            ls = st["last_seen"]
            lead = ("The start command changed since you approved this page" if st["cmd_changed"] else
                    f'It repeats <a href="/experiments/{E(ls["of"])}/index.md">{E(ls["of"])}</a>, which you approved on {E(experiment.day(ls["t"]))}, with these changes'
                    if ls["of"] != name else f"The bars or the setup changed since you approved them on {E(experiment.day(ls['t']))}")
            shown = f'<p>{lead}. Old value, then new value:</p><ul class="exp-diff">' + "".join(f"<li>{E(x)}</li>" for x in st["differs"]) + "</ul>"
        if pending and st["command"]:
            shown += (f'<h4>Start command</h4><pre class="exp-cmd">{E(st["command"])}</pre><p class="small">Pressing the button lets the Lab run this command, exactly as written, from the top of the project. '
                      "It starts once the Judge has ruled “may launch” and no open flag holds it; if that is already so, it starts at once.</p>")
        ask = (f'<div class="exp-ask"><h3>Needs your approval</h3>{shown}<div class="cform-f"><button type="button" id="exp-approve" data-name="{E(name)}" data-bars="{E(st["marks"]["bars_hash"] or "")}" '
               f'data-setup="{E(st["marks"]["setup_hash"] or "")}">{"I have seen these: start it" if pending and st["command"] else "I have seen these: it may launch"}</button><span class="form-msg muted small"></span></div>'
               '<p class="muted small">Your approval holds for the Bars and the Setup sections as they are now; a change to either needs a new one. The Judge rules separately.</p></div>')
    cards_h = []
    for who, moment, words in experiment.EXPECTED:
        c = reg.get(who)
        if not c:
            continue
        mine = [r for r in st["reviews"] if r.get("who") == who]
        if who == "referee":
            before = lambda r: r.get("ruling") in experiment.BEFORE or (not r.get("ruling") and (r.get("because") == experiment.RULE_BEFORE or not (ln and (r.get("started") or 0) >= ln["t"])))  # noqa: E731
            mine = [r for r in mine if before(r) == (moment == "before")]
        elif ln:   # of this run
            mine = [r for r in mine if (r.get("started") or 0) >= ln["t"] - 5] or ([] if moment == "running" else mine)
        r = mine[-1] if mine else None
        rep = REPORTS.get((who, moment))
        rep_h = f'<div class="small"><a href="/experiments/{E(name)}/{rep[0]}">{rep[1]}</a></div>' if rep and os.path.exists(os.path.join(PAGES, "experiments", name, rep[0])) else ""
        waits = next((i for i in rules.load() if i.get("status") == "waiting" and i.get("who") == who and i.get("page") == st["page"]), None) if r is None or r.get("ended") else None
        if waits and (r is None or (r.get("ended") or 0) < (waits.get("queued") or 0)):
            late = (waits.get("not_before") or 0) > time.time()
            body = (f'<div class="v">{pill_raw("mid", "queued")} ' + (f"starts about {exp_time(waits['not_before'])}" if late else "waits for a free place") + f'</div><div class="why">{E(words)} · rule: <b>{E(waits.get("because") or "")}</b></div>')
        elif r is None:
            body = f'<div class="v">not yet</div><div class="why">{E(words)}</div>'
        else:
            if not r.get("ended"):
                v = pill_raw("mid", "reading") + f" since {exp_time(r.get('started'))}"
            elif r.get("ruling"):
                v = pill_raw(RULING_CLS.get(r["ruling"], "mid"), r["ruling"]) + (" " + pill_raw("warn", "for an older text") if st["stale"] and moment == "before" and r is j and not ln else "")
            else:
                v = pill(r.get("status")) + (" no ruling was given" if r.get("status") == "done" else "")
            o = origin_html(r)
            link = str(r.get("link") or "")
            body = (f'<div class="v">{v}</div><div class="why">{E(words)}{" · " + o if o else ""}</div>' + (f'<div class="muted">{E(r["reason"])}</div>' if r.get("reason") else "")
                    + (f'<div class="small"><a href="{E(link)}">Read the report</a></div>' if link.startswith("/") and not (rep and rep_h and link.endswith("/" + rep[0])) else ""))
        cards_h.append(f'<div class="rev{" dim" if r is None and not waits else ""}">{pic(c["portrait"], 36, "alt=\"\"")}<div><b><a href="/cast/{who}">{E(c["name"])}</a></b>{body}{rep_h}</div></div>')
    return (f'<section class="exp-head" data-exp="{E(name)}"><div class="state">' + "<i>›</i>".join(steps) + f"</div>{notes_h}{flags_h}{back}{ask}"
            + (f'<div class="reviews">{"".join(cards_h)}</div>' if cards_h else "") + "</section>")


def exp_page(rel, body):
    """The rendered page of an experiment with its header, placed under the title."""
    name = experiment.name_of(rel.replace(os.sep, "/"))
    if not name:
        return body
    head = exp_header(name)
    return body.replace("</h1>", "</h1>" + head, 1) if "</h1>" in body else head + body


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
        if not x or x.group(1) not in marks or target.rstrip("/").removesuffix("/index.md") == here:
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
            state = pill_raw({"open": "warn", "fixed": "good"}.get(f.get("state"), "mid"), f.get("state") or "open") + (f'<div class="muted small">{E(f["reason"])}</div>' if f.get("reason") else "")
            where = (f'<div class="muted small"><code>{E(f["file"])}{"::" + E(f["function"]) if f.get("function") else ""}</code></div>' if f.get("file") else "")
            who = (castlib.registry().get(f.get("by")) or {}).get("name")
            o.append(f'<tr><td class="mono">{E(f["id"])}</td><td>{state}</td><td>{E(f.get("what") or "")}<div class="muted small">Seen: {E(f.get("seen") or "")}{" · " + E(who) if who else ""}</div>{where}</td>'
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


def page_extras(rel, body):
    """What the server adds to a rendered page: the header of an experiment, the tables of a card, the audit marks."""
    return audit_links(rel, card_page(rel, exp_page(rel, body)))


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
        if path not in ("/api/ask", "/api/archmage", "/api/archmage/new", "/api/archmage/stop") and not m and not x:
            return self.send("not found", code=404)
        try:
            q = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0) or b"{}")
            if x:   # the owner has seen the bars and the setup of this page as they were shown, and lets it start
                q = q if isinstance(q, dict) else {}
                err = experiment.approve(x.group(1), dict(bars_hash=q.get("bars_hash") or None, setup_hash=q.get("setup_hash") or None))
                if not err:   # the command stored by `experiment.py ready`, never anything of this request, starts if nothing else is missing
                    try:
                        lab_launch(x.group(1))
                    except Exception:  # noqa: BLE001  the next look at the experiments tries again
                        pass
                return self.send(json.dumps(dict(error=err) if err else dict(ok=True)), "application/json")
            if m:
                return self.send(json.dumps(cast_post(m.group(1), m.group(2), q if isinstance(q, dict) else {})), "application/json")
            if path == "/api/archmage":
                text = str(q.get("text") or "").strip()
                if not text:
                    return self.send(json.dumps(dict(error="empty message")), "application/json")
                err = arch_start(text)
                if err:
                    return self.send(json.dumps(dict(error=err)), "application/json")
                time.sleep(0.15)
                return self.send(json.dumps(arch_view()), "application/json")
            if path == "/api/archmage/stop":
                ARCH_RUN["stopped"] = True
                if ARCH_RUN.get("proc"):
                    ARCH_RUN["proc"].terminate()
                return self.send(json.dumps(dict(ok=True)), "application/json")
            if path == "/api/archmage/new":
                if ARCH_RUN["busy"]:
                    return self.send(json.dumps(dict(error="Stop him first.")), "application/json")
                with ARCH_LOCK:
                    arch_save(dict(session=None, started=False, chat=[]))
                return self.send(json.dumps(arch_view()), "application/json")
            page = os.path.normpath(str(q.get("page") or "").lstrip("/"))
            if page.startswith("..") or not page.endswith(".md") or not os.path.exists(os.path.join(PAGES, page)):
                page = ""
            text, err = ask_owl(page, str(q.get("selection") or ""), str(q.get("question") or ""), q.get("history") or [])
            if err:
                return self.send(json.dumps(dict(error=err)), "application/json")
            return self.send(json.dumps(dict(text=text, html=markdown.markdown(text, extensions=["tables", "fenced_code"]))), "application/json")
        except Exception as e:  # noqa: BLE001
            return self.send(json.dumps(dict(error=repr(e)[:300])), "application/json")

    def do_GET(self):
        if not self.local():
            return
        u = urllib.parse.urlparse(self.path); path = urllib.parse.unquote(u.path); qs = urllib.parse.parse_qs(u.query)
        try:
            if path == "/":
                return self.send(dashboard())
            if path == "/api/status":
                if "refresh" in qs:
                    poll_once()
                with LOCK:
                    return self.send(json.dumps(dict(STATUS, machines=machines_client(), agents=work_file(), news=news_today(), digest=herald_today(), arch=dict(busy=ARCH_RUN["busy"], activity=ARCH_RUN["activity"], since=ARCH_RUN["since"], refused=arch_refused()), experiments=exp_running(), rules=rules_view(), cast_now=cast_now(), now=time.time())), "application/json")
            if path == "/api/archmage":
                return self.send(json.dumps(arch_view()), "application/json")
            if path == "/machines":
                return self.send(machines())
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
            if rel.startswith("assets" + os.sep):   # the app's own script, look and portraits; a project may put its own portraits in pages/assets/cast
                own = os.path.join(ASSETS, rel[7:])
                if os.path.isfile(own) and inside(own, ASSETS) and (rel in APP_ONLY or not os.path.isfile(full)):
                    full = own
            if os.path.isdir(full):
                rel = os.path.join(rel, "index.md"); full = os.path.join(PAGES, rel)
            if rel.endswith(".md") and os.path.exists(full):
                body, toc, title = render_md(rel)
                return self.send(shell(title, "/" + rel, f'<article class="prose">{page_extras(rel, body)}</article>', toc))
            if os.path.isfile(full):
                return self.send(open(full, "rb").read(), mimetypes.guess_type(full)[0] or "application/octet-stream")
            return self.send(shell("Not found", "", "<h1>Not found</h1><p>No such page.</p>"), code=404)
        except Exception as e:  # noqa: BLE001
            return self.send(shell("Error", "", f"<h1>Error</h1><pre>{html.escape(repr(e))}</pre>"), code=500)


APP_ONLY = (os.path.join("assets", "app.js"), os.path.join("assets", "app.css"))   # never taken from the project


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
    for name, rec in sorted(experiment.load().items()):   # noticed, not counted: a run that ended without the two reports
        if isinstance(rec, dict) and rec.get("launch") and rec.get("ended"):
            for f, who in (("time.md", "the Clockwright's report on time"), ("resources.md", "the Vaultwarden's report on resources")):
                if not os.path.exists(os.path.join(PAGES, "experiments", name, f)):
                    print(f"NOTE experiments/{name}: the run ended and {who} ({f}) is not in its folder")
    print(f"{sum(1 for _ in all_pages())} pages checked, {bad} problem{'s' if bad != 1 else ''}")
    return bad


def serve(port=None):
    port = port or project.config()["port"]
    os.makedirs(STATE, exist_ok=True)
    for p in project.config()["problems"]:
        print(f"lab.json: {p}")
    httpd = ThreadingHTTPServer(("127.0.0.1", port), H)   # this computer only
    threading.Thread(target=poller, daemon=True).start()
    threading.Thread(target=herald_loop, daemon=True).start()
    threading.Thread(target=rules_loop, daemon=True).start()
    print(f"Research Lab for {project.config()['project'] or ROOT} at http://127.0.0.1:{port}  (Ctrl-C to stop)", flush=True)
    httpd.serve_forever()
