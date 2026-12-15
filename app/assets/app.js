// Bar status (machine dots, background work), the side drawer, the chats, search key. Runs on every page.
const $ = id => document.getElementById(id), esc = s => String(s).replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
// Stored prose in a short line (a note, a reason): escaped, with `code`, **bold** and *italics* shown as the chat shows them; ISO dates as 28.11.2026 outside code and paths.
const euText = s => s.replace(/(^|[^\w/.\\-])(\d{4})-(\d\d)-(\d\d)(?![\w/\\-]|\.\w)/g, (m, a, y, mo, d) => `${a}${+d}.${+mo}.${y}`);
const mdi = s => String(s == null ? "" : s).split(/(`[^`\n]+`)/).map((p, i) => i % 2 ? `<code>${esc(p.slice(1, -1))}</code>`
  : esc(euText(p)).replace(/\*\*(?=\S)(.+?)(?<=\S)\*\*/g, "<b>$1</b>").replace(/(^|[^\w*])\*(?=\S)([^*\n]+?)(?<=\S)\*(?![\w*])/g, "$1<i>$2</i>").replace(/\*\*/g, "")).join("");
// A note the Lab cut at 200 characters before 30.11.2026 ends mid-word: show that it goes on.
const noteOf = n => n.length >= 200 && !/[.!?…]$/.test(n) ? n.replace(/\s+\S*$/, "") + " …" : n;
// Dates as a person reads them (tools/dates.py): 28.11.2026, or 28.11. without the year; with a time 28.11.2026, 15:27.
const euDate = (d, year = true) => `${d.getDate()}.${d.getMonth() + 1}.${year ? d.getFullYear() : ""}`;
const euWhen = (d, year = true) => euDate(d, year) + ", " + d.toTimeString().slice(0, 5);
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

// Keys: "/" and "f" the search of the left panel, "[" the left panel, "]" the chat, "\\" both (reading), Alt+W the size of the drawer (narrow, half, full), Escape: from full back to the size before, else the drawer closes.
addEventListener("keydown", e => {
  const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName) || document.activeElement.isContentEditable;
  if ((e.key === "/" || e.key === "f") && !typing && !e.ctrlKey && !e.altKey && !e.metaKey && $("nav-q")) { e.preventDefault(); openFind(); }
  if (e.altKey && !e.ctrlKey && (e.code === "KeyW" || e.key === "w" || e.key === "W") && OPEN) { e.preventDefault(); stepSize(); }
  if (e.key === "Escape" && document.activeElement === $("nav-q")) { $("nav-q").value = ""; navFilter(""); $("nav-q").blur(); closeFind(); return; }
  if (e.key === "Enter" && document.activeElement === $("nav-q") && $("nav-q").value.trim()) { e.preventDefault(); location.href = "/search?q=" + encodeURIComponent($("nav-q").value.trim()); }
  if (!typing && !e.ctrlKey && !e.altKey && !e.metaKey && !PAGE_CHAT && (e.key === "[" || e.key === "]" || e.key === "\\")) { e.preventDefault(); if (e.key === "[") toggleSide(); else if (e.key === "]") showChat(!OPEN); else reading(); return; }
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
const shortName = c => c.name.replace(/^The /, ""), isAdvisor = id => !!(CAST[id] && CAST[id].tier === "advisor"), isTalker = id => isAdvisor(id) || (id === "writer" && !!CAST.writer);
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
    <div class="muted small">${esc(w.where || "")}${w.since ? " · " + esc(w.since) : ""}${w.note ? " · " + mdi(noteOf(w.note)) : ""}</div>${sentWords(w) ? `<div class="why">${mdi(sentWords(w))}</div>` : ""}
    ${(w.flags || []).length ? `<div class="flags">${w.flags.map(f => `<span class="pill warn">${esc(f)}</span>`).join(" ")}</div>` : ""}</li>`;
}
function workDetail() {
  const {live, done, idle} = workItems(), nflag = done.filter(w => (w.flags || []).length).length;
  return `<h3>Working now</h3>${live.length ? `<ul class="work">${live.map(item).join("")}</ul>` : '<p class="muted">Nothing is working in the background.</p>'}
    <h3>Finished today</h3>${nflag ? `<p class="muted small">${nflag} job${nflag > 1 ? "s" : ""} asked for much more than ${nflag > 1 ? "they" : "it"} used.</p>` : ""}
    ${done.length ? `<ul class="work">${done.map(item).join("")}</ul>` : '<p class="muted">Nothing has finished today.</p>'}
    ${idle.length ? `<details><summary>${idle.length} of my processes are idle</summary><ul class="work">${idle.map(item).join("")}</ul></details>` : ""}`;
}
// ---- the owl: questions answered by the model of her settings (Claude or Codex, by her family in cast.json). The conversation lives in this browser tab only and is not saved.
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
    return li(r.k === "started" ? "started" : "sent", face, `${esc(name)}${what ? ": " + esc(what) : ""} ${pills}${r.doing ? `<span class="why">${mdi(r.doing)}</span>` : ""}${r.reason ? `<span class="why">${mdi(r.reason)}</span>` : ""}<span class="why">${traceWhy(r)}${r.link ? ` · <a href="${esc(r.link)}">report</a>` : ""}</span>`);
  }
  if (r.k === "ran") return li("ran", ico("›"), mono(r.what || ""));
  if (r.k === "job") return li("job", ico("⇢"), r.what === "continue" ? `Sent job ${esc(r.desc || "?")} back to its Hand with a follow-up` : `Handed a job to the Lab: ${esc(r.desc || "")}<span class="why">it runs on its own; he is woken when it ends</span>`);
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
function traceLive() {   // the step he is on, for how long, and how long the turn has run
  const rows = ARCH.trace || [], at = ARCH.activity_t || ARCH.since, long = Date.now() / 1000 - at > 20;
  const now = `<li><span class="k">now</span><span class="ico"><i class="ring on"></i></span><span class="t">${esc(ARCH.activity || "Thinking")}${long ? ` · for <span data-since="${at}">${mins(at)}</span>` : ""} · turn <span id="arch-since" data-since="${ARCH.since}">${mins(ARCH.since)}</span></span></li>`;
  return `<details class="trace live" data-tk="live"${LIVE_SHUT ? "" : " open"}><summary><i class="ring on"></i> ${rows.length ? traceSum(rows) : "working"}</summary><ul class="steps">${rows.map(r => traceRow(r)).join("")}${now}</ul></details>`;
}
document.addEventListener("toggle", e => { const d = e.target; if (!d.matches || !d.matches("details.trace")) return; if (d.dataset.tk === "live") LIVE_SHUT = !d.open; else d.open ? TRACE_OPEN.add(d.dataset.tk) : TRACE_OPEN.delete(d.dataset.tk); }, true);
// The jobs he handed to the Lab (tools/send.py), one line each under the conversation: name, how long, the step it is on.
const JOB_SURE = new Set();
function jobsHtml() {
  const J = ARCH.jobs || []; if (!J.length) return "";
  return `<div class="jobs-h">${J.length === 1 ? "A job he sent is running" : plural(J.length, "job") + " he sent"} · he is woken when ${J.length === 1 ? "it ends" : "each ends"}</div>` + J.map(j => {
    const run = j.status === "running", face = pic(faceOf({who: "worker", task: j.task}), 24, 'alt=""');
    const st = run ? `running <span data-since="${j.started}">${mins(j.started)}</span>` : `waiting to start · <span data-since="${j.queued}">${mins(j.queued)}</span>`;
    const step = j.stopping ? "stopping…" : run && j.step ? `${esc(j.step)}${j.step_t ? ` · <span data-since="${j.step_t}">${mins(j.step_t)}</span>` : ""}` : "";
    return `<div class="job" data-job="${esc(j.id)}">${face}<div class="job-t"><b>${esc(j.name || j.id)}</b> <span class="muted">${st}</span>${step ? `<div class="job-s"><i class="ring on"></i> ${step}</div>` : ""}</div>`
      + (j.stopping ? "" : `<button type="button" class="quiet job-stop" data-stop="${esc(j.id)}" title="Stop this job; the Archmage is told that you stopped it">${JOB_SURE.has(j.id) ? "Stop it? Press again" : "Stop"}</button>`) + `</div>`; }).join("");
}
function sinceTick(root) { (root || document).querySelectorAll("[data-since]").forEach(x => { x.textContent = mins(+x.dataset.since); }); }
// Your message, written by the app when you clicked "Have it finished" on the list of what needs you.
const finishQ = m => `<div class="owl-q by-button"><div class="why"><span class="corner btn" title="Written by the app from the item you clicked">✓</span> Sent by your click on <b>Have it finished</b></div>${esc(m.headline || "")}<details class="rule-text"><summary>The message</summary>${esc(m.text)}</details></div>`;
function archLog() {
  const l = $("arch-log"); if (!l || !ARCH) return;
  const jb = $("arch-jobs"); if (jb) { const js = JSON.stringify((ARCH.jobs || []).map(j => [j.id, j.status, j.step, j.step_t, j.stopping, j.task, JOB_SURE.has(j.id)])); if (jb.dataset.n !== js) { jb.dataset.n = js; jb.innerHTML = jobsHtml(); jb.hidden = !(ARCH.jobs || []).length; } }
  const atEnd = l.scrollHeight - l.scrollTop - l.clientHeight < 60, n = l.dataset.n, sig = ARCH.chat.length + "|" + ARCH.busy + "|" + ARCH.activity + "|" + ARCH.activity_t + "|" + (ARCH.partial || "").length + "|" + JSON.stringify(ARCH.trace || []) + "|" + JSON.stringify(ARCH.waiting || []);
  sinceTick(jb);
  if (n === sig) { sinceTick(l); return; }
  l.dataset.n = sig;
  const last = ARCH.chat.length - 1, tk = (m, i) => m.turn || "m" + i;
  if (TRACE_ASK && !ARCH.busy && last >= 0 && !l.dataset.asked) { l.dataset.asked = 1; TRACE_OPEN.add(tk(ARCH.chat[last], last)); }
  l.innerHTML = (ARCH.chat.length ? "" : `<p class="muted small">The Archmage is the main agent. He can read and change the project, run commands, use the machines and start the reviewers. Nobody approves his steps here; he works in the permission mode set on <a href="/cast/main#settings">his page</a>. This conversation is kept and continues until you press New conversation. He does not know what was said in the terminal.</p>`)
    + ARCH.chat.map((m, i) => m.role === "you" ? (m.rule ? `<div class="owl-q by-rule"><div class="why"><span class="corner rule">§</span> Started by a rule, not written by you: <b>${esc(m.rule)}</b></div>${m.headline ? `${esc(m.headline)}<details class="rule-text"><summary>What the Lab told him</summary>${esc(m.text)}</details>` : esc(m.text)}</div>` : m.via === "finish" ? finishQ(m) : `<div class="owl-q">${esc(m.text)}</div>`) : `<div class="owl-a${m.error ? " err" : ""}">${pic(CAST.main ? CAST.main.img : "archmage", 30)}<div><div class="prose">${m.html || esc(m.text)}</div>${traceHtml(m.trace, tk(m, i), TRACE_OPEN.has(tk(m, i)))}</div></div>`).join("")
    + (ARCH.busy ? `<div class="owl-a">${pic(CAST.main ? CAST.main.img : "archmage", 30)}<div>${ARCH.partial ? `<div class="prose muted">${ARCH.partial}</div>` : ""}${traceLive()}</div></div>` : "")
    + (ARCH.waiting || []).map(w => `<div class="owl-q waiting"><div class="why"><span class="pill warn">waiting</span> delivered when he ends ${ARCH.busy ? "this turn" : "what he is doing"} <button type="button" class="quiet" data-unwait="${esc(w.id || "")}" title="Take this message back; it has not been delivered">Remove</button></div>${w.via === "finish" ? `${esc(w.headline || "")}<details class="rule-text"><summary>The message</summary>${esc(w.text)}</details>` : esc(w.text)}</div>`).join("");
  if (atEnd || ARCH.busy) l.scrollTop = l.scrollHeight;
  if (window.renderMathInElement) renderMathInElement(l, {delimiters: [{left: "\\(", right: "\\)", display: false}, {left: "\\[", right: "\\]", display: true}]});
  if ($("arch-stop")) $("arch-stop").hidden = !ARCH.busy;   // the input is never locked: a message written during a turn waits and is delivered after it
  if ($("arch-in")) $("arch-in").placeholder = ARCH.busy ? "He is working; what you write now waits and is delivered when he is done…" : "Tell the Archmage what to do, or ask him…";
}
async function archLoad() { try { ARCH = await (await fetch("/api/archmage")).json(); archLog(); } catch (e) {} clearTimeout(ARCH_T); if (OPEN === "archmage") ARCH_T = setTimeout(archLoad, ARCH && (ARCH.busy || (ARCH.jobs || []).length || (ARCH.waiting || []).length) ? 2000 : 8000); }
async function archPost(url, body) { try { const d = await (await fetch(url, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body || {})})).json(); if (d.error) { ARCH.chat.push({role: "archmage", text: d.error, error: true}); archLog(); } } catch (e) {} archLoad(); }
function archSend() { const t = $("arch-in"), text = t.value.trim(); if (!text) return; t.value = "";
  if (ARCH && (ARCH.busy || (ARCH.waiting || []).length)) { ARCH.waiting = (ARCH.waiting || []).concat([{text}]); archLog(); }
  else if (ARCH) { ARCH.chat.push({role: "you", text}); ARCH.busy = true; ARCH.since = ARCH.activity_t = Date.now() / 1000; ARCH.activity = ""; ARCH.partial = ""; archLog(); }
  archPost("/api/archmage", {text}); }
