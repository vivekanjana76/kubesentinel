/* KubeSentinel dashboard — vanilla JS. Talks to the FastAPI /api endpoints,
   drives the pipeline animation from Server-Sent Events, and renders the RCA
   with a tiny self-contained markdown renderer (no external JS deps). */

"use strict";

const GAUGE_CIRC = 2 * Math.PI * 56; // r=56 in index.html

// Node display metadata + band assignment.
const NODE_META = {
  receive_alert:  { band: "detect", label: "receive", sub: "parse alert" },
  investigate:    { band: "detect", label: "investigate", sub: "logs · events · commits" },
  search_history: { band: "detect", label: "search_history", sub: "pgvector RAG" },
  reason:         { band: "reason", label: "reason · LLM", sub: "diagnosis + confidence" },
  prepare_retry:  { band: "act", label: "prepare_retry", sub: "re-investigate" },
  remediate:      { band: "act", label: "remediate", sub: "patch / open PR" },
  escalate:       { band: "act", label: "escalate", sub: "page on-call" },
  report:         { band: "act", label: "report", sub: "render RCA" },
};

const SEVERITY = {
  OOMKilled: "critical", ImagePullBackOff: "critical",
  HighErrorRate: "warning", HighLatency: "warning",
};

let activeSource = null;
let nodeOrder = [];

// ── helpers ──────────────────────────────────────────────────────────
const $ = (id) => document.getElementById(id);
const el = (tag, cls, html) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (html != null) n.innerHTML = html;
  return n;
};
const esc = (s) => String(s == null ? "" : s)
  .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

