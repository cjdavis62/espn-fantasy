// The control page's script: tabs, tasks, reports, suggestions, My team and setup.
const TASK_NAMES = {
  report: "Weekly report", suggestions: "Trades & pickups", league_snapshot: "League snapshot",
  overview: "Rosters & free agents", digest: "Text digest", myteam: "My team",
};
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch {} },
};
let outputs = [];
let pollTimer = null;
let shownJob = null, shownLines = 0;  // the job and log lines already on screen

async function api(path, body) {
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}
const fileUrl = (...parts) => "/files/" + parts.map(encodeURIComponent).join("/");
const ago = (t) => {
  const s = Math.max(0, Date.now() / 1000 - t);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(t * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
};

/* ---------- tabs ---------- */
let setupMode = false;
function route() {
  if (setupMode) return;
  const [tab, ...rest] = (location.hash.slice(1) || "myteam").split("/");
  const name = decodeURIComponent(rest.join("/"));
  for (const t of ["myteam", "run", "reports", "suggestions"]) $(`#tab-${t}`).hidden = t !== tab;
  document.querySelectorAll("header nav a").forEach((a) => {
    a.classList.toggle("on", a.dataset.tab === tab);
    if (a.dataset.tab === tab) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  if (tab === "myteam") showMyTeam();
  if (tab === "reports") showReports(name);
  if (tab === "suggestions") showSuggestions(name);
}
window.addEventListener("hashchange", route);

/* ---------- league header ---------- */
async function loadLeague() {
  try {
    const cfg = await api("/api/config");
    if (cfg.setup) { setupMode = true; showSetup(cfg); return; }
    $("#league-sub").textContent = `League ${cfg.league_id} · ${cfg.season} · loading from ESPN…`;
    const lg = await api("/api/league");
    $("#league-name").textContent = lg.name;
    document.title = lg.name;
    const weeks = lg.completed_weeks;
    $("#league-sub").textContent = weeks.length
      ? `${lg.season} season · ${lg.teams.length} teams · weeks 1–${weeks[weeks.length - 1]} finished`
      : `${lg.season} season · no finished weeks yet`;
    const sel = $("#r-week");
    for (const w of [...weeks].reverse()) sel.insertAdjacentHTML("beforeend", `<option value="${w}">Week ${w}</option>`);
  } catch (e) {
    $("#league-sub").innerHTML = `<span class="error">Couldn't reach the league: ${esc(e.message)}</span>`;
    // Still let a week be chosen: saved weeks work without ESPN.
    const sel = $("#r-week");
    for (let w = 18; w >= 1; w--) sel.insertAdjacentHTML("beforeend", `<option value="${w}">Week ${w}</option>`);
  }
}

/* ---------- messages ---------- */
function notify(message, kind = "error") {
  $("#notice-text").textContent = message;
  $("#notice").classList.toggle("ok", kind === "ok");
  $("#notice").hidden = false;
}
const done = sessionStorage.getItem("setup-done");
if (done) { sessionStorage.removeItem("setup-done"); notify(done, "ok"); }
$("#notice-close").addEventListener("click", () => { $("#notice").hidden = true; });

/* ---------- running tasks ---------- */
document.querySelectorAll("[data-run]").forEach((b) => b.addEventListener("click", () => run(b.dataset.run)));
$("#job-stop").addEventListener("click", () => api("/api/stop", {}).catch(() => {}));
$("#mt-name").value = store.get("manager") || "";

async function run(task) {
  const options = {};
  if (task === "report") {
    options.week = $("#r-week").value;
    options.simulations = Number($("#r-sims").value || 0);
    options.skip_positions = !$("#r-pos").checked;
  } else if (task === "suggestions") {
    options.skip_positions = !$("#s-pos").checked;
  } else if (task === "myteam") {
    options.manager = $("#mt-name").value.trim();
    store.set("manager", options.manager);
  }
  try {
    renderJob(await api("/api/run", { task, options }));
    poll();
  } catch (e) {
    notify(`Couldn't start ${TASK_NAMES[task] || task}: ${e.message}`);
  }
}

function renderJob(job) {
  const box = $("#job");
  if (!job) { box.hidden = true; return; }
  box.hidden = false;
  $("#job-title").textContent = TASK_NAMES[job.task] || job.task;
  const st = $("#job-status");
  st.textContent = { running: "Running", done: "Finished", failed: "Failed", stopped: "Stopped" }[job.status];
  st.className = "pill " + job.status;
  const secs = Math.round((job.finished || Date.now() / 1000) - job.started);
  $("#job-time").textContent = `${secs}s`;
  const log = $("#job-log");
  const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 30;
  if (job.log_from === 0) log.textContent = "";  // a new job, or the whole log
  log.textContent += job.log;
  shownJob = job.id;
  shownLines = job.log_lines;
  if (!log.textContent) log.textContent = "Starting…";  // replaced when the first line arrives (log_from 0)
  if (atBottom) log.scrollTop = log.scrollHeight;
  $("#job-stop").hidden = job.status !== "running";
  const open = $("#job-open");
  open.hidden = !(job.status === "done" && job.output);
  if (job.output) open.href = job.task === "myteam" ? "#myteam" : (job.task === "suggestions" ? "#suggestions/" : "#reports/") + encodeURIComponent(job.output);
  document.querySelectorAll("[data-run]").forEach((b) => (b.disabled = job.status === "running"));
}

async function poll() {
  clearTimeout(pollTimer);
  try {
    const job = await api(`/api/job?job=${shownJob ?? ""}&since=${shownLines}`);
    renderJob(job);
    if (job && job.status === "running") { pollTimer = setTimeout(poll, 700); return; }
    if (job) await refreshOutputs();
  } catch { pollTimer = setTimeout(poll, 2000); }
}

/* ---------- reports ---------- */
async function refreshOutputs() {
  outputs = await api("/api/outputs");
  const [tab, ...rest] = location.hash.slice(1).split("/");
  if (tab === "reports") renderList(decodeURIComponent(rest.join("/")));
  if (tab === "suggestions") showSuggestions(decodeURIComponent(rest.join("/")));
  if ((tab || "myteam") === "myteam") showMyTeam();
}

const GROUPS = [["report", "Weekly reports"], ["suggestions", "Suggestions"], ["myteam", "My team"], ["digest", "Digests"], ["raw", "Raw data"], ["other", "Other"]];
// Readable titles: "report-week13" -> "Weekly report · week 13".
function title(name) {
  const m = /^(report|suggestions|myteam)-week(\d+)$/.exec(name);
  if (!m) return name;
  return `${{ report: "Weekly report", suggestions: "Suggestions", myteam: "My team" }[m[1]]} · week ${m[2]}`;
}
function renderList(selected) {
  const list = $("#out-list");
  if (!outputs.length) { list.innerHTML = `<p class="empty" style="padding:8px">Nothing yet. Run a task first.</p>`; return; }
  list.innerHTML = `<nav aria-label="Saved results">` + GROUPS.map(([kind, heading]) => {
    const week = (o) => Number((/-week(\d+)$/.exec(o.name) || [])[1] || 0);
    const items = outputs.filter((o) => o.kind === kind).sort((x, y) => week(y) - week(x));  // newest week first
    if (!items.length) return "";
    return `<h3>${heading}</h3>` + items.map((o) =>
      `<a href="#reports/${encodeURIComponent(o.name)}" class="${o.name === selected ? "on" : ""}" ${o.name === selected ? 'aria-current="page"' : ""}>${esc(title(o.name))}<small>${ago(o.modified)}</small></a>`
    ).join("");
  }).join("") + `</nav>`;
}

// What each chart shows, for screen readers and as a caption.
const CHARTS = {
  report: "Schedule luck, points per game and strength by position for every team",
  outlook: "Playoff odds now, and after a win or a loss next week",
  power: "Power rankings: each team's rank as of every week",
  schedules: "Schedule randomizer: how often each team finishes in each place with other schedules",
  swap: "Schedule swap: each team's record with every other team's schedule",
  strength: "Strength of schedule: points opponents scored against each team",
  consistency: "Consistency: every weekly score, steadiest team first",
  lineups: "Lineup calls: points left on the bench and lost to injuries",
};
const SECTION_NAMES = { report: "Overview", outlook: "Playoff outlook", power: "Power rankings", schedules: "Schedule randomizer", swap: "Schedule swap",
  strength: "Strength of schedule", consistency: "Consistency", lineups: "Lineup calls", summary: "Summary (text)", analysis: "All data (JSON)" };

// Headline facts from analysis.json, shown above a weekly report.
function glance(a) {
  const name = Object.fromEntries(a.teams.map((t) => [t.id, t.label]));
  const by = (key, dir = 1) => [...a.summary].sort((x, y) => dir * (y[key] - x[key]));
  const lucky = by("luck_wins")[0], unlucky = by("luck_wins", -1)[0], top = by("avg_points")[0];
  const facts = [
    `<li><strong>Top scorer:</strong> ${esc(name[top.team_id])}, ${fmt(top.avg_points)} points per game.</li>`,
    `<li><strong>Luckiest:</strong> ${esc(name[lucky.team_id])}, ${lucky.luck_wins >= 0 ? "+" : ""}${fmt(lucky.luck_wins)} wins more than their scoring earned.</li>`,
    `<li><strong>Unluckiest:</strong> ${esc(name[unlucky.team_id])}, ${fmt(unlucky.luck_wins)} wins.</li>`,
  ];
  const o = a.outlook;
  if (o && o.weeks_left.length) {
    const open = o.teams.filter((t) => t.playoff_odds > 0 && t.playoff_odds < 1);
    const clinched = o.teams.filter((t) => t.playoff_odds === 1).map((t) => name[t.team_id]);
    if (clinched.length) facts.push(`<li><strong>Clinched:</strong> ${clinched.map(esc).join(", ")}.</li>`);
    if (open.length) facts.push(`<li><strong>Still racing:</strong> ${open.map((t) => `${esc(name[t.team_id])} ${pct(t.playoff_odds)}`).join(", ")}.</li>`);
  }
  const s = a.storylines;
  if (s && s.power.length) {
    const moves = [...s.power].sort((x, y) => y.move - x.move);
    let line = `<strong>Power #1:</strong> ${esc(name[s.power[0].team_id])}`;
    if (moves[0].move > 0) line += `; biggest riser ${esc(name[moves[0].team_id])} (up ${moves[0].move})`;
    const faller = moves[moves.length - 1];
    if (faller.move < 0) line += `; biggest faller ${esc(name[faller.team_id])} (down ${-faller.move})`;
    facts.push(`<li>${line}.</li>`);
    if (s.close_games.length) {
      const c = s.close_games[0];
      facts.push(`<li><strong>Clutch:</strong> ${esc(name[c.team_id])} is ${c.wins}-${c.losses} in close games.</li>`);
    }
  }
  if (a.randomizer && a.randomizer.fit) facts.push(`<li><strong>Standings:</strong> ${esc(a.randomizer.fit.verdict)} for random schedules (p = ${a.randomizer.fit.p_value.toFixed(2)}).</li>`);
  return `<section class="glance" aria-label="At a glance"><h3>At a glance</h3><ul>${facts.join("")}</ul></section>`;
}

async function showReports(name) {
  if (!outputs.length) outputs = await api("/api/outputs").catch(() => []);
  if (!name && outputs.length) {
    const first = outputs.find((o) => o.kind === "report") || outputs[0];
    location.replace("#reports/" + encodeURIComponent(first.name));
    return;
  }
  renderList(name);
  const item = outputs.find((o) => o.name === name);
  const v = $("#viewer");
  if (!item) { v.innerHTML = `<p class="empty">${outputs.length ? "Pick something on the left." : ""}</p>`; return; }
  const base = item.folder ? [item.name] : [];
  const files = item.files;
  // Images first, in reading order; then text, tables and JSON.
  const IMAGES = ["report", "outlook", "power", "schedules", "swap", "strength", "consistency", "lineups"];
  const stemOf = (f) => f.name.slice(0, f.name.lastIndexOf("."));
  const order = (f) => {
    const ext = f.name.slice(f.name.lastIndexOf("."));
    const kind = [".png", ".txt", ".csv", ".json"].indexOf(ext);
    const rank = IMAGES.indexOf(stemOf(f));
    return kind * 100 + (rank < 0 ? 50 : rank);
  };
  const sorted = [...files].sort((a, b) => order(a) - order(b));
  const sectionId = (f) => "sec-" + f.name.replace(/[^a-z0-9]/gi, "-");
  const jump = sorted.filter((f) => /\.(png|txt)$/.test(f.name) || f.name === "analysis.json");
  let html = `<h2>${esc(title(item.name))}</h2><div class="sub">Updated ${ago(item.modified)}</div>
    <div class="files" style="margin-top:10px" aria-label="Download files">${files.map((f) => `<a href="${fileUrl(...base, f.name)}" target="_blank">${esc(f.name)}</a>`).join("")}</div>
    <div id="glance"></div>`;
  if (jump.length > 2) html += `<nav class="jump" aria-label="Sections">${jump.map((f) => `<a href="#" data-jump="${sectionId(f)}">${esc(SECTION_NAMES[stemOf(f)] || f.name)}</a>`).join("")}</nav>`;
  if (item.kind === "suggestions") html += `<p style="margin-top:14px"><a href="#suggestions/${encodeURIComponent(item.name)}">View as cards →</a></p>`;
  if (item.kind === "myteam") html += `<p style="margin-top:14px"><a href="#myteam">Open My team →</a></p>`;
  for (const f of sorted) {
    const url = fileUrl(...base, f.name);
    const ext = f.name.slice(f.name.lastIndexOf(".")).toLowerCase();
    html += `<section id="${sectionId(f)}" data-file="${esc(f.name)}"><h3>${esc(f.name)} <a href="${url}" target="_blank">Open</a></h3>`;
    if (ext === ".png" || ext === ".jpg") {
      const alt = CHARTS[stemOf(f)] || f.name;
      html += `<figure><img src="${url}?t=${Math.round(item.modified)}" alt="${esc(alt)}" loading="lazy"><figcaption class="note">${esc(alt)}. The numbers are in the matching .csv below.</figcaption></figure>`;
    } else html += `<div class="loading empty">Loading…</div>`;
    html += `</section>`;
  }
  v.innerHTML = html;
  v.querySelectorAll("[data-jump]").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    const target = document.getElementById(a.dataset.jump);
    target.scrollIntoView({ behavior: "smooth" });
    target.setAttribute("tabindex", "-1");
    target.focus({ preventScroll: true });
  }));
  if (files.some((f) => f.name === "analysis.json")) {
    fetch(fileUrl(...base, "analysis.json") + "?t=" + Math.round(item.modified)).then((r) => r.json())
      .then((a) => { $("#glance").innerHTML = glance(a); }).catch(() => {});
  }
  for (const sec of v.querySelectorAll("section[data-file]")) {
    const f = sec.dataset.file, ext = f.slice(f.lastIndexOf(".")).toLowerCase();
    if (![".txt", ".csv", ".json"].includes(ext)) continue;
    const slot = sec.querySelector(".loading");
    const size = files.find((x) => x.name === f).size;
    if (size > 400000) { slot.textContent = "Large file: use Open."; continue; }
    fetch(fileUrl(...base, f)).then((r) => r.text()).then((text) => {
      if (ext === ".csv") { slot.outerHTML = csvTable(text, f); wireSort(sec); }
      else slot.outerHTML = `<pre class="text" tabindex="0">${esc(ext === ".json" ? prettyJson(text) : text)}</pre>`;
    });
  }
}
function prettyJson(t) { try { return JSON.stringify(JSON.parse(t), null, 2); } catch { return t; } }