function archBuild() {
  $("drawer-t").textContent = "The Archmage";
  $("drawer-b").innerHTML = `<div class="owl"><div id="arch-log" class="owl-log"></div>
    <div id="arch-jobs" class="arch-jobs" hidden></div>
    <form id="arch-form"><textarea id="arch-in" rows="3" placeholder="Tell the Archmage what to do, or ask him…"></textarea><div class="owl-f"><button type="button" id="arch-new">New conversation</button><span><button type="button" id="arch-stop" hidden>Stop</button> <button type="submit" id="arch-send">Send</button></span></div></form></div>`;
  $("arch-form").addEventListener("submit", e => { e.preventDefault(); archSend(); });
  $("arch-in").addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); archSend(); } });
  $("arch-stop").addEventListener("click", () => archPost("/api/archmage/stop"));
  $("arch-log").addEventListener("click", e => { const b = e.target.closest("[data-unwait]"); if (b) { b.disabled = true; archPost("/api/archmage/unwait", {id: b.dataset.unwait}); } });
  $("arch-jobs").addEventListener("click", e => { const b = e.target.closest("[data-stop]"); if (!b) return; const id = b.dataset.stop;
    if (!JOB_SURE.has(id)) { JOB_SURE.add(id); archLog(); setTimeout(() => { JOB_SURE.delete(id); archLog(); }, 4000); return; }
    JOB_SURE.delete(id); b.disabled = true; archPost(`/api/jobs/${id}/stop`); });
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
const dayOf = t => { const d = new Date(t * 1000), n = new Date(); return d.toDateString() === n.toDateString() ? d.toTimeString().slice(0, 5) : euDate(d, d.getFullYear() !== n.getFullYear()); };
function advListHtml(id) {
  const a = advSt(id), L = a.list, c = CAST[id]; if (!L) return '<p class="muted">Loading…</p>';
  const row = t => `<li><button type="button" class="th" data-thread="${esc(t.id)}"><b>${esc(t.title)}</b><span class="muted small">${t.busy ? '<i class="ring on"></i> working · ' : ""}${dayOf(t.updated)} · ${plural(t.n, "message")}</span></button></li>`;
  const live = L.threads.filter(t => !t.archived), old = L.threads.filter(t => t.archived);
  return `<form id="adv-new" class="adv-new"><input type="text" id="adv-new-in" placeholder="Topic of a new thread" autocomplete="off"><button type="submit">New thread</button></form>
    ${L.discuss.length ? `<h3>${plural(L.discuss.length, "thing")} to discuss</h3><ul class="adv-disc">${L.discuss.map(i => `<li><button type="button" class="th" data-discuss="${esc(i.id)}"><b>${esc(i.title)}</b><span class="muted small">${esc(i.when)}${i.page ? " · " + esc(i.page) : ""}</span></button></li>`).join("")}</ul>` : ""}
    <h3>Threads</h3>${live.length ? `<ul class="adv-threads">${live.map(row).join("")}</ul>` : `<p class="muted small">No thread yet. Name a topic above, or select a passage on a page and choose ${esc(c.name.replace(/^T/, "t"))} under it.</p>`}
    ${old.length ? `<details><summary>${plural(old.length, "archived thread")}</summary><ul class="adv-threads">${old.map(row).join("")}</ul></details>` : ""}
    <p class="muted small adv-foot"><a href="/cast/${id}">${esc(c.name)}'s page</a>: questions others asked, lessons, instruction, settings.</p>`;
}
function advLog(id) {
  const a = advSt(id), T = a.thread, l = $("adv-log"), c = CAST[id]; if (!l || !T) return;
  const sig = T.chat.length + "|" + T.busy + "|" + T.activity + "|" + (T.partial || "").length + "|" + JSON.stringify(T.trace || []) + "|" + l.querySelectorAll(".prop .pill.good").length + "|" + T.title + "|" + T.chat.map(m => (m.html || "").length).join(",");
  if (l.dataset.n === sig) { const w = $("arch-since"); if (w && T.busy) w.textContent = mins(T.since); return; }
  const atEnd = l.scrollHeight - l.scrollTop - l.clientHeight < 60; l.dataset.n = sig;
  const face = pic(c.img, 30), tk = (m, i) => T.id + ":" + (m.turn || i);
  const live = () => { const rows = T.trace || [], now = `<li><span class="k">now</span><span class="ico"><i class="ring on"></i></span><span class="t">${esc(T.activity || "Thinking")} · <span id="arch-since">${mins(T.since)}</span></span></li>`;
    return `<details class="trace live" data-tk="live"${LIVE_SHUT ? "" : " open"}><summary><i class="ring on"></i> ${rows.length ? traceSum(rows) : "working"}</summary><ul class="steps">${rows.map(r => traceRow(r, id)).join("")}${now}</ul></details>`; };
  l.innerHTML = (T.chat.length ? "" : `<p class="muted small">${id === "writer" ? "The Writer explains in plain words what this page says and what was done. Tell him which passage is unclear and he proposes a rewording: the old and the new text side by side. He reads the project and changes nothing; only your click on “Place on the page” puts a rewording on the page, and it can be undone."
      : id === "skeptic" ? "The Duelist takes one conclusion and the page it stands on, and looks for the cheapest explanation that would make it wrong. She reads the project and changes nothing. For a rival that no data has tested she names the smallest run that would settle it; it is listed on <a href=\"/proposals\">Proposals</a> and becomes an experiment only through a page, the Judge and your approval."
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
    <form id="adv-form"><textarea id="adv-in" rows="3" placeholder="${id === "writer" ? "Ask what the page says, or name a passage that is unclear…" : id === "skeptic" ? "A conclusion to test, or a question about one…" : id === "proof" ? "Ask about a formula, a symbol, a derivation…" : "Ask what is known, what a work says, whether an idea is new…"}"></textarea><div class="owl-f"><span></span><span><button type="button" id="adv-stop" hidden>Stop</button> <button type="submit" id="adv-send">Send</button></span></div></form></div>`;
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
  const th = e.target.closest("[data-thread]"), di = e.target.closest("[data-discuss]"), ad = e.target.closest("button.adopt"), rw = e.target.closest("button.rw-b");
  if (rw) { rw.disabled = true; const d = await advPost(id, rw.dataset.rw, {thread: advSt(id).tid, msg: +rw.dataset.msg, k: +rw.dataset.k}), m = rw.parentNode.querySelector(".form-msg");
    if (d.error && m) { m.textContent = d.error; m.classList.add("bad"); }
    rw.disabled = false; const l = $("adv-log"); if (l) l.dataset.n = ""; if (!d.error || d.why) advLoad(id); return; }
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
// at the top of a content page: a thread with the Writer about that page (the newest open one, or a new one)
document.addEventListener("click", async e => {
  const b = e.target.closest("button.talk-writer"); if (!b) return; e.preventDefault(); const page = b.dataset.writerPage;
  let L = null; try { L = await (await fetch("/api/advisor/writer")).json(); } catch (x) {}
  const t = L && (L.threads || []).find(t => t.page === page && !t.archived);
  if (t) return advOpen("writer", t.id);
  const d = await advPost("writer", "new", {page, title: "About: " + (b.dataset.title || page)}); if (d.thread) advOpen("writer", d.thread);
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
  SIZES.forEach(x => b.classList.toggle("dw-" + x, s === x)); b.classList.toggle("side-strip", !!s && s !== "narrow" && !PAGE_CHAT && !sideClosed());
  const sb = $("drawer-size"); if (sb) { const nx = s ? SIZES[(SIZES.indexOf(s) + 1) % SIZES.length] : "half"; sb.hidden = !!PAGE_CHAT; sb.innerHTML = `${SIZE_WORDS[nx]}<kbd>Alt W</kbd>`; sb.title = `Size: ${s || "narrow"}. Press for ${nx} (Alt+W steps through narrow, half and full; Escape leaves full).`; }
  const tb = $("drawer-tab"), u = chatUrl(OPEN); if (tb) { tb.hidden = !u || !!PAGE_CHAT; if (u) tb.href = u; }
  if ($("drawer-x")) $("drawer-x").hidden = !!PAGE_CHAT;
}
function openDrawer(what) {
  if (PAGE_CHAT && what !== PAGE_CHAT) { if (what) window.open(chatUrl(what) || "/#" + encodeURIComponent(what), "_blank"); return; }   // the chat of this page stays; another opens in its own tab
  const prev = OPEN; let back = false;
  OPEN = what === OPEN ? null : what;
  if (!OPEN) { if (prev) { KEPT = prev; KEPT_SCROLL = [...$("drawer").querySelectorAll("*")].concat($("drawer")).filter(x => x.scrollTop).map(x => [x, x.scrollTop]); if ($("drawer").contains(document.activeElement)) KEPT_SCROLL.focus = document.activeElement; } }   // hidden, not emptied: shown again as it was
  else { back = OPEN === KEPT && !!$("drawer-b").firstChild; KEPT = null;
    if (!back && (!OPEN.startsWith("adv:") || !document.querySelector(`[data-adv-panel="${OPEN.slice(4)}"]`))) $("drawer-b").innerHTML = ""; }   // each drawer builds its own content
  $("drawer").hidden = !OPEN; document.body.classList.toggle("drawer-open", !!OPEN);
  document.querySelectorAll(".bar [data-open]").forEach(b => b.classList.toggle("on", b.dataset.open === OPEN));
  if (!PAGE_CHAT) objPut("nb-chat", {open: OPEN, last: OPEN || prev || objGet("nb-chat").last || null});
  if (!OPEN && KEPT_SCROLL && KEPT_SCROLL.focus && $("chat-handle")) $("chat-handle").focus({preventScroll: true});   // the focus does not stay in a hidden drawer
  applySize(); renderDrawer();
  if (back) { const k = KEPT_SCROLL || []; k.forEach(([x, t]) => { x.scrollTop = t; }); if (k.focus && document.contains(k.focus)) k.focus.focus({preventScroll: true}); KEPT_SCROLL = null;
    if (OPEN === "archmage") archLoad(); else if (advOf()) advLoad(advOf()); }
}
// ---- reading: the left panel and the chat each hide and show with one toggle (and the keys [ and ]); "\\" hides both and
// brings back what was open. Remembered in this browser: nb-side (open or closed), nb-chat (the drawer open, the last one).
let KEPT = null, KEPT_SCROLL = null;   // the drawer last hidden, kept as it was (a half-typed message, the place in the thread)
const sideClosed = () => document.documentElement.getAttribute("data-side") === "closed";
const wideScreen = () => !matchMedia("(max-width: 760px)").matches;
function togAnim() { const d = document.documentElement; d.classList.add("tog-anim"); clearTimeout(togAnim.t); togAnim.t = setTimeout(() => d.classList.remove("tog-anim"), 260); }
function sideMarks() { const c = sideClosed(); document.querySelectorAll("[data-side-tog]").forEach(b => { b.title = c ? "Show the panel ([)" : "Hide the panel ([)"; b.setAttribute("aria-label", c ? "Show the panel" : "Hide the panel"); b.setAttribute("aria-expanded", c ? "false" : "true"); }); }
function setSide(open) {
  const side = $("side"); if (!side || PAGE_CHAT || open === !sideClosed()) return;
  const inside = side.contains(document.activeElement);
  togAnim(); side.classList.remove("peek");
  if (open) document.documentElement.removeAttribute("data-side"); else document.documentElement.setAttribute("data-side", "closed");
  try { localStorage.setItem("nb-side", open ? "open" : "closed"); } catch (e) {}
  sideMarks(); applySize();
  if (!open && inside) { const t = side.querySelector(".strip-i [data-side-tog]"); if (t) t.focus({preventScroll: true}); }
}
function toggleSide() { if (wideScreen()) setSide(sideClosed()); }
const drawerOk = k => !!k && (k.startsWith("adv:") ? isTalker(k.slice(4)) : k.startsWith("m:") ? !!mOf(k) : ["work", "owl", "archmage", "news", "needs"].includes(k));
function showChat(on) {
  if (PAGE_CHAT || on === !!OPEN) return;
  togAnim();
  if (!on) return openDrawer(null);
  const last = KEPT || objGet("nb-chat").last; openDrawer(drawerOk(last) ? last : "archmage");
}
function reading() {
  const s = wideScreen() && !sideClosed() && !!$("side"), c = !!OPEN;
  if (s || c) { objPut("nb-read", {side: s, chat: c}); if (s) setSide(false); if (c) showChat(false); }
  else { const w = objGet("nb-read"), side = w.side !== false, chat = !!w.chat; if (side) setSide(true); if (chat) showChat(true); }
}
document.addEventListener("click", e => { if (e.target.closest("[data-side-tog]")) { e.preventDefault(); setSide(sideClosed()); } });
if ($("chat-handle")) $("chat-handle").addEventListener("click", () => showChat(true));
sideMarks();
// ---- the party bar: who needs you, who is working, when the next job ends, news, the Archmage, the owl
const hms = s => { if (!s) return 0; let d = 0; if (s.includes("-")) { d = +s.split("-")[0]; s = s.split("-")[1]; } const p = s.split(":").map(Number); while (p.length < 3) p.unshift(0); return d * 86400 + p[0] * 3600 + p[1] * 60 + p[2]; };
const span = s => s < 90 ? Math.max(1, Math.round(s)) + " s" : s < 5400 ? Math.round(s / 60) + " min" : (s / 3600).toFixed(1) + " h";
const store = (k, v) => { try { if (v === undefined) return JSON.parse(localStorage.getItem(k) || "[]"); localStorage.setItem(k, JSON.stringify(v.slice(-200))); } catch (e) { return []; } };
// What needs you: the server's list (waiting items, failed runs, what the Herald marked), and failed jobs on a cluster.
// Each item can be dismissed from the list; one that did not finish can also be handed to the Archmage ("Have it finished"),
// which takes it off the list too. Items older than a day are folded there and not counted on the marker.
function needs() {
  const handed = new Set((S.handed || []).map(h => h.key)), ack = store("nb-ack").concat([...handed]), out = (S.needs || []).map(x => Object.assign({why: x.title ? x.title + (x.what ? ": " + x.what : "") : x.what}, x));
  for (const m of slurms()) for (const j of S.hosts[m.name].done) { const key = "job|" + m.name + "|" + j.id;
    if (!/completed|cancel/.test(j.state) && !ack.includes(key)) out.push({who: "herald", title: `${j.name} on ${m.label}`, what: j.state.replace(/_/g, " "), why: `${j.name} on ${m.label}: ${j.state.replace(/_/g, " ")}`, level: "bad", open: "work", key, local: true, t: S.now, job: {name: j.name, state: j.state}}); }
  return out.sort((x, y) => (x.old ? 1 : 0) - (y.old ? 1 : 0) || (x.level === "bad" ? 0 : 1) - (y.level === "bad" ? 0 : 1) || (y.t || 0) - (x.t || 0));
}
const whenWords = t => { if (!t) return ""; const d = new Date(t * 1000), n = new Date(); return d.toDateString() === n.toDateString() ? "today " + d.toTimeString().slice(0, 5) : euWhen(d, d.getFullYear() !== n.getFullYear()); };
const leadsTo = x => x.open && x.open.startsWith("page:") ? `<a href="${esc(x.open.slice(5))}">${esc(x.open.slice(5).replace(/^\//, ""))}</a>` : x.open === "news" ? '<a href="#" data-goto="news">the Herald\'s news</a>' : x.open === "archmage" ? '<a href="#" data-goto="archmage">the Archmage</a>' : '<a href="#" data-goto="work">background work</a>';
function needsDetail() {
  const nd = needs(), fresh = nd.filter(x => !x.old), old = nd.filter(x => x.old);
  const row = x => { const c = CAST[x.who] || CAST.herald; return `<li data-need-key="${esc(x.key || "")}"><span class="face">${pic(c.img, 36)}</span><div class="w-h"><b>${x.open && x.open.startsWith("page:") ? `<a href="${esc(x.open.slice(5))}">${esc(x.title || c.name)}</a>` : esc(x.title || c.name)}</b><span class="pill ${x.level === "bad" ? "bad" : "warn"}">${x.level === "bad" ? "did not finish" : "waits for you"}</span></div>
    <div class="small">${esc(x.what || "")}</div><div class="muted small">${esc(c.name)} · ${esc(whenWords(x.t))} · ${x.open && x.open.startsWith("page:") ? `<a class="nd-go" href="${esc(x.open.slice(5))}">Open the report →</a>` : "leads to " + leadsTo(x)}${x.key ? ` · <button type="button" class="quiet nd-x" data-dismiss="${esc(x.key)}"${x.local ? ' data-local="1"' : ""}>Dismiss</button>` : ""}${x.key && x.level === "bad" ? ` <button type="button" class="nd-fin" data-finish="${esc(x.key)}" title="Send this to the Archmage as your message: he finds what was left undone and has it completed">Have it finished</button>` : ""}</div></li>`; };
  const hd = S.handed || [], hrow = h => { const c = CAST[h.who] || CAST.herald; return `<li><span class="face">${pic(c.img, 28)}</span><div class="w-h"><b>${esc(h.title || c.name)}</b><span class="pill mid">handed ${esc(new Date(h.handed * 1000).toTimeString().slice(0, 5))}</span></div><div class="muted small">${esc(c.name)} · ${esc(h.what || "")}</div></li>`; };
  return (fresh.length ? `<ul class="work">${fresh.map(row).join("")}</ul>` : '<p class="muted">Nothing new waits for you.</p>')
    + (old.length ? `<details><summary>${plural(old.length, "item")} older than a day</summary><ul class="work">${old.map(row).join("")}</ul></details>` : "")
    + (hd.length ? `<details class="nd-handed"${ND_HANDED_OPEN ? " open" : ""}><summary>Handed to the Archmage <span class="muted small">(${hd.length} today, latest ${esc(new Date(hd[0].handed * 1000).toTimeString().slice(0, 5))})</span></summary><ul class="work">${hd.map(hrow).join("")}</ul></details>` : "")
    + '<p class="muted small">Dismiss only takes an item off this list; Have it finished sends it to the Archmage as your message, to find what was left undone and finish it.</p>';
}
document.addEventListener("click", async e => {
  const b = e.target.closest("[data-dismiss]"); if (!b) return; e.preventDefault(); b.disabled = true;
  if (b.dataset.local) store("nb-ack", store("nb-ack").concat([b.dataset.dismiss]));
  else { try { const d = await (await fetch("/api/needs/dismiss", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({key: b.dataset.dismiss})})).json(); if (d.error) { alert(d.error); b.disabled = false; return; } } catch (err) { b.disabled = false; return; } }
  if (S) S.needs = (S.needs || []).filter(x => x.key !== b.dataset.dismiss); render();
});
let ND_HANDED_OPEN = false;   // the folded group "Handed to the Archmage" stays as the owner left it when the list is drawn again
document.addEventListener("toggle", e => { if (e.target.matches && e.target.matches("details.nd-handed")) ND_HANDED_OPEN = e.target.open; }, true);
document.addEventListener("click", async e => {   // "Have it finished": the item goes to the Archmage as the owner's message and leaves the list
  const b = e.target.closest("[data-finish]"); if (!b) return; e.preventDefault(); if (b.disabled) return; b.disabled = true; b.textContent = "Sending…";
  const it = needs().find(x => x.key === b.dataset.finish);
  try { const d = await (await fetch("/api/needs/finish", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(Object.assign({key: b.dataset.finish}, it && it.job ? {job: it.job} : {}))})).json();
    if (d.error) { alert(d.error); b.textContent = "Have it finished"; b.disabled = false; return; }
    if (S) { S.needs = (S.needs || []).filter(x => x.key !== b.dataset.finish); S.handed = [{key: b.dataset.finish, handed: Date.now() / 1000, title: it ? it.title : "", who: it ? it.who : "herald", what: it ? it.what : ""}].concat(S.handed || []); }
    render(); if (typeof archLoad === "function") archLoad();
  } catch (err) { b.textContent = "Have it finished"; b.disabled = false; }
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
else try { const h = decodeURIComponent(location.hash.slice(1)), qs0 = new URLSearchParams(location.search), saved = qs0.has("shot") || qs0.get("chat") === "closed" ? null : objGet("nb-chat").open || null;
  const av = /^adv:([a-z]+)(?::([a-z0-9]+))?$/.exec(h); if (av && isTalker(av[1]) && av[2]) advSt(av[1]).tid = av[2];
  const d = av && isTalker(av[1]) ? "adv:" + av[1] : ["work", "owl", "archmage", "news", "needs"].includes(h) ? h : machines().some(m => m.name === h) ? mKey(h) : (saved && saved.startsWith("m:") && !mOf(saved) ? null : saved && saved.startsWith("adv:") && !isTalker(saved.slice(4)) ? null : saved);
  const qz = new URLSearchParams(location.search).get("size");   // ?size=narrow|half|full with a drawer in the address: the size it opens at (the Painter's pictures of the drawers use it)
  if (d && SIZES.includes(qz)) { const z = objGet("nb-size"); z[sizeKey(d)] = qz; objPut("nb-size", z); }
  if (d) openDrawer(d); } catch (e) {}
if (new URLSearchParams(location.search).has("shot")) addEventListener("load", () => setTimeout(() => { document.body.dataset.shotH = Math.max(document.documentElement.scrollHeight, document.body.scrollHeight); }, 300));   // the height of the page, for the Painter's picture
load(false);
document.addEventListener("click", e => { const f = e.target.closest(".face[data-say]"); if (!f || !S) return; const w = inbox().concat(S.agents || []).find(a => sayKey(a) === f.dataset.say); if (w) { SAYING = null; say(w); } });
// ---- the character pages (/cast and /cast/<id>): what each is doing now, verdicts, lessons, instruction, settings, summon
function castNow() {
  const N = S && S.cast_now; if (!N) return;
  document.querySelectorAll("[data-now]").forEach(el => { const it = N[el.dataset.now] || []; el.textContent = it.length ? it.map(i => i.what + ", for " + mins(i.since)).join("; ") : "idle";
    const cn = el.closest(".cc-now"); if (cn && cn.dataset.busy !== (it.length ? "1" : "0")) { cn.dataset.busy = it.length ? "1" : "0"; const m = cn.nextElementSibling; if (m) m.textContent = (it.length ? "" : "idle · ") + m.textContent.replace(/^idle · /, ""); } });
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
// ---- an experiment page, "Steps and reviews": a tag (or the note of a stage) opens its finding under the block, one at
// a time, and closes it on a second click; ?review=<key> opens one on load (numbers-traced, time, ...)
document.querySelectorAll(".sr").forEach(sr => {
  const show = k => {
    sr.querySelectorAll("button[data-k]").forEach(b => b.setAttribute("aria-expanded", b.dataset.k === k ? "true" : "false"));
    sr.querySelectorAll(".sr-f").forEach(f => { f.hidden = f.dataset.k !== k; });
  };
  sr.addEventListener("click", e => {
    const go = e.target.closest(".sr-go button");
    if (go) {   // the owner sends a reviewer on this page: the Summon of the character (the Archmage sends it)
      const m = go.parentNode.querySelector(".form-msg"); go.disabled = true; m.textContent = "Sending…";
      fetch(`/api/cast/${go.dataset.who}/summon`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({text: go.dataset.text})})
        .then(r => r.json()).then(r => { m.textContent = r.error || "Sent to the Archmage; he sends the reviewer."; if (r.error) go.disabled = false; })
        .catch(() => { m.textContent = "The Lab's server did not answer."; go.disabled = false; });
      return;
    }
    const b = e.target.closest("button[data-k]");
    if (b) return show(b.getAttribute("aria-expanded") === "true" ? "" : b.dataset.k);
    const a = e.target.closest('a[href="#run-record"]'), rr = $("run-record");
    if (a && rr) rr.open = true;
  });
  let q = null; try { q = new URLSearchParams(location.search).get("review"); } catch (e) {}
  if (q && [...sr.querySelectorAll(".sr-f")].some(f => f.dataset.k === q)) show(q);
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
// ---- the left panel: the one search, the tabs, folds remembered in this browser, the marks of what you have not seen, the strip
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
}
if (SIDE) {
  // opening a page marks it seen, with the time of its last change as the server gave it
  const mine = SIDE.querySelector(`a[data-ch][href="${CSS.escape(decodeURIComponent(location.pathname))}"]`);
  if (mine) { seenBase(); const sn = objGet("nb-seen"); sn[mine.getAttribute("href")] = Math.max(+mine.dataset.ch, +(mine.dataset.pb || 0), sn[mine.getAttribute("href")] || 0); objPut("nb-seen", sn); }
  navMarks();
  SIDE.addEventListener("toggle", e => { const d = e.target; if (!d.matches || !d.matches("details[data-k]")) return; if (d.dataset.prog) { delete d.dataset.prog; return; } const f = objGet("nb-fold"); f[d.dataset.k] = d.open; objPut("nb-fold", f); navMarks(); }, true);
  const showCur = () => { const vis = sel => [...SIDE.querySelectorAll(sel)].find(x => x.offsetParent), c = vis(".r.on") || vis(".side-full .tab-on details[data-cur] > summary"); if (c) c.scrollIntoView({block: "nearest"}); };   // the current page's row in the tab shown
  showCur();
  const q = $("nav-q"); if (q) q.addEventListener("input", () => navFilter(q.value));
  // the tabs of the sections: a click, or the arrow keys, Home and End in the row; a chosen tab ends a search
  SIDE.addEventListener("click", e => { const b = e.target.closest("[data-tab]"); if (b && window.nbTab) { if (SIDE.classList.contains("filtering")) closeFind(); window.nbTab(b.dataset.tab, true); showCur(); } });
  SIDE.addEventListener("keydown", e => {
    const b = e.target.closest("[data-tab]"); if (!b || !window.nbTab) return;
    const all = [...SIDE.querySelectorAll(".pv-tabs [data-tab]")], i = all.indexOf(b);
    const j = {ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: all.length - 1}[e.key]; if (j === undefined) return;
    e.preventDefault(); const t = all[(j + all.length) % all.length]; window.nbTab(t.dataset.tab, true); t.focus(); showCur();
  });
  SIDE.addEventListener("click", e => { const b = e.target.closest("[data-strip]"); if (!b) return; if (sideClosed() && wideScreen()) setSide(true); else peekSide(true); const t = $(b.dataset.strip); if (t && t.dataset.sec && window.nbTab) window.nbTab(t.dataset.sec, true); if (b.dataset.strip === "nav-q") openFind(); else if (t) t.scrollIntoView({block: "start"}); });
  document.addEventListener("click", e => { if (!e.target.closest("#side")) peekSide(false); });
  const hook = new URLSearchParams(location.search).get("filter"); if (hook && q) { q.value = hook; navFilter(hook); }   // ?filter=<text>: the filter as typed (also a test hook)
  const find = new URLSearchParams(location.search).get("find"); if (find !== null && q) { openFind(); q.value = find; navFilter(find); }   // ?find=<text>: the search opened and typed into (also a test hook)
}
function peekSide(on) { if (SIDE) SIDE.classList.toggle("peek", !!on && (document.body.classList.contains("side-strip") || sideClosed() || matchMedia("(max-width: 760px)").matches)); }
// the one search: opened by the keys / and f and by the magnifier of the strip; Escape or a chosen tab clears it
function openFind() { if (!SIDE || !$("nav-q")) return; peekSide(true); $("nav-q").focus(); }
function closeFind() { if ($("nav-q") && $("nav-q").value) { $("nav-q").value = ""; navFilter(""); } }
// the last row of the results: the same words searched inside every page
function findAll(text) {
  const a = $("nav-all"); if (!a) return; const t = text.trim(), s = a.querySelector(".t");
  a.href = t ? "/search?q=" + encodeURIComponent(t) : "/search";
  s.textContent = t ? `Search inside all pages for “${t}”` : "Type to filter the titles; Enter searches inside all pages";
}
function navFilter(text) {
  findAll(text);
  const q = text.trim().toLowerCase(), full = SIDE.querySelector(".side-full"), dets = [...full.querySelectorAll("details")];
  if (q && !FILTER_WAS) FILTER_WAS = new Map(dets.map(d => [d, d.open]));
  SIDE.classList.toggle("filtering", !!q);
  full.querySelectorAll("[data-hide]").forEach(x => x.removeAttribute("data-hide"));
  if (!q) { if (FILTER_WAS) { FILTER_WAS.forEach((o, d) => { if (d.open !== o) { d.dataset.prog = 1; d.open = o; } }); FILTER_WAS = null; } return; }
  dets.forEach(d => { if (!d.open) { d.dataset.prog = 1; d.open = true; } });
  const hit = el => (el.dataset.t || el.textContent).toLowerCase().includes(q);
  full.querySelectorAll(".r").forEach(r => { if (!hit(r) || r.classList.contains("dup")) r.setAttribute("data-hide", ""); });   // dup: an experiment of the tab Experiments, found under its question
  [...full.querySelectorAll("details.lg")].reverse().forEach(d => {   // inner groups first
    const t = d.querySelector(":scope > summary .t"), any = d.querySelector(":scope > .lb > .r:not([data-hide]), :scope > .lb > details:not([data-hide])");
    if (t && hit(t)) d.querySelectorAll(":scope > .lb > .r:not(.dup)").forEach(r => r.removeAttribute("data-hide")); else if (!any) d.setAttribute("data-hide", "");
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
    const body = {}; if (b.dataset.page) body.page = b.dataset.page; if (b.dataset.token) body.token = b.dataset.token;   // closing and opening again carry the page's one-time token
    const d = await post(b.dataset.act, body);
    if (tell(b, d)) location.href = b.dataset.act === "decline" ? "/" : location.pathname; else b.disabled = false;
  });
  LP.addEventListener("submit", async e => { if (!e.target.matches(".line-mv")) return; e.preventDefault(); const f = e.target, d = await post("move", {page: f.elements.page.value, to: f.elements.to.value, also: f.elements.also.checked}); if (tell(f, d)) location.reload(); });
  LP.addEventListener("submit", async e => { if (!e.target.matches(".line-ren")) return; e.preventDefault(); const f = e.target, d = await post("rename", {title: f.elements.title.value, question: f.elements.question.value}); if (tell(f, d)) location.reload(); });
}
// ---- the map of an investigation (server.py, inv_map_html): a chip opens the list of its experiments under its row; one open per row
document.addEventListener("click", e => {
  const c = e.target.closest(".inv-map button.chip[aria-controls]"); if (!c) return;
  const box = c.closest(".lvl"), open = c.getAttribute("aria-expanded") === "true";
  box.querySelectorAll("button.chip[aria-controls]").forEach(b => { b.setAttribute("aria-expanded", "false"); const p = document.getElementById(b.getAttribute("aria-controls")); if (p) p.hidden = true; });
  if (!open) { c.setAttribute("aria-expanded", "true"); const p = document.getElementById(c.getAttribute("aria-controls")); if (p) { p.hidden = false; if (p.getBoundingClientRect().bottom > innerHeight) p.scrollIntoView({block: "nearest"}); } }
});
// ---- the ways forward of an investigation (server.py, inv_act_row): a row opens on a click or a tap anywhere but its
// action, one at a time; "Have this planned" asks the Archmage for a proposal (owner only, with the token the page was
// served with); closing ("Stop here", "Close it") asks once more first
const invRow = (row, open) => {
  const t = row.querySelector(".inv-act-t"), d = document.getElementById(t.getAttribute("aria-controls"));
  t.setAttribute("aria-expanded", open ? "true" : "false"); row.classList.toggle("open", open); if (d) d.hidden = !open;
};
document.addEventListener("click", e => {
  const row = e.target.closest(".inv-act"); if (!row || e.target.closest(".inv-act-a, .inv-act-d")) return;
  if (!e.target.closest(".inv-act-h")) return;
  const open = row.querySelector(".inv-act-t").getAttribute("aria-expanded") !== "true";
  document.querySelectorAll(".inv-act.open").forEach(r => { if (r !== row) invRow(r, false); });
  invRow(row, open);
});
if (/^#opt-/.test(location.hash)) { const r = document.getElementById(decodeURIComponent(location.hash.slice(1))); if (r && r.classList.contains("inv-act")) invRow(r, true); }
document.addEventListener("click", async e => {
  const b = e.target.closest(".inv-act button[data-plan]"); if (!b) return;
  const m = b.parentNode.querySelector(".form-msg"), lid = b.closest("[data-line]").dataset.line;
  b.disabled = true; if (m) { m.textContent = "…"; m.classList.remove("bad"); }
  let d; try { d = await (await fetch(`/api/line/${lid}/plan`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({key: b.dataset.plan, token: b.dataset.token})})).json(); }
  catch (err) { d = {error: "The Lab's server did not answer."}; }
  if (d.error) { if (m) { m.textContent = d.error; m.classList.add("bad"); } else alert(d.error); return; }
  location.reload();
});
document.addEventListener("click", e => {
  const b = e.target.closest(".inv-end button.la[data-act=close]"); if (!b) return;
  if (!confirm("Close this investigation? It moves to the closed ones, and you can open it again on this page.")) { e.preventDefault(); e.stopPropagation(); }
}, true);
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

// ---- the Library: the filter of the front page, and the thread with the Librarian at the end of each note
(() => {
  const q = $("lib-q"); if (!q) return;
  q.addEventListener("input", () => { const w = q.value.trim().toLowerCase().split(/\s+/).filter(Boolean); let n = 0;
    document.querySelectorAll(".lib-card").forEach(c => { const on = w.every(x => c.dataset.t.includes(x)); c.hidden = !on; n += on; });
    $("lib-n").textContent = plural(n, "paper"); $("lib-none").hidden = n > 0; });
})();
(() => {
  const box = document.querySelector(".paper-disc"); if (!box) return;
  const log = box.querySelector(".pd-log"), form = box.querySelector(".pd-form"), msg = box.querySelector(".pd-msg"), send = form.querySelector("button[type=submit]");
  const c = CAST.citations || {name: "The Librarian", img: "librarian"}; let T = null;
  const when = t => euWhen(new Date(t * 1000));   // the same as eu_when in server.py
  const draw = d => {   // the same markup as paper_msgs in server.py
    const face = pic(c.img, 30, 'class="cface" alt=""');
    log.innerHTML = d.chat.map(m => m.role === "you"
      ? `<div class="pd-m you"><div class="pd-h"><b>You</b>${m.depth === "search" ? " · looked up again" : ""}<span>${when(m.t)}</span></div><div class="pd-b">${esc(m.text)}</div></div>`
      : `<div class="pd-m adv${m.error ? " err" : ""}">${face}<div><div class="pd-h"><b>${esc(c.name)}</b><span>${m.t ? when(m.t) : ""}</span></div><div class="pd-b prose">${m.html || esc(m.text)}</div></div></div>`).join("")
      + (d.busy ? `<div class="pd-m adv busy">${face}<div class="pd-h"><i class="ring on"></i><b>${esc(c.name)} is reading…</b></div></div>` : "");
    if (window.renderMathInElement) renderMathInElement(log, MATH_D);
    send.disabled = !!d.busy; box.dataset.busy = d.busy ? 1 : 0;
  };
  const poll = async () => { const tid = box.dataset.thread; if (!tid) return;
    try { const d = await (await fetch(`/api/advisor/citations/thread/${tid}`)).json(); if (d.error) return; const was = T && T.busy; T = d; draw(d); if (d.busy) setTimeout(poll, 1500); else if (was) msg.textContent = ""; }
    catch (e) { setTimeout(poll, 5000); } };
  form.addEventListener("submit", async e => { e.preventDefault(); const ta = form.querySelector("textarea"), text = ta.value.trim(); if (!text || send.disabled) return;
    send.disabled = true; msg.textContent = "Sending…";
    const d = await advPost("citations", "paper", {page: box.dataset.paper, text, depth: form.querySelector("select").value});
    if (d.error) { msg.textContent = d.error; send.disabled = false; return; }
    ta.value = ""; msg.textContent = ""; box.dataset.thread = d.thread; poll(); });
  form.querySelector("textarea").addEventListener("keydown", e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); form.requestSubmit(); } });
  if (box.dataset.busy === "1") setTimeout(poll, 1500);
})();

// ==================================================================== notation change sets (app/notation_web.py)
// The table: only the changes, or the whole table. The decision: Agree, Decline, Undo and writing back to the
// Arithmancer are the owner's clicks; each carries the token the page was served with, and the page is loaded again.
(function () {
  const tbl = document.getElementById("nc-table");
  document.querySelectorAll("[data-ncview]").forEach(b => b.addEventListener("click", () => {
    if (!tbl) return; const only = b.dataset.ncview === "changes"; tbl.classList.toggle("only", only);
    document.querySelectorAll("[data-ncview]").forEach(x => x.setAttribute("aria-pressed", String((x.dataset.ncview === "changes") === only)));
    try { const u = new URL(location.href); u.searchParams.set("view", only ? "changes" : "all"); history.replaceState(null, "", u); } catch (e) {} }));
  const box = document.querySelector(".nc-decide[data-id]"); if (!box) return;
  box.addEventListener("click", async e => {
    const b = e.target.closest("button[data-act]"); if (!b) return;
    const act = b.dataset.act, ta = document.getElementById("nc-text"), text = ta ? ta.value.trim() : "", msg = b.parentNode.querySelector(".form-msg") || box.querySelector(".form-msg");
    if (act === "write" && !text) { if (msg) msg.textContent = "Write something first."; return; }
    if (act === "agree" && !confirm("Apply this change to the notation page" + (document.querySelector(".nc-pg") ? " and the pages listed" : "") + "?")) return;
    box.querySelectorAll("button").forEach(x => x.disabled = true); if (msg) msg.textContent = "…";
    let d = {};
    try { d = await (await fetch(`/api/notation/${box.dataset.id}/${act}`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({token: box.dataset.token, text})})).json(); }
    catch (err) { d = {error: "The Lab's server did not answer."}; }
    if (d.token) box.dataset.token = d.token;
    if (d.error && !d.reload) { if (msg) msg.textContent = d.error; else alert(d.error); box.querySelectorAll("button").forEach(x => x.disabled = false); return; }
    location.reload();
  });
})();

