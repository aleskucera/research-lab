"""The pages of the notation change sets in the Lab: the diff page of one change set (/notation/change/<id>), the log
(/notation/log), the card in the Arithmancer's chat, the banner on the notation page, the item under "needs you",
and the owner's buttons Agree, Decline, Undo and "write back to her".

The change sets themselves (reading a notation page, comparing two versions, the replacements in other pages, the
store, applying and undoing) are tools/notation.py; this file only shows them and takes the owner's clicks. The
functions of the server (the frame of a page, the owner's check, the advisor's threads) are reached through the module
`server`, which imports this one.
"""
import difflib
import html
import re
import time

import notation as N
from dates import eu_date, eu_when

E = html.escape
ARITH = "proof"   # the Arithmancer's id in cast.json
STATE_PILL = {"waiting": ("warn", "waits for you"), "agreed": ("good", "agreed and applied"), "declined": ("bad", "declined"), "withdrawn": ("mid", "withdrawn"),
              "outdated": ("bad", "out of date")}
LINK = re.compile(r"/notation/change/([a-z0-9-]{6,40})")


def S():
    import server
    return server


def when(t):
    return eu_when(t) if t else ""


def who_name(who):
    reg = S().castlib.registry()
    return reg[who]["name"] if who in reg else {"terminal": "someone at a terminal"}.get(who, str(who))


def face(who, px=28):
    reg = S().castlib.registry()
    return S().pic(reg[who]["portrait"], px, 'alt="" class="round"') if who in reg and reg[who].get("portrait") else ""


def pill(rec):
    cls, word = STATE_PILL.get(rec.get("state"), ("mid", rec.get("state") or ""))
    if rec.get("state") == "agreed" and rec.get("undone"):
        cls, word = "mid", "applied, then undone"
    return f'<span class="pill {cls}">{E(word)}</span>'


# ------------------------------------------------------------------ text with formulas, and the difference of two texts
TOKEN = re.compile(r"\\\(.+?\\\)|\\\[.+?\\\]|\s+|[^\s]+", re.S)


def inline(text, hit=None):
    """A cell or a line as HTML: the formulas kept whole for the browser to render, **bold** and `code` shown.
    hit: a latex whose formulas (and words) are marked, for the places listed and not changed."""
    out = []
    for tok in TOKEN.findall(text or ""):
        s = E(tok, quote=False) if tok.startswith(("\\(", "\\[")) else E(tok)
        out.append(f'<mark class="nc-hit">{s}</mark>' if hit and hit in tok else s)
    s = "".join(out)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", s)


def word_diff(a, b):
    """(old as HTML, new as HTML) with the words that differ marked: <del> in the old, <ins> in the new. A formula is one word."""
    ta, tb = TOKEN.findall(a or ""), TOKEN.findall(b or "")
    sm = difflib.SequenceMatcher(None, ta, tb, autojunk=False)
    old, new = [], []
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        x, y = inline("".join(ta[i1:i2])), inline("".join(tb[j1:j2]))
        if op == "equal":
            old.append(x); new.append(y)
        else:
            if i2 > i1:
                old.append(f"<del>{x}</del>")
            if j2 > j1:
                new.append(f"<ins>{y}</ins>")
    return "".join(old), "".join(new)


def excerpt_diff(a, b, ctx=28):
    """Like word_diff, for two long lines that differ in a few places: only the words around the differences, with …
    where words were left out."""
    ta, tb = TOKEN.findall(a or ""), TOKEN.findall(b or "")
    ops = difflib.SequenceMatcher(None, ta, tb, autojunk=False).get_opcodes()
    old, new = [], []
    for n, (op, i1, i2, j1, j2) in enumerate(ops):
        if op == "equal":
            seg = ta[i1:i2]
            first, last = n == 0, n == len(ops) - 1
            if len(seg) > 2 * ctx + 4 or (first and len(seg) > ctx + 2) or (last and len(seg) > ctx + 2):
                head = [] if first else seg[:ctx]
                tail = [] if last else seg[-ctx:]
                s = inline("".join(head)) + ' <span class="nc-cut">…</span> ' + inline("".join(tail))
            else:
                s = inline("".join(seg))
            old.append(s); new.append(s)
        else:
            if i2 > i1:
                old.append(f"<del>{inline(''.join(ta[i1:i2]))}</del>")
            if j2 > j1:
                new.append(f"<ins>{inline(''.join(tb[j1:j2]))}</ins>")
    return "".join(old), "".join(new)


