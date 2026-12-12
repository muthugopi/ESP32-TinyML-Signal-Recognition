import csv
import io
import json
import math
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import serial

PORT = os.environ.get("ESP32_PORT", "COM5")
BAUD = int(os.environ.get("ESP32_BAUD", "115200"))
HTTP_PORT = int(os.environ.get("DASHBOARD_PORT", "8765"))
SAMPLE_COUNT = 128
VALID_LABELS = {
    "sine", "square", "triangle", "sawtooth",
    "halfwave", "fullwave", "pulse", "noise",
}
# Spelling variants accepted in training CSVs / SHOW requests, mapped to the
# canonical label understood by the firmware.
LABEL_ALIASES = {
    "half-wave": "halfwave",
    "half_wave": "halfwave",
    "full-wave": "fullwave",
    "full_wave": "fullwave",
}


def normalize_label(label):
    label = str(label).strip().lower()
    return LABEL_ALIASES.get(label, label)
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
SERIAL_LOCK = threading.Lock()
SHOW_SERIAL = None


def release_show_serial():
    global SHOW_SERIAL
    if SHOW_SERIAL is None:
        return
    ser = SHOW_SERIAL
    SHOW_SERIAL = None
    try:
        ser.dtr = False
        ser.rts = False
    except Exception:
        pass
    try:
        ser.close()
    except Exception:
        pass

FONTS = """<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@62..125,400..800&family=IBM+Plex+Sans:wght@400;500;600&display=swap">"""

STYLE = r"""
:root {
  --chassis: #e4e8ee; --panel: #ffffff; --well: #f2f4f8; --ink: #142033; --muted: #56637a;
  --line: #d3d9e3; --accent: #2f4bdc; --accent-deep: #2339b4; --screen: #0b1a2e;
  --sine: #9a6200; --square: #08728a; --triangle: #b8246a;
  --sawtooth: #6d28c9; --halfwave: #178a4c; --fullwave: #c24e00;
  --pulse: #0b6e99; --noise: #5a6472; --ok: #0d7a4c; --bad: #b9342a;
  --display: "Archivo", "Segoe UI", system-ui, sans-serif;
  --text: "IBM Plex Sans", "Segoe UI", system-ui, sans-serif;
  --mono: "Cascadia Code", Consolas, ui-monospace, monospace;
}
*, *::before, *::after { box-sizing: border-box; }
html { color-scheme: light; }
body { margin: 0; min-height: 100vh; background: var(--chassis); color: var(--ink); font: 14px/1.45 var(--text); }
h1, h2, p { margin: 0; }
code { font-family: var(--mono); font-size: .92em; }
button, input { font: inherit; }
button {
  border: 1px solid var(--line); border-radius: 8px; padding: 5px 12px; min-height: 33px;
  background: var(--panel); color: var(--ink); font-weight: 600; cursor: pointer;
  transition: background .15s, border-color .15s, transform .1s;
}
button:hover { border-color: var(--accent); }
button:active { transform: scale(.97); }
button:disabled { opacity: .5; cursor: wait; }
button.primary { background: var(--accent); border-color: var(--accent); color: #fff; }
button.primary:hover { background: var(--accent-deep); }
button.danger { color: var(--bad); }
button.danger:hover { border-color: var(--bad); }
a { color: var(--accent); }
:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

/* Header */
.topbar { display: flex; align-items: center; gap: 24px; padding: 10px 16px; background: var(--screen); color: #fff; }
.brand { display: flex; align-items: center; gap: 12px; margin-right: auto; min-width: 0; }
.brand svg { flex: none; width: 66px; height: 26px; fill: none; stroke: #ffc53d; stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
.brand path { stroke-dasharray: 1; stroke-dashoffset: 1; animation: draw 1.4s .15s ease-in-out forwards; }
h1 { font: 700 19px/1.2 var(--display); font-stretch: 118%; }
.brand p { color: #a9b8d0; font-size: 12px; }
nav { display: flex; gap: 2px; padding: 3px; border-radius: 10px; background: rgba(255,255,255,.08); }
nav a { padding: 6px 12px; border-radius: 7px; color: #c8d3e6; text-decoration: none; font-weight: 500; white-space: nowrap; transition: background .15s, color .15s; }
nav a:hover { color: #fff; background: rgba(255,255,255,.1); }
nav a[aria-current="page"] { background: #fff; color: var(--screen); }

/* Layout */
.shell { max-width: 1440px; margin: 0 auto; padding: 10px; display: grid; gap: 10px; grid-template-columns: 308px minmax(0, 1fr); align-items: start; }
.column { display: grid; grid-template-columns: minmax(0, 1fr); gap: 8px; min-width: 0; }
.panel { background: var(--panel); border: 1px solid var(--line); border-radius: 12px; padding: 10px 12px; min-width: 0; }
.panel h2 { font: 700 14px/1.3 var(--display); font-stretch: 112%; margin-bottom: 6px; }
.hint { color: var(--muted); font-size: 12px; }
.row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
.row > button { flex: 1 1 auto; }
.spread { display: flex; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 4px; }
.spread h2 { margin: 0; }
.spread a { font-size: 12px; }

/* Fields */
input:not([type="file"]) { width: 100%; min-width: 0; min-height: 33px; border: 1px solid var(--line); border-radius: 8px; padding: 4px 10px; background: var(--well); color: var(--ink); }
.connection { display: grid; grid-template-columns: 1fr 92px; gap: 8px; margin-bottom: 8px; }
input[type="file"] { width: 100%; margin: 6px 0; padding: 4px; border: 1px dashed #aeb8c8; border-radius: 8px; background: var(--well); color: var(--muted); font-size: 12px; transition: border-color .15s; }
input[type="file"]:hover { border-color: var(--accent); }
input[type="file"]::file-selector-button { margin-right: 8px; border: 1px solid var(--line); border-radius: 6px; padding: 4px 9px; background: var(--panel); color: var(--ink); font-weight: 600; cursor: pointer; }
.block { width: 100%; }

/* Connection state */
.chip { display: inline-flex; align-items: center; gap: 7px; padding: 3px 10px; border-radius: 99px; background: var(--well); color: var(--muted); font-size: 12px; font-weight: 500; }
.chip::before { content: ""; width: 7px; height: 7px; border-radius: 50%; background: #98a3b5; }
.chip.ok { color: var(--ok); } .chip.ok::before { background: var(--ok); animation: ping 1.8s ease-out infinite; }
.chip.bad { color: var(--bad); } .chip.bad::before { background: var(--bad); }
.chip.plain::before { display: none; }

/* Stored model */
.counts { display: grid; grid-template-columns: repeat(4, 1fr); gap: 6px; margin-bottom: 8px; }
.count { padding: 7px 4px 6px; border-radius: 8px; background: var(--well); border: 1px solid transparent; text-align: center; transition: border-color .25s, background .25s; }
.count svg { display: block; width: 40px; height: 16px; margin: 0 auto; fill: none; stroke: var(--c); stroke-width: 2; stroke-linejoin: round; }
.count strong { display: block; font: 700 19px/1.2 var(--display); font-variant-numeric: tabular-nums; }
.count strong.bump { animation: bump .4s ease-out; }
.count span { color: var(--muted); font-size: 12px; }
.sine { --c: var(--sine); } .square { --c: var(--square); } .triangle { --c: var(--triangle); }
.sawtooth { --c: var(--sawtooth); } .halfwave { --c: var(--halfwave); } .fullwave { --c: var(--fullwave); }
.pulse { --c: var(--pulse); } .noise { --c: var(--noise); }
body[data-cls="sine"] .count.sine, body[data-cls="square"] .count.square, body[data-cls="triangle"] .count.triangle,
body[data-cls="sawtooth"] .count.sawtooth, body[data-cls="halfwave"] .count.halfwave, body[data-cls="fullwave"] .count.fullwave,
body[data-cls="pulse"] .count.pulse, body[data-cls="noise"] .count.noise { border-color: var(--c); background: #fff; }

/* Scope */
.scope { background: var(--screen); border-radius: 12px; overflow: hidden; position: relative; color: #fff; }
.scope canvas { display: block; width: 100%; height: clamp(220px, 36vh, 420px); }
.scope::before { content: ""; position: absolute; z-index: 1; top: 0; left: 0; width: 35%; height: 3px; background: linear-gradient(90deg, transparent, #ffc53d, transparent); opacity: 0; }
body.busy .scope::before { opacity: 1; animation: scan 1.1s linear infinite; }
.readout { display: flex; flex-wrap: wrap; align-items: baseline; justify-content: space-between; gap: 4px 16px; padding: 10px 16px 12px; border-top: 1px solid rgba(255,255,255,.12); }
.readout span { color: #a9b8d0; font-size: 12px; margin-right: 10px; }
#predictedClass { display: inline; font: 700 26px/1.2 var(--display); font-stretch: 118%; }
body[data-cls] #predictedClass { text-transform: capitalize; }
body[data-cls="sine"] #predictedClass { color: #ffc53d; }
body[data-cls="square"] #predictedClass { color: #46d3ea; }
body[data-cls="triangle"] #predictedClass { color: #ff74b2; }
body[data-cls="sawtooth"] #predictedClass { color: #b79cff; }
body[data-cls="halfwave"] #predictedClass { color: #5fd68a; }
body[data-cls="fullwave"] #predictedClass { color: #ffab5e; }
body[data-cls="pulse"] #predictedClass { color: #6fc3ff; }
body[data-cls="noise"] #predictedClass { color: #aab6c6; }
#score { font: 600 16px var(--display); font-variant-numeric: tabular-nums; }

/* Performance */
.performance-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); column-gap: 24px; padding: 8px 14px 6px; background: var(--panel); border: 1px solid var(--line); border-radius: 12px; animation: rise .35s ease-out both; }
.performance-grid:empty { display: none; }
.performance-grid::before { grid-column: 1 / -1; font: 700 13px/1.6 var(--display); font-stretch: 112%; }
#predictionPerformance::before, #performance::before { content: "Last classification run"; }
#trainingPerformance::before { content: "Last training run"; }
.metric { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-content: start; column-gap: 8px; padding: 3px 0; border-top: 1px solid var(--line); }
.metric span { grid-area: 1 / 1; color: var(--muted); font-size: 12px; }
.metric strong { grid-area: 1 / 2; font: 700 14px/1.4 var(--display); font-variant-numeric: tabular-nums; }
.metric small { grid-column: 1 / -1; color: var(--muted); font-size: 10.5px; line-height: 1.3; overflow-wrap: anywhere; }

/* Results and log */
.bottom { display: grid; grid-template-columns: minmax(0, 1.7fr) minmax(0, 1fr); gap: 10px; }
.table-wrap { height: 226px; overflow: auto; }
.empty { color: var(--muted); padding: 8px 0; }
table { width: 100%; border-collapse: collapse; font-size: 12.5px; font-variant-numeric: tabular-nums; }
th { position: sticky; top: 0; background: var(--panel); color: var(--muted); font-weight: 500; }
th, td { padding: 4px 6px; border-bottom: 1px solid var(--line); text-align: left; white-space: nowrap; }
.numeric { text-align: right; }
tbody tr { transition: background .15s; }
tbody tr:hover, tbody tr.active { background: var(--well); }
td .tag { font-weight: 600; color: var(--c); text-transform: capitalize; }
td button { min-height: 0; padding: 2px 10px; font-size: 12px; }
.log { height: 226px; overflow: auto; margin: 0; padding: 8px 10px; border-radius: 8px; background: var(--well); color: var(--muted); font: 11.5px/1.6 var(--mono); white-space: pre-wrap; overflow-wrap: anywhere; }
.log.error { color: var(--bad); }

/* Training confirmation */
.training-success { display: none; align-items: center; gap: 10px; margin-top: 8px; padding: 8px 10px; border-radius: 8px; background: #e6f4ed; color: var(--ok); }
.training-success.is-visible { display: flex; animation: rise .4s cubic-bezier(.2,.8,.2,1); }
.training-success small { display: block; color: var(--muted); }
.training-success svg { flex: none; width: 24px; height: 24px; fill: none; stroke: currentColor; stroke-width: 2.5; }
.training-success.is-visible path { stroke-dasharray: 1; animation: draw .5s .15s ease-out both; }

@keyframes draw { from { stroke-dashoffset: 1; } to { stroke-dashoffset: 0; } }
@keyframes rise { from { opacity: 0; transform: translateY(8px); } to { opacity: 1; transform: none; } }
@keyframes bump { 40% { transform: scale(1.25); color: var(--c); } }
@keyframes ping { 0% { box-shadow: 0 0 0 0 rgba(13,122,76,.45); } 100% { box-shadow: 0 0 0 7px rgba(13,122,76,0); } }
@keyframes scan { from { transform: translateX(-100%); } to { transform: translateX(290%); } }

@media (max-width: 1100px) { .bottom { grid-template-columns: minmax(0, 1fr); } .log { height: 130px; } }
@media (max-width: 820px) { .performance-grid { grid-template-columns: minmax(0, 1fr); } #predictedClass { font-size: 21px; } .shell { grid-template-columns: minmax(0, 1fr); } .topbar { flex-wrap: wrap; gap: 10px; } }
@media (max-width: 480px) { nav { width: 100%; } nav a { flex: 1; text-align: center; padding: 6px 4px; } }
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation: none !important; transition: none !important; }
  .brand path { stroke-dashoffset: 0; }
}
"""


