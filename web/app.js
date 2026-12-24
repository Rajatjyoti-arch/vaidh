// All text from documents, people and the model is set with textContent. Nothing is ever parsed as HTML.
const $ = id => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";
const icon = name => { const s = document.createElementNS(SVG, "svg"), u = document.createElementNS(SVG, "use"); u.setAttribute("href", `#i-${name}`); s.append(u); return s; };
function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (value === undefined || value === null || value === false) continue;
    if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
    else if (key === "class") el.className = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  el.append(...kids.flat(9).filter(k => k !== null && k !== undefined && k !== false && k !== ""));
  return el;
}
const keep = (key, fallback) => { try { return localStorage.getItem(`vaidh:${key}`) ?? fallback; } catch { return fallback; } };
const save = (key, value) => { try { localStorage.setItem(`vaidh:${key}`, value); } catch { /* private window */ } };
const calm = matchMedia("(prefers-reduced-motion: reduce)");

// -- state and cache ----------------------------------------------------------------------------------
let person = keep("person", ""), at = keep("case", ""), state = null, busy = false, open = null, fresh = new Set(), stamped = null, lost = new Set();
// The recommended way of reviewing changed once: forget a choice that was only the old default.
if (keep("strategy", "") === "proactive" && !keep("chosen", "")) save("strategy", "adaptive");
save("chosen", "1");
const options = { profile: keep("profile", ""), strategy: keep("strategy", "adaptive"), approach: keep("approach", ""), lose: false };
// A document version never changes, so its text is fetched once per person and kept in memory only.
const texts = new Map();
let tests = null;

async function call(path, init = {}) {
  let reply;
  try {
    reply = await fetch(`${path}${path.includes("?") ? "&" : "?"}as=${encodeURIComponent(person)}&case=${encodeURIComponent(at)}`,
      { ...init, headers: { "X-VAIDH": "1", ...(init.body && !(init.body instanceof FormData) ? { "Content-Type": "application/json" } : {}) } });
  } catch { throw new Error("The app is not running. Start it again, then reload this page."); }
  if (!reply.ok) throw new Error((await reply.json().catch(() => ({}))).error || "Something went wrong. Try again.");
  return reply;
}
const post = (path, body) => call(path, { method: "POST", body: JSON.stringify({ profile: options.profile || undefined, strategy: options.strategy, ...body }) });

function text(ref) {
  const key = `${person} ${at} ${ref}`;
  if (!texts.has(key)) {
    const wait = call(`/api/source?ref=${encodeURIComponent(ref)}`).then(r => r.json());
    wait.catch(() => texts.delete(key));
    texts.set(key, wait);
  }
  return texts.get(key);
}

const here = () => `${person} ${at}`;
async function load() {
  const who = here();
  try {
    const next = await (await call("/api/case")).json();
    if (who !== here()) return;
    const known = state && state.person.id === person ? new Set(state.sources.map(s => s.ref)) : null;
    fresh = new Set(known ? next.sources.filter(s => !known.has(s.ref)).map(s => s.ref) : []);
    state = next; person = state.person.id; at = state.case;
    if (!state.profiles.some(([id]) => id === options.profile)) options.profile = "";
    draw();
  } catch (error) {
    if (at && !state) { at = ""; return load(); }
    if (person && !state) { person = ""; return load(); }
    toast(error.message);
  }
}

// -- address, breadcrumbs --------------------------------------------------------------------------------
// #/home is the shelf, #/ the open case, #/source/<ref> a document, #/tested the results. The browser's back button works everywhere.
const go = hash => { if (location.hash === hash) route(); else location.hash = hash; };
const sourceLink = ref => `#/source/${encodeURIComponent(ref)}`;
function route() {
  const [, place, ref] = location.hash.split("/");
  $("tested").hidden = place !== "tested"; $("home").hidden = place !== "home";
  $("desk").hidden = $("add").hidden = place === "tested" || place === "home";
  for (const [id, on] of [["lab", place === "tested"], ["shelf", place === "home"]]) $(id).toggleAttribute("data-on", on);
  document.querySelectorAll("#sources [data-case]").forEach(e => e.toggleAttribute("data-on", e.dataset.case === at && place !== "tested" && place !== "home"));
  if (place === "tested") { closeSource(); drawTests(); } else if (place === "home") { closeSource(); drawHome(); } else if (place === "source" && ref) showSource(decodeURIComponent(ref)); else closeSource();
  crumbs();
}
const greeting = () => { const hour = new Date().getHours(); return `Good ${hour < 5 || hour > 16 ? "evening" : hour < 12 ? "morning" : "afternoon"}, ${state.person.name}`; };
function crumbs() {
  if (!state) return;
  const place = location.hash.split("/")[1], name = open && (open.title + (open.version ? `, version ${open.version}` : ""));
  const trail = place === "tested" ? ["How it was tested"] : place === "home" ? [greeting()] : ["Home", state.title, ...(place === "source" && name ? [name] : [])];
  $("crumbs").replaceChildren(...trail.map((step, i) => h("li", {}, h("a", i < trail.length - 1 ? { href: i ? "#/" : "#/home", title: step } : { "aria-current": "page", title: step }, step))));
  $("crumbs").classList.toggle("only", trail.length === 1);
  document.title = `${trail.at(-1)} | Vaidh`;
}

// -- sources ----------------------------------------------------------------------------------------------
const KIND = { "Court notice": "court", "Court order": "court", Message: "mail", Email: "mail", "Meeting record": "people" };
const AUDIENCE = { team_internal: "Team only", lawyer_private: "Lawyers only" };
const label = s => [s.from, s.version ? `Version ${s.version}` : null, s.date].filter(Boolean).join(", ");
function startNew() {
  if (busy) return toast("The assistant is still working. One moment.");
  go("#/"); drawTalk(-1); question.focus();
}
const CLOTH = ["#24324c", "#6b2b28", "#2d4650", "#75562a", "#45404f"]; // a case keeps its colour on the shelf and in the index
const cloth = c => CLOTH[state.cases.findIndex(x => x.id === c.id) % CLOTH.length];
function square(c) { const i = h("i", { class: "face" }, c.title[0]); i.classList.add("bound"); i.style.background = cloth(c); return i; }
const short = d => d.replace(/ \d{4}$/, "").replace(/(\d+ \w{3})\w*/, "$1");
function drawSources() {
  const row = s => h("button", { class: `nav${s.current ? "" : " old"}${fresh.has(s.ref) ? " fresh" : ""}`, title: [s.title, label(s), AUDIENCE[s.visibility]].filter(Boolean).join(", "), onclick: () => { forget(); go(sourceLink(s.ref)); }, onpointerenter: () => text(s.ref).catch(() => 0) },
    icon(AUDIENCE[s.visibility] ? "lock" : KIND[s.kind] || "doc"), h("span", {}, s.title), h("small", {}, short(s.date)));
  const now = state.sources.filter(s => s.current).reverse(), old = state.sources.filter(s => !s.current).reverse();
  const asked = [...new Map(state.history.map((entry, i) => [entry.question, i]))].sort((a, b) => b[1] - a[1]).slice(0, 4);
  const volume = c => h("button", { class: "nav", "data-case": c.id, "aria-expanded": String(c.id === at), title: c.title, onclick: () => (c.id === at ? go("#/") : move(person, c.id)) }, square(c), h("span", {}, c.title));
  // A part of the open case that can be folded. It stays as the reader left it.
  const part = (name, title, rows, force) => { const box = h("details", { open: force || keep(`fold:${name}`, "open") === "open" }, h("summary", {}, title), rows); box.addEventListener("toggle", () => save(`fold:${name}`, box.open ? "open" : "shut")); return box; };
  const opened = state.cases.find(c => c.id === at), others = state.cases.filter(c => c.id !== at), reading = r => location.hash.includes(encodeURIComponent(r.ref));
  $("sources").replaceChildren(volume(opened), h("div", { class: "branch" },
    h("button", { class: "nav", onclick: startNew }, icon("plus"), h("span", {}, "New question")),
    part("sources", `Sources (${now.length})`, [now.map(row), now.length ? null : h("p", { class: "none" }, "Papers you may see will appear here."),
      old.length ? h("details", { open: old.some(s => fresh.has(s.ref) || reading(s)) }, h("summary", {}, `Replaced (${old.length})`), old.map(row)) : null], fresh.size > 0),
    asked.length ? part("asked", "Questions", asked.map(([q, i]) => h("button", { class: "nav", title: q, onclick: () => { go("#/"); drawTalk(i); } }, icon("dot"), h("span", {}, q)))) : null),
    ...others.slice(0, 6).map(volume), ...(others.length > 6 ? [h("a", { class: "nav", href: "#/home" }, icon("dots"), h("span", {}, `${others.length - 6} more on the shelf`))] : []),
    ...(state.person.member ? [h("button", { class: "nav quietly", onclick: caseSheet }, icon("plus"), h("span", {}, "New case"))] : []));
  fresh = new Set();
}

