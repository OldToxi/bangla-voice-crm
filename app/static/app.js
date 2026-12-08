/* Anwar Cement · Call desk — browser client
   WebRTC audio to the agent, live events per tab, usage, dispatch log. */

const $ = (id) => document.getElementById(id);
const CLIENT_ID = (crypto.randomUUID && crypto.randomUUID()) || String(Math.random()).slice(2);
const bdt = new Intl.NumberFormat("en-IN");
const num = new Intl.NumberFormat("en-US");

const state = {
  ws: null, ctxs: null, stream: null, timerTimer: null,
  micAn: null, agAn: null, callStart: null, last: null,
  persona: null, personas: [], live: false, seen: null, unseen: 0,
};

const ICON = {
  arrow: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>',
  tool: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h10M4 12h16M4 17h7"/></svg>',
};

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined && text !== null) e.textContent = text;
  return e;
}
const money = (n) => "৳" + bdt.format(Math.round(n || 0));
const usd = (n, d = 3) => "$" + (n || 0).toFixed(d);
const hhmm = (iso) => (iso && iso.length > 10 ? iso.slice(11, 16) : "");
const kindLabel = { dealer: "Dealer", retailer: "Retailer", contractor: "Contractor", individual: "Home builder", engineer: "Engineer", unknown: "Not in CRM" };
const stampEl = (text) => el("span", "stamp", text);

/* ------------------------------------------------------------ callers */

async function loadPersonas() {
  state.personas = await (await fetch("/api/personas")).json();
  const ul = $("personaList");
  ul.innerHTML = "";
  for (const p of state.personas) {
    const li = el("li", "caller");
    li.setAttribute("role", "option");
    li.dataset.phone = p.phone;
    li.append(
      el("span", "caller-name", p.type === "unknown" ? "Unknown number" : p.name),
      el("span", "caller-kind", kindLabel[p.type] || p.type),
      el("span", "caller-sub", [p.business_name, p.district].filter(Boolean).join(" · ") || p.phone),
    );
    li.onclick = () => { if (!state.live && !state.ws) selectPersona(p.phone); };
    ul.append(li);
  }
  selectPersona(state.personas[0].phone);
}

function selectPersona(phone) {
  state.persona = phone;
  document.querySelectorAll(".caller").forEach((li) => li.setAttribute("aria-selected", String(li.dataset.phone === phone)));
  const p = state.personas.find((x) => x.phone === phone);
  $("lineName").textContent = p ? (p.type === "unknown" ? phone : p.name) : phone;
  loadCaller(phone);
}

async function loadCaller(phone) {
  const c = await (await fetch(`/api/caller/${phone}`)).json();
  const card = $("callerCard");
  card.innerHTML = "";
  if (!c.found) {
    const head = el("div");
    head.append(el("div", "p-name", "Unknown number"));
    const tags = el("div", "p-tags"); tags.append(stampEl(c.phone), el("span", "", "Not in CRM"));
    head.append(tags);
    card.append(head);
    renderHistory(card, c.last_calls);
    return;
  }
  const head = el("div");
  head.append(el("div", "p-name", c.name));
  const tags = el("div", "p-tags");
  tags.append(el("span", "", kindLabel[c.type] || c.type));
  if (c.dealer_code) tags.append(stampEl(c.dealer_code));
  head.append(tags);
  card.append(head);

  const kv = el("dl", "kv");
  const row = (k, v) => { if (v) kv.append(el("dt", "", k), el("dd", "", v)); };
  row("Business", c.business_name);
  row("Phone", c.phone);
  row("Area", [c.upazila, c.district].filter(Boolean).join(", "));
  row("Speaks", c.language_pref);
  card.append(kv);

  if (c.type === "dealer" || c.type === "retailer") {
    const box = el("div");
    const fig = el("div", "credit-figure");
    const left = el("span"); left.append(el("b", "", money(c.outstanding_bdt)), document.createTextNode(" due"));
    fig.append(left, el("span", "mono muted", "of " + money(c.credit_limit_bdt)));
    const m = el("div", "meter thin");
    const pct = (100 * c.outstanding_bdt) / Math.max(c.credit_limit_bdt, 1);
    const i = el("i", pct >= 100 ? "bad" : pct >= 85 ? "warn" : "ok");
    i.style.width = Math.min(100, pct) + "%";
    m.append(i);
    const over = c.available_credit_bdt < 0;
    box.append(fig, m, el("div", "credit-note" + (over ? " bad" : ""),
      over ? `Over limit by ${money(-c.available_credit_bdt)}` : `${money(c.available_credit_bdt)} available`));
    card.append(box);
  }

  if (c.recent_orders?.length) {
    const ul = el("ul", "orders");
    for (const o of c.recent_orders.slice(0, 4)) {
      const li = el("li");
      li.append(stampEl(o.id), el("span", "qty mono", `${num.format(o.bags)} ${o.product_code}`), statusEl(o.status));
      ul.append(li);
    }
    card.append(ul);
  }
  if (c.notes) card.append(el("p", "note", c.notes));
  renderHistory(card, c.last_calls);
}

