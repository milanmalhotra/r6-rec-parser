"""Scratch: before/after viz for the session-10 b803 sprint-yaw fix.

Renders TWO gaze cones on the same trace using the PRODUCTION decoder
(recparser.positions): a red cone using ONLY b802 (the old behavior - should
visibly freeze during sprint) and a green cone using the merged b802+b803
yaw (the fix - should keep tracking smoothly through sprint). Same Border 2F
blueprint transform validated in session 1 (scratch_viz_border.py).

Usage: scratch_viz_sprint_yaw_fix.py <rec-path> [--out name.html]
"""
import base64
import json
import math
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import argparse

from recparser.container import decompress_stream, read_header_magic  # noqa: E402
from recparser.header import read_header  # noqa: E402
from recparser.movement import FC_UPDATE, classify_handles, walk_movement  # noqa: E402
from recparser.positions import (  # noqa: E402
    YAW_TAG, build_bridge, extract_traces,
)
from recparser.proplog import ClockTable  # noqa: E402
from recparser.stream import ByteReader  # noqa: E402

BLUEPRINT = (Path(__file__).resolve().parent
             / "ground_truth" / "border" / "r6-maps-border-blueprint-2.jpg")
SCRATCHPAD = Path(
    r"C:\Users\mnm04\AppData\Local\Temp\claude"
    r"\C--Users-mnm04-Desktop-r6-rec-parser\f99be553-844d-4ac1-89dc-9df7cfc7f0be"
    r"\scratchpad"
)


def old_yaw_only(stream: bytes, groups, pawn: bytes, bridge) -> list:
    """Reproduces PRE-fix extract_traces yaw behavior (b802 only) for the
    before/after comparison - not a real code path, just the historical one."""
    out = []
    for g in groups:
        ms = bridge.ms_at_frame(g.frame)
        for rec in g.records:
            if rec.handle != pawn or rec.length < 22:
                continue
            p = rec.payload_start
            if stream[p:p + 4] != FC_UPDATE or stream[p + 4:p + 6] != YAW_TAG:
                continue
            qx, qy, qz, qw = struct.unpack("<ffff", stream[p + 6:p + 22])
            if math.isfinite(qz) and math.isfinite(qw) and (qz, qw) != (0.0, 0.0):
                deg = math.degrees(2.0 * math.atan2(qz, qw))
                out.append((ms, (deg + 180.0) % 360.0 - 180.0))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("rec")
    ap.add_argument("--out", default="sprint_yaw_fix.html")
    ap.add_argument("--pawn", default=None, help="hex pawn handle (default: pawns[0])")
    args = ap.parse_args()

    rec = Path(args.rec)
    data = rec.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    clock = ClockTable(stream)
    bridge = build_bridge(stream, clock)
    groups = walk_movement(stream, 0, clock.region_start, strict=False, errors=[])
    census = classify_handles(stream, groups)
    pawn = bytes.fromhex(args.pawn) if args.pawn else census.pawns[0]
    print(f"pawn: {pawn.hex()} (of {len(census.pawns)} pawns found)")

    pos, yaw_fixed = extract_traces(stream, groups, [pawn], bridge)
    yaw_old = old_yaw_only(stream, groups, pawn, bridge)

    positions = [[round(ms), round(x, 3), round(y, 3)] for ms, x, y, z in pos[pawn]]
    yaws_new = [[round(ms), round(math.radians(deg), 4)] for ms, deg in yaw_fixed[pawn]]
    yaws_old = [[round(ms), round(math.radians(deg), 4)] for ms, deg in yaw_old]
    positions.sort(key=lambda e: -e[0])
    yaws_new.sort(key=lambda e: -e[0])
    yaws_old.sort(key=lambda e: -e[0])
    print(f"{len(positions)} position keyframes")
    print(f"OLD (b802 only): {len(yaws_old)} yaw samples")
    print(f"NEW (b802+b803): {len(yaws_new)} yaw samples "
          f"(+{len(yaws_new) - len(yaws_old)})")

    img_b64 = base64.b64encode(BLUEPRINT.read_bytes()).decode()
    html = (HTML_TEMPLATE
            .replace("__POSITIONS__", json.dumps(positions))
            .replace("__YAWS_OLD__", json.dumps(yaws_old))
            .replace("__YAWS_NEW__", json.dumps(yaws_new))
            .replace("__IMG_B64__", img_b64))
    out = SCRATCHPAD / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(f"wrote {out}")
    return 0


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>Sprint yaw fix: before/after</title>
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
  #legend { display:flex; gap:14px; font-size:13px; }
  #legend span { display:flex; align-items:center; gap:5px; }
  .sw { width:14px; height:14px; border-radius:3px; display:inline-block; }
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
  <div id="legend">
    <span><i class="sw" style="background:#ff5c5c"></i>OLD (b802 only)</span>
    <span><i class="sw" style="background:#5cff8a"></i>NEW (b802+b803)</span>
  </div>