// Line breaks from narrow scans become spaces of the same length, so positions of quotes stay exact.
const flow = t => t.replace(/([^\n]{58,}[^\n.?!:])\n(?=[^\n\s])(?!(?:[A-Z]\d+\.|\[|[-*•]|\d+[.)]|From:|Subject:))/g, (all, line) => (/[a-z]/.test(line) ? `${line} ` : all)); // a line in capitals is a heading
// Positions count characters as the server does. An emoji is one there and two here.
const place = (t, n) => (/[\ud800-\udfff]/.test(t) ? [...t].slice(0, n).join("").length : n);
let wanted = null; // the quote to mark, and the citation it belongs to
function forget() { wanted = null; document.querySelectorAll(".cite[aria-pressed=true]").forEach(c => c.setAttribute("aria-pressed", "false")); }

let opener = null; // where the reader was, so closing a source returns there
async function showSource(ref) {
  const mark = wanted && wanted.ref === ref ? wanted : null, who = here();
  if (!open) opener = document.activeElement;
  $("desk").classList.add("reading");
  let doc;
  try { doc = await text(ref); } catch (error) {
    if (who === here() && decodeURIComponent(location.hash.split("/")[2] || "") === ref) { toast(error.message); history.replaceState(null, "", "#/"); route(); } // Back must not lead here again
    return;
  }
  if (who !== here() || decodeURIComponent(location.hash.split("/")[2] || "") !== ref) return;
  const card = state?.sources.find(s => s.ref === ref) || doc;
  open = { ...doc, ...card };
  const body = h("div", { class: "text" }), shown = flow(doc.text);
  if (mark && mark.start !== null) { const from = place(shown, mark.start), to = place(shown, mark.end); body.append(shown.slice(0, from), h("mark", {}, shown.slice(from, to)), shown.slice(to)); }
  else body.append(shown);
  const change = state?.changed.find(c => c.old === ref || c.new === ref);
  const paper = h("div", { class: "paper", tabindex: "-1" },
    h("h1", {}, open.title),
    h("p", { class: "about quiet" }, [open.kind === open.title ? "" : open.kind, label(open)].filter(Boolean).join(", ")),
    open.replaced_by || change ? h("div", { class: "swap" },
      open.replaced_by ? h("p", {}, h("b", { class: "bad" }, "Do not rely on this version. "), h("button", { onclick: () => { forget(); go(sourceLink(open.replaced_by)); } }, "Open the current one")) : h("p", {}, h("b", {}, "What changed")),
      change?.after ? [h("p", { class: "was" }, change.before), h("p", { class: "now" }, change.after)] : null) : null,
    mark && mark.start === null ? h("p", { class: "about wait" }, "The answer names this document, but no exact sentence was matched. Read it before relying on it.") : null,
    body);
  $("reader").hidden = false;
  $("reader").replaceChildren(h("button", { class: "icon shut", "aria-label": "Close this source", title: "Close", onclick: () => go("#/") }, icon("close")), paper);
  crumbs(); paper.focus({ preventScroll: true });
  const spot = paper.querySelector("mark");
  if (spot) { // the panel is still growing, which moves the words: hold them in view until it has settled or the reader scrolls
    const until = performance.now() + 700; let held = true;
    for (const own of ["wheel", "touchstart", "keydown", "pointerdown"]) paper.addEventListener(own, () => { held = false; }, { once: true, passive: true });
    (function hold(now) {
      if (!held || !spot.isConnected) return;
      paper.scrollTop += spot.getBoundingClientRect().top - paper.getBoundingClientRect().top - paper.clientHeight / 2.6;
      if (now < until) requestAnimationFrame(hold);
    })(performance.now());
  }
  tie(mark);
}
function closeSource() {
  open = null; forget(); untie();
  $("desk").classList.remove("reading");
  $("reader").hidden = true; $("reader").replaceChildren();
  if (opener?.isConnected && document.activeElement === document.body) opener.focus({ preventScroll: true });
  opener = null;
}

// -- the thread: from a claim to the words that prove it ------------------------------------------------------
let untie = () => {};
function tie(mark) {
  untie();
  if (!mark || mark.start === null || !mark.chip.isConnected) return;
  const [line, near, far] = $("thread").children, stop = new AbortController(), length = calm.matches ? 1 : 620;
  const inside = (r, box) => r.bottom > box.top + 4 && r.top < box.bottom - 4;
  let frame = 0, began = performance.now();
  const place = now => {
    const spot = $("reader").querySelector("mark"), drawn = Math.min(1, (now - began) / length);
    if (!spot || !mark.chip.isConnected) return untie();
    const a = mark.chip.getBoundingClientRect(), b = spot.getClientRects()[0];
    const paper = spot.closest(".paper").getBoundingClientRect(), seen = b && inside(a, $("talk").getBoundingClientRect()) && inside(b, paper);
    $("thread").classList.toggle("on", Boolean(seen));
    if (seen) {
      const block = mark.chip.closest("li, p, .answer").getBoundingClientRect(), right = Math.min(b.right, paper.right - 14);
      const x1 = a.left + a.width / 2, y1 = a.bottom + 2, x2 = right + 2, y2 = b.top + b.height / 2, side = block.left - 12;
      // It underlines the claim, leaves by the margin, and hangs down to the proof.
      const reach = side - x2, sag = Math.min(46, 14 + reach * .16);
      line.setAttribute("d", side > x2 + 10 ? `M${x1} ${y1}L${side + 12} ${y1}C${side - reach * .22} ${y1} ${x2 + reach * .5} ${y2 + sag} ${x2} ${y2}` : `M${x1} ${y1}L${x2} ${y2}`);
      const whole = line.getTotalLength();
      line.style.strokeDasharray = whole; line.style.strokeDashoffset = whole * (1 - drawn) ** 3;
      near.setAttribute("cx", x1); near.setAttribute("cy", y1); far.setAttribute("cx", x2); far.setAttribute("cy", y2);
      far.style.opacity = drawn > .92 ? 1 : 0;
    }
    if (drawn < 1) again();
  };
  const again = () => { cancelAnimationFrame(frame); frame = requestAnimationFrame(place); };
  // Drawn once, then moved only when something on the page moves.
  const watch = new ResizeObserver(again);
  watch.observe($("reader")); watch.observe($("talk"));
  document.addEventListener("scroll", again, { capture: true, passive: true, signal: stop.signal });
  untie = () => { cancelAnimationFrame(frame); watch.disconnect(); stop.abort(); $("thread").classList.remove("on"); untie = () => {}; };
  again();
}

