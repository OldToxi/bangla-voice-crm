/* Anwar Cement AI call-centre prototype: browser client.
   - WebRTC audio to the agent (POST /api/offer, SmallWebRTC protocol)
   - Live events from /api/events (transcript, tool calls, usage)
   - Usage / CRM activity panels */

const $ = (id) => document.getElementById(id);
// Each browser tab is its own "phone": it only sees events of the calls it placed.
const CLIENT_ID = (crypto.randomUUID && crypto.randomUUID()) || String(Math.random()).slice(2);
const bdt = new Intl.NumberFormat("en-IN");
const tok = new Intl.NumberFormat("en-US");

const state = {
  pc: null, dc: null, stream: null, pingTimer: null, timerTimer: null, meterRaf: null, audioCtx: null,
  callStart: null, callId: null, last: null, persona: null, seen: {}, unseen: 0, usdToBdt: 122,
};

/* ------------------------------------------------------------ helpers */

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
const money = (n) => "৳" + bdt.format(Math.round(n || 0));
const usd = (n, d = 4) => "$" + (n || 0).toFixed(d);
const timeOnly = (iso) => (iso ? iso.slice(11, 16) : "");

function setStatus(stateName, text) {
  $("callStatus").dataset.state = stateName;
  $("callStatusText").textContent = text;
  const btn = $("callBtn");
  btn.dataset.state = stateName === "error" ? "idle" : stateName;
  $("callBtnText").textContent =
    stateName === "live" ? "End call" : stateName === "connecting" ? "Connecting…" : "Call Anwar Cement";
  $("personaSelect").disabled = stateName === "live" || stateName === "connecting";
  $("micSelect").disabled = stateName === "live" || stateName === "connecting";
  $("typeInput").disabled = stateName !== "live";
  $("typeBtn").disabled = stateName !== "live";
}

$("typeForm").onsubmit = async (e) => {
  e.preventDefault();
  const text = $("typeInput").value.trim();
  if (!text) return;
  $("typeInput").value = "";
  const r = await (await fetch("/api/say", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, client_id: CLIENT_ID }),
  })).json();
  if (!r.ok) addSys(`Could not send: ${r.error}`, true);
};

const ACTION_WORDS = {
  ticket: "a ticket", sms: "an SMS", order: "an order", callback: "a callback", site_visit: "an engineer visit",
};

function addGuard(ev) {
  $("emptyState")?.remove();
  const what = ACTION_WORDS[ev.action] || ev.action;
  const box = el("div", "guard" + (ev.status === "auto_fixed" ? " ok" : ev.status === "needs_review" ? " bad" : ""));
  if (ev.status === "checking") {
    box.append("Guardrail: Mitu said ", el("q", "", ev.sentence), ` but no ${what} was actually made. Asked her to do it now.`);
  } else if (ev.status === "auto_fixed") {
    box.append(`Guardrail: fixed. ${what[0].toUpperCase() + what.slice(1)} was really created after the correction.`);
  } else {
    box.append(`Guardrail: needs review. Mitu claimed ${what} that was not made: `, el("q", "", ev.sentence));
  }
  $("transcript").append(box);
  state.last = null;
  scrollDown();
}

/* ------------------------------------------------------------ caller panel */

async function loadPersonas() {
  const list = await (await fetch("/api/personas")).json();
  const sel = $("personaSelect");
  sel.innerHTML = "";
  for (const p of list) {
    const o = el("option");
    o.value = p.phone;
    const role = p.type === "unknown" ? "" : ` · ${p.type}`;
    o.textContent = `${p.name}${p.business_name ? " (" + p.business_name + ")" : ""}${role}`;
    sel.appendChild(o);
  }
  sel.onchange = () => loadCaller(sel.value);
  loadCaller(sel.value);
}

