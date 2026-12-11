/* Lab Job Scout – dashboard logic. Plain JS, no build step. */
const REPO = "sommon4/sg-lab-job-scout";          // used for the "Run update now" button
const PIN_KEY = "labscout.pins.v1";
const FILT_KEY = "labscout.filters.v1";
const STATUSES = ["Interested", "Applying", "Applied", "Interview", "Offer", "Not for me"];
const FULLNAME = { "NUS": "National University of Singapore", "NTU": "Nanyang Technological University", "A*STAR": "A*STAR Singapore",
  "NHG Health": "NHG Health Singapore", "NUHS": "National University Health System", "SingHealth": "SingHealth" };

let JOBS = [], META = {}, WORK = { employers: {} }, BYID = {};
const F = { q: "", sort: "score", focus: new Set(), sector: new Set(), role: new Set(), hands: new Set(), source: new Set(),
            minPay: "", onlySalary: false, onlyNew: false, showClosed: false };

const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = n => "S$" + Math.round(n).toLocaleString("en-SG");
const todayISO = () => new Date(Date.now() + 8 * 3600e3).toISOString().slice(0, 10);
const daysBetween = (a, b) => Math.round((new Date(b) - new Date(a)) / 864e5);
function store(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { } }
function load(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (e) { return d; } }

/* ---------------- pins ---------------- */
let PINS = load(PIN_KEY, {});
function isPinned(id) { return !!PINS[id]; }
function togglePin(id) {
  if (PINS[id]) delete PINS[id];
  else { const j = BYID[id] || {}; PINS[id] = { status: "Interested", note: "", pinnedAt: todayISO(), snap: { title: j.title, employer: j.employer, url: j.url, salary: j.salary, expiry: j.expiry } }; }
  store(PIN_KEY, PINS); refreshAll();
  if ($("#drawer").classList.contains("on")) openJob(id);
}
function setPin(id, field, val) { if (!PINS[id]) togglePin(id); PINS[id][field] = val; store(PIN_KEY, PINS); renderPins(); renderTiles(); }

/* ---------------- load ---------------- */
async function loadData() {
  const bust = "?t=" + Date.now();
  const [j, m, w] = await Promise.all([
    fetch("data/jobs.json" + bust).then(r => r.json()),
    fetch("data/meta.json" + bust).then(r => r.json()),
    fetch("data/workplaces.json" + bust).then(r => r.json()).catch(() => ({ employers: {} })),
  ]);
  JOBS = j; META = m; WORK = w; BYID = Object.fromEntries(JOBS.map(x => [x.id, x]));
  const u = new Date(META.updated);
  $("#updated").textContent = "updated " + u.toLocaleString("en-SG", { dateStyle: "medium", timeStyle: "short" }) + " SGT";
  buildChips(); refreshAll(); renderTicker(); renderSalary(); renderWork(); renderLinks(); renderAbout();
  const h = location.hash.slice(1); if (h && BYID[decodeURIComponent(h)]) openJob(decodeURIComponent(h));
}

/* ---------------- helpers ---------------- */
const isNew = j => j.first_seen && daysBetween(j.first_seen, todayISO()) <= 7;
const isToday = j => j.first_seen === META.today;
const closingDays = j => j.expiry ? daysBetween(todayISO(), j.expiry.slice(0, 10)) : null;
const payMid = j => j.salary && !j.salary.unit ? (j.salary.min + j.salary.max) / 2 : null;
function payText(s) {
  if (!s) return "";
  if (s.unit) return `${money(s.min)}${s.max > s.min ? "–" + money(s.max) : ""} / ${s.unit.replace("ly", "")}`;
  return s.min === s.max ? money(s.min) + " / mo" : `${money(s.min)} – ${money(s.max)} / mo`;
}
function workplaceFor(emp) {
  const e = (emp || "").toLowerCase(), list = Object.entries(WORK.employers || {});
  for (const [name, w] of list) if ((w.match || [name]).some(m => e === m.toLowerCase())) return [name, w];
  const rx = m => new RegExp("(^|[^\\w-])" + m.toLowerCase().replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "($|[^\\w-])");
  for (const [name, w] of list) if ((w.match || [name]).some(m => rx(m).test(e))) return [name, w];
  return [null, null];
}