function renderHistory(card, calls) {
  if (!calls?.length) return;
  const box = el("div", "history");
  box.append(el("h3", "", "Earlier calls"));
  for (const c of calls) box.append(el("p", "", c.summary));
  card.append(box);
}

function statusEl(status) {
  const label = { pending_confirmation: "pending", out_for_delivery: "on the way", needs_review: "review", auto_fixed: "fixed" }[status]
    || String(status).replace(/_/g, " ");
  return el("span", `st ${status}`, label);
}

async function loadMics() {
  try {
    const devices = await navigator.mediaDevices.enumerateDevices();
    const sel = $("micSelect");
    const current = sel.value;
    sel.innerHTML = '<option value="">Default mic</option>';
    devices.filter((d) => d.kind === "audioinput" && d.deviceId !== "default").forEach((d, i) => {
      const o = el("option", "", d.label || `Mic ${i + 1}`);
      o.value = d.deviceId;
      sel.append(o);
    });
    sel.value = current;
  } catch { /* no permission yet */ }
}

/* ------------------------------------------------------------ call state */

function setStatus(s, text) {
  state.live = s === "live";
  $("line").dataset.state = s;
  $("callStatusText").textContent = text;
  $("callBtn").dataset.state = s === "error" ? "idle" : s;
  $("callBtnText").textContent = s === "live" ? "End" : s === "connecting" ? "…" : "Call";
  $("personaList").setAttribute("aria-disabled", String(s === "live" || s === "connecting"));
  $("micSelect").disabled = s === "live" || s === "connecting";
  $("typeInput").disabled = s !== "live";
  $("typeBtn").disabled = s !== "live";
  document.body.classList.toggle("on-call", s === "live");
}

/* ------------------------------------------------------------ call audio over WebSocket
   mic -> 16 kHz PCM16 -> server ; server -> 24 kHz PCM16 -> speaker. Works behind any HTTPS proxy. */

const CAPTURE_WORKLET = `
class Cap extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Int16Array(320); this.n = 0; }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) {
      const s = Math.max(-1, Math.min(1, ch[i]));
      this.buf[this.n++] = s < 0 ? s * 0x8000 : s * 0x7fff;
      if (this.n === this.buf.length) { this.port.postMessage(this.buf.buffer.slice(0)); this.n = 0; }
    }
    return true;
  }
}
registerProcessor("cap", Cap);`;

const PLAY_WORKLET = `
class Play extends AudioWorkletProcessor {
  constructor() {
    super(); this.q = []; this.cur = null; this.pos = 0;
    this.port.onmessage = (e) => {
      if (e.data === "flush") { this.q = []; this.cur = null; }
      else this.q.push(new Int16Array(e.data));
    };
  }
  process(_, outputs) {
    const out = outputs[0][0]; let i = 0;
    while (i < out.length) {
      if (!this.cur) { this.cur = this.q.shift(); this.pos = 0; if (!this.cur) break; }
      const n = Math.min(out.length - i, this.cur.length - this.pos);
      for (let k = 0; k < n; k++) out[i + k] = this.cur[this.pos + k] / 0x8000;
      i += n; this.pos += n;
      if (this.pos >= this.cur.length) this.cur = null;
    }
    for (; i < out.length; i++) out[i] = 0;
    return true;
  }
}
registerProcessor("play", Play);`;

const workletUrl = (src) => URL.createObjectURL(new Blob([src], { type: "application/javascript" }));
const wsBase = () => `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}`;

