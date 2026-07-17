"""Scratch: find which MatchReplay folder's matchID matches a given prefix/suffix."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import read_header_magic
from recparser.header import read_header
from recparser.stream import ByteReader

root = Path(sys.argv[1])
needle_prefix = sys.argv[2] if len(sys.argv) > 2 else ""
needle_suffix = sys.argv[3] if len(sys.argv) > 3 else ""

for folder in sorted(root.iterdir()):
    if not folder.is_dir():
        continue
    recs = sorted(folder.glob("*.rec"))
    if not recs:
        continue
    f = recs[0]
    data = f.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    h = read_header(r)
    match = ""
    if needle_prefix and h.match_id.startswith(needle_prefix):
        match = "  <-- PREFIX MATCH"
    if needle_suffix and h.match_id.endswith(needle_suffix):
        match += "  <-- SUFFIX MATCH"
    print(folder.name, "->", h.match_id, match)