/* ---------------- filters ---------------- */
function countBy(fn) { const c = {}; JOBS.filter(j => j.active || F.showClosed).forEach(j => [].concat(fn(j)).forEach(v => c[v] = (c[v] || 0) + 1)); return Object.entries(c).sort((a, b) => b[1] - a[1]); }
function chipGroup(el, key, fn) {
  el.innerHTML = countBy(fn).map(([v, n]) => `<span class="chip ${F[key].has(v) ? "on" : ""}" data-k="${key}" data-v="${esc(v)}">${esc(v)} <small>${n}</small></span>`).join("");
}
function buildChips() {
  chipGroup($("#fFocus"), "focus", j => j.focus);
  chipGroup($("#fSector"), "sector", j => j.sector);
  chipGroup($("#fRole"), "role", j => j.role_family);
  chipGroup($("#fHands"), "hands", j => j.hands_on);
  chipGroup($("#fSource"), "source", j => j.source);
}
document.addEventListener("click", e => {
  const c = e.target.closest(".chip"); if (!c) return;
  const s = F[c.dataset.k]; s.has(c.dataset.v) ? s.delete(c.dataset.v) : s.add(c.dataset.v);
  c.classList.toggle("on"); saveFilters(); renderList();
});
function saveFilters() { store(FILT_KEY, { ...F, focus: [...F.focus], sector: [...F.sector], role: [...F.role], hands: [...F.hands], source: [...F.source] }); }
function restoreFilters() {
  const s = load(FILT_KEY, null); if (!s) return;
  for (const k of ["focus", "sector", "role", "hands", "source"]) F[k] = new Set(s[k] || []);
  for (const k of ["q", "sort", "minPay", "onlySalary", "onlyNew", "showClosed"]) if (k in s) F[k] = s[k];
  $("#q").value = F.q; $("#qm").value = F.q; $("#sort").value = F.sort; $("#minPay").value = F.minPay;
  $("#onlySalary").checked = F.onlySalary; $("#onlyNew").checked = F.onlyNew; $("#showClosed").checked = F.showClosed;
}

function filtered() {
  const q = F.q.trim().toLowerCase();
  let r = JOBS.filter(j => {
    if (!j.active && !F.showClosed) return false;
    if (F.focus.size && !j.focus.some(f => F.focus.has(f))) return false;
    if (F.sector.size && !F.sector.has(j.sector)) return false;
    if (F.role.size && !F.role.has(j.role_family)) return false;
    if (F.hands.size && !F.hands.has(j.hands_on)) return false;
    if (F.source.size && !F.source.has(j.source)) return false;
    if (F.onlySalary && !j.salary) return false;
    if (F.onlyNew && !isNew(j)) return false;
    if (F.minPay && (!j.salary || j.salary.unit || j.salary.max < +F.minPay)) return false;
    if (q) { const hay = (j.title + " " + j.employer + " " + j.techniques.join(" ") + " " + j.focus.join(" ") + " " + (j.description || "")).toLowerCase(); if (!q.split(/\s+/).every(w => hay.includes(w))) return false; }
    return true;
  });
  const by = {
    score: (a, b) => b.score - a.score,
    new: (a, b) => (b.posted || b.first_seen || "").localeCompare(a.posted || a.first_seen || ""),
    salary: (a, b) => (payMid(b) ?? -1) - (payMid(a) ?? -1),
    closing: (a, b) => (closingDays(a) ?? 999) - (closingDays(b) ?? 999),
    market: (a, b) => (b.salary_compare?.diff_pct ?? -999) - (a.salary_compare?.diff_pct ?? -999),
  }[F.sort];
  return r.sort(by);
}