async function startCall() {
  setStatus("connecting", "Connecting");
  try {
    const deviceId = $("micSelect").value;
    state.stream = await navigator.mediaDevices.getUserMedia({
      audio: { deviceId: deviceId ? { exact: deviceId } : undefined, channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    loadMics();

    // microphone -> 16 kHz PCM
    const capCtx = new AudioContext({ sampleRate: 16000 });
    await capCtx.audioWorklet.addModule(workletUrl(CAPTURE_WORKLET));
    const src = capCtx.createMediaStreamSource(state.stream);
    const cap = new AudioWorkletNode(capCtx, "cap");
    const mute = capCtx.createGain(); mute.gain.value = 0;
    src.connect(cap); cap.connect(mute); mute.connect(capCtx.destination);
    state.micAn = capCtx.createAnalyser(); state.micAn.fftSize = 512; src.connect(state.micAn);

    // 24 kHz PCM -> speaker
    const playCtx = new AudioContext({ sampleRate: 24000 });
    await playCtx.audioWorklet.addModule(workletUrl(PLAY_WORKLET));
    const play = new AudioWorkletNode(playCtx, "play", { outputChannelCount: [1] });
    state.agAn = playCtx.createAnalyser(); state.agAn.fftSize = 512;
    play.connect(state.agAn); state.agAn.connect(playCtx.destination);
    state.ctxs = [capCtx, playCtx];

    const ws = new WebSocket(`${wsBase()}/api/call?caller=${encodeURIComponent(state.persona)}&client=${CLIENT_ID}`);
    ws.binaryType = "arraybuffer";
    state.ws = ws;
    ws.onopen = () => {
      cap.port.onmessage = (e) => { if (ws.readyState === 1) ws.send(e.data); };
      setStatus("live", "On call");
    };
    ws.onmessage = (e) => {
      if (typeof e.data === "string") {
        try { if (JSON.parse(e.data).type === "interrupt") play.port.postMessage("flush"); } catch {}
      } else {
        play.port.postMessage(e.data, [e.data]);
      }
    };
    ws.onclose = (e) => {
      if (e.code === 4401) { location.href = "/login"; return; }
      const failed = e.code >= 4500;
      if (failed) addMark(`Call failed: ${e.reason || "server error"}`, true);
      endCall();
      if (failed) setStatus("error", "Failed");
    };
  } catch (e) {
    console.error(e);
    addMark(`Call failed: ${e.message}`, true);
    cleanup();
    setStatus("error", "Failed");
  }
}

function endCall() {
  if (!state.ws && !state.stream) return;
  cleanup();
  setStatus("idle", "Idle");
}

function cleanup() {
  clearInterval(state.timerTimer);
  const ws = state.ws;
  state.ws = null;
  try { ws?.close(); } catch {}
  state.stream?.getTracks().forEach((t) => t.stop());
  (state.ctxs || []).forEach((c) => c.close().catch(() => {}));
  Object.assign(state, { stream: null, ctxs: null, micAn: null, agAn: null, agentEventLevel: 0 });
  $("callTimer").textContent = "";
}

$("callBtn").onclick = () => (state.ws || state.stream ? endCall() : startCall());

function startTimer() {
  state.callStart = Date.now();
  clearInterval(state.timerTimer);
  state.timerTimer = setInterval(() => { $("callTimer").textContent = clock(Date.now() - state.callStart); }, 500);
}
const clock = (ms) => { const s = Math.max(0, Math.floor(ms / 1000)); return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`; };
const stamp = () => (state.callStart ? clock(Date.now() - state.callStart) : "");

/* ------------------------------------------------------------ live line (two-track waveform) */

const wave = { canvas: $("wave"), u: [], a: [], step: 4 };

function level(an) {
  if (!an) return 0;
  const buf = new Uint8Array(an.fftSize);
  an.getByteTimeDomainData(buf);
  let peak = 0;
  for (const v of buf) peak = Math.max(peak, Math.abs(v - 128));
  return Math.min(1, (peak / 128) * 1.8);
}

function drawWave() {
  const c = wave.canvas, dpr = window.devicePixelRatio || 1;
  const w = c.clientWidth, h = c.clientHeight;
  if (c.width !== w * dpr) { c.width = w * dpr; c.height = h * dpr; }
  const g = c.getContext("2d");
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  const n = Math.floor(w / wave.step);
  const lanes = [[wave.u, h * 0.27, "#54544e"], [wave.a, h * 0.73, "#b4461b"]];
  for (const [arr, y, color] of lanes) {
    g.fillStyle = "rgba(26,26,24,0.12)";
    g.fillRect(0, y - 0.5, w, 1);
    g.fillStyle = color;
    const data = arr.slice(-n);
    const x0 = w - data.length * wave.step;
    data.forEach((v, i) => {
      const bh = Math.max(1, v * h * 0.22);
      g.fillRect(x0 + i * wave.step, y - bh, 2, bh * 2);
    });
  }
}

setInterval(() => {
  if (state.live) {
    wave.u.push(level(state.micAn));
    wave.a.push(state.agAn ? level(state.agAn) : (state.agentEventLevel || 0));
    if (wave.u.length > 600) { wave.u.splice(0, 200); wave.a.splice(0, 200); }
  }
  drawWave();
}, 60);
window.addEventListener("resize", drawWave);

/* ------------------------------------------------------------ call log */

function clearEmpty() { $("emptyState")?.remove(); }
function scrollDown() { const t = $("transcript"); t.scrollTop = t.scrollHeight; }

function turn(role, text, typed) {
  clearEmpty();
  if (state.last?.role === role && state.last.node.isConnected) {
    state.last.node.querySelector(".txt").append((role === "caller" ? " " : "") + text);
  } else {
    const row = el("div", `turn ${role}`);
    const txt = el("div", "txt", text);
    if (typed) txt.append(el("span", "typed", "typed"));
    row.append(el("span", "t", stamp()), el("span", "who", role === "agent" ? "Mitu" : "Caller"), txt);
    $("transcript").append(row);
    state.last = { role, node: row };
  }
  scrollDown();
}

function addTool(ev) {
  clearEmpty();
  const row = el("div", "act");
  const d = el("details");
  const s = el("summary");
  s.insertAdjacentHTML("beforeend", ICON.tool);
  s.append(el("span", "fn", ev.name.replace(/_/g, " ")));
  const args = { ...(ev.args || {}) };
  if (args.order_id) { s.append(stampEl(args.order_id)); delete args.order_id; }
  const rest = Object.entries(args).map(([k, v]) => `${k} ${v}`).join(" · ");
  if (rest) s.append(el("span", "args", rest));
  d.append(s, el("pre", "", ev.result));
  row.append(el("span", "t", stamp()), el("span"), d);
  $("transcript").append(row);
  state.last = { role: "tool", node: row };
  scrollDown();
}

const ACTION = { ticket: "ticket", sms: "SMS", order: "order", callback: "callback", site_visit: "engineer visit" };
function addFlag(ev) {
  clearEmpty();
  const what = ACTION[ev.action] || ev.action;
  const row = el("div", "flagrow");
  const box = el("div", "flag" + (ev.status === "auto_fixed" ? " ok" : ev.status === "needs_review" ? " bad" : ""));
  if (ev.status === "checking") box.append(`Claimed a ${what} that wasn't made: `, el("q", "", ev.sentence), " · correcting");
  else if (ev.status === "auto_fixed") box.append(`Corrected · the ${what} is now real`);
  else box.append(`Needs review · ${what} claimed but not made: `, el("q", "", ev.sentence));
  row.append(el("span", "t", stamp()), el("span"), box);
  $("transcript").append(row);
  state.last = null;
  scrollDown();
}

function addMark(text, err = false) {
  clearEmpty();
  $("transcript").append(el("div", "mark" + (err ? " err" : ""), text));
  state.last = null;
  scrollDown();
}

/* ------------------------------------------------------------ type as caller */

async function sayText(text) {
  const r = await (await fetch("/api/say", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, client_id: CLIENT_ID }),
  })).json();
  if (!r.ok) addMark(`Not sent: ${r.error}`, true);
}
$("typeForm").onsubmit = (e) => {
  e.preventDefault();
  const text = $("typeInput").value.trim();
  if (!text) return;
  $("typeInput").value = "";
  sayText(text);
};

