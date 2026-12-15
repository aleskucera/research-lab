"""The findings of a project in the Lab: one page per finding, the list of findings, and the owner's two buttons.

A finding is one statement we believe and can build on, because experiments support it (guide/findings.md). Each has
a page file pages/findings/<slug>.md in a fixed form: the statement as its title, a fenced block `finding` with its
fields (level, why, who suggested the level and when, kind, role for the paper, relations, a figure), and the sections
"Where it holds", "What it rests on" (a fenced block `rests`), "What could overturn it" (a fenced block `objections`)
and "For the paper". A statement taken back keeps its page, with `status: withdrawn` (or narrowed, overtaken).

    /finding/<slug>        the page of one finding (finding_page)
    /findings/index.md     the list, in the order of pages/findings/order.md (list_page; list_html draws its body)

The number a reader sees is the place of the finding in order.md, never part of its file name. The owner confirms a
level with a button (owner check and one-time token, as for closing an investigation); the confirmation is kept in
<Lab folder>/findings.json with a hash of the statement and the level, so that a later change of either drops it.
"Have this test planned" under an objection puts an open item in front of the Archmage, as on an investigation page.

The functions of the server (the frame of a page, Markdown, the owner's check, the tokens) are reached through the
module `server`, which imports this one.
"""
import hashlib
import html
import json
import os
import re
import threading
import time

from dates import eu_date, eu_when

E = html.escape
DIR = "findings"
ORDER_REL = "findings/order.md"
LEVELS = {"established": "Established", "supported": "Supported", "tentative": "Tentative"}
GONE = {"withdrawn": "Withdrawn", "narrowed": "Narrowed", "overtaken": "Overtaken"}
LEVEL_DEF = {"established": "Repeated across training runs or tracks, nothing on record against it.",
             "supported": "Measured, but under one condition or with an open objection.",
             "tentative": "One run or an untested reading."}
ROLES = {"claim": ("Claims the paper could make", "Claim for the paper"), "limit": ("Limits the paper must state", "Limit to state"),
         "background": ("Background for us", "Background for us")}
KINDS = ("positive", "negative")
FIELDS = ("short", "level", "why", "suggested", "kind", "paper", "condition", "builds on", "limits", "takes back", "figure",
          "status", "stated", "withdrawn", "withdrawn by")
LISTS = ("builds on", "limits", "takes back")
REQUIRED = ("short", "level", "why", "suggested", "kind", "paper")
REQUIRED_GONE = ("short", "status", "withdrawn", "withdrawn by")
SECTIONS = ("where it holds", "what it rests on", "what could overturn it", "for the paper")
SECTIONS_GONE = ("where it was stated", "why it was taken back")
STATEMENT_MAX, PAGE_MAX = 40, 350
_C, _ORD = {}, {}
LOCK = threading.Lock()


def S():
    import server
    return server


def conf_file():
    return os.path.join(S().project.LAB, "findings.json")


# ------------------------------------------------------------------ reading the files
def rel_of(slug):
    return f"{DIR}/{slug}.md"


def full_of(slug):
    return os.path.join(S().PAGES, DIR, slug + ".md")


def block(src, kind):
    """(the body of the first fenced block marked kind, the text without it)."""
    b = re.search(rf"^```{kind}[ \t]*\n(.*?)^```[ \t]*$", src or "", re.M | re.S)
    return (b.group(1), (src[:b.start()] + src[b.end():]).strip()) if b else ("", (src or "").strip())


def fields_parse(src):
    """"key: value" lines; a line indented by two spaces continues the field above."""
    f, probs, last = {}, [], None
    for i, ln in enumerate((src or "").splitlines(), 1):
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        if ln[:1] in (" ", "\t") and last:
            f[last] = (f[last] + " " + ln.strip()).strip()
            continue
        m = re.match(r"([a-z ]+?)\s*:\s*(.*)", ln.strip(), re.I)
        if not m or m.group(1).lower() not in FIELDS:
            probs.append(f"line {i} of the finding block is not “field: text” with a known field ({ln.strip()[:50]})")
            last = None
            continue
        last = m.group(1).lower()
        f[last] = m.group(2).strip()
    return f, probs


def rests_parse(src):
    """One line per experiment: "<folder> | <what it showed for this finding>"."""
    out, probs = [], []
    for i, ln in enumerate((src or "").splitlines(), 1):
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        if ln[:1] in (" ", "\t") and out:
            out[-1]["text"] = (out[-1]["text"] + " " + ln.strip()).strip()
            continue
        name, _, text = ln.partition("|")
        name = name.strip()
        if not re.fullmatch(r"\d{4}-\d\d-\d\d-[A-Za-z0-9_-]+", name):
            probs.append(f"rests line {i} does not start with an experiment folder ({ln.strip()[:50]})")
            continue
        out.append(dict(name=name, text=text.strip()))
    return out, probs


def obj_key(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:60] or "objection"


