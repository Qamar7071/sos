"use strict";
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
  return data;
}

function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (err ? " err" : "");
  t.hidden = false;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.hidden = true), 4000);
}

/* ---------------- tabs ---------------- */
const PAGES = {
  dashboard: ["Dashboard", "Your silent SOS is watching over you."],
  contacts: ["Emergency contacts", "People who get your SOS on WhatsApp, SMS and Email."],
  guide: ["How to signal", "The Signal for Help — learn it in 10 seconds."],
  history: ["Alert history", "Every SOS that was sent or cancelled."],
  settings: ["Settings", "Message, detection and delivery channels."],
};
function showTab(name) {
  $$(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.tab === name));
  $("#pageTitle").textContent = PAGES[name][0];
  $("#pageSub").textContent = PAGES[name][1];
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + name));
  if (name === "history") loadHistory();
  if (name === "settings") loadSettings();
  window.scrollTo({ top: 0 });
  if (location.hash !== "#" + name) history.replaceState(null, "", "#" + name);
}
$$(".nav-item").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
$$("[data-goto]").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.goto)));

/* ---------------- camera ---------------- */
let camOn = false;
$("#camStart").onclick = async () => {
  await api("/api/camera/start", { method: "POST", body: {} });
  setTimeout(() => ($("#video").src = "/video_feed?t=" + Date.now()), 600);
};
$("#camStop").onclick = () => api("/api/camera/stop", { method: "POST" });

const POSE_TEXT = { open_palm: "Open palm", thumb_tucked: "Thumb tucked", fist: "Fist", other: "Hand seen", no_hand: "No hand" };

function renderCamera(c) {
  if (c.running !== camOn) {
    camOn = c.running;
    if (camOn && !$("#video").src.includes("video_feed")) $("#video").src = "/video_feed?t=" + Date.now();
    if (!camOn) $("#video").removeAttribute("src");
  }
  $("#cameraBox").classList.toggle("on", camOn);
  $("#liveTag").hidden = !camOn;
  $("#camStart").disabled = camOn;
  $("#camStop").disabled = !camOn;
  $("#fps").textContent = camOn && c.fps ? `${c.fps} fps` : "";
  $("#camError").textContent = c.error || "";
  $("#pillCam").className = "chip-status " + (camOn ? "ok" : c.error ? "bad" : "");
  $("#statPose").textContent = camOn ? POSE_TEXT[c.hand_pose] || "—" : "Camera off";

  $("#handPose").textContent = camOn ? POSE_TEXT[c.hand_pose] || c.hand_pose : "—";
  $("#prediction").textContent = c.prediction ? c.prediction.replace(/_/g, " ") : "—";
  $("#confidence").textContent = c.prediction ? Math.round(c.confidence * 100) + "%" : "—";

  const stage = camOn ? c.signal_stage : 0;
  const pose = c.hand_pose;
  $("#step1").classList.toggle("lit", stage >= 1 || pose === "open_palm");
  $("#step2").classList.toggle("lit", stage >= 2 || pose === "thumb_tucked");
  $("#step3").classList.toggle("lit", stage >= 3 && pose === "fist");

  $("#bars").innerHTML = (c.top || [])
    .map(([name, p]) => `<div class="bar ${["help", "danger"].includes(name) ? "hot" : ""}">
        <span>${esc(name.replace(/_/g, " "))}</span><div class="track"><div class="fill" style="width:${(p * 100).toFixed(0)}%"></div></div><span>${(p * 100).toFixed(0)}%</span></div>`)
    .join("");
}

/* ---------------- SOS ---------------- */
const STATE_TEXT = { idle: "Monitoring", detected: "SOS detected (auto-send off)", countdown: "SOS detected — sending…", sending: "Sending alerts…", sent: "Alert sent", failed: "Alert failed" };

