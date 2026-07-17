"""Scratch: correlate health-property entities against known kill events using
a SHARED stream-order index across all record types (kills, health, time),
rather than trying to use the (currently unreliable) round-clock inline. Not
committed as product code - throwaway research instrument.
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.combat import CombatState, read_hits, read_loadout_spawn
from recparser.container import decompress_stream, read_header_magic
from recparser.errors import EndOfStream, StreamError
from recparser.events import RoundState, read_match_feedback, read_player, read_time
from recparser.header import read_header
from recparser.round import derive_kill_flags, derive_loadout_attribution, PATTERNS
from recparser.scan import scan
from recparser.stream import ByteReader

HEALTH_HASH = bytes.fromhex("c3d37141")  # 0x4171D3C3 LE


def f32(b: bytes) -> float:
    return struct.unpack("<f", b)[0]


def read_health(r: ByteReader, st: RoundState) -> None:
    val = r.bytes(4)
    entity = r.bytes(4)
    tag = r.bytes(4)
    st.health_events.append({
        "order": st.order, "offset": r.offset - 16,
        "entity": entity.hex(), "value": f32(val), "tag": int.from_bytes(tag, "little"),
    })


def main():
    rec_path = Path(sys.argv[1])
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    stream, _ = decompress_stream(data, r.offset)

    patterns = list(PATTERNS) + [("health", HEALTH_HASH, read_health)]
    hits = scan(stream, [sig for _, sig, _ in patterns])

    st = RoundState(header=header)
    st.combat = CombatState()
    st.health_events = []
    st.order = 0
    kill_orders = []  # (order, offset, shooter, victim, headshot)
    for h in hits:
        st.order += 1
        name, _, listener = patterns[h.pattern_index]
        n_before = len(st.combat.hits)
        try:
            listener(ByteReader(stream, h.offset), st)
        except EndOfStream:
            break
        except StreamError:
            continue
        if name == "hits" and len(st.combat.hits) > n_before:
            hit = st.combat.hits[-1]
            kill_orders.append((st.order, h.offset, hit.shooter, hit.victim, hit.headshot,
                                 hit.time_in_seconds))

    derive_kill_flags(st)
    try:
        derive_loadout_attribution(st)
    except StreamError:
        pass

    print(f"stream length {len(stream)}")
    print(f"health block offset range: {st.health_events[0]['offset']} - {st.health_events[-1]['offset']} "
          f"({st.health_events[0]['offset']/len(stream):.2%} - {st.health_events[-1]['offset']/len(stream):.2%})")
    print(f"{len(kill_orders)} raw hit-TLV records (incl. non-kill hits within multi-hit kill sequences)")
    print()
    print("=== raw hit-TLV records, in stream order ===")
    for order, offset, shooter, victim, hs, t in kill_orders:
        print(f"  order={order} offset={offset} {shooter} -> {victim} headshot={hs} clock={t}")

    print()
    print(f"{len(st.health_events)} health events, order range "
          f"{st.health_events[0]['order']}-{st.health_events[-1]['order']}")

    if len(sys.argv) > 2 and sys.argv[2] == "--dump-entities":
        print()
        print("=== all entities: value sequence in stream order ===")
        by_entity = {}
        for ev in st.health_events:
            by_entity.setdefault(ev["entity"], []).append(ev)
        for entity, seq in sorted(by_entity.items(), key=lambda kv: kv[1][0]["order"]):
            seq.sort(key=lambda e: e["order"])
            vals = [(e["order"], round(e["value"], 2)) for e in seq]
            print(f"  entity={entity}: {vals}")


if __name__ == "__main__":
    sys.exit(main())