def objections_parse(src):
    """One objection per line: "open: <what could overturn it> | by: <who raised it>", or "answered: … | by: … |
    answer: <a link to the answer>"; an optional "| experiment: <folder>" once a test of it is proposed."""
    out, probs = [], []
    for i, ln in enumerate((src or "").splitlines(), 1):
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        if ln[:1] in (" ", "\t") and out:
            out[-1]["text"] = (out[-1]["text"] + " " + ln.strip()).strip()
            continue
        m = re.match(r"\s*(open|answered)\s*:\s*(.+)", ln, re.I)
        if not m:
            probs.append(f"objections line {i} does not start with open: or answered: ({ln.strip()[:50]})")
            continue
        parts = [p.strip() for p in m.group(2).split("|")]
        o = dict(state=m.group(1).lower(), text=parts[0])
        for p in parts[1:]:
            k, _, v = p.partition(":")
            k = k.strip().lower()
            if k in ("by", "answer", "experiment") and v.strip():
                o[k] = v.strip()
            else:
                probs.append(f"objections line {i}: “{p[:40]}” is not by:, answer: or experiment:")
        if o["state"] == "answered" and not o.get("answer"):
            probs.append(f"objections line {i} is answered but names no answer (| answer: [where](link))")
        o["key"] = obj_key(o["text"])
        out.append(o)
    return out, probs