# ------------------------------------------------------------------ the diff page
KIND_WORD = {"same": "", "added": "added", "removed": "removed", "changed": "changed", "renamed": "renamed"}


def row_html(e):
    k, o, n = e["kind"], e.get("old"), e.get("new")
    tag = KIND_WORD[k] + (" · moved" if e.get("moved") else "")
    tag_html = f'<span class="nc-tag">{E(tag)}</span>' if tag else ""
    if k in ("same", "added", "removed"):
        r = n or o
        meaning = inline(r["meaning"])
        return (f'<div class="nc-row k-{k}{" moved" if e.get("moved") else ""}"><div class="nc-c nc-sym">{inline(r["symbol"])}</div>'
                f'<div class="nc-c nc-mean">{meaning}</div><div class="nc-c nc-tex"><code>{E(r["latex"])}</code></div><div class="nc-c nc-note">{inline(r["note"])}{tag_html}</div></div>')
    # changed or renamed: what differs is shown old above new
    if o["symbol"] != n["symbol"]:
        sym = f'<span class="nc-was">{inline(o["symbol"])}</span><span class="nc-arrow" aria-label="becomes">→</span><span class="nc-is">{inline(n["symbol"])}</span>'
    else:
        sym = inline(n["symbol"])
    tex = (f'<code class="nc-was">{E(o["latex"])}</code><span class="nc-arrow">→</span><code class="nc-is">{E(n["latex"])}</code>' if o["latex"] != n["latex"] else f'<code>{E(n["latex"])}</code>')

    def two(a, b):
        if a == b:
            return inline(b)
        x, y = word_diff(a, b)
        return f'<div class="nc-old"><span class="nc-ol">was</span>{x}</div><div class="nc-new"><span class="nc-ol">now</span>{y}</div>'
    return (f'<div class="nc-row k-{k}{" moved" if e.get("moved") else ""}"><div class="nc-c nc-sym">{sym}</div><div class="nc-c nc-mean">{two(o["meaning"], n["meaning"])}</div>'
            f'<div class="nc-c nc-tex">{tex}</div><div class="nc-c nc-note">{two(o["note"], n["note"])}{tag_html}</div></div>')


def chips(c, rec=None):
    out = []
    for k, word, cls in (("added", "added", "add"), ("changed", "changed", "chg"), ("renamed", "renamed", "ren"), ("removed", "removed", "rem"), ("moved", "moved", "mov")):
        if c.get(k):
            out.append(f'<span class="nc-chip {cls}"><b>{c[k]}</b> {word}</span>')
    if c.get("reps"):
        out.append(f'<span class="nc-chip pg"><b>{c["reps"]}</b> replacement{"s" if c["reps"] != 1 else ""} in {c["rep_pages"]} page{"s" if c["rep_pages"] != 1 else ""}</span>')
    if c.get("listed"):
        out.append(f'<span class="nc-chip lst"><b>{c["listed"]}</b> listed, not changed</span>')
    if c.get("text"):
        out.append(f'<span class="nc-chip txt"><b>{c["text"]}</b> line{"s" if c["text"] != 1 else ""} of text</span>')
    return '<div class="nc-chips">' + "".join(out) + "</div>"


def raw_diff(rec):
    lines = list(difflib.unified_diff((rec.get("base_text") or "").split("\n"), (rec.get("proposed_text") or "").split("\n"), f"a/pages/{N.REL}", f"b/pages/{N.REL}", lineterm="", n=2))
    for pg in rec.get("pages") or []:
        lines += [f"--- a/pages/{pg['rel']}", f"+++ b/pages/{pg['rel']}"]
        for r in pg["reps"]:
            lines += [f"@@ line {r['line']} @@", "-" + r["before"], "+" + r["after"]]
    cls = lambda ln: "h" if ln.startswith(("---", "+++", "@@")) else "a" if ln.startswith("+") else "d" if ln.startswith("-") else ""  # noqa: E731
    return "".join(f'<span class="{cls(ln)}">{E(ln)}</span>\n' for ln in lines)