/* ---------------- render: list ---------------- */
function card(j) {
  const cd = closingDays(j), c = j.salary_compare;
  const mk = c && c.diff_pct != null ? `<div class="mk ${c.diff_pct >= 10 ? "up" : c.diff_pct <= -10 ? "down" : "mid"}">${c.diff_pct > 0 ? "▲" : c.diff_pct < 0 ? "▼" : "●"} ${Math.abs(c.diff_pct)}% vs market</div>`
    : c ? `<div class="mk mid">typical ${money(c.p25)}–${money(c.p75)}</div>` : "";
  return `<article class="card ${j.focus.includes("Immunology") ? "immuno" : ""} ${j.active ? "" : "closed"}" data-id="${esc(j.id)}">
    <div><h3>${esc(j.title)}</h3><div class="emp">${esc(j.employer)} · ${esc(j.sector)}${j.location ? " · " + esc(j.location) : ""}</div></div>
    <div class="right"><button class="star ${isPinned(j.id) ? "on" : ""}" data-pin="${esc(j.id)}" title="Pin to my tracker">${isPinned(j.id) ? "★" : "☆"}</button>
      <div class="pay ${j.salary ? "" : "none"}">${j.salary ? payText(j.salary) : "Salary not stated"}</div>${mk}</div>
    <div class="meta">
      ${isToday(j) ? '<span class="b new">NEW TODAY</span>' : isNew(j) ? '<span class="b new" style="opacity:.8">NEW</span>' : ""}
      ${!j.active ? `<span class="b closed">Closed ${esc(j.closed_on || "")}</span>` : ""}
      ${cd != null && cd <= 7 && j.active ? `<span class="b closing">Closes in ${cd} d</span>` : ""}
      ${j.focus.map(f => `<span class="b ${f === "Immunology" ? "im" : ""}">${esc(f)}</span>`).join("")}
      <span class="b ${j.hands_on === "High" ? "hi" : j.hands_on === "Low" ? "lo" : ""}">Hands-on: ${esc(j.hands_on)}</span>
      <span class="b">${esc(j.role_family)}</span>
      ${j.techniques.slice(0, 4).map(t => `<span class="b">${esc(t)}</span>`).join("")}
      <span class="b" title="Source">${esc(j.source)}</span>
    </div></article>`;
}
function renderList() {
  const r = filtered();
  $("#rcount").textContent = `${r.length} job${r.length === 1 ? "" : "s"} shown · ${JOBS.filter(j => j.active).length} open in total`;
  $("#list").innerHTML = r.length ? r.map(card).join("") : '<div class="empty">No jobs match these filters.</div>';
  const nF = F.focus.size + F.sector.size + F.role.size + F.hands.size + F.source.size + (F.minPay ? 1 : 0) + F.onlySalary + F.onlyNew + F.showClosed;
  $("#fCount").textContent = nF || ""; $("#fDone").textContent = `Show ${r.length} job${r.length === 1 ? "" : "s"}`;
}
document.addEventListener("click", e => {
  const p = e.target.closest("[data-pin]"); if (p) { e.stopPropagation(); togglePin(p.dataset.pin); return; }
  const c = e.target.closest(".card,.mini,[data-open]"); if (c) openJob(c.dataset.id || c.dataset.open);
});

/* ---------------- render: tiles + ticker ---------------- */
function renderTiles() {
  const act = JOBS.filter(j => j.active);
  const t = [
    ["hl", act.length, "Open jobs", () => { resetF(); }],
    ["", act.filter(isToday).length, "New today", () => { resetF(); F.onlyNew = true; $("#onlyNew").checked = true; F.sort = "new"; $("#sort").value = "new"; }],
    ["im", act.filter(j => j.focus.includes("Immunology")).length, "Immunology", () => { resetF(); F.focus.add("Immunology"); }],
    ["", act.filter(j => j.hands_on === "High").length, "High hands-on", () => { resetF(); F.hands.add("High"); }],
    ["wa", act.filter(j => { const d = closingDays(j); return d != null && d <= 7; }).length, "Closing ≤ 7 days", () => { resetF(); F.sort = "closing"; $("#sort").value = "closing"; }],
    ["", Object.keys(PINS).length, "Pinned", () => showTab("pins")],
  ];
  $("#tiles").innerHTML = t.map(([c, n, l], i) => `<div class="tile ${c}" data-tile="${i}"><div class="n">${n}</div><div class="l">${l}</div></div>`).join("");
  $("#tiles").onclick = e => { const el = e.target.closest(".tile"); if (!el) return; t[+el.dataset.tile][3](); if (t[+el.dataset.tile][2] !== "Pinned") { showTab("jobs"); buildChips(); renderList(); saveFilters(); } };
  $("#pinCount").textContent = Object.keys(PINS).length;
}
function renderTicker() {
  const items = (META.news || []).map(n => `<span class="t-${n.type}" ${n.id ? `data-open="${esc(n.id)}"` : ""}>${esc(n.text)}</span>`);
  const t = $("#ttrack"); t.innerHTML = (items.join("") || "<span>No news yet.</span>").repeat(2);
  requestAnimationFrame(() => { t.style.animationDuration = Math.max(20, t.scrollWidth / 2 / 70) + "s"; });
}