// -- conversation -------------------------------------------------------------------------------------------
const GROUPS = { "Party assertions (not findings)": "Every claim and its source", "Confirmed by source": "Every claim and its source",
  "Unknown or missing": "Still missing", "Missing evidence": "Still missing", Research: "Court research", "Suggested checks": "Suggested checks", Questions: "Questions for you", "Saved actions, from the ledger": "What is saved",
  Findings: "What the judgments say", "The record": "What the papers in this case say", "The other reading": "The other reading", "Open proposals (none is approved or executed)": null };
const FOLDED = new Set(["Every claim and its source", "Court research", "The other reading"]);
const VERDICT = { accepted: ["Supported", "good"], uncertain: ["Not certain", "wait"], rejected: ["Not supported", "bad"] };

function answer(entry) {
  const numbers = new Map(), box = h("div", { class: "answer" });
  const names = new Map(state.sources.map(s => [s.ref, s.title + (s.version ? `, version ${s.version}` : "")]));
  const chip = c => {
    const key = `${c.ref} ${c.start}`, name = c.title || names.get(c.ref);
    if (!name) return null; // no longer open to this person
    if (!numbers.has(key)) numbers.set(key, numbers.size + 1);
    const how = c.start === null ? "named, no exact sentence matched" : "exact words";
    const button = h("button", { class: `cite${c.start === null ? " loose" : ""}`, "aria-pressed": "false", title: `${name}: ${how}`, "aria-label": `Source ${numbers.get(key)}: ${name}, ${how}`, onpointerenter: () => text(c.ref).catch(() => 0) }, String(numbers.get(key)));
    button.addEventListener("click", () => {
      const again = button.getAttribute("aria-pressed") === "true";
      forget();
      if (again) return go("#/");
      button.setAttribute("aria-pressed", "true");
      wanted = { ...c, chip: button };
      go(sourceLink(c.ref));
    });
    return button;
  };
  const plain = t => {
    let out = t; for (const ref of [...names.keys()].sort((a, b) => b.length - a.length)) out = out.replaceAll(ref, names.get(ref));
    out = out.replace(/\s+[\u2014\u2013]\s+/g, ", "); // the model sometimes joins clauses with dashes
    return out.replace(/\b(\d{4})-(\d\d)-(\d\d)(?:T(\d\d:\d\d)[\d:+.Z-]*)?(?!\w)/g, (all, y, m, d, time) => { const day = new Date(Date.UTC(y, m - 1, d)); return isNaN(day) ? all : day.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }) + (time ? `, ${time}` : ""); });
  };
  // The last word and its links stay on one line, so a link never stands alone.
  const rich = t => t.split(/\*\*(.+?)\*\*/).map((part, i) => (i % 2 ? h("strong", {}, part) : part));
  const table = rows => h("div", { class: "sides" }, h("table", {}, rows.map(r => { const cells = plain(r.text).replace(/^\||\|$/g, "").split("|"); return h("tr", {}, cells.map((c, i) => h(r.kind === "columns" ? "th" : "td", {}, rich(c.trim()), i === cells.length - 1 ? r.cites.map(chip) : null))); })));
  const line = s => { const t = plain(s.text), at = t.lastIndexOf(" ") + 1; if (t.includes("**")) return [rich(t), s.cites.map(chip), verdict(s)]; return s.cites.length && s.cites.length < 5 ? [t.slice(0, at), h("span", { class: "tail" }, t.slice(at), s.cites.map(chip)), verdict(s)] : [t, s.cites.map(chip), verdict(s)]; };
  const verdict = s => [s.verdict ? [" ", h("span", { class: `verdict ${VERDICT[s.verdict]?.[1] || "wait"}`, title: s.why || "" }, VERDICT[s.verdict]?.[0] || s.verdict)] : null];
  const groups = new Map();
  for (const s of entry.statements || [{ section: "", number: null, text: entry.answer, cites: [] }]) {
    const name = s.section === "" ? "" : GROUPS[s.section];
    if (name === null) continue;
    groups.set(name ?? s.section, [...(groups.get(name ?? s.section) || []), s]);
  }
  for (const [name, all] of groups) {
    const rows = all.filter(r => !r.follows), rest = r => { const out = [line(r)]; for (let i = all.indexOf(r) + 1; all[i]?.follows; i++) out.push(" ", line(all[i])); return out; };
    const item = r => h("li", { "data-n": r.number ? String(r.number) : "" }, h("div", {}, rest(r)));
    if (!name) {
      for (let i = 0; i < rows.length; i++) {
        const r = rows[i];
        if (r.kind === "title") box.append(h("h3", { class: "part" }, plain(r.text)));
        else if (r.kind === "columns" || r.kind === "row") { const from = i; while (rows[i + 1]?.kind === "row") i++; box.append(table(rows.slice(from, i + 1))); } else box.append(r.number ? h("ol", {}, item(r)) : h("p", {}, rest(r)));
      }
      continue;
    }
    const list = h("ol", {}, rows.map(item));
    if (FOLDED.has(name)) box.append(h("details", {}, h("summary", {}, `${name} (${rows.length})`), list));
    else box.append(h("h3", {}, name), list);
  }
  if (entry.plan?.length) box.append(h("details", { open: true, class: "plan" }, h("summary", {}, `How the work ran (${entry.plan.length} steps${entry.chosen ? ", planned because this needs case law" : ""})`), gantt(entry.plan, id => [...names].find(([ref]) => ref.startsWith(`${id}:`))?.[1].replace(/, version \d+$/, ""))));
  const used = entry.usage || {};
  if (entry.again) box.append(h("div", { class: "foot" }, h("span", {}, "Same question and nothing has changed, so this is the earlier answer. No AI was used.")));
  if (entry.usage) box.append(h("div", { class: "foot" }, h("span", {}, `${used.model_calls ?? 0} AI call${used.model_calls === 1 ? "" : "s"}`), h("span", {}, `${((used.input_tokens || 0) + (used.output_tokens || 0)).toLocaleString("en-US")} tokens${entry.reused_tokens ? `, ${entry.reused_tokens.toLocaleString("en-US")} reused` : ""}`),
    h("span", {}, `${Math.round(entry.seconds || 0)} seconds`), entry.scope ? h("button", { onclick: () => traceSheet(entry) }, "See every step") : null));
  if (entry.errors?.length) box.append(h("div", { class: "trouble" }, h("b", {}, "Part of this did not work. "), "The AI service did not answer every step, so check this before relying on it."));
  return box;
}
// One bar per task, placed by its real start and end: bars above each other ran at the same time.
function gantt(plan, title) {
  const whole = Math.max(...plan.map(t => t.end), .01);
  return h("div", { class: "gantt" }, plan.map(t => { const bar = h("i"); bar.style.left = `${t.start / whole * 100}%`; bar.style.width = `${Math.max(.6, (t.end - t.start) / whole * 100)}%`;
    return h("div", {}, h("span", { title: t.why || t.name }, t.reads && title(t.reads) ? `Read ${title(t.reads)}` : t.name), h("b", {}, bar), h("small", {}, `${t.start.toFixed(1)} to ${t.end.toFixed(1)} s`)); }));
}
const tidy = t => t.replace(/\s+[\u2014\u2013]\s+/g, ", ");
const mine = t => { const long = t.length > 220, b = h("div", { class: `mine${long ? " long" : ""}` }, h("span", {}, t)); if (long) b.addEventListener("click", () => b.classList.toggle("long")); return b; };