def pages_html(rec):
    pages = rec.get("pages") or []
    if not pages:
        return ""
    o = [f'<section class="nc-sec"><h2 id="pages">Pages that use the changed symbols</h2><p class="muted small">Applied together with the table, on Agree. Each line is shown before and after.</p>']
    for k, pg in enumerate(pages):
        reps = "".join(f'<div class="nc-rep"><span class="nc-ln">line {r["line"]}</span><div class="nc-bef">{excerpt_diff(r["before"], r["after"])[0]}</div><div class="nc-aft">{excerpt_diff(r["before"], r["after"])[1]}</div>'
                       f'<div class="nc-what"><code>{E(r["old"])}</code> → <code>{E(r["new"])}</code>{" ×" + str(r["n"]) if r["n"] > 1 else ""}</div></div>' for r in pg["reps"])
        o.append(f'<details class="nc-pg"{" open" if k == 0 else ""}><summary><span class="nc-pgn">{pg["n"]}</span><a href="/{E(pg["rel"])}">{E(pg["rel"])}</a>'
                 f'<span class="muted small">{pg["n"]} replacement{"s" if pg["n"] != 1 else ""} on {len(pg["reps"])} line{"s" if len(pg["reps"]) != 1 else ""}</span></summary>{reps}</details>')
    return "".join(o) + "</section>"


def listed_html(rec):
    L = rec.get("listed") or []
    if not L:
        return ""
    rows = "".join(f'<tr><td class="nc-where">' + (f'<a href="/{E(x["rel"])}">{E(x["rel"])}</a>' if x.get("rel") else f'<code>{E(x["where"])}</code>') + f'<span class="muted small"> line {x["line"]}</span></td>'
                   f'<td>{inline(x["text"], x.get("old"))}</td><td class="small">{E(x["why"])}</td></tr>' for x in L)
    return (f'<section class="nc-sec"><h2 id="listed">Listed, not changed</h2><p class="muted small">Places that use a changed or removed symbol and that this change does not touch. '
            f'They need changing by hand, or by a later change.</p><div class="nc-tw"><table class="nc-lst"><tr><th>Where</th><th>The line</th><th>Why it is not changed</th></tr>{rows}</table></div></section>')


def decide_html(rec, live_hash):
    st, cid = rec.get("state"), rec["id"]
    tok = S().approve_token("notation:" + cid)
    box = (f'<label class="nc-wl" for="nc-text">Write back to the Arithmancer</label><textarea id="nc-text" rows="3" placeholder="A question or a correction. Sending it leaves the change waiting; with Decline it is sent as the reason."></textarea>')
    if st == "waiting":
        warn = ('<p class="nc-warn">The notation page changed after this change set was made. Agree will not apply it: it will be marked out of date, '
                'and you can ask her to make it again on the page as it is now.</p>') if live_hash != rec.get("base_hash") else ""
        return (f'<section class="nc-decide" id="decide" data-id="{E(cid)}" data-token="{E(tok)}"><h2>Your decision</h2>{warn}'
                '<p class="small muted">Agree writes the new notation page' + (' and the replacements in the pages above, all of it or nothing,' if rec.get("pages") else '') + ' and keeps a copy of every file it changes, so that it can be undone.</p>'
                f'<div class="nc-btns"><button type="button" class="nc-agree" data-act="agree">Agree and apply</button><button type="button" class="nc-decline" data-act="decline">Decline</button></div>{box}'
                '<div class="nc-btns"><button type="button" data-act="write">Send to her; keep it waiting</button><span class="form-msg small"></span></div></section>')
    if st == "agreed":
        a = rec.get("applied") or {}
        if rec.get("undone"):
            body = f'<p>Applied {E(when(a.get("t")))}; undone {E(when(rec["undone"]["t"]))}. The files are as they were before.</p>'
        else:
            why = N.undo_refusal(rec)
            body = (f'<p class="nc-done">Applied {E(when(a.get("t")))}.</p>'
                    + (f'<div class="nc-btns"><button type="button" data-act="undo">Undo</button><span class="form-msg small"></span></div>'
                       '<p class="small muted">Undo puts back the copies of the files as they were before Agree.</p>' if not why else f'<p class="small muted">Undo is not offered: {E(why)}.</p>'))
        return f'<section class="nc-decide done" id="decide" data-id="{E(cid)}" data-token="{E(tok)}"><h2>Decision</h2>{body}</section>'
    d = rec.get("decided") or {}
    if st == "outdated":
        return (f'<section class="nc-decide out" id="decide" data-id="{E(cid)}" data-token="{E(tok)}"><h2>Out of date</h2><p>Nothing was applied ({E(when(d.get("t")))}): {E(d.get("why") or "")}.</p>'
                '<div class="nc-btns"><button type="button" data-act="redo">Ask her to redo it on the current page</button><span class="form-msg small"></span></div></section>')
    words = {"declined": "Declined", "withdrawn": "Withdrawn"}.get(st, st)
    return (f'<section class="nc-decide out" id="decide"><h2>{E(words)}</h2><p>{E(words)} {E(when(d.get("t")))}' + (f': {E(d["why"])}' if d.get("why") else "") + ".</p>"
            + (f'<p class="small">Replaced by <a href="/notation/change/{E(d["why"].split()[-1])}">the later change set</a>.</p>' if st == "withdrawn" and "replaced by" in (d.get("why") or "") else "") + "</section>")


