// Bar status (machine dots, background work), the side drawer, the chats, search key. Runs on every page.
const $ = id => document.getElementById(id), esc = s => String(s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
const ago = t => { const s = Math.max(0, Date.now() / 1000 - t); return s < 90 ? Math.round(s) + " s ago" : s < 5400 ? Math.round(s / 60) + " min ago" : Math.round(s / 3600) + " h ago"; };
const bar = (f, cls) => `<span class="meter"><i class="${cls || ""}" style="width:${Math.min(100, Math.max(0, f * 100)).toFixed(0)}%"></i></span>`;
const WORDS = {free: "free", mine: "my work", other: "others", down: "not reachable", unknown: "not checked yet"};
let S = null, OPEN = null;
// The project: its name, its machines (from lab.json) and the sizes each portrait exists in. Put into the page by the server.
const LAB = window.NB_LAB || {machines: [], portraits: {}};
const machines = () => (S && S.machines) || LAB.machines || [];
const mKey = n => "m:" + n, mOf = key => machines().find(m => mKey(m.name) === key);
const slurms = () => machines().filter(m => m.kind === "slurm" && S.hosts[m.name] && S.hosts[m.name].ok);
// One portrait as an <img>: the smallest file that is large enough for px, and the next one for a dense screen.
function pic(name, px, attrs) {
  const stem = String(name).replace(/\.[a-z]+$/, ""), z = (LAB.portraits || {})[stem], rest = ` width="${px}" height="${px}" ${attrs || 'alt=""'}>`;
  if (!z || !z.length) return `<img src="/assets/cast/${esc(name)}"` + rest;
  const pick = w => z.find(v => v >= w) || z[z.length - 1], a = pick(px), b = pick(2 * px), url = v => `/assets/cast/${esc(stem)}-${v}.webp`;
  return `<img src="${url(a)}"${b !== a ? ` srcset="${url(a)} 1x, ${url(b)} 2x"` : ""}` + rest;
}

// Keys: "/" the search of the bar, "f" the filter of the left panel, Alt+W the size of the drawer (narrow, half, full),
// Escape: from full back to the size before, else the drawer closes.
addEventListener("keydown", e => {
  const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName) || document.activeElement.isContentEditable;
  if (e.key === "/" && !typing && !e.ctrlKey && !e.altKey && !e.metaKey) { e.preventDefault(); $("q").focus(); }
  if (e.key === "f" && !typing && !e.ctrlKey && !e.altKey && !e.metaKey && $("nav-q")) { e.preventDefault(); peekSide(true); $("nav-q").focus(); }
  if (e.altKey && !e.ctrlKey && (e.code === "KeyW" || e.key === "w" || e.key === "W") && OPEN) { e.preventDefault(); stepSize(); }
  if (e.key === "Escape" && document.activeElement === $("nav-q")) { $("nav-q").value = ""; navFilter(""); $("nav-q").blur(); return; }
  if (e.key === "Escape" && OPEN && !PAGE_CHAT) { if (sizeOf(OPEN) === "full") setSize(OPEN, PREV_SIZE[OPEN] && PREV_SIZE[OPEN] !== "full" ? PREV_SIZE[OPEN] : "half"); else openDrawer(null); }
});
addEventListener("load", () => { if (window.renderMathInElement) renderMathInElement(document.body, {delimiters: [{left: "\\(", right: "\\)", display: false}, {left: "\\[", right: "\\]", display: true}]}); });

const dotOf = h => !h ? "unknown" : !h.ok ? "down" : h.dot;
function boxDetail(name, h) {
  if (!h) return '<p class="muted">Not checked yet.</p>';
  if (!h.ok) return `<p><span class="pill bad">not reachable</span></p><p class="muted small">${esc(h.error || "")}${h.last_ok ? " · last answer " + ago(h.last_ok) : ""}</p>`;
  return `<p class="say"><i class="dot ${h.dot}"></i>${esc(h.say)}</p>` + h.gpus.map(g => `<div class="gpu"><div class="gpu-h"><b>GPU ${g.index}</b><span class="muted">${esc(g.name)}</span></div>
    <div class="row"><span>memory</span>${bar(g.mem_used / g.mem_total)}<span class="num">${g.mem_used.toFixed(1)} / ${g.mem_total.toFixed(0)} GB</span></div>
    <div class="row"><span>in use</span>${bar(g.util / 100)}<span class="num">${g.util.toFixed(0)} %</span></div>
    <div class="muted small">${g.users.length ? g.users.map(u => (u.mine ? "me" : esc(u.user)) + " " + u.gb.toFixed(1) + " GB").join(", ") : "nobody"}</div></div>`).join("")
    + `<div class="gpu"><div class="row"><span>cores busy</span>${bar(h.load / h.cores)}<span class="num">${h.load.toFixed(1)} / ${h.cores}</span></div>
    <div class="row"><span>memory</span>${bar(h.mem_used / h.mem_total)}<span class="num">${h.mem_used.toFixed(0)} / ${h.mem_total.toFixed(0)} GB</span></div></div>
    <p class="muted small">checked ${ago(h.checked)}${h.fallback ? ", through " + esc(h.via) : ""}</p>`;
}
function slurmDetail(h, cap) {
  if (!h) return '<p class="muted">Not checked yet.</p>';
  if (!h.ok) return `<p><span class="pill bad">not reachable</span></p><p class="muted small">${esc(h.error || "")}</p>`;
  return `<p class="say"><i class="dot ${h.dot}"></i>${esc(h.say)}</p><div class="gpu">` + Object.entries(h.parts).map(([p, d]) =>
    `<div class="row"><span>${esc(p)}</span>${bar(d.total ? 1 - d.free / d.total : 0)}<span class="num">${d.free} of ${d.total} free</span></div>`).join("")
    + (cap ? `<div class="row"><span>my GPUs</span>${bar(h.gpus_in_use / cap, h.gpus_in_use >= cap ? "full" : "")}<span class="num">${h.gpus_in_use} of ${cap} allowed</span></div>`
      : `<div class="row"><span>my GPUs</span>${bar(0)}<span class="num">${h.gpus_in_use} in use</span></div>`) + `</div><p class="muted small">checked ${ago(h.checked)}${h.fallback ? ", through " + esc(h.via) : ""}</p>`;
}
function workItems() {
  const H = S.hosts, live = [], done = [], idle = [];
  for (const m of machines()) {
    const h = H[m.name]; if (!h || !h.ok) continue;
    if (m.kind === "box") for (const p of h.mine)
      (p.cpu >= 10 && hms(p.elapsed) >= 60 ? live : idle).push({kind: "job", where: m.label, name: p.cmd, status: "running", since: p.elapsed.replace(/^(\d+)-.*/, "$1 days"), note: `${(p.cpu / 100).toFixed(1)} cores, ${p.gb.toFixed(1)} GB`});
    else {
      for (const j of h.jobs) live.push({kind: "job", where: m.label, name: j.name, status: j.state, since: j.elapsed + " of " + j.limit, note: `${j.gres || "no GPU"}, ${j.cpus} cores, ${j.mem}`});
      for (const j of h.done) done.push({kind: "job", where: m.label, name: j.name, status: j.state, since: "ran " + j.elapsed, note: j.max_gb ? `used ${j.max_gb.toFixed(1)} of ${j.req_gb.toFixed(0)} GB` : "", flags: j.flags});
    }
  }
  for (const a of (S.agents || [])) (/(running|working|waiting)/.test(a.status) ? live : done).push(Object.assign({kind: "agent"}, a));
  return {live, done, idle};
}
// The cast as characters: portrait, name and color by the "who" of an entry.
const CAST = window.NB_CAST || {};   // from the project's cast.json, put into the page by the server
// A Hand's light has the color of its kind of work.
const HAND = {code: "blue", experiment: "green", search: "amber", figure: "violet", other: "white"};
const faceOf = w => w.who === "worker" ? `hand_${HAND[w.task] || "white"}` : CAST[w.who].img;   // a Searcher's portrait is the amber Hand
const shortName = c => c.name.replace(/^The /, ""), isAdvisor = id => !!(CAST[id] && CAST[id].tier === "advisor");
const sayKey = w => w.key || (w.name + "|" + Math.trunc((w.started || 0) * 1000));
let SAYING = null, TYPER = null;
function seen() { try { return JSON.parse(localStorage.getItem("nb-said") || "[]"); } catch (e) { return []; } }
const SHOT = new URLSearchParams(location.search).has("shot");   // a picture taken by the Lab for the Painter: no passing message over the page
function say(w) {
  const c = CAST[w.who]; if (!c || !w.say || SHOT) return;
  SAYING = sayKey(w); try { localStorage.setItem("nb-said", JSON.stringify(seen().concat(SAYING).slice(-80))); } catch (e) {}
  let b = $("say"); if (!b) { b = document.createElement("aside"); b.id = "say"; b.className = "say-box"; document.body.appendChild(b); }
  b.style.setProperty("--who", c.col); b.classList.toggle("gpt", !!c.gpt); b.hidden = false; b.classList.remove("in"); void b.offsetWidth; b.classList.add("in");
  const src = w.source && w.source !== "herald" ? CAST[w.source] : null;
  b.innerHTML = `${pic(c.img, 128, `alt="${esc(c.name)}"`)}${src ? pic(src.img, 44, `class="say-src" alt="${esc(src.name)}" title="Reported by ${esc(src.name)}"`) : ""}<div class="say-m"><div class="say-h"><b>${esc(w.headline || c.name)}</b><span>${w.headline ? esc(c.name) + (src ? " · from " + esc(src.name) : "") : esc(c.job) + (c.plain ? "" : " review")}${/fail/.test(w.status || "") ? " · did not finish" : ""}</span></div>
    <p id="say-t"></p><div class="say-f">${w.link ? `<a href="${esc(w.link)}">Read the report</a>` : ""}<button type="button" id="say-x">Close</button></div></div>`;
  const t = $("say-t"), full = w.say; clearInterval(TYPER);
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) t.textContent = full;
  else { let k = 0; TYPER = setInterval(() => { k += 2; t.textContent = full.slice(0, k); if (k >= full.length) clearInterval(TYPER); }, 18); t.addEventListener("click", () => { clearInterval(TYPER); t.textContent = full; }); }
  $("say-x").addEventListener("click", () => { clearInterval(TYPER); b.hidden = true; SAYING = null; newMessages(); });
}
// What rises in the message box: what the Herald judged worth interrupting for, and long replies of the Archmage.
const asSay = d => ({key: d.key, who: "herald", source: d.source, headline: d.headline, say: d.text, link: d.link, ended: d.t, importance: d.importance, needs_you: d.needs_you, raw: d.raw, group: d.group, gkey: d.gkey});
function newMessages() {
  if (SAYING || !S) return;
  const s = seen(), d = (S.digest || []).slice().reverse().find(x => x.importance === "now" && !s.includes(x.key));
  const w = d ? asSay(d) : (S.agents || []).find(a => a.who === "main" && a.say && a.ended && !s.includes(sayKey(a)) && OPEN !== "archmage");
  if (w) say(w);
}
// Who started a piece of work: a small mark ("A" the Archmage, "§" a rule; none when you asked for it yourself) and the reason in words.
const sentMark = w => w.sent_by === "archmage" ? `<span class="corner" title="Sent by the Archmage">A</span>` : w.sent_by === "rule" ? `<span class="corner rule" title="Started by a rule${w.because ? ": " + esc(w.because) : ""}">§</span>`
  : isAdvisor(w.sent_by) ? `<span class="corner adv" title="Sent by ${esc(CAST[w.sent_by].name.replace(/^T/, "t"))}">${esc(shortName(CAST[w.sent_by])[0])}</span>` : "";