function parseCsv(text) {
  const rows = []; let row = [], cell = "", q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) { if (c === '"' && text[i + 1] === '"') { cell += '"'; i++; } else if (c === '"') q = false; else cell += c; }
    else if (c === '"') q = true;
    else if (c === ",") { row.push(cell); cell = ""; }
    else if (c === "\n" || c === "\r") { if (c === "\r" && text[i + 1] === "\n") i++; row.push(cell); rows.push(row); row = []; cell = ""; }
    else cell += c;
  }
  if (cell || row.length) { row.push(cell); rows.push(row); }
  return rows.filter((r) => r.some((c) => c !== ""));
}
const isNum = (s) => s !== "" && !isNaN(Number(s));
function csvTable(text, caption = "") {
  const [head, ...body] = parseCsv(text);
  if (!head) return `<p class="empty">Empty file.</p>`;
  const numeric = head.map((_, j) => body.length && body.every((r) => r[j] === "" || isNum(r[j])));
  const signed = head.map((h) => /^(?!faced).*(vs_league|diff|gain)/.test(h));
  // Signed columns show "+" on gains, so they don't rely on color alone.
  const show = (c, j) => signed[j] && isNum(c) && Number(c) > 0 ? "+" + c : c;
  return `<div class="table-wrap"><table>${caption ? `<caption class="visually-hidden">${esc(caption)}</caption>` : ""}<thead><tr>${head.map((h, j) => `<th scope="col" class="${numeric[j] ? "num" : ""}" data-col="${j}" tabindex="0" aria-sort="none">${esc(h.replace(/_/g, " "))}</th>`).join("")}</tr></thead>
    <tbody>${body.map((r) => `<tr>${r.map((c, j) => {
      const cls = [numeric[j] ? "num" : "", signed[j] && isNum(c) ? (Number(c) > 0 ? "pos" : Number(c) < 0 ? "neg" : "") : ""].join(" ");
      return `<td class="${cls}" data-value="${esc(c)}">${esc(show(c, j))}</td>`;
    }).join("")}</tr>`).join("")}</tbody></table></div>`;
}
function wireSort(root) {
  root.querySelectorAll("th[data-col]").forEach((th) => {
    const sort = () => {
      const tbody = th.closest("table").querySelector("tbody");
      const j = Number(th.dataset.col), dir = th.getAttribute("aria-sort") === "ascending" ? "descending" : "ascending";
      root.querySelectorAll("th[data-col]").forEach((x) => x.setAttribute("aria-sort", "none"));
      th.setAttribute("aria-sort", dir);
      const rows = [...tbody.rows].sort((a, b) => {
        const x = a.cells[j].dataset.value ?? a.cells[j].textContent, y = b.cells[j].dataset.value ?? b.cells[j].textContent;
        const c = isNum(x) && isNum(y) ? Number(x) - Number(y) : x.localeCompare(y);
        return dir === "ascending" ? c : -c;
      });
      rows.forEach((r) => tbody.appendChild(r));
    };
    th.addEventListener("click", sort);
    th.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); sort(); } });
  });
}