let countdownTotal = 5;
function renderSOS(s, contacts) {
  const card = $("#sosCard");
  const banner = $("#banner");
  const alarm = ["countdown", "sending"].includes(s.state);
  banner.className = "banner " + (alarm ? "alarm" : !contacts ? "warn" : "");
  $("#bannerTitle").textContent = alarm ? "SOS detected — alerting your contacts" : !contacts ? "Add an emergency contact" : "Protection is active";
  $("#bannerSub").textContent = alarm ? s.reason : !contacts
    ? "No one will be alerted yet. Open Contacts and add at least one person."
    : `Show the Signal for Help to the camera — ${contacts} contact(s) get WhatsApp, SMS and Email instantly.`;
  $("#statContacts").textContent = contacts;
  card.className = "card sos-card " + s.state;
  $("#sosStateText").textContent = STATE_TEXT[s.state] || s.state;
  let detail = "Auto alert is armed. Show the hand sign or press SOS.";
  if (s.state === "detected") detail = `${s.reason}. Auto-send is off — press SOS to alert your contacts.`;
  else if (["countdown", "sending"].includes(s.state)) detail = s.reason;
  else if (s.state === "sent" || s.state === "failed") detail = `${s.reason}`;
  else if (s.cooldown_left > 0) detail = `Last alert just sent. Next automatic alert possible in ${s.cooldown_left}s.`;
  if (!contacts) detail = "⚠ No emergency contacts yet — add one in the Contacts tab.";
  $("#sosDetail").textContent = detail;
  $("#cameraBox").classList.toggle("alarm", ["countdown", "sending"].includes(s.state));

  $("#sosResults").innerHTML = (s.last_results || [])
    .map((r) => `<li class="${r.ok ? "ok" : "err"}"><b>${esc(r.contact)}</b> · ${esc(r.channel)}<em>${esc(r.detail)}</em></li>`)
    .join("");

  const ov = $("#overlay");
  if (s.state === "countdown") {
    ov.hidden = false;
    $("#countNum").textContent = Math.ceil(s.seconds_left);
    const frac = countdownTotal ? Math.max(0, s.seconds_left / countdownTotal) : 0;
    $("#countRing").style.strokeDashoffset = (339.3 * (1 - frac)).toFixed(1);
    $("#overlayReason").textContent = s.reason;
    $("#overlayContacts").textContent = contacts;
  } else if (s.state === "sending") {
    $("#countNum").textContent = "…";
  } else {
    if (!ov.hidden && (s.state === "sent" || s.state === "failed")) {
      const ok = (s.last_results || []).filter((r) => r.ok).length;
      loadHistory();
      const errs = [...new Set((s.last_results || []).filter((r) => !r.ok).map((r) => r.detail))];
      toast(s.state === "sent" ? `SOS sent ✓ (${ok} message(s) delivered)` : "SOS could not be sent: " + (errs.join(" · ") || "check Settings"), s.state !== "sent");
    }
    ov.hidden = true;
  }
  if (s.location) {
    $("#pillLoc").className = "chip-status ok";
    $("#statLoc").textContent = "On";
  }

  // auto-send failed -> offer click-to-send WhatsApp / Gmail (no API keys needed)
  lastSOS = s;
  const fb = s.fallback || [];
  $("#fbOpen").hidden = !fb.length;
  if (fbSeen === null) fbSeen = ["sent", "failed"].includes(s.state) ? "" : s.alert_id; // no popup for an old alert on page load
  if (fb.length && s.alert_id && s.alert_id !== fbSeen) {
    fbSeen = s.alert_id;
    showFallback(fb, s.message);
  }
}