async function loadCaller(phone) {
  state.persona = phone;
  const c = await (await fetch(`/api/caller/${phone}`)).json();
  const card = $("callerCard");
  card.innerHTML = "";
  if (!c.found) {
    card.append(el("div", "caller-name", "Unknown number"));
    card.append(el("span", "caller-type", "not in CRM"));
    const kv = el("dl", "kv");
    kv.append(el("dt", "", "Caller ID"), el("dd", "mono", c.phone));
    card.append(kv);
    card.append(el("p", "hint", "Tests how Mitu handles a first-time caller: asks name, district and need."));
    renderLastCalls(card, c.last_calls);
    return;
  }
  card.append(el("div", "caller-name", c.name));
  card.append(el("span", `caller-type ${c.type}`, c.type));
  const kv = el("dl", "kv");
  const row = (k, v, cls) => { if (v) kv.append(el("dt", "", k), el("dd", cls || "", v)); };
  row("Business", c.business_name);
  row("Dealer code", c.dealer_code, "mono");
  row("Caller ID", c.phone, "mono");
  row("Location", [c.upazila, c.district].filter(Boolean).join(", "));
  row("Language", c.language_pref);
  card.append(kv);

  if (c.type === "dealer" || c.type === "retailer") {
    const pct = Math.min(100, (100 * c.outstanding_bdt) / Math.max(c.credit_limit_bdt, 1));
    const credit = el("div", "credit");
    const top = el("div", "small");
    top.innerHTML = `<b>${money(c.outstanding_bdt)}</b> outstanding of ${money(c.credit_limit_bdt)} limit`;
    const bar = el("div", "credit-bar");
    const fill = el("div", "credit-fill" + (c.outstanding_bdt > c.credit_limit_bdt ? " over" : ""));
    fill.style.width = pct + "%";
    bar.append(fill);
    const avail = el("div", "small muted",
      c.available_credit_bdt >= 0 ? `Available credit ${money(c.available_credit_bdt)}` : `Over limit by ${money(-c.available_credit_bdt)}`);
    credit.append(top, bar, avail);
    card.append(credit);
  }
  if (c.recent_orders?.length) {
    const ul = el("ul", "mini-orders");
    for (const o of c.recent_orders.slice(0, 4)) {
      const li = el("li");
      li.append(el("span", "mono", `${o.id} · ${o.bags} ${o.product_code}`), el("span", `status ${o.status}`, o.status === "pending_confirmation" ? "pending" : o.status.replace(/_/g, " ")));
      ul.append(li);
    }
    card.append(ul);
  }
  if (c.notes) card.append(el("p", "hint", c.notes));
  renderLastCalls(card, c.last_calls);
}

function renderLastCalls(card, calls) {
  if (!calls?.length) return;
  const box = el("div", "last-calls");
  box.append(el("div", "last-calls-title", "Previous calls (Mitu sees these)"));
  for (const c of calls) box.append(el("p", "last-call", c.summary));
  card.append(box);
}

async function loadMics() {
  try {
    const devices = await navigator.mediaDevices.enumerateDevices();
    const sel = $("micSelect");
    const current = sel.value;
    sel.innerHTML = '<option value="">Default microphone</option>';
    devices.filter((d) => d.kind === "audioinput" && d.deviceId !== "default").forEach((d, i) => {
      const o = el("option", "", d.label || `Microphone ${i + 1}`);
      o.value = d.deviceId;
      sel.append(o);
    });
    sel.value = current;
  } catch { /* ignore */ }
}

/* ------------------------------------------------------------ call (WebRTC) */

function waitForIce(pc) {
  if (pc.iceGatheringState === "complete") return Promise.resolve();
  return new Promise((resolve) => {
    const done = () => { if (pc.iceGatheringState === "complete") { pc.removeEventListener("icegatheringstatechange", done); resolve(); } };
    pc.addEventListener("icegatheringstatechange", done);
    setTimeout(resolve, 2500); // don't wait forever
  });
}