/* ---------- setup ---------- */
function showSetup(cfg) {
  document.querySelector("header nav").hidden = true;
  for (const t of ["myteam", "run", "reports", "suggestions"]) $(`#tab-${t}`).hidden = true;
  $("#tab-setup").hidden = false;
  $("#league-sub").textContent = "Setup";
  $("#su-where").textContent = cfg.password_store
    ? "They'll be saved in your system's password store, not in a file."
    : `They'll be saved in ids.txt next to ${cfg.settings_file}. (Install the keyring package to use your system's password store instead.)`;
  $("#su-league").focus();
}
$("#setup-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const button = $("#su-save");
  button.disabled = true;
  button.textContent = "Checking with ESPN…";
  try {
    const r = await api("/api/setup", {
      league: $("#su-league").value, manager: $("#su-manager").value,
      espn_s2: $("#su-s2").value, swid: $("#su-swid").value,
    });
    sessionStorage.setItem("setup-done", r.warning ? `Set up ${r.league}. ${r.warning}` : `Set up ${r.league}.`);
    location.hash = "#myteam";
    location.reload();
  } catch (err) {
    notify(err.message);
    button.disabled = false;
    button.textContent = "Check with ESPN and save";
  }
});

/* ---------- my team ---------- */
// Escaped for HTML ("<1%" would otherwise start a tag).
const pct = (v) => esc(v === null || v === undefined ? "–" : v > 0 && v < 0.005 ? "<1%" : v >= 0.995 && v < 1 ? ">99%" : `${Math.round(v * 100)}%`);
const playerLine = (p) => `<strong>${esc(p.name)}</strong> <span class="note">${esc(p.position)}${p.projected === null ? "" : ` · ${fmt(p.projected)} proj`}</span>${p.injury && p.injury !== "ACTIVE" ? `<span class="badge">${esc(p.injury)}</span>` : ""}`;