/* ------------------------------------------------------------ usage */

function tone(i, pct) {
  i.style.width = Math.min(100, pct) + "%";
  i.className = pct >= 90 ? "bad" : pct >= 70 ? "warn" : "";
}

function renderUsage(s) {
  if (!s) return;
  $("modelChip").textContent = s.model;
  $("activeChip").textContent = `${s.active_calls} on call`;
  $("activeChip").dataset.on = s.active_calls > 0 ? "1" : "0";
  const t = s.today, m = s.month, c = s.this_call, L = s.limits;
  $("tpmUsed").textContent = num.format(L.tpm_used_last_60s);
  $("tpmLimit").textContent = "/ " + num.format(L.tpm_limit);
  tone($("tpmFill"), L.tpm_pct);
  if (c) { $("callTokens").textContent = num.format(c.prompt + c.completion); $("callCost").textContent = usd(c.cost_usd, 4); }
  $("todayTokens").textContent = num.format(t.prompt + t.completion);
  $("todayCost").textContent = usd(t.cost_usd);
  $("todayCalls").textContent = t.calls ? `${t.calls}` : "";
  $("monthTokens").textContent = num.format(m.prompt + m.completion);
  $("monthCost").textContent = usd(m.cost_usd);
  $("monthCalls").textContent = m.calls ? `${m.calls}` : "";
  $("budgetText").textContent = `${usd(m.cost_usd)} / $${L.monthly_budget_usd}`;
  tone($("budgetFill"), L.budget_pct);
  $("avgCall").textContent = t.calls ? usd(t.cost_usd / t.calls, 4) : "—";
  $("audioShare").textContent = m.prompt ? Math.round((100 * m.in_audio) / m.prompt) + "%" : "—";
  $("rpmLimit").textContent = L.rpm_limit;
  $("rpdLimit").textContent = L.rpd_limit;
  $("tierNote").textContent = s.tier_note === "free" ? "Free tier · actual bill ৳0" : "Estimate · see Google Cloud billing";
  const p = s.prices_per_million;
  $("priceNote").textContent = `per 1M · in $${p.input_text}/$${p.input_audio} · out $${p.output_text}/$${p.output_audio} · $1 = ৳${s.usd_to_bdt}`;
}