def _head(title):
    return ('<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f'<title>{title}</title>\n{FONTS}\n<style>{STYLE}</style>\n')


def _topbar(current, subtitle):
    def link(href, text, new_tab):
        attrs = ' target="_blank"' if new_tab else ""
        if href == current:
            attrs += ' aria-current="page"'
        return f'<a href="{href}"{attrs}>{text}</a>'

    return f"""<header class="topbar">
  <div class="brand">
    <svg viewBox="0 0 66 26" aria-hidden="true"><path pathLength="1" d="M2 13C5 1 11 1 14 13S21 23 24 17V5H34V21H43V13L49 5L58 21L64 13"/></svg>
    <div><h1>ESP32 Signal Recognition</h1><p>{subtitle}</p></div>
  </div>
  <nav aria-label="Pages">{link("/", "Main", False)}{link("/upload", "Upload data", current != "/upload")}{link("/predict", "Predict", True)}</nav>
</header>
"""


def _count(name, element_id, path):
    return (f'<div class="count {name}"><svg viewBox="0 0 40 16" aria-hidden="true"><path d="{path}"/></svg>'
            f'<strong id="{element_id}">—</strong><span>{name}</span></div>')


# Oscilloscope drawing and small animations shared by the main and predict pages.
SCOPE_JS = r"""
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const TRACE = { sine: "#ffc53d", square: "#46d3ea", triangle: "#ff74b2", sawtooth: "#b79cff", halfwave: "#5fd68a", fullwave: "#ffab5e", pulse: "#6fc3ff", noise: "#aab6c6" };
let lastWave = [[]];
let sweepFrame = 0;

function paintScope(progress) {
  const [samples, label, score] = lastWave;
  const canvas = document.getElementById("scope");
  const ratio = window.devicePixelRatio || 1;
  const W = canvas.clientWidth;
  const H = canvas.clientHeight;
  canvas.width = Math.round(W * ratio);
  canvas.height = Math.round(H * ratio);
  const ctx = canvas.getContext("2d");
  ctx.scale(ratio, ratio);
  ctx.fillStyle = "#0b1a2e";
  ctx.fillRect(0, 0, W, H);

  ctx.lineWidth = 1;
  for (let i = 1; i < 10; i++) {
    ctx.strokeStyle = i === 5 ? "rgba(170,195,235,.32)" : "rgba(170,195,235,.11)";
    const x = Math.round(W * i / 10) + .5;
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke();
  }
  for (let i = 1; i < 8; i++) {
    ctx.strokeStyle = i === 4 ? "rgba(170,195,235,.32)" : "rgba(170,195,235,.11)";
    const y = Math.round(H * i / 8) + .5;
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
  }

  if (!samples || samples.length === 0) {
    ctx.fillStyle = "#a9b8d0";
    ctx.font = "500 13px 'IBM Plex Sans', 'Segoe UI', sans-serif";
    ctx.textAlign = "center";
    ctx.fillText("Classify a CSV to see its waveform here", W / 2, H / 2 - 12);
    return;
  }

  let mean = 0;
  for (const value of samples) mean += value;
  mean /= samples.length;
  let maxAbs = 1;
  for (const value of samples) maxAbs = Math.max(maxAbs, Math.abs(value - mean));

  const color = TRACE[label] || "#ffc53d";
  ctx.strokeStyle = color;
  ctx.shadowColor = color;
  ctx.shadowBlur = 9;
  ctx.lineWidth = 2.2;
  ctx.lineJoin = "round";
  ctx.beginPath();
  const visible = Math.ceil(samples.length * progress);
  for (let i = 0; i < visible; i++) {
    const x = (i / Math.max(1, samples.length - 1)) * W;
    const y = H / 2 - ((samples[i] - mean) / maxAbs) * (H / 2 - 30);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  }
  ctx.stroke();
  ctx.shadowBlur = 0;

  if (label) {
    ctx.fillStyle = color;
    ctx.font = "600 13px 'IBM Plex Sans', 'Segoe UI', sans-serif";
    ctx.textAlign = "left";
    ctx.fillText(label, 12, 20);
    ctx.textAlign = "right";
    ctx.fillText(`${Number(score).toFixed(1)} score`, W - 12, 20);
  }
}

function renderWaveform(samples, label, score) {
  lastWave = [samples || [], label, score];
  if (label) document.body.dataset.cls = label; else delete document.body.dataset.cls;
  cancelAnimationFrame(sweepFrame);
  if (reduceMotion || !lastWave[0].length) { paintScope(1); return; }
  let started = 0;
  const step = now => {
    started = started || now;
    const progress = Math.min(1, (now - started) / 650);
    paintScope(progress);
    if (progress < 1) sweepFrame = requestAnimationFrame(step);
  };
  sweepFrame = requestAnimationFrame(step);
}

window.addEventListener("resize", () => paintScope(1));

function watchText(id, onChange) {
  const element = document.getElementById(id);
  if (element) new MutationObserver(() => onChange(element)).observe(element, { childList: true });
}
watchText("deviceState", el => {
  el.classList.toggle("ok", el.textContent.includes("connected"));
  el.classList.toggle("bad", el.textContent.includes("check serial"));
});
for (const id of ["countSine", "countSquare", "countTriangle", "countSawtooth", "countHalfwave", "countFullwave", "countPulse", "countNoise"]) {
  watchText(id, el => { el.classList.remove("bump"); void el.offsetWidth; el.classList.add("bump"); });
}

function labelCell(label) { return `<span class="tag ${label}">${label}</span>`; }
function markRow(row) {
  document.querySelectorAll("#results tbody tr").forEach(tr => tr.classList.toggle("active", tr.dataset.row === String(row)));
}
"""

SCOPE_PANEL = """<div class="scope">
        <canvas id="scope" role="img" aria-label="Uploaded waveform plot"></canvas>
        <div class="readout">
          <div><span>Predicted type</span><p id="predictedClass">Waiting for a signal</p></div>
          <strong id="score">score —</strong>
        </div>
      </div>"""

SINE = "M1 8C6-1 14-1 20 8S34 17 39 8"
SQUARE = "M1 14V2H20V14H39V2"
TRIANGLE = "M1 8L10 2L29 14L39 8"
SAWTOOTH = "M1 14L20 2L20 14L39 2"
HALFWAVE = "M1 14H10C14 2 18 2 20 14H39"
FULLWAVE = "M1 14C6 2 10 2 13 8C16 14 20 2 25 2S34 14 39 8"
PULSE = "M1 12H8V4H16V12H39"
NOISE = "M1 10L6 4L11 13L17 6L23 12L29 3L34 11L39 7"

HTML = _head("ESP32 TinyML Signal Recognition") + r"""</head>
<body>
""" + _topbar("/", "TinyML nearest-centroid classifier running on the device") + r"""
<main class="shell">
  <aside class="column" aria-label="Signal recognition controls">
    <section class="panel">
      <div class="spread"><h2>Device</h2><span class="chip" id="deviceState">not checked</span></div>
      <div class="connection">
        <input id="port" value="COM5" autocomplete="off" placeholder="COM5" aria-label="Serial port">
        <input id="baud" type="number" min="1200" value="115200" aria-label="Baud rate">
      </div>
      <div class="row">
        <button id="ping" type="button">Check connection</button>
        <button id="refresh" type="button">Refresh status</button>
      </div>
    </section>

    <section class="panel">
      <div class="spread"><h2>Train</h2><a href="/data/train.csv">Sample training CSV</a></div>
      <p class="hint">Rows: a label, then 128 samples.</p>
      <input id="trainFile" type="file" accept=".csv,text/csv" aria-label="Training CSV">
      <button id="train" class="primary block" type="button">Train model on ESP32</button>
      <div id="trainingSuccess" class="training-success" role="status" aria-live="polite">
        <svg viewBox="0 0 24 24" aria-hidden="true"><path pathLength="1" d="M4 12.5l5 5L20 6.5"/></svg>
        <div><strong>Trained successfully</strong><small id="trainingSuccessText"></small></div>
      </div>
    </section>

    <section class="panel">
      <div class="spread"><h2>Classify</h2><a href="/data/test.csv">Sample test CSV</a></div>
      <p class="hint">Rows: 128 samples, no label.</p>
      <input id="predictFile" type="file" accept=".csv,text/csv" aria-label="Test CSV">
      <button id="predict" class="primary block" type="button">Classify waveform</button>
    </section>

    <section class="panel">
      <div class="spread"><h2>Examples stored on ESP32</h2></div>
      <div class="counts">""" + _count("sine", "countSine", SINE) + _count("square", "countSquare", SQUARE) + _count("triangle", "countTriangle", TRIANGLE) + _count("sawtooth", "countSawtooth", SAWTOOTH) + _count("halfwave", "countHalfwave", HALFWAVE) + _count("fullwave", "countFullwave", FULLWAVE) + _count("pulse", "countPulse", PULSE) + _count("noise", "countNoise", NOISE) + r"""</div>
      <button id="reset" class="danger block" type="button">Reset trained model</button>
    </section>
  </aside>

  <div class="column">
      """ + SCOPE_PANEL + r"""
      <div id="predictionPerformance" class="performance-grid" aria-label="Prediction performance"></div>
      <div class="bottom">
        <section class="panel"><h2>Results</h2><div class="table-wrap"><div id="results" class="empty">No predictions yet. Upload a CSV to classify.</div></div></section>
        <section class="panel"><h2>Activity log</h2><pre id="log" class="log" aria-live="polite">Ready. Connect your ESP32 and choose Check connection.</pre></section>
      </div>
      <div id="trainingPerformance" class="performance-grid" aria-label="Training performance"></div>
  </div>
</main>
<script>
""" + SCOPE_JS + r"""
const $ = id => document.getElementById(id);
const logEl = $("log");
let busy = false;

function log(message, isError = false) {
  const stamp = new Date().toLocaleTimeString();
  logEl.textContent = `${stamp}  ${message}\n${logEl.textContent}`;
  logEl.classList.toggle("error", isError);
}

function queryParams() {
  return new URLSearchParams({
    port: $("port").value.trim() || "COM5",
    baud: $("baud").value || "115200"
  });
}

async function api(route, options = {}) {
  const separator = route.includes("?") ? "&" : "?";
  const response = await fetch(route + separator + queryParams().toString(), options);
  let data;
  try { data = await response.json(); } catch { throw new Error(`Server returned HTTP ${response.status}`); }
  if (!response.ok || !data.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}

function setBusy(value) {
  busy = value;
  document.body.classList.toggle("busy", value);
  for (const id of ["ping", "refresh", "train", "predict", "reset"]) $(id).disabled = value;
}

async function run(action) {
  if (busy) return;
  setBusy(true);
  try { await action(); } catch (error) { log(error.message, true); $("deviceState").textContent = "check serial"; } finally { setBusy(false); }
}

async function postCSV(route, file) {
  const text = await file.text();
  return api(route, { method: "POST", headers: { "Content-Type": "text/csv" }, body: text });
}

const COUNT_IDS = { sine: "countSine", square: "countSquare", triangle: "countTriangle", sawtooth: "countSawtooth", halfwave: "countHalfwave", fullwave: "countFullwave", pulse: "countPulse", noise: "countNoise" };

function renderStatus(data) {
  const counts = data.counts || {};
  for (const [label, id] of Object.entries(COUNT_IDS)) {
    const el = $(id);
    if (el) el.textContent = counts[label] ?? 0;
  }
  $("deviceState").textContent = `${data.port || $("port").value} · connected`;
}

async function refreshStatus() {
  const data = await api("/api/status");
  renderStatus(data);
  const summary = Object.entries(data.counts || {}).map(([label, n]) => `${label} ${n}`).join(", ");
  log(`Model status: ${summary}.`);
}

function formatMs(value) { return `${(Number(value) || 0).toFixed(2)} ms`; }
function formatUs(value) { return `${(Number(value) || 0).toFixed(1)} µs`; }
function formatRate(value) { return `${(Number(value) || 0).toFixed(1)}/s`; }
function formatBytes(value) { return `${Math.round(Number(value) || 0).toLocaleString()} B`; }
function formatNumber(value) { return `${(Number(value) || 0).toFixed(1)}`; }

function renderPerformance(targetId, perf) {
  const target = $(targetId);
  if (!perf) { target.replaceChildren(); return; }
  const device = perf.device || {};
  const model = device.inference_us || device.model_us;
  const details = perf.mode === "train" ? [
    ["ESP32 model", formatUs(model?.avg), `max ${formatUs(model?.max)}`],
    ["NVS save", formatUs(device.save_us?.avg), `max ${formatUs(device.save_us?.max)}`],
    ["Examples", String(perf.count || 0), `min ${formatMs(perf.min_ms)} · max ${formatMs(perf.max_ms)}`]
  ] : [
    ["ESP32 inference", formatUs(device.inference_us?.avg), `max ${formatUs(device.inference_us?.max)}`],
    ["OLED render", formatUs(device.oled_us?.avg), `max ${formatUs(device.oled_us?.max)}`],
    ["Waveforms", String(perf.count || 0), `min ${formatMs(perf.min_ms)} · max ${formatMs(perf.max_ms)}`]
  ];
  const metrics = [
    ["Total time", formatMs(perf.total_ms), `${perf.count || 0} row${(perf.count || 0) === 1 ? "" : "s"}`],
    ["Per row", formatMs(perf.avg_ms), `host + serial`],
    ["Throughput", formatRate(perf.throughput_per_sec), `${formatNumber(perf.throughput_per_sec)} rows/sec`],
    ["ESP32 total", formatUs(device.total_us?.avg), `max ${formatUs(device.total_us?.max)}`],
    ["Feature extraction", formatUs(device.feature_us?.avg), `max ${formatUs(device.feature_us?.max)}`],
    ["Free heap", formatBytes(device.free_heap?.min ?? device.free_heap?.avg), `avg ${formatBytes(device.free_heap?.avg)}`],
    ...details
  ];
  const cards = metrics.map(([label, value, detail]) => {
    const card = document.createElement("div");
    card.className = "metric";
    const valueEl = document.createElement("strong");
    valueEl.textContent = value;
    const labelEl = document.createElement("span");
    labelEl.textContent = label;
    const detailEl = document.createElement("small");
    detailEl.textContent = detail;
    card.append(valueEl, labelEl, detailEl);
    return card;
  });
  target.replaceChildren(...cards);
}

function renderResults(predictions) {
  if (!predictions.length) { $("results").className = "empty"; $("results").textContent = "No predictions returned."; return; }
  $("results").className = "";
  const table = document.createElement("table");
  table.innerHTML = `<thead><tr><th>Row</th><th>Predicted type</th><th class="numeric">Score</th><th class="numeric">Server ms</th><th class="numeric">ESP32 µs</th><th>Preview</th></tr></thead><tbody></tbody>`;
  const body = table.querySelector("tbody");
  predictions.forEach(prediction => {
    const tr = document.createElement("tr");
    const deviceUs = prediction.device?.total_us == null ? "—" : formatUs(prediction.device.total_us);
    tr.innerHTML = `<td>${prediction.row}</td><td>${labelCell(prediction.label)}</td><td class="numeric">${prediction.score.toFixed(1)}</td><td class="numeric">${(Number(prediction.wall_ms) || 0).toFixed(2)}</td><td class="numeric">${deviceUs}</td><td></td>`;
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = "Show";
    button.addEventListener("click", () => showPrediction(prediction).catch(error => log(error.message, true)));
    tr.lastElementChild.appendChild(button);
    tr.dataset.row = prediction.row;
    body.appendChild(tr);
  });
  $("results").replaceChildren(table);
}

function renderPrediction(prediction) {
  renderWaveform(prediction.waveform, prediction.label, prediction.score);
  $("predictedClass").textContent = prediction.label;
  $("score").textContent = `${prediction.score.toFixed(1)} score`;
}

async function showPrediction(prediction, printToOLED = true) {
  renderPrediction(prediction);
  markRow(prediction.row);
  if (!printToOLED) return;
  await api("/api/show", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ label: prediction.label, score: prediction.score, waveform: prediction.waveform })
  });
  log(`Showing ${prediction.label} on website + OLED.`);
}

$("ping").addEventListener("click", () => run(async () => {
  await api("/api/ping", { method: "POST" });
  $("deviceState").textContent = `${$("port").value} · connected`;
  log("ESP32 answered PING with PONG.");
}));

$("refresh").addEventListener("click", () => run(refreshStatus));

$("train").addEventListener("click", () => run(async () => {
  const file = $("trainFile").files[0];
  if (!file) throw new Error("Choose a training CSV file first.");
  log(`Sending ${file.name} to ESP32...`);
  const data = await postCSV("/api/train", file);
  log(`Trained successfully: ${data.trained} examples sent.`);
  const success = $("trainingSuccess");
  success.classList.remove("is-visible");
  void success.offsetWidth;
  success.classList.add("is-visible");
  $("trainingSuccessText").textContent = `${data.trained} examples trained · model saved on ESP32`;
  renderPerformance("trainingPerformance", data.performance);
  await refreshStatus();
}));

$("predict").addEventListener("click", () => run(async () => {
  const file = $("predictFile").files[0];
  if (!file) throw new Error("Choose a prediction CSV file first.");
  log(`Sending ${file.name} for classification...`);
  const data = await postCSV("/api/predict", file);
  renderResults(data.predictions);
  renderPerformance("predictionPerformance", data.performance);
  if (data.predictions.length) {
    await showPrediction(data.predictions[data.predictions.length - 1], false);
    log(`Classified ${data.predictions.length} waveform${data.predictions.length === 1 ? "" : "s"}.`);
  }
}));

$("reset").addEventListener("click", () => run(async () => {
  if (!window.confirm("Clear the trained model stored on the ESP32?")) return;
  await api("/api/reset", { method: "POST" });
  await refreshStatus();
  $("results").className = "empty";
  $("results").textContent = "Model reset. Train again before classifying.";
  $("predictedClass").textContent = "Waiting for a signal";
  $("score").textContent = "score —";
  renderPerformance("predictionPerformance", null);
  renderPerformance("trainingPerformance", null);
  $("trainingSuccess").classList.remove("is-visible");
  renderWaveform([]);
  log("ESP32 model reset.");
}));

renderWaveform([]);
</script>
</body>
</html>
"""

CLASSIFY_HTML = _head("Test a Signal · ESP32 TinyML") + r"""</head>
<body>
""" + _topbar("/predict", "Test a signal against the trained model") + r"""
<main class="shell">
  <aside class="column" aria-label="Signal test">
    <section class="panel">
      <div class="spread"><h2>Device</h2><span class="chip" id="deviceState">not checked</span></div>
      <div class="connection">
        <input id="port" value="COM5" autocomplete="off" placeholder="COM5" aria-label="Serial port">
        <input id="baud" type="number" min="1200" value="115200" aria-label="Baud rate">
      </div>
      <button id="ping" class="block" type="button">Check connection</button>
    </section>

    <section class="panel">
      <div class="spread"><h2>Signal data</h2><a href="/data/test.csv">Sample test CSV</a></div>
      <p class="hint">One waveform per row with 128 numeric samples and no label. A header row is accepted.</p>
      <input id="signalFile" type="file" accept=".csv,text/csv" aria-label="CSV file">
      <p id="fileName" class="hint" hidden>No file chosen</p>
      <button id="classify" class="primary block" type="button">Classify signal</button>
    </section>
  </aside>

  <div class="column">
      """ + SCOPE_PANEL + r"""
      <div id="performance" class="performance-grid" aria-label="Performance"></div>
      <div class="bottom">
        <section class="panel"><div class="spread"><h2>Results</h2><span class="chip plain" id="resultCount">no data</span></div><div class="table-wrap"><div id="results" class="empty">No predictions yet. Upload a CSV to classify.</div></div></section>
        <section class="panel"><h2>Activity log</h2><pre id="log" class="log" aria-live="polite">Choose a signal CSV and classify it.</pre></section>
      </div>
  </div>
</main>
<script>
""" + SCOPE_JS + r"""
const $ = id => document.getElementById(id);
let busy = false;

function log(message, isError = false) {
  const stamp = new Date().toLocaleTimeString();
  $("log").textContent = `${stamp}  ${message}\n${$("log").textContent}`;
  $("log").classList.toggle("error", isError);
}

function queryParams() {
  return new URLSearchParams({ port: $("port").value.trim() || "COM5", baud: $("baud").value || "115200" });
}

async function api(route, options = {}) {
  const response = await fetch(route + (route.includes("?") ? "&" : "?") + queryParams().toString(), options);
  let data;
  try { data = await response.json(); } catch { throw new Error(`Server returned HTTP ${response.status}`); }
  if (!response.ok || !data.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}

async function postCSV(route, file) {
  return api(route, { method: "POST", headers: { "Content-Type": "text/csv" }, body: await file.text() });
}

async function showPrediction(prediction, printToOLED = true) {
  renderWaveform(prediction.waveform, prediction.label, prediction.score);
  $("predictedClass").textContent = prediction.label;
  $("score").textContent = `${prediction.score.toFixed(1)} score`;
  markRow(prediction.row);
  if (!printToOLED) return;
  await api("/api/show", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ label: prediction.label, score: prediction.score, waveform: prediction.waveform }) });
  log(`Showing ${prediction.label} on website + OLED.`);
}

function formatMs(value) { return `${(Number(value) || 0).toFixed(2)} ms`; }
function formatUs(value) { return `${(Number(value) || 0).toFixed(1)} µs`; }
function formatRate(value) { return `${(Number(value) || 0).toFixed(1)}/s`; }
function formatBytes(value) { return `${Math.round(Number(value) || 0).toLocaleString()} B`; }
function formatNumber(value) { return `${(Number(value) || 0).toFixed(1)}`; }

function renderPerformance(perf) {
  const target = $("performance");
  if (!perf) { target.replaceChildren(); return; }
  const device = perf.device || {};
  const metrics = [
    ["Total time", formatMs(perf.total_ms), `${perf.count || 0} waveforms`],
    ["Per waveform", formatMs(perf.avg_ms), `min ${formatMs(perf.min_ms)} · max ${formatMs(perf.max_ms)}`],
    ["Throughput", formatRate(perf.throughput_per_sec), `${formatNumber(perf.throughput_per_sec)} rows/sec`],
    ["ESP32 total", formatUs(device.total_us?.avg), `max ${formatUs(device.total_us?.max)}`],
    ["Feature extraction", formatUs(device.feature_us?.avg), `max ${formatUs(device.feature_us?.max)}`],
    ["ESP32 inference", formatUs(device.inference_us?.avg), `max ${formatUs(device.inference_us?.max)}`],
    ["OLED render", formatUs(device.oled_us?.avg), `max ${formatUs(device.oled_us?.max)}`],
    ["Free heap", formatBytes(device.free_heap?.min ?? device.free_heap?.avg), `avg ${formatBytes(device.free_heap?.avg)}`]
  ];
  target.replaceChildren(...metrics.map(([label, value, detail]) => {
    const card = document.createElement("div"); card.className = "metric";
    const valueEl = document.createElement("strong"); valueEl.textContent = value;
    const labelEl = document.createElement("span"); labelEl.textContent = label;
    const detailEl = document.createElement("small"); detailEl.textContent = detail;
    card.append(valueEl, labelEl, detailEl); return card;
  }));
}

function renderPredictions(predictions) {
  if (!predictions.length) { $("results").className = "empty"; $("results").textContent = "No predictions returned."; return; }
  $("results").className = "";
  const table = document.createElement("table");
  table.innerHTML = `<thead><tr><th>Row</th><th>Predicted type</th><th class="numeric">Score</th><th class="numeric">Server ms</th><th class="numeric">ESP32 µs</th><th>Preview</th></tr></thead><tbody></tbody>`;
  const body = table.querySelector("tbody");
  predictions.forEach(prediction => {
    const tr = document.createElement("tr");
    const deviceUs = prediction.device?.total_us == null ? "—" : formatUs(prediction.device.total_us);
    tr.innerHTML = `<td>${prediction.row}</td><td>${labelCell(prediction.label)}</td><td class="numeric">${prediction.score.toFixed(1)}</td><td class="numeric">${(Number(prediction.wall_ms) || 0).toFixed(2)}</td><td class="numeric">${deviceUs}</td><td></td>`;
    const button = document.createElement("button"); button.type = "button"; button.textContent = "Show";
    button.addEventListener("click", () => showPrediction(prediction).catch(error => log(error.message, true))); tr.lastElementChild.appendChild(button); tr.dataset.row = prediction.row; body.appendChild(tr);
  });
  $("results").replaceChildren(table);
}

async function run(action) {
  if (busy) return;
  busy = true; $("ping").disabled = true;
  try { await action(); } catch (error) { log(error.message, true); $("deviceState").textContent = "check serial"; }
  finally { busy = false; $("ping").disabled = false; }
}

async function classify() {
  if (busy) return;
  const file = $("signalFile").files[0];
  if (!file) throw new Error("Choose a signal CSV file first.");
  busy = true; $("classify").disabled = true; document.body.classList.add("busy");
  log(`Sending ${file.name} for classification...`);
  try {
    const data = await postCSV("/api/predict", file);
    renderPredictions(data.predictions); renderPerformance(data.performance);
    if (data.predictions.length) await showPrediction(data.predictions[data.predictions.length - 1], false);
    $("resultCount").textContent = `${data.predictions.length} result${data.predictions.length === 1 ? "" : "s"}`;
    $("deviceState").textContent = `${$("port").value} · connected`;
    log(`Classified ${data.predictions.length} waveform${data.predictions.length === 1 ? "" : "s"}.`);
  } finally { busy = false; $("classify").disabled = false; document.body.classList.remove("busy"); }
}

$("ping").addEventListener("click", () => run(async () => { await api("/api/ping", { method: "POST" }); $("deviceState").textContent = `${$("port").value} · connected · 5 blinks`; log("ESP32 answered; GPIO2 blinked five times."); }));
$("signalFile").addEventListener("change", () => { $("fileName").textContent = $("signalFile").files[0]?.name || "No file chosen"; });
$("classify").addEventListener("click", () => classify().catch(error => { log(error.message, true); $("deviceState").textContent = "check serial"; }));

if (new URLSearchParams(window.location.search).get("handoff") === "1") {
  try {
    const savedCSV = sessionStorage.getItem("tinyai-test-csv");
    const savedName = sessionStorage.getItem("tinyai-test-name") || "test.csv";
    if (savedCSV) {
      const transfer = new DataTransfer();
      transfer.items.add(new File([savedCSV], savedName, { type: "text/csv" }));
      $("signalFile").files = transfer.files;
      $("fileName").textContent = savedName;
      sessionStorage.removeItem("tinyai-test-csv"); sessionStorage.removeItem("tinyai-test-name");
    }
  } catch { }
}
renderWaveform([]);
</script>
</body>
</html>
"""

UPLOAD_HTML = _head("Data Studio · ESP32 TinyML") + r"""<style>
.studio { max-width: 1040px; grid-template-columns: repeat(2, minmax(0, 1fr)); align-items: stretch; }
.studio .panel { padding: 18px; display: flex; flex-direction: column; animation: rise .45s ease-out both; }
.studio .panel:nth-child(2) { animation-delay: .08s; }
.studio h2 { font-size: 18px; }
.studio input[type="file"] { padding: 22px 12px; margin: 14px 0 6px; }
.facts { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin: 10px 0 14px; }
.facts div { padding: 8px 10px; border-radius: 8px; background: var(--well); color: var(--muted); font-size: 12px; }
.facts strong { display: block; color: var(--ink); font: 700 17px/1.3 var(--display); }
.actions { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; margin-top: auto; }
.result-line { margin-top: 8px; min-height: 20px; color: var(--ok); font-weight: 500; }
.result-line.bad { color: var(--bad); }
.result-line.is-ready { animation: rise .4s ease-out; }
.studio .check { grid-column: 1 / -1; flex-direction: row; flex-wrap: wrap; align-items: center; gap: 12px; }
.check > div:first-child { margin-right: auto; }
.studio .check h2 { margin: 0; }
.check input:not([type="file"]) { width: 130px; }
.check .result-line { flex-basis: 100%; margin: 0; min-height: 0; }
@media (max-width: 820px) { .studio { grid-template-columns: minmax(0, 1fr); } }
</style>
</head>
<body>
""" + _topbar("/upload", "Data studio: training and test files") + r"""
<main class="shell studio">
  <article class="panel">
    <h2>Training data</h2>
    <p class="hint">One waveform per row, starting with a label: <code>sine</code>, <code>square</code>, <code>triangle</code>, <code>sawtooth</code>, <code>halfwave</code>, <code>fullwave</code>, <code>pulse</code> or <code>noise</code> (<code>half-wave</code>/<code>full-wave</code> spellings also accepted). The <code>label,s0,...,s127</code> header is accepted.</p>
    <input id="trainFile" type="file" accept=".csv,text/csv" aria-label="Training CSV">
    <p id="trainMeta" class="hint">No training file chosen</p>
    <div class="facts"><div><strong>128</strong>samples per waveform</div><div><strong>8</strong>supported classes</div><div><strong>0–4095</strong>recommended range</div></div>
    <div class="actions"><button id="sendTraining" class="primary" type="button">Train model on ESP32</button><a href="/data/train.csv" download>Sample training CSV</a></div>
    <div id="trainResult" class="result-line" role="status" aria-live="polite"></div>
  </article>

  <article class="panel">
    <h2>Test data</h2>
    <p class="hint">One unlabelled waveform per row with exactly 128 numeric samples. The <code>s0,s1,...,s127</code> header is accepted.</p>
    <input id="testFile" type="file" accept=".csv,text/csv" aria-label="Test CSV">
    <p id="testMeta" class="hint">No test file chosen</p>
    <div class="facts"><div><strong>No label</strong>column in test rows</div><div><strong>1+</strong>waveforms per file</div><div><strong>CSV</strong>comma-separated</div></div>
    <div class="actions"><button id="sendTest" class="primary" type="button">Open test in prediction</button><a href="/data/test.csv" download>Sample test CSV</a></div>
    <div id="testResult" class="result-line" role="status" aria-live="polite"></div>
  </article>

  <section class="panel check">
    <div><h2>ESP32 connection check</h2><p class="hint">Confirms the serial response. GPIO2 blinks five times.</p></div>
    <input id="port" value="COM5" aria-label="Serial port"><input id="baud" type="hidden" value="115200">
    <button id="ping" type="button">Check connection</button>
    <div id="connectionState" class="result-line" role="status" aria-live="polite"></div>
  </section>
</main>
<script>
const $ = id => document.getElementById(id);
let busy = false;

function queryParams() { return new URLSearchParams({ port: $("port").value.trim() || "COM5", baud: $("baud").value || "115200" }); }

async function api(route, options = {}) {
  const response = await fetch(route + (route.includes("?") ? "&" : "?") + queryParams().toString(), options);
  let data;
  try { data = await response.json(); } catch { throw new Error(`Server returned HTTP ${response.status}`); }
  if (!response.ok || !data.ok) throw new Error(data.error || `Request failed (${response.status})`);
  return data;
}

async function postCSV(route, file) { return api(route, { method: "POST", headers: { "Content-Type": "text/csv" }, body: await file.text() }); }
function formatBytes(value) { return `${Math.round(value).toLocaleString()} B`; }
function setFileMeta(file, outputId, missing) { $(outputId).textContent = file ? `${file.name} · ${formatBytes(file.size)}` : missing; }

function showResult(outputId, message) {
  const output = $(outputId); output.textContent = message; output.classList.toggle("bad", !/^(Trained|Connected)|ready ·/.test(message)); output.classList.remove("is-ready"); void output.offsetWidth; output.classList.add("is-ready");
}

async function sendTraining() {
  if (busy) return;
  const file = $("trainFile").files[0];
  if (!file) throw new Error("Choose a training CSV first.");
  busy = true; $("sendTraining").disabled = true;
  try { const data = await postCSV("/api/train", file); showResult("trainResult", `Trained successfully · ${data.trained} examples saved on ESP32`); }
  finally { busy = false; $("sendTraining").disabled = false; }
}

async function sendTest() {
  const file = $("testFile").files[0];
  if (!file) throw new Error("Choose a test CSV first.");
  if (file.size > 10_000_000) throw new Error("CSV file is too large.");
  sessionStorage.setItem("tinyai-test-csv", await file.text());
  sessionStorage.setItem("tinyai-test-name", file.name);
  showResult("testResult", `${file.name} ready · choose Classify signal in prediction`);
  window.open("/predict?handoff=1", "premium-predict");
}

async function checkConnection() {
  await api("/api/ping", { method: "POST" });
  showResult("connectionState", "Connected · 5 LED blinks on GPIO2");
}

$("trainFile").addEventListener("change", () => setFileMeta($("trainFile").files[0], "trainMeta", "No training file chosen"));
$("testFile").addEventListener("change", () => setFileMeta($("testFile").files[0], "testMeta", "No test file chosen"));
$("sendTraining").addEventListener("click", () => sendTraining().catch(error => { showResult("trainResult", error.message); }));
$("sendTest").addEventListener("click", () => sendTest().catch(error => { showResult("testResult", error.message); }));
$("ping").addEventListener("click", () => checkConnection().catch(error => { showResult("connectionState", error.message); }));
</script>
</body>
</html>
"""


def _numeric(value):
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _numeric_row(values):
    return all(_numeric(value) for value in values)


def read_rows_text(text, training):
    reader = csv.reader(io.StringIO(text.strip()))
    records = [row for row in reader if row and any(cell.strip() for cell in row)]
    if not records:
        raise ValueError("CSV file is empty.")

    first = records[0]
    if training:
        if len(first) != SAMPLE_COUNT + 1:
            raise ValueError(f"Training header or first row: expected {SAMPLE_COUNT + 1} columns, found {len(first)}.")
        if first[0].strip().lower() == "label" or not _numeric_row(first[1:]):
            records = records[1:]
    else:
        if len(first) != SAMPLE_COUNT:
            raise ValueError(f"Prediction header or first row: expected {SAMPLE_COUNT} columns, found {len(first)}.")
        if not _numeric_row(first):
            records = records[1:]

    rows = []
    for line_number, row in enumerate(records, start=2):
        if not row:
            continue
        if training:
            if len(row) != SAMPLE_COUNT + 1:
                raise ValueError(f"Line {line_number}: expected {SAMPLE_COUNT + 1} columns, found {len(row)}.")
            label = normalize_label(row[0])
            values = row[1:]
            if label not in VALID_LABELS:
                raise ValueError(f"Invalid label on line {line_number}: {label}")
        else:
            if len(row) != SAMPLE_COUNT:
                raise ValueError(f"Line {line_number}: expected {SAMPLE_COUNT} samples, found {len(row)}.")
            label = None
            values = row

        if not _numeric_row(values):
            raise ValueError(f"Line {line_number}: every sample must be a finite number.")
        samples = [float(value) for value in values]
        rows.append((label, samples))

    if not rows:
        raise ValueError("No waveform rows found in CSV.")
    return rows


def _wait_for(ser, predicate, timeout=8):
    deadline = time.time() + timeout
    while time.time() < deadline:
        raw = ser.readline()
        if not raw:
            continue
        line = raw.decode(errors="replace").strip()
        if not line:
            continue
        print("ESP32:", line, flush=True)
        if predicate(line):
            return line
    raise TimeoutError("Timed out waiting for ESP32 response.")


def _parse_performance(line):
    fields = line.split(",")
    if len(fields) < 3:
        return None
    metrics = {}
    for field in fields[2:]:
        key, separator, value = field.partition("=")
        if not separator:
            continue
        try:
            metrics[key] = int(value)
        except ValueError:
            try:
                metrics[key] = float(value)
            except ValueError:
                continue
    return metrics


def _read_response(ser):
    deadline = time.time() + 8
    performance = None
    while time.time() < deadline:
        raw = ser.readline()
        if not raw:
            continue
        line = raw.decode(errors="replace").strip()
        if not line:
            continue
        print("ESP32:", line, flush=True)
        if line.startswith("PERF,"):
            performance = _parse_performance(line)
            continue
        if line.startswith(("TRAINED,", "PREDICTION,", "ERR,")):
            return line, performance
    raise TimeoutError("Timed out waiting for ESP32 response.")


def _stats(values):
    numbers = [float(value) for value in values if value is not None]
    if not numbers:
        return None
    return {
        "min": min(numbers),
        "max": max(numbers),
        "avg": sum(numbers) / len(numbers),
        "total": sum(numbers),
    }


def _performance_summary(mode, count, total_ms, row_wall_ms, device_rows):
    device_keys = sorted({key for row in device_rows for key in row})
    return {
        "mode": mode,
        "count": count,
        "total_ms": total_ms,
        "avg_ms": sum(row_wall_ms) / count if count else 0.0,
        "min_ms": min(row_wall_ms) if row_wall_ms else 0.0,
        "max_ms": max(row_wall_ms) if row_wall_ms else 0.0,
        "throughput_per_sec": count / (sum(row_wall_ms) / 1000.0) if row_wall_ms and sum(row_wall_ms) > 0 else 0.0,
        "device": {
            key: _stats([row.get(key) for row in device_rows])
            for key in device_keys
        },
    }


def open_device(port, baud, check_connection=False):
    release_show_serial()
    ser = serial.Serial(port, baud, timeout=5)
    try:
        time.sleep(2)
        ser.reset_input_buffer()
        command = b"CHECK_CONNECTION\n" if check_connection else b"PING\n"
        ser.write(command)
        ser.flush()
        response = _wait_for(ser, lambda line: line == "PONG" or line.startswith("ERR,"), timeout=8)
        if response != "PONG":
            raise RuntimeError(f"ESP32 did not respond to PING. Got: {response!r}")
    except Exception:
        ser.close()
        raise
    return ser


def _check_port(port):
    if not port or not str(port).strip():
        raise ValueError("Serial port is required.")
    return str(port).strip()


def _check_baud(baud):
    try:
        value = int(baud)
    except (TypeError, ValueError) as exc:
        raise ValueError("Baud rate must be an integer.") from exc
    if value <= 0:
        raise ValueError("Baud rate must be positive.")
    return value


def ping(port, baud):
    with SERIAL_LOCK:
        with open_device(port, baud, check_connection=True):
            return {"ok": True, "pong": True, "port": port, "blinks": 5}


def send_training_rows(rows, port, baud):
    trained = []
    row_wall_ms = []
    device_rows = []
    batch_started = time.perf_counter()
    with SERIAL_LOCK:
        with open_device(port, baud) as ser:
            for i, (label, samples) in enumerate(rows, start=1):
                payload = "TRAIN," + label + "," + ",".join(f"{x:.3f}" for x in samples) + "\n"
                row_started = time.perf_counter()
                ser.write(payload.encode())
                ser.flush()
                result, device_performance = _read_response(ser)
                row_ms = (time.perf_counter() - row_started) * 1000.0
                if not result.startswith("TRAINED,"):
                    raise RuntimeError(f"Training failed on row {i}: {result}")
                row_wall_ms.append(row_ms)
                if device_performance:
                    device_rows.append(device_performance)
                trained.append({
                    "row": i,
                    "label": label,
                    "result": result,
                    "wall_ms": row_ms,
                    "device": device_performance or {},
                })
                print(f"Trained example {i}/{len(rows)}", flush=True)
    total_ms = (time.perf_counter() - batch_started) * 1000.0
    performance = _performance_summary("train", len(trained), total_ms, row_wall_ms, device_rows)
    return trained, performance


def send_prediction_rows(rows, port, baud):
    predictions = []
    row_wall_ms = []
    device_rows = []
    batch_started = time.perf_counter()
    with SERIAL_LOCK:
        with open_device(port, baud) as ser:
            for i, (_, samples) in enumerate(rows, start=1):
                payload = "PREDICT," + ",".join(f"{x:.3f}" for x in samples) + "\n"
                row_started = time.perf_counter()
                ser.write(payload.encode())
                ser.flush()
                result, device_performance = _read_response(ser)
                row_ms = (time.perf_counter() - row_started) * 1000.0
                if not result.startswith("PREDICTION,"):
                    raise RuntimeError(f"Prediction failed on row {i}: {result}")
                parts = result.split(",")
                if len(parts) != 3:
                    raise RuntimeError(f"Malformed prediction response on row {i}: {result}")
                try:
                    score = float(parts[2])
                except ValueError as exc:
                    raise RuntimeError(f"Malformed score on row {i}: {result}") from exc
                row_wall_ms.append(row_ms)
                if device_performance:
                    device_rows.append(device_performance)
                predictions.append({
                    "row": i,
                    "label": parts[1],
                    "score": score,
                    "waveform": samples,
                    "wall_ms": row_ms,
                    "device": device_performance or {},
                })
                print(f"Processed waveform {i}/{len(rows)}", flush=True)
    total_ms = (time.perf_counter() - batch_started) * 1000.0
    performance = _performance_summary("test", len(predictions), total_ms, row_wall_ms, device_rows)
    return predictions, performance


def show_on_oled(label, score, samples, port, baud):
    label = normalize_label(label)
    if label not in VALID_LABELS:
        raise ValueError("Invalid predicted label.")
    try:
        score_value = float(score)
    except (TypeError, ValueError) as exc:
        raise ValueError("Score must be a number.") from exc
    if not math.isfinite(score_value):
        raise ValueError("Score must be finite.")
    if len(samples) != SAMPLE_COUNT:
        raise ValueError(f"Expected {SAMPLE_COUNT} samples, found {len(samples)}.")
    if not _numeric_row(samples):
        raise ValueError("Every sample must be a finite number.")

    numeric_samples = [float(value) for value in samples]
    payload = "SHOW," + label + "," + f"{score_value:.3f}" + "," + ",".join(
        f"{x:.3f}" for x in numeric_samples
    ) + "\n"
    global SHOW_SERIAL
    with SERIAL_LOCK:
        port_name = _check_port(port)
        baud_value = _check_baud(baud)
        ser = SHOW_SERIAL
        created = False
        if (
            ser is None
            or not ser.is_open
            or ser.port != port_name
            or ser.baudrate != baud_value
        ):
            release_show_serial()
            ser = serial.Serial()
            ser.port = port_name
            ser.baudrate = baud_value
            ser.timeout = 5
            ser.dtr = False
            ser.rts = False
            ser.rtscts = False
            ser.xonxoff = False
            ser.dsrdtr = False
            ser.open()
            SHOW_SERIAL = ser
            created = True
        try:
            time.sleep(1.5 if created else .05)
            ser.reset_input_buffer()
            ser.write(b"PING\n")
            ser.flush()
            ready = _wait_for(ser, lambda line: line == "PONG" or line.startswith("ERR,"), timeout=8)
            if ready != "PONG":
                raise RuntimeError(f"ESP32 did not respond to PING. Got: {ready!r}")
            ser.write(payload.encode())
            ser.flush()
            response = _wait_for(ser, lambda line: line == "SHOWN" or line.startswith("ERR,"), timeout=8)
            if response != "SHOWN":
                raise RuntimeError(f"OLED display failed: {response}")
        except Exception:
            release_show_serial()
            raise
    return {"ok": True, "shown": True, "label": label, "score": score_value}


def parse_status(line):
    if not line.startswith("STATUS,"):
        raise RuntimeError(f"Malformed status response: {line}")
    counts = {name: 0 for name in VALID_LABELS}
    for part in line.split(",")[1:]:
        name, _, value = part.rpartition(":")
        if not name or not value.isdigit():
            raise RuntimeError(f"Malformed status field: {part}")
        counts[name] = int(value)
    return counts


def get_status(port, baud):
    with SERIAL_LOCK:
        with open_device(port, baud) as ser:
            ser.write(b"STATUS\n")
            ser.flush()
            response = _wait_for(ser, lambda line: line.startswith("STATUS,") or line.startswith("ERR,"), timeout=8)
            if response.startswith("ERR,"):
                raise RuntimeError(response)
            return parse_status(response)


def reset_model(port, baud):
    with SERIAL_LOCK:
        with open_device(port, baud) as ser:
            ser.write(b"RESET\n")
            ser.flush()
            response = _wait_for(ser, lambda line: line == "RESET_OK" or line.startswith("ERR,"), timeout=8)
            if response != "RESET_OK":
                raise RuntimeError(response)
    return {"ok": True, "reset": True}


def _json_response(handler, payload, status=200):
    body = json.dumps(payload).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(body)


def _html_response(handler, body):
    payload = body.encode("utf-8")
    handler.send_response(200)
    handler.send_header("Content-Type", "text/html; charset=utf-8")
    handler.send_header("Content-Length", str(len(payload)))
    handler.end_headers()
    handler.wfile.write(payload)


def _csv_response(handler, path):
    if not path.exists():
        _json_response(handler, {"ok": False, "error": f"Missing file: {path.name}. Run create_demo_data.py."}, status=404)
        return
    payload = path.read_bytes()
    handler.send_response(200)
    handler.send_header("Content-Type", "text/csv; charset=utf-8")
    handler.send_header("Content-Disposition", f'attachment; filename="{path.name}"')
    handler.send_header("Content-Length", str(len(payload)))
    handler.end_headers()
    handler.wfile.write(payload)


def _request_options(handler):
    parsed = urlparse(handler.path)
    params = parse_qs(parsed.query)
    port = _check_port(params.get("port", [PORT])[0])
    baud = _check_baud(params.get("baud", [BAUD])[0])
    return parsed, port, baud


def _read_body(handler):
    try:
        length = int(handler.headers.get("Content-Length", "0"))
    except ValueError as exc:
        raise ValueError("Invalid Content-Length.") from exc
    if length <= 0:
        raise ValueError("CSV request body is empty.")
    if length > 10_000_000:
        raise ValueError("CSV file is too large.")
    raw = handler.rfile.read(length)
    return raw.decode("utf-8-sig")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            parsed, port, baud = _request_options(self)
            if parsed.path == "/":
                _html_response(self, HTML)
            elif parsed.path in {"/classify", "/test", "/predict"}:
                _html_response(self, CLASSIFY_HTML)
            elif parsed.path in {"/upload", "/uploads", "/train"}:
                _html_response(self, UPLOAD_HTML)
            elif parsed.path == "/api/ping":
                _json_response(self, ping(port, baud))
            elif parsed.path == "/api/status":
                counts = get_status(port, baud)
                _json_response(self, {"ok": True, "port": port, "counts": counts})
            elif parsed.path == "/api/reset":
                _json_response(self, reset_model(port, baud))
            elif parsed.path == "/api/health":
                _json_response(self, {"ok": True})
            elif parsed.path == "/data/train.csv":
                _csv_response(self, DATA_DIR / "train.csv")
            elif parsed.path == "/data/test.csv":
                _csv_response(self, DATA_DIR / "test.csv")
            else:
                _json_response(self, {"ok": False, "error": "Not found."}, status=404)
        except Exception as exc:
            _json_response(self, {"ok": False, "error": str(exc)}, status=400)

    def do_POST(self):
        try:
            parsed, port, baud = _request_options(self)
            if parsed.path == "/api/ping":
                _json_response(self, ping(port, baud))
            elif parsed.path == "/api/status":
                counts = get_status(port, baud)
                _json_response(self, {"ok": True, "port": port, "counts": counts})
            elif parsed.path == "/api/reset":
                _json_response(self, reset_model(port, baud))
            elif parsed.path == "/api/train":
                text = _read_body(self)
                rows = read_rows_text(text, training=True)
                trained, performance = send_training_rows(rows, port, baud)
                _json_response(self, {"ok": True, "trained": len(trained), "results": trained, "performance": performance})
            elif parsed.path == "/api/predict":
                text = _read_body(self)
                rows = read_rows_text(text, training=False)
                predictions, performance = send_prediction_rows(rows, port, baud)
                _json_response(self, {"ok": True, "predictions": predictions, "performance": performance})
            elif parsed.path == "/api/show":
                payload = json.loads(_read_body(self))
                result = show_on_oled(
                    payload.get("label"),
                    payload.get("score", 0),
                    payload.get("waveform", []),
                    port,
                    baud,
                )
                _json_response(self, result)
            else:
                _json_response(self, {"ok": False, "error": "Not found."}, status=404)
        except Exception as exc:
            _json_response(self, {"ok": False, "error": str(exc)}, status=400)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", HTTP_PORT), Handler)
    print(f"Dashboard: http://127.0.0.1:{HTTP_PORT}", flush=True)
    print(f"ESP32 port: {PORT} at {BAUD} baud", flush=True)
    server.serve_forever()