/* ---------------- manual fallback (no API keys) ---------------- */
let lastSOS = null;
let fbSeen = null;
let fbMessage = "";
// on a phone, mailto: opens the Gmail / Mail app with everything filled in
const IS_PHONE = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
function showFallback(items, message) {
  fbMessage = message || "";
  $("#fbList").innerHTML = items
    .map((f) => {
      const mail = IS_PHONE && f.mailto ? f.mailto : f.gmail;
      return `<div class="fb-item"><b>${esc(f.name)}</b><div class="btn-row">
        ${f.whatsapp ? `<a class="btn fb-wa" href="${esc(f.whatsapp)}" target="_blank" rel="noopener">WhatsApp</a>` : ""}
        ${mail ? `<a class="btn fb-mail" href="${esc(mail)}" target="_blank" rel="noopener">${IS_PHONE ? "Email" : "Gmail"}</a>` : ""}
      </div></div>`;
    })
    .join("");
  $("#fallback").hidden = false;
}
$("#fbList").addEventListener("click", (e) => {
  const a = e.target.closest("a");
  if (a) a.classList.add("done");
});
$("#fbClose").onclick = () => ($("#fallback").hidden = true);
$("#fbOpen").onclick = () => lastSOS && showFallback(lastSOS.fallback || [], lastSOS.message);
$("#phoneCopy").onclick = async () => {
  try {
    await navigator.clipboard.writeText($("#phoneUrl").textContent);
    toast("Phone link copied ✓ — send it to your phone");
  } catch {
    toast("Could not copy — select the link and copy it", true);
  }
};
$("#fbCopy").onclick = async () => {
  try {
    await navigator.clipboard.writeText(fbMessage);
    toast("Message copied ✓");
  } catch {
    toast("Could not copy the message", true);
  }
};

$("#sosBtn").onclick = async () => {
  const r = await api("/api/sos/trigger", { method: "POST", body: {} });
  if (r.result === "already_active") toast("SOS already in progress");
  poll();
};
$("#cancelBtn").onclick = async () => {
  await api("/api/sos/cancel", { method: "POST" });
  $("#overlay").hidden = true;
  toast("SOS cancelled. Stay safe 💚");
};
$("#sendNowBtn").onclick = async () => {
  await api("/api/sos/trigger", { method: "POST", body: { now: true } });
  poll();
};

/* ---------------- polling ---------------- */
async function poll() {
  try {
    const st = await api("/api/status");
    renderCamera(st.camera);
    renderSOS(st.sos, st.contacts);
    const m = st.model;
    const pm = $("#pillModel");
    pm.className = "chip-status " + (m.status === "ready" ? "ok" : m.status === "loading" ? "warn" : "bad");
    pm.title = m.error || "Gesture model " + m.status;
    if (st.phone_url && $("#phoneUrl").textContent !== st.phone_url) {
      $("#phoneUrl").textContent = st.phone_url;
      $("#phoneCard").hidden = false;
    }
  } catch (e) {
    $("#pillModel").className = "chip-status bad";
  }
}
setInterval(poll, 400);
poll();

/* ---------------- location ---------------- */
function shareLocation(silent) {
  if (!navigator.geolocation) return silent || toast("Location not supported by this browser", true);
  navigator.geolocation.watchPosition(
    (pos) => {
      const { latitude: lat, longitude: lng, accuracy } = pos.coords;
      api("/api/location", { method: "POST", body: { lat, lng, accuracy } });
      $("#locText").innerHTML = `Sharing: <b>${lat.toFixed(5)}, ${lng.toFixed(5)}</b> (±${Math.round(accuracy)} m) · <a href="https://maps.google.com/?q=${lat},${lng}" target="_blank" rel="noopener">View on map</a>`;
      $("#pillLoc").className = "chip-status ok";
      $("#statLoc").textContent = "On";
      $("#locBtn").textContent = "Sharing ✓";
    },
    (err) => {
      $("#pillLoc").className = "chip-status warn";
      if (!silent) toast("Location permission denied: " + err.message, true);
    },
    { enableHighAccuracy: true, maximumAge: 30000 }
  );
}
$("#locBtn").onclick = () => shareLocation(false);