// ---- a long request in a history (the cast pages): shown on whole lines, with "Show all" when it is longer
function runMore() {
  document.querySelectorAll(".run-a.md-l").forEach(a => { const b = a.nextElementSibling; if (!b || !b.classList.contains("run-more") || a.classList.contains("open")) return; b.hidden = a.scrollHeight <= a.clientHeight + 2; });
}
document.addEventListener("click", e => { const b = e.target.closest(".run-more"); if (!b) return; const a = b.previousElementSibling, open = a.classList.toggle("open"); b.textContent = open ? "Show less" : "Show all"; b.setAttribute("aria-expanded", open); });
runMore(); window.addEventListener("resize", runMore); window.addEventListener("load", runMore);

// ---- the page of a look check (/look/<id>): every picture opens in a pop-up over the page, with the regions of its
// findings outlined. From a finding, the arrows step through the findings of the check; from a picture of the grid,
// through the pictures. "Fit" shows the whole picture in the window; "100 %" shows it at its own size, to scroll or drag.
if (window.NB_LOOK) (function () {
  const L = window.NB_LOOK, P = L.pics, F = L.finds, byName = Object.fromEntries(P.map(p => [p.name, p]));
  const dlg = document.createElement("dialog"); dlg.className = "lb"; dlg.setAttribute("aria-label", "Picture of the check");
  dlg.innerHTML = `<div class="lb-bar"><span class="lb-pos" aria-live="polite"></span><span class="lb-name"></span><span class="lb-sp"></span>
    <button type="button" data-lb="prev" aria-label="Previous">←</button><button type="button" data-lb="next" aria-label="Next">→</button>
    <button type="button" data-lb="zoom" aria-pressed="false" title="Fit the window, or the picture at its own size">100 %</button><button type="button" data-lb="close" aria-label="Close">×</button></div>
    <div class="lb-stage" tabindex="-1"><div class="lb-fig"><img alt=""></div></div><div class="lb-cap"></div>`;
  document.body.appendChild(dlg);
  const stage = dlg.querySelector(".lb-stage"), fig = dlg.querySelector(".lb-fig"), img = fig.querySelector("img"), cap = dlg.querySelector(".lb-cap");
  let mode = "f", idx = 0, full = false, back = null;
  const cur = () => mode === "f" ? byName[F[idx].picture] : P[idx];
  function size() {
    const p = cur(); if (!p || !p.w) { fig.style.width = fig.style.height = ""; return; }
    const s = full ? 1 : Math.min(1, (stage.clientWidth - 24) / p.w, (stage.clientHeight - 24) / p.h);
    fig.style.width = Math.round(p.w * s) + "px"; fig.style.height = Math.round(p.h * s) + "px";
  }
  function focusBox() {
    const b = fig.querySelector(".lb-box.on"); if (!b || !full) { stage.scrollTo(0, 0); return; }
    const p = cur(), r = F[idx].region, s = fig.clientWidth / p.w;
    stage.scrollTo({left: Math.max(0, fig.offsetLeft + (r[0] + r[2] / 2) * s - stage.clientWidth / 2), top: Math.max(0, fig.offsetTop + (r[1] + r[3] / 2) * s - stage.clientHeight / 2)});
  }
  function draw() {
    const p = cur(), f = mode === "f" ? F[idx] : null;
    img.src = p ? p.src : ""; img.alt = p ? p.what : "";
    const own = F.map((x, i) => [x, i]).filter(([x]) => x.picture === (p && p.name) && x.region);
    fig.querySelectorAll(".lb-box").forEach(b => b.remove());
    own.forEach(([x, i]) => { const b = document.createElement("button"); b.type = "button"; b.className = "lb-box " + x.kind + (mode === "f" && i === idx ? " on" : "");
      b.setAttribute("aria-label", "Finding " + x.k); b.dataset.i = i; const r = x.region;
      Object.assign(b.style, {left: 100 * r[0] / p.w + "%", top: 100 * r[1] / p.h + "%", width: 100 * r[2] / p.w + "%", height: 100 * r[3] / p.h + "%"}); fig.appendChild(b); });
    fig.classList.toggle("dim", !!(f && f.region));
    dlg.querySelector(".lb-pos").textContent = mode === "f" ? `Finding ${idx + 1} of ${F.length}` : `Picture ${idx + 1} of ${P.length}`;
    dlg.querySelector(".lb-name").textContent = p ? p.name.replace(/\.png$/, "") + (p.what ? " · " + p.what : "") : "";
    const tag = x => `<span class="lk-tag ${x.kind}">${x.kind === "right" ? "one right answer" : "your judgment"}</span>`;
    cap.innerHTML = f ? `<p>${tag(f)} <b>#${esc(f.k)}</b> ${esc(f.what)}${f.region ? "" : ' <span class="muted">(no region marked)</span>'}</p>${f.rule ? `<p class="lb-rule">Rule: ${esc(f.rule)}</p>` : ""}`
      : own.length ? `<p>${own.length === 1 ? "One finding" : own.length + " findings"} on this picture: ${own.map(([x]) => `${tag(x)} <b>#${esc(x.k)}</b> ${esc(x.what)}`).join(" ")}</p>` : `<p class="muted">No finding on this picture.</p>`;
    const zb = dlg.querySelector("[data-lb=zoom]"); zb.textContent = full ? "Fit" : "100 %"; zb.setAttribute("aria-pressed", full);
    stage.classList.toggle("full", full);
    size(); if (img.complete) focusBox(); else img.onload = () => { size(); focusBox(); };
  }
  function open(m, i) {
    mode = m; idx = i; full = false; back = document.activeElement;
    document.documentElement.classList.add("lb-lock"); if (!dlg.open) dlg.showModal(); draw(); dlg.querySelector("[data-lb=close]").focus();
  }
  function step(d) { const n = mode === "f" ? F.length : P.length; if (!n) return; idx = (idx + d + n) % n; draw(); }
  dlg.addEventListener("close", () => { document.documentElement.classList.remove("lb-lock"); if (back && back.focus) back.focus(); });
  dlg.addEventListener("click", e => {
    const b = e.target.closest("[data-lb]"), box = e.target.closest(".lb-box");
    if (box) { mode = "f"; idx = +box.dataset.i; draw(); return; }
    if (b) { const a = b.dataset.lb; if (a === "close") dlg.close(); else if (a === "prev") step(-1); else if (a === "next") step(1); else if (a === "zoom") { full = !full; draw(); } return; }
    if (e.target === dlg || e.target === stage) dlg.close();   // the dark backdrop around the picture
  });
  dlg.addEventListener("keydown", e => {
    e.stopPropagation();   // the keys of the app (search, panels) stay out of the pop-up
    if (e.key === "ArrowRight") { e.preventDefault(); step(1); } else if (e.key === "ArrowLeft") { e.preventDefault(); step(-1); }
    else if (e.key === "Tab") {   // keep the focus inside the pop-up
      const fs = [...dlg.querySelectorAll("button")].filter(x => x.offsetParent), a = fs[0], z = fs[fs.length - 1];
      if (e.shiftKey && document.activeElement === a) { e.preventDefault(); z.focus(); } else if (!e.shiftKey && document.activeElement === z) { e.preventDefault(); a.focus(); }
    }
  });
  let drag = null;   // at 100 %, drag the picture to pan
  stage.addEventListener("pointerdown", e => { if (!full || e.target.closest(".lb-box") || e.button) return; drag = [e.clientX, e.clientY, stage.scrollLeft, stage.scrollTop]; stage.setPointerCapture(e.pointerId); stage.classList.add("drag"); });
  stage.addEventListener("pointermove", e => { if (drag) { stage.scrollLeft = drag[2] - (e.clientX - drag[0]); stage.scrollTop = drag[3] - (e.clientY - drag[1]); } });
  stage.addEventListener("pointerup", () => { drag = null; stage.classList.remove("drag"); });
  window.addEventListener("resize", () => { if (dlg.open) size(); });
  document.addEventListener("click", e => {
    const t = e.target.closest("[data-lb-f], [data-lb-p]"); if (!t || dlg.contains(t)) return; e.preventDefault();
    t.dataset.lbF != null ? open("f", +t.dataset.lbF) : open("p", +t.dataset.lbP);
  });
})();