def change_page(cid, view=None):
    rec = N.load(cid)
    if not rec:
        return None
    live = N.read(N.NOTATION)
    cmp_ = N.compare(rec.get("base_text") or "", rec.get("proposed_text") or "", [(a, b) for a, b, *_ in rec.get("renames") or []], auto=False)
    c = dict(rec.get("counts") or {})
    entries = cmp_["entries"]
    nsame = sum(1 for e in entries if e["kind"] == "same")
    only = view == "changes" or (view is None and nsame > 6)
    head = (f'<header class="nc-head"><div class="nc-kick"><span class="nc-k">Notation change</span>{face(rec.get("who"))}<span>{E(who_name(rec.get("who")))}</span>'
            f'<span class="muted">· {E(when(rec.get("t")))}</span>{pill(rec)}</div><h1>{E(rec.get("title") or "")}</h1>'
            f'<p class="nc-why">{inline(rec.get("why") or "")}</p></header>')
    st, d, a = rec.get("state"), rec.get("decided") or {}, rec.get("applied") or {}
    status = ('<a class="nc-jump" href="#decide">Agree or decline at the end of the page ↓</a>' if st == "waiting" else
              f'<p class="nc-status ok">Applied {E(when(a.get("t")))}' + (f', undone {E(when(rec["undone"]["t"]))}' if rec.get("undone") else ' · <a href="#decide">Undo</a>') + ".</p>" if st == "agreed" else
              f'<p class="nc-status no">{E(STATE_PILL.get(st, ("", st))[1].capitalize())} {E(when(d.get("t")))}' + (f': {E(d["why"])}' if d.get("why") else "") + ".</p>")
    summ = f'<div class="nc-sum"><p class="nc-line">{E(N.summary(rec))}.</p>{chips(c)}{status}</div>'
    if rec.get("replaced"):
        summ += f'<p class="small muted">It replaces <a href="/notation/change/{E(rec["replaced"])}">an earlier change set</a> of hers, now withdrawn.</p>'
    if not rec.get("with_pages", True):
        summ += '<p class="small muted">Made with --no-pages: only the notation page changes; other pages were not looked at.</p>'
    legend = ('<div class="nc-legend"><span class="lg add">added</span><span class="lg chg">changed</span><span class="lg ren">renamed</span><span class="lg rem">removed</span>'
              '<span class="lg same">unchanged</span><span class="lg-w"><del>words taken out</del> <ins>words put in</ins></span></div>')
    toggle = (f'<div class="nc-view" role="group" aria-label="What the table shows"><button type="button" data-ncview="changes" aria-pressed="{"true" if only else "false"}">Only changes</button>'
              f'<button type="button" data-ncview="all" aria-pressed="{"false" if only else "true"}">Whole table ({len([e for e in entries if e["kind"] != "section"])} lines)</button></div>')
    rows, hidden_run = [], 0
    for e in entries:
        if e["kind"] == "section":
            rows.append(f'<div class="nc-secrow">{E(e["title"])}</div>')
        else:
            rows.append(row_html(e))
    table = (f'<div class="nc-table{" only" if only else ""}" id="nc-table"><div class="nc-row nc-hd"><div class="nc-c">Symbol</div><div class="nc-c">Meaning</div><div class="nc-c">How it is written</div>'
             f'<div class="nc-c">Where it was settled</div></div>{"".join(rows)}<p class="nc-hid muted small">{nsame} unchanged line{"s" if nsame != 1 else ""} hidden.</p></div>')
    text_part = ""
    if cmp_["text_diff"] and c.get("text"):
        tl = "".join(f'<span class="{"a" if ln.startswith("+") else "d" if ln.startswith("-") else "h" if ln.startswith("@@") else ""}">{inline(ln)}</span>\n' for ln in cmp_["text_diff"])
        text_part = f'<section class="nc-sec"><h2 id="text">Text around the tables</h2><pre class="nc-raw">{tl}</pre></section>'
    warn = "".join(f"<li>{E(w)}</li>" for w in rec.get("warnings") or [])
    warn = f'<p class="small muted">Notes from the check of the draft:</p><ul class="small muted">{warn}</ul>' if warn else ""
    raw = f'<details class="nc-rawd"><summary>The raw difference, as text</summary><pre class="nc-raw">{raw_diff(rec)}</pre></details>'
    notes = "".join(f'<li><span class="muted small">{E(when(n.get("t")))}</span> {E(n.get("text") or "")}' + ("" if n.get("sent") else ' <span class="pill bad">not delivered</span>') + "</li>"
                    for n in rec.get("notes") or [])
    notes = f'<section class="nc-sec"><h2 id="notes">Written to her</h2><ul class="nc-notes">{notes}</ul></section>' if notes else ""
    body = (f'<div class="nc-page">{head}{summ}<section class="nc-sec"><div class="nc-bar"><h2 id="table">The notation table</h2>{toggle}</div>{legend}{table}</section>'
            f'{text_part}{pages_html(rec)}{listed_html(rec)}{warn}{raw}{notes}{decide_html(rec, N.sha(live))}'
            f'<p class="small muted nc-foot">Change set <code>{E(rec["id"])}</code>, kept in <code>{E(S().LABREL)}/state/notation/</code>. <a href="/notation/log">All changes to the notation page</a> · <a href="/{N.REL}">the notation page</a></p></div>')
    return S().shell("Notation change: " + (rec.get("title") or ""), "/" + N.REL, body)