def read(slug):
    """A finding's page file, parsed (cached by its time of change), or None when it is not a finding page."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", slug or "") or slug in ("index", "order"):
        return None
    full = full_of(slug)
    mt = S()._mt(full)
    if not mt:
        return None
    if _C.get(slug, (None,))[0] == mt:
        return _C[slug][1]
    text = S().read_text(full)
    fsrc, rest = block(text, "finding")
    if not fsrc:
        _C[slug] = (mt, None)
        return None
    f, probs = fields_parse(fsrc)
    head, *parts = re.split(r"^## +", rest, flags=re.M)
    statement = next((ln[2:].strip() for ln in head.splitlines() if ln.startswith("# ")), "")
    secs = {}
    for p in parts:
        h, _, body = p.partition("\n")
        secs[h.strip().lower()] = (h.strip(), body.strip())
    rsrc, rprose = block((secs.get("what it rests on") or ("", ""))[1], "rests")
    osrc, oprose = block((secs.get("what could overturn it") or ("", ""))[1], "objections")
    rests, p1 = rests_parse(rsrc)
    objs, p2 = objections_parse(osrc)
    for k in LISTS:
        f[k] = [x.strip() for x in re.split(r"[,\s]+", f.get(k) or "") if x.strip()]
    fig = (f.get("figure") or "").partition("|")
    sm = re.match(r"(\d{4}-\d\d-\d\d)\s*(?:,|by)?\s*(.*)", f.get("suggested") or "")
    d = dict(slug=slug, rel=rel_of(slug), text=text, statement=statement, f=f, secs=secs, rests=rests, rests_prose=rprose,
             objections=objs, objections_prose=oprose, problems=probs + p1 + p2,
             level=(f.get("level") or "").lower(), status=(f.get("status") or "").lower(),
             figure=(fig[0].strip(), fig[2].strip()) if fig[0].strip() and fig[0].strip().lower() != "none" else None,
             sugg_date=sm.group(1) if sm else None, sugg_by=(sm.group(2).strip() if sm else "") or "")
    d["gone"] = d["status"] in GONE
    d["sec"] = lambda k, secs=secs: (secs.get(k) or ("", ""))[1]
    _C[slug] = (mt, d)
    return d


def slugs():
    d = os.path.join(S().PAGES, DIR)
    return sorted(n[:-3] for n in (os.listdir(d) if os.path.isdir(d) else []) if n.endswith(".md") and read(n[:-3]))


def order():
    """The order file: [(group, [slugs])] in the order of the file, and what it lacks. A finding that the file does not
    name is put at the end of a group "Not placed yet"."""
    full = os.path.join(S().PAGES, ORDER_REL)
    key = (S()._mt(full), tuple((s, S()._mt(full_of(s))) for s in sorted(os.listdir(os.path.join(S().PAGES, DIR))) if s.endswith(".md")) if os.path.isdir(os.path.join(S().PAGES, DIR)) else ())
    if _ORD.get("key") == key:
        return _ORD["value"]
    src, _ = block(S().read_text(full), "order")
    groups, probs, seen = [], [], set()
    for i, ln in enumerate(src.splitlines(), 1):
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        m = re.match(r"\s*group\s*:\s*(.+)", ln)
        if m:
            groups.append((m.group(1).strip(), []))
            continue
        s = ln.strip()
        if not groups:
            groups.append(("", []))
        if s in seen:
            probs.append(f"{s} stands twice in the order")
            continue
        seen.add(s)
        groups[-1][1].append(s)
    known = slugs()
    for g, ss in groups:
        for s in [s for s in ss if s not in known]:
            probs.append(f"the order names {s}, which is no finding page")
            ss.remove(s)
    loose = [s for s in known if s not in seen]
    if loose:
        groups.append(("Not placed yet", loose))
    v = dict(groups=[(g, ss) for g, ss in groups if ss], problems=probs, loose=loose)
    v["num"] = {s: i for i, s in enumerate((s for _, ss in v["groups"] for s in ss), 1)}
    v["group"] = {s: g for g, ss in v["groups"] for s in ss}
    v["seq"] = [s for _, ss in v["groups"] for s in ss]
    _ORD.update(key=key, value=v)
    return v


def words_list():
    """The words of the finding pages: "- **Term**: definition." lines under "## Words used on the finding pages" in order.md."""
    m = re.search(r"^## +Words used[^\n]*\n(.*?)(?=^## |\Z)", S().read_text(os.path.join(S().PAGES, ORDER_REL)), re.M | re.S)
    out = []
    for ln in (m.group(1) if m else "").splitlines():
        w = re.match(r"\s*-\s+\*\*([^*]+)\*\*\s*:\s*(.+)", ln)
        if w:
            out.append((w.group(1).strip(), w.group(2).strip()))
    return out


def all_findings():
    return {s: read(s) for s in slugs()}


def backlinks(F):
    """Each relation stored once, on the finding that builds (or limits, or takes back): the other side, derived."""
    by = {s: dict(built=[], limited=[], taken=[]) for s in F}
    for s, d in F.items():
        for k, w in (("builds on", "built"), ("limits", "limited"), ("takes back", "taken")):
            for t in d["f"][k]:
                if t in by:
                    by[t][w].append(s)
    return by


def resting_on(name):
    """The findings that rest on an experiment, in their order: [(number, slug, finding)]."""
    o = order()
    return [(o["num"].get(s, 0), s, d) for s, d in sorted(all_findings().items(), key=lambda t: o["num"].get(t[0], 999))
            if d and not d["gone"] and any(r["name"] == name for r in d["rests"])]


# ------------------------------------------------------------------ confirmation by the owner
def conf_load():
    try:
        d = json.load(open(conf_file(), encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def stamp(d):
    """What a confirmation is bound to: the statement and the level."""
    return hashlib.sha256((" ".join(d["statement"].split()) + "\n" + d["level"]).encode()).hexdigest()[:16]


def confirmed(d):
    """("yes", record) when the owner confirmed this statement at this level; ("changed", record) when it was confirmed
    and the statement or the level changed since; (None, None) when never confirmed."""
    r = (conf_load().get("confirmed") or {}).get(d["slug"])
    if not r:
        return None, None
    return ("yes" if r.get("hash") == stamp(d) else "changed"), r


def confirm_post(handler, slug, q):
    """The owner's "Confirm the level" on a finding page. Refused unless it is the owner's own click with the token of the page."""
    sv = S()
    err = sv.owner_refusal(handler)
    if err:
        return dict(error=err)
    got = sv.APPROVE_TOKENS.pop(q.get("token"), None) if isinstance(q.get("token"), str) and q.get("token") else None
    if not got or got[0] != f"finding:{slug}:confirm" or time.time() - got[1] > 86400:
        return dict(error="Refused: the request does not carry the token of the page as it was shown in a browser. Load the page again and press the button.")
    d = read(slug)
    if not d or d["gone"]:
        return dict(error="This finding has no level to confirm.")
    if d["level"] not in LEVELS:
        return dict(error="The level written on the page is not one of established, supported, tentative.")
    with LOCK:
        c = conf_load()
        c.setdefault("confirmed", {})[slug] = dict(date=time.strftime("%Y-%m-%d"), t=time.time(), level=d["level"], hash=stamp(d))
        sv.castlib.write_atomic(conf_file(), json.dumps(c, indent=1, ensure_ascii=False) + "\n")
    return dict(ok=True)


def plan_post(handler, slug, q):
    """The owner's "Have this test planned" under an objection: an open item for the Archmage, and the request kept in
    state/plan_requests.json under "finding:<slug>". Refused unless it is the owner's own click with the token of the page."""
    sv = S()
    err = sv.owner_refusal(handler)
    if err:
        return dict(error=err)
    key = str(q.get("key") or "")
    got = sv.APPROVE_TOKENS.pop(q.get("token"), None) if isinstance(q.get("token"), str) and q.get("token") else None
    if not got or got[0] != f"fplan:{slug}:{key}" or time.time() - got[1] > 86400:
        return dict(error="Refused: the request does not carry the token of the page as it was shown in a browser. Load the page again and press the button.")
    d = read(slug)
    o = next((o for o in (d or {}).get("objections") or [] if o["key"] == key), None)
    if not o:
        return dict(error="This objection is no longer on the page. Load the page again.")
    if o["state"] != "open" or o.get("experiment"):
        return dict(error="This objection has no test to ask for. Load the page again.")
    with sv.PLAN_LOCK:
        p = sv.plan_load()
        if key in (p.get("finding:" + slug) or {}):
            return dict(error="This was asked already.")
        one = lambda v: " ".join(str(v or "").split())  # noqa: E731
        item = sv.chat.item_add(f"**Have this test planned: {one(o['text'])}** The owner pressed “Have this test planned” under an objection on the finding “{one(d['statement'])}”"
                                + (f" (raised by {one(o.get('by'))})." if o.get("by") else "."),
                                f"[the finding's page](/finding/{slug}#obj-{key}), from the owner's button",
                                "Have a proposal written as for any experiment that tests this objection: a page with its question, bars and setup, the short proposal `short.md` written through the Writer and checked against `index.md`, the Judge, then `experiment.py ready`. "
                                f"Then add `| experiment: <its folder>` to this objection's line in {sv.LABREL}/pages/{rel_of(slug)}. Nothing is launched without the owner's approval on the experiment page.",
                                who="agent")
        p.setdefault("finding:" + slug, {})[key] = dict(t=time.time(), title=o["text"], item=item)
        sv.castlib.write_atomic(sv.PLAN_FILE, json.dumps(p, indent=1, ensure_ascii=False) + "\n")
    return dict(ok=True, item=item)