async function refreshUsage() { try { renderUsage(await (await fetch(`/api/usage?client=${CLIENT_ID}`)).json()); } catch {} }
let usageTimer = null;
const refreshUsageSoon = () => { clearTimeout(usageTimer); usageTimer = setTimeout(refreshUsage, 300); };

/* ------------------------------------------------------------ dispatch log (one feed, newest first) */

function feedItems(d) {
  const items = [];
  for (const g of d.guardrail) items.push({ key: "g" + g.id, at: g.created_at, kind: "Flag", review: g.status === "needs_review",
    head: [el("span", "", ACTION[g.action] || g.action), statusEl(g.status)], body: g.sentence, bn: true });
  for (const t of d.tickets) items.push({ key: "t" + t.id, at: t.created_at, kind: "Ticket", review: !!t.needs_human,
    head: [stampEl("#" + t.id), el("span", "", t.category.replace(/_/g, " ")), t.order_id ? stampEl(t.order_id) : null, statusEl(t.needs_human ? "needs_review" : t.status)],
    body: t.description });
  for (const o of d.orders) items.push({ key: "o" + o.id, at: o.ordered_at, kind: "Order",
    head: [stampEl(o.id), el("span", "mono", `${num.format(o.bags)} ${o.product_code}`), el("span", "mono muted", money(o.amount_bdt)), statusEl(o.status)],
    body: (o.note || "").replace(/^Draft created by AI agent; must be read back and confirmed by the caller\.\s*/, "") });
  for (const v of d.site_visits) items.push({ key: "v" + v.id, at: v.created_at, kind: "Visit",
    head: [stampEl("#" + v.id), el("span", "", v.location)], body: [v.purpose, v.preferred_date].filter(Boolean).join(" · ") });
  for (const c of d.callbacks) items.push({ key: "c" + c.id, at: c.created_at, kind: "Callback",
    head: [stampEl("#" + c.id), el("span", "", c.department)], body: c.reason });
  for (const s of d.sms) items.push({ key: "s" + s.id, at: s.created_at, kind: "SMS",
    head: [el("span", "mono", s.to_phone)], body: s.body });
  return items.sort((a, b) => String(b.at).localeCompare(String(a.at)));
}

async function refreshActivity() {
  let d;
  try { d = await (await fetch("/api/activity")).json(); } catch { return; }
  const items = feedItems(d);
  const first = state.seen === null;
  state.seen ??= new Set(items.map((i) => i.key));
  const ol = $("activityLists");
  ol.innerHTML = "";
  if (!items.length) ol.append(el("li", "d-empty", "Nothing yet"));
  let fresh = 0;
  for (const it of items) {
    const isNew = !first && !state.seen.has(it.key);
    if (isNew) { state.seen.add(it.key); fresh++; }
    const li = el("li", "d-item" + (it.review ? " review" : "") + (isNew ? " fresh" : ""));
    const head = el("div", "d-head");
    head.append(el("span", "d-kind", it.kind), ...it.head.filter(Boolean));
    li.append(el("span", "d-time", hhmm(it.at) || "today"), head);
    if (it.body) li.append(el("div", "d-body" + (it.bn ? " bn" : ""), it.body));
    ol.append(li);
  }
  if (fresh && !document.querySelector('.tab[data-tab="activity"]').classList.contains("active")) {
    state.unseen += fresh;
    $("activityBadge").textContent = state.unseen;
    $("activityBadge").hidden = false;
  }
}

