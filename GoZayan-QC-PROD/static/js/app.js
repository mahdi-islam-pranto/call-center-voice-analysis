/* GoZayaan Call QC - QA evaluator frontend (vanilla JS, talks to the same-origin API). */
(() => {
  "use strict";

  // ---------------------------------------------------------------------------
  // Small helpers
  // ---------------------------------------------------------------------------
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const store = {
    get(k, fallback) { try { const v = localStorage.getItem("gzqc." + k); return v == null ? fallback : JSON.parse(v); } catch { return fallback; } },
    set(k, v) { try { localStorage.setItem("gzqc." + k, JSON.stringify(v)); } catch { /* private mode */ } },
  };
  const fmtSize = (b) => (b > 1048576 ? (b / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(b / 1024)) + " KB");
  const fmtDur = (s) => { if (s == null) return "—"; s = Math.round(s); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
  const fmtNum = (n) => (n == null ? "—" : Number(n).toLocaleString(undefined, { maximumFractionDigits: 2 }));
  const tsToSec = (t) => { const p = String(t || "").split(":").map(Number); if (p.some(isNaN)) return 0; return p.reduce((a, x) => a * 60 + x, 0); };
  const recIdFromName = (name) => { const runs = name.replace(/\.[^.]+$/, "").match(/\d{5,}/g); return runs ? runs.reduce((a, b) => (b.length > a.length ? b : a)) : ""; };
  const scoreColor = (pct) => (pct >= 80 ? "var(--good)" : pct >= 60 ? "#E8A33B" : "var(--bad)");
  const ratingOf = (pts) => (pts >= 1 ? "good" : pts >= 0.5 ? "average" : "bad");
  const RATING_LABEL = { good: "Good", average: "Average", bad: "Bad" };
  const icon = {
    file: '<svg viewBox="0 0 24 24"><path d="M12 3v10.6A4 4 0 1 0 14 17V7h4V3z"/></svg>',
    x: '<svg viewBox="0 0 24 24"><path d="M6.4 5 5 6.4 10.6 12 5 17.6 6.4 19l5.6-5.6 5.6 5.6 1.4-1.4-5.6-5.6L19 6.4 17.6 5 12 10.6z"/></svg>',
    chev: '<svg class="crit__chev" viewBox="0 0 24 24"><path d="M7.4 8.6 12 13.2l4.6-4.6L18 10l-6 6-6-6z"/></svg>',
    flag: '<svg viewBox="0 0 24 24"><path d="M5 21V4h9l.4 2H20v10h-7l-.4-2H7v7z"/></svg>',
    check: '<svg viewBox="0 0 24 24"><path d="m9 16.2-4.2-4.2-1.4 1.4L9 19 21 7l-1.4-1.4z"/></svg>',
    alert: '<svg viewBox="0 0 24 24"><path d="M1 21h22L12 2zm12-3h-2v-2h2zm0-4h-2v-4h2z"/></svg>',
  };

  function toast(msg, kind = "") {
    const el = document.createElement("div");
    el.className = "toast" + (kind ? " toast--" + kind : "");
    el.textContent = msg;
    $("#toasts").appendChild(el);
    setTimeout(() => { el.style.opacity = "0"; el.style.transition = "opacity .3s"; setTimeout(() => el.remove(), 300); }, kind === "error" ? 6000 : 3500);
  }

  // ---------------------------------------------------------------------------
  // API (optional X-API-Key, asked for on 401)
  // ---------------------------------------------------------------------------
  let keyPrompt = null;
  function askKey() {
    if (keyPrompt) return keyPrompt;
    const dlg = $("#keyDialog");
    $("#keyInput").value = store.get("apiKey", "");
    keyPrompt = new Promise((resolve) => {
      dlg.addEventListener("close", function onClose() {
        dlg.removeEventListener("close", onClose);
        keyPrompt = null;
        if (dlg.returnValue === "ok" && $("#keyInput").value.trim()) {
          store.set("apiKey", $("#keyInput").value.trim());
          $("#keyBtn").hidden = false;
          resolve(true);
        } else resolve(false);
      });
      dlg.showModal();
    });
    return keyPrompt;
  }
  const authHeaders = () => { const k = store.get("apiKey", ""); return k ? { "X-API-Key": k } : {}; };

  function errorText(body, fallback) {
    const d = body && body.detail;
    if (typeof d === "string") return d;
    if (Array.isArray(d)) return d.map((x) => `${(x.loc || []).slice(-1)[0]}: ${x.msg}`).join("; ");
    return fallback;
  }

  async function api(path, opts = {}, retried = false) {
    const res = await fetch(path, { ...opts, headers: { ...(opts.headers || {}), ...authHeaders() } });
    if (res.status === 401 && !retried) {
      if (await askKey()) return api(path, opts, true);
      throw new Error("API key required.");
    }
    if (!res.ok) {
      let body = null;
      try { body = await res.json(); } catch { /* not json */ }
      const err = new Error(errorText(body, `${res.status} ${res.statusText}`));
      err.status = res.status;
      throw err;
    }
    return opts.raw ? res : res.json();
  }

  async function downloadExcel(params, label) {
    const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v));
    toast(`Preparing Excel${label ? " for " + label : ""}…`);
    try {
      const res = await api("/qc/export.xlsx?" + qs, { raw: true });
      const blob = await res.blob();
      const m = (res.headers.get("Content-Disposition") || "").match(/filename="?([^"]+)"?/);
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = m ? m[1] : "gozayaan_qc.xlsx";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
      toast("Excel downloaded", "ok");
    } catch (e) { toast("Excel export failed: " + e.message, "error"); }
  }

  // ---------------------------------------------------------------------------
  // App state
  // ---------------------------------------------------------------------------
  const state = {
    rubric: null,                       // GET /qc/criteria
    pending: [],                        // files chosen, not yet uploaded
    session: store.get("session", []),  // evaluation ids submitted from this browser (newest first)
    evals: new Map(),                   // id -> evaluation
    startedAt: new Map(),               // id -> client time first seen (for the elapsed timer)
    history: { offset: 0, limit: 20, total: 0, items: [], selected: new Set() },
    open: null,                         // evaluation shown in the drawer
    audioUrl: null,
  };
  const saveSession = () => store.set("session", state.session.slice(0, 200));
  const criteriaNames = () => (state.rubric ? state.rubric.criteria : []);

  // ---------------------------------------------------------------------------
  // Tabs
  // ---------------------------------------------------------------------------
  function showView(name) {
    $$(".tab").forEach((t) => t.classList.toggle("is-active", t.dataset.view === name));
    $$(".view").forEach((v) => v.classList.toggle("is-active", v.id === "view-" + name));
    if (name === "history") loadHistory();
  }
  $$(".tab").forEach((t) => t.addEventListener("click", () => showView(t.dataset.view)));

  // ---------------------------------------------------------------------------
  // Upload
  // ---------------------------------------------------------------------------
  const ALLOWED = [".mp3", ".wav", ".m4a", ".ogg"];
  const dz = $("#dropzone");
  const fileInput = $("#fileInput");

  function addFiles(list) {
    let skipped = 0;
    for (const f of list) {
      const ext = (f.name.match(/\.[^.]+$/) || [""])[0].toLowerCase();
      if (!ALLOWED.includes(ext)) { skipped++; continue; }
      if (state.pending.some((p) => p.file.name === f.name && p.file.size === f.size)) continue;
      state.pending.push({ file: f, recordingId: recIdFromName(f.name), agentName: "" });
    }
    if (skipped) toast(`${skipped} file(s) skipped: only MP3, WAV, M4A or OGG`, "error");
    renderPending();
  }

  ["dragenter", "dragover"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("is-over"); }));
  ["dragleave", "drop"].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove("is-over"); }));
  dz.addEventListener("drop", (e) => addFiles(e.dataTransfer.files));
  fileInput.addEventListener("change", () => { addFiles(fileInput.files); fileInput.value = ""; });
  $("#clearPending").addEventListener("click", () => { state.pending = []; renderPending(); });

  function renderPending() {
    const n = state.pending.length;
    $("#pending").hidden = n === 0;
    $("#pendingCount").textContent = n;
    $("#submitCount").textContent = n ? `${n} call${n > 1 ? "s" : ""}` : "";
    const shared = $("#allAgentName").value.trim();
    $("#fileTable").innerHTML =
      `<div class="file-row file-row--head"><span></span><span>File</span><span>Recording ID</span><span>Agent name</span><span></span></div>` +
      state.pending.map((p, i) => `
        <div class="file-row">
          <span class="file-row__icon">${icon.file}</span>
          <div style="min-width:0"><div class="file-row__name" title="${esc(p.file.name)}">${esc(p.file.name)}</div><div class="file-row__size">${fmtSize(p.file.size)}</div></div>
          <div class="ctl-wrap"><input class="ctl" data-i="${i}" data-k="recordingId" value="${esc(p.recordingId)}" placeholder="From file name" aria-label="Recording ID"></div>
          <div class="ctl-wrap"><input class="ctl" data-i="${i}" data-k="agentName" value="${esc(p.agentName)}" placeholder="${esc(shared || "Auto-detect")}" aria-label="Agent name"></div>
          <button class="file-row__remove" data-remove="${i}" title="Remove">${icon.x}</button>
        </div>`).join("");
  }
  $("#fileTable").addEventListener("input", (e) => { const t = e.target; if (t.dataset.k) state.pending[+t.dataset.i][t.dataset.k] = t.value; });
  $("#fileTable").addEventListener("click", (e) => {
    const b = e.target.closest("[data-remove]");
    if (b) { state.pending.splice(+b.dataset.remove, 1); renderPending(); }
  });
  $("#allAgentName").addEventListener("input", () => $$('#fileTable [data-k="agentName"]').forEach((el) => (el.placeholder = $("#allAgentName").value.trim() || "Auto-detect")));

  function uploadBatch(form) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/qc/evaluations/batch");
      Object.entries(authHeaders()).forEach(([k, v]) => xhr.setRequestHeader(k, v));
      xhr.upload.onprogress = (e) => {
        if (!e.lengthComputable) return;
        const pct = Math.round((e.loaded / e.total) * 100);
        $("#uploadBar").style.width = pct + "%";
        $("#uploadLabel").textContent = pct < 100 ? `Uploading… ${pct}%` : "Checking recordings…";
      };
      xhr.onload = () => {
        let body = null;
        try { body = JSON.parse(xhr.responseText); } catch { /* ignore */ }
        if (xhr.status >= 200 && xhr.status < 300) resolve(body);
        else { const err = new Error(errorText(body, `Upload failed (${xhr.status})`)); err.status = xhr.status; reject(err); }
      };
      xhr.onerror = () => reject(new Error("Network error while uploading."));
      xhr.send(form);
    });
  }

  $("#submitBtn").addEventListener("click", async () => {
    if (!state.pending.length) return;
    const sharedName = $("#allAgentName").value.trim();
    const form = new FormData();
    state.pending.forEach((p) => {
      form.append("files", p.file, p.file.name);
      form.append("recording_ids", p.recordingId.trim());
    });
    if (state.pending.some((p) => p.agentName.trim()) ) state.pending.forEach((p) => form.append("agent_names", p.agentName.trim() || sharedName));
    else if (sharedName) form.append("agent_names", sharedName);
    if ($("#allAgentId").value.trim()) form.append("agent_ids", $("#allAgentId").value.trim());
    if ($("#allCallDate").value) form.append("call_dates", $("#allCallDate").value);

    const btn = $("#submitBtn");
    btn.disabled = true;
    $("#uploadProgress").hidden = false;
    $("#uploadBar").style.width = "0";
    try {
      let body;
      try { body = await uploadBatch(form); }
      catch (e) { if (e.status === 401 && (await askKey())) body = await uploadBatch(form); else throw e; }
      const queued = body.queued || [];
      queued.slice().reverse().forEach((ev) => addToSession(ev));
      Object.entries(body.failed || {}).forEach(([name, why]) => toast(`${name}: ${why}`, "error"));
      if (queued.length) toast(`${queued.length} call${queued.length > 1 ? "s" : ""} sent for scoring`, "ok");
      state.pending = [];
      renderPending();
      $("#sessionWrap").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (e) {
      toast(e.message, "error");
    } finally {
      btn.disabled = false;
      $("#uploadProgress").hidden = true;
    }
  });

  // ---------------------------------------------------------------------------
  // Session list + polling
  // ---------------------------------------------------------------------------
  function addToSession(ev) {
    state.evals.set(ev.id, ev);
    state.startedAt.set(ev.id, Date.now());
    state.session = [ev.id, ...state.session.filter((x) => x !== ev.id)];
    saveSession();
    renderSession();
    schedulePoll(500);
  }

  const isActive = (ev) => ev && (ev.status === "queued" || ev.status === "processing");
  let pollTimer = null;
  function schedulePoll(ms = 2500) { clearTimeout(pollTimer); pollTimer = setTimeout(poll, ms); }

  async function poll() {
    const ids = state.session.filter((id) => !state.evals.has(id) || isActive(state.evals.get(id)));
    if (!ids.length) return;
    await Promise.all(ids.map(async (id) => {
      try {
        const before = state.evals.get(id);
        const ev = await api(`/qc/evaluations/${id}`);
        state.evals.set(id, ev);
        if (before && isActive(before) && ev.status === "completed") {
          const r = ev.result;
          toast(`${ev.recording_id || ev.file_name}: scored ${fmtNum(r.total_score)} / ${fmtNum(r.max_score)}`, "ok");
        } else if (before && isActive(before) && ev.status === "failed") {
          toast(`${ev.recording_id || ev.file_name}: evaluation failed`, "error");
        }
      } catch (e) {
        if (e.status === 404) { state.session = state.session.filter((x) => x !== id); saveSession(); }
      }
    }));
    renderSession();
    if (state.session.some((id) => isActive(state.evals.get(id)))) schedulePoll();
  }

  // Elapsed timers tick without hitting the server.
  setInterval(() => {
    $$("[data-elapsed]").forEach((el) => { el.textContent = elapsed(el.dataset.elapsed); });
    $$("[data-substep]").forEach((el) => { el.textContent = analysingText(el.dataset.substep); });
  }, 1000);

  function startTime(ev) {
    if (state.startedAt.has(ev.id)) return state.startedAt.get(ev.id);
    const t = Date.parse(ev.created_at);
    const v = isNaN(t) ? Date.now() : Math.min(t, Date.now());
    state.startedAt.set(ev.id, v);
    return v;
  }
  function elapsed(id) { const s = Math.max(0, Math.round((Date.now() - (state.startedAt.get(id) || Date.now())) / 1000)); return fmtDur(s); }
  const ANALYSIS_STEPS = ["Listening to the recording…", "Writing the transcript…", "Spotting holds, interruptions and events…",
    "Checking claims against the knowledge base…", "Scoring the 10 criteria…", "Verifying evidence quotes…"];
  function analysingText(id) {
    const s = (Date.now() - (state.startedAt.get(id) || Date.now())) / 1000;
    return ANALYSIS_STEPS[Math.min(ANALYSIS_STEPS.length - 1, Math.floor(s / 12))];
  }

  function ring(score, max, large = false) {
    const pct = max ? Math.round((score / max) * 100) : 0;
    return `<div class="ring${large ? " ring--lg" : ""}" style="--p:${pct};--c:${scoreColor(pct)}"><span>${fmtNum(score)}<small>/ ${fmtNum(max)}</small></span></div>`;
  }

  function evalCard(ev) {
    const name = ev.recording_id ? `Recording ${ev.recording_id}` : ev.file_name || ev.id;
    if (ev.status === "completed" && ev.result) {
      const r = ev.result;
      return `
      <article class="eval is-done" data-open="${ev.id}" tabindex="0">
        ${ring(r.total_score, r.max_score)}
        <div style="min-width:0">
          <div class="eval__title">${esc(name)}</div>
          <div class="eval__meta">
            <span>Agent <b>${esc(r.agent_name || ev.agent_name || "Unknown")}</b></span>
            <span>${esc(r.call_type)}</span>
            <span>${esc(ev.call_date || "")}</span>
            <span>${fmtDur(r.duration_seconds)} min</span>
          </div>
          <div class="eval__chips">${r.criteria.map((c) => `<span class="crit-dot ${ratingOf(c.score)}" title="${esc(c.name)}: ${esc(c.rating)}"></span>`).join("")}</div>
        </div>
        <div class="eval__side">
          ${r.needs_review ? `<span class="badge badge--warn" title="${esc(r.review_reasons.join(" · "))}">${icon.flag} Needs review</span>` : `<span class="badge badge--good">${icon.check} Clear</span>`}
          <button class="btn btn--secondary btn--sm" data-open="${ev.id}">View details</button>
        </div>
      </article>`;
    }
    if (ev.status === "failed") {
      return `
      <article class="eval">
        <div class="loader" style="background:var(--bad-bg);color:var(--bad)">${icon.alert}</div>
        <div style="min-width:0">
          <div class="eval__title">${esc(name)}</div>
          <div class="eval__meta"><span>${esc(ev.file_name || "")}</span></div>
          <div class="error-box">${esc(ev.error || "Evaluation failed.")}</div>
        </div>
        <div class="eval__side">
          <button class="btn btn--ghost btn--sm" data-rerun="${ev.id}">Try again</button>
          <button class="btn btn--ghost btn--sm" data-forget="${ev.id}" title="Remove from list">${icon.x}</button>
        </div>
      </article>`;
    }
    startTime(ev);
    const queued = ev.status === "queued";
    return `
      <article class="eval">
        <div class="loader${queued ? " loader--queued" : ""}"><div class="wave"><i></i><i></i><i></i><i></i><i></i></div></div>
        <div style="min-width:0">
          <div class="eval__title">${esc(name)}</div>
          <div class="eval__meta"><span>${esc(ev.file_name || "")}</span><span class="elapsed" data-elapsed="${ev.id}">${elapsed(ev.id)}</span></div>
          <div class="steps">
            <span class="step is-done">Uploaded</span>
            <span class="step ${queued ? "is-active" : "is-done"}">${queued ? "Waiting in queue" : "Queued"}</span>
            <span class="step ${queued ? "" : "is-active"}">${queued ? "Analysing" : `<span data-substep="${ev.id}">${analysingText(ev.id)}</span>`}</span>
            <span class="step">Scored</span>
          </div>
          <div class="indet"></div>
        </div>
        <div class="eval__side"><span class="badge badge--blue">${queued ? "Queued" : "Processing"}</span></div>
      </article>`;
  }

  function renderSession() {
    const evs = state.session.map((id) => state.evals.get(id)).filter(Boolean);
    $("#sessionWrap").hidden = state.session.length === 0;
    const done = evs.filter((e) => e.status === "completed" && e.result);
    const active = evs.filter(isActive).length;
    const avg = done.length ? done.reduce((a, e) => a + e.result.total_score, 0) / done.length : null;
    const max = done[0] ? done[0].result.max_score : (state.rubric ? state.rubric.max_score : 10);
    const review = done.filter((e) => e.result.needs_review).length;
    $("#summaryTiles").innerHTML = `
      <div class="tile tile--blue"><div class="tile__label">Average score</div><div class="tile__value">${avg == null ? "—" : fmtNum(avg)} <small>/ ${fmtNum(max)}</small></div></div>
      <div class="tile"><div class="tile__label">Scored</div><div class="tile__value">${done.length} <small>of ${evs.length}</small></div></div>
      <div class="tile"><div class="tile__label">In progress</div><div class="tile__value">${active}</div></div>
      <div class="tile"><div class="tile__label">Needs review</div><div class="tile__value" style="color:${review ? "var(--avg)" : "inherit"}">${review}</div></div>`;
    $("#sessionStats").textContent = active ? `${active} call${active > 1 ? "s" : ""} being scored — this page updates automatically.` : "All calls finished. Click a call to see the full QC.";
    $("#exportSession").disabled = done.length === 0;
    $("#sessionList").innerHTML = evs.length ? evs.map(evalCard).join("") : `<div class="card"><div class="skeleton" style="height:84px"></div></div>`;
  }

  $("#sessionList").addEventListener("click", (e) => {
    const forget = e.target.closest("[data-forget]");
    if (forget) { state.session = state.session.filter((x) => x !== forget.dataset.forget); saveSession(); renderSession(); return; }
    const rr = e.target.closest("[data-rerun]");
    if (rr) { rerun(rr.dataset.rerun); return; }
    const card = e.target.closest("[data-open]");
    if (card) openDrawer(state.evals.get(card.dataset.open));
  });
  $("#sessionList").addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target.dataset.open) openDrawer(state.evals.get(e.target.dataset.open)); });
  $("#clearSession").addEventListener("click", () => {
    if (!confirm("Clear this list? The evaluations stay saved and can be found under History.")) return;
    state.session = []; saveSession(); renderSession();
  });
  $("#exportSession").addEventListener("click", () => {
    const ids = state.session.filter((id) => (state.evals.get(id) || {}).status === "completed");
    downloadExcel({ ids: ids.join(",") }, `${ids.length} call${ids.length > 1 ? "s" : ""}`);
  });

  async function rerun(id) {
    try {
      const ev = await api(`/qc/evaluations/${id}/rerun`, { method: "POST" });
      state.session = state.session.filter((x) => x !== id);
      addToSession(ev);
      closeDrawer();
      showView("evaluate");
      toast("Re-scoring started", "ok");
    } catch (e) { toast("Could not re-score: " + e.message, "error"); }
  }

  // ---------------------------------------------------------------------------
  // History
  // ---------------------------------------------------------------------------
  function historyFilters() {
    const f = {
      agent: $("#fAgent").value.trim(), recording_id: $("#fRecording").value.trim(),
      date_from: $("#fFrom").value, date_to: $("#fTo").value, status: $("#fStatus").value,
    };
    if ($("#fReview").checked) f.needs_review = "true";
    return f;
  }

  async function loadHistory() {
    const h = state.history;
    const qs = new URLSearchParams(Object.entries({ ...historyFilters(), include_result: "true", limit: h.limit, offset: h.offset }).filter(([, v]) => v !== "" && v != null));
    $("#historyBody").innerHTML = Array.from({ length: 5 }, () => `<tr><td colspan="8"><div class="skeleton" style="height:22px"></div></td></tr>`).join("");
    try {
      const data = await api("/qc/evaluations?" + qs);
      h.items = data.items; h.total = data.total;
      data.items.forEach((ev) => { if (!state.evals.has(ev.id) || !isActive(ev)) state.evals.set(ev.id, ev); });
      renderHistory();
    } catch (e) {
      $("#historyBody").innerHTML = `<tr><td class="empty" colspan="8">Could not load history: ${esc(e.message)}</td></tr>`;
    }
  }

  function renderHistory() {
    const h = state.history;
    $("#historyStats").textContent = h.total ? `${h.total} evaluation${h.total > 1 ? "s" : ""} found` : "";
    $("#historyBody").innerHTML = h.items.length ? h.items.map((ev) => {
      const r = ev.result;
      const statusBadge = { completed: "badge--good", failed: "badge--bad", processing: "badge--blue", queued: "badge--grey" }[ev.status];
      return `<tr data-row="${ev.id}">
        <td class="w-check"><input type="checkbox" data-sel="${ev.id}" ${h.selected.has(ev.id) ? "checked" : ""} ${ev.status !== "completed" ? "disabled" : ""} aria-label="Select"></td>
        <td>${esc(ev.call_date || "—")}</td>
        <td><div class="rid">${esc(ev.recording_id || "—")}</div><div class="fname" title="${esc(ev.file_name)}">${esc(ev.file_name || "")}</div></td>
        <td>${esc(ev.agent_name || (r && r.agent_name) || "—")}${ev.agent_id ? `<div class="fname">${esc(ev.agent_id)}</div>` : ""}</td>
        <td><span class="badge ${statusBadge}">${esc(ev.status)}</span></td>
        <td class="num">${r ? `<span class="score-pill" style="color:${scoreColor((r.total_score / r.max_score) * 100)}">${fmtNum(r.total_score)}</span><span class="muted small"> / ${fmtNum(r.max_score)}</span>` : "—"}</td>
        <td>${r && r.needs_review ? `<span class="badge badge--warn">${icon.flag} Review</span>` : ""}</td>
        <td>${ev.status === "completed" ? `<button class="link-btn">Open →</button>` : ""}</td>
      </tr>`;
    }).join("") : `<tr><td class="empty" colspan="8">No evaluations match these filters.</td></tr>`;
    const page = Math.floor(h.offset / h.limit) + 1, pages = Math.max(1, Math.ceil(h.total / h.limit));
    $("#pageLabel").textContent = `Page ${page} of ${pages}`;
    $("#prevPage").disabled = h.offset === 0;
    $("#nextPage").disabled = h.offset + h.limit >= h.total;
    $("#selCount").textContent = h.selected.size;
    $("#exportSelected").disabled = h.selected.size === 0;
    const selectable = h.items.filter((e) => e.status === "completed");
    $("#selAll").checked = selectable.length > 0 && selectable.every((e) => h.selected.has(e.id));
  }

  $("#historyBody").addEventListener("click", (e) => {
    const sel = e.target.closest("[data-sel]");
    if (sel) {
      sel.checked ? state.history.selected.add(sel.dataset.sel) : state.history.selected.delete(sel.dataset.sel);
      renderHistory();
      return;
    }
    const row = e.target.closest("[data-row]");
    if (!row) return;
    const ev = state.history.items.find((x) => x.id === row.dataset.row);
    if (ev && ev.status === "completed") openDrawer(ev);
  });
  $("#selAll").addEventListener("change", (e) => {
    state.history.items.filter((x) => x.status === "completed").forEach((x) => (e.target.checked ? state.history.selected.add(x.id) : state.history.selected.delete(x.id)));
    renderHistory();
  });
  $("#fApply").addEventListener("click", () => { state.history.offset = 0; loadHistory(); });
  $$(".filters input").forEach((el) => el.addEventListener("keydown", (e) => { if (e.key === "Enter") { state.history.offset = 0; loadHistory(); } }));
  $("#fReset").addEventListener("click", () => {
    ["#fAgent", "#fRecording", "#fFrom", "#fTo"].forEach((s) => ($(s).value = ""));
    $("#fStatus").value = ""; $("#fReview").checked = false;
    state.history.offset = 0; loadHistory();
  });
  $("#prevPage").addEventListener("click", () => { state.history.offset = Math.max(0, state.history.offset - state.history.limit); loadHistory(); });
  $("#nextPage").addEventListener("click", () => { state.history.offset += state.history.limit; loadHistory(); });
  $("#exportSelected").addEventListener("click", () => {
    const ids = [...state.history.selected];
    downloadExcel({ ids: ids.join(",") }, `${ids.length} selected call${ids.length > 1 ? "s" : ""}`);
  });
  $("#exportFiltered").addEventListener("click", () => {
    const f = historyFilters();
    downloadExcel({ date_from: f.date_from, date_to: f.date_to, agent: f.agent },
      f.date_from || f.date_to ? `${f.date_from || "start"} → ${f.date_to || "today"}` : "all dates");
  });

  // ---------------------------------------------------------------------------
  // Detail drawer
  // ---------------------------------------------------------------------------
  const drawer = $("#drawer");
  $$("[data-close]", drawer).forEach((el) => el.addEventListener("click", closeDrawer));
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && drawer.classList.contains("is-open")) closeDrawer(); });

  function closeDrawer() {
    drawer.classList.remove("is-open");
    drawer.setAttribute("aria-hidden", "true");
    document.body.classList.remove("no-scroll");
    const audio = $("#drawerBody audio");
    if (audio) audio.pause();
    if (state.audioUrl) { URL.revokeObjectURL(state.audioUrl); state.audioUrl = null; }
    state.open = null;
  }

  $("#rerunBtn").addEventListener("click", () => {
    if (state.open && confirm("Score this recording again with the current rules? The current result is kept.")) rerun(state.open.id);
  });
  $("#drawerExport").addEventListener("click", () => { if (state.open) downloadExcel({ ids: state.open.id }, "this call"); });

  const tsBtn = (t) => `<button class="ts" data-ts="${esc(t)}" title="Play from ${esc(t)}">${esc(t)}</button>`;
  const EVENT_TONE = { empathy_or_apology: "pos", promise_or_commitment: "pos", callback_promised: "pos",
    customer_frustration: "neg", agent_interrupts_customer: "neg", agent_asks_for_info_already_given: "neg", dead_air: "neg",
    customer_asks_for_supervisor: "neg", call_disconnected: "neg" };

  function openDrawer(ev) {
    if (!ev || !ev.result) return;
    if (state.audioUrl) { URL.revokeObjectURL(state.audioUrl); state.audioUrl = null; }
    state.open = ev;
    lastTurn = null;
    const r = ev.result;
    $("#drawerEyebrow").textContent = `Call QC · ${ev.call_date || ""}`;
    $("#drawerTitle").textContent = ev.recording_id ? `Recording ${ev.recording_id}` : ev.file_name || ev.id;

    const goodN = r.criteria.filter((c) => c.score >= 1).length;
    const avgN = r.criteria.filter((c) => c.score === 0.5).length;
    const badN = r.criteria.filter((c) => c.score === 0).length;

    $("#drawerBody").innerHTML = `
      <div class="d-hero">
        ${ring(r.total_score, r.max_score, true)}
        <div>
          <div class="d-hero__badges">
            <span class="badge badge--outline">${esc(r.call_type)}</span>
            <span class="badge badge--outline">${esc(r.call_direction)}</span>
            <span class="badge badge--good">${goodN} Good</span>
            ${avgN ? `<span class="badge badge--average">${avgN} Average</span>` : ""}
            ${badN ? `<span class="badge badge--bad">${badN} Bad</span>` : ""}
            ${r.needs_review ? `<span class="badge badge--warn">${icon.flag} Needs review</span>` : ""}
          </div>
          <p class="d-hero__summary">${esc(r.call_summary)}</p>
        </div>
      </div>

      <dl class="meta-grid">
        <div><dt>Agent</dt><dd title="${esc(r.agent_name || ev.agent_name)}">${esc(r.agent_name || ev.agent_name || "Unknown")}</dd></div>
        <div><dt>Agent ID</dt><dd>${esc(ev.agent_id || "—")}</dd></div>
        <div><dt>Call date</dt><dd>${esc(ev.call_date || "—")}</dd></div>
        <div><dt>Duration</dt><dd>${fmtDur(r.duration_seconds)}</dd></div>
        <div><dt>Recording ID</dt><dd>${esc(ev.recording_id || "—")}</dd></div>
        <div><dt>Booking ref</dt><dd>${esc(r.booking_reference || "—")}</dd></div>
        <div><dt>File</dt><dd title="${esc(ev.file_name)}">${esc(ev.file_name || "—")}</dd></div>
        <div><dt>Scored at</dt><dd>${esc((ev.completed_at || "").replace("T", " ").slice(0, 16) || "—")}</dd></div>
      </dl>

      <div class="player">
        <span class="player__label">Recording</span>
        <audio id="player" controls preload="metadata"></audio>
        <span class="spinner spinner--dark" id="audioSpin"></span>
      </div>

      ${r.needs_review && r.review_reasons.length ? `
      <div class="d-section"><div class="callout callout--warn"><h4>Please double-check</h4><ul>${r.review_reasons.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div></div>` : ""}

      ${r.areas_of_improvement ? `
      <div class="d-section"><div class="callout callout--blue"><h4>Areas of improvement</h4><p>${esc(r.areas_of_improvement)}</p></div></div>` : ""}

      <div class="d-section">
        <h3>Scorecard <span class="count">${fmtNum(r.total_score)} of ${fmtNum(r.max_score)}</span>
          <span style="margin-left:auto" class="small"><button class="link-btn" id="expandAll">Expand all</button></span></h3>
        <div class="crit-bar">${r.criteria.map((c) => `<span class="crit-dot ${ratingOf(c.score)}" title="${esc(c.name)}"></span>`).join("")}</div>
        ${r.criteria.map(criterionBlock).join("")}
      </div>

      ${voiceBlock(r.voice)}
      ${eventsBlock(r.events)}

      ${r.knowledge_base_sections && r.knowledge_base_sections.length ? `
      <div class="d-section"><h3>Knowledge base checked</h3>
        <div class="chips">${r.knowledge_base_sections.map((s) => `<span class="chip"><b>${esc(s.id)}</b> ${esc(s.title)}</span>`).join("")}</div></div>` : ""}

      <div class="d-section">
        <h3>Transcript <span class="count">${r.transcript.length} turns</span></h3>
        <div class="tx-tools"><input class="ctl" id="txSearch" placeholder="Search the transcript…"><span class="small muted" id="txHits"></span></div>
        <div class="transcript" id="transcript">
          ${r.transcript.map((t, i) => `
            <div class="turn turn--${esc(t.speaker)}" data-turn="${i}" data-sec="${tsToSec(t.t)}">
              <div>${tsBtn(t.t)}</div>
              <div class="turn__body"><div class="turn__who">${esc(t.speaker)}</div><div class="turn__text">${esc(t.text)}</div></div>
            </div>`).join("")}
        </div>
      </div>`;

    drawer.classList.add("is-open");
    drawer.setAttribute("aria-hidden", "false");
    document.body.classList.add("no-scroll");
    $("#drawerBody").scrollTop = 0;
    loadAudio(ev.id);
  }

  function criterionBlock(c, i) {
    const cls = ratingOf(c.score);
    const open = c.score < 1 ? " is-open" : "";
    const quotes = (c.evidence || []).map((q) => `
      <div class="quote">${tsBtn(q.t)}<span class="quote__who">${esc(q.speaker)}</span>
        <span class="quote__q">“${esc(q.quote)}”${q.verified ? "" : '<span class="unverified">not found in transcript</span>'}</span></div>`).join("");
    const kb = (c.kb_evidence || []).map((q) => `
      <div class="quote quote--kb"><span class="quote__who">KB ${esc(q.section_id)}</span>
        <span>${q.section_title ? `<b>${esc(q.section_title)}:</b> ` : ""}${esc(q.quote)}${q.verified ? "" : '<span class="unverified">not found in knowledge base</span>'}</span></div>`).join("");
    return `
      <div class="crit ${cls}${open}">
        <div class="crit__head" data-toggle>
          <span class="crit__num">${i + 1}</span>
          <div style="min-width:0"><div class="crit__name">${esc(c.name)}</div><div class="crit__reason-short">${esc(c.reason)}</div></div>
          <span class="badge badge--${cls}">${esc(c.rating)}</span>
          <span class="crit__pts">${fmtNum(c.score)}</span>
          ${icon.chev}
        </div>
        <div class="crit__body">
          <div class="crit__label">Why this score</div>
          <p>${esc(c.reason)}</p>
          ${c.faults && c.faults.length ? `<div class="crit__label">Faults</div><ul class="faults">${c.faults.map((f) => `<li><span>${esc(f)}</span></li>`).join("")}</ul>` : ""}
          ${quotes ? `<div class="crit__label">Evidence from the call</div>${quotes}` : ""}
          ${kb ? `<div class="crit__label">Knowledge base</div>${kb}` : ""}
          ${c.improvement ? `<div class="crit__label">What to do instead</div><div class="improve">${esc(c.improvement)}</div>` : ""}
          <div class="crit__label">AI confidence</div><span class="badge badge--grey">${esc(c.confidence)}</span>
        </div>
      </div>`;
  }

  function voiceBlock(v) {
    if (!v) return "";
    const pron = v.pronunciation_check || [];
    const bad = pron.filter((p) => p.mispronounced);
    return `
      <div class="d-section">
        <h3>Voice &amp; delivery</h3>
        <dl class="kv">
          <div><dt>Energy</dt><dd>${esc(v.energy)}</dd></div>
          <div><dt>Pace</dt><dd>${esc(v.pace)}</dd></div>
          <div><dt>Tone</dt><dd>${esc(v.tone)}</dd></div>
          <div><dt>Accent</dt><dd>${esc(v.accent)}</dd></div>
        </dl>
        <div class="two-col" style="margin-top:12px">
          <div class="callout callout--info"><h4>Pronunciation ${bad.length ? `<span class="badge badge--bad">${bad.length} issue${bad.length > 1 ? "s" : ""}</span>` : `<span class="badge badge--good">OK</span>`}</h4>
            <div class="chips" style="margin-top:8px">${pron.length ? pron.map((p) => `<span class="chip${p.mispronounced ? " chip--bad" : ""}" title="At ${esc(p.t)}">${esc(p.word)}${p.mispronounced ? `<small>said “${esc(p.said_as)}”</small>` : ""}</span>`).join("") : '<span class="muted small">Not checked</span>'}</div></div>
          <div class="callout callout--info"><h4>Habit / filler phrases</h4>
            <div class="chips" style="margin-top:8px">${(v.filler_phrases || []).length ? v.filler_phrases.map((f) => `<span class="chip bn">${esc(f)}</span>`).join("") : '<span class="muted small">None noticed</span>'}</div></div>
        </div>
      </div>`;
  }

  function eventsBlock(events) {
    if (!events || !events.length) return "";
    return `
      <div class="d-section">
        <h3>Call events <span class="count">${events.length}</span></h3>
        <ul class="timeline">${events.map((e) => `
          <li>${tsBtn(e.t)}<span class="ev-type ${EVENT_TONE[e.type] || ""}">${esc(e.type.replace(/_/g, " "))}${e.duration_seconds ? ` · ${e.duration_seconds}s` : ""}</span><span class="ev-detail">${esc(e.detail)}</span></li>`).join("")}
        </ul>
      </div>`;
  }

  async function loadAudio(id) {
    try {
      const res = await api(`/qc/evaluations/${id}/audio`, { raw: true });
      const blob = await res.blob();
      if (!state.open || state.open.id !== id) return;
      state.audioUrl = URL.createObjectURL(blob);
      $("#player").src = state.audioUrl;
      $("#player").addEventListener("timeupdate", followTranscript);
    } catch (e) {
      const p = $(".player");
      if (p && state.open && state.open.id === id) p.innerHTML = `<span class="player__label">Recording</span><span class="small muted">${esc(e.message)}</span>`;
    } finally {
      const s = $("#audioSpin"); if (s) s.remove();
    }
  }

  let lastTurn = null;
  function followTranscript() {
    const t = $("#player").currentTime;
    const turns = $$("#transcript .turn");
    let cur = null;
    for (const el of turns) { if (+el.dataset.sec <= t + 0.3) cur = el; else break; }
    if (cur === lastTurn) return;
    if (lastTurn) lastTurn.classList.remove("is-playing");
    if (cur) cur.classList.add("is-playing");
    lastTurn = cur;
  }

  $("#drawerBody").addEventListener("click", (e) => {
    const ts = e.target.closest("[data-ts]");
    if (ts) {
      e.stopPropagation();
      const sec = tsToSec(ts.dataset.ts);
      const player = $("#player");
      if (player && player.src) { player.currentTime = sec; player.play().catch(() => {}); }
      const turn = $$("#transcript .turn").find((el) => +el.dataset.sec === sec);
      if (turn && !ts.closest(".turn")) turn.scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
    if (e.target.closest("[data-toggle]")) { e.target.closest(".crit").classList.toggle("is-open"); return; }
    if (e.target.id === "expandAll") {
      const all = $$(".crit");
      const openAll = all.some((c) => !c.classList.contains("is-open"));
      all.forEach((c) => c.classList.toggle("is-open", openAll));
      e.target.textContent = openAll ? "Collapse all" : "Expand all";
    }
  });

  $("#drawerBody").addEventListener("input", (e) => {
    if (e.target.id !== "txSearch") return;
    const q = e.target.value.trim().toLowerCase();
    let hits = 0;
    const turns = state.open.result.transcript;
    $$("#transcript .turn").forEach((el, i) => {
      const text = turns[i].text;
      const hit = q && text.toLowerCase().includes(q);
      el.classList.toggle("is-hit", !!hit);
      const body = $(".turn__text", el);
      if (hit) {
        hits++;
        const re = new RegExp(esc(q).replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi");
        body.innerHTML = esc(text).replace(re, (m) => `<mark>${m}</mark>`);
      } else body.textContent = text;
    });
    $("#txHits").textContent = q ? `${hits} turn${hits === 1 ? "" : "s"}` : "";
    const first = $("#transcript .is-hit");
    if (first) first.scrollIntoView({ block: "nearest" });
  });

  // ---------------------------------------------------------------------------
  // API key button + boot
  // ---------------------------------------------------------------------------
  $("#keyBtn").hidden = !store.get("apiKey", "");
  $("#keyBtn").addEventListener("click", async () => { if (await askKey()) { toast("API key saved", "ok"); boot(); } });

  async function boot() {
    try { state.rubric = await api("/qc/criteria"); } catch (e) { toast("Could not load the scorecard: " + e.message, "error"); }
    renderSession();
    if (state.session.length) poll();
  }

  $("#allCallDate").value = "";
  boot();
})();