// ---- "On this page": the entry of the section being read. Current = the last heading whose top has passed a line
// a little below the sticky top bar (the scroll padding the page already uses, plus 12 % of the window, at least 48 px); above the first heading,
// none; at the very bottom of the page, the last entry. A click marks its entry at once and holds it while the
// smooth scroll runs (and, when the page cannot scroll the heading up to the line, until the reader scrolls again).
(function () {
  const nav = document.querySelector("nav.toc"); if (!nav) return;
  const links = [...nav.querySelectorAll('a[href^="#"]')], heads = links.map(a => document.getElementById(decodeURIComponent(a.getAttribute("href").slice(1))));
  if (!links.length) return;
  links.forEach((a, i) => { const h = heads[i]; if (h && /^H[3-6]$/.test(h.tagName)) a.classList.add("toc-sub"); });   // a list with nested levels
  let cur = -1, held = -1, settling = false, frame = 0, timer = 0;
  const line = () => (parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0) + Math.max(48, window.innerHeight * .12);
  function mark(i) {
    if (i === cur) return; cur = i;
    links.forEach((a, k) => { const on = k === i; a.classList.toggle("toc-cur", on); if (on) a.setAttribute("aria-current", "location"); else a.removeAttribute("aria-current"); a.classList.remove("toc-in"); });
    const a = links[i]; if (!a) return;
    if (a.classList.contains("toc-sub")) for (let k = i - 1; k >= 0; k--) if (!links[k].classList.contains("toc-sub")) { links[k].classList.add("toc-in"); break; }
    if (nav.scrollHeight > nav.clientHeight + 1) {   // keep it in view inside the list, without moving the page
      const t = a.offsetTop - nav.offsetTop, b = t + a.offsetHeight;
      if (t < nav.scrollTop) nav.scrollTop = t - 8; else if (b > nav.scrollTop + nav.clientHeight) nav.scrollTop = b - nav.clientHeight + 8;
    }
  }
  function compute() {
    frame = 0; if (settling) return; if (held >= 0) { mark(held); return; }
    const y = line(); let i = -1;
    for (let k = 0; k < heads.length; k++) { const h = heads[k]; if (!h || !h.offsetParent) continue; if (h.getBoundingClientRect().top <= y + 1) i = k; else break; }
    const doc = document.scrollingElement || document.documentElement;
    if (window.scrollY > 0 && Math.ceil(window.scrollY + window.innerHeight) >= doc.scrollHeight - 2) for (let k = heads.length - 1; k >= 0; k--) if (heads[k] && heads[k].offsetParent) { i = k; break; }
    mark(i);
  }
  const later = () => { if (!frame) frame = requestAnimationFrame(compute); };
  function settled() { settling = false; clearTimeout(timer); later(); }
  window.addEventListener("scroll", () => { if (!settling) held = -1; later(); }, {passive: true});
  window.addEventListener("scrollend", () => { if (settling) settled(); });
  nav.addEventListener("click", e => { const a = e.target.closest("a"); const i = links.indexOf(a); if (i < 0) return;
    held = i; settling = true; mark(i); clearTimeout(timer); timer = setTimeout(settled, 1500); });
  window.addEventListener("resize", later); window.addEventListener("load", later);
  document.addEventListener("toggle", later, true); document.addEventListener("load", later, true);   // folds, images
  const main = heads.find(Boolean); const box = main && (main.closest("main, .main, article") || document.body);
  if (window.ResizeObserver && box) new ResizeObserver(later).observe(box);   // formulas typeset, panel or chat toggled
  new MutationObserver(later).observe(document.documentElement, {attributes: true, attributeFilter: ["data-side", "class"]});
  new MutationObserver(later).observe(document.body, {attributes: true, attributeFilter: ["class"]});
  later();
})();

