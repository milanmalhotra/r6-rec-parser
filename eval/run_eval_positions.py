"""Phase-3 positions eval: fleet self-consistency metrics over every local
match (no external reference exists - r6-dissect has no positions and
r6data's are known-wrong, which is exactly why this parser exists).

Metrics per round, aggregated:
  attribution  - attributed players / roster players
  deaths       - kill-feed victims whose trace stops within +/-1 s of the
                 kill time / all kill-feed kills with an attributed victim
  spawn        - players whose first keyframe lies within 12 m (xy) of their
                 spawn-label group centroid (groups of >= 2 sharing a label)

Usage: venv\\Scripts\\python eval\\run_eval_positions.py
Reads eval/roots.local.json; writes eval/results/positions-<utc>.json.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from recparser.match import parse_match  # noqa: E402
from metrics import DEATH_ALIGN_S, round_metrics  # noqa: E402

SPAWN_RADIUS_M = 12.0


def eval_round(rd: dict, stats: dict) -> None:
    players = rd.get("players", [])
    pp = rd.get("positions", {}).get("players", [])
    if not players:
        return
    m = round_metrics(rd)
    attributed, roster = m["positionAttribution"]
    aligned, alignable = m["deathAlignment"]
    stats["roster"] += roster
    stats["attributed"] += attributed
    stats["kills"] += alignable
    stats["deaths_aligned"] += aligned
    # spawn coherence: group attributed players by roster spawn label
    spawn_of = {p["username"]: p.get("spawn", "") for p in players}
    groups: dict[str, list] = {}
    for p in pp:
        label = spawn_of.get(p["username"], "")
        if label and p["trace"]:
            groups.setdefault(label, []).append(p["trace"][0])
    for label, firsts in groups.items():
        if len(firsts) < 2:
            continue
        cx = sum(f[1] for f in firsts) / len(firsts)
        cy = sum(f[2] for f in firsts) / len(firsts)
        for f in firsts:
            stats["spawn_total"] += 1
            if ((f[1] - cx) ** 2 + (f[2] - cy) ** 2) ** 0.5 <= SPAWN_RADIUS_M:
                stats["spawn_ok"] += 1


def main() -> int:
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    # The same match folder can sit under two roots (a preserved copy
    # alongside the live game directory). Counting it twice would inflate
    # every figure this runner reports, so names are deduplicated.
    seen_names: set[str] = set()
    folders: list[Path] = []
    for root in roots:
        for f in Path(root).glob("Match-*"):
            if f.is_dir() and f.name not in seen_names:
                seen_names.add(f.name)
                folders.append(f)
    folders.sort(key=lambda f: f.name)
    if not folders:
        print("no match folders found in eval/roots.local.json roots")
        return 1
    stats = {"roster": 0, "attributed": 0, "kills": 0, "deaths_aligned": 0,
             "spawn_total": 0, "spawn_ok": 0}
    round_errors: list[str] = []
    for folder in folders:
        try:
            match = parse_match(folder, strict=False)
        except Exception as e:
            round_errors.append(f"{folder.name}: match parse failed: {e}")
            continue
        for i, rd in enumerate(match["rounds"]):
            if "error" in rd:
                round_errors.append(f"{folder.name} R{i + 1}: {rd['error']}")
                continue
            pos_errors = [e for e in rd.get("_errors", [])
                          if e.get("listener") == "positions"]
            if pos_errors and not rd.get("positions", {}).get("players"):
                round_errors.append(
                    f"{folder.name} R{i + 1}: positions failed: "
                    f"{pos_errors[0]['error']}")
                continue
            eval_round(rd, stats)
        print(f"{folder.name}: done "
              f"(cumulative attributed {stats['attributed']}/{stats['roster']})")

    def pct(a: int, b: int) -> float:
        return round(100.0 * a / b, 2) if b else 0.0

    result = {
        "attributionPct": pct(stats["attributed"], stats["roster"]),
        "deathAlignPct": pct(stats["deaths_aligned"], stats["kills"]),
        "spawnCoherencePct": pct(stats["spawn_ok"], stats["spawn_total"]),
        "counts": stats,
        "roundErrors": round_errors,
    }
    print(f"\nattribution: {stats['attributed']}/{stats['roster']} "
          f"= {result['attributionPct']}%")
    print(f"death alignment (+/-{DEATH_ALIGN_S}s): "
          f"{stats['deaths_aligned']}/{stats['kills']} "
          f"= {result['deathAlignPct']}%")
    print(f"spawn coherence ({SPAWN_RADIUS_M:.0f}m): "
          f"{stats['spawn_ok']}/{stats['spawn_total']} "
          f"= {result['spawnCoherencePct']}%")
    print(f"rounds with errors: {len(round_errors)}")
    for line in round_errors[:20]:
        print(f"  {line}")

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H%M%S")
    out = REPO / "eval" / "results" / f"positions-{stamp}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"timestamp": stamp, **result}, indent=2) + "\n",
                   encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