const sentWords = w => w.sent_by === "rule" ? "started by a rule" + (w.because ? ": " + w.because : "") : w.sent_by === "archmage" ? "sent by the Archmage" + (w.because ? ": " + w.because : "") : w.sent_by === "you" ? "you asked for it"
  : isAdvisor(w.sent_by) ? "sent by " + CAST[w.sent_by].name.replace(/^T/, "t") : "";
function item(w) {
  const cls = /running|working/.test(w.status) ? "mid" : /completed|done/.test(w.status) ? "good" : /pending|waiting/.test(w.status) ? "warn" : "bad";
  const name = w.link ? `<a href="${esc(w.link)}">${esc(w.name)}</a>` : esc(w.name);
  const face = CAST[w.who] ? `<button type="button" class="face" data-say="${esc(sayKey(w))}" title="${esc(CAST[w.who].name)}${w.say ? ": hear the message again" : ""}">${pic(faceOf(w), 36)}</button>` : "";
  return `<li>${face}<div class="w-h">${sentMark(w)}<span class="tag">${w.kind}</span><span class="mono w-n">${name}</span><span class="pill ${cls}">${esc(w.status)}</span></div>
    <div class="muted small">${esc(w.where || "")}${w.since ? " · " + esc(w.since) : ""}${w.note ? " · " + esc(w.note) : ""}</div>${sentWords(w) ? `<div class="why">${esc(sentWords(w))}</div>` : ""}
    ${(w.flags || []).length ? `<div class="flags">${w.flags.map(f => `<span class="pill warn">${esc(f)}</span>`).join(" ")}</div>` : ""}</li>`;
}
function workDetail() {
  const {live, done, idle} = workItems(), nflag = done.filter(w => (w.flags || []).length).length;
  return `<h3>Working now</h3>${live.length ? `<ul class="work">${live.map(item).join("")}</ul>` : '<p class="muted">Nothing is working in the background.</p>'}
    <h3>Finished today</h3>${nflag ? `<p class="muted small">${nflag} job${nflag > 1 ? "s" : ""} asked for much more than ${nflag > 1 ? "they" : "it"} used.</p>` : ""}
    ${done.length ? `<ul class="work">${done.map(item).join("")}</ul>` : '<p class="muted">Nothing has finished today.</p>'}
    ${idle.length ? `<details><summary>${idle.length} of my processes are idle</summary><ul class="work">${idle.map(item).join("")}</ul></details>` : ""}`;
}
// ---- the owl: questions answered by Codex. The conversation lives in this browser tab only and is not saved.
let OWL = [], OWL_QUOTE = "", OWL_BUSY = false;
try { OWL = JSON.parse(sessionStorage.getItem("nb-owl") || "[]"); } catch (e) {}
const owlKeep = () => { try { sessionStorage.setItem("nb-owl", JSON.stringify(OWL.slice(-30))); } catch (e) {} };
const owlPage = () => { const p = decodeURIComponent(location.pathname).replace(/^\//, ""); return p.endsWith(".md") ? p : (p === "" ? "index.md" : ""); };
function owlLog() {
  const l = $("owl-log"); if (!l) return;
  l.innerHTML = (OWL.length ? "" : `<p class="muted small">Ask about the page you are reading, or select a passage on it and press "Ask the owl". She reads the files of the project and cannot change anything. This conversation is not saved: it is gone when you close the tab or press Forget.</p>`)
    + OWL.map(m => m.role === "you" ? `<div class="owl-q">${m.quote ? `<blockquote>${esc(m.quote)}</blockquote>` : ""}${esc(m.text)}</div>` : `<div class="owl-a${m.error ? " err" : ""}">${pic(CAST.owl ? CAST.owl.img : "owl", 30)}<div class="prose">${m.html || esc(m.text)}</div></div>`).join("")
    + (OWL_BUSY ? `<div class="owl-a">${pic(CAST.owl ? CAST.owl.img : "owl", 30)}<div class="muted">Reading…</div></div>` : "");
  l.scrollTop = l.scrollHeight;
  if (window.renderMathInElement) renderMathInElement(l, {delimiters: [{left: "\\(", right: "\\)", display: false}, {left: "\\[", right: "\\]", display: true}]});
}
function owlQuote() { const q = $("owl-quote"); if (q) { q.hidden = !OWL_QUOTE; q.innerHTML = OWL_QUOTE ? `<span>${esc(OWL_QUOTE.slice(0, 160))}${OWL_QUOTE.length > 160 ? "…" : ""}</span><button type="button" id="owl-unq" aria-label="Drop the selected passage">×</button>` : ""; if ($("owl-unq")) $("owl-unq").addEventListener("click", () => { OWL_QUOTE = ""; owlQuote(); }); } }
async function owlAsk() {
  const t = $("owl-in"), text = t.value.trim(); if (OWL_BUSY || (!text && !OWL_QUOTE)) return;
  const history = OWL.filter(m => !m.error).map(m => ({role: m.role, text: m.text})), quote = OWL_QUOTE;
  OWL.push({role: "you", text: text || "Explain this passage.", quote}); t.value = ""; OWL_QUOTE = ""; OWL_BUSY = true; owlQuote(); owlLog();
  try {
    const r = await fetch("/api/ask", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({page: owlPage(), selection: quote, question: text, history})}), d = await r.json();
    OWL.push(d.error ? {role: "owl", text: "I could not answer: " + d.error, error: true} : {role: "owl", text: d.text, html: d.html});
  } catch (e) { OWL.push({role: "owl", text: "I could not reach the Lab's server.", error: true}); }
  OWL_BUSY = false; owlKeep(); owlLog();
}
function owlBuild() {
  $("drawer-t").textContent = "Ask the owl";
  $("drawer-b").innerHTML = `<div class="owl"><div id="owl-log" class="owl-log"></div><div id="owl-quote" class="owl-quote" hidden></div>
    <form id="owl-form"><textarea id="owl-in" rows="3" placeholder="Ask about this page…"></textarea><div class="owl-f"><button type="button" id="owl-forget">Forget</button><button type="submit">Ask</button></div></form></div>`;
  $("owl-form").addEventListener("submit", e => { e.preventDefault(); owlAsk(); });
  $("owl-in").addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); owlAsk(); } });
  $("owl-forget").addEventListener("click", () => { OWL = []; owlKeep(); owlLog(); });
  owlQuote(); owlLog();
}
// Under a selected passage: ask the owl, discuss with the Arithmancer, ask the Librarian.
addEventListener("mouseup", e => {
  const b = $("owl-sel"); if (!b || e.target.closest("#owl-sel")) return;
  setTimeout(() => {
    const sel = getSelection(), txt = sel ? sel.toString().trim() : "", main = document.querySelector(".main");
    if (txt.length < 3 || !main || !sel.rangeCount || !main.contains(sel.anchorNode)) { b.hidden = true; return; }
    const r = sel.getRangeAt(0).getBoundingClientRect(); b.hidden = false; b.dataset.q = txt;
    b.style.top = (scrollY + r.bottom + 6) + "px"; b.style.left = Math.max(8, Math.min(scrollX + r.left, innerWidth - b.offsetWidth - 12)) + "px";
  }, 0);
});
document.addEventListener("click", async e => {
  const c = e.target.closest("#owl-sel [data-sel]"); if (!c) return;
  const b = $("owl-sel"), q = b.dataset.q || "", who = c.dataset.sel; b.hidden = true;
  if (who === "owl") { OWL_QUOTE = q; if (OPEN !== "owl") openDrawer("owl"); owlQuote(); if ($("owl-in")) $("owl-in").focus(); return; }
  const d = await advPost(who, "new", {quote: q, page: owlPage()});   // a new thread of that advisor, with the passage quoted and the page named
  if (d.thread) advOpen(who, d.thread);
});
// ---- the Archmage: a chat with Claude Code, run by the Lab's server. The conversation is kept there.
let ARCH = null, ARCH_T = null;
const mins = t => { const s = Math.max(0, Date.now() / 1000 - t); return s < 90 ? Math.round(s) + " s" : Math.round(s / 60) + " min"; };
// The trace of one turn: what he read, what he was refused, whom he sent and why, in order. The rows come from the server.
const RULING = {fine: "good", "may launch": "good", flag: "warn", "not yet": "warn", "return": "bad"};
const plural = (n, w) => n + " " + w + (n === 1 ? "" : "s");
const secs = s => s == null ? "" : s < 90 ? Math.max(1, Math.round(s)) + " s" : s < 5400 ? Math.round(s / 60) + " min" : (s / 3600).toFixed(1) + " h";
const mono = t => `<span class="mono">${esc(String(t).length > 90 ? String(t).slice(0, 89) + "…" : t)}</span>`;
function traceWhy(r) {
  if (r.sent_by === "rule") return `because of a rule: <b>${esc(r.because || "not named")}</b>`;
  if (r.sent_by === "you") return "you asked for it from its page";
  if (isAdvisor(r.sent_by)) return "sent by " + esc(CAST[r.sent_by].name.replace(/^T/, "t"));
  return r.because ? esc(r.because) : "his own decision";
}
// A step the Lab refused in an advisor's run: who tried what, and the reason the check gave.
function refusedAdv(r) {
  const who = r.agent ? "A Searcher" : "", t = r.tool || "", w = mono(r.what || "?"), sub = who ? who + " tried" : "Tried";
  const what = t === "WebSearch" ? `${sub} to search the web for ${w}` : t === "WebFetch" ? `${sub} to open ${w}` : t === "Bash" ? `${sub} to run ${w}` : /Edit|Write/.test(t) ? `${sub} to change ${w}`
    : /^(Agent|Task)$/.test(t) ? `${sub} to start a helper of the type ${w}` : `${sub} to use the tool ${esc(t || "?")}${r.what ? " on " + w : ""}`;
  return what + `<span class="why">${r.by === "claude" ? "Claude Code's own check refused it." : r.private ? "It contained a private word, so nothing was sent." : "Refused by the Lab" + (r.why ? ": " + esc(r.why) : "") + "."}</span>`;
}
function traceRow(r, adv) {
  const li = (k, ico, t, no) => `<li><span class="k${no ? " no" : ""}">${k}</span>${ico}<span class="t">${t}</span></li>`, ico = (c, no) => `<span class="ico${no ? " no" : ""}">${c}</span>`;
  if (r.k === "read") { const w = r.what || []; return li("read", ico("▤"), w.slice(0, 3).map(mono).join(", ") + (w.length > 3 ? " and " + (w.length - 3) + " more" : "")); }
  if (r.k === "refused" && adv) return li("refused", ico("⛨", 1), refusedAdv(r), 1);
  if (r.k === "refused") {
    const what = r.tool === "Bash" ? `Tried to run ${mono(r.what || "a command")} himself` : /Edit|Write/.test(r.tool || "") ? `Tried to change ${mono(r.what || "a file")} himself`
      : /^(Agent|Task)$/.test(r.tool || "") ? `Tried to start a helper of the type ${mono(r.what || "?")}` : `Tried to use the tool ${esc(r.tool || "?")}${r.what ? " on " + mono(r.what) : ""}`;
    return li("refused", ico("⛨", 1), `${what}<span class="why">${r.by === "claude" ? "Claude Code's own check refused it." : "The Lab told him to send a Hand."}</span>`, 1);
  }
  if (r.k === "sent" || r.k === "writer" || r.k === "started") {
    const c = CAST[r.who], face = c ? pic(faceOf(r), 24, `class="${c.gpt ? "gpt" : ""}" alt=""`) : ico("◇");
    const name = r.who === "worker" ? "A Hand" : c ? c.name : "A helper of the type " + (r.sub || "?"), what = r.desc || r.name || "";
    const st = r.status || "", cls = /running|working/.test(st) ? "mid" : /done|completed/.test(st) ? "good" : /waiting|still/.test(st) ? "warn" : "bad";
    const pills = (r.ruling ? `<span class="pill ${RULING[r.ruling] || "mid"}">${esc(r.ruling)}</span> ` : "") + (st ? `<span class="pill ${cls}">${esc(st === "running" ? "working" : st)}${r.seconds != null ? ", " + secs(r.seconds) : ""}</span>` : "");
    return li(r.k === "started" ? "started" : "sent", face, `${esc(name)}${what ? ": " + esc(what) : ""} ${pills}${r.doing ? `<span class="why">${esc(r.doing)}</span>` : ""}${r.reason ? `<span class="why">${esc(r.reason)}</span>` : ""}<span class="why">${traceWhy(r)}${r.link ? ` · <a href="${esc(r.link)}">report</a>` : ""}</span>`);
  }
  if (r.k === "ran") return li("ran", ico("›"), mono(r.what || ""));
  return li("did", ico("·"), esc(r.tool || "") + (r.what ? " " + mono(r.what) : ""));
}
function traceSum(rows) {
  const n = f => rows.filter(f).length, h = n(r => r.who === "worker"), v = n(r => (CAST[r.who] || {}).kind === "reviewer"), w = n(r => r.k === "writer"), x = n(r => r.k === "refused"), q = n(r => r.who === "searcher");
  return plural(rows.length, "step") + (h ? " · " + plural(h, "Hand") : "") + (q ? " · " + plural(q, "Searcher") : "") + (v ? " · " + plural(v, "reviewer") : "") + (w ? " · the Writer" : "") + (x ? ` · <span class="no">${x} refused</span>` : "");
}
const TRACE_OPEN = new Set(), TRACE_ASK = /[?&]trace=open/.test(location.search);   // which traces the reader unfolded; ?trace=open unfolds the newest
let LIVE_SHUT = false;
function traceHtml(rows, key, open, adv) {
  if (!rows || !rows.length) return "";
  return `<details class="trace" data-tk="${esc(key)}"${open ? " open" : ""}><summary>${traceSum(rows)}</summary><ul class="steps">${rows.map(r => traceRow(r, adv)).join("")}</ul></details>`;
}
function traceLive() {
  const rows = ARCH.trace || [], now = `<li><span class="k">now</span><span class="ico"><i class="ring on"></i></span><span class="t">${esc(ARCH.activity || "Thinking")} · <span id="arch-since">${mins(ARCH.since)}</span></span></li>`;
  return `<details class="trace live" data-tk="live"${LIVE_SHUT ? "" : " open"}><summary><i class="ring on"></i> ${rows.length ? traceSum(rows) : "working"}</summary><ul class="steps">${rows.map(r => traceRow(r)).join("")}${now}</ul></details>`;
}
document.addEventListener("toggle", e => { const d = e.target; if (!d.matches || !d.matches("details.trace")) return; if (d.dataset.tk === "live") LIVE_SHUT = !d.open; else d.open ? TRACE_OPEN.add(d.dataset.tk) : TRACE_OPEN.delete(d.dataset.tk); }, true);
function archLog() {
  const l = $("arch-log"); if (!l || !ARCH) return;
  const atEnd = l.scrollHeight - l.scrollTop - l.clientHeight < 60, n = l.dataset.n, sig = ARCH.chat.length + "|" + ARCH.busy + "|" + ARCH.activity + "|" + (ARCH.partial || "").length + "|" + JSON.stringify(ARCH.trace || []);
  if (n === sig) { const w = $("arch-since"); if (w && ARCH.busy) w.textContent = mins(ARCH.since); return; }
  l.dataset.n = sig;
  const last = ARCH.chat.length - 1, tk = (m, i) => m.turn || "m" + i;
  if (TRACE_ASK && !ARCH.busy && last >= 0 && !l.dataset.asked) { l.dataset.asked = 1; TRACE_OPEN.add(tk(ARCH.chat[last], last)); }
  l.innerHTML = (ARCH.chat.length ? "" : `<p class="muted small">The Archmage is the main agent. He can read and change the project, run commands, use the machines and start the reviewers. Nobody approves his steps here; he works in the permission mode set on <a href="/cast/main#settings">his page</a>. This conversation is kept and continues until you press New conversation. He does not know what was said in the terminal.</p>`)
    + ARCH.chat.map((m, i) => m.role === "you" ? (m.rule ? `<div class="owl-q by-rule"><div class="why"><span class="corner rule">§</span> Started by a rule, not written by you: <b>${esc(m.rule)}</b></div>${esc(m.text)}</div>` : `<div class="owl-q">${esc(m.text)}</div>`) : `<div class="owl-a${m.error ? " err" : ""}">${pic(CAST.main ? CAST.main.img : "archmage", 30)}<div><div class="prose">${m.html || esc(m.text)}</div>${traceHtml(m.trace, tk(m, i), TRACE_OPEN.has(tk(m, i)))}</div></div>`).join("")
    + (ARCH.busy ? `<div class="owl-a">${pic(CAST.main ? CAST.main.img : "archmage", 30)}<div>${ARCH.partial ? `<div class="prose muted">${ARCH.partial}</div>` : ""}${traceLive()}</div></div>` : "");
  if (atEnd || ARCH.busy) l.scrollTop = l.scrollHeight;
  if (window.renderMathInElement) renderMathInElement(l, {delimiters: [{left: "\\(", right: "\\)", display: false}, {left: "\\[", right: "\\]", display: true}]});
  if ($("arch-stop")) $("arch-stop").hidden = !ARCH.busy; if ($("arch-send")) $("arch-send").disabled = ARCH.busy;
}
async function archLoad() { try { ARCH = await (await fetch("/api/archmage")).json(); archLog(); } catch (e) {} clearTimeout(ARCH_T); if (OPEN === "archmage") ARCH_T = setTimeout(archLoad, ARCH && ARCH.busy ? 1500 : 8000); }
async function archPost(url, body) { try { const d = await (await fetch(url, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body || {})})).json(); if (d.error) { ARCH.chat.push({role: "archmage", text: d.error, error: true}); archLog(); } } catch (e) {} archLoad(); }
function archSend() { const t = $("arch-in"), text = t.value.trim(); if (!text || (ARCH && ARCH.busy)) return; t.value = ""; if (ARCH) { ARCH.chat.push({role: "you", text}); ARCH.busy = true; ARCH.since = Date.now() / 1000; ARCH.activity = ""; ARCH.partial = ""; archLog(); } archPost("/api/archmage", {text}); }
function archBuild() {
  $("drawer-t").textContent = "The Archmage";
  $("drawer-b").innerHTML = `<div class="owl"><div id="arch-log" class="owl-log"></div>
    <form id="arch-form"><textarea id="arch-in" rows="3" placeholder="Tell the Archmage what to do, or ask him…"></textarea><div class="owl-f"><button type="button" id="arch-new">New conversation</button><span><button type="button" id="arch-stop" hidden>Stop</button> <button type="submit" id="arch-send">Send</button></span></div></form></div>`;
  $("arch-form").addEventListener("submit", e => { e.preventDefault(); archSend(); });
  $("arch-in").addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); archSend(); } });
  $("arch-stop").addEventListener("click", () => archPost("/api/archmage/stop"));
  $("arch-new").addEventListener("click", () => { if ($("arch-new").dataset.sure) { delete $("arch-new").dataset.sure; $("arch-new").textContent = "New conversation"; archPost("/api/archmage/new"); } else { $("arch-new").dataset.sure = 1; $("arch-new").textContent = "Forget this one? Press again"; setTimeout(() => { if ($("arch-new")) { delete $("arch-new").dataset.sure; $("arch-new").textContent = "New conversation"; } }, 4000); } });
  archLoad();
}
// ---- the advisors (the Librarian, the Arithmancer): chats with Claude Code, kept by the server as threads, one per topic
const ADV = {};   // per advisor: {tid: the open thread or null for the list, list, thread, timer}
const MATH_D = {delimiters: [{left: "\\(", right: "\\)", display: false}, {left: "\\[", right: "\\]", display: true}]};
const advOf = () => OPEN && OPEN.startsWith("adv:") ? OPEN.slice(4) : null;
const advSt = id => ADV[id] || (ADV[id] = {tid: (() => { try { return sessionStorage.getItem("nb-adv-" + id) || null; } catch (e) { return null; } })(), list: null, thread: null, t: null});
async function advPost(id, act, body) { try { return await (await fetch(`/api/advisor/${id}/${act}`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body || {})})).json(); } catch (e) { return {error: "The Lab's server did not answer."}; } }
function advOpen(id, tid) {
  if (PAGE_CHAT && PAGE_CHAT !== "adv:" + id) { window.open("/chat/" + id + (tid ? "/" + tid : ""), "_blank"); return; }
  const a = advSt(id); a.tid = tid || null; a.thread = null; try { tid ? sessionStorage.setItem("nb-adv-" + id, tid) : sessionStorage.removeItem("nb-adv-" + id); } catch (e) {}
  if (PAGE_CHAT) history.replaceState(null, "", "/chat/" + id + (tid ? "/" + tid : ""));
  if (OPEN !== "adv:" + id) openDrawer("adv:" + id); else { $("drawer-b").innerHTML = ""; advBuild(id); applySize(); }
}
const advFull = () => !!OPEN && sizeOf(OPEN) === "full";
const dayOf = t => { const d = new Date(t * 1000), n = new Date(); return d.toDateString() === n.toDateString() ? d.toTimeString().slice(0, 5) : d.toLocaleDateString("en-US", {day: "numeric", month: "short"}); };
function advListHtml(id) {
  const a = advSt(id), L = a.list, c = CAST[id]; if (!L) return '<p class="muted">Loading…</p>';
  const row = t => `<li><button type="button" class="th" data-thread="${esc(t.id)}"><b>${esc(t.title)}</b><span class="muted small">${t.busy ? '<i class="ring on"></i> working · ' : ""}${dayOf(t.updated)} · ${plural(t.n, "message")}</span></button></li>`;
  const live = L.threads.filter(t => !t.archived), old = L.threads.filter(t => t.archived);
  return `<form id="adv-new" class="adv-new"><input type="text" id="adv-new-in" placeholder="New thread: its topic" autocomplete="off"><button type="submit">New thread</button></form>
    ${L.discuss.length ? `<h3>${plural(L.discuss.length, "thing")} to discuss</h3><ul class="adv-disc">${L.discuss.map(i => `<li><button type="button" class="th" data-discuss="${esc(i.id)}"><b>${esc(i.title)}</b><span class="muted small">${esc(i.when)}${i.page ? " · " + esc(i.page) : ""}</span></button></li>`).join("")}</ul>` : ""}
    <h3>Threads</h3>${live.length ? `<ul class="adv-threads">${live.map(row).join("")}</ul>` : `<p class="muted small">No thread yet. Name a topic above, or select a passage on a page and choose ${esc(c.name.replace(/^T/, "t"))} under it.</p>`}
    ${old.length ? `<details><summary>${plural(old.length, "archived thread")}</summary><ul class="adv-threads">${old.map(row).join("")}</ul></details>` : ""}
    <p class="muted small adv-foot"><a href="/cast/${id}">${esc(c.name)}'s page</a>: questions others asked, lessons, instruction, settings.</p>`;
}
function advLog(id) {
  const a = advSt(id), T = a.thread, l = $("adv-log"), c = CAST[id]; if (!l || !T) return;
  const sig = T.chat.length + "|" + T.busy + "|" + T.activity + "|" + (T.partial || "").length + "|" + JSON.stringify(T.trace || []) + "|" + l.querySelectorAll(".prop .pill.good").length + "|" + T.title;
  if (l.dataset.n === sig) { const w = $("arch-since"); if (w && T.busy) w.textContent = mins(T.since); return; }
  const atEnd = l.scrollHeight - l.scrollTop - l.clientHeight < 60; l.dataset.n = sig;
  const face = pic(c.img, 30), tk = (m, i) => T.id + ":" + (m.turn || i);
  const live = () => { const rows = T.trace || [], now = `<li><span class="k">now</span><span class="ico"><i class="ring on"></i></span><span class="t">${esc(T.activity || "Thinking")} · <span id="arch-since">${mins(T.since)}</span></span></li>`;
    return `<details class="trace live" data-tk="live"${LIVE_SHUT ? "" : " open"}><summary><i class="ring on"></i> ${rows.length ? traceSum(rows) : "working"}</summary><ul class="steps">${rows.map(r => traceRow(r, id)).join("")}${now}</ul></details>`; };
  l.innerHTML = (T.chat.length ? "" : `<p class="muted small">${id === "skeptic" ? "The Duelist takes one conclusion and the page it stands on, and looks for the cheapest explanation that would make it wrong. She reads the project and changes nothing. For a rival that no data has tested she names the smallest run that would settle it; it is listed on <a href=\"/proposals\">Proposals</a> and becomes an experiment only through a page, the Judge and your approval."
      : id === "proof" ? "The Arithmancer explains step by step, with every symbol introduced before it is used. She reads the project and changes nothing. When a point is settled she proposes a line for the <a href=\"/guide/notation.md\">notation page</a>, and you adopt it with one click."
      : "The Librarian answers what is known, checks what a cited work says, and tests whether an idea is new. He marks every claim as read or from memory, says how deep he looked, and keeps a note in the <a href=\"/library/index.md\">Library</a> for each work he reads. His web searches are read by the Lab before they leave."} This thread is kept and continues.</p>`)
    + (T.kind === "consult" ? `<p class="why">A consultation: asked by ${esc(T.by || "someone")} with ask.py.</p>` : "")
    + T.chat.map((m, i) => m.role === "you" ? `<div class="owl-q">${m.quote ? `<blockquote>${esc(m.quote)}</blockquote>` : ""}${m.page ? `<span class="why">on ${esc(m.page)}</span>` : ""}${esc(m.text)}</div>`
      : `<div class="owl-a${m.error ? " err" : ""}">${face}<div><div class="prose">${m.html || esc(m.text)}</div>${traceHtml(m.trace, tk(m, i), TRACE_ASK || TRACE_OPEN.has(tk(m, i)), id)}</div></div>`).join("")
    + (T.busy ? `<div class="owl-a">${face}<div>${T.partial ? `<div class="prose muted">${T.partial}</div>` : ""}${live()}</div></div>` : "");
  if (atEnd || T.busy) l.scrollTop = l.scrollHeight;
  if (window.renderMathInElement) renderMathInElement(l, MATH_D);
  const q = $("adv-quote"); if (q) { q.hidden = !T.pending; q.innerHTML = T.pending ? `<span>${T.pending.quote ? esc(T.pending.quote.slice(0, 220)) + (T.pending.quote.length > 220 ? "…" : "") : ""}${T.pending.page ? `<i class="why">on ${esc(T.pending.page)}</i>` : ""}</span>` : ""; }
  if ($("adv-stop")) $("adv-stop").hidden = !T.busy; if ($("adv-send")) $("adv-send").disabled = T.busy;
  if ($("adv-title") && !$("adv-title-in")) $("adv-title").textContent = T.title;
  if ($("adv-arch")) $("adv-arch").textContent = T.archived ? "Restore" : "Archive";
}
async function advLoad(id) {
  const a = advSt(id); clearTimeout(a.t); if (advOf() !== id) return;
  try {
    if (a.tid) { const d = await (await fetch(`/api/advisor/${id}/thread/${a.tid}`)).json(); if (d.error) return advOpen(id, null); a.thread = d; advLog(id); }
    if (!a.tid || advFull()) { a.list = await (await fetch(`/api/advisor/${id}`)).json(); const b = $("adv-list"); if (b && !(document.activeElement && document.activeElement.id === "adv-new-in" && $("adv-new-in").value)) { b.innerHTML = advListHtml(id); const on = a.tid && b.querySelector(`[data-thread="${a.tid}"]`); if (on) on.classList.add("on"); } }
  } catch (e) {}
  if (advOf() === id) a.t = setTimeout(() => advLoad(id), a.thread && a.tid && a.thread.busy ? 1500 : 8000);
}
async function advSend(id) {
  const a = advSt(id), t = $("adv-in"), text = t.value.trim(); if (!text || !a.thread || a.thread.busy) return;
  t.value = ""; a.thread.chat.push(Object.assign({role: "you", text}, a.thread.pending || {})); a.thread.pending = null; a.thread.busy = true; a.thread.since = Date.now() / 1000; a.thread.activity = ""; a.thread.partial = ""; a.thread.trace = []; advLog(id);
  const d = await advPost(id, "send", {thread: a.tid, text}); if (d.error) { a.thread.chat.push({role: "advisor", text: d.error, error: true}); a.thread.busy = false; advLog(id); }
  advLoad(id);
}
function advBuild(id) {
  const a = advSt(id), c = CAST[id], full = advFull(), list = `<div id="adv-list" class="adv" data-adv-panel="${id}">${advListHtml(id)}</div>`; $("drawer-t").textContent = c.name;
  if (!a.tid) { $("drawer-b").innerHTML = full ? `<div class="adv-cols">${list}<div class="adv-none">Choose a thread, or start one.</div></div>` : list; advLoad(id); return; }
  const conv = `<div class="owl adv" data-adv-panel="${id}"><div class="adv-head">${full ? "" : '<button type="button" id="adv-back" title="All threads">‹ Threads</button>'}<b id="adv-title"></b><span><button type="button" id="adv-ren" class="quiet">Rename</button><button type="button" id="adv-arch" class="quiet">Archive</button></span></div>
    <div id="adv-log" class="owl-log"></div><div id="adv-quote" class="owl-quote" hidden></div>
    <form id="adv-form"><textarea id="adv-in" rows="3" placeholder="${id === "skeptic" ? "A conclusion to test, or a question about one…" : id === "proof" ? "Ask about a formula, a symbol, a derivation…" : "Ask what is known, what a work says, whether an idea is new…"}"></textarea><div class="owl-f"><span></span><span><button type="button" id="adv-stop" hidden>Stop</button> <button type="submit" id="adv-send">Send</button></span></div></form></div>`;
  $("drawer-b").innerHTML = full ? `<div class="adv-cols">${list}${conv}</div>` : conv;
  $("adv-form").addEventListener("submit", e => { e.preventDefault(); advSend(id); });
  $("adv-in").addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); advSend(id); } });
  if ($("adv-back")) $("adv-back").addEventListener("click", () => advOpen(id, null));
  $("adv-stop").addEventListener("click", async () => { await advPost(id, "stop", {thread: a.tid}); advLoad(id); });
  $("adv-arch").addEventListener("click", async () => { await advPost(id, "archive", {thread: a.tid, archived: !(a.thread && a.thread.archived)}); advOpen(id, null); });
  $("adv-ren").addEventListener("click", () => {
    const h = $("adv-title"); if ($("adv-title-in")) return; h.innerHTML = `<input type="text" id="adv-title-in" value="${esc(a.thread ? a.thread.title : "")}">`; const i = $("adv-title-in"); i.focus(); i.select();
    const save = async () => { const v = i.value.trim(); i.remove(); if (v && a.thread && v !== a.thread.title) { await advPost(id, "rename", {thread: a.tid, title: v}); a.thread.title = v; } h.textContent = a.thread ? a.thread.title : ""; };
    i.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); save(); } if (e.key === "Escape") { e.stopPropagation(); i.value = ""; save(); } }); i.addEventListener("blur", save);
  });
  advLoad(id);
}
// in the drawer of an advisor: choose a thread or an item to discuss, start a thread, adopt a proposed line
document.addEventListener("click", async e => {
  const panel = e.target.closest("[data-adv-panel]"); if (!panel) return; const id = panel.dataset.advPanel;
  const th = e.target.closest("[data-thread]"), di = e.target.closest("[data-discuss]"), ad = e.target.closest("button.adopt");
  if (th) return advOpen(id, th.dataset.thread);
  if (di) { const d = await advPost(id, "new", {discuss: di.dataset.discuss}); if (d.thread) advOpen(id, d.thread); return; }
  if (ad) { ad.disabled = true; const d = await advPost(id, "adopt", {thread: advSt(id).tid, msg: +ad.dataset.msg, k: +ad.dataset.k}), m = ad.parentNode.querySelector(".form-msg");
    if (d.error) { ad.disabled = false; if (m) { m.textContent = d.error; m.classList.add("bad"); } } else { const l = $("adv-log"); if (l) l.dataset.n = ""; advLoad(id); } }
});
document.addEventListener("submit", async e => {
  if (e.target.id !== "adv-new") return; e.preventDefault(); const id = e.target.closest("[data-adv-panel]").dataset.advPanel, title = $("adv-new-in").value.trim();
  const d = await advPost(id, "new", {title}); if (d.thread) advOpen(id, d.thread);
});
// on any page: a link that opens an advisor's chat, a thread of it, or an item of its list (the advisor's own page uses these)
document.addEventListener("click", async e => {
  const el = e.target.closest("[data-adv]"); if (!el || el.closest(".bar") || el.closest("[data-adv-panel]")) return; e.preventDefault(); const id = el.dataset.adv;
  if (el.dataset.discussDone) { await advPost(id, "discuss", {id: el.dataset.discussDone}); location.reload(); return; }
  if (el.dataset.discuss) { const d = await advPost(id, "new", {discuss: el.dataset.discuss}); if (d.thread) advOpen(id, d.thread); return; }
  advOpen(id, el.dataset.thread || null);
});
function renderDrawer() {
  if (OPEN === "owl") { if (!$("owl-form")) owlBuild(); return; }
  if (OPEN === "archmage") { if (!$("arch-form")) archBuild(); return; }
  if (advOf()) { if (!CAST[advOf()]) return openDrawer(OPEN); const p = document.querySelector("[data-adv-panel]"); if (!p || p.dataset.advPanel !== advOf()) advBuild(advOf()); return; }
  if (!OPEN || !S) return;
  const H = S.hosts, m = mOf(OPEN);
  if (OPEN !== "work" && OPEN !== "news" && OPEN !== "needs" && !m) return openDrawer(OPEN);   // a machine that is no longer in lab.json: close
  $("drawer-t").textContent = OPEN === "work" ? "Background work" : OPEN === "news" ? "News" : OPEN === "needs" ? "Needs you" : m.label;
  $("drawer-b").innerHTML = (OPEN === "news" ? newsDetail() : OPEN === "needs" ? needsDetail() : OPEN === "work" ? workDetail() : m.kind === "slurm" ? slurmDetail(H[m.name], m.gpu_cap) : boxDetail(m.name, H[m.name]))
    + (machines().length ? `<p class="drawer-f"><button id="refresh2" type="button">Check now</button> <a href="/machines">All machines on one page</a></p>` : "");
  if ($("refresh2")) $("refresh2").addEventListener("click", () => load(true));
}
// ---- the drawer in three sizes: narrow, half the window (the page stays beside it), full. Each drawer remembers its own.
const SIZES = ["narrow", "half", "full"], SIZE_WORDS = {narrow: "Narrow", half: "Half", full: "Full"}, PREV_SIZE = {};
const PAGE_CHAT = document.body.dataset.chat || null;   // a chat shown as a page of its own (/chat/<id>)
const objGet = k => { try { const v = JSON.parse(localStorage.getItem(k) || "{}"); return v && typeof v === "object" && !Array.isArray(v) ? v : {}; } catch (e) { return {}; } };
const objPut = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} };
const sizeKey = k => k && k.startsWith("m:") ? "machines" : k;
function sizeOf(k) { if (PAGE_CHAT && k === PAGE_CHAT) return "full"; const z = objGet("nb-size")[sizeKey(k)]; return SIZES.includes(z) ? z : k === "adv:proof" ? "half" : "narrow"; }
function setSize(k, v) { const z = objGet("nb-size"), was = sizeOf(k); z[sizeKey(k)] = v; objPut("nb-size", z); if (v === "full" && was !== "full") PREV_SIZE[k] = was; applySize(); if (k === OPEN && advOf() && (was === "full") !== (v === "full")) { $("drawer-b").innerHTML = ""; advBuild(advOf()); } }
function stepSize() { if (!OPEN || PAGE_CHAT) return; const cur = sizeOf(OPEN); setSize(OPEN, SIZES[(SIZES.indexOf(cur) + 1) % SIZES.length]); }
const chatUrl = k => k === "archmage" || k === "owl" ? "/chat/" + k : k && k.startsWith("adv:") ? "/chat/" + k.slice(4) + (advSt(k.slice(4)).tid ? "/" + advSt(k.slice(4)).tid : "") : null;
function applySize() {
  const s = OPEN ? sizeOf(OPEN) : null, b = document.body;
  SIZES.forEach(x => b.classList.toggle("dw-" + x, s === x)); b.classList.toggle("side-strip", !!s && s !== "narrow" && !PAGE_CHAT);
  const sb = $("drawer-size"); if (sb) { const nx = s ? SIZES[(SIZES.indexOf(s) + 1) % SIZES.length] : "half"; sb.hidden = !!PAGE_CHAT; sb.innerHTML = `${SIZE_WORDS[nx]}<kbd>Alt W</kbd>`; sb.title = `Size: ${s || "narrow"}. Press for ${nx} (Alt+W steps through narrow, half and full; Escape leaves full).`; }
  const tb = $("drawer-tab"), u = chatUrl(OPEN); if (tb) { tb.hidden = !u || !!PAGE_CHAT; if (u) tb.href = u; }
  if ($("drawer-x")) $("drawer-x").hidden = !!PAGE_CHAT;
}
function openDrawer(what) {
  if (PAGE_CHAT && what !== PAGE_CHAT) { if (what) window.open(chatUrl(what) || "/#" + encodeURIComponent(what), "_blank"); return; }   // the chat of this page stays; another opens in its own tab
  OPEN = what === OPEN ? null : what;
  if (!OPEN || !OPEN.startsWith("adv:") || !document.querySelector(`[data-adv-panel="${OPEN.slice(4)}"]`)) $("drawer-b").innerHTML = "";   // each drawer builds its own content
  $("drawer").hidden = !OPEN; document.body.classList.toggle("drawer-open", !!OPEN);
  document.querySelectorAll(".bar [data-open]").forEach(b => b.classList.toggle("on", b.dataset.open === OPEN));
  if (!PAGE_CHAT) try { OPEN ? sessionStorage.setItem("nb-drawer", OPEN) : sessionStorage.removeItem("nb-drawer"); } catch (e) {}
  applySize(); renderDrawer();
}
// ---- the party bar: who needs you, who is working, when the next job ends, news, the Archmage, the owl
const hms = s => { if (!s) return 0; let d = 0; if (s.includes("-")) { d = +s.split("-")[0]; s = s.split("-")[1]; } const p = s.split(":").map(Number); while (p.length < 3) p.unshift(0); return d * 86400 + p[0] * 3600 + p[1] * 60 + p[2]; };
const span = s => s < 90 ? Math.max(1, Math.round(s)) + " s" : s < 5400 ? Math.round(s / 60) + " min" : (s / 3600).toFixed(1) + " h";
const store = (k, v) => { try { if (v === undefined) return JSON.parse(localStorage.getItem(k) || "[]"); localStorage.setItem(k, JSON.stringify(v.slice(-200))); } catch (e) { return []; } };
// What needs you: the server's list (waiting items, failed runs, what the Herald marked), and failed jobs on a cluster.
// Each item can be dismissed from the list; items older than a day are folded there and not counted on the marker.
function needs() {
  const ack = store("nb-ack"), out = (S.needs || []).map(x => Object.assign({why: x.title ? x.title + (x.what ? ": " + x.what : "") : x.what}, x));
  for (const m of slurms()) for (const j of S.hosts[m.name].done) { const key = "job|" + m.name + "|" + j.id;
    if (!/completed|cancel/.test(j.state) && !ack.includes(key)) out.push({who: "herald", title: `${j.name} on ${m.label}`, what: j.state.replace(/_/g, " "), why: `${j.name} on ${m.label}: ${j.state.replace(/_/g, " ")}`, level: "bad", open: "work", key, local: true, t: S.now}); }
  return out.sort((x, y) => (x.old ? 1 : 0) - (y.old ? 1 : 0) || (x.level === "bad" ? 0 : 1) - (y.level === "bad" ? 0 : 1) || (y.t || 0) - (x.t || 0));
}
const whenWords = t => { if (!t) return ""; const d = new Date(t * 1000), n = new Date(); return (d.toDateString() === n.toDateString() ? "today " : d.toLocaleDateString("en-US", {day: "numeric", month: "short"}) + " ") + d.toTimeString().slice(0, 5); };
const leadsTo = x => x.open && x.open.startsWith("page:") ? `<a href="${esc(x.open.slice(5))}">${esc(x.open.slice(5).replace(/^\//, ""))}</a>` : x.open === "news" ? '<a href="#" data-goto="news">the Herald\'s news</a>' : x.open === "archmage" ? '<a href="#" data-goto="archmage">the Archmage</a>' : '<a href="#" data-goto="work">background work</a>';
function needsDetail() {
  const nd = needs(), fresh = nd.filter(x => !x.old), old = nd.filter(x => x.old);
  const row = x => { const c = CAST[x.who] || CAST.herald; return `<li data-need-key="${esc(x.key || "")}"><span class="face">${pic(c.img, 36)}</span><div class="w-h"><b>${esc(x.title || c.name)}</b><span class="pill ${x.level === "bad" ? "bad" : "warn"}">${x.level === "bad" ? "did not finish" : "waits for you"}</span></div>
    <div class="small">${esc(x.what || "")}</div><div class="muted small">${esc(c.name)} · ${esc(whenWords(x.t))} · leads to ${leadsTo(x)}${x.key ? ` · <button type="button" class="quiet nd-x" data-dismiss="${esc(x.key)}"${x.local ? ' data-local="1"' : ""}>Dismiss</button>` : ""}</div></li>`; };
  return (fresh.length ? `<ul class="work">${fresh.map(row).join("")}</ul>` : '<p class="muted">Nothing new waits for you.</p>')
    + (old.length ? `<details><summary>${plural(old.length, "item")} older than a day</summary><ul class="work">${old.map(row).join("")}</ul></details>` : "")
    + '<p class="muted small">Dismiss takes an item off this list for you; it does not approve or decide anything.</p>';
}
document.addEventListener("click", async e => {
  const b = e.target.closest("[data-dismiss]"); if (!b) return; e.preventDefault(); b.disabled = true;
  if (b.dataset.local) store("nb-ack", store("nb-ack").concat([b.dataset.dismiss]));
  else { try { const d = await (await fetch("/api/needs/dismiss", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({key: b.dataset.dismiss})})).json(); if (d.error) { alert(d.error); b.disabled = false; return; } } catch (err) { b.disabled = false; return; } }
  if (S) S.needs = (S.needs || []).filter(x => x.key !== b.dataset.dismiss); render();
});
function inbox() { return (S.digest || []).map(asSay); }
// The Herald's list, grouped by line of inquiry or experiment, newest group first, each group by hour, newest first.
// A group is marked read when it is opened; "Mark all read" marks everything.
const NEWS_OPEN = new Set();
function newsDetail() {
  const H = S.hosts, all = inbox(), items = all.filter(m => m.importance !== "skip"), minor = all.filter(m => m.importance === "skip"), read = store("nb-read");
  const row = m => { const c = CAST[m.source] || CAST.herald, unread = !read.includes(sayKey(m)); return `<li${unread ? ' class="unread"' : ""}><button type="button" class="face" data-say="${esc(m.key)}" title="Hear it again">${pic(c.img, 36)}</button><div class="w-h">${unread ? '<i class="dot-new" title="not read"></i>' : ""}<b>${esc(m.headline)}</b>${m.needs_you ? '<span class="pill warn">needs you</span>' : m.importance === "now" ? '<span class="pill mid">now</span>' : ""}</div><div class="small">${esc(m.say)}</div><div class="muted small">${esc(c.name)} · ${new Date(m.ended * 1000).toTimeString().slice(0, 5)}${m.link ? ` · <a href="${esc(m.link)}">full report</a>` : ""}</div></li>`; };
  const groups = {};
  for (const m of items) { const k = m.gkey || "other"; (groups[k] = groups[k] || {key: k, label: m.group || "Other", items: []}).items.push(m); }
  const gl = Object.values(groups).map(g => Object.assign(g, {items: g.items.sort((a, b) => b.ended - a.ended)})).sort((a, b) => b.items[0].ended - a.items[0].ended);
  const hour = t => new Date(t * 1000).toTimeString().slice(0, 2) + ":00";
  const body = g => { let h = null, o = ""; for (const m of g.items) { const hh = hour(m.ended); if (hh !== h) { if (h !== null) o += "</ul>"; o += `<h4 class="news-h">${hh}</h4><ul class="work">`; h = hh; } o += row(m); } return o + "</ul>"; };
  const nUnread = g => g.items.filter(m => !read.includes(sayKey(m))).length;
  const grp = g => { const n = nUnread(g); return `<details class="news-g" data-g="${esc(g.key)}"${NEWS_OPEN.has(g.key) ? " open" : ""}><summary><b>${esc(g.label)}</b> <span class="muted small">${plural(g.items.length, "message")}, latest ${new Date(g.items[0].ended * 1000).toTimeString().slice(0, 5)}</span>${n ? ` <span class="pill warn">${n} new</span>` : ""}${g.items.some(m => m.needs_you) ? ' <span class="pill warn">needs you</span>' : ""}</summary>${body(g)}</details>`; };
  const unread = items.filter(m => !read.includes(sayKey(m))).length;
  return (machines().length ? `<h3>Machines</h3><div class="mrow">${machines().map(m => { const h = H[m.name]; return `<button type="button" class="st" data-goto="${esc(mKey(m.name))}"><i class="dot ${dotOf(h)}"></i>${esc(m.label)}<span class="muted small">${esc(h && h.ok ? h.say : WORDS[dotOf(h)])}</span></button>`; }).join("")}</div>` : "") + `
    <div class="news-top"><h3>Today</h3>${unread ? `<button type="button" id="news-all" class="quiet">Mark all read (${unread})</button>` : ""}</div>${gl.length ? gl.map(grp).join("") : '<p class="muted">The Herald has nothing for you today.</p>'}
    ${minor.length ? `<details><summary>${minor.length} left out as minor</summary><ul class="work">${minor.map(row).join("")}</ul></details>` : ""}
    <p class="muted small">She decides by <a href="/guide/what-matters.md">what matters to me</a>.</p>`;
}
document.addEventListener("toggle", e => { const d = e.target; if (!d.matches || !d.matches("details.news-g")) return;
  if (d.open) { NEWS_OPEN.add(d.dataset.g); const keys = inbox().filter(m => (m.gkey || "other") === d.dataset.g).map(sayKey); store("nb-read", store("nb-read").concat(keys).filter((v, i, x) => x.indexOf(v) === i)); setTimeout(() => { if (S) render(); }, 1500); } else NEWS_OPEN.delete(d.dataset.g); }, true);