# ------------------------------------------------------------------ the log
def log_page():
    sets = N.all_sets()
    rows = []
    for r in sets:
        d = r.get("decided") or {}
        dec = {"agreed": "Agreed", "declined": "Declined", "withdrawn": "Withdrawn", "outdated": "Out of date"}.get(d.get("how"), "")
        dec_html = (f'{E(dec)} {E(when(d.get("t")))}' + (f'; undone {E(when(r["undone"]["t"]))}' if r.get("undone") else "")) if dec else "waits for you"
        why = " ".join((r.get("why") or "").split())
        rows.append(f'<li class="nc-li s-{E(r.get("state") or "")}{" undone" if r.get("undone") else ""}"><div class="nc-li-h"><span class="muted small">{E(eu_date(r.get("t")))}</span>'
                    f'<a href="/notation/change/{E(r["id"])}"><b>{E(r.get("title") or r["id"])}</b></a>{pill(r)}' + ('<span class="pill mid">one line, Adopt</span>' if r.get("kind") == "adopt" else "")
                    + f'</div><p class="nc-li-why">{inline(why[:220] + ("…" if len(why) > 220 else ""))}</p><div class="nc-li-f">{chips(r.get("counts") or {})}<span class="small muted">{face(r.get("who"), 20)} {E(who_name(r.get("who")))} · {dec_html}</span></div></li>')
    waiting = sum(1 for r in sets if r.get("state") == "waiting")
    body = ('<div class="nc-page"><h1>Changes to the notation page</h1><p class="lead muted">Every change set the Arithmancer prepared, and every line adopted from her chat, newest first, '
            'with what you decided. Each keeps its page, with the difference, for good.</p>'
            + (f'<p><span class="pill warn">{waiting} wait{"s" if waiting == 1 else ""} for you</span></p>' if waiting else "")
            + (f'<ul class="nc-log">{"".join(rows)}</ul>' if rows else '<p class="muted">No change yet.</p>')
            + f'<p class="small muted"><a href="/{N.REL}">The notation page</a> · kept in <code>{E(S().LABREL)}/state/notation/</code></p></div>')
    return S().shell("Notation: the log of changes", "/" + N.REL, body)


