import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.round import parse_round

folder = Path(sys.argv[1])
for rec in sorted(folder.glob("*.rec")):
    r = parse_round(rec, strict=False)
    site_map = r.get("map", {})
    site = r.get("site", "")
    players = [p["username"] for p in r.get("players", [])]
    print(f"{rec.name}: map={site_map} site={site}")
    print(f"  players: {players}")
    kills = [u for u in r.get("matchFeedback", []) if u.get("type", {}).get("name") == "Kill"]
    for k in kills:
        print(f"  KILL {k['username']} -> {k['target']} at {k['time']} ({k['timeInSeconds']}s) headshot={k.get('headshot')}")
    print()