# ------------------------------------------------------------------ drawing
SHAPES = {
    "established": '<circle cx="7" cy="7" r="5.5" fill="currentColor" stroke="currentColor" stroke-width="1.6"/>',
    "supported": '<circle cx="7" cy="7" r="5.5" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M7 1.5a5.5 5.5 0 0 0 0 11z" fill="currentColor"/>',
    "tentative": '<circle cx="7" cy="7" r="5.5" fill="none" stroke="currentColor" stroke-width="1.6" stroke-dasharray="2.6 2"/>',
    "gone": '<circle cx="7" cy="7" r="5.5" fill="none" stroke="currentColor" stroke-width="1.4"/><path d="M3.1 10.9 10.9 3.1" stroke="currentColor" stroke-width="1.4"/>',
}
CLS = {"established": "est", "supported": "sup", "tentative": "ten", "gone": "wd"}


def level_word(d):
    """The level as the reader sees it: "Established" is shown as settled only once the owner confirmed it."""
    if d["gone"]:
        return GONE[d["status"]]
    w = LEVELS.get(d["level"], d["level"].capitalize() or "No level")
    return w + (" (suggested)" if d["level"] == "established" and confirmed(d)[0] != "yes" else "")


def mark(d, word=True, cls=""):
    k = "gone" if d["gone"] else d["level"] if d["level"] in LEVELS else "tentative"
    w = level_word(d)
    svg = f'<svg viewBox="0 0 14 14" aria-hidden="true">{SHAPES[k]}</svg>'
    label = (f'<span class="fd-lw">{E(w.replace(" (suggested)", ""))}' + ('<small> (suggested)</small>' if w.endswith("(suggested)") else "") + "</span>") if word else f'<span class="vh">{E(w)}</span>'
    return f'<span class="fd-lv fd-{CLS[k]}{" " + cls if cls else ""}" title="{E(w)}">{svg}{label}</span>'


def num(n, gone=False):
    return f'<span class="fd-no{" wd" if gone else ""}">{n or "–"}</span>'


def exp_label(name, X):
    """A short label of an experiment, from its folder name: ("Ramp edge form", ", 28.11."); its full title for the tip."""
    m = re.match(r"(\d{4})-(\d\d)-(\d\d)-(.*)", name)
    if not m:
        return name, ""
    words = m.group(4).replace("-", " ")
    return words[:1].upper() + words[1:], f"{int(m.group(3))}.{int(m.group(2))}."


FIG_WIDTH = 400   # px: the width an experiment page gives a figure drawn 320 units wide, so that its labels match the text


def figure_width(path, svg):
    """The largest width, in px, of a figure on a finding page: the one its experiment's own pages give it
    (`<figure class="nb-fig" style="max-width:Npx">` around the line that includes it, in short.md or index.md),
    else the experiments' rule: 400 px for a figure up to 400 units wide, its own width in units beyond. So a figure
    is drawn at the scale it has on the experiment's short page and its labels stay the size of the text."""
    sv = S()
    folder = path.split("/fig/")[0] if "/fig/" in path else os.path.dirname(path)
    pat = re.compile(r'<figure class="nb-fig"[^>]*?max-width:\s*(\d+)px[^>]*>\s*--8<--\s*"' + re.escape(path) + '"')
    for name in ("short.md", "index.md"):
        try:
            m = pat.search(sv.read_text(sv.in_pages(f"{folder}/{name}")))
        except (ValueError, OSError):
            m = None
        if m:
            return int(m.group(1))
    vb = re.search(r'viewBox="\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)', svg or "")
    return max(FIG_WIDTH, round(float(vb.group(1)))) if vb else FIG_WIDTH


def figure_html(fig):
    """A figure of an experiment, by reference: an SVG is put into the page (so it follows the colors), a picture is linked."""
    path, cap = fig
    sv = S()
    try:
        full = sv.in_pages(path)
    except ValueError:
        return ""
    if not os.path.isfile(full):
        return ""
    if path.lower().endswith(".svg"):
        inner = re.sub(r"<\?xml[^>]*\?>\s*", "", sv.read_text(full)).strip()
        w = figure_width(path, inner)
    else:
        inner, w = f'<img src="/{E(path)}" alt="">', figure_width(path, "")
    return f'<figure class="nb-fig fd-fig" style="max-width:{w}px">{inner}' + (f"<figcaption>{sv.md_inline(cap)}</figcaption>" if cap else "") + "</figure>"


def md(text, rel):
    return S().inv_md(text, rel)


def page_words(d, text):
    """The words of the shared list that this page uses, as the list the app folds and shows at their first use."""
    low = text.lower()
    hits = []
    for term, dfn in words_list():
        t = term.lower()
        stem = t[:-1] if t.endswith("s") and len(t) > 4 else t
        if re.search(r"(?<![\w-])" + re.escape(stem), low):
            hits.append((term, dfn))
    if not hits:
        return ""
    return f'<h2>Words used on this page</h2><ul>{"".join(f"<li><strong>{E(t)}</strong>: {S().md_inline(x)}</li>" for t, x in hits)}</ul>'


def ref_li(s, F, o):
    d = F.get(s)
    if not d:
        return f'<li><span class="fd-no">?</span><span></span><span class="muted">{E(s)}: no such finding</span></li>'
    return (f'<li>{num(o["num"].get(s), d["gone"])}{mark(d, word=False)}<a href="/finding/{E(s)}">{E(d["statement"])}</a></li>')