async function negotiate(restart = false) {
  const pc = state.pc;
  const offer = await pc.createOffer();
  await pc.setLocalDescription(offer);
  await waitForIce(pc);
  const res = await fetch("/api/offer", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      sdp: pc.localDescription.sdp, type: pc.localDescription.type,
      pc_id: state.pcId || null, restart_pc: restart,
      request_data: { caller_phone: state.persona, client_id: CLIENT_ID },
    }),
  });
  if (!res.ok) throw new Error(`Server refused the call (${res.status})`);
  const answer = await res.json();
  state.pcId = answer.pc_id;
  await pc.setRemoteDescription({ type: answer.type, sdp: answer.sdp });
}

async function startCall() {
  setStatus("connecting", "Connecting");
  try {
    const deviceId = $("micSelect").value;
    state.stream = await navigator.mediaDevices.getUserMedia({
      audio: { deviceId: deviceId ? { exact: deviceId } : undefined, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
    });
    loadMics();
    startMeter(state.stream);

    const pc = new RTCPeerConnection({ iceServers: [{ urls: "stun:stun.l.google.com:19302" }] });
    state.pc = pc;
    state.pcId = null;
    // Server expects audio as the first transceiver and video as the second.
    pc.addTransceiver(state.stream.getAudioTracks()[0], { direction: "sendrecv" });
    pc.addTransceiver("video", { direction: "recvonly" });

    const dc = pc.createDataChannel("chat", { ordered: true });
    state.dc = dc;
    dc.onopen = () => { state.pingTimer = setInterval(() => dc.readyState === "open" && dc.send("ping: " + Date.now()), 1000); };
    dc.onmessage = async (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === "signalling" && msg.message?.type === "renegotiate") await negotiate();
        if (msg.type === "signalling" && msg.message?.type === "peerLeft") endCall();
      } catch { /* non-JSON */ }
    };

    pc.ontrack = (ev) => { if (ev.track.kind === "audio") $("agentAudio").srcObject = new MediaStream([ev.track]); };
    pc.onconnectionstatechange = () => {
      if (pc.connectionState === "connected") setStatus("live", "On call");
      if (["failed", "closed"].includes(pc.connectionState)) endCall();
    };

    await negotiate();
  } catch (e) {
    console.error(e);
    addSys(`Could not start the call: ${e.message}`, true);
    cleanup();
    setStatus("error", "Call failed");
  }
}

function endCall() {
  if (!state.pc && !state.stream) return;
  cleanup();
  setStatus("idle", "Idle");
}

function cleanup() {
  clearInterval(state.pingTimer);
  clearInterval(state.timerTimer);
  cancelAnimationFrame(state.meterRaf);
  state.audioCtx?.close();
  state.audioCtx = null;
  try { state.dc?.close(); } catch {}
  try { state.pc?.close(); } catch {}
  state.stream?.getTracks().forEach((t) => t.stop());
  Object.assign(state, { pc: null, dc: null, stream: null, pcId: null });
  $("micMeter").style.width = "0";
  $("agentSpeaking").classList.remove("on");
  $("callTimer").textContent = "";
}

function startMeter(stream) {
  const ctx = new AudioContext();
  state.audioCtx = ctx;
  const src = ctx.createMediaStreamSource(stream);
  const an = ctx.createAnalyser();
  an.fftSize = 512;
  src.connect(an);
  const buf = new Uint8Array(an.fftSize);
  const tick = () => {
    an.getByteTimeDomainData(buf);
    let peak = 0;
    for (const v of buf) peak = Math.max(peak, Math.abs(v - 128));
    $("micMeter").style.width = Math.min(100, (peak / 128) * 160) + "%";
    state.meterRaf = requestAnimationFrame(tick);
  };
  tick();
}

