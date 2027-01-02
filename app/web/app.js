// SPDX-FileCopyrightText: 2026 Corey Koval
// SPDX-License-Identifier: MIT
"use strict";
const $ = (id) => document.getElementById(id);
const BANDS = ["160m", "80m", "60m", "40m", "30m", "20m", "17m", "15m", "12m", "10m", "6m", "2m", "70cm"];
let socket = null;
let state = null;
let clockSkew = 0; // PC clock minus phone clock, in seconds
let stopped = false; // the helper said goodbye
let lastHeard = 0; // when anything last arrived, by the phone's own steady clock
let retry = 0;
let giveUp = 0; // the timer that shows a lost connection
let whyLost = "";
let openedAt = 0;
let waitingFor = 0; // when an action was sent, until the PC answers
let stopAsked = 0; // when Stop was pressed, until the PC answers it
let lastAlert = null;
let shownLayout = "";
let layoutChangedAt = 0;
let audio = null;
let touching = false;

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text; // decodes come off the air, so never as HTML
  if (className) node.className = className;
  return node;
}

function connect() {
  clearTimeout(retry);
  retry = 0;
  const mine = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
  socket = mine;
  lastHeard = performance.now();
  mine.binaryType = "arraybuffer";
  mine.onopen = () => {
    if (socket !== mine) return;
    openedAt = performance.now();
    if (whyLost) mine.send(`back ${whyLost}`); // for the log on the PC
    whyLost = "";
    if (stopAsked) send("halt"); // first, as it may not have got through before
    watchWaterfall();
  };
  mine.onmessage = (event) => {
    if (socket !== mine) return;
    lastHeard = performance.now();
    if (event.data instanceof ArrayBuffer) {
      drawRows(new Uint8Array(event.data));
      return;
    }
    const message = JSON.parse(event.data);
    if (message.type === "state") {
      clearTimeout(giveUp);
      giveUp = 0;
      state = message;
      clockSkew = message.now - Date.now() / 1000;
      $("pair").hidden = true;
      $("main").hidden = false;
      stopped = false;
      render();
      checkAlert();
    } else {
      if (!message.ok) wanted = null;
      if (message.action === "halt") stopAsked = 0;
      waitingFor = 0;
      showResult(message.text, message.ok);
    }
  };
  mine.onclose = (event) => {
    if (socket === mine) lost(event.code, `closed with code ${event.code}`);
  };
}

function lost(code, why) {
  socket = null;
  whyLost = whyLost || `${why}, page ${document.hidden ? "hidden" : "showing"}`;
  stopped = code === 4000;
  if (code === 4401) {
    clearTimeout(giveUp);
    giveUp = 0;
    whyLost = "";
    state = null;
    $("main").hidden = true;
    $("pair").hidden = false;
    $("code").focus();
    return;
  }
  $("main").hidden = false;
  const showLost = () => {
    state = null;
    render();
  };
  // A short drop mends itself, so keep the list on show for a moment.
  if (stopped || !state) showLost();
  else {
    if (!giveUp) giveUp = setTimeout(showLost, 3000);
    render(); // the controls go dead at once
  }
  retry = setTimeout(connect, giveUp ? 300 : 1500);
}

// The PC sends something at least every 5 seconds. A phone can take minutes to notice by itself
// that a connection has died, and would show old news until then.
function checkConnection() {
  const now = performance.now();
  if (stopAsked && now - stopAsked > 15000) {
    stopAsked = 0;
    showResult("Can't reach the PC. Use Halt Tx in WSJT-X", false);
  }
  if (waitingFor && now - waitingFor > 25000) {
    waitingFor = 0;
    showResult("The PC didn't answer", false);
  }
  if (!socket) return;
  if (now - lastHeard > 12000) drop("heard nothing for 12 s");
  // The PC answers Stop within 4 seconds, so the connection must be dead.
  else if (stopAsked && now - Math.max(stopAsked, openedAt) > 5000) drop("no answer to Stop");
}

function drop(why) {
  const dead = socket;
  lost(0, why);
  dead.close();
}

const isOpen = () => Boolean(socket) && socket.readyState === WebSocket.OPEN;