def path_line(slug, o, F):
    """The line above the title: Findings › its group › this finding, with the previous and the next in the order."""
    sep = '<span class="xp-sep" aria-hidden="true">›</span>'
    g = o["group"].get(slug) or ""
    parts = ['<span class="xp-step"><a href="/findings/index.md">Findings</a></span>']
    if g:
        parts.append(f'<span class="xp-step fd-grp">{sep}<span>{E(g)}</span></span>')
    d = F[slug]
    parts.append(f'<span class="xp-step">{sep}<span class="xp-chip">{E(d["f"].get("short") or slug)}</span></span>')
    seq = o["seq"]
    if slug in seq and len(seq) > 1:
        i = seq.index(slug)

        def arrow(j, word, sym):
            if not 0 <= j < len(seq):
                return f'<span class="xp-a off" aria-hidden="true">{sym}</span>'
            t = F[seq[j]]
            return f'<a class="xp-a" href="/finding/{E(seq[j])}" title="{word}: {o["num"][seq[j]]}. {E(t["f"].get("short") or seq[j])}" aria-label="{word} finding: {E(t["f"].get("short") or seq[j])}">{sym}</a>'
        parts.append(f'<span class="xp-nav">{arrow(i - 1, "Previous", "←")}{arrow(i + 1, "Next", "→")}</span>')
    return '<nav class="xt-path" aria-label="Where this finding belongs">' + "".join(parts) + "</nav>"


def level_html(d):
    """The level, its reason in one line, and the line on the owner's confirmation with its button."""
    st, rec = confirmed(d)
    sugg = "Level suggested" + (f" {eu_date(d['sugg_date'])}" if d["sugg_date"] else "") + (f" by {E(d['sugg_by'])}" if d["sugg_by"] else "")
    btn = (f'<span class="cform-f"><button type="button" class="inv-btn go" data-fconfirm data-token="{E(S().approve_token("finding:" + d["slug"] + ":confirm"))}">Confirm the level</button>'
           '<span class="form-msg muted small"></span></span>')
    if st == "yes":
        line = f'<span>Confirmed by the owner {E(eu_date(rec.get("date")))}.</span>'
    elif st == "changed":
        line = f'<span>{sugg}; <b>changed since the owner confirmed it</b> on {E(eu_date(rec.get("date")))}, so not confirmed now.</span>{btn}'
    else:
        line = f'<span>{sugg}, not yet confirmed by the owner.</span>{btn}'
    return (f'<div class="fd-level fd-b-{CLS.get(d["level"], "ten")}">{mark(d)}<span class="fd-why">{S().md_inline(d["f"].get("why") or "")}</span></div>'
            f'<p class="fd-set small" id="confirm">{line}</p>')


def objection_li(slug, o, X, asked):
    sv = S()
    by = f'<small>Raised by {E(o["by"])}</small>' if o.get("by") else ""
    if o["state"] == "answered":
        act = f'<span class="inv-act-st st-good">Answered</span> <span class="fd-ans">{sv.md_inline(o.get("answer") or "")}</span>'
        cls, ck = "done", "✓"
    elif o.get("experiment"):
        act = sv.inv_opt_state(o["experiment"], X, dict(revised=None), "")
        cls, ck = "todo", ""
    elif o["key"] in asked:
        r = asked[o["key"]]
        act = (f'<span class="inv-act-st st-asked">Asked on {E(eu_when(r.get("t")))}</span>'
               + (f' <a class="small" href="/open-items.md#{E(r["item"])}">the request</a>' if r.get("item") else ""))
        cls, ck = "todo", ""
    else:
        act = (f'<span class="cform-f"><button type="button" class="inv-btn" data-fplan="{E(o["key"])}" data-token="{E(sv.approve_token("fplan:" + slug + ":" + o["key"]))}">Have this test planned</button>'
               '<span class="form-msg muted small"></span></span>')
        cls, ck = "todo", ""
    word = "answered" if o["state"] == "answered" else "open"
    return (f'<li class="{cls}" id="obj-{E(o["key"])}"><span class="ck" aria-hidden="true">{ck}</span><span class="vh">{word}: </span>'
            f'<span class="ct">{sv.md_inline(o["text"])}{by}</span>'
            f'<div class="inv-acts"><div class="fd-act"><span class="fd-act-t">{"Answered objection" if o["state"] == "answered" else "Open objection"}</span><span class="fd-act-a">{act}</span></div></div></li>')


def rests_html(d, X):
    """Each experiment as a chip (its short name and day, linked to its page), with its line of what it showed."""
    rows = []
    for r in d["rests"]:
        t, day = exp_label(r["name"], X)
        e = X.get(r["name"])
        href = e["url"] if e else f"/experiments/{r['name']}/index.md"
        tip = (e or {}).get("title") or r["name"]
        chip = f'<a class="fd-xchip" href="{E(href)}" title="{E(tip)}">{E(t)}<small>{E(day)}</small></a>'
        rows.append(f'<li>{chip}<span>{S().md_inline(r["text"])}</span></li>')
    return f'<ul class="fd-rests">{"".join(rows)}</ul>' if rows else '<p class="muted">No experiment named yet.</p>'


