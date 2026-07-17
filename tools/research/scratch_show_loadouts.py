import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.round import parse_round

r = parse_round(sys.argv[1], strict=False)
for p in r.get("players", []):
    print(p["username"], "-", p["operator"]["name"], "- team", p["teamIndex"])