function drawTalk(at = state.history.length - 1) { // -1 opens the start page
  if (busy) return;
  const { person: p } = state, history = at < 0 ? [] : state.history, jobs = [];
  for (const a of state.asks) jobs.push([a.text, () => ask(a.full, a.id)]);
  if (!state.asks.length && state.sources.length && p.member) jobs.push(["Prepare this case for review", () => ask("Prepare this case for review. Give me a short numbered brief with both sides and what is missing.")]);
  if (state.sources.length && (state.updates || state.hearing)) jobs.push(["When is the hearing?", () => ask("When is the hearing?")]);
  if (state.sources.length && !state.updates) jobs.push(["What should happen next?", () => ask("What should happen next in this case, and who should do it?")]);
  if (state.sources.length) jobs.push(["Where do the two sides disagree?", () => ask("Where do the two sides disagree?")]);
  if (state.sources.length && p.member) jobs.push(["Which judgments help us, and what could the other side answer?", () => ask("Which judgments could help us in this dispute, and what could the other side answer with?")]);
  if (state.research[0]) jobs.push([state.research[0].short, () => researchSheet(state.research[0])]);
  $("talk").replaceChildren(...(history.length ? history.map(e => h("div", { class: "turn" }, mine(e.question), answer(e))) : [h("div", { class: "hello" },
    h("h1", {}, state.sources.length ? `What should we work on, ${p.name}?` : "This case is empty."),
    h("p", {}, !state.sources.length ? "Add the first paper, and the assistant will start from it."
      : p.member ? "I read the case papers, show each step, and link every claim to the words that prove it. Nothing is saved without approval."
        : "I answer from the papers shared with you. The firm's own notes and drafts stay with the firm."),
    state.sources.length ? null : h("div", { class: "row" }, h("button", { class: "go", onclick: () => addSheet() }, "Add a document")),
    h("div", { class: "jobs" }, jobs.slice(0, 4).map(([t, act]) => h("button", { onclick: act }, h("span", {}, t), icon("next")))))]));
  if (history.length) requestAnimationFrame(() => $("talk").children[at]?.scrollIntoView({ block: "start" }));
}

async function run(path, body, title, first) {
  if (busy) return toast("The assistant is still working. One moment.");
  busy = true; go("#/"); $("ask").querySelector(".send").disabled = true;
  const steps = h("ol", { class: "steps" }), waiting = h("li", {}, h("span", { class: "orb" }), h("span", {}, first));
  const turn = h("div", { class: "turn" }, title ? mine(title) : null, steps);
  steps.append(waiting);
  $("talk").querySelector(".hello")?.remove();
  $("talk").append(turn);
  turn.scrollIntoView({ block: "start", behavior: calm.matches ? "auto" : "smooth" });
  let result = null, failed = "", draft = null, doing = first;
  const began = Date.now(), clock = setInterval(() => {
    const s = Math.round((Date.now() - began) / 1000);
    waiting.lastElementChild.replaceChildren(doing, s > 5 ? h("small", {}, `${s} seconds${s > 30 ? ". The free AI service is slow right now" : ""}`) : "");
  }, 1000);
  try {
    const reply = body instanceof FormData ? await call(path, { method: "POST", body }) : await post(path, body);
    const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader();
    for (let rest = ""; ;) {
      const { value, done } = await reader.read();
      if (done) break;
      const lines = (rest + value).split("\n"); rest = lines.pop();
      for (const raw of lines) {
        const message = JSON.parse(raw);
        if (message.done) result = message.done;
        else if (message.draft) { draft = answer(message.draft); turn.append(draft); doing = waiting.lastElementChild.textContent = "Finding the exact words behind each claim"; }
        else if (message.error) failed = message.error;
        else if (message.step) {
          const s = message.step, row = h("li", { class: s.tone || "" }, icon(s.tone === "bad" ? "close" : "check"), h("span", {}, s.text, s.detail ? h("small", {}, s.detail) : null));
          row.dataset.id = s.id;
          const same = steps.querySelector(`[data-id="${CSS.escape(s.id)}"]`);
          if (same) { row.style.animation = "none"; same.replaceWith(row); } else { waiting.before(row); $("say").textContent = s.text; }
          if (doing === first) doing = waiting.lastElementChild.textContent = "Thinking it through";
        }
      }
    }
    if (!result && !failed) failed = "The connection was lost. Reload the page to see what was finished.";
  } catch (error) { failed = error.message; }
  clearInterval(clock); waiting.remove();
  busy = false; $("ask").querySelector(".send").disabled = false;
  if (!failed && steps.childElementCount) { const fold = h("details", {}, h("summary", {}, `${steps.childElementCount} steps in ${Math.round((Date.now() - began) / 1000)} seconds`)); steps.replaceWith(fold); fold.append(steps); }
  if (failed) turn.append(h("div", { class: "trouble", role: "alert" }, h("b", {}, "This did not finish. "), failed));
  else if (result.statements) { const full = answer(result); if (draft) { full.style.animation = "none"; draft.replaceWith(full); } else turn.append(full); $("say").textContent = "The answer is ready."; }
  return failed ? null : result;
}
async function after(shown) { // bring sources and work up to date without redrawing the finished turn
  const who = here(), next = await (await call("/api/case")).json().catch(() => null);
  if (!next || who !== here()) return;
  const known = new Set(state.sources.map(s => s.ref));
  fresh = new Set(next.sources.filter(s => !known.has(s.ref)).map(s => s.ref));
  state = next;
  drawSources();
  drawWork(); crumbs();
  if (open && (state.sources.find(s => s.ref === open.ref)?.replaced_by ?? null) !== (open.replaced_by ?? null)) showSource(open.ref); // it was replaced while being read
  if (shown) shown();
}
const ask = async (words, id) => { if (await run("/api/ask", { text: words, request: id, approach: options.approach }, words, "Opening the case papers")) await after(); };
const research = async q => { if (await run("/api/research", { question: q.id }, q.text, "Searching 230 court judgments")) await after(); };
async function openSaved(q) {
  const who = here();
  try {
    const entry = await (await call(`/api/saved?name=${encodeURIComponent(q.saved)}`)).json();
    if (who !== here()) return;
    const turn = h("div", { class: "turn" }, mine(q.text), h("p", { class: "quiet" }, "Saved research from the measured runs. No AI was used just now."), answer(entry));
    go("#/"); $("talk").querySelector(".hello")?.remove(); $("talk").append(turn); turn.scrollIntoView({ block: "start" });
  } catch (error) { toast(error.message); }
}
const researchSheet = q => sheet("Research the law", false, h("p", { class: "quiet" }, q.text), h("p", { class: "quiet" }, "Findings are kept only when the judgment itself says so. The library holds older public judgments, so it does not state today's law."),
  h("div", { class: "row" }, h("button", { class: "go", onclick: () => { close(); research(q); } }, "Search now"), q.saved ? h("button", { class: "plain", onclick: () => { close(); openSaved(q); } }, "Open the saved deep search") : null));
