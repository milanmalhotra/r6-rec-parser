"""Scratch: generate a self-contained HTML visualization of the decoded
position/orientation trace from the controlled Border 2F recording, overlaid
on the committed Border blueprint image (embedded as a data URI).

The world->pixel transform is user-adjustable in the page (scale/offset/
rotation/mirror sliders) because the committed calibration is 1F-only and
low-confidence - the point of the viz is for the user to align it by eye and
confirm the decoded movements match what they actually did.

Output: scratchpad scratch_viz_border.html (generated file, not committed).
Not committed as product code - throwaway research instrument.
"""
import base64
import json
import math
import struct
import sys
from bisect import bisect_right
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import argparse

from tools.research.scratch_position_hunt import load_stream, REC as REC1  # noqa: E402
from recparser.proplog import ClockTable, find_all  # noqa: E402

# Blueprint-2 = 2F floorplan - both controlled recordings' floor (2F Archives).
BLUEPRINT = Path(__file__).resolve().parent / "ground_truth" / "border" / "r6-maps-border-blueprint-2.jpg"
SCRATCHPAD = Path(
    r"C:\Users\mnm04\AppData\Local\Temp\claude"
    r"\C--Users-mnm04-Desktop-r6-rec-parser\f36640f8-23f9-453e-a1ff-20376cf1fab1"
    r"\scratchpad"
)

POS_TAGS = {"b001", "b801", "b803", "bc01", "b003"}
QUAT_TAG = "b802"
SIG = bytes.fromhex("607385fe")
BMA_MAGIC = bytes.fromhex("020070889858")


