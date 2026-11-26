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
import shutil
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
import project  # noqa: E402  the Lab folder that is served and its lab.json (tools/project.py)
from project import LABREL, PAGES, ROOT, STATE  # noqa: E402

ASSETS = os.path.join(HERE, "assets")
WORK_TOOL = os.path.join(APP, "tools", "work.py")
SECTIONS = [("findings", "Findings"), ("experiments", "Experiments"), ("log", "Log"), ("reviews", "Reviews"), ("guide", "Guide")]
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
    past = {}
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
<button class="pp" id="pp-arch" data-open="archmage" type="button" style="--c:#8fb4ff" title="Talk with the Archmage, the main agent">{pic(face_of("main", "archmage"), 44)}<span class="pp-t">Archmage<small id="arch-s">talk</small></span></button>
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
ARCH_RUN = dict(busy=False, activity="", partial="", proc=None, since=0)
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


def arch_work(verb, note=None, asked=None):
    cmd = [sys.executable, WORK_TOOL, verb, "Archmage", "--who", "main"] + (["--note", note] if note else []) + (["--asked", asked] if asked else [])
    subprocess.run(cmd, capture_output=True)


def arch_start(text):
    """Start one turn in the background. Returns a sentence if he is busy, else None."""
    with ARCH_LOCK:
        if ARCH_RUN["busy"]:
            return "The Archmage is still working on the last message."
        ARCH_RUN.update(busy=True, activity="", partial="", since=time.time(), stopped=False)
    threading.Thread(target=arch_run, args=(text,), daemon=True).start()
    return None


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


def arch_run(text):
    """One turn: run Claude Code without a terminal, in the lasting session of the Lab, and follow its steps."""
    import uuid
    with ARCH_LOCK:
        d = arch_state()
        if not d["session"]:
            d["session"], d["started"] = str(uuid.uuid4()), False
        d["chat"].append(dict(role="you", text=text, t=time.time())); arch_save(d)
        sid, started = d["session"], d["started"]
    st = (castlib.registry().get("main") or {}).get("settings") or {}
    mode = st.get("permission_mode") if st.get("permission_mode") in ARCH_MODES else "auto"
    cmd = ["claude", "-p", text, "--output-format", "stream-json", "--verbose", "--permission-mode", mode, "--append-system-prompt", with_lessons("main", brief("main"))]
    if re.fullmatch(r"[A-Za-z0-9._\[\]-]+", str(st.get("model") or "")):
        cmd += ["--model", st["model"]]
    cmd += ["--resume", sid] if started else ["--session-id", sid]
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
    answer, err, t0 = "", None, time.time()
    model, tin, tout, cost, tasks = None, None, None, None, {}
    arch_work("start", "thinking", asked=text)
    try:
        if not shutil.which("claude"):
            raise FileNotFoundError("claude")
        proc = subprocess.Popen(cmd, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        ARCH_RUN.update(proc=proc)
        for ln in proc.stdout:
            try:
                ev = json.loads(ln)
            except ValueError:
                continue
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
    with ARCH_LOCK:
        d = arch_state(); d["started"] = True
        if stopped:
            d["chat"].append(dict(role="archmage", text="Stopped." + (" Before stopping I had written:\n\n" + ARCH_RUN["partial"] if ARCH_RUN["partial"] else ""), t=time.time()))
        elif err:
            d["chat"].append(dict(role="archmage", text="I could not finish: " + str(err), error=True, t=time.time()))
        else:
            d["chat"].append(dict(role="archmage", text=answer, t=time.time()))
        arch_save(d)
    long = time.time() - t0 > 60
    cmdw = [sys.executable, WORK_TOOL, "fail" if err and not stopped else "done", "Archmage", "--who", "main", "--note", "stopped" if stopped else ("answered in the chat" if not err else "did not finish")]
    if long and answer and not stopped:
        cmdw += ["--say", (answer.strip().split("\n\n")[0])[:320]]
    cmdw += ["--result", "stopped" if stopped else (str(err)[:400] if err else " ".join(answer.split())[:400])]
    for flag, v in (("--tokens-in", tin), ("--tokens-out", tout), ("--cost", cost), ("--model", model)):
        if v is not None:
            cmdw += [flag, str(v)]
    subprocess.run(cmdw, capture_output=True)
    ARCH_RUN.update(busy=False, activity="", partial="", proc=None, stopped=False)


def arch_view():
    with ARCH_LOCK:
        d = arch_state()
    chat = [dict(m, html=markdown.markdown(m["text"], extensions=["tables", "fenced_code"]) if m["role"] != "you" else None) for m in d["chat"][-60:]]
    return dict(chat=chat, busy=ARCH_RUN["busy"], activity=ARCH_RUN["activity"], since=ARCH_RUN["since"],
                partial=markdown.markdown(ARCH_RUN["partial"], extensions=["tables", "fenced_code"]) if ARCH_RUN["busy"] and ARCH_RUN["partial"] else "")


# ------------------------------------------------------------------ the cast: one page per character
PER_PAGE = 30
AGENT_MODELS = ("inherit", "opus", "sonnet", "haiku")
CODEX_MODELS = dict(t=0, items=[])
E = html.escape


def cast_client():
    """The cast as the browser needs it (assets/app.js): name, short label, the name of the portrait, color, by id."""
    return {cid: dict(name=c["name"], job=c.get("label", ""), img=c["portrait"], col=c.get("color", "#8d8c84"), plain=bool(c.get("plain")),
                      gpt=c.get("family") == "chatgpt", does=c.get("job", "")) for cid, c in castlib.registry().items()}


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
    lesson = f"About the run of {f_when(r.get('started'))}" + (f' ("{" ".join(str(asked).split())[:70]}")' if asked and c["id"] != "owl" else "") + ": "
    return (f'<li class="run" data-run="{E(r.get("run") or "")}"><div class="run-h"><span class="num muted">{f_when(r.get("started"))}</span><b>{E(r.get("name") or "")}</b>{pill(r.get("status"))}'
            f'<span class="muted small num run-n">{f_dur(r.get("seconds"))} · {tokens_of(r)}</span></div>{ask_h}{f"<p class=\'run-r small\'>{res}</p>" if res else ""}'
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
        note = "Used from his next message in the chat. Leave the model empty for the default of Claude Code."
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
        err = arch_start(f"Send {c['name'][0].lower() + c['name'][1:]} (the subagent type \"{c['subagent']}\") on the task below, and tell me what comes back.\n\n{text[:6000]}")
        return dict(error=err + " Wait until he has finished, or stop him in his chat.") if err else dict(ok=True)
    return dict(error="No such action.")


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
        if path not in ("/api/ask", "/api/archmage", "/api/archmage/new", "/api/archmage/stop") and not m:
            return self.send("not found", code=404)
        try:
            q = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0) or b"{}")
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
                    return self.send(json.dumps(dict(STATUS, machines=machines_client(), agents=work_file(), news=news_today(), digest=herald_today(), arch=dict(busy=ARCH_RUN["busy"], activity=ARCH_RUN["activity"], since=ARCH_RUN["since"]), cast_now=cast_now(), now=time.time())), "application/json")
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
                return self.send(shell(title, "/" + rel, f'<article class="prose">{body}</article>', toc))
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
    print(f"Research Lab for {project.config()['project'] or ROOT} at http://127.0.0.1:{port}  (Ctrl-C to stop)", flush=True)
    httpd.serve_forever()