def finding_page(slug):
    """The page of one finding, or None when there is no such finding page."""
    sv = S()
    d = read(slug)
    if not d:
        return None
    F, o, X = all_findings(), order(), sv.exp_index()
    by = backlinks(F)[slug]
    n = o["num"].get(slug)
    g = o["group"].get(slug) or ""
    rel = d["rel"]
    out = [path_line(slug, o, F), f'<article class="prose inv fd{" fd-gone" if d["gone"] else ""}" data-finding="{E(slug)}">']
    out.append(f'<p class="inv-kick"><span class="sq" aria-hidden="true"></span>{"Taken back" if d["gone"] else "Finding"} {n or ""}' + (f" · {E(g)}" if g and not d["gone"] else "") + "</p>")
    out.append(f'<h1 class="inv-q fd-q">{E(d["statement"])}</h1>')
    out.append('<div class="words-scope">')
    toc = []
    if d["gone"]:
        f = d["f"]
        out.append(f'<div class="fd-level fd-b-wd">{mark(d)}<span class="fd-why">{sv.md_inline(f.get("withdrawn by") or "")}</span></div>'
                   + (f'<p class="fd-set small">{E(GONE[d["status"]])} {E(eu_date(f.get("withdrawn")))}' + (f'; stated {E(sv.eu_text(f["stated"]))}' if f.get("stated") else "") + ".</p>"))
        for k, h in (("where it was stated", "Where it was stated"), ("why it was taken back", "Why it was taken back")):
            if d["sec"](k):
                out.append(f'<h2 class="inv-lbl" id="{obj_key(h)}">{h}</h2><div class="fd-blk">{md(d["sec"](k), rel)}</div>')
                toc.append((obj_key(h), h))
        if d["rests"]:
            out.append('<h2 class="inv-lbl" id="rests">What took it back</h2><div class="fd-blk">' + rests_html(d, X) + "</div>")
            toc.append(("rests", "What took it back"))
        if by["taken"]:
            out.append('<h2 class="inv-lbl" id="taken-by">Taken back by</h2><div class="fd-blk"><ul class="fd-refs">' + "".join(ref_li(s, F, o) for s in by["taken"]) + "</ul></div>")
            toc.append(("taken-by", "Taken back by"))
    else:
        out.append(level_html(d))
        out.append(f'<h2 class="inv-lbl" id="where">Where it holds</h2><div class="fd-blk">{md(d["sec"]("where it holds"), rel)}</div>')
        fig = figure_html(d["figure"]) if d["figure"] else ""
        out.append('<h2 class="inv-lbl" id="rests">What it rests on</h2><div class="fd-blk">' + rests_html(d, X) + (md(d["rests_prose"], rel) if d["rests_prose"] else "") + fig + "</div>")
        asked = sv.plan_load().get("finding:" + slug) or {}
        objs = "".join(objection_li(slug, x, X, asked) for x in d["objections"])
        out.append('<h2 class="inv-lbl" id="overturn">What could overturn it</h2><div class="fd-blk">' + (md(d["objections_prose"], rel) if d["objections_prose"] else "")
                   + (f'<ul class="inv-check fd-obj">{objs}</ul>' if objs else '<p class="muted">Nothing on record against it.</p>') + "</div>")
        toc += [("where", "Where it holds"), ("rests", "What it rests on"), ("overturn", "What could overturn it")]
        rel_blocks = []
        for k, title, items in (("on", "Builds on", d["f"]["builds on"]), ("by", "Built on by", by["built"]), ("lim", "Limits", d["f"]["limits"]),
                                ("limby", "Limited by", by["limited"]), ("tb", "Takes back", d["f"]["takes back"])):
            if items:
                rel_blocks.append(f'<div><h3 class="fd-sub">{title}</h3><ul class="fd-refs">{"".join(ref_li(s, F, o) for s in items)}</ul></div>')
        out.append('<h2 class="inv-lbl" id="links">Builds on and built on by</h2>'
                   + (f'<div class="fd-blk fd-two">{"".join(rel_blocks)}</div>' if rel_blocks else '<p class="muted fd-blk">Stands on its own: it builds on no other finding, and none builds on it yet.</p>'))
        toc.append(("links", "Builds on and built on by"))
        role = d["f"].get("paper", "").lower()
        rw = ROLES.get(role, ("", role or "No role written"))[1]
        cond = d["f"].get("condition")
        out.append(f'<h2 class="inv-lbl" id="paper">For the paper</h2><div class="fd-blk"><p><span class="fd-role fd-role-{E(role)}">{E(rw)}</span>'
                   + (f' <span class="fd-cond">only {E(cond[5:] if cond.lower().startswith("only ") else cond)}</span>' if cond else "")
                   + f' <span class="muted small">· Kind: {E(d["f"].get("kind") or "")}</span></p>{md(d["sec"]("for the paper"), rel)}</div>')
        toc.append(("paper", "For the paper"))
    words = page_words(d, d["text"])
    if words:
        out.append(sv.words_fold(words)[0])
    out.append(f'<p class="muted small fd-src">This page is written in <code>{E(sv.LABREL)}/pages/{E(rel)}</code>; its number comes from <a href="/{ORDER_REL}">the order of the findings</a>.</p>')
    out.append("</div></article>")
    title = (f"{n}. " if n else "") + (d["f"].get("short") or d["statement"])
    return sv.shell(title, f"/finding/{slug}", "".join(out), toc)