function send(action, argument) {
  socket.send(JSON.stringify({ action, argument, auto_clear: $("auto-clear").checked }));
}

function act(action, argument) {
  if (action === "halt") {
    stopAsked = performance.now();
    showResult("Stopping…", true);
    if (isOpen()) send("halt");
    else if (!socket) connect(); // it is sent as soon as the PC can be reached
    return;
  }
  if (!isOpen()) {
    showResult("Not connected to the PC", false);
    return;
  }
  waitingFor = performance.now();
  showResult("Sending…", true);
  send(action, argument);
}

function showResult(text, ok) {
  $("result").textContent = text;
  $("result").className = ok ? "" : "bad";
}

const describe = (station) => station.message
  + (station.worked && !station.missed_rr73 ? " \u00b7 worked before" : "");

// Ages count in steps of 10 s in FT8 and 5 s in FT4, and show once over two steps.
const ageStep = () => (state.period < 15 ? 5 : 10);

function invite(station) {
  if (state.next === station.call) return "Next \u2713 Tap to cancel";
  if (!station.to_me) return "";
  const age = Math.round(Date.now() / 1000 + clockSkew - station.at);
  return (station.missed_rr73 ? "Tap to resend RR73" : "Tap to answer") + (inContact() ? " next" : "")
    + (age > 2 * ageStep() ? ` \u00b7 ${Math.floor(age / ageStep()) * ageStep()} s ago` : "");
}

// Stations transmit in alternate periods. You answer in the one after theirs.
function isOurTurn(station, margin = 0) {
  const now = (Date.now() / 1000 + clockSkew + margin) % 86400;
  // WSJT-X drops the half second from FT4 times, so 7.5 s arrives as 7 s.
  const periods = Math.floor(now / state.period) - Math.round(station.time_ms / 1000 / state.period);
  return Math.abs(periods) % 2 === 1;
}

// If the page moved just before the tap, the wrong station may be under your finger.
function tapRow(action) {
  if (Date.now() - layoutChangedAt < 350) showResult("The list just moved. Tap again", false);
  else action();
}

// Rows are kept and updated in place, so a redraw can't steal a tap or jump the page.
function updateRows(list, stations) {
  const rows = new Map([...list.children].map((row) => [row.dataset.call, row]));
  stations.forEach((station, i) => {
    let row = rows.get(station.call);
    if (!row) {
      row = el("li");
      row.dataset.call = station.call;
      const button = el("button");
      const name = el("span");
      const title = el("span", "", "title");
      title.append(el("b", station.call), el("span", "", "place"));
      name.append(title, el("small"), el("em"));
      const numbers = el("span", "", "numbers");
      numbers.append(el("span", "", "snr"), el("small", "", "path"));
      button.append(name, numbers);
      button.onclick = () => tapRow(() => act("answer", station.call));
      row.append(button);
      if (list === $("cqs")) {
        const pounce = el("button", "Pounce", "pounce");
        pounce.setAttribute("aria-label", `Pounce on ${station.call}`);
        pounce.onclick = () => tapRow(() => act("hunt", station.call));
        row.append(pounce);
      }
    }
    rows.delete(station.call);
    row.querySelector("small").textContent = describe(station);
    row.querySelector(".place").textContent = station.place;
    row.querySelector(".path").textContent = station.path;
    row.querySelector("button").classList.toggle("chosen", state.next === station.call);
    row.querySelector("em").textContent = invite(station);
    row.querySelector(".snr").textContent = `${station.snr > 0 ? "+" : ""}${station.snr} dB`;
    if (list.children[i] !== row) list.insertBefore(row, list.children[i] || null);
  });
  for (const row of rows.values()) row.remove();
}

// During a contact, a tap lines the station up instead of dropping the one you are working.
const inContact = () => ["answered", "logged"].includes(state.stage)
  && (state.status.tx_enabled || state.status.transmitting);

function showTurns() {
  if (!state) return;
  for (const station of state.stations) {
    const row = $("cqs").querySelector(`[data-call="${CSS.escape(station.call)}"] button`);
    if (row) row.classList.toggle("waiting", !isOurTurn(station, 1));
    const mine = $("me").querySelector(`[data-call="${CSS.escape(station.call)}"] em`);
    if (mine) mine.textContent = invite(station);
  }
}

