"""Scratch: 2-player Border trace visualization (session 4 recording).

Renders both pawns' decoded positions + facing on the Border blueprint as a
self-contained HTML page (same slider-tunable world->pixel transform as the
solo viz, defaults = the user-validated 2F alignment). Deliberately simple:
position dot + view cone + trail per player, no state badges.

Facing: b802 yaw quats live inside each pawn's records (per-player
attribution for free) but only fire while turning stationary; when the
latest yaw is stale the cone falls back to movement heading, converted into
yaw convention via a data-driven offset (median of heading-vs-yaw at
moments where both are fresh).

Time bridge: session-4 pipeline - tick-group frame counters + property
frame-seq regression (ms>1s pairs only; the round-ending kill resets the
clock property to 0).

Usage: scratch_viz_2p.py [R01|R02] [--out name.html]
Output goes to the session scratchpad. Not committed as product code.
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

from recparser.container import decompress_stream, read_header_magic  # noqa: E402
from recparser.header import read_header  # noqa: E402
from recparser.round import parse_round  # noqa: E402
from recparser.stream import ByteReader  # noqa: E402
from recparser.proplog import ClockTable  # noqa: E402
from tools.research.scratch_rec3_walker2 import walk  # noqa: E402
from tools.research.scratch_packet_frames import find_packets  # noqa: E402

BASE = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege"
    r"\MatchReplay\Match-2026-07-19_17-09-26-5760"
)
BLUEPRINT = Path(__file__).resolve().parent / "ground_truth" / "border" / "r6-maps-border-blueprint-2.jpg"
SCRATCHPAD = Path(
    r"C:\Users\mnm04\AppData\Local\Temp\claude"
    r"\C--Users-mnm04-Desktop-r6-rec-parser\e8a526e6-2ab8-4865-aa7f-64373830653c"
    r"\scratchpad"
)

# pawn handle -> operator, established in session 4 (asymmetric-movement
# windows + pid->pawn binding records; see phase-3-findings.md). Labels are
# resolved to usernames via the roster's operator field because the roster's
# player-id column rotates between a player's multiple ids across rounds.
PAWNS = {
    "R01": {"bc4a06f0": "Lesion", "824406f0": "Thermite"},
    "R02": {"a3d206f0": "Osa", "e8d806f0": "Mira"},
}
POS_TAGS = {"b001", "b801", "b803", "bc01", "b003"}
SIG = bytes.fromhex("607385fe")
YSIG = bytes.fromhex("607385feb802")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("rnd", nargs="?", default="R01", choices=["R01", "R02"])
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    rec = BASE / f"{BASE.name}-{args.rnd}.rec"
    data = rec.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    clock = ClockTable(stream)

    # player labels from the phase-1 parse, keyed by operator
    rd = parse_round(rec, strict=False)
    labels = {}
    for p in rd["players"]:
        op = p["operator"]["name"]
        labels[op] = f'{p["username"]} ({op})'

    # counter -> ms regression (exclude post-kill clock-reset pairs)
    pairs = []
    for off, seq, length, payload in find_packets(
            stream, clock.region_start - 17, len(stream)):
        ms = clock.ms_at(off + 17)
        if ms is not None and ms > 1000:
            pairs.append((seq, ms))
    n = len(pairs)
    sx = sum(s for s, _ in pairs); sy = sum(m for _, m in pairs)
    sxx = sum(s * s for s, _ in pairs); sxy = sum(s * m for s, m in pairs)
    slope = (n * sxy - sx * sy) / (n * sxx - sx * sx)
    b = (sy - slope * sx) / n

    items = list(walk(stream, 0, clock.region_start))
    tick_offs, tick_ctrs = [], []
    group_start = 0
    for it in items:
        if it[0] == "slack" and 12 <= it[2] <= 50:
            c = int.from_bytes(stream[it[1]:it[1] + 4], "little")
            if c < 100_000 and (not tick_ctrs or 0 <= c - tick_ctrs[-1] <= 20000):
                tick_offs.append(group_start)
                tick_ctrs.append(c)
                group_start = it[1] + it[2]

    def ms_at(off):
        i = bisect_right(tick_offs, off) - 1
        return slope * tick_ctrs[max(i, 0)] + b

    players = {}  # label -> {"pos": [[ms,x,y],...], "yaw": [[ms,yaw],...]}
    for handle, who in PAWNS[args.rnd].items():
        pos, yaw = [], []
        for it in items:
            if it[0] != "rec" or it[2] != handle:
                continue
            _, off, _, ln, poff = it
            t = round(ms_at(off))
            tag = stream[poff + 4:poff + 6].hex()
            if stream[poff:poff + 4] == SIG[:4] and tag in POS_TAGS:
                x, y, z = struct.unpack("<fff", stream[poff + 6:poff + 18])
                if all(math.isfinite(v) and abs(v) < 2000 for v in (x, y, z)):
                    pos.append([t, round(x, 3), round(y, 3)])
            j = stream.find(YSIG, poff, poff + ln)
            while j != -1:
                qx, qy, qz, qw = struct.unpack("<ffff", stream[j + 6:j + 22])
                if abs(qx) < 0.05 and abs(qy) < 0.05 \
                        and abs(qz * qz + qw * qw - 1.0) < 0.05:
                    yaw.append([t, round(2.0 * math.atan2(qz, qw), 4)])
                j = stream.find(YSIG, j + 1, poff + ln)
        pos.sort(key=lambda e: -e[0])
        yaw.sort(key=lambda e: -e[0])
        # NOTE: b802 gaze samples only fire while turning (mostly when
        # stationary); the cone holds the last sample between them. A
        # movement-heading fallback was tried and rejected - heading and
        # gaze are weakly coupled (strafing/backpedaling), so it showed
        # confidently wrong facing. Continuous facing-while-moving likely
        # lives in the unmapped bone composite (open question).
        label = labels[who]
        players[label] = {"pos": pos, "yaw": yaw}
        print(f"{label}: {len(pos)} pos keyframes, {len(yaw)} yaw samples")

    img_b64 = base64.b64encode(BLUEPRINT.read_bytes()).decode()
    html = HTML_TEMPLATE
    html = html.replace("__PLAYERS__", json.dumps(players))
    html = html.replace("__TITLE__", f"Border 2-player trace {args.rnd}")
    html = html.replace("__IMG_B64__", img_b64)
    out = SCRATCHPAD / (args.out or f"border_2p_{args.rnd}.html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    print(f"wrote {out}")
    return 0


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>__TITLE__</title>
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
  #legend span { margin-left: 12px; font-weight: bold; }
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
  <span id="legend"></span>
</div>
<div id="wrap"><canvas id="cv"></canvas></div>
<script>
const PLAYERS = __PLAYERS__;  // {label: {pos: [[ms,x,y],...], yaw: [[ms,yaw],...]}} ms descending
const COLORS = [["#ff4d4d", "rgba(255,77,77,0.8)"], ["#4da6ff", "rgba(77,166,255,0.8)"]];
const img = new Image();
img.src = "data:image/jpeg;base64,__IMG_B64__";

const cv = document.getElementById("cv"), ctx = cv.getContext("2d");
const labels = Object.keys(PLAYERS);
const allPos = labels.flatMap(l => PLAYERS[l].pos);
const tStart = Math.max(...allPos.map(p => p[0]));
const tEnd = Math.min(...allPos.map(p => p[0]));
let playing = false, lastFrame = null;

document.getElementById("legend").innerHTML = labels.map((l, i) =>
  `<span style="color:${COLORS[i % COLORS.length][0]}">&#9679; ${l}</span>`).join("");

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
    let v = parseFloat($("time").value) + dt / (tStart - tEnd) * 1000;
    if (v >= 1000) { v = 1000; playing = false; $("play").textContent = "Play"; }
    $("time").value = v;
  }
  lastFrame = t;
  draw();
  if (playing) requestAnimationFrame(tick);
}

function curMs(){ return tStart - ($("time").value / 1000) * (tStart - tEnd); }

function sampleSeries(series, ms, angular){
  if (!series.length) return null;
  let lo = 0, hi = series.length - 1;
  if (ms >= series[0][0]) return series[0].slice(1);
  if (ms <= series[hi][0]) return series[hi].slice(1);
  while (lo + 1 < hi) {
    const mid = (lo + hi) >> 1;
    if (series[mid][0] >= ms) lo = mid; else hi = mid;
  }
  const a = series[lo], b = series[hi];
  const gap = a[0] - b[0];
  if (gap > 300) return a.slice(1);
  const f = (a[0] - ms) / gap;
  const out = [];
  for (let k = 1; k < a.length; k++) {
    let va = a[k], vb = b[k];
    if (angular) {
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

function draw(){
  if (!img.complete) return;
  if (cv.width !== img.naturalWidth) { cv.width = img.naturalWidth; cv.height = img.naturalHeight; }
  ctx.drawImage(img, 0, 0);
  const ms = curMs();
  $("clock").textContent = fmtClock(ms);

  labels.forEach((label, i) => {
    const P = PLAYERS[label];
    const [dot, trailCol] = COLORS[i % COLORS.length];

    if ($("trail").checked) {
      ctx.beginPath();
      let started = false;
      for (const [pms, x, y] of P.pos) {
        if (pms < ms) break;
        const [px, py] = worldToPx(x, y);
        if (!started) { ctx.moveTo(px, py); started = true; } else ctx.lineTo(px, py);
      }
      ctx.strokeStyle = trailCol; ctx.lineWidth = 2.5; ctx.stroke();
    }

    const pos = sampleSeries(P.pos, ms, false);
    if (!pos) return;
    const [px, py] = worldToPx(pos[0], pos[1]);

    const yawArr = sampleSeries(P.yaw, ms, true);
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
      ctx.fillStyle = trailCol.replace("0.8", "0.35"); ctx.fill();
    }

    ctx.beginPath(); ctx.arc(px, py, 9, 0, 2*Math.PI);
    ctx.fillStyle = dot; ctx.fill();
    ctx.lineWidth = 2.5; ctx.strokeStyle = "white"; ctx.stroke();
  });
}

img.onload = draw;
</script>
</body>
</html>
"""


if __name__ == "__main__":
    sys.exit(main())