def merge_intervals(times, gap_ms=400):
    """times: ms tick timestamps where a state was active ->
    [[hi_ms, lo_ms], ...] merged intervals (clock counts down)."""
    out = []
    for t in sorted(times, reverse=True):
        if out and out[-1][1] - t <= gap_ms:
            out[-1][1] = t
        else:
            out.append([t, t])
    return [iv for iv in out if iv[0] - iv[1] > 200]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("rec", nargs="?", default=str(REC1), help=".rec path")
    ap.add_argument("--out", default="border_trace_viz.html")
    args = ap.parse_args()

    stream = load_stream(Path(args.rec))
    clock = ClockTable(stream)
    max_ms = max(m for _, m in clock._table)
    span = max_ms - min(m for _, m in clock._table)
    # BMA bone heartbeat = per-tick clock of the movement section (session 2
    # falsified the "one 3001 per tick" bridge; see phase-3-findings.md).
    raw = [o for o in find_all(stream, BMA_MAGIC) if o < clock.region_start]
    ticks = [o for i, o in enumerate(raw) if i == 0 or o - raw[i - 1] > 64]
    tick_ms = span / max(len(ticks) - 1, 1)
    MAX_MS = max_ms

    def ms_at(off: int) -> float:
        idx = bisect_right(ticks, off) - 1
        return MAX_MS - idx * tick_ms

    positions = []  # [ms, x, y]
    yaws = []       # [ms, yaw_radians]
    for o in find_all(stream, SIG):
        tag = stream[o + 4:o + 6].hex()
        if tag in POS_TAGS:
            x, y, z = struct.unpack("<fff", stream[o + 6:o + 18])
            if 50 < x < 150 and -150 < y < 0 and -10 < z < 20:
                positions.append([round(ms_at(o)), round(x, 3), round(y, 3)])
        elif tag == QUAT_TAG:
            qx, qy, qz, qw = struct.unpack("<ffff", stream[o + 6:o + 22])
            if abs(qx) < 0.05 and abs(qy) < 0.05 and abs(qz * qz + qw * qw - 1.0) < 0.05:
                yaws.append([round(ms_at(o)), round(2.0 * math.atan2(qz, qw), 4)])

    positions.sort(key=lambda r: -r[0])  # clock counts down; sort by time played
    yaws.sort(key=lambda r: -r[0])

    # Decoded state channels (session 2, phase-3-findings.md):
    ads_t, prone_t, sprint_t, leanl_t = [], [], [], []
    for o in find_all(stream, SIG):
        if o >= clock.region_start:
            continue
        tag = stream[o + 4:o + 6].hex()
        if tag == "3801":
            ads_t.append(ms_at(o))
        elif tag in ("3005", "3805"):
            prone_t.append(ms_at(o))
        elif tag == "b001":
            # composite: [xyz:12][pad:4][sub-record count:u32]; 7 = sprinting
            if int.from_bytes(stream[o + 22:o + 26], "little") == 7:
                sprint_t.append(ms_at(o))
    # lean LEFT: BMA head-bone local y-offset square wave (-0.34 vs +0.14)
    for o in ticks:
        y = struct.unpack("<f", stream[o + 10:o + 14])[0]
        if -1.0 < y < -0.25:
            leanl_t.append(ms_at(o))
    states = {
        "ADS": merge_intervals(ads_t),
        "SPRINT": merge_intervals(sprint_t, gap_ms=800),
        "PRONE": merge_intervals(prone_t, gap_ms=800),
        # gait sway and crouch/prone poses also tilt the head bone; a lean is
        # a SUSTAINED tilt while STATIONARY (no position keyframes inside)
        "LEAN L": [
            iv for iv in merge_intervals(leanl_t)
            if iv[0] - iv[1] > 1200
            and sum(1 for pm, _, _ in positions if iv[1] <= pm <= iv[0])
                < 0.2 * (iv[0] - iv[1]) / tick_ms
        ],
    }
    print(f"{len(positions)} position keyframes, {len(yaws)} yaw keyframes")
    for k, v in states.items():
        print(f"  {k}: {len(v)} intervals")

    img_b64 = base64.b64encode(BLUEPRINT.read_bytes()).decode()

    html = HTML_TEMPLATE
    html = html.replace("__POSITIONS__", json.dumps(positions))
    html = html.replace("__YAWS__", json.dumps(yaws))
    html = html.replace("__STATES__", json.dumps(states))
    html = html.replace("__IMG_B64__", img_b64)
    out = SCRATCHPAD / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(f"wrote {out}")
    return 0


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>Border 2F decoded trace</title>
<style>
  body { margin: 0; font-family: system-ui, sans-serif; background: #1a1a1a; color: #ddd; }
  #controls { padding: 8px 12px; display: flex; flex-wrap: wrap; gap: 10px 18px; align-items: center;
              background: #242424; border-bottom: 1px solid #333; font-size: 13px; }
  #controls label { display: flex; align-items: center; gap: 5px; white-space: nowrap; }
  #controls input[type=range] { width: 110px; }
  #controls input[type=number] { width: 64px; background:#333; color:#ddd; border:1px solid #555; }
  #clock { font-size: 18px; font-weight: bold; font-variant-numeric: tabular-nums; color: #ffd75e; }
  #timerow { padding: 6px 12px; display:flex; gap:12px; align-items:center; background:#242424; }
  #time { flex: 1; }
  #wrap { position: relative; width: 100%; }
  canvas { display: block; width: 100%; height: auto; }
  button { background:#3a6ea5; color:white; border:none; padding:4px 14px; border-radius:4px; cursor:pointer; }
</style>
</head>
<body>
<div id="controls">
  <label>scale <input type="range" id="scale" min="4" max="50" step="0.05" value="15.8">
    <input type="number" id="scaleN" step="0.05" value="15.8"></label>
  <label>offset X <input type="range" id="offx" min="-4000" max="4000" step="1" value="-684">
    <input type="number" id="offxN" step="1" value="-684"></label>
  <label>offset Y <input type="range" id="offy" min="-4000" max="4000" step="1" value="-776">
    <input type="number" id="offyN" step="1" value="-776"></label>
  <label>rotation <input type="range" id="rot" min="0" max="360" step="0.5" value="178">
    <input type="number" id="rotN" step="0.5" value="178"></label>
  <label><input type="checkbox" id="mirror" checked> mirror</label>
  <label>cone offset <input type="range" id="yawoff" min="0" max="360" step="1" value="92">
    <input type="number" id="yawoffN" step="1" value="92"></label>
  <label><input type="checkbox" id="yawflip" checked> flip cone</label>
  <label><input type="checkbox" id="trail" checked> trail</label>
</div>
<div id="timerow">
  <button id="play">Play</button>
  <label>speed <select id="speed">
    <option value="0.5">0.5x</option><option value="1" selected>1x</option>
    <option value="2">2x</option><option value="4">4x</option>
  </select></label>
  <input type="range" id="time" min="0" max="1000" value="0">
  <span id="clock">30:00</span>
  <span id="badges"></span>
  <span id="speed_ro" style="color:#8fd48f;font-variant-numeric:tabular-nums"></span>
</div>
<div id="wrap"><canvas id="cv"></canvas></div>
<script>
const POSITIONS = __POSITIONS__;  // [ms, x, y] sorted by time played (ms descending)
const YAWS = __YAWS__;            // [ms, yaw] same order
const STATES = __STATES__;        // {name: [[hi_ms, lo_ms], ...]} decoded state intervals
const img = new Image();
img.src = "data:image/jpeg;base64,__IMG_B64__";

const cv = document.getElementById("cv"), ctx = cv.getContext("2d");
const tStart = POSITIONS[0][0], tEnd = POSITIONS[POSITIONS.length-1][0]; // ms counts DOWN
let playing = false, lastFrame = null;

function $(id){ return document.getElementById(id); }
function pair(a, b){ // link slider+number
  $(a).addEventListener("input", () => { $(b).value = $(a).value; draw(); });
  $(b).addEventListener("input", () => { $(a).value = $(b).value; draw(); });
}
pair("scale","scaleN"); pair("offx","offxN"); pair("offy","offyN");
pair("rot","rotN"); pair("yawoff","yawoffN");
["mirror","yawflip","trail"].forEach(id => $(id).addEventListener("input", draw));
$("time").addEventListener("input", draw);

$("play").addEventListener("click", () => {
  playing = !playing;
  $("play").textContent = playing ? "Pause" : "Play";
  if (playing) { lastFrame = null; requestAnimationFrame(tick); }
});

function tick(t){
  if (!playing) return;
  if (lastFrame !== null) {
    const dt = (t - lastFrame) * parseFloat($("speed").value);
    const total = tStart - tEnd;
    let v = parseFloat($("time").value) + dt / total * 1000;
    if (v >= 1000) { v = 1000; playing = false; $("play").textContent = "Play"; }
    $("time").value = v;
  }
  lastFrame = t;
  draw();
  if (playing) requestAnimationFrame(tick);
}

function curMs(){
  return tStart - ($("time").value / 1000) * (tStart - tEnd);
}

function sampleSeries(series, ms, angular){
  // series sorted by ms DESCENDING (time played forward). Find bracketing pair.
  let lo = 0, hi = series.length - 1;
  if (ms >= series[0][0]) return series[0][1 in series[0] ? 1 : 1] !== undefined ? series[0].slice(1) : null;
  if (ms <= series[hi][0]) return series[hi].slice(1);
  while (lo + 1 < hi) {
    const mid = (lo + hi) >> 1;
    if (series[mid][0] >= ms) lo = mid; else hi = mid;
  }
  const a = series[lo], b = series[hi];
  const gap = a[0] - b[0];
  if (gap > 300) return a.slice(1);           // hold during silent gaps (stationary)
  const f = (a[0] - ms) / gap;
  const out = [];
  for (let k = 1; k < a.length; k++) {
    let va = a[k], vb = b[k];
    if (angular) { // shortest-arc
      let d = vb - va;
      while (d >  Math.PI) d -= 2*Math.PI;
      while (d < -Math.PI) d += 2*Math.PI;
      out.push(va + d * f);
    } else out.push(va + (vb - va) * f);
  }
  return out;
}

function worldToPx(x, y){
  const s = parseFloat($("scale").value), th = parseFloat($("rot").value) * Math.PI/180;
  if ($("mirror").checked) x = -x;
  const qx = x*Math.cos(th) - y*Math.sin(th), qy = x*Math.sin(th) + y*Math.cos(th);
  return [qx*s + parseFloat($("offx").value), qy*s + parseFloat($("offy").value)];
}

function fmtClock(ms){
  const s = Math.floor(ms/1000);
  return Math.floor(s/60) + ":" + String(s%60).padStart(2,"0");
}

const BADGE_COLORS = {"ADS": "#ffd75e", "SPRINT": "#ff6b6b", "PRONE": "#7ec97e", "LEAN L": "#6bb7ff"};

function activeStates(ms){
  const on = [];
  for (const [name, ivs] of Object.entries(STATES))
    for (const [hi, lo] of ivs)
      if (lo <= ms && ms <= hi) { on.push(name); break; }
  return on;
}

function speedAt(ms){
  // derived readout: distance/time over the nearest keyframe pair
  for (let i = 0; i + 1 < POSITIONS.length; i++) {
    const a = POSITIONS[i], b = POSITIONS[i+1];
    if (a[0] >= ms && ms >= b[0]) {
      const dt = (a[0] - b[0]) / 1000;
      if (dt <= 0 || dt > 0.3) return 0;  // gap = stationary
      return Math.hypot(b[1]-a[1], b[2]-a[2]) / dt;
    }
  }
  return 0;
}

function draw(){
  if (!img.complete) return;
  if (cv.width !== img.naturalWidth) { cv.width = img.naturalWidth; cv.height = img.naturalHeight; }
  ctx.drawImage(img, 0, 0);
  const ms = curMs();
  $("clock").textContent = fmtClock(ms);
  const on = activeStates(ms);
  $("badges").innerHTML = on.map(n =>
    `<span style="background:${BADGE_COLORS[n]};color:#111;padding:2px 8px;border-radius:3px;font-weight:bold;font-size:12px;margin-left:6px">${n}</span>`).join("");
  const v = speedAt(ms);
  $("speed_ro").textContent = v > 0.05 ? v.toFixed(2) + " m/s" : "";

  if ($("trail").checked) {
    ctx.beginPath();
    let started = false;
    for (const [pms, x, y] of POSITIONS) {
      if (pms < ms) break;
      const [px, py] = worldToPx(x, y);
      if (!started) { ctx.moveTo(px, py); started = true; } else ctx.lineTo(px, py);
    }
    ctx.strokeStyle = "rgba(96,200,255,0.85)"; ctx.lineWidth = 2.5; ctx.stroke();
  }

  const pos = sampleSeries(POSITIONS, ms, false);
  if (!pos) return;
  const [px, py] = worldToPx(pos[0], pos[1]);

  const yawArr = sampleSeries(YAWS, ms, true);
  if (yawArr) {
    let yaw = yawArr[0];
    if ($("yawflip").checked) yaw = -yaw;
    const th = parseFloat($("rot").value) * Math.PI/180;
    const screenYaw = yaw + th + parseFloat($("yawoff").value) * Math.PI/180;
    const L = 46, half = 0.42;
    ctx.beginPath();
    ctx.moveTo(px, py);
    ctx.lineTo(px + L*Math.cos(screenYaw - half), py + L*Math.sin(screenYaw - half));
    ctx.arc(px, py, L, screenYaw - half, screenYaw + half);
    ctx.closePath();
    ctx.fillStyle = "rgba(255,215,94,0.45)"; ctx.fill();
  }

  ctx.beginPath(); ctx.arc(px, py, 9, 0, 2*Math.PI);
  ctx.fillStyle = "#ff4d4d"; ctx.fill();
  ctx.lineWidth = 2.5; ctx.strokeStyle = "white"; ctx.stroke();
  // state rings around the player marker
  on.forEach((n, i) => {
    ctx.beginPath(); ctx.arc(px, py, 13 + i * 5, 0, 2*Math.PI);
    ctx.lineWidth = 3; ctx.strokeStyle = BADGE_COLORS[n]; ctx.stroke();
  });
}

img.onload = draw;
</script>
</body>
</html>
"""


if __name__ == "__main__":
    sys.exit(main())