document.addEventListener("click", e => { if (e.target.id !== "news-all") return; store("nb-read", store("nb-read").concat(inbox().map(sayKey)).filter((v, i, x) => x.indexOf(v) === i)); render(); });
function render() {
  const H = S.hosts, now = S.now || Date.now() / 1000;
  const {live, done} = workItems(), bad = live.concat(done).filter(w => /fail|timeout|cancel|error|waiting/.test(w.status)).length;
  // who needs you: the first one steps into the bar with a mark over the head
  const nall = needs(), nd = nall.filter(x => !x.old), n0 = nd[0] || nall[0], nb = $("need");
  if (nb) nb.innerHTML = n0 ? `<button type="button" class="quest ${n0.level}${nd.length ? "" : " folded"}" data-need="0" title="${esc(nall.length > 1 ? plural(nall.length, "item") + " wait for you: open the list" : n0.why)}">${pic((CAST[n0.who] || CAST.herald).img, 44)}<i class="mark">!</i><span class="pp-t">${esc((CAST[n0.who] || CAST.herald).name)}<small>${esc((n0.why || "").slice(0, 44))}</small></span>${nd.length > 1 ? `<span class="more">+${nd.length - 1}</span>` : ""}</button>` : "";
  if (n0) nb.querySelector(".quest").onclick = () => { if (nall.length > 1) { if (OPEN !== "needs") openDrawer("needs"); return; } if (n0.open.startsWith("page:")) { location.href = n0.open.slice(5); return; } if (OPEN !== n0.open) openDrawer(n0.open); render(); };
  // who is working: faces with a thin bar (time run against the usual time), and a count of jobs on the machines
  const ag = live.filter(w => w.kind === "agent" && CAST[w.who] && w.who !== "main" && /running|working/.test(w.status)), jobs = live.filter(w => w.kind === "job"), wk = $("working");
  if (wk) { wk.hidden = !(ag.length || jobs.length);
    wk.innerHTML = ag.map(w => `<span class="mini${CAST[w.who].gpt ? " gpt" : ""}" title="${esc(CAST[w.who].name)}: ${esc(w.note || w.name)}${sentWords(w) ? " (" + esc(sentWords(w)) + ")" : ""}">${pic(faceOf(w), 30)}${sentMark(w)}<i><b style="width:${Math.min(100, 100 * (now - w.started) / (w.typical || 300)).toFixed(0)}%"></b></i></span>`).join("") + (jobs.length ? `<span class="chip"><i class="ring on"></i>${jobs.length} job${jobs.length > 1 ? "s" : ""}</span>` : ""); }
  // when the next thing ends: cluster jobs by their time limit (the latest it can end), agents by their usual time
  const ends = [];
  for (const m of slurms()) for (const j of H[m.name].jobs) if (j.state === "running") { const r = hms(j.limit) - hms(j.elapsed); if (r > 0) ends.push([r, "within"]); }
  for (const w of ag) { const r = (w.typical || 300) - (now - w.started); if (r > 0) ends.push([r, "in about"]); }
  for (const x of (S.experiments || [])) if (x.ends && x.ends > now) ends.push([x.ends - now, "in about"]);   // an experiment, by the Clockwright's estimate or the length given at its launch
  ends.sort((x, y) => x[0] - y[0]); const ne = $("next-end");
  if (ne) { ne.hidden = !ends.length; if (ends.length) ne.innerHTML = `next ends ${ends[0][1]} <b>${span(ends[0][0])}</b>`; }
  // news on the Herald, the state of the Archmage
  const read = store("nb-read"), unread = inbox().filter(m => m.importance !== "skip" && !read.includes(sayKey(m))).length;
  if ($("news-n")) { $("news-n").hidden = !unread; $("news-n").textContent = unread; $("news-s").textContent = unread ? unread + " new" : "no news"; }
  const A = S.arch || {}; if ($("pp-arch")) { $("pp-arch").classList.toggle("busy", !!A.busy); $("arch-s").textContent = A.busy ? (A.activity || "thinking").slice(0, 26) : "talk";
    const sh = $("arch-shield"); if (sh) { sh.hidden = !A.refused; sh.textContent = A.refused || ""; sh.title = A.refused ? `The Lab refused ${plural(A.refused, "step")} of his own in ${A.busy ? "this turn" : "his latest reply"}: he tried to do the work himself and was told to send a Hand. Open his chat to see which.` : ""; } }
  // the advisors: what each is doing, how many things wait to be discussed (a quiet count), and steps the Lab refused
  for (const [id, v] of Object.entries(S.advisors || {})) { const b = document.querySelector(`.bar [data-adv="${id}"]`); if (!b) continue;
    b.classList.toggle("busy", !!v.busy); b.querySelector("small").textContent = v.busy ? (v.activity || "thinking").slice(0, 26) : v.discuss ? v.discuss + " to discuss" : "idle";
    b.classList.toggle("wants", !!v.discuss && !v.busy); const n = b.querySelector(".count"); n.hidden = !v.discuss; n.textContent = v.discuss || ""; n.title = v.discuss ? plural(v.discuss, "thing") + " to discuss, on the list in the chat" : "";
    const sh = b.querySelector(".shield"); sh.hidden = !v.refused; sh.textContent = v.refused || ""; sh.title = v.refused ? `The Lab refused ${plural(v.refused, "step")} in ${v.busy ? "this run" : "the latest reply"}. Open the thread to see which.` : ""; }
  renderDrawer(); newMessages(); castNow();
  if ($("hosts")) {   // the page with all machines
    $("upd").textContent = S.updated ? "checked " + ago(S.updated) : "";
    $("hosts").innerHTML = machines().map(m => `<article class="host"><header><h3>${esc(m.label)}</h3></header>${m.kind === "slurm" ? slurmDetail(H[m.name], m.gpu_cap) : boxDetail(m.name, H[m.name])}</article>`).join("");
    if ($("done")) $("done").innerHTML = done.length ? `<ul class="work">${done.map(item).join("")}</ul>` : '<p class="muted">Nothing has finished today.</p>';
  }
  if ($("attention-live")) $("attention-live").innerHTML = bad ? `<p><span class="pill bad">${bad}</span> background job${bad > 1 ? "s" : ""} failed or waiting. <a href="#" id="see-work">See them</a></p>` : "";
  if ($("see-work")) $("see-work").addEventListener("click", e => { e.preventDefault(); if (OPEN !== "work") openDrawer("work"); });
  clearTimeout(LOAD_T); LOAD_T = setTimeout(() => load(false), (A.busy || ag.length || Object.values(S.advisors || {}).some(v => v.busy)) ? 4000 : 20000);
}
let LOAD_T = null;
async function load(force) { try { const r = await fetch("/api/status" + (force ? "?refresh=1" : "")); S = await r.json(); render(); } catch (e) {} }
document.querySelectorAll(".bar [data-open]").forEach(b => b.addEventListener("click", () => openDrawer(b.dataset.open)));
document.addEventListener("click", e => { const g = e.target.closest("[data-goto]"); if (g) { e.preventDefault(); if (OPEN !== g.dataset.goto) openDrawer(g.dataset.goto); } });
$("drawer-x").addEventListener("click", () => openDrawer(null));
$("drawer-size").addEventListener("click", stepSize);
if ($("refresh")) $("refresh").addEventListener("click", () => load(true));
if (PAGE_CHAT) { const cp = $("chat-page"); if (PAGE_CHAT.startsWith("adv:") && cp && cp.dataset.thread) advSt(PAGE_CHAT.slice(4)).tid = cp.dataset.thread; else if (PAGE_CHAT.startsWith("adv:")) advSt(PAGE_CHAT.slice(4)).tid = null; openDrawer(PAGE_CHAT); }
else try { const h = decodeURIComponent(location.hash.slice(1)), saved = sessionStorage.getItem("nb-drawer");
  const av = /^adv:([a-z]+)(?::([a-z0-9]+))?$/.exec(h); if (av && isAdvisor(av[1]) && av[2]) advSt(av[1]).tid = av[2];
  const d = av && isAdvisor(av[1]) ? "adv:" + av[1] : ["work", "owl", "archmage", "news", "needs"].includes(h) ? h : machines().some(m => m.name === h) ? mKey(h) : (saved && saved.startsWith("m:") && !mOf(saved) ? null : saved && saved.startsWith("adv:") && !isAdvisor(saved.slice(4)) ? null : saved);
  const qz = new URLSearchParams(location.search).get("size");   // ?size=narrow|half|full with a drawer in the address: the size it opens at (the Painter's pictures of the drawers use it)
  if (d && SIZES.includes(qz)) { const z = objGet("nb-size"); z[sizeKey(d)] = qz; objPut("nb-size", z); }
  if (d) openDrawer(d); } catch (e) {}