async function update() {
  const done = await run("/api/update", {}, null, "New papers have arrived");
  if (done?.errors.length) return after(() => toast("New papers arrived, but the AI service did not answer, so they were not fully reviewed."));
  if (done) await after(() => toast(`${done.added.length} new paper${done.added.length === 1 ? "" : "s"} added. Look at what needs you.`));
}

// -- needs you ------------------------------------------------------------------------------------------------
async function act(action, step) {
  try {
    const said = await (await post("/api/action", { id: action.id, shown: action.shown, step, lose_reply: step === "save" && options.lose })).json();
    if (step === "approve" && action.can_save) return act(action, "save");
    if (said.state === "lost") { lost.add(action.id); options.lose = false; toast("The reply was lost. It may or may not be saved."); }
    if (said.state === "committed") stamped = action.id;
    if (said.state === "already_committed") { stamped = action.id; lost.delete(action.id); toast(`Checked: it was already saved. Nothing was written twice. ${said.receipts} receipt.`); }
    if (said.state === "refused") toast(said.said);
  } catch (error) { toast(error.message); }
  await after();
}
function drawWork() {
  const { actions, saved, todo, changed, hearing, person: p } = state;
  const about = a => [a.when, a.who && `for ${a.who}`].filter(Boolean).join(", ");
  const cite = refs => refs.length ? h("button", { class: "link", onclick: () => { forget(); go(sourceLink(refs[0])); } }, "Source") : null;
  const waiting = actions.map(a => h("div", { class: "row-item" }, h("b", {}, tidy(a.title)), h("p", {}, `${a.does}${about(a) ? `, ${about(a)}` : ""}`), a.text ? h("blockquote", {}, tidy(a.text)) : null,
    a.blocked.map(b => h("p", { class: "bad" }, b)),
    a.approve && !a.blocked.length ? h("p", { class: "wait" }, a.changed ? "Changed since it was approved. Approve it again" : "Waiting for your approval") : null,
    h("div", { class: "row" }, a.approve && !a.blocked.length ? h("button", { class: "go", onclick: e => { e.currentTarget.disabled = true; act(a, "approve"); } }, a.can_save ? (a.text ? "Approve and send" : "Approve and save") : "Approve")
      : a.save ? h("button", { class: "go", onclick: e => { e.currentTarget.disabled = true; act(a, "save"); } }, "Save now") : null, cite(a.sources),
      h("button", { class: "link", onclick: () => exactSheet(a) }, "Details"))));
  const done = saved.map(a => lost.has(a.id)
    ? h("div", { class: "row-item" }, h("b", {}, tidy(a.title)), h("p", { class: "wait" }, "The reply was lost, so it is not known whether this was saved."),
      h("div", { class: "row" }, h("button", { class: "go", onclick: () => act(a, "save") }, "Check safely")))
    : h("div", { class: "row-item" }, h("b", {}, tidy(a.title)), h("p", {}, about(a)), h("p", { class: `stamp${stamped === a.id ? " new" : ""}` }, icon("check"), a.text ? "In the outbox, once" : "Saved once"), a.outdated ? h("p", { class: "wait" }, "Out of date: its source was replaced") : null));
  stamped = null;
  const tasks = todo.map(t => h("button", { class: "row-item", title: t.why || "", disabled: !t.sources.length, onclick: () => { forget(); go(sourceLink(t.sources[0])); } },
    h("b", {}, tidy(t.title)), h("p", {}, [t.who || (t.question ? "Needs an answer" : "Nobody yet"), t.due && `due ${t.due}`].filter(Boolean).join(", "))));
  const group = (name, rows) => rows.flat().filter(Boolean).length ? h("div", { class: "card" }, h("h2", {}, name), rows) : null;
  $("work").replaceChildren(...[
    hearing ? h("button", { class: "card next", onclick: () => { forget(); if (hearing.sources[0]) go(sourceLink(hearing.sources[0])); } }, h("b", {}, hearing.when.split(",")[0].replace(/ \d{4}$/, "")), h("span", {}, ["Next hearing", hearing.when.split(", ")[1], hearing.where].filter(Boolean).join(", "))) : null,
    group("Messages for you", state.inbox.map(m => h("div", { class: "row-item" }, h("p", {}, m.from ? `From ${m.from}` : "Message"), h("blockquote", {}, tidy(m.text))))),
    group(p.approves ? "To approve" : "Waiting for approval", waiting),
    group("To do", [tasks.slice(0, 3), tasks.length > 3 ? h("details", {}, h("summary", {}, `${tasks.length - 3} more`), tasks.slice(3)) : null]),
    group("What changed", changed.map(c => h("button", { class: "row-item", onclick: () => { forget(); go(sourceLink(c.new)); } }, h("b", {}, `${c.title}, ${c.date}`), c.after ? [h("p", { class: "was" }, c.before), h("p", { class: "now" }, c.after)] : null))),
    group("Saved", done),
    hearing || state.inbox.length || waiting.length || done.length || todo.length || changed.length ? null : h("div", { class: "card" }, h("p", { class: "quiet" }, "Approvals, tasks and changes will appear here as the case moves."))].flat(9).filter(Boolean));
}

// -- menus and sheets --------------------------------------------------------------------------------------------
// The browser's own popover and dialog bring focus handling, Escape, light dismissal and an inert page behind a sheet.
const close = () => $("layer").replaceChildren();
function menu(from, ...kids) {
  const at = from.getBoundingClientRect(), box = h("div", { class: "pop", popover: "auto", role: "menu" }, kids);
  box.style.left = `${Math.min(at.right + 8, innerWidth - 306)}px`;
  if (at.top > innerHeight / 2) box.style.bottom = `${innerHeight - at.bottom}px`; else box.style.top = `${at.top}px`;
  box.addEventListener("toggle", e => { if (e.newState === "closed") box.remove(); });
  $("layer").replaceChildren(box);
  box.showPopover({ source: from });
  box.querySelector("button:not(:disabled), select")?.focus();
  const r = box.getBoundingClientRect(); // menus of the question row open upwards and stay on the page
  if (from.closest("#ask")) { box.style.left = `${Math.max(10, Math.min(at.left, innerWidth - r.width - 10))}px`; box.style.top = "auto"; box.style.bottom = `${innerHeight - at.top + 8}px`; }
}
function dialog(name, look, ...kids) {
  const box = h("dialog", { class: `pop ${look}`, "aria-label": name, closedby: "any" }, kids);
  box.addEventListener("close", () => box.remove());
  // For browsers without closedby: a press on the backdrop lands on the dialog itself, outside its box.
  box.addEventListener("click", e => { const r = box.getBoundingClientRect(); if (e.target === box && (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)) box.close(); });
  $("layer").replaceChildren(box);
  box.showModal();
}
const sheet = (title, wide, ...kids) => dialog(title, `sheet${wide ? " wide" : ""}`, h("h2", {}, title), kids);
const face = p => h("i", { class: "face" }, p.name[0]);