async function showMyTeam() {
  if (!outputs.length) outputs = await api("/api/outputs").catch(() => []);
  const body = $("#mt-body");
  const run = outputs.find((o) => o.kind === "myteam" && o.files.some((f) => f.name === "myteam.json"));
  if (!run) {
    $("#mt-updated").textContent = "";
    body.innerHTML = `<div class="card"><h2>Your week at a glance</h2><p class="desc">Who to start, your matchup, your playoff path, pickups and trade ideas, for your team only. Enter your name above (or set <code>manager</code> in league.toml) and press <strong>Refresh my team</strong>.</p></div>`;
    return;
  }
  $("#mt-updated").textContent = `Updated ${ago(run.modified)}`;
  let d;
  try { d = await (await fetch(fileUrl(run.name, "myteam.json") + "?t=" + Math.round(run.modified))).json(); }
  catch { body.innerHTML = `<p class="error" role="alert">Couldn't read myteam.json.</p>`; return; }
  const m = d.matchup, o = d.outlook;
  const matchup = m ? `<div class="card">
      <h2>Week ${d.week}: ${esc(d.team)} v ${esc(m.opponent)}</h2>
      <div class="scoreline"><span><strong>${fmt(m.my_projection)}</strong><small>${esc(d.team)}</small></span><span class="vs">to</span><span><strong>${fmt(m.their_projection)}</strong><small>${esc(m.opponent)}</small></span></div>
      <p class="big ${m.win_probability >= 0.5 ? "pos" : "neg"}">${pct(m.win_probability)} to win</p>
      <p class="note">Projected with both teams' best lineups.</p>
    </div>` : `<div class="card"><h2>Week ${d.week}</h2><p class="empty">No matchup this week.</p></div>`;
  const changes = d.changes.length
    ? `<p class="desc">${fmt(d.current_projection)} projected as set now; <strong>${fmt(d.projection)}</strong> with these changes:</p><ul class="players">${d.changes.map((c) => `<li>Start ${playerLine(c.start)} instead of ${playerLine(c.sit)} <span class="gain pos">+${fmt(c.gain)}</span></li>`).join("")}</ul>`
    : `<p class="desc">Your lineup is already the best by projection (<strong>${fmt(d.projection)}</strong>).</p>`;
  const warnings = d.warnings.length ? `<ul class="players warn">${d.warnings.map((w) => `<li>⚠ ${esc(w)}</li>`).join("")}</ul>` : "";
  const lineup = `<div class="table-wrap"><table><caption class="visually-hidden">Best lineup by projection</caption><thead><tr><th scope="col">Slot</th><th scope="col">Player</th><th scope="col" class="num">Proj</th></tr></thead><tbody>${d.lineup.map((p) => `<tr><td>${esc(p.slot)}</td><td>${esc(p.name)} <span class="note">${esc(p.position)}</span>${p.injury && p.injury !== "ACTIVE" ? `<span class="badge">${esc(p.injury)}</span>` : ""}</td><td class="num">${fmt(p.projected)}</td></tr>`).join("")}</tbody></table></div>`;
  const playoffs = o ? `<div class="card"><h2>Playoff path</h2>
      <p class="big">${pct(o.playoff_odds)} <small>to make the playoffs</small></p>
      <p class="desc">${esc(o.path)}</p>
      <p class="note">First place ${pct(o.first_odds)} · projected ${fmt(o.projected_wins)} wins${o.if_win !== null ? ` · ${pct(o.if_win)} with a win, ${pct(o.if_lose)} with a loss` : ""}</p></div>` : "";
  const pickups = `<div class="card"><h2>Pickups</h2>${d.pickups.length ? `<ul class="players">${d.pickups.map((s) => `<li>${playerLine(s.add)}${s.drop ? ` <span class="note">for ${esc(s.drop.name)}</span>` : ""} <span class="gain pos">+${fmt(s.gain)}/wk</span></li>`).join("")}</ul><p class="note">Points per week added over the rest of the season.</p>` : `<p class="empty">No free agent improves your lineup.</p>`}</div>`;
  const trades = d.trade_note ? `<section class="trades"><h2 class="section">Trade ideas</h2><div class="card"><p class="empty">${esc(d.trade_note)}</p></div></section>` : d.trades.length ? `<section class="trades"><h2 class="section">Trade ideas</h2><div class="grid" style="grid-template-columns: repeat(auto-fit, minmax(min(540px, 100%), 1fr))">${d.trades.map((t) => `<div class="card trade-card"><div class="trade-title">${esc(t.sides[0].team)} <span class="swap" aria-label="trades with">⇄</span> ${esc(t.sides[1].team)}</div><div class="trade-sides">${tradeSide(t.sides[0])}${tradeSide(t.sides[1])}</div></div>`).join("")}</div></section>` : "";
  body.innerHTML = `<div class="grid">${matchup}${playoffs}</div>
    <div class="grid" style="margin-top:16px"><div class="card"><h2>Lineup</h2>${changes}${warnings}${lineup}</div>${pickups}</div>
    <div style="margin-top:16px">${trades}</div>`;
}