function startTimer() {
  state.callStart = Date.now();
  clearInterval(state.timerTimer);
  state.timerTimer = setInterval(() => {
    const s = Math.floor((Date.now() - state.callStart) / 1000);
    $("callTimer").textContent = `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  }, 500);
}

$("callBtn").onclick = () => (state.pc ? endCall() : startCall());

/* ------------------------------------------------------------ transcript */

function scrollDown() { const t = $("transcript"); t.scrollTop = t.scrollHeight; }

function bubble(role, text) {
  $("emptyState")?.remove();
  if (state.last?.role === role && state.last.node.isConnected) {
    const b = state.last.node.querySelector(".bubble");
    b.textContent += (role === "caller" ? " " : "") + text;
  } else {
    const m = el("div", `msg ${role}`);
    m.append(el("span", "who", role === "agent" ? "Mitu · AI agent" : "Caller"), el("div", "bubble", text));
    $("transcript").append(m);
    state.last = { role, node: m };
  }
  scrollDown();
}

function addTool(ev) {
  $("emptyState")?.remove();
  const d = el("details", "tool");
  const s = el("summary");
  const args = Object.entries(ev.args || {}).map(([k, v]) => `${k}=${v}`).join("  ");
  s.append(el("span", "tool-tag", `CRM › ${ev.name}`), el("span", "tool-args", args));
  d.append(s, el("pre", "", ev.result));
  $("transcript").append(d);
  state.last = { role: "tool", node: d };
  scrollDown();
}

function addSys(text, err = false) {
  $("emptyState")?.remove();
  $("transcript").append(el("div", "sys" + (err ? " err" : ""), text));
  state.last = null;
  scrollDown();
}

/* ------------------------------------------------------------ usage panel */

function gauge(fillEl, pct) {
  fillEl.style.width = Math.min(100, pct) + "%";
  fillEl.classList.toggle("warn", pct >= 70 && pct < 90);
  fillEl.classList.toggle("hot", pct >= 90);
}

function renderUsage(s) {
  if (!s) return;
  state.usdToBdt = s.usd_to_bdt;
  $("modelChip").textContent = s.model;
  $("activeChip").textContent = `${s.active_calls} active call${s.active_calls === 1 ? "" : "s"}`;
  const t = s.today, m = s.month, c = s.this_call, L = s.limits;
  $("costTodayUsd").textContent = usd(t.cost_usd);
  $("costTodayBdt").textContent = "৳" + (t.cost_usd * s.usd_to_bdt).toFixed(2);
  $("tierNote").textContent = s.tier_note === "free"
    ? "Free tier: your actual bill is ৳0. Figures show what this would cost on the paid tier."
    : "Paid tier: estimated from token counts; check Google Cloud Billing for the real bill.";

  $("tpmText").textContent = `${tok.format(L.tpm_used_last_60s)} / ${tok.format(L.tpm_limit)}`;
  gauge($("tpmFill"), L.tpm_pct);
  $("budgetText").textContent = `${usd(m.cost_usd, 3)} / $${L.monthly_budget_usd}`;
  gauge($("budgetFill"), L.budget_pct);

  if (c) {
    $("callTokens").textContent = tok.format(c.prompt + c.completion);
    $("callCost").textContent = `${usd(c.cost_usd)} · ${c.turns} turns`;
  }
  $("todayTokens").textContent = tok.format(t.prompt + t.completion);
  $("todaySub").textContent = `${t.calls} calls · ${usd(t.cost_usd, 3)}`;
  $("monthTokens").textContent = tok.format(m.prompt + m.completion);
  $("monthSub").textContent = `${m.calls} calls · ${usd(m.cost_usd, 3)}`;
  $("avgCall").textContent = t.calls ? usd(t.cost_usd / t.calls) : "–";
  $("rpmLimit").textContent = L.rpm_limit;
  $("rpdLimit").textContent = L.rpd_limit;
  $("ioMonth").textContent = `${tok.format(m.prompt)} / ${tok.format(m.completion)}`;
  $("audioShare").textContent = m.prompt ? Math.round((100 * m.in_audio) / m.prompt) + "% audio" : "–";
  const p = s.prices_per_million;
  $("priceNote").textContent =
    `Cost estimate per 1M tokens: input text $${p.input_text}, input audio $${p.input_audio}, output text $${p.output_text}, ` +
    `output audio $${p.output_audio}. 1 USD = ৳${s.usd_to_bdt}. Edit these in .env to match Google's current price page.`;
}

async function refreshUsage() {
  try { renderUsage(await (await fetch(`/api/usage?client=${CLIENT_ID}`)).json()); } catch {}
}
let usageTimer = null;
function refreshUsageSoon() { clearTimeout(usageTimer); usageTimer = setTimeout(refreshUsage, 300); }

/* ------------------------------------------------------------ CRM activity */

const GROUPS = [
  ["guardrail", "Guardrail flags (claimed but not done)", (g) => [`Call #${g.call_id} · ${g.action.replace("_", " ")}`, g.status.replace("_", " "), `${timeOnly(g.created_at)} · ${g.note || ""}`, `“${g.sentence}”`, false, `flag-${g.status}`]],
  ["tickets", "Tickets", (t) => [`#${t.id} · ${t.category.replace(/_/g, " ")}`, t.priority, `${t.customer_phone || ""} ${t.order_id ? "· " + t.order_id : ""} · ${timeOnly(t.created_at)}`, t.description, t.needs_human]],
  ["orders", "Orders placed by AI", (o) => [`${o.id} · ${o.bags} bags ${o.product_code}`, o.status.replace(/_/g, " "), `${money(o.amount_bdt)} · ${o.ordered_at}`, o.note]],
  ["site_visits", "Engineer site visits", (v) => [`Visit #${v.id} · ${v.location}`, v.status, `${v.project_type || ""} · ${v.preferred_date || "date TBD"}`, v.purpose]],
  ["callbacks", "Callbacks", (c) => [`#${c.id} · ${c.department}`, c.status, `${c.customer_phone} · ${c.preferred_time || "any time"}`, c.reason]],
  ["sms", "SMS outbox (not really sent)", (s) => [`To ${s.to_phone}`, timeOnly(s.created_at), "", s.body]],
];

async function refreshActivity() {
  let data;
  try { data = await (await fetch("/api/activity")).json(); } catch { return; }
  const root = $("activityLists");
  root.innerHTML = "";
  let fresh = 0;
  for (const [key, title, fmt] of GROUPS) {
    const g = el("div", "act-group");
    const h = el("h3");
    h.append(el("span", "", title), el("span", "", String(data[key].length)));
    g.append(h);
    if (!data[key].length) g.append(el("p", "act-empty", "Nothing yet"));
    state.seen[key] ??= new Set(data[key].map((x) => x.id));
    for (const item of data[key]) {
      const [top, tag, meta, body, human, extraCls] = fmt(item);
      const isNew = !state.seen[key].has(item.id);
      if (isNew) { state.seen[key].add(item.id); fresh++; }
      const box = el("div", "act-item" + (human ? " human" : "") + (isNew ? " fresh" : "") + (extraCls ? " " + extraCls : ""));
      const tr = el("div", "act-top");
      tr.append(el("b", "", top), el("span", "status", human ? "needs human" : tag));
      box.append(tr);
      if (meta.trim()) box.append(el("div", "act-meta", meta));
      if (body) box.append(el("div", "", body));
      g.append(box);
    }
    root.append(g);
  }
  if (fresh && !document.querySelector('.tab[data-tab="activity"]').classList.contains("active")) {
    state.unseen += fresh;
    $("activityBadge").textContent = state.unseen;
    $("activityBadge").hidden = false;
  }
}

/* ------------------------------------------------------------ tabs + ideas */

document.querySelectorAll(".tab").forEach((t) => {
  t.onclick = () => {
    document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === t));
    for (const id of ["usage", "activity", "ideas"]) $("tab-" + id).hidden = id !== t.dataset.tab;
    if (t.dataset.tab === "activity") { state.unseen = 0; $("activityBadge").hidden = true; }
  };
});