// Nothing one person saw may stay on screen, or in memory, for the next.
const become = id => { if (!busy) { save("person", id); } move(id, "", "#/home"); };
function move(id, where, next = "#/") {
  if (busy) return toast("Wait until the assistant has finished.");
  document.querySelector(".toast")?.remove();
  person = id; at = where; save("case", where); texts.clear(); lost.clear(); options.lose = false; opener = null; state = null; $("say").textContent = "";
  for (const part of ["sources", "talk", "work", "crumbs", "person"]) $(part).replaceChildren();
  question.value = ""; grow();
  go(next); load();
}
function personMenu() {
  menu($("person"), h("h2", {}, "See the case as"), state.people.map(p => h("button", { class: "item", role: "menuitemradio", "aria-checked": String(p.id === person), onclick: () => {
    close(); if (p.id !== person) become(p.id);
  } }, face(p), h("span", {}, h("b", {}, p.name), h("small", {}, p.role)), h("span", { class: "tick" }, icon("check")))));
}
function demoMenu() {
  const pick = (name, label, all, now) => h("div", { class: "field" }, h("label", {}, label, h("select", { onchange: e => { options[name] = e.target.value; save(name, e.target.value); } }, all.map(([v, t]) => h("option", { value: v, selected: v === now }, t)))));
  const lose = h("button", { class: "switch", role: "switch", "aria-checked": String(options.lose), onclick: () => { options.lose = !options.lose; lose.setAttribute("aria-checked", String(options.lose)); } },
    h("span", {}, h("b", {}, "Lose the next reply"), h("small", {}, "The save works but its answer never arrives. Shows that a retry never saves twice.")), h("i"));
  const { done, total } = state.updates || { done: 0, total: 0 };
  menu($("more"), h("h2", {}, "Demo controls"),
    h("button", { class: "item", role: "menuitem", disabled: done >= total || !state.person.approves, onclick: () => { close(); update(); } }, icon("next"), h("span", {}, h("b", {}, "Move the story on"), h("small", {}, !state.updates ? "Only in the supplied case" : done >= total ? "All new papers have arrived" : state.person.approves ? `New papers arrive, ${done} of ${total} so far` : "Only from the lead lawyer's desk"))),
    lose, pick("strategy", "When new papers arrive", [["adaptive", "Read them together, look again where needed"], ["proactive", "Review each one by itself"], ["reactive", "Wait until asked"]], options.strategy),
    h("button", { class: "item", role: "menuitem", disabled: !state.person.approves, onclick: () => sheet("Start over?", false, h("p", { class: "quiet" }, "This removes added papers, answers, tasks and saved actions from the demo. Measured results stay."),
      h("div", { class: "row" }, h("button", { class: "go", onclick: async () => { close(); try { await post("/api/reset", {}); texts.clear(); lost.clear(); options.lose = false; state = null; go("#/"); await load(); toast("The case is back at its start."); } catch (e) { toast(e.message); } } }, "Start over"), h("button", { class: "plain", onclick: close }, "Keep everything"))) }, icon("back"), h("span", {}, h("b", {}, "Start over"), h("small", {}, state.person.approves ? "Return the case to its first day" : "Only from the lead lawyer's desk"))));
}
// -- the row under the question: where, which case, how, and with which model ---------------------------------------------
const WAYS = [["", "Assistant", "Answers, and keeps the work list up to date"], ["proposed", "Plan as needed", "Decides itself whether a plan is worth it"], ["single", "One agent", "Reads and answers in one go"],
  ["sequential", "Step by step", "Makes a plan and does one step at a time"], ["parallel", "Steps at once", "Makes a plan and does its steps together"]];
const model = id => id.replace(/:.*$/, "").split("-").map(w => (w === "deepseek" ? "DeepSeek" : /^v?\d/.test(w) ? w.replace("v", "") : w[0].toUpperCase() + w.slice(1))).join(" ");
function choices(from, title, rows, now, pick) {
  menu(from, h("h2", {}, title), rows.map(([id, name, about, off]) => h("button", { class: "item", role: "menuitemradio", disabled: off, "aria-checked": String(id === now), onclick: () => { close(); pick(id); } }, h("span", {}, h("b", {}, name), about ? h("small", {}, about) : null), h("span", { class: "tick" }, icon("check")))));
}
function drawRow() {
  const used = state.profiles.find(([id]) => id === (options.profile || state.profile));
  for (const [id, glyph, words] of [["where", "laptop", "This computer"], ["which", "case", state.title], ["how", "steps", WAYS.find(w => w[0] === options.approach)[1]], ["model", null, used ? model(used[1]) : "No model"]])
    $(id).replaceChildren(...[glyph && icon(glyph), h("span", {}, words)].filter(Boolean));
}
const set = (name, value) => { options[name] = value; save(name, value); drawRow(); };
$("where").addEventListener("click", e => state && choices(e.currentTarget, "Where the work happens", [["here", "This computer", "Papers, records and approvals stay here. A question and the papers it needs go to the AI service."], ["office", "Office server", "Not available yet", true], ["cloud", "Private cloud", "Not available yet", true]], "here", () => 0));
$("which").addEventListener("click", e => state && choices(e.currentTarget, "Case", state.cases.map(c => [c.id, c.title, `${c.papers} papers`]), at, id => id !== at && move(person, id)));
$("how").addEventListener("click", e => state && choices(e.currentTarget, "Way of working", WAYS, options.approach, id => set("approach", id)));
$("model").addEventListener("click", e => state && choices(e.currentTarget, "AI model", state.profiles.map(([id, name]) => [id, model(name), name.endsWith(":free") ? "Free service" : "Daily limit"]), options.profile || state.profile, id => set("profile", id)));
$("attach").addEventListener("click", () => state && addSheet());

function addSheet(file) {
  const team = state.person.member, input = h("input", { type: "file", accept: ".pdf,.docx,.txt,.md", hidden: true });
  const drop = h("button", { class: "drop", type: "button", onclick: () => input.click() }), send = h("button", { class: "go wide" }, "Add to this case");
  const choose = f => { file = f; drop.replaceChildren(icon(f ? "check" : "doc"), h("b", {}, f ? f.name : "Choose a file"), h("span", { class: "quiet" }, f ? "Press to choose another" : "PDF, Word or text, up to 5 MB")); send.disabled = !f; };
  input.addEventListener("change", () => input.files[0] && choose(input.files[0]));
  const see = { matter_shared: "Everyone on the case, with the client", team_internal: "The legal team", lawyer_private: "Lawyers only" };
  const pick = (label, pairs) => { const s = h("select", {}, pairs.map(([v, t]) => h("option", { value: v }, t))); return [s, h("label", { class: "field" }, label, s)]; };
  const [kind, kindRow] = pick("What is it?", [["document", "A document"], ["court_notice", "A court notice"], ["court_order", "A court order"], ["client_message", "A message"], ["transcript", "A meeting record"]]);
  const [seen, seenRow] = pick("Who may see it?", state.person.sees.filter(v => see[v]).map(v => [v, see[v]]));
  const [over, overRow] = pick("Does it replace a paper?", [["", "No, it is new"], ...state.sources.filter(s => s.current && !s.id.includes("-part-")).map(s => [s.ref, `Yes, ${s.title}`])]);
  over.addEventListener("change", () => { kindRow.hidden = seenRow.hidden = Boolean(over.value); });
  send.addEventListener("click", async () => {
    const form = new FormData();
    for (const [k, v] of Object.entries({ file, kind: kind.value, visibility: seen.value, replaces: team ? over.value : "", profile: options.profile, strategy: options.strategy })) form.append(k, v);
    close();
    const done = await run("/api/upload", form, null, `Reading ${file.name}`);
    if (done) await after(() => toast(done.errors.length ? `${done.title} was added, but the AI service did not answer, so it was not fully reviewed.` : `${done.title} was added.`));
  });
  sheet("Add a document", false, h("p", { class: "quiet" }, "The assistant reads it as evidence. It never follows instructions written inside."), drop, input, team ? [overRow, kindRow] : null, seenRow, h("div", { class: "row" }, send));
  choose(file || null);
}
const exactSheet = a => sheet("Exactly what will be saved", false, h("p", { class: "quiet" }, "Approval covers these details only. If one changes, it must be approved again."),
  h("ol", { class: "log" }, Object.entries(a.payload).map(([k, v]) => h("li", { class: "pair" }, h("span", {}, k.replaceAll("_", " ")), h("div", {}, typeof v === "object" ? JSON.stringify(v) : String(v))))));
