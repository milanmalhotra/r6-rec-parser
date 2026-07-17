import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import read_header_magic
from recparser.header import read_header
from recparser.ids import gamemode_name, matchtype_name
from recparser.stream import ByteReader

root = Path(sys.argv[1])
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
    gm = gamemode_name(h.game_mode)
    mt = matchtype_name(h.match_type)
    print(f"{folder.name}: gamemode={gm} matchType={mt} playlistCategory={h.playlist_category}")