// ---- the page of a flag of a card (/flag/<id>): the owner's two buttons, "Fix before the next run" and "Put off"
(function () {
  const box = document.querySelector(".fl-decide[data-flag]"); if (!box) return;
  box.addEventListener("click", async e => {
    const b = e.target.closest("button[data-act]"); if (!b) return;
    const act = b.dataset.act, r = document.getElementById("fl-reason"), reason = r ? r.value.trim() : "", msg = box.querySelector(".form-msg");
    if (act === "putoff" && !reason) { msg.textContent = "Say in a few words why it can wait."; return; }
    box.querySelectorAll("button").forEach(x => x.disabled = true); msg.textContent = "…";
    let d = {};
    try { d = await (await fetch(`/api/flag/${box.dataset.flag}/${act}`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({token: box.dataset.token, reason})})).json(); }
    catch (err) { d = {error: "The Lab's server did not answer."}; }
    if (d.error) { msg.textContent = d.error; box.querySelectorAll("button").forEach(x => x.disabled = false); return; }
    location.reload();
  });
})();

// ==================================================================== words at the term (the list "Words used on this page")
// The server folds the list at the end of a page into <details class="words"> (server.py, words_fold). Here each item
// (a bold term, then its definition) becomes a quiet mark on the first use of the term in every section of the page
// above it; hovering, focusing or tapping the mark shows the definition in a small pop-up.
addEventListener("load", () => {
  // A page that shows a short page with the full record folded under it (server.py, exp_combined) has two parts, each
  // with its own list: a term is marked, and defined, by the list of the part it stands in.
  const art = document.querySelector("article.prose"); if (!art) return;
  const scopes = art.querySelectorAll(".words-scope").length ? [...art.querySelectorAll(".words-scope")] : [art];
  const words = [], boxes = [];
  const part = t => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&").replace(/\s+/g, "\\s+");
  const SKIP = "h1,h2,h3,h4,h5,h6,a,code,pre,kbd,figure,figcaption,svg,script,style,button,input,select,textarea,label,summary,nav,header,aside,details.words,.katex,.term,.exp-head,.no-words,.inv-map";
  for (const scope of scopes) {
    const box = scope.querySelector("details.words");
    if (!box) continue;
    boxes.push(box);
    const mine = [];
    box.querySelectorAll(":scope > ul > li").forEach(li => {
      const b = li.querySelector(":scope > strong, :scope > b");
      if (!b) return;
      // "Push, input" or "Drift (bias)": each name before a comma or a slash is matched, without what is in brackets
      const term = b.textContent.replace(/[:.\s]+$/, "").trim();
      const names = term.replace(/\([^)]*\)/g, "").split(/\s*[,/]\s*/).map(x => x.trim()).filter(x => x.length > 1);
      if (!names.length) return;
      const def = li.cloneNode(true); def.querySelector(":scope > strong, :scope > b").remove();
      const first = def.firstChild; if (first && first.nodeType === 3) first.textContent = first.textContent.replace(/^\s*[:—–-]?\s*/, "");
      names.forEach(name => { mine.push(words.length); words.push({name, term, def: def.innerHTML}); });
    });
    if (!mine.length) continue;
    const order = mine.slice().sort((a, b) => words[b].name.length - words[a].name.length);
    const re = new RegExp("(?<![\\p{L}\\p{N}_-])(?:" + order.map(i => "(" + part(words[i].name) + "(?:e?s)?(?:['’]s?)?)").join("|") + ")(?![\\p{L}\\p{N}_-])", "giu");
    const items = [], walk = document.createTreeWalker(scope, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {acceptNode: n =>
      n.nodeType === 3 ? NodeFilter.FILTER_ACCEPT : /^H[1-3]$/.test(n.tagName) ? (items.push(null), NodeFilter.FILTER_REJECT) : n.matches(SKIP) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_SKIP});
    while (walk.nextNode()) items.push(walk.currentNode);
    let used = new Set();
    for (const node of items) {
      if (!node) { used = new Set(); continue; }   // a heading starts a new section
      let n = node; re.lastIndex = 0;
      for (let m; n && (m = re.exec(n.textContent));) {
        const w = order[m.slice(1).findIndex(g => g !== undefined)];
        if (used.has(words[w].term)) continue;   // one mark per item of the list, whichever of its names comes first
        used.add(words[w].term);
        const hit = n.splitText(m.index), rest = hit.splitText(m[0].length), s = document.createElement("span");
        s.className = "term"; s.tabIndex = 0; s.dataset.w = w; s.textContent = m[0];
        hit.replaceWith(s); n = rest; re.lastIndex = 0;
      }
    }
  }
  if (!words.length) return;
  const pop = document.createElement("div");
  pop.id = "term-pop"; pop.setAttribute("role", "tooltip"); pop.hidden = true; document.body.appendChild(pop);
  let cur = null;
  const place = () => {
    if (!cur) return;
    // inside what the reader sees (the visual viewport, which on a phone can be smaller than the page's width)
    const v = window.visualViewport || {offsetLeft: 0, offsetTop: 0, width: document.documentElement.clientWidth, height: innerHeight};
    const r = cur.getClientRects()[0] || cur.getBoundingClientRect();
    pop.style.maxWidth = Math.min(352, v.width - 16) + "px";
    const w = pop.offsetWidth, h = pop.offsetHeight, x0 = v.offsetLeft + 8, x1 = v.offsetLeft + v.width - 8, y1 = v.offsetTop + v.height - 8;
    let top = r.bottom + 6; if (top + h > y1 && r.top - h - 6 > v.offsetTop + 8) top = r.top - h - 6;
    pop.style.left = Math.max(x0, Math.min(r.left + r.width / 2 - w / 2, x1 - w)) + "px"; pop.style.top = top + "px";
  };
  const show = el => {
    if (cur === el && !pop.hidden) return;
    if (cur) { cur.classList.remove("on"); cur.removeAttribute("aria-describedby"); }
    const wd = words[+el.dataset.w]; cur = el;
    pop.innerHTML = `<b>${esc(wd.term)}:</b> ${wd.def}`; pop.hidden = false; pop.style.left = "0px"; pop.style.top = "0px";
    el.classList.add("on"); el.setAttribute("aria-describedby", "term-pop"); place();
  };
  const hide = () => { if (cur) { cur.classList.remove("on"); cur.removeAttribute("aria-describedby"); } cur = null; pop.hidden = true; };
  art.addEventListener("pointerover", e => { const t = e.target.closest(".term"); if (t && e.pointerType === "mouse") show(t); });
  art.addEventListener("pointerout", e => { const t = e.target.closest(".term"); if (t && t === cur && e.pointerType === "mouse" && !t.contains(e.relatedTarget) && document.activeElement !== t) hide(); });
  art.addEventListener("focusin", e => { if (e.target.classList && e.target.classList.contains("term")) show(e.target); });
  art.addEventListener("focusout", e => { if (e.target === cur && !cur.matches(":hover")) hide(); });
  art.addEventListener("click", e => { const t = e.target.closest(".term"); if (t) { show(t); if (document.activeElement !== t) t.focus({preventScroll: true}); } });
  document.addEventListener("pointerdown", e => { if (cur && !e.target.closest(".term, #term-pop")) { const c = cur; hide(); if (document.activeElement === c) c.blur(); } });
  addEventListener("keydown", e => { if (e.key === "Escape" && cur) hide(); });
  addEventListener("scroll", place, {capture: true, passive: true}); addEventListener("resize", place);
  addEventListener("beforeprint", () => { boxes.forEach(b => { b.open = true; }); });
});