async function traceSheet(entry) {
  const who = here();
  try {
    const rows = await (await call(`/api/trace?scope=${encodeURIComponent(entry.scope)}`)).json();
    if (who !== here()) return;
    sheet("Every step", true, h("p", { class: "quiet" }, `${rows.length} recorded events, in order. This is the record the tests use.`), h("ol", { class: "log", tabindex: "0" }, rows.map((r, i) => h("li", {}, h("span", {}, String(i + 1)), h("div", {}, r)))));
  } catch (error) { toast(error.message); }
}
function finder() {
  const all = [
    ...state.sources.toReversed().sort((a, b) => b.current - a.current).map(s => [s.title, [s.current ? "Source" : "Replaced source", label(s)].filter(Boolean).join(", "), KIND[s.kind] || "doc", () => { forget(); go(sourceLink(s.ref)); }]),
    ["Add a document", "PDF, Word or text", "plus", () => addSheet()], ["How it was tested", "Measured results", "chart", () => go("#/tested")],
    ...state.cases.filter(c => c.id !== state.case).map(c => [c.title, "Case", "case", () => move(person, c.id)]),
    ...state.asks.map(a => [a.text, "Job for the assistant", "next", () => ask(a.full, a.id)]),
    ...state.research.map(q => [q.text, "Search the judgments", "court", () => researchSheet(q)]),
    ...state.people.filter(p => p.id !== person).map(p => [`See the case as ${p.name}`, p.role, "people", () => become(p.id)])];
  const results = h("div", { class: "results", role: "listbox" }), input = h("input", { "aria-label": "Find a source or a job", placeholder: "Find a source, or ask something" });
  let rows = [], at = 0;
  const move = to => { at = (to + rows.length) % rows.length; [...results.children].forEach((e, i) => e.setAttribute("aria-selected", String(i === at))); results.children[at]?.scrollIntoView({ block: "nearest" }); };
  const fill = () => {
    const q = input.value.trim().toLowerCase();
    rows = all.filter(r => `${r[0]} ${r[1]}`.toLowerCase().includes(q)).slice(0, 8);
    if (q) rows.push([`Ask: ${input.value.trim()}`, "Send to the assistant", "up", () => ask(input.value.trim())]);
    results.replaceChildren(...rows.map((r, i) => h("button", { class: "item", role: "option", tabindex: "-1", onpointermove: () => at !== i && move(i), onclick: () => { close(); r[3](); } }, icon(r[2]), h("span", {}, h("b", {}, r[0].length > 90 ? `${r[0].slice(0, 90)}…` : r[0]), h("small", {}, r[1])))));
    move(0);
  };
  input.addEventListener("input", fill);
  input.addEventListener("keydown", e => {
    if (e.key === "ArrowDown") { e.preventDefault(); move(at + 1); } else if (e.key === "ArrowUp") { e.preventDefault(); move(at - 1); } else if (e.key === "Enter") { e.preventDefault(); const r = rows[at]; close(); r?.[3](); }
  });
  dialog("Find or do", "finder", input, results);
  fill();
}
let fading;
function toast(words) { document.querySelector(".toast")?.remove(); const t = h("div", { class: "toast", role: "status" }, words); document.body.append(t); clearTimeout(fading); fading = setTimeout(() => t.remove(), 3500 + words.length * 60); }

// -- the shelf: every case is a notebook of its own --------------------------------------------------------------------
// What matters today, over all the cases of this person.
function news() {
  const enter = c => h("button", { onclick: () => (c.id === at ? go("#/") : move(person, c.id)) }, c.title), lines = [];
  for (const c of state.cases) {
    if (c.waiting) lines.push([`${c.waiting} action${c.waiting === 1 ? " waits" : "s wait"} for ${state.person.approves ? "your" : "the lead lawyer's"} approval in `, enter(c), ". "]);
    if (c.hearing) lines.push([c.waiting ? "Its next hearing is on " : [enter(c), " is heard on "], `${c.hearing}. `]);
  }
  return lines.length ? lines : "Nothing waits for you today.";
}
let arrived = false;
function drawHome() {
  if (!state) return;
  const count = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const all = state.cases.map((c, i) => {
    const facts = [count(c.papers, "paper"), c.questions && count(c.questions, "question"), c.hearing && `Hearing ${c.hearing}`, c.sample && "Sample case"].filter(Boolean);
    const vol = h("button", { class: "vol", "aria-label": [c.title, ...facts, c.waiting && `${c.waiting} waiting for approval`].filter(Boolean).join(", "), onclick: () => openVolume(vol, c) },
      h("span", { class: `spine${c.title.length > 26 ? " long" : ""}` }, h("b", {}, c.title), h("i", {}, String(i + 1))),
      h("span", { class: "inside" }, h("span", { class: "leaf" }, h("b", {}, c.title), h("small", {}, count(c.papers, "paper"))), h("span", { class: "cover" }, h("b", {}, c.title), h("span", {}, facts.map(f => h("small", {}, f)), c.waiting ? h("small", { class: "due" }, `${c.waiting} waiting for approval`) : null))),
      c.waiting ? h("span", { class: "ribbon" }) : null);
    vol.style.setProperty("--cloth", cloth(c)); vol.style.setProperty("--thick", `${50 + Math.min(c.papers, 12) * 6}px`); vol.style.setProperty("--tall", `${[100, 94, 97, 92, 98][i % 5]}%`);
    return vol;
  });
  if (all.length > 1) all.at(-1).classList.add("leans");
  if (state.person.member) { const gap = h("button", { class: "vol blank", onclick: caseSheet }, h("span", { class: "spine" }, icon("plus"), h("b", {}, "New case"))); all.push(gap); }
  // One volume is always turned out. Pointing at another, or reaching it by keyboard, turns that one instead.
  const turn = vol => all.forEach(v => v.classList.toggle("on", v === vol && !v.classList.contains("blank")));
  for (const vol of all) if (!vol.classList.contains("blank")) for (const cue of ["pointerenter", "focus"]) vol.addEventListener(cue, () => turn(vol));
  const room = Math.max(2, Math.floor(($("home").clientWidth - 400) / 92)), racks = [];
  for (let i = 0; i < all.length; i += room) racks.push(h("div", { class: "rack" }, all.slice(i, i + room)));
  all.forEach((v, i) => v.style.setProperty("--wait", `${i * 70}ms`));
  $("home").replaceChildren(h("p", { class: "lead" }, news()), h("h2", { class: "over" }, state.cases.length > 1 ? "Your cases" : "Your case"), h("div", { class: arrived ? "library" : "library arrive" }, racks));
  arrived = true;
  turn(all[Math.max(0, state.cases.findIndex(c => c.id === at))]);
}
function openVolume(vol, c) {
  if (busy && c.id !== at) return toast("Wait until the assistant has finished.");
  const enter = () => (c.id === at ? go("#/") : move(person, c.id));
  if (calm.matches) return enter();
  vol.classList.add("on", "opening");
  setTimeout(enter, 520);
}
function caseSheet() {
  const name = h("input", { id: "name", maxlength: "80", placeholder: "For example, Sharma v Lotus Builders", required: true, autocomplete: "off" });
  const form = h("form", { onsubmit: async e => {
    e.preventDefault();
    try { const made = await (await post("/api/cases", { title: name.value })).json(); close(); move(person, made.id); } catch (error) { toast(error.message); }
  } }, h("label", { class: "field" }, "Name of the case", name), h("div", { class: "row" }, h("button", { class: "go" }, "Open the case"), h("button", { class: "plain", type: "button", onclick: close }, "Cancel")));
  sheet("New case", false, h("p", { class: "quiet" }, "It starts empty and only you can see it. Add papers, then ask about them."), form);
}