</div>
<div id="timerow">
  <button id="play">Play</button>
  <label>speed <select id="speed">
    <option value="0.25">0.25x</option><option value="0.5" selected>0.5x</option>
    <option value="1">1x</option><option value="2">2x</option>
  </select></label>
  <input type="range" id="time" min="0" max="1000" value="0">
  <span id="clock">30:00</span>
</div>
<div id="wrap"><canvas id="cv"></canvas></div>
<script>
const POSITIONS = __POSITIONS__;
const YAWS_OLD = __YAWS_OLD__;
const YAWS_NEW = __YAWS_NEW__;
const img = new Image();
img.src = "data:image/jpeg;base64,__IMG_B64__";

const cv = document.getElementById("cv"), ctx = cv.getContext("2d");
const tStart = POSITIONS[0][0], tEnd = POSITIONS[POSITIONS.length-1][0];
let playing = false, lastFrame = null;

function $(id){ return document.getElementById(id); }
function pair(a, b){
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

function curMs(){ return tStart - ($("time").value / 1000) * (tStart - tEnd); }

function sampleSeries(series, ms){
  if (!series.length) return null;
  let lo = 0, hi = series.length - 1;
  if (ms >= series[0][0]) return series[0][1];
  if (ms <= series[hi][0]) return series[hi][1];
  while (lo + 1 < hi) {
    const mid = (lo + hi) >> 1;
    if (series[mid][0] >= ms) lo = mid; else hi = mid;
  }
  const a = series[lo], b = series[hi];
  const gap = a[0] - b[0];
  if (gap > 300) return a[1];
  const f = (a[0] - ms) / gap;
  let d = b[1] - a[1];
  while (d >  Math.PI) d -= 2*Math.PI;
  while (d < -Math.PI) d += 2*Math.PI;
  return a[1] + d * f;
}

function worldToPx(x, y){
  const s = parseFloat($("scale").value), th = parseFloat($("rot").value) * Math.PI/180;
  if ($("mirror").checked) x = -x;
  const qx = x*Math.cos(th) - y*Math.sin(th), qy = x*Math.sin(th) + y*Math.cos(th);
  return [qx*s + parseFloat($("offx").value), qy*s + parseFloat($("offy").value)];
}

function fmtClock(ms){
  const s = Math.floor(ms/1000);
  return Math.floor(s/60) + ":" + String(s%60).padStart(2,"0") + "." + String(Math.floor(ms%1000/100));
}

function drawCone(px, py, yaw, color){
  if (yaw === null) return;
  if ($("yawflip").checked) yaw = -yaw;
  const th = parseFloat($("rot").value) * Math.PI/180;
  const screenYaw = yaw + th + parseFloat($("yawoff").value) * Math.PI/180;
  const L = 50, half = 0.36;
  ctx.beginPath();
  ctx.moveTo(px, py);
  ctx.lineTo(px + L*Math.cos(screenYaw - half), py + L*Math.sin(screenYaw - half));
  ctx.arc(px, py, L, screenYaw - half, screenYaw + half);
  ctx.closePath();
  ctx.fillStyle = color; ctx.fill();
}

function draw(){
  if (!img.complete) return;
  if (cv.width !== img.naturalWidth) { cv.width = img.naturalWidth; cv.height = img.naturalHeight; }
  ctx.drawImage(img, 0, 0);
  const ms = curMs();
  $("clock").textContent = fmtClock(ms);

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

  // nearest position keyframe (hold across gaps, same as production)
  let posv = null;
  for (let i = 0; i + 1 < POSITIONS.length; i++) {
    if (POSITIONS[i][0] >= ms && ms >= POSITIONS[i+1][0]) {
      const a = POSITIONS[i], b = POSITIONS[i+1];
      const gap = a[0] - b[0];
      if (gap > 300) { posv = [a[1], a[2]]; break; }
      const f = (a[0] - ms) / gap;
      posv = [a[1] + (b[1]-a[1])*f, a[2] + (b[2]-a[2])*f];
      break;
    }
  }
  if (!posv) posv = ms >= POSITIONS[0][0] ? [POSITIONS[0][1], POSITIONS[0][2]]
                                          : [POSITIONS[POSITIONS.length-1][1], POSITIONS[POSITIONS.length-1][2]];
  const [px, py] = worldToPx(posv[0], posv[1]);

  const yOld = sampleSeries(YAWS_OLD, ms);
  const yNew = sampleSeries(YAWS_NEW, ms);
  drawCone(px, py, yOld, "rgba(255,92,92,0.5)");
  drawCone(px, py, yNew, "rgba(92,255,138,0.5)");

  ctx.beginPath(); ctx.arc(px, py, 9, 0, 2*Math.PI);
  ctx.fillStyle = "#ffffff"; ctx.fill();
  ctx.lineWidth = 2.5; ctx.strokeStyle = "#111"; ctx.stroke();
}

img.onload = draw;
</script>
</body>
</html>
"""


if __name__ == "__main__":
    sys.exit(main())