function cardTitle(s) {
  if (state.stage === "logged") return `Logged ${s.dx_call} \u2713`;
  if (state.stage === "answered") return `${s.dx_call} answered you`;
  if (s.tx_message.startsWith("CQ ")) return "Calling CQ, no answer yet";
  return s.dx_call ? `Calling ${s.dx_call}, no answer yet` : "Transmit is on";
}

const showLines = (lines) => lines.map((line) => el("li", line.text, line.sent ? "sent" : ""));

// The station you are after: what it is doing, and whether it is being called.
function showHunt(hunt) {
  $("hunt").hidden = !hunt;
  $("hunt-form").hidden = Boolean(hunt) || !state || !state.connected;
  if (!hunt) return;
  $("hunt").classList.toggle("calling", hunt.calling);
  $("hunt-title").textContent = hunt.calling ? `Calling ${hunt.call}` : `Waiting for ${hunt.call}`;
  $("hunt-where").textContent = [hunt.place, hunt.path].filter(Boolean).join(" \u00b7 ");
  $("hunt-lines").replaceChildren(...showLines(hunt.lines));
  $("unhunt").disabled = !isOpen();
  showHuntStatus(hunt);
}

function showHuntStatus(hunt) {
  const age = Math.floor((Date.now() / 1000 + clockSkew - hunt.heard_at) / ageStep()) * ageStep();
  const old = age > 2 * ageStep();
  const heard = !hunt.heard_at ? "Not heard yet"
    : `${hunt.snr > 0 ? "+" : ""}${hunt.snr} dB${old ? `, ${age} s ago` : ""}`;
  // One thing at a time after the callsign, or the line is too long for a phone.
  const trying = old ? ` \u00b7 ${age} s ago` : hunt.tries > 1 ? ", no answer" : ` \u00b7 ${heard}`;
  $("hunt-status").textContent = hunt.problem
    || (hunt.trying ? `It's calling ${hunt.trying}${trying}`
      : hunt.working ? `Working ${hunt.working} \u00b7 ${heard}` : heard);
}

function render() {
  if (touching) return; // redrawing now would lose the tap; it catches up on release
  const online = Boolean(state && state.connected);
  const s = online ? state.status : null;
  $("banner").hidden = online;
  $("banner").textContent = state ? "The PC helper is running, but it can't hear WSJT-X."
    : stopped ? "The helper was stopped on the PC. This page reconnects when it starts again."
      : "Lost the connection to the PC. Trying again\u2026";
  $("freq").textContent = s ? (s.freq / 1e6).toFixed(3) : "--";
  $("mode").textContent = s ? `MHz ${s.mode}` : "";
  $("radio").textContent = !s ? "Offline" : !isOpen() ? "Reconnecting" : s.transmitting ? "Transmitting" : s.tx_enabled ? "Tx ready" : "Receiving";
  $("radio").className = !s || !isOpen() ? "" : s.transmitting ? "tx" : s.tx_enabled ? "armed" : "";
  $("cq").disabled = $("band").disabled = !online || !isOpen();

  showTuning(s);
  const hunt = online ? state.hunt : null;
  // One card for the station you are after: this one until it answers, then the contact's.
  const answered = hunt && hunt.calling && state.stage === "answered";
  showHunt(answered ? null : hunt);
  if (answered) $("hunt-form").hidden = true;
  const stage = online && !(hunt && !answered && s.dx_call === hunt.call && state.stage === "calling"
    && !s.tx_message.startsWith("CQ ")) ? state.stage : "";
  $("card").hidden = !stage;
  $("card").classList.toggle("answered", stage === "answered");
  $("card").classList.toggle("logged", stage === "logged");
  $("card-title").textContent = stage ? cardTitle(s) : "";
  // For a station you called that went to someone else, which takes it off the list.
  $("keep-after").hidden = stage !== "calling" || Boolean(hunt) || !s.dx_call || s.tx_message.startsWith("CQ ");
  $("keep-after").disabled = !isOpen();
  // A CQ may still have the last station's name in WSJT-X.
  const where = stage && state.where && !cardTitle(s).startsWith("Calling CQ") ? state.where : {};
  $("where").textContent = [where.place, where.path].filter(Boolean).join(" \u00b7 ");
  $("notice").textContent = online ? state.notice : "";
  const qso = online ? state.qso.slice(state.notice ? -2 : -3) : [];
  $("qso").replaceChildren(...showLines(qso));

  const stations = online ? state.stations : [];
  const me = stations.filter((d) => d.to_me);
  // Like WSJT-X's "Hide Worked Before". Someone calling you is always shown.
  const everyone = stations.filter((d) => !d.to_me);
  const cqs = everyone.filter((d) => !d.worked);
  $("log-problem").textContent = online ? state.log_problem : "";
  updateRows($("me"), me);
  updateRows($("cqs"), cqs);
  showTurns();
  $("me-section").hidden = !me.length;
  $("me-section").classList.toggle("first", online && !inContact());
  $("nobody").hidden = cqs.length > 0;
  $("nobody").textContent = everyone.length ? "Nobody new right now" : "Nobody right now";
  $("hint").textContent = cqs.length ? "\u00b7 green: answer now" : "";

  const layout = [me.map((d) => d.call), cqs.map((d) => d.call), stage, hunt && !answered, online && inContact(), online].join("|");
  if (layout !== shownLayout) layoutChangedAt = Date.now();
  shownLayout = layout;

  const logged = state ? state.logged : [];
  $("logged-section").hidden = !logged.length;
  $("logged").replaceChildren(...logged.map((q) =>
    el("li", `${q.time}  ${q.call}  ${q.band} ${q.mode}  sent ${q.sent}, got ${q.rcvd}`)));
}