// ==================================================================== a link to a place inside a closed fold
// The full record under a short page is one closed fold (server.py, exp_combined); a link to it, or to a heading in
// it ("On this page", a link from another page to index.md#bars), opens every fold around the target and goes there.
(() => {
  const reveal = (id, jump) => {
    let t = null; try { t = id && document.getElementById(decodeURIComponent(id)); } catch (e) { t = null; }
    if (!t) return false;
    let shut = false;
    for (let d = t.tagName === "DETAILS" ? t : t.closest("details"); d; d = d.parentElement && d.parentElement.closest("details")) if (!d.open) { d.open = true; shut = true; }
    if (shut || jump) t.scrollIntoView({block: "start"});
    return true;
  };
  document.addEventListener("click", e => {
    const a = e.target.closest('a[href^="#"]');
    if (!a || e.defaultPrevented || a.getAttribute("href").length < 2) return;
    reveal(a.getAttribute("href").slice(1), false);   // opened before the browser scrolls to it
  });
  addEventListener("hashchange", () => reveal(location.hash.slice(1), false));
  if (location.hash.length > 1) addEventListener("load", () => reveal(location.hash.slice(1), false));
})();

// ==================================================================== the top bar fits the window (app.css, "the top bar never makes the page wider")
(() => {
  const bar = document.querySelector("header.bar"), mt = document.getElementById("bar-mt"), more = document.getElementById("bar-more");
  if (!bar || !mt || !more) return;
  const STEPS = ["fit-names", "fit-menu", "fit-proj", "fit-small", "fit-tiny"];
  let busy = false, queued = false;
  const fits = () => bar.scrollWidth <= bar.clientWidth + 1;
  const fit = () => {
    queued = false; busy = true;
    bar.classList.remove(...STEPS);
    for (const s of STEPS) { if (fits()) break; bar.classList.add(s); }
    const menu = bar.classList.contains("fit-menu");
    if (mt.hidden !== !menu) mt.hidden = !menu;
    if (!menu && bar.classList.contains("more-open")) { bar.classList.remove("more-open"); mt.setAttribute("aria-expanded", "false"); }
    busy = false;
  };
  const later = () => { if (!busy && !queued) { queued = true; requestAnimationFrame(fit); } };
  fit();
  addEventListener("resize", later);
  new MutationObserver(later).observe(bar, {childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ["hidden"]});
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(later);
  const shut = () => { bar.classList.remove("more-open"); mt.setAttribute("aria-expanded", "false"); };
  mt.addEventListener("click", e => { e.stopPropagation(); const on = !bar.classList.contains("more-open"); bar.classList.toggle("more-open", on); mt.setAttribute("aria-expanded", on ? "true" : "false"); });
  more.addEventListener("click", e => { if (e.target.closest("button")) shut(); });   // a choice in the menu opens its chat; the menu closes
  document.addEventListener("pointerdown", e => { if (bar.classList.contains("more-open") && !e.target.closest("#bar-more, #bar-mt")) shut(); });
  addEventListener("keydown", e => { if (e.key === "Escape" && bar.classList.contains("more-open")) { shut(); mt.focus(); } });
})();
// ---- a finding page (app/findings_web.py): "Confirm the level" and "Have this test planned", the owner's own clicks only, with the token the page was served with
document.addEventListener("click", async e => {
  const b = e.target.closest("[data-finding] button[data-fconfirm], [data-finding] button[data-fplan]"); if (!b) return;
  const slug = b.closest("[data-finding]").dataset.finding, m = b.parentNode.querySelector(".form-msg"), plan = b.hasAttribute("data-fplan");
  if (!plan && !confirm("Confirm this level? The page then shows it as settled, until the statement or the level is changed.")) return;
  b.disabled = true; if (m) { m.textContent = "…"; m.classList.remove("bad"); }
  let d; try { d = await (await fetch(`/api/finding/${slug}/${plan ? "plan" : "confirm"}`, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(plan ? {key: b.dataset.fplan, token: b.dataset.token} : {token: b.dataset.token})})).json(); }
  catch (err) { d = {error: "The Lab's server did not answer."}; }
  if (d.error) { if (m) { m.textContent = d.error; m.classList.add("bad"); } else alert(d.error); b.disabled = false; return; }
  location.reload();
});
