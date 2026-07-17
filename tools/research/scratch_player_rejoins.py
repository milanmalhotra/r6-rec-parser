import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.scan import scan
from recparser.stream import ByteReader

path = Path(sys.argv[1])
data = path.read_bytes()
r = ByteReader(data)
read_header_magic(r)
read_header(r)
stream, _ = decompress_stream(data, r.offset)

PLAYER_SIG = bytes.fromhex("2207949bdc")
hits = scan(stream, [PLAYER_SIG])
print(f"{len(hits)} player-record signature hits (10 players expected if no rejoins)")
for h in hits:
    print(f"  offset={h.offset} ({h.offset/len(stream):.1%})")
    # check duplicate-packet marker per read_player's own convention
    r2 = ByteReader(stream, h.offset)
    try:
        username_len = stream[h.offset]
        username = stream[h.offset+1:h.offset+1+username_len].decode("utf-8", errors="replace")
        print(f"    username(raw guess)={username!r}")
    except Exception as e:
        print(f"    (couldn't read username: {e})")