/* ---------------- contacts ---------------- */
let contacts = [];
const initials = (n) => n.split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
const avClass = (id) => "av" + ([...id].reduce((a, ch) => a + ch.charCodeAt(0), 0) % 5);
const avatar = (c) => `<span class="avatar ${avClass(c.id)}">${esc(initials(c.name))}</span>`;

async function loadContacts() {
  contacts = await api("/api/contacts");
  $("#contactCount").textContent = contacts.length;
  $("#contactsHint").textContent = contacts.length ? `${contacts.filter((c) => c.active).length} active` : "";

  $("#miniContacts").innerHTML = contacts.length
    ? contacts.slice(0, 5).map((c) => `<li>
        ${avatar(c)}
        <span class="who"><b>${esc(c.name)}</b><small>${esc(c.relation ? c.relation + " · " : "")}${esc(c.phone || c.email)}</small></span>
        <span class="dots">${c.via_whatsapp ? '<i class="wa" title="WhatsApp"></i>' : ""}${c.via_sms ? '<i class="sms" title="SMS"></i>' : ""}${c.via_email ? '<i class="mail" title="Email"></i>' : ""}</span>
      </li>`).join("")
    : `<li class="empty">No contacts yet — add the people who should get your SOS.</li>`;

  $("#contactList").innerHTML = contacts.length
    ? contacts.map((c) => `<div class="contact ${c.active ? "" : "off"}" data-id="${c.id}">
        ${avatar(c)}
        <div class="info">
          <b>${esc(c.name)}</b> ${c.relation ? `<span class="rel">· ${esc(c.relation)}</span>` : ""}${c.active ? "" : ' <span class="rel">(paused)</span>'}
          <small>${esc(c.phone || "No phone")}${c.email ? " · " + esc(c.email) : ""}</small>
          <div class="tags">
            ${c.via_whatsapp ? '<span class="tag wa">WhatsApp</span>' : ""}
            ${c.via_sms ? '<span class="tag sms">SMS</span>' : ""}
            ${c.via_email ? '<span class="tag mail">Email</span>' : ""}
          </div>
        </div>
        <div class="actions">
          <button class="btn small" data-act="test">Send test</button>
          <button class="btn small" data-act="edit">Edit</button>
          <button class="btn small" data-act="toggle">${c.active ? "Pause" : "Resume"}</button>
          <button class="btn small danger-text" data-act="del">Delete</button>
        </div>
      </div>`).join("")
    : `<div class="empty">Your emergency list is empty.<br>Use the form to add family or friends.</div>`;
}

$("#contactList").addEventListener("click", async (e) => {
  const btn = e.target.closest("button[data-act]");
  if (!btn) return;
  const id = btn.closest(".contact").dataset.id;
  const c = contacts.find((x) => x.id === id);
  try {
    if (btn.dataset.act === "del") {
      if (!confirm(`Delete ${c.name}?`)) return;
      await api(`/api/contacts/${id}`, { method: "DELETE" });
      toast("Contact deleted");
    } else if (btn.dataset.act === "toggle") {
      await api(`/api/contacts/${id}`, { method: "PUT", body: { active: !c.active } });
    } else if (btn.dataset.act === "edit") {
      fillForm(c);
      return;
    } else if (btn.dataset.act === "test") {
      btn.disabled = true;
      btn.textContent = "Sending…";
      const r = await api(`/api/contacts/${id}/test`, { method: "POST" });
      const ok = r.results.filter((x) => x.ok).map((x) => x.channel);
      const bad = r.results.filter((x) => !x.ok);
      if (!r.results.length) toast("No channel selected for this contact", true);
      else if (bad.length) toast(`${ok.length ? "Sent: " + ok.join(", ") + ". " : ""}Failed: ${bad.map((x) => x.channel + " (" + x.detail + ")").join("; ")}`, true);
      else toast("Test sent via " + ok.join(", ") + " ✓");
      if ((r.fallback || []).length) showFallback(r.fallback, r.message);
    }
  } catch (err) {
    toast(err.message, true);
  }
  loadContacts();
});