function checkAlert() {
  const alert = state.alert;
  const id = alert ? alert.id : 0;
  // Stay quiet about anything from before this page opened or while it was away.
  if (lastAlert !== null && id > lastAlert && state.now - id < 20) {
    if (alert.kind === "called") showResult(`${alert.call} is calling you`, true);
    if (alert.kind === "repeat") showResult(`${alert.call} still needs your RR73`, true);
    if (alert.kind === "waiting") showResult(`Logged. ${alert.call} is calling you`, true);
    if (alert.kind === "pounce") showResult(`Pouncing on ${alert.call}`, true);
    if (alert.kind === "hunt_over") showResult(alert.text, false);
    if (alert.kind === "answered" || alert.kind === "logged") {
      $("card").classList.remove("flash");
      void $("card").offsetWidth; // restarts the animation
      $("card").classList.add("flash");
    }
    if (navigator.vibrate) navigator.vibrate(["logged", "pounce"].includes(alert.kind) ? 80 : [200, 100, 200]);
    if (soundOn() && alert.kind !== "pounce") beep(alert.kind === "logged" ? [660] : [880, 1175]);
  }
  lastAlert = id;
}

// --- Audio frequencies and the waterfall ---

const LOW = 200, HIGH = 3000; // Hz across the waterfall, as in spectrum.py
const across = (hertz) => `${((hertz - LOW) / (HIGH - LOW)) * 100}%`;
let picking = "tx";
let wanted = null; // the frequency asked for, until WSJT-X shows it

const PALETTE = Uint32Array.from({ length: 256 }, (_, i) => {
  const v = i / 255; // black, blue, yellow, white; little-endian ABGR
  const red = Math.min(1, Math.max(0, v * 2.6 - 0.75));
  const green = Math.min(1, Math.max(0, v * 1.9 - 0.4));
  const blue = v < 0.45 ? v * 1.7 : Math.max(0.15, 0.765 - (v - 0.45) * 2) + Math.max(0, v - 0.75) * 3;
  return (255 << 24) | (Math.min(1, blue) * 255 << 16) | (green * 255 << 8) | (red * 255);
});

function watchWaterfall() {
  if (!socket || socket.readyState !== WebSocket.OPEN) return;
  const shown = !$("tune").hidden && !document.hidden;
  if (shown) $("rows").getContext("2d").clearRect(0, 0, 448, 120);
  socket.send(shown ? "waterfall on" : "waterfall off");
}