/* ---------------- drawer ---------------- */
function salaryBar(j) {
  const c = j.salary_compare; if (!c) return '<p class="muted">Not enough salary data for this role level yet.</p>';
  const s = j.salary && !j.salary.unit ? j.salary : null;
  const lo = Math.min(c.min, s ? s.min : c.min) * 0.9, hi = Math.max(c.max, s ? s.max : c.max) * 1.05;
  const x = v => ((v - lo) / (hi - lo) * 100).toFixed(1) + "%";
  const ticks = [c.p25, c.median, c.p75];
  return `<div class="sbar"><div class="track"></div>
      <div class="iqr" style="left:${x(c.p25)};width:calc(${x(c.p75)} - ${x(c.p25)})"></div>
      <div class="med" style="left:${x(c.median)}"></div>
      ${s ? `<div class="job" style="left:${x(s.min)};width:max(10px,calc(${x(s.max)} - ${x(s.min)}))"></div>` : ""}
      ${ticks.map(v => `<div class="ax" style="left:${x(v)}">${money(v)}</div>`).join("")}</div>
    <div class="legend" style="margin-top:18px"><i style="background:var(--accent2);border:1px solid var(--accent)"></i>middle 50% of ${esc(c.family)} posts (n=${c.n})<i style="background:var(--accent)"></i>median ${money(c.median)}${s ? '<i style="background:#d9480f"></i>this job' : ""}</div>
    <p style="margin:8px 0 0"><b>${esc(c.label)}</b>${c.diff_pct != null ? ` — the middle of this job's range is ${Math.abs(c.diff_pct)}% ${c.diff_pct >= 0 ? "above" : "below"} the median.` : "."}</p>`;
}
function workBox(emp) {
  const [name, w] = workplaceFor(emp);
  const full = FULLNAME[emp] || FULLNAME[name] || emp;
  const q = encodeURIComponent, rq = q(`"${full}" working`);
  const links = `<div class="rlinks">
     <a target="_blank" rel="noopener" href="https://www.glassdoor.sg/Search/results.htm?keyword=${q(full)}">Glassdoor search</a>
     <a target="_blank" rel="noopener" href="https://www.google.com/search?q=${q(`site:sg.jobstreet.com/companies "${full}" reviews`)}">Jobstreet reviews</a>
     <a target="_blank" rel="noopener" href="https://www.reddit.com/r/singapore/search/?q=${rq}&restrict_sr=1">Reddit r/singapore</a>
     <a target="_blank" rel="noopener" href="https://www.reddit.com/r/askSingapore/search/?q=${q(full)}&restrict_sr=1">r/askSingapore</a>
     <a target="_blank" rel="noopener" href="https://www.reddit.com/r/labrats/search/?q=${q(full)}&restrict_sr=1">r/labrats</a>
     <a target="_blank" rel="noopener" href="https://www.google.com/search?q=${q(`site:reddit.com "${full}" work OR lab OR research`)}">All Reddit (Google)</a></div>`;
  if (!w) return `<p class="muted">No saved review notes for this employer. Use these searches:</p>${links}`;
  return `${w.ratings.map(r => `<div class="rate"><span class="st">★ ${r.rating}</span><a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.site)}</a><span class="muted">${esc(r.count)} · ${esc(r.recommend || "")}</span></div>`).join("")}
    ${w.sub_scores ? `<div class="muted" style="font-size:12px">${esc(w.sub_scores)}</div>` : ""}
    <div class="pc" style="margin-top:8px"><div class="pros"><b>Reviewers like</b><ul>${w.themes_good.map(t => `<li>${esc(t)}</li>`).join("")}</ul></div>
    <div class="cons"><b>Reviewers warn</b><ul>${w.themes_bad.map(t => `<li>${esc(t)}</li>`).join("")}</ul></div></div>
    <p class="muted" style="font-size:12px;margin:8px 0 0">Ratings captured ${esc(WORK.captured)} (${esc(name)} group). Ratings mix all job types, not only lab staff. Open the links for current numbers.</p>${links}`;
}
function openJob(id) {
  const j = BYID[id] || (PINS[id] && { id, ...PINS[id].snap, missing: true }); if (!j) return;
  history.replaceState(null, "", "#" + encodeURIComponent(id));
  if (j.missing) {
    $("#dbody").innerHTML = `<div class="dtop"><h2>${esc(j.title)}</h2><button class="close" onclick="closeJob()">✕</button></div><p>${esc(j.employer)}</p>
      <p class="muted">This pinned job is no longer in the data file (closed more than 45 days ago).</p><a class="btn" href="${esc(j.url)}" target="_blank">Open original post</a>`;
  } else {
    const p = PINS[id], ai = j.ai, cd = closingDays(j);
    const facts = [
      ["Salary", j.salary ? payText(j.salary) + (j.salary.source ? ` <span class="muted">(${esc(j.salary.source)})</span>` : "") : "Not stated"],
      ["Role level", esc(j.role_family)], ["Contract", esc(j.contract)], ["Lowest degree accepted", esc(j.degree)],
      ["Experience", j.min_years != null ? `${j.min_years}+ years` : "Not stated"], ["Hands-on lab", esc(j.hands_on)],
      ["Posted", esc(j.posted || "?") + (j.original_posted && j.original_posted !== j.posted ? ` (first ${esc(j.original_posted)})` : "")],
      ["Closes", j.expiry ? esc(j.expiry.slice(0, 10)) + (cd != null ? ` (${cd} d)` : "") : "Not stated"],
      ["Competition", j.applications != null ? `${j.applications} applications · ${j.views ?? "?"} views` : "Not shown by source"],
      ["Tracked since", `${esc(j.first_seen)} · last seen ${esc(j.last_seen)}`],
    ];
    $("#dbody").innerHTML = `
      <div class="dtop"><div><h2>${esc(j.title)}</h2><div class="muted">${esc(j.employer)} · ${esc(j.sector)}${j.location ? " · " + esc(j.location) : ""}${j.district ? " · " + esc(j.district) : ""}</div></div>
        <div style="display:flex;gap:6px"><button class="star ${isPinned(id) ? "on" : ""}" data-pin="${esc(id)}">${isPinned(id) ? "★" : "☆"}</button><button class="close" onclick="closeJob()">✕</button></div></div>
      <div style="margin:12px 0;display:flex;gap:8px;flex-wrap:wrap">
        <a class="btn apply" href="${esc(j.url)}" target="_blank" rel="noopener">Open / apply on ${esc(j.source)} ↗</a>
        ${(j.also_on || []).map(a => `<a class="btn" href="${esc(a.url)}" target="_blank" rel="noopener">Also on ${esc(a.source)} ↗</a>`).join("")}
        ${!j.active ? `<span class="b closed">Closed ${esc(j.closed_on || "")}</span>` : ""}
      </div>
      <div class="box"><h4>My tracker</h4><div class="tracker">
        <select onchange="setPin('${esc(id)}','status',this.value)">${(p ? [] : ['<option value="" selected>— not pinned —</option>']).concat(STATUSES.map(s => `<option ${p && p.status === s ? "selected" : ""}>${s}</option>`)).join("")}</select>
        <textarea rows="2" placeholder="Notes: contact, deadline, questions…" onchange="setPin('${esc(id)}','note',this.value)">${esc(p ? p.note : "")}</textarea></div></div>
      ${ai ? `<div class="box"><h4>AI summary <span class="muted" style="text-transform:none">(${esc(ai.model)}, ${esc(ai.date)}) · fit: <b>${esc(ai.fit)}</b></span></h4>
        <p>${esc(ai.summary)}</p>${ai.fit_reason ? `<p class="muted">${esc(ai.fit_reason)}</p>` : ""}
        <div class="pc"><div><b>Main duties</b><ul>${(ai.duties || []).map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>
        <div><b>Must have</b><ul>${(ai.must_have || []).map(x => `<li>${esc(x)}</li>`).join("")}</ul></div></div></div>` : ""}
      <div class="box"><h4>Pros and cons</h4><div class="pc">
        <div class="pros"><b>Pros</b><ul>${[...(ai?.pros || []), ...j.pros].map(x => `<li>${esc(x)}</li>`).join("") || "<li>—</li>"}</ul></div>
        <div class="cons"><b>Cons / check</b><ul>${[...(ai?.cons || []), ...j.cons].map(x => `<li>${esc(x)}</li>`).join("") || "<li>—</li>"}</ul></div></div>
        <p class="muted" style="font-size:12px;margin:8px 0 0">${ai ? "AI items first, then rule-based items." : "Rule-based, from the post text, salary data and source data."}</p></div>
      <div class="box"><h4>Salary compared with similar posts</h4>${salaryBar(j)}</div>
      <div class="grid2">${facts.map(([k, v]) => `<div class="fact"><div class="k">${k}</div>${v}</div>`).join("")}</div>
      <div class="box"><h4>Techniques found</h4>${j.techniques.map(t => `<span class="b">${esc(t)}</span>`).join(" ") || '<span class="muted">None detected</span>'}
        ${j.skills?.length ? `<p class="muted" style="margin:8px 0 0;font-size:12px">Skills tagged by employer: ${j.skills.map(esc).join(", ")}</p>` : ""}</div>
      <div class="box"><h4>Workplace reviews</h4>${workBox(j.employer)}</div>
      <div class="box"><h4>Full job description</h4><div class="desc">${esc(j.description || "No description in source.")}</div></div>`;
  }
  $("#drawer").classList.add("on"); $("#shade").classList.add("on");
}
function closeJob() { $("#drawer").classList.remove("on"); $("#shade").classList.remove("on"); history.replaceState(null, "", location.pathname); }
$("#shade").onclick = closeJob; document.addEventListener("keydown", e => { if (e.key === "Escape") { closeJob(); openFilters(false); } });

/* ---------------- pins tab ---------------- */
function renderPins() {
  const cols = STATUSES.map(s => {
    const ids = Object.keys(PINS).filter(id => PINS[id].status === s);
    return `<div class="col"><h3>${s} (${ids.length})</h3>${ids.map(id => {
      const j = BYID[id], sn = PINS[id].snap || {}; const t = j || sn;
      const cd = j ? closingDays(j) : null;
      return `<div class="mini" data-id="${esc(id)}"><b>${esc(t.title)}</b><small>${esc(t.employer)}${t.salary ? " · " + payText(t.salary) : ""}</small>
        ${j && !j.active ? '<div><span class="b closed">Closed</span></div>' : !j ? '<div><span class="b closed">Removed from data</span></div>' : cd != null && cd <= 7 ? `<div><span class="b closing">Closes in ${cd} d</span></div>` : ""}
        ${PINS[id].note ? `<div class="note">${esc(PINS[id].note)}</div>` : ""}</div>`;
    }).join("") || '<div class="muted" style="font-size:12px">—</div>'}</div>`;
  });
  $("#kanban").innerHTML = Object.keys(PINS).length ? cols.join("") : '<div class="empty">No pins yet. Press ☆ on a job to pin it.</div>';
}
$("#btnExport").onclick = () => {
  const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([JSON.stringify(PINS, null, 1)], { type: "application/json" }));
  a.download = `lab-job-pins-${todayISO()}.json`; a.click();
};
$("#fileImport").onchange = async e => {
  const f = e.target.files[0]; if (!f) return;
  try { const d = JSON.parse(await f.text()); PINS = { ...PINS, ...d }; store(PIN_KEY, PINS); refreshAll(); alert(`Imported ${Object.keys(d).length} pins.`); }
  catch (err) { alert("This file is not a valid pins export."); }
};