const IDEAS = [
  ["Orders & delivery", "Dealer: Md. Anisul Haque", [
    "আমার AC-50231 অর্ডারের ট্রাক এখন কোথায়?",
    "Driver er number ta ektu diben?",
    "Ajke 300 bag PCC order dite chai, Fatullah te delivery, porshu lagbe.",
    "AC-50260 order ta keno pending?"]],
  ["Account & payment", "Dealer or retailer", [
    "আমার বকেয়া কত? আজকের BEFTN পেমেন্ট কি জমা হয়েছে?",
    "Statement ta amake SMS kore pathan.",
    "একজন লোক বিকাশে টাকা পাঠাতে বলছে কোম্পানির নামে, এটা কি ঠিক?"]],
  ["Price & where to buy", "Home builder: Shirin Akter / unknown caller", [
    "Gazipur e PCC cement er dam koto bosta?",
    "Tongi te kache kon dealer ache? Number ta SMS koren.",
    "Mymensingh e kothay pabo?"]],
  ["Technical advice", "Home builder / engineer", [
    "২০ বাই ৩০ ফুট ছাদ ঢালাই, ৫ ইঞ্চি পুরু, কত বস্তা সিমেন্ট লাগবে?",
    "Chad dhalai er jonno PCC na OPC bhalo?",
    "ঢালাইয়ের পর কত দিন কিউরিং করতে হবে?",
    "What is the strength class and standard of your OPC?",
    "Cement bosta ghore kivabe rakhbo?"]],
  ["Complaints", "Retailer: Shahidul Islam", [
    "গত চালানে ৬টা বস্তা ছেঁড়া ছিল, AC-50177।",
    "Cement e dola dola jomat, ar dhalai thik moto set hocche na.",
    "বস্তায় ওজন কম মনে হচ্ছে।"]],
  ["Other departments", "Anyone", [
    "আমি আনোয়ার সিমেন্টের ডিলার হতে চাই, কী কী লাগবে?",
    "Amader project e 8000 bag lagbe, special price paoa jabe?",
    "Engineer ke site e pathano jabe? Khulshi, Chattogram.",
    "Ami manusher sathe kotha bolte chai."]],
];