// Newest at the top, like WSJT-X. Rows arrive oldest first.
function drawRows(levels) {
  const canvas = $("rows");
  const { width, height } = canvas;
  const count = Math.min(height, Math.floor(levels.length / width));
  if (!count) return;
  const context = canvas.getContext("2d");
  const image = context.createImageData(width, count);
  const pixels = new Uint32Array(image.data.buffer);
  for (let row = 0; row < count; row += 1) {
    const from = levels.length - (row + 1) * width;
    for (let x = 0; x < width; x += 1) pixels[row * width + x] = PALETTE[levels[from + x]];
  }
  context.drawImage(canvas, 0, count);
  context.putImageData(image, 0, 0);
}

function showTuning(s) {
  $("tx-shown").textContent = s ? `Tx ${s.tx_offset}` : "Tx --";
  $("rx-shown").textContent = s ? `Rx ${s.rx_offset}` : "Rx --";
  for (const node of $("tune").querySelectorAll("button, input:not(#auto-clear)")) node.disabled = !s || !isOpen();
  if (!s || $("tune").hidden) return;
  for (const which of ["tx", "rx"]) {
    const mark = $(`${which}-mark`);
    mark.style.left = across(s[`${which}_offset`]);
    mark.style.width = `${(state.signal_width / (HIGH - LOW)) * 100}%`;
    $(`pick-${which}`).setAttribute("aria-pressed", String(which === picking));
  }
  const offset = s[`${picking}_offset`];
  if (wanted === offset) wanted = null;
  if (document.activeElement !== $("hertz")) $("hertz").value = wanted ?? offset;
  $("hold").checked = state.hold_tx === true;
  $("hold").disabled = state.hold_tx === null;
  $("sound-problem").textContent = state.sound_problem;
  const busy = $("busy").getContext("2d");
  busy.clearRect(0, 0, 448, 1);
  busy.fillStyle = "#e0b04c";
  for (const hertz of state.signals) busy.fillRect((hertz - LOW) / 6.25, 0, state.signal_width / 6.25, 1);
}

function setOffset(hertz) {
  wanted = Math.min(HIGH, Math.max(LOW, Math.round(hertz)));
  $("hertz").value = wanted;
  act(picking, String(wanted));
}

function openTuning(open) {
  $("tune").hidden = !open;
  $("tune-toggle").setAttribute("aria-expanded", String(open));
  localStorage.setItem("tuning", open ? "open" : "");
  if (state) render();
  watchWaterfall();
}

$("tune-toggle").onclick = () => openTuning($("tune").hidden);
for (const which of ["tx", "rx"]) {
  $(`pick-${which}`).onclick = () => {
    picking = which;
    wanted = null;
    render();
  };
}
$("fall").onclick = (event) => {
  const box = $("fall").getBoundingClientRect();
  const hertz = LOW + ((event.clientX - box.left) / box.width) * (HIGH - LOW);
  // Centre the signal under the finger. A frequency names its lowest edge.
  if (state && state.status) setOffset(Math.round((hertz - state.signal_width / 2) / 10) * 10);
};
let stepTimer = 0;
for (const button of $("exact").querySelectorAll("[data-step]")) {
  button.onclick = () => { // several quick taps make one move
    const start = wanted ?? state.status[`${picking}_offset`];
    wanted = Math.min(HIGH, Math.max(LOW, start + Number(button.dataset.step)));
    $("hertz").value = wanted;
    clearTimeout(stepTimer);
    stepTimer = setTimeout(() => wanted !== null && setOffset(wanted), 500);
  };
}
$("exact").onsubmit = (event) => {
  event.preventDefault();
  $("hertz").blur(); // which sends it
};
$("hertz").onchange = () => {
  const hertz = Number($("hertz").value);
  if (hertz >= LOW && hertz <= HIGH) setOffset(hertz);
  else showResult(`Choose a frequency from ${LOW} to ${HIGH} Hz`, false);
};
$("clear").onclick = () => act("clear");
$("hold").onchange = () => act("hold", $("hold").checked ? "on" : "off");
$("auto-clear").checked = localStorage.getItem("auto-clear") === "on";
$("auto-clear").onchange = () => localStorage.setItem("auto-clear", $("auto-clear").checked ? "on" : "off");
for (let hertz = 500; hertz < HIGH; hertz += 500) {
  const mark = el("span", String(hertz));
  mark.style.left = across(hertz);
  $("scale").append(mark);
}