/* ---------- suggestions ---------- */
$("#sg-team").addEventListener("change", (e) => { store.set("sg-team", e.target.value); renderSuggestions(); });
$("#sg-run").addEventListener("change", (e) => (location.hash = "#suggestions/" + encodeURIComponent(e.target.value)));
let sgData = null;

async function showSuggestions(name) {
  if (!outputs.length) outputs = await api("/api/outputs").catch(() => []);
  const runs = outputs.filter((o) => o.kind === "suggestions" && o.files.some((f) => f.name === "suggestions.json"));
  const body = $("#sg-body");
  if (!runs.length) { body.innerHTML = `<div class="card"><p class="empty">No suggestions yet. Use <a href="#run">Run → Find trades &amp; pickups</a>.</p></div>`; $("#sg-run").innerHTML = ""; return; }
  const run = runs.find((r) => r.name === name) || runs[0];
  $("#sg-run").innerHTML = runs.map((r) => `<option value="${esc(r.name)}" ${r === run ? "selected" : ""}>${esc(r.name)} (${ago(r.modified)})</option>`).join("");
  try {
    sgData = await (await fetch(fileUrl(run.name, "suggestions.json") + "?t=" + Math.round(run.modified))).json();
  } catch { body.innerHTML = `<p class="error">Couldn't read suggestions.json.</p>`; return; }
  const sel = $("#sg-team"), saved = store.get("sg-team") || "";
  sel.innerHTML = `<option value="">All teams</option>` + sgData.teams.map((t) => `<option value="${esc(t.team)}">${esc(t.team)}</option>`).join("");
  sel.value = sgData.teams.some((t) => t.team === saved) ? saved : "";
  renderSuggestions();
}