if (new URLSearchParams(location.search).has("shot")) addEventListener("load", () => setTimeout(() => { document.body.dataset.shotH = Math.max(document.documentElement.scrollHeight, document.body.scrollHeight); }, 300));   // the height of the page, for the Painter's picture
load(false);
document.addEventListener("click", e => { const f = e.target.closest(".face[data-say]"); if (!f || !S) return; const w = inbox().concat(S.agents || []).find(a => sayKey(a) === f.dataset.say); if (w) { SAYING = null; say(w); } });
// ---- the character pages (/cast and /cast/<id>): what each is doing now, verdicts, lessons, instruction, settings, summon
function castNow() {
  const N = S && S.cast_now; if (!N) return;
  document.querySelectorAll("[data-now]").forEach(el => { const it = N[el.dataset.now] || []; el.textContent = it.length ? it.map(i => i.what + ", for " + mins(i.since)).join("; ") : "idle"; });
}
const CP = document.querySelector("[data-cast]");
if (CP) {
  const post = async (act, body) => { try { return await (await fetch("/api/cast/" + CP.dataset.cast + "/" + act, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)})).json(); } catch (e) { return {error: "The Lab's server did not answer."}; } };
  const tell = (form, d, ok) => { const m = form.querySelector(".form-msg"); if (m) { m.textContent = d.error ? d.error : ok; m.classList.toggle("bad", !!d.error); } return !d.error; };
  const verdict = async (f, v) => { const li = f.closest("li"), d = await post("verdict", {run: li.dataset.run, key: li.dataset.key, verdict: v, note: f.querySelector(".v-note").value}); if (!d.error) { f.dataset.verdict = d.verdict; if (d.verdict === "none") f.querySelector(".v-note").value = ""; } else alert(d.error); };
  CP.addEventListener("click", async e => {
    const vb = e.target.closest(".vb"), vl = e.target.closest("[data-lesson]"), del = e.target.closest("[data-del-lesson]");
    if (vb) { const f = vb.closest(".run-f"); verdict(f, f.dataset.verdict === vb.dataset.v ? "none" : vb.dataset.v); }
    if (vl) { const t = $("lesson-in"); t.value = vl.dataset.lesson; t.scrollIntoView({block: "center"}); t.focus(); t.setSelectionRange(t.value.length, t.value.length); }
    if (del) { if (del.dataset.sure) { const d = await post("lesson", {delete: del.dataset.delLesson}); if (d.error) alert(d.error); else location.reload(); } else { del.dataset.sure = 1; del.textContent = "Delete? Press again"; setTimeout(() => { delete del.dataset.sure; del.textContent = "Delete"; }, 4000); } }
  });
  CP.addEventListener("change", e => { const n = e.target.closest(".v-note"); if (n) { const f = n.closest(".run-f"); if (f.dataset.verdict !== "none") verdict(f, f.dataset.verdict); } });
  CP.addEventListener("submit", async e => {
    e.preventDefault(); const f = e.target;
    if (f.id === "lesson-form") { if (tell(f, await post("lesson", {add: $("lesson-in").value}), "Added.")) location.reload(); }
    else if (f.classList.contains("instr-form")) tell(f, await post("instruction", {which: +f.dataset.which, text: f.querySelector("textarea").value}), "Saved at " + new Date().toTimeString().slice(0, 5) + ". Used from the next run.");
    else if (f.id === "settings-form") { const b = {}; f.querySelectorAll("[name]").forEach(i => { b[i.name] = i.type === "checkbox" ? i.checked : i.value.trim(); }); if (tell(f, await post("settings", b), "Saved.")) setTimeout(() => location.reload(), 600); }
    else if (f.id === "summon-form") { const t = f.querySelector("textarea"); if (tell(f, await post("summon", {text: t.value}), "Sent to the Archmage.")) { t.value = ""; if (OPEN !== "archmage") openDrawer("archmage"); else archLoad(); } }
  });
}
// ---- an experiment page: the button with which the owner approves its bars and setup
if ($("exp-approve")) $("exp-approve").addEventListener("click", async e => {
  const b = e.currentTarget, m = b.parentNode.querySelector(".form-msg"); b.disabled = true;
  try { const d = await (await fetch("/api/experiment/" + encodeURIComponent(b.dataset.name) + "/approve", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({bars_hash: b.dataset.bars, setup_hash: b.dataset.setup, token: b.dataset.token})})).json();
    if (d.error) { m.textContent = d.error; m.classList.add("bad"); b.disabled = false; } else location.reload();
  } catch (err) { m.textContent = "The Lab's server did not answer."; m.classList.add("bad"); b.disabled = false; }
});
// ---- the commit page: tick files, edit the message, press Commit; then, as its own step, Push
if ($("cm-form") || $("cm-push")) {
  const ticks = () => [...document.querySelectorAll(".cm-tick")];
  const count = () => { const n = ticks().filter(t => t.checked).length; if ($("cm-count")) $("cm-count").textContent = n ? `${n} file${n > 1 ? "s" : ""} ticked` : "nothing ticked"; };
  const mark = (box, k) => { box.checked = k.length > 0 && k.every(t => t.checked); box.indeterminate = !box.checked && k.some(t => t.checked); };
  const sync = () => { document.querySelectorAll(".cm-fold").forEach(f => mark(f, ticks().filter(t => t.dataset.in === f.dataset.folder)));
    document.querySelectorAll(".cm-all").forEach(a => mark(a, [...a.closest(".cm-g").querySelectorAll(".cm-tick")])); count(); };
  document.querySelectorAll(".cm-fold").forEach(f => f.addEventListener("change", () => { ticks().filter(t => t.dataset.in === f.dataset.folder).forEach(t => { t.checked = f.checked; }); sync(); }));
  document.querySelectorAll(".cm-all").forEach(a => a.addEventListener("change", () => { a.closest(".cm-g").querySelectorAll(".cm-tick").forEach(t => { t.checked = a.checked; }); sync(); }));
  ticks().forEach(t => t.addEventListener("change", sync)); sync();
  document.querySelectorAll(".cm-diff").forEach(d => d.addEventListener("toggle", async () => { if (!d.open || d.dataset.done) return; d.dataset.done = 1; const pre = d.querySelector("pre");
    try { const r = await (await fetch("/api/commit/diff?path=" + encodeURIComponent(d.dataset.path))).json(); pre.textContent = r.error || (r.text || "(no difference)") + (r.more ? `\n… ${r.more} more line${r.more > 1 ? "s" : ""} not shown` : ""); }
    catch (e) { pre.textContent = "The Lab's server did not answer."; } }));
  const say = (b, text, bad) => { const m = b.parentNode.querySelector(".form-msg"); m.textContent = text; m.classList.toggle("bad", !!bad); };
  if ($("cm-commit")) $("cm-commit").addEventListener("click", async e => {
    const b = e.currentTarget, files = ticks().filter(t => t.checked).map(t => t.value), staged = (document.querySelector('input[name="cm-staged"]:checked') || {}).value || null;
    if (!files.length) return say(b, "Nothing is ticked.", true);
    if (!$("cm-msg").value.trim()) return say(b, "The message is empty.", true);
    b.disabled = true; say(b, "Committing…");
    try { const d = await (await fetch("/api/commit", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({files, message: $("cm-msg").value, staged, token: $("cm-form").dataset.token})})).json();
      if (d.error) { say(b, d.error, true); b.disabled = false; return; }
      $("cm-done").innerHTML = `<div class="cm-ok"><p><span class="pill good">committed</span> <code>${esc(d.short)}</code> ${esc(d.summary)}</p><pre class="mono small">${esc(d.stat || "")}</pre><p class="small">${d.files.length} file${d.files.length > 1 ? "s" : ""} in the commit. The page reloads in a moment to show what is left and the Push step.</p></div>`;
      say(b, ""); setTimeout(() => location.reload(), 2500);
    } catch (err) { say(b, "The Lab's server did not answer.", true); b.disabled = false; }
  });
  if ($("cm-push-b")) $("cm-push-b").addEventListener("click", async e => {
    const b = e.currentTarget; b.disabled = true; say(b, "Pushing…");
    try { const d = await (await fetch("/api/commit/push", {method: "POST", headers: {"Content-Type": "application/json"}, body: "{}"})).json();
      if (d.error) { say(b, d.error, true); b.disabled = false; } else say(b, `Pushed to ${d.upstream}.`);
    } catch (err) { say(b, "The Lab's server did not answer.", true); b.disabled = false; }
  });
  const bl = $("cm-builder"); if (bl && /waiting|running/.test(bl.dataset.state)) { const poll = async () => { try { const r = await (await fetch("/api/commit/builder")).json(); const n = document.createElement("div"); n.innerHTML = r.html; const nb = n.firstElementChild; if (nb) { $("cm-builder").replaceWith(nb); if (/waiting|running/.test(nb.dataset.state)) setTimeout(poll, 8000); } } catch (e) { setTimeout(poll, 15000); } }; setTimeout(poll, 8000); }
}
// ---- the left panel: a filter, folds remembered in this browser, the marks of what you have not seen, the strip
const SIDE = $("side");
let FILTER_WAS = null;
function seenBase() { try { let b = +localStorage.getItem("nb-seen-base"); if (!b) { b = Math.floor(Date.now() / 1000); localStorage.setItem("nb-seen-base", b); } return b; } catch (e) { return 0; } }
function navMarks() {
  if (!SIDE) return;
  const seen = objGet("nb-seen"), base = seenBase();
  SIDE.querySelectorAll("a[data-ch]").forEach(a => {
    const u = a.querySelector(".u"); if (!u) return;
    const s = seen[a.getAttribute("href")] || base, p = +(a.dataset.pb || 0) > s, n = +a.dataset.ch > s;
    u.hidden = !(p || n); u.classList.toggle("p", p);
    u.title = p ? "A reviewer ruled flag or return since you last opened this page" : n ? "Changed since you last opened it: a review ruled, a correction was added, or it was scored" : "";
  });
  SIDE.querySelectorAll("details.lg").forEach(d => {   // a folded group shows the strongest mark of what it holds
    const u = d.querySelector(":scope > summary .u"); if (!u) return;
    const inner = [...d.querySelectorAll(":scope > .lb .u")].filter(x => !x.hidden), p = inner.some(x => x.classList.contains("p"));
    u.hidden = d.open || !inner.length; u.classList.toggle("p", p); u.title = inner.length ? `${inner.length} page${inner.length > 1 ? "s" : ""} changed since you last opened ${inner.length > 1 ? "them" : "it"}` + (p ? ", a reviewer ruled flag or return" : "") : "";
  });
  const rv = SIDE.querySelector('[data-unseen="reviews"]');
  if (rv) { const n = [...SIDE.querySelectorAll('details[data-k="sec:reviews"] a[data-ch]')].filter(a => +a.dataset.ch > (seen[a.getAttribute("href")] || base)).length; rv.textContent = n ? n + " new" : ""; }
}
if (SIDE) {
  // opening a page marks it seen, with the time of its last change as the server gave it
  const mine = SIDE.querySelector(`a[data-ch][href="${CSS.escape(decodeURIComponent(location.pathname))}"]`);
  if (mine) { seenBase(); const sn = objGet("nb-seen"); sn[mine.getAttribute("href")] = Math.max(+mine.dataset.ch, +(mine.dataset.pb || 0), sn[mine.getAttribute("href")] || 0); objPut("nb-seen", sn); }
  navMarks();
  SIDE.addEventListener("toggle", e => { const d = e.target; if (!d.matches || !d.matches("details[data-k]")) return; if (d.dataset.prog) { delete d.dataset.prog; return; } const f = objGet("nb-fold"); f[d.dataset.k] = d.open; objPut("nb-fold", f); navMarks(); }, true);
  const cur = SIDE.querySelector(".r.on"); if (cur) cur.scrollIntoView({block: "nearest"});
  const q = $("nav-q"); if (q) q.addEventListener("input", () => navFilter(q.value));
  SIDE.addEventListener("click", e => { const b = e.target.closest("[data-strip]"); if (!b) return; peekSide(true); const t = $(b.dataset.strip); if (b.dataset.strip === "nav-q") t.focus(); else if (t) t.scrollIntoView({block: "start"}); });
  document.addEventListener("click", e => { if (!e.target.closest("#side")) peekSide(false); });
  const hook = new URLSearchParams(location.search).get("filter"); if (hook && q) { q.value = hook; navFilter(hook); }   // ?filter=<text>: the filter as typed (also a test hook)
}
function peekSide(on) { if (SIDE) SIDE.classList.toggle("peek", !!on && (document.body.classList.contains("side-strip") || matchMedia("(max-width: 760px)").matches)); }
function navFilter(text) {
  const q = text.trim().toLowerCase(), full = SIDE.querySelector(".side-full"), dets = [...full.querySelectorAll("details")];
  if (q && !FILTER_WAS) FILTER_WAS = new Map(dets.map(d => [d, d.open]));
  SIDE.classList.toggle("filtering", !!q);
  full.querySelectorAll("[data-hide]").forEach(x => x.removeAttribute("data-hide"));
  if (!q) { if (FILTER_WAS) { FILTER_WAS.forEach((o, d) => { if (d.open !== o) { d.dataset.prog = 1; d.open = o; } }); FILTER_WAS = null; } return; }
  dets.forEach(d => { if (!d.open) { d.dataset.prog = 1; d.open = true; } });
  const hit = el => (el.dataset.t || el.textContent).toLowerCase().includes(q);
  full.querySelectorAll(".r").forEach(r => { if (!hit(r)) r.setAttribute("data-hide", ""); });
  [...full.querySelectorAll("details.lg")].reverse().forEach(d => {   // inner groups first
    const t = d.querySelector(":scope > summary .t"), any = d.querySelector(":scope > .lb > .r:not([data-hide]), :scope > .lb > details:not([data-hide])");
    if (t && hit(t)) d.querySelectorAll(":scope > .lb > .r").forEach(r => r.removeAttribute("data-hide")); else if (!any) d.setAttribute("data-hide", "");
  });
  full.querySelectorAll(".ng").forEach(g => { if (!g.querySelector(".r:not([data-hide]), details:not([data-hide]) > summary")) g.setAttribute("data-hide", ""); else if (!g.querySelector(":scope > .r:not([data-hide]), :scope > details:not([data-hide])")) g.setAttribute("data-hide", ""); });
  full.querySelectorAll(".nav-none").forEach(x => x.setAttribute("data-hide", ""));
}
// ---- the page of a line of inquiry: what the owner decides
const LP = document.querySelector("[data-line]");
if (LP) {
  const post = async (act, body) => { try { return await (await fetch(`/api/line/${LP.dataset.line}/${act}`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body || {})})).json(); } catch (e) { return {error: "The Lab's server did not answer."}; } };
  const tell = (el, d) => { const m = (el.closest(".line-ask, form, td, .cform-f") || LP).querySelector(".form-msg"); if (d.error) { if (m) { m.textContent = d.error; m.classList.add("bad"); } else alert(d.error); return false; } return true; };
  LP.addEventListener("click", async e => {
    const b = e.target.closest("button.la"); if (!b) return; b.disabled = true;
    const d = await post(b.dataset.act, b.dataset.page ? {page: b.dataset.page} : {});
    if (tell(b, d)) location.href = b.dataset.act === "decline" ? "/" : location.pathname; else b.disabled = false;
  });
  LP.addEventListener("submit", async e => { if (!e.target.matches(".line-mv")) return; e.preventDefault(); const f = e.target, d = await post("move", {page: f.elements.page.value, to: f.elements.to.value, also: f.elements.also.checked}); if (tell(f, d)) location.reload(); });
  LP.addEventListener("submit", async e => { if (!e.target.matches(".line-ren")) return; e.preventDefault(); const f = e.target, d = await post("rename", {title: f.elements.title.value, question: f.elements.question.value}); if (tell(f, d)) location.reload(); });
}
// ---- the open items: ask the Chatelaine to look now; on the page of old items, the owner's three choices
async function oiPost(body) { try { return await (await fetch("/api/open-items", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)})).json(); } catch (e) { return {error: "The Lab's server did not answer."}; } }
if ($("oi-look")) $("oi-look").addEventListener("click", async e => { const b = e.currentTarget, m = b.parentNode.querySelector(".form-msg"); b.disabled = true; const d = await oiPost({act: "look"}); m.textContent = d.error || d.note || ""; m.classList.toggle("bad", !!d.error); if (d.error) b.disabled = false; });
document.addEventListener("click", async e => {
  const b = e.target.closest("[data-oi-act]"); if (!b) return; const box = b.closest("[data-oi]"), m = box.querySelector(".form-msg"), act = b.dataset.oiAct;
  const until = act === "keep" ? box.querySelector("input[type=date]").value : null;
  box.querySelectorAll("button").forEach(x => { x.disabled = true; });
  const d = await oiPost({act, id: box.dataset.oi, until});
  if (d.error) { m.textContent = d.error; m.classList.add("bad"); box.querySelectorAll("button").forEach(x => { x.disabled = false; }); return; }
  box.outerHTML = `<p class="oi-done"><span class="pill good">chosen</span> ${act === "now" ? "Sent to the Archmage as a request." : act === "drop" ? "Dropped." : "Kept until " + esc(until) + "."}</p>`;
});

// ---- the page of a check (/text/<id>, /look/<id>): the owner's buttons. "not a problem" asks for one line of why, which becomes a line of the figure guide.
document.addEventListener("click", async e => {
  const b = e.target.closest(".chk-act"); if (!b || !window.NB_CHECK) return; e.preventDefault();
  const C = window.NB_CHECK, act = b.dataset.act, body = {k: b.dataset.k ? +b.dataset.k : undefined}, msg = $("chk-msg");
  if (act === "notproblem") { const i = b.parentNode.querySelector(".look-why"), why = i ? i.value.trim() : "";
    if (!why) { if (i) i.focus(); if (msg) { msg.textContent = "Say in one line why it is not a problem; the line is added to the figure guide and to the Painter's lessons."; msg.className = "form-msg small warn"; } return; } body.why = why; }
  b.disabled = true;
  try { const d = await (await fetch(`/api/check/${C.kind}/${C.id}/${act}`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)})).json();
    if (d.error) { b.disabled = false; if (msg) { msg.textContent = d.error; msg.className = "form-msg small bad"; } } else location.reload(); }
  catch (x) { b.disabled = false; if (msg) msg.textContent = "The Lab's server did not answer."; }
});