// Minimal markdown → HTML (headings, bold, inline + fenced code, lists).
function mdToHtml(md) {
  if (!md) return "";
  const lines = md.replace(/\r\n/g, "\n").split("\n");
  let out = [], inCode = false, inList = false;
  const inline = (t) => esc(t)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  for (let raw of lines) {
    if (raw.trim().startsWith("```")) {
      if (inList) { out.push("</ul>"); inList = false; }
      if (!inCode) { out.push("<pre>"); inCode = true; } else { out.push("</pre>"); inCode = false; }
      continue;
    }
    if (inCode) { out.push(esc(raw)); continue; }
    const h = raw.match(/^(#{1,3})\s+(.*)$/);
    if (h) {
      if (inList) { out.push("</ul>"); inList = false; }
      out.push(`<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`);
      continue;
    }
    if (/^\s*[-*]\s+/.test(raw)) {
      if (!inList) { out.push("<ul>"); inList = true; }
      out.push(`<li>${inline(raw.replace(/^\s*[-*]\s+/, ""))}</li>`);
      continue;
    }
    if (inList) { out.push("</ul>"); inList = false; }
    if (raw.trim() === "") out.push("");
    else out.push(`<p>${inline(raw)}</p>`);
  }
  if (inList) out.push("</ul>");
  if (inCode) out.push("</pre>");
  return out.join("\n");
}

function setMode(mode) {
  const pill = $("mode-pill");
  pill.className = "pill " + (mode === "live" ? "live" : "simulated");
  $("mode-text").textContent = mode;
}

// ── pipeline ─────────────────────────────────────────────────────────
function buildPipeline(order) {
  nodeOrder = order;
  const bands = { detect: $("band-detect"), reason: $("band-reason"), act: $("band-act") };
  Object.values(bands).forEach((b) => (b.innerHTML = ""));
  order.forEach((id) => {
    const m = NODE_META[id];
    if (!m) return;
    const node = el("div", "node " + id);
    node.dataset.node = id;
    node.dataset.state = "pending";
    node.appendChild(el("div", "nm", esc(m.label)));
    node.appendChild(el("div", "sub", esc(m.sub)));
    bands[m.band].appendChild(node);
  });
  // routes
  const routes = $("routes");
  routes.innerHTML = "";
  [["remediate", "remediate ≥0.70"], ["prepare_retry", "re-investigate &lt;0.40"], ["escalate", "escalate"]].forEach(
    ([k, lbl]) => {
      const r = el("div", "route " + k, lbl);
      r.dataset.route = k;
      routes.appendChild(r);
    }
  );
}

function resetPipeline() {
  document.querySelectorAll(".node").forEach((n) => (n.dataset.state = "pending"));
  document.querySelectorAll(".route").forEach((r) => r.classList.remove("hit"));
  setGauge(0, "—");
  $("status-line").textContent = "running…";
  $("diagnosis").textContent = "Investigating…";
  $("fix-slot").innerHTML = "";
  $("rca").innerHTML = "";
  $("rag").innerHTML = '<div class="empty">Retrieving…</div>';
}

function markNode(id, state) {
  const n = document.querySelector(`.node[data-node="${id}"]`);
  if (n) n.dataset.state = state;
}

function setGauge(conf, text) {
  const val = $("gauge-val");
  const offset = GAUGE_CIRC * (1 - Math.max(0, Math.min(1, conf)));
  val.style.strokeDashoffset = offset;
  const color = conf >= 0.7 ? "#74e0a3" : conf >= 0.4 ? "#f59e0b" : "#e88a8a";
  val.style.stroke = conf > 0 ? color : "#2dd4bf";
  $("gauge-num").textContent = text != null ? text : conf.toFixed(2);
}

function renderRunbooks(runbooks) {
  const wrap = $("rag");
  if (!runbooks || !runbooks.length) { wrap.innerHTML = '<div class="empty">No runbooks retrieved.</div>'; return; }
  wrap.innerHTML = "";
  runbooks.forEach((rb) => {
    const item = el("div", "rb");
    item.appendChild(el("div", "head",
      `<span>${esc(rb.title)}</span><span class="src mono">${esc(rb.source_file)}</span>`));
    const bar = el("div", "bar", "<span></span>");
    item.appendChild(bar);
    item.appendChild(el("div", "sim", (rb.similarity).toFixed(2) + " cosine"));
    wrap.appendChild(item);
    requestAnimationFrame(() => { bar.firstChild.style.width = Math.round(rb.similarity * 100) + "%"; });
  });
}

function renderFix(fix) {
  if (!fix) { $("fix-slot").innerHTML = ""; return; }
  const card = el("div", "fixcard");
  card.appendChild(el("div", "row",
    `<span class="badge ${esc(fix.type)}">${esc(fix.type)}</span>
     <span class="target mono">${esc(fix.namespace)}/${esc(fix.target)}</span>`));
  card.appendChild(el("div", "", `<div style="font-size:13px;color:#cdd7e6;margin-bottom:8px;">${esc(fix.description)}</div>`));
  card.appendChild(el("pre", "code mono", esc(fix.command_or_diff)));
  $("fix-slot").innerHTML = "";
  $("fix-slot").appendChild(card);
}

// ── SSE run ──────────────────────────────────────────────────────────
function runScenario(scenario) {
  if (activeSource) { activeSource.close(); activeSource = null; }
  setLauncherDisabled(true);
  resetPipeline();

  const src = new EventSource(`/api/demo/${encodeURIComponent(scenario)}/stream`);
  activeSource = src;

  src.addEventListener("start", (e) => {
    const d = JSON.parse(e.data);
    setMode(d.mode);
    markNode("receive_alert", "active");
  });

  src.addEventListener("node", (e) => {
    const d = JSON.parse(e.data);
    markNode(d.node, "done");
    // advance: light up the next pending node in order
    const idx = nodeOrder.indexOf(d.node);
    for (let i = idx + 1; i < nodeOrder.length; i++) {
      const nn = document.querySelector(`.node[data-node="${nodeOrder[i]}"]`);
      if (nn && nn.dataset.state === "pending") { nn.dataset.state = "active"; break; }
    }
    if (typeof d.confidence === "number" && d.confidence > 0) setGauge(d.confidence);
    if (["remediate", "prepare_retry", "escalate"].includes(d.node)) {
      const r = document.querySelector(`.route[data-route="${d.node}"]`);
      if (r) r.classList.add("hit");
    }
    $("status-line").textContent = d.summary || d.node;
  });

  src.addEventListener("done", (e) => {
    const d = JSON.parse(e.data);
    src.close(); activeSource = null;
    setLauncherDisabled(false);
    setMode(d.mode);
    if (typeof d.confidence === "number") setGauge(d.confidence);
    $("status-line").textContent = "status: " + d.status;
    $("diagnosis").textContent = d.diagnosis || "(no diagnosis)";
    renderFix(d.proposed_fix);
    renderRunbooks(d.runbooks);
    $("rca").innerHTML = mdToHtml(d.final_report || "");
    loadRuns();
  });

  src.onerror = () => {
    src.close(); activeSource = null;
    setLauncherDisabled(false);
    $("status-line").textContent = "stream error — is the server running?";
  };
}

function setLauncherDisabled(disabled) {
  document.querySelectorAll(".scn").forEach((b) => (b.disabled = disabled));
}

// ── boot ─────────────────────────────────────────────────────────────
function buildLauncher(scenarios) {
  const wrap = $("launcher");
  wrap.innerHTML = "";
  scenarios.forEach((s) => {
    const sev = SEVERITY[s] || "warning";
    const btn = el("button", "scn",
      `<span class="sev ${sev}"></span>${esc(s)}<span class="tag">run</span>`);
    btn.addEventListener("click", () => runScenario(s));
    wrap.appendChild(btn);
  });
}

function buildMetrics(m) {
  const cards = [
    [`${m.mttr_median_s}s`, "MTTR (median)"],
    [`${m.tests}`, "tests passing"],
    [`${m.coverage_core_pct}%`, "core coverage"],
    [`${m.rag_similarity_min}–${m.rag_similarity_max}`, "RAG similarity"],
  ];
  const wrap = $("metrics");
  wrap.innerHTML = "";
  cards.forEach(([v, l]) => {
    const c = el("div", "metric");
    c.appendChild(el("b", "", esc(v)));
    c.appendChild(el("span", "", esc(l)));
    wrap.appendChild(c);
  });
}

function loadRuns() {
  fetch("/api/runs").then((r) => r.json()).then((d) => {
    const wrap = $("runs");
    if (!d.runs || !d.runs.length) { wrap.innerHTML = '<div class="empty">No runs yet.</div>'; return; }
    wrap.innerHTML = "";
    d.runs.forEach((run) => {
      const item = el("div", "run-item");
      const t = new Date(run.started_at).toLocaleTimeString();
      item.innerHTML =
        `<span class="s ${esc(run.status)}"></span>
         <span class="scn-n">${esc(run.scenario)}</span>
         <span class="meta">conf ${run.confidence.toFixed(2)} · ${esc(run.mode)} · ${t}</span>`;
      item.addEventListener("click", () => loadRunDetail(run.id));
      wrap.appendChild(item);
    });
  }).catch(() => {});
}

function loadRunDetail(id) {
  fetch(`/api/runs/${id}`).then((r) => r.json()).then((run) => {
    setMode(run.mode);
    setGauge(run.confidence);
    $("status-line").textContent = "status: " + run.status;
    document.querySelectorAll(".node").forEach((n) => (n.dataset.state = "pending"));
    (run.events || []).forEach((ev) => markNode(ev.node, "done"));
    document.querySelectorAll(".route").forEach((r) => r.classList.remove("hit"));
    (run.events || []).forEach((ev) => {
      if (["remediate", "prepare_retry", "escalate"].includes(ev.node)) {
        const r = document.querySelector(`.route[data-route="${ev.node}"]`);
        if (r) r.classList.add("hit");
      }
    });
    $("diagnosis").textContent = run.diagnosis || "(no diagnosis)";
    renderFix(run.proposed_fix);
    renderRunbooks(run.runbooks);
    $("rca").innerHTML = mdToHtml(run.final_report || "");
  }).catch(() => {});
}

function boot() {
  fetch("/api/metrics").then((r) => r.json()).then((m) => {
    setMode(m.mode);
    buildMetrics(m);
    buildLauncher(m.scenarios);
    buildPipeline(m.node_order);
    loadRuns();
  }).catch(() => {
    $("status-line").textContent = "could not reach API";
  });
}

document.addEventListener("DOMContentLoaded", boot);