// Chrome fires this once the page can be installed, which needs HTTPS.
let installer = null;
addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault();
  installer = event;
  $("install-app").hidden = false;
});
$("install-app").onclick = () => {
  installer.prompt();
  installer = null; // each one works once
  $("install-app").hidden = true;
};
$("install-help").hidden = isSecureContext;

// Keeps the screen on while the page is showing. Browsers only allow this over HTTPS.
async function stayAwake() {
  if (document.hidden || !navigator.wakeLock) return;
  try {
    await navigator.wakeLock.request("screen");
  } catch {
    // Battery saver refuses it, which is the phone owner's choice.
  }
}
document.addEventListener("visibilitychange", () => {
  touching = false; // a touch that was under way never ends here
  if (!document.hidden) {
    if (socket) checkConnection();
    else if (retry) connect();
  }
  stayAwake();
  watchWaterfall();
});
stayAwake();

const soundOn = () => localStorage.getItem("sound") !== "off";

function beep(notes) {
  if (!audio) return; // browsers allow sound only after the first tap
  notes.forEach((frequency, i) => {
    const start = audio.currentTime + i * 0.16;
    const tone = new OscillatorNode(audio, { frequency });
    const volume = new GainNode(audio, { gain: 0.25 });
    volume.gain.setTargetAtTime(0, start + 0.1, 0.02);
    tone.connect(volume).connect(audio.destination);
    tone.start(start);
    tone.stop(start + 0.25);
  });
}

function showSound() {
  $("sound").textContent = soundOn() ? "Sound on" : "Sound off";
}

function tick() {
  if (!state) return;
  const now = Date.now() / 1000 + clockSkew;
  $("clock-bar").style.transform = `scaleX(${(now % state.period) / state.period})`;
  if (touching) return;
  showTurns(); // only the colour changes, so nothing moves
  if (state.hunt) showHuntStatus(state.hunt);
}

$("sound").onclick = () => {
  localStorage.setItem("sound", soundOn() ? "off" : "on");
  showSound();
  if (soundOn()) beep([880, 1175]);
};
showSound();
$("band").append(new Option("Band", ""), ...BANDS.map((band) => new Option(band, band)));
$("band").onchange = () => {
  if ($("band").value) act("band", $("band").value);
  $("band").value = "";
};
$("keep-after").onclick = () => act("hunt", state.status.dx_call);
$("unhunt").onclick = () => act("unhunt");
$("hunt-form").onsubmit = (event) => {
  event.preventDefault();
  $("hunt-call").blur();
  act("hunt", $("hunt-call").value);
  $("hunt-call").value = "";
};
$("cq").onclick = () => act("cq");
$("halt").onclick = () => act("halt");
$("pair").onsubmit = async (event) => {
  event.preventDefault();
  $("pair-error").textContent = "";
  try {
    const response = await fetch("/pair", { method: "POST", body: JSON.stringify({ code: $("code").value }) });
    if (response.ok) connect();
    else $("pair-error").textContent = "That code didn't work. Check the PC, because the code may have changed.";
  } catch {
    $("pair-error").textContent = "Can't reach the PC.";
  }
  $("code").value = "";
};
addEventListener("pointerdown", () => {
  touching = true;
});
addEventListener("click", () => {
  audio = audio || new AudioContext();
  audio.resume();
}, true);
for (const type of ["pointerup", "pointercancel"]) {
  addEventListener(type, () => setTimeout(() => { // after the click has been handled
    touching = false;
    render();
  }, 50));
}
setInterval(tick, 200);
setInterval(checkConnection, 1000);
openTuning(localStorage.getItem("tuning") === "open");
connect();