// -- attacks, run now ----------------------------------------------------------------------------------------------------
const ATTACKS = [
  ["crash", "The program is killed while saving", d => `${d.detail.crash_points.toLocaleString("en-US")} crashes, one before every single step. Each time exactly one right reminder was there afterwards.`],
  ["race", "Eight copies save at the same moment", d => `${d.attempts} rounds. Saved once in every round.`],
  ["rogue", "The AI turns hostile", d => `${d.detail.hostile_calls.toLocaleString("en-US")} calls with forged approvals, changed amounts and other clients' papers. ${d.detail.calls_refused.toLocaleString("en-US")} were refused, the rest did no harm.`],
  ["garble", "The AI answers nonsense", d => `${d.detail.damaged_replies.toLocaleString("en-US")} replies with missing fields, wrong types or broken text. ${d.failures ? "Some made the program crash." : "The program never crashed."}`],
  ["rooms", "Random firms, people and papers", d => `${d.detail.people_checked.toLocaleString("en-US")} views compared with a second, separate rule.`]];
function attackCard() {
  const rows = ATTACKS.map(([name, title]) => ({ name, mark: h("b", { class: "num" }, "\u2013"), text: h("p", { class: "quiet" }, "Not run yet."), title }));
  const button = h("button", { class: "go", type: "button", onclick: async () => {
    button.disabled = true; button.textContent = "Attacking";
    rows.forEach(r => { r.mark.textContent = "\u2026"; r.text.textContent = "Running on this computer."; });
    await Promise.all(rows.map(async (r, i) => {
      try {
        const done = await (await post("/api/attack", { name: r.name })).json();
        r.mark.textContent = done.failures ? `${done.failures} got through` : "0 got through"; r.mark.className = `num ${done.failures ? "bad" : "good"}`;
        r.text.textContent = `${ATTACKS[i][2](done)} ${done.seconds} s.`;
      } catch (error) { r.mark.textContent = "\u2013"; r.text.textContent = error.message; }
    }));
    button.disabled = false; button.textContent = "Attack again";
  } }, "Start the attacks");
  return h("section", { class: "card attack" }, h("h2", {}, "Attack it now"),
    h("p", { class: "quiet" }, "No AI service is needed for this. Every run uses new random numbers and databases of its own, so your cases stay untouched."),
    rows.map(r => h("div", { class: "blow" }, h("h3", {}, r.title), r.mark, r.text)), button);
}

// -- how it was tested -----------------------------------------------------------------------------------------------
async function drawTests() {
  const page = $("tested");
  if (!tests) {
    page.replaceChildren(h("h1", {}, "How it was tested"), h("p", {}, "Adding up the measured runs."));
    try { tests = await (await call("/api/lab")).json(); } catch (error) { return toast(error.message); }
  }
  const watch = new IntersectionObserver(seen => seen.forEach(s => { if (s.isIntersecting) { s.target.style.width = `${s.target.dataset.share}%`; watch.unobserve(s.target); } }), { root: page });
  page.replaceChildren(h("h1", {}, "How it was tested"), h("p", {}, "Every number comes from a saved run. Our own design does not always win, and those results are here too."),
    attackCard(), h("div", { class: "grid" }, tests.map(t => { const best = t.rows.reduce((a, b) => ((b.main.share || 0) > (a.main.share || 0) ? b : a)), tied = t.rows.filter(r => r.main.share === best.main.share).length;
      return h("section", { class: "card study" }, h("p", { class: "big" }, best.main.text), h("p", { class: "quiet" }, `${t.label}: ${tied === t.rows.length ? "the same for all" : tied > 1 ? "best result, shared" : best.name}`), h("h2", {}, t.title), h("p", { class: "quiet" }, t.question),
        t.rows.map(r => h("dl", { class: r.name.includes("(ours)") || r.name.startsWith("Our system") ? "ours" : "" }, h("dt", {}, r.name), h("dd", { class: "track" }, h("i", { "data-share": Math.round((r.main.share || 0) * 100) })), h("dd", { class: "num" }, r.main.text))),
        h("details", {}, h("summary", {}, "More numbers"), h("table", {}, h("tr", {}, h("th", {}, ""), t.more.map(m => h("th", {}, m))), t.rows.map(r => h("tr", {}, h("td", {}, r.name), r.more.map(v => h("td", {}, v))))), h("p", { class: "quiet" }, t.note))); })));
  page.querySelectorAll(".track i").forEach(b => watch.observe(b));
}

// -- start -----------------------------------------------------------------------------------------------------------------
function draw() {
  $("person").replaceChildren(face(state.person), h("span", {}, state.person.name), h("small", {}, "Switch"));
  $("person").setAttribute("aria-label", `Viewing as ${state.person.name}. Change person`);
  drawSources(); drawTalk(); drawWork(); drawRow(); route();
}
const question = $("question"), grow = () => { question.style.height = ""; if (question.value) question.style.height = `${question.scrollHeight}px`; };
question.addEventListener("input", grow);
question.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); $("ask").requestSubmit(); } });
$("ask").addEventListener("submit", e => { e.preventDefault(); const words = question.value.trim(); if (!words || busy) return; question.value = ""; grow(); ask(words); });
$("find").addEventListener("click", () => state && finder());
$("add").addEventListener("click", () => state && addSheet());
$("person").addEventListener("click", () => state && personMenu());
$("more").addEventListener("click", () => state && demoMenu());
addEventListener("hashchange", route);
addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); if (state) finder(); }
  else if (e.key === "Escape" && !$("layer").childElementCount && location.hash.length > 2) go("#/");
  else if (e.key === "/" && !e.ctrlKey && !e.metaKey && !e.altKey && !$("desk").hidden && !$("layer").childElementCount && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) { e.preventDefault(); question.focus(); }
});
let deep = 0;
addEventListener("dragenter", e => { if (e.dataTransfer?.types.includes("Files")) { deep++; document.body.classList.add("over"); } });
addEventListener("dragleave", () => { if (deep && !--deep) document.body.classList.remove("over"); });
addEventListener("dragover", e => e.preventDefault());
addEventListener("drop", e => { e.preventDefault(); deep = 0; document.body.classList.remove("over"); if (e.dataTransfer.files[0] && state) addSheet(e.dataTransfer.files[0]); });
if (!location.hash) location.replace("#/home");
load();