/* ---------------- salary tab ---------------- */
function renderSalary() {
  const bm = Object.entries(META.benchmarks || {}).filter(([, v]) => v.n >= 3).sort((a, b) => a[1].median - b[1].median);
  if (!bm.length) { $("#salaryChart").innerHTML = '<p class="muted">No data yet.</p>'; return; }
  const lo = Math.min(...bm.map(([, v]) => v.p25)) * 0.8, hi = Math.max(...bm.map(([, v]) => v.p75)) * 1.1;
  const x = v => ((v - lo) / (hi - lo) * 100).toFixed(1) + "%";
  $("#salaryChart").innerHTML = `<div class="schart">${bm.map(([k, v]) => `<div class="srow"><div><b>${esc(k)}</b> <span class="muted">n=${v.n}</span></div>
    <div class="sbar" style="margin:0"><div class="track"></div><div class="iqr" style="left:${x(v.p25)};width:calc(${x(v.p75)} - ${x(v.p25)})"></div><div class="med" style="left:${x(v.median)}"></div></div>
    <div class="muted" style="font-size:12px">${money(v.p25)} – ${money(v.p75)}</div></div>`).join("")}</div>`;
  $("#salaryTable").innerHTML = `<table><tr><th>Role level</th><th class="num">Posts</th><th class="num">Lowest</th><th class="num">25th pct</th><th class="num">Median</th><th class="num">75th pct</th><th class="num">Highest</th><th class="num">Open jobs now</th></tr>
    ${bm.map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${v.n}</td><td class="num">${money(v.min)}</td><td class="num">${money(v.p25)}</td><td class="num"><b>${money(v.median)}</b></td><td class="num">${money(v.p75)}</td><td class="num">${money(v.max)}</td>
    <td class="num"><a href="#" data-role="${esc(k)}">${JOBS.filter(j => j.active && j.role_family === k).length}</a></td></tr>`).join("")}</table>
    <p class="muted">Monthly pay in S$, middle of each post's range. Salary pool: ${META.salary_pool_size} posts. "Other lab role" mixes many titles, so read it with care.</p>`;
  $("#salaryTable").onclick = e => { const a = e.target.closest("[data-role]"); if (!a) return; e.preventDefault(); resetF(); F.role.add(a.dataset.role); showTab("jobs"); buildChips(); renderList(); };
}