const form = $("#contactForm");
function fillForm(c) {
  form.id.value = c.id;
  ["name", "relation", "phone", "email", "callmebot_key"].forEach((k) => (form[k].value = c[k] || ""));
  ["via_whatsapp", "via_sms", "via_email"].forEach((k) => (form[k].checked = !!c[k]));
  $("#formTitle").textContent = "Edit contact";
  $("#contactSubmit").textContent = "Update contact";
  form.name.focus();
}
function resetForm() {
  form.reset();
  form.id.value = "";
  $("#formTitle").textContent = "Add emergency contact";
  $("#contactSubmit").textContent = "Save contact";
  $("#contactError").textContent = "";
}
$("#contactReset").onclick = resetForm;
form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = {
    name: form.name.value, relation: form.relation.value, phone: form.phone.value, email: form.email.value,
    callmebot_key: form.callmebot_key.value,
    via_whatsapp: form.via_whatsapp.checked, via_sms: form.via_sms.checked, via_email: form.via_email.checked,
  };
  try {
    if (form.id.value) await api(`/api/contacts/${form.id.value}`, { method: "PUT", body });
    else await api("/api/contacts", { method: "POST", body });
    toast(form.id.value ? "Contact updated" : `${body.name} added to emergency contacts ✓`);
    resetForm();
    loadContacts();
  } catch (err) {
    $("#contactError").textContent = err.message;
  }
});

/* ---------------- settings ---------------- */
const sform = $("#settingsForm");
async function loadSettings() {
  const s = await api("/api/settings");
  for (const el of sform.elements) {
    if (!el.name || !(el.name in s)) continue;
    if (el.type === "checkbox") el.checked = !!s[el.name];
    else if (Array.isArray(s[el.name])) el.value = s[el.name].join(", ");
    else el.value = s[el.name];
  }
  $$(".secret-hint").forEach((h) => (h.textContent = s[h.dataset.for + "_set"] ? "✓ saved — leave empty to keep it" : "not set"));
  $("#cmbField").style.display = s.whatsapp_provider === "callmebot" ? "" : "none";
  countdownTotal = s.countdown_seconds || 5;
}
sform.addEventListener("submit", async (e) => {
  e.preventDefault();
  const body = {};
  for (const el of sform.elements) {
    if (!el.name) continue;
    body[el.name] = el.type === "checkbox" ? el.checked : el.value;
  }
  try {
    await api("/api/settings", { method: "POST", body });
    $("#settingsMsg").textContent = "Saved ✓";
    toast("Settings saved");
    loadSettings();
  } catch (err) {
    toast(err.message, true);
  }
});

/* ---------------- history ---------------- */
async function loadHistory() {
  const log = await api("/api/alerts");
  $("#statSent").textContent = log.filter((h) => h.status === "sent").length;
  $("#historyList").innerHTML = log.length
    ? log.map((h) => `<div class="h-item ${esc(h.status)}">
        <span class="h-badge">${esc(h.status)}</span>
        <div>
          <header><b>${esc(h.reason)}</b><span>${new Date(h.time * 1000).toLocaleString()}</span></header>
          ${(h.results || []).length ? `<ul>${h.results.map((r) => `<li>${r.ok ? "✓" : "✕"} <b>${esc(r.contact)}</b> · ${esc(r.channel)} — ${esc(r.detail)}</li>`).join("")}</ul>` : ""}
        </div>
      </div>`).join("")
    : `<div class="empty">No alerts yet. When an SOS is sent it will appear here.</div>`;
}
$("#histRefresh").onclick = loadHistory;

/* ---------------- init ---------------- */
if (PAGES[location.hash.slice(1)]) showTab(location.hash.slice(1)); // reopen the same tab after a refresh
loadContacts();
loadSettings();
loadHistory();
api("/api/settings").then((s) => s.share_location && shareLocation(true));