# ------------------------------------------------------------------ what the rest of the Lab shows
def waiting():
    return [r for r in N.all_sets() if r.get("state") == "waiting"]


def needs():
    """Items for the list "needs you" (and the mark over the Arithmancer in the bar): each waiting change set."""
    return [dict(key="nc|" + r["id"], who=r.get("who") if r.get("who") in S().castlib.registry() else ARITH, title="Notation change: " + (r.get("title") or ""),
                 what="waits for you: see the diff", t=r.get("t"), link="/notation/change/" + r["id"], level="warn", open="page:/notation/change/" + r["id"]) for r in waiting()]


def chat_cards(text):
    """A card for each change set that a reply of the Arithmancer links to."""
    out, seen = [], set()
    for cid in LINK.findall(text or ""):
        if cid in seen:
            continue
        seen.add(cid)
        r = N.load(cid)
        if not r:
            continue
        out.append(f'<a class="nc-card" href="/notation/change/{E(cid)}"><span class="nc-k">Notation change</span><b>{E(r.get("title") or "")}</b>'
                   f'<span class="small">{E(N.summary(r))}</span><span class="nc-card-f">{pill(r)}<span class="nc-go">see the diff →</span></span></a>')
    return "".join(out)


def page_extras(rel, body):
    """On the notation page: a banner for each waiting change set, a link to the log, and in each line's last cell a
    link to the change that last touched it."""
    if rel.replace("\\", "/") != N.REL:
        return body
    ban = "".join(f'<a class="nc-banner" href="/notation/change/{E(r["id"])}">{face(r.get("who"), 34)}<span><b>A change by {E(re.sub(r"^The ", "the ", who_name(r.get("who"))))} waits for you:</b> {E(r.get("title") or "")}'
                  f'<span class="small muted"> {E(N.summary(r))}</span></span><span class="nc-go">see the diff →</span></a>' for r in waiting())
    ban += '<p class="nc-loglink small"><a href="/notation/log">The log of changes to this page</a></p>'
    body = re.sub(r"(</h1>)", lambda m: m.group(1) + ban, body, count=1) if "</h1>" in body else ban + body
    touch = N.last_touch()

    def cell(m):
        latex = html.unescape(m.group(2))
        got = touch.get(" ".join(latex.split()))
        if not got:
            return m.group(0)
        r, kind = got
        return m.group(1) + m.group(3) + f' <a class="nc-src" href="/notation/change/{E(r["id"])}" title="{E(r.get("title") or "")}">{E(kind)} {E(eu_date(r.get("t"), year="auto"))}</a>' + m.group(4)
    return re.sub(r"(<td><code>(.*?)</code></td>\s*<td>)(.*?)(</td>\s*</tr>)", cell, body, flags=re.S)


def after_adopt(before, after, latex, thread):
    """The single-line Adopt of the chat wrote the page: log it as a change set of one line, agreed at once."""
    try:
        N.log_adopt(before, after, latex, thread.get("title") or "", dict(cid=ARITH, tid=thread.get("id")))
    except Exception as e:  # noqa: BLE001  the adopted line stays; only its entry in the log is missing
        print(f"notation log: {e!r}", flush=True)


# ------------------------------------------------------------------ the owner's buttons
def tell(rec, text, new_thread=False):
    """Put a message from the owner into the thread the change set came from (her run answers it). Returns None or the
    reason it was not sent. new_thread: when there is no such thread, open one."""
    srv = S()
    th = rec.get("thread") or {}
    cid, tid = th.get("cid") or ARITH, th.get("tid")
    t = srv.adv_thread(srv.adv_state(cid), tid) if tid else None
    if t is None or t.get("kind") == "consult":
        if not new_thread:
            return "the change set did not come from a chat thread"
        t = srv.adv_new(cid, "Notation change: " + (rec.get("title") or ""), preface=f"The change set “{rec.get('title')}”: /notation/change/{rec['id']}")
        N.change(rec["id"], lambda r: r.update(thread=dict(cid=cid, tid=t["id"])))
    return srv.adv_start(cid, t["id"], text[:20000])