function fmt(v, d = 1) { return v === null || v === undefined ? "–" : Number(v).toFixed(d); }
function gain(v) { return `<span class="gain ${v > 0 ? "pos" : ""}">${v > 0 ? "+" : ""}${fmt(v)}</span>`; }
function tradeSide(s) {
  const players = (list) => list.map((p) => `<li><strong>${esc(p.name)}</strong> <span class="note">${esc(p.position)} · ${fmt(p.value)}/gm</span>${p.injury && p.injury !== "ACTIVE" ? `<span class="badge">${esc(p.injury)}</span>` : ""}</li>`).join("");
  const moves = Object.entries(s.by_position).map(([pos, v]) => `${esc(pos)} ${v > 0 ? "+" : ""}${fmt(v)}`).join(", ");
  const roster = s.drop ? `Drops ${esc(s.drop.name)} (${esc(s.drop.position)}) to make room` : s.open_spot ? "Frees a roster spot" : "";
  return `<div class="trade-side">
    <h3>${esc(s.team)} gets</h3>
    <ul class="players">${players(s.gets)}</ul>
    <div class="trade-gain">${gain(s.gain)} <span class="note">points per game to the best lineup</span></div>
    ${moves ? `<div class="note">${moves}</div>` : ""}
    ${roster ? `<div class="note">${roster}</div>` : ""}
  </div>`;
}