/* ---------------- workplaces tab ---------------- */
function renderWork() {
  $("#workNote").innerHTML = `Ratings were collected by web search on ${esc(WORK.captured)}. Glassdoor and Reddit block automatic reading, so the daily update does not refresh them — the links always open the live page. Every employer in the job list also has Glassdoor and Reddit search links in its job detail.`;
  const counts = {}; JOBS.filter(j => j.active).forEach(j => { const [n] = workplaceFor(j.employer); const key = n || j.employer; counts[key] = (counts[key] || 0) + 1; });
  const named = Object.entries(WORK.employers || {}).sort((a, b) => (counts[b[0]] || 0) - (counts[a[0]] || 0));
  const others = Object.entries(counts).filter(([k]) => !(k in (WORK.employers || {}))).sort((a, b) => b[1] - a[1]).slice(0, 24);
  $("#workList").innerHTML = named.map(([k]) => `<div class="wcard"><h3>${esc(k)} <span class="pill">${counts[k] || 0} open</span></h3>${workBox(k)}</div>`).join("")
    + others.map(([k, n]) => `<div class="wcard"><h3>${esc(k)} <span class="pill">${n} open</span></h3>${workBox(k)}</div>`).join("");
}

/* ---------------- links + about ---------------- */
function renderLinks() { $("#links").innerHTML = (META.quick_links || []).map(l => `<a href="${esc(l.url)}" target="_blank" rel="noopener">${esc(l.name)} ↗</a>`).join(""); }
function renderAbout() {
  const s = META.sources || {};
  $("#about").innerHTML = `<h2>How it works</h2>
   <ol><li>Every day at about 07:10 Singapore time a GitHub Action runs <code>scraper/scout.py</code>.</li>
   <li>It searches MyCareersFuture, NUS, A*STAR, SingHealth, NHG Health and NTU with about 30 lab and immunology search words.</li>
   <li>It scores each post for immunology, molecular-biology techniques and hands-on lab words. Posts with a low score or a non-lab title are dropped.</li>
   <li>Postdoc / Research Fellow jobs and jobs that accept <b>only a PhD</b> are removed${META.removed_for_degree ? ` (last run: ${Object.entries(META.removed_for_degree).map(([k, v]) => v + " × " + esc(k)).join(", ")})` : ""}. Jobs that accept a Bachelor or Master's degree stay, even if they mention a PhD.</li>
   <li>It reads salary (MyCareersFuture always shows it), contract, degree, experience and techniques, and compares the salary with similar posts.</li>
   <li>Jobs that disappear from the search are checked one by one. A job is marked <b>closed</b> only if its page is gone or expired.</li>
   <li>It saves the result to <code>data/jobs.json</code>; this page reads that file.</li></ol>
   <p>To update now, press <b>▶ Run update now</b>, then <b>Run workflow</b> on GitHub. The page shows the new data after about 5 minutes (press ↻ Reload data).</p>
   <p>Optional: add a repository secret <code>ANTHROPIC_API_KEY</code> to get an AI summary, duties and pros/cons for each new job. AI is ${META.ai_enabled ? "<b>on</b>" : "<b>off</b>"} now.</p>
   <h3>Last run</h3><table><tr><th>Source</th><th class="num">Posts read</th><th class="num">Kept (lab match)</th></tr>
   ${Object.entries(s).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="num">${v.fetched}</td><td class="num">${v.kept || 0}</td></tr>`).join("")}</table>
   <p class="muted">Run took ${META.run_seconds} s. ${META.counts?.new_today} new, ${META.counts?.closed_today} closed, ${META.counts?.tracked} tracked in total.</p>
   <details><summary>Run log</summary><div class="log">${esc((META.log || []).join("\n"))}</div></details>`;
}

/* ---------------- tabs + wiring ---------------- */
function showTab(t) {
  document.querySelectorAll(".tabs button").forEach(b => b.classList.toggle("on", b.dataset.tab === t));
  document.querySelectorAll(".tab").forEach(s => s.classList.toggle("on", s.id === "tab-" + t));
  if (t === "pins") renderPins();
}
$("#tabs").onclick = e => { const b = e.target.closest("button"); if (b) showTab(b.dataset.tab); };
function resetF() { for (const k of ["focus", "sector", "role", "hands", "source"]) F[k].clear(); Object.assign(F, { q: "", minPay: "", onlySalary: false, onlyNew: false, showClosed: false, sort: "score" }); restoreInputs(); }
function restoreInputs() { $("#qm").value = F.q; $("#q").value = F.q; $("#sort").value = F.sort; $("#minPay").value = F.minPay; $("#onlySalary").checked = F.onlySalary; $("#onlyNew").checked = F.onlyNew; $("#showClosed").checked = F.showClosed; }
function refreshAll() { renderTiles(); renderList(); renderPins(); }
$("#q").oninput = e => { F.q = e.target.value; $("#qm").value = F.q; saveFilters(); renderList(); };
$("#qm").oninput = e => { F.q = e.target.value; $("#q").value = F.q; saveFilters(); renderList(); };
const openFilters = on => { document.body.classList.toggle("fopen", on); };
$("#btnFilters").onclick = () => openFilters(true);
$("#fClose").onclick = $("#fDone").onclick = () => { openFilters(false); window.scrollTo({ top: $("#tab-jobs").offsetTop - 8 }); };
$("#sort").onchange = e => { F.sort = e.target.value; saveFilters(); renderList(); };
$("#minPay").oninput = e => { F.minPay = e.target.value; saveFilters(); renderList(); };
for (const k of ["onlySalary", "onlyNew", "showClosed"]) $("#" + k).onchange = e => { F[k] = e.target.checked; saveFilters(); buildChips(); renderList(); };
$("#clearF").onclick = () => { resetF(); saveFilters(); buildChips(); renderList(); };
$("#btnReload").onclick = () => loadData();
$("#btnRun").href = `https://github.com/${REPO}/actions/workflows/daily.yml`;
const setTheme = t => { document.documentElement.dataset.theme = t; store("labscout.theme", t); };
setTheme(load("labscout.theme", matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
$("#btnTheme").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");

restoreFilters();
loadData().catch(err => { $("#list").innerHTML = `<div class="empty">Could not load data/jobs.json (${esc(err.message)}). The first daily run may not have finished yet.</div>`; });