/* ------------------------------------------------------------ tabs + phrases */

document.querySelectorAll(".tab").forEach((t) => {
  t.onclick = () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
    for (const id of ["usage", "activity", "ideas"]) $("tab-" + id).hidden = id !== t.dataset.tab;
    if (t.dataset.tab === "activity") { state.unseen = 0; $("activityBadge").hidden = true; }
  };
});

const PHRASES = [
  ["Orders", [
    "আমার AC-50231 অর্ডারের ট্রাক এখন কোথায়?",
    "Driver er number ta ektu diben?",
    "Ajke 300 bag PCC order dite chai, Fatullah te delivery, porshu lagbe.",
    "AC-50260 order ta keno pending?"]],
  ["Account", [
    "আমার বকেয়া কত? আজকের BEFTN পেমেন্ট কি জমা হয়েছে?",
    "Statement ta amake SMS kore pathan.",
    "একজন লোক বিকাশে টাকা পাঠাতে বলছে কোম্পানির নামে, এটা কি ঠিক?"]],
  ["Price and dealers", [
    "Gazipur e PCC cement er dam koto bosta?",
    "Tongi te kache kon dealer ache? Number ta SMS koren.",
    "Mymensingh e kothay pabo?"]],
  ["Building", [
    "২০ বাই ৩০ ফুট ছাদ ঢালাই, ৫ ইঞ্চি পুরু, কত বস্তা সিমেন্ট লাগবে?",
    "Chad dhalai er jonno PCC na OPC bhalo?",
    "ঢালাইয়ের পর কত দিন কিউরিং করতে হবে?",
    "What is the strength class of your OPC?"]],
  ["Complaints", [
    "গত চালানে ৬টা বস্তা ছেঁড়া ছিল, AC-50177।",
    "Cement e dola dola jomat, ar dhalai thik moto set hocche na.",
    "বস্তায় ওজন কম মনে হচ্ছে।"]],
  ["Other", [
    "আমি আনোয়ার সিমেন্টের ডিলার হতে চাই, কী কী লাগবে?",
    "Amader project e 8000 bag lagbe, special price paoa jabe?",
    "Ami manusher sathe kotha bolte chai."]],
];

function renderPhrases() {
  const root = $("ideas");
  for (const [title, lines] of PHRASES) {
    const g = el("div", "phr-group");
    g.append(el("h3", "", title));
    for (const line of lines) {
      const b = el("button", "phr");
      b.type = "button";
      b.insertAdjacentHTML("beforeend", ICON.arrow);
      b.append(el("span", "", line));
      b.onclick = () => { if (state.live) sayText(line); };
      g.append(b);
    }
    root.append(g);
  }
}

/* ------------------------------------------------------------ live events */

let wsRetry = 500;
function connectEvents() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/ws?client=${CLIENT_ID}`);
  ws.onopen = () => { wsRetry = 500; };
  ws.onclose = () => { setTimeout(connectEvents, wsRetry); wsRetry = Math.min(wsRetry * 2, 8000); };
  ws.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    switch (ev.type) {
      case "hello": renderUsage(ev.snapshot); break;
      case "call_started":
        setStatus("live", "On call");
        startTimer();
        addMark(`Call #${ev.call_id} · ${ev.phone}`);
        break;
      case "call_ended": {
        const dur = $("callTimer").textContent;
        addMark(`Ended${dur ? " · " + dur : ""}`);
        endCall();
        refreshActivity();
        setTimeout(() => loadCaller(state.persona), 800);
        break;
      }
      case "user_text": turn("caller", ev.text, ev.typed); break;
      case "agent_text": turn("agent", ev.text); break;
      case "agent_speaking": state.agentEventLevel = ev.speaking ? 0.5 : 0; break;
      case "tool": addTool(ev); break;
      case "guardrail": addFlag(ev); break;
      case "activity_changed": refreshActivity(); break;
      case "usage": refreshUsageSoon(); break;
      case "error": addMark(`Agent error: ${ev.message}`, true); break;
    }
  };
}

/* ------------------------------------------------------------ start */

loadPersonas();
loadMics();
renderPhrases();
refreshUsage();
refreshActivity();
connectEvents();
drawWave();
setInterval(refreshUsage, 5000);
setInterval(refreshActivity, 15000);