function renderTrades() {
  const trades = sgData.trades;
  if (!trades) return "";  // a run from before trade ideas existed
  const intro = `<p class="sub" style="margin:0 0 12px">Rest-of-season value: the average of ESPN's rest-of-season projection and points per game so far. Every trade improves both teams' best lineups and is fair on value over a waiver pickup.</p>`;
  if (!trades.length) return `<section class="trades"><h2 class="section">Suggested trades</h2>${intro}<div class="card"><p class="empty">${esc(sgData.trade_note || "No trade passes every check this week.")}</p></div></section>`;
  return `<section class="trades"><h2 class="section">Suggested trades</h2>${intro}
    <div class="grid" style="grid-template-columns: repeat(auto-fit, minmax(min(540px, 100%), 1fr))">` +
    trades.map((t, k) => `<div class="card trade-card">
      <div class="trade-title"><span class="trade-num">${k + 1}</span>${esc(t.sides[0].team)} <span class="swap" aria-label="trades with">⇄</span> ${esc(t.sides[1].team)}</div>
      <div class="trade-sides">${tradeSide(t.sides[0])}${tradeSide(t.sides[1])}</div>
    </div>`).join("") + `</div></section>`;
}

function renderSuggestions() {
  const team = $("#sg-team").value;
  const teams = sgData.teams.filter((t) => !team || t.team === team);
  $("#sg-body").innerHTML = renderTrades() + `<h2 class="section">Waiver pickups</h2>
    <p class="sub" style="margin:0 0 14px">Week ${sgData.week}. Gain/wk = points per week added to the team's best lineup over ${sgData.periods_left > 1 ? `the ${sgData.periods_left} weeks left` : "this week only"}: this week by projection, later weeks by rest-of-season value.</p>
    <div class="grid" style="grid-template-columns: repeat(auto-fit, minmax(min(760px, 100%), 1fr))">` +
    teams.map((t) => `<div class="card team-card"><h2>${esc(t.team)} <small>${esc(t.team_name)}</small></h2>` +
      (t.suggestions.length ? `<div class="table-wrap"><table><thead><tr>
        <th>Add</th><th class="num" title="Points per week added to the best lineup over the rest of the season">Gain/wk</th><th class="num" title="Projected points added to the best lineup this week">This week</th><th class="num" title="Points per game added on rest-of-season value">Rest of season</th>
        <th class="num" title="Projected points this week">Proj</th><th class="num" title="Points per game this season">Avg</th><th class="num">Owned</th><th>Drop</th></tr></thead><tbody>` +
        t.suggestions.map((s) => `<tr>
          <td><strong>${esc(s.add.name)}</strong> <span class="note">${esc(s.add.position)}</span>${s.add.injury && s.add.injury !== "ACTIVE" ? `<span class="badge">${esc(s.add.injury)}</span>` : ""}
            ${s.note ? `<div class="note">${esc(s.note)}</div>` : ""}</td>
          <td class="num">${s.gain === undefined ? "–" : gain(s.gain)}</td><td class="num">${gain(s.week_gain)}</td><td class="num">${gain(s.season_gain)}</td>
          <td class="num">${fmt(s.add.projected)}</td><td class="num">${fmt(s.add.average)}</td><td class="num">${fmt(s.add.percent_owned, 0)}%</td>
          <td>${s.drop ? `${esc(s.drop.name)} <span class="note">${esc(s.drop.position)}</span>` : `<span class="note">open spot</span>`}</td></tr>`).join("") +
        `</tbody></table></div>` : `<p class="empty">No free agent improves this lineup.</p>`) + `</div>`).join("") + `</div>`;
}

/* ---------- start ---------- */
route();
loadLeague();
api("/api/outputs").then((o) => { outputs = o; route(); }).catch(() => {});
poll();