# ------------------------------------------------------------------ the list
def row_html(s, d, n):
    """One row of the list: number, statement, condition when there is one, level mark; the row links to the page."""
    cond = d["f"].get("condition")
    small = (f'<small>Only {E(cond[5:] if cond.lower().startswith("only ") else cond)}</small>' if cond and not d["gone"] else "")
    if d["gone"]:
        small = f'<small>{S().md_inline(d["f"].get("withdrawn by") or "")}</small>'
    st = f'<span class="{"fd-wdst" if d["gone"] else ""}">{E(d["statement"])}</span>'
    return f'<li><a class="fd-row" href="/finding/{E(s)}">{num(n, d["gone"])}<span class="fd-st">{st}{small}</span>{mark(d)}</a></li>'


def list_html(F, o):
    """The body of the list of findings: view "List A, the paper's outline" (provisional; the owner has not chosen the
    list yet, so this is the one function to swap). Claims, limits, background; the statements taken back folded."""
    live = [(s, F[s]) for s in o["seq"] if not F[s]["gone"]]
    gone = [(s, F[s]) for s in o["seq"] if F[s]["gone"]]
    out = []
    for role, (head, _) in ROLES.items():
        rows = [row_html(s, d, o["num"][s]) for s, d in live if (d["f"].get("paper") or "").lower() == role]
        if rows:
            out.append(f'<section class="fd-sec"><h2 class="inv-lbl" id="{role}">{head} <small>· {len(rows)}</small></h2><ol class="fd-rows">{"".join(rows)}</ol></section>')
    other = [row_html(s, d, o["num"][s]) for s, d in live if (d["f"].get("paper") or "").lower() not in ROLES]
    if other:
        out.append(f'<section class="fd-sec"><h2 class="inv-lbl">No role for the paper yet <small>· {len(other)}</small></h2><ol class="fd-rows">{"".join(other)}</ol></section>')
    if gone:
        out.append(f'<details class="fd-fold" id="taken-back"><summary>Taken back <small>· {len(gone)} statements we believed and took back</small></summary>'
                   f'<ol class="fd-rows">{"".join(row_html(s, d, o["num"][s]) for s, d in gone)}</ol></details>')
    return "".join(out)


def list_page():
    """The list of findings at /findings/index.md, or None when the project has no finding pages yet (the page is then
    shown as written). The former front page of the findings stays under the fold "Earlier belief pages"."""
    sv = S()
    F = all_findings()
    if not F:
        return None
    o = order()
    n_est = sum(1 for d in F.values() if not d["gone"] and d["level"] == "established")
    n_conf = sum(1 for d in F.values() if not d["gone"] and confirmed(d)[0] == "yes")
    live = sum(1 for d in F.values() if not d["gone"])
    out = ['<article class="prose inv fd fd-list">', '<p class="inv-kick"><span class="sq" aria-hidden="true"></span>Findings</p>',
           '<h1 class="inv-q">What we believe, and what the paper could say</h1>',
           f'<p class="fd-lead">{live} findings, grouped by their use in the paper; each row opens its page. Levels confirmed by the owner: {n_conf} of {live}'
           + (". An established level reads “suggested” until the owner confirms it." if n_est and n_conf < live else ".") + "</p>"
           + '<ul class="fd-legend">' + "".join(f'<li>{mark(dict(gone=False, level=k, slug="", statement="", status=""), cls="fd-key")}<span>{E(LEVEL_DEF[k])}</span></li>' for k in LEVELS)
           + f'<li>{mark(dict(gone=True, level="", slug="", statement="", status="withdrawn"), cls="fd-key")}<span>Taken back: kept, with what took it back.</span></li></ul>']
    out.append(list_html(F, o))
    old = sv.render_md(f"{DIR}/index.md")[0] if os.path.isfile(os.path.join(sv.PAGES, DIR, "index.md")) else ""
    old = re.sub(r"<h1[^>]*>.*?</h1>", "", old, count=1, flags=re.S)
    old = re.sub(r'href="(?![a-z]+:|/|#)([^"]+)"', lambda m: f'href="/{DIR}/{m.group(1)}"', old)
    out.append(f'<details class="fd-fold" id="earlier"><summary>Earlier belief pages <small>· the pages of beliefs written before the findings, kept as they were</small></summary><div class="fd-old">{old}</div></details>')
    out.append(f'<p class="muted small fd-src">The order and the groups come from <a href="/{ORDER_REL}">the order of the findings</a>; each finding is a file under <code>{E(sv.LABREL)}/pages/{DIR}/</code>. How they are written: <a href="/guide/findings.md">the guide</a>.</p>')
    out.append("</article>")
    toc = [(r, h) for r, (h, _) in ROLES.items()] + ([("taken-back", "Taken back")] if any(d["gone"] for d in F.values()) else []) + [("earlier", "Earlier belief pages")]
    return sv.shell("Findings", "/findings/index.md", "".join(out), toc)


