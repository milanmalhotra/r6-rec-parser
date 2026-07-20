"""Scratch: 10-player round visualization POC (session 5 ranked Consulate).

All players on one blueprint: position dot + gaze cone + nameplate, colored
by team (warm = attack, cool = defense). Players outside the configurable
2F z-band render greyed/transparent but stay visible. World->pixel
transform starts from a JS auto-fit (data bbox -> image) and is
slider-tunable like the earlier vizzes; the z-band is tunable too
(Consulate 2F site sits at z ~7.8, default band 5.5..10).

Pipeline pieces are the session-5 ones: record walker, tick-group frame
counters, INTERPOLATED (seq,ms) bridge, binding-record attribution with
elimination fallback.

Usage: scratch_viz_10p.py <rec-path> --blueprint <jpg> [--out name.html]
"""
import base64
import json
import math
import struct
import sys
from bisect import bisect_right
from collections import Counter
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

SCRATCHPAD = Path(
    r"C:\Users\mnm04\AppData\Local\Temp\claude"
    r"\C--Users-mnm04-Desktop-r6-rec-parser\e8a526e6-2ab8-4865-aa7f-64373830653c"
    r"\scratchpad"
)
POS_TAGS = {"b001", "b801", "b803", "bc01", "b003"}
YSIG = bytes.fromhex("607385feb802")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("rec")
    ap.add_argument("--blueprint", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    rec = Path(args.rec)
    data = rec.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    clock = ClockTable(stream)
    rd = parse_round(rec, strict=False)
    id_to_player = {p["id"]: p for p in rd["players"]}
    team_role = {i: t["role"] for i, t in enumerate(rd["teams"])}

    # interpolated bridge
    pairs = []
    for off, seq, length, payload in find_packets(
            stream, clock.region_start - 17, len(stream)):
        ms = clock.ms_at(off + 17)
        if ms is not None and ms > 1000:
            pairs.append((seq, ms))
    pairs.sort()
    seqs = [s for s, _ in pairs]
    mss = [m for _, m in pairs]

    def ctr_to_ms(c):
        i = bisect_right(seqs, c)
        if i <= 0:
            return mss[0]
        if i >= len(pairs):
            return mss[-1]
        a, bb = i - 1, i
        f = (c - seqs[a]) / (seqs[bb] - seqs[a])
        return mss[a] + (mss[bb] - mss[a]) * f

    items = list(walk(stream, 0, clock.region_start))
    recs = [it for it in items if it[0] == "rec"]
    tick_offs, tick_ctrs = [], []
    group_start = 0
    for it in items:
        if it[0] == "slack" and 12 <= it[2] <= 50:
            c = int.from_bytes(stream[it[1]:it[1] + 4], "little")
            if c < 200_000 and (not tick_ctrs or 0 <= c - tick_ctrs[-1] <= 20000):
                tick_offs.append(group_start)
                tick_ctrs.append(c)
                group_start = it[1] + it[2]

    def ms_at(off):
        i = bisect_right(tick_offs, off) - 1
        return ctr_to_ms(tick_ctrs[max(i, 0)])

    # pawn detection
    hc = Counter(it[2] for it in recs)
    pawn_handles = []
    for h, cnt in hc.most_common(40):
        if cnt < 500:
            continue
        btags = 0
        for it in recs:
            if it[2] == h and it[3] >= 6 and stream[it[4]:it[4] + 4].hex() == "607385fe":
                if stream[it[4] + 4:it[4] + 5].hex()[0] == "b":
                    btags += 1
        if btags > 50:
            pawn_handles.append(h)

    # attribution: binding scan (id-gap <= 8B) + elimination
    id_bytes = {struct.pack("<Q", pid): pid for pid in id_to_player}
    attribution = {}
    for h in pawn_handles:
        needle = bytes.fromhex(h)
        i = stream.find(needle, 0, 300_000)
        while i != -1 and h not in attribution:
            window = stream[max(0, i - 16):i]
            for nb, pid in id_bytes.items():
                j = window.find(nb)
                if j != -1 and (len(window) - j - 8) <= 8:
                    attribution[h] = id_to_player[pid]
                    break
            i = stream.find(needle, i + 1, 300_000)
    taken = {p["username"] for p in attribution.values()}
    left_h = [h for h in pawn_handles if h not in attribution]
    left_p = [p for p in rd["players"] if p["username"] not in taken]
    if len(left_h) == 1 and len(left_p) == 1:
        attribution[left_h[0]] = left_p[0]

    players = {}
    for h in pawn_handles:
        p = attribution.get(h)
        name = p["username"] if p else h
        role = team_role.get(p["teamIndex"], "?") if p else "?"
        pos, yaw = [], []
        for it in recs:
            if it[2] != h:
                continue
            _, off, _, ln, poff = it
            t = round(ms_at(off))
            tag = stream[poff + 4:poff + 6].hex()
            if stream[poff:poff + 4].hex() == "607385fe" and tag in POS_TAGS:
                x, y, z = struct.unpack("<fff", stream[poff + 6:poff + 18])
                if all(math.isfinite(v) and abs(v) < 2000 for v in (x, y, z)):
                    pos.append([t, round(x, 2), round(y, 2), round(z, 2)])
            j = stream.find(YSIG, poff, poff + ln)
            while j != -1:
                qx, qy, qz, qw = struct.unpack("<ffff", stream[j + 6:j + 22])
                if abs(qx) < 0.05 and abs(qy) < 0.05 \
                        and abs(qz * qz + qw * qw - 1.0) < 0.05:
                    yaw.append([t, round(2.0 * math.atan2(qz, qw), 4)])
                j = stream.find(YSIG, j + 1, poff + ln)
        pos.sort(key=lambda e: -e[0])
        yaw.sort(key=lambda e: -e[0])
        players[name] = {"role": role, "pos": pos, "yaw": yaw}
        print(f"{name:22s} {role:8s} kf={len(pos):5d} yaw={len(yaw):4d}")

    img_b64 = base64.b64encode(Path(args.blueprint).read_bytes()).decode()
    html = (HTML_TEMPLATE
            .replace("__PLAYERS__", json.dumps(players))
            .replace("__TITLE__", f"{rd['map']['name']} {rec.stem[-3:]} - 10 players")
            .replace("__IMG_B64__", img_b64))
    out = SCRATCHPAD / (args.out or f"viz10_{rec.stem[-3:]}.html")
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
  #controls input[type=range] { width: 100px; }
  #controls input[type=number] { width: 64px; background:#333; color:#ddd; border:1px solid #555; }
  #clock { font-size: 18px; font-weight: bold; font-variant-numeric: tabular-nums; color: #ffd75e; }
  #timerow { padding: 6px 12px; display:flex; gap:12px; align-items:center; background:#242424; }
  #time { flex: 1; }
  canvas { display: block; width: 100%; height: auto; }
  button { background:#3a6ea5; color:white; border:none; padding:4px 14px; border-radius:4px; cursor:pointer; }
</style>
</head>
<body>
<div id="controls">
  <!-- defaults = user-validated Consulate blueprint-3 alignment (2026-07-19) -->
  <label>scale <input type="range" id="scale" min="2" max="60" step="0.05" value="6.4">
    <input type="number" id="scaleN" step="0.05" value="6.4"></label>
  <label>offset X <input type="range" id="offx" min="-6000" max="6000" step="1" value="937">
    <input type="number" id="offxN" step="1" value="937"></label>
  <label>offset Y <input type="range" id="offy" min="-6000" max="6000" step="1" value="644">
    <input type="number" id="offyN" step="1" value="644"></label>
  <label>rotation <input type="range" id="rot" min="0" max="360" step="0.5" value="180">
    <input type="number" id="rotN" step="0.5" value="180"></label>
  <label><input type="checkbox" id="mirror" checked> mirror</label>
  <label>cone offset <input type="range" id="yawoff" min="0" max="360" step="1" value="92">
    <input type="number" id="yawoffN" step="1" value="92"></label>
  <label><input type="checkbox" id="yawflip" checked> flip cone</label>
  <label><input type="checkbox" id="trail"> trails</label>
  <label>2F z <input type="number" id="zlo" step="0.5" value="5.5"> ..
    <input type="number" id="zhi" step="0.5" value="10"></label>
</div>
<div id="timerow">
  <button id="play">Play</button>
  <label>speed <select id="speed">
    <option value="1">1x</option><option value="2" selected>2x</option>
    <option value="4">4x</option><option value="8">8x</option>
  </select></label>
  <input type="range" id="time" min="0" max="1000" step="any" value="0">
  <span id="clock"></span>
</div>
<div id="wrap"><canvas id="cv"></canvas></div>
<script>
const PLAYERS = __PLAYERS__;  // {name: {role, pos:[[ms,x,y,z]...], yaw:[[ms,yaw]...]}}
const ATT = ["#ff9a3c","#ff5c5c","#ffd23c","#ff7ab8","#ff6a1f"];
const DEF = ["#4da6ff","#39d0c2","#7a8cff","#4dd07a","#b07aff"];
const img = new Image();
img.src = "data:image/jpeg;base64,__IMG_B64__";

const cv = document.getElementById("cv"), ctx = cv.getContext("2d");
const names = Object.keys(PLAYERS);
let ai = 0, di = 0;
const colors = {};
for (const n of names)
  colors[n] = PLAYERS[n].role === "Attack" ? ATT[ai++ % ATT.length] : DEF[di++ % DEF.length];
const allPos = names.flatMap(n => PLAYERS[n].pos);
const tStart = Math.max(...allPos.map(p => p[0]));
const tEnd = Math.min(...allPos.map(p => p[0]));
let playing = false, lastFrame = null;
// playback position kept in a variable, NOT read back from the slider -
// the slider's integer step was snapping sub-unit frame advances back to 0,
// which froze the Play button while manual scrubbing still worked
let tpos = 0;  // 0..1000

function $(id){ return document.getElementById(id); }
function pair(a, b){
  $(a).addEventListener("input", () => { $(b).value = $(a).value; draw(); });
  $(b).addEventListener("input", () => { $(a).value = $(b).value; draw(); });
}
pair("scale","scaleN"); pair("offx","offxN"); pair("offy","offyN");
pair("rot","rotN"); pair("yawoff","yawoffN");
["mirror","yawflip","trail","zlo","zhi"].forEach(id => $(id).addEventListener("input", draw));
$("time").addEventListener("input", () => { tpos = parseFloat($("time").value); draw(); });
$("play").addEventListener("click", () => {
  playing = !playing;
  $("play").textContent = playing ? "Pause" : "Play";
  if (playing) { if (tpos >= 1000) tpos = 0; lastFrame = null; requestAnimationFrame(tick); }
});

function tick(t){
  if (!playing) return;
  if (lastFrame !== null) {
    const dt = (t - lastFrame) * parseFloat($("speed").value);
    tpos += dt / (tStart - tEnd) * 1000;
    if (tpos >= 1000) { tpos = 1000; playing = false; $("play").textContent = "Play"; }
    $("time").value = tpos;
  }
  lastFrame = t;
  draw();
  if (playing) requestAnimationFrame(tick);
}

function curMs(){ return tStart - (tpos / 1000) * (tStart - tEnd); }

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

function hexA(hex, a){
  const r = parseInt(hex.slice(1,3),16), g = parseInt(hex.slice(3,5),16), b = parseInt(hex.slice(5,7),16);
  return `rgba(${r},${g},${b},${a})`;
}

function draw(){
  if (!img.complete) return;
  if (cv.width !== img.naturalWidth) { cv.width = img.naturalWidth; cv.height = img.naturalHeight; }
  ctx.drawImage(img, 0, 0);
  const ms = curMs();
  $("clock").textContent = fmtClock(ms);
  const zlo = parseFloat($("zlo").value), zhi = parseFloat($("zhi").value);

  for (const name of names) {
    const P = PLAYERS[name];
    const col = colors[name];
    const posArr = sampleSeries(P.pos, ms, false);
    if (!posArr) continue;
    const [x, y, z] = posArr;
    const on2f = z >= zlo && z <= zhi;
    const alpha = on2f ? 1.0 : 0.28;
    const [px, py] = worldToPx(x, y);

    if ($("trail").checked) {
      ctx.beginPath();
      let started = false;
      for (const [pms, tx, ty] of P.pos) {
        if (pms < ms) break;
        const [qx, qy] = worldToPx(tx, ty);
        if (!started) { ctx.moveTo(qx, qy); started = true; } else ctx.lineTo(qx, qy);
      }
      ctx.strokeStyle = hexA(col, 0.35 * alpha); ctx.lineWidth = 2; ctx.stroke();
    }

    const yawArr = sampleSeries(P.yaw, ms, true);
    if (yawArr) {
      let yaw = yawArr[0];
      if ($("yawflip").checked) yaw = -yaw;
      const th = parseFloat($("rot").value) * Math.PI/180;
      const screenYaw = yaw + th + parseFloat($("yawoff").value) * Math.PI/180;
      const L = 40, half = 0.42;
      ctx.beginPath();
      ctx.moveTo(px, py);
      ctx.lineTo(px + L*Math.cos(screenYaw - half), py + L*Math.sin(screenYaw - half));
      ctx.arc(px, py, L, screenYaw - half, screenYaw + half);
      ctx.closePath();
      ctx.fillStyle = hexA(on2f ? col : "#999999", 0.30 * alpha + 0.06); ctx.fill();
    }

    ctx.beginPath(); ctx.arc(px, py, 8, 0, 2*Math.PI);
    ctx.fillStyle = on2f ? col : hexA("#aaaaaa", 0.5); ctx.fill();
    ctx.lineWidth = 2; ctx.strokeStyle = `rgba(255,255,255,${alpha})`; ctx.stroke();

    ctx.font = "bold 13px system-ui";
    const w = ctx.measureText(name).width;
    ctx.fillStyle = `rgba(0,0,0,${0.55 * alpha + 0.1})`;
    ctx.fillRect(px - w/2 - 4, py - 28, w + 8, 17);
    ctx.fillStyle = on2f ? "#fff" : "rgba(255,255,255,0.55)";
    ctx.textAlign = "center";
    ctx.fillText(name, px, py - 15);
  }
}

img.onload = draw;
</script>
</body>
</html>
"""


if __name__ == "__main__":
    sys.exit(main())