def note(cid, text, err):
    N.change(cid, lambda r: r.setdefault("notes", []).append(dict(t=time.time(), text=text, sent=not err, why=err)))


def post(handler, cid, act, q):
    """The owner's buttons on the page of a change set. Each returns a dict; {"error": ...} when refused. The token of
    the page is used up by a click; a click that did nothing gets a new one, so that the page can be used again."""
    r = act_on(handler, cid, act, q)
    if r.get("error") and r.get("token_ok"):
        import secrets
        tok = secrets.token_urlsafe(18)
        S().APPROVE_TOKENS[tok] = ("notation:" + cid, time.time())
        r["token"] = tok
    r.pop("token_ok", None)
    return r


def act_on(handler, cid, act, q):
    srv = S()
    err = srv.owner_refusal(handler)
    if err:
        return dict(error=err)
    got = srv.APPROVE_TOKENS.pop(q.get("token"), None) if isinstance(q.get("token"), str) and q.get("token") else None
    if not got or got[0] != "notation:" + cid or time.time() - got[1] > 86400:
        return dict(error="Refused: the request does not carry the token of the page as it was shown in a browser. Load the page again and press the button.")
    rec = N.load(cid)
    if not rec:
        return dict(token_ok=True, error="There is no such change set.")
    text = " ".join(str(q.get("text") or "").split())[:4000]
    link = f"/notation/change/{cid}"
    if act == "agree":
        r = N.apply(cid, seen=srv.watch_seen)
        if r.get("ok"):
            tell(rec, f"(From the Lab: I pressed Agree.) Agreed and applied: your notation change “{rec.get('title')}” ({link}) is on the notation page now"
                 + (f", with {rec['counts'].get('reps')} replacements in other pages" if (rec.get("counts") or {}).get("reps") else "") + ". No answer is needed.")
        elif r.get("outdated"):
            r["reload"] = True
        return dict(r, token_ok=True)
    if act == "decline":
        if rec.get("state") != "waiting":
            return dict(token_ok=True, error="Only a waiting change set can be declined.")
        N.change(cid, lambda x: x.update(state="declined", decided=dict(t=time.time(), how="declined", why=text or None)))
        e = tell(rec, f"(From the Lab: I pressed Decline.) I declined your notation change “{rec.get('title')}” ({link}); nothing was changed." + (f" My reason: {text}" if text else ""))
        if text:
            note(cid, "Declined: " + text, e)
        return dict(ok=True)
    if act == "undo":
        r = N.undo(cid, seen=srv.watch_seen)
        if r.get("ok"):
            tell(rec, f"(From the Lab: I pressed Undo.) Your notation change “{rec.get('title')}” ({link}) was undone: the files are as they were before it was applied.")
        return dict(r, token_ok=True)
    if act in ("write", "redo"):
        if act == "redo":
            text = (f"Your notation change “{rec.get('title')}” ({link}) is out of date: the notation page changed after you made it, so nothing was applied. "
                    "Please make it again on the page as it is now (notation.py draft, then propose).")
        elif not text:
            return dict(token_ok=True, error="The message is empty.")
        else:
            text = f"About your notation change “{rec.get('title')}” ({link}), which still waits: {text}"
        e = tell(rec, text, new_thread=True)
        note(cid, text, e)
        return dict(token_ok=True, error="Not sent: " + e) if e else dict(ok=True)
    return dict(token_ok=True, error="No such action.")


def get(path, qs):
    """(body, code) for a page of the change sets, or None when the path is not one of them."""
    p = path.rstrip("/")
    if p in ("/notation", "/notation/log"):
        return log_page(), 200
    m = re.fullmatch(r"/notation/change/([a-z0-9-]{6,40})", p)
    if m:
        view = (qs.get("view") or [None])[0]
        page = change_page(m.group(1), view if view in ("changes", "all") else None)
        if page:
            return page, 200
        return S().shell("Not found", "/notation/log", '<h1>Not found</h1><p>No such change set. <a href="/notation/log">All changes to the notation page</a>.</p>'), 404
    return None