def nav_rows(cur):
    """The rows of the Findings tab of the left panel: the list, each finding by number and short name, and the earlier pages."""
    F = all_findings()
    if not F:
        return None
    o = order()
    sv = S()
    rows = [f'<a class="r fdr{" on" if cur == "/findings/index.md" else ""}" href="/findings/index.md" title="All findings, by their use in the paper" data-t="all findings list">{sv.mark("belief")}<span class="t">All findings</span><span class="x"></span></a>']
    for s in o["seq"]:
        d = F[s]
        if d["gone"]:
            continue
        t = f'{o["num"][s]}. {d["f"].get("short") or s}'
        rows.append(f'<a class="r fdr{" on" if cur == "/finding/" + s else ""}" href="/finding/{E(s)}" title="{E(d["statement"])} ({E(level_word(d))})" data-t="{E(t.lower())}">'
                    f'{mark(d, word=False, cls="fd-navm")}<span class="t">{E(t)}</span><span class="x"></span></a>')
    return rows


# ------------------------------------------------------------------ the page check
def words(text):
    return S().inv_words(text)


def warnings(slug, F=None, X=None):
    """What a finding page lacks of its fixed form, as sentences; noticed by the page check, never counted."""
    d = read(slug)
    if not d:
        return []
    sv = S()
    F = F if F is not None else all_findings()
    X = X if X is not None else sv.exp_index()
    out = list(d["problems"])
    f = d["f"]
    if not d["statement"]:
        out.append("no statement: the page has no title line “# …”")
    for k in (REQUIRED_GONE if d["gone"] else REQUIRED):
        if not f.get(k):
            out.append(f"the finding block has no “{k}:”")
    if d["gone"]:
        if f.get("status") and f["status"].lower() not in GONE:
            out.append(f"status “{f['status']}” is not one of {', '.join(GONE)}")
        if f.get("withdrawn") and not re.fullmatch(r"\d{4}-\d\d-\d\d", f["withdrawn"]):
            out.append("“withdrawn:” is not a date written 2026-12-01")
        for k in SECTIONS_GONE:
            if k not in d["secs"]:
                out.append(f"no section “{k[0].upper() + k[1:]}”")
    else:
        if f.get("status"):
            out.append(f"status “{f['status']}” is not one of {', '.join(GONE)}")
        if d["level"] and d["level"] not in LEVELS:
            out.append(f"level “{d['level']}” is not one of {', '.join(LEVELS)}")
        if f.get("kind") and f["kind"].split()[0].lower().strip(",") not in KINDS:
            out.append(f"kind “{f['kind']}” does not start with positive or negative")
        if f.get("paper") and f["paper"].lower() not in ROLES:
            out.append(f"paper “{f['paper']}” is not one of {', '.join(ROLES)}")
        if f.get("suggested") and not d["sugg_date"]:
            out.append("“suggested:” does not start with a date written 2026-12-01")
        for k in SECTIONS:
            if k not in d["secs"]:
                out.append(f"no section “{k[0].upper() + k[1:]}”")
        if not d["rests"]:
            out.append("rests on no experiment: “What it rests on” has no fenced block marked rests with a folder")
        if d["figure"]:
            try:
                ok = os.path.isfile(sv.in_pages(d["figure"][0]))
            except ValueError:
                ok = False
            if not ok:
                out.append(f"the figure {d['figure'][0]} is no file under the pages")
        w = words(d["statement"])
        if w > STATEMENT_MAX:
            out.append(f"the statement has {w} words, more than {STATEMENT_MAX}")
    for r in d["rests"]:
        if r["name"] not in X:
            out.append(f"rests on {r['name']}, which is no experiment folder")
    for x in d["objections"]:
        if x.get("experiment") and x["experiment"] not in X:
            out.append(f"an objection names {x['experiment']}, which is no experiment folder")
    for k in LISTS:
        for t in f[k]:
            if t not in F:
                out.append(f"“{k}:” names {t}, which is no finding page")
            elif t == slug:
                out.append(f"“{k}:” names this finding itself")
    prose = re.sub(r"^```.*?^```[ \t]*$", " ", d["text"], flags=re.M | re.S)
    total = words(prose) + words(f.get("why") or "") + sum(words(r["text"]) for r in d["rests"]) + sum(words(x["text"]) for x in d["objections"])
    if total > PAGE_MAX:
        out.append(f"{total} words of text on the page, more than about {PAGE_MAX}")
    if slug not in order()["seq"] or slug in order()["loose"]:
        out.append(f"the finding is not named in {ORDER_REL}, so it has no place in the order")
    return out


def check_lines():
    """(warnings as lines for the page check, problems): every finding page, and the order file."""
    F = all_findings()
    if not F:
        return [], []
    X = S().exp_index()
    out = [f"WARN {ORDER_REL}: {p}" for p in order()["problems"]]
    for s in sorted(F):
        out += [f"WARN {rel_of(s)}: {w}" for w in warnings(s, F, X)]
    for s in sorted(F):
        finding_page(s)   # must render
    list_page()
    return out, []


def exp_line(name):
    """For the header of an experiment page: the findings that rest on it, as one line of links; "" when none."""
    try:
        got = resting_on(name)
    except Exception:  # noqa: BLE001
        return ""
    if not got:
        return ""
    items = "".join(f'<li><a href="/finding/{E(s)}">{num(n)}{mark(d, word=False)}<span>{E(d["f"].get("short") or d["statement"])}</span></a></li>' for n, s, d in got)
    return f'<div class="fd-on-exp"><span class="fd-on-exp-h">Findings that rest on this</span><ul>{items}</ul></div>'