function renderIdeas() {
  const root = $("ideas");
  root.append(el("p", "footnote", "Say these out loud during a call. Switch the caller on the left to test each type of customer."));
  for (const [title, forWho, lines] of IDEAS) {
    const g = el("div", "idea-group");
    g.append(el("h3", "", title));
    lines.forEach((l, i) => {
      const d = el("div", "idea", l);
      if (i === 0) d.prepend(el("span", "who-for", forWho));
      g.append(d);
    });
    root.append(g);
  }
}

/* ------------------------------------------------------------ live events */

function connectEvents() {
  const es = new EventSource(`/api/events?client=${CLIENT_ID}`);
  es.onmessage = (m) => {
    const ev = JSON.parse(m.data);
    switch (ev.type) {
      case "hello": renderUsage(ev.snapshot); break;
      case "call_started":
        state.callId = ev.call_id;
        $("callIdLabel").textContent = `Call #${ev.call_id} · caller ${ev.phone}`;
        addSys(`Call #${ev.call_id} connected`);
        setStatus("live", "On call");
        startTimer();
        break;
      case "call_ended":
        addSys(`Call ended${$("callTimer").textContent ? " · " + $("callTimer").textContent : ""} · transcript saved to CRM`);
        endCall();
        refreshActivity();
        setTimeout(() => loadCaller(state.persona), 800); // show the new "previous call" note
        break;
      case "user_text": bubble("caller", ev.text); break;
      case "guardrail": addGuard(ev); break;
      case "agent_text": bubble("agent", ev.text); break;
      case "agent_speaking": $("agentSpeaking").classList.toggle("on", ev.speaking); break;
      case "tool": addTool(ev); break;
      case "activity_changed": refreshActivity(); break;
      case "usage": refreshUsageSoon(); break;
      case "error": addSys(`Agent error: ${ev.message}`, true); break;
    }
  };
  es.onerror = () => { /* browser retries automatically */ };
}

/* ------------------------------------------------------------ start */

loadPersonas();
loadMics();
renderIdeas();
refreshUsage();
refreshActivity();
connectEvents();
setInterval(refreshUsage, 5000);
setInterval(refreshActivity, 15000);
