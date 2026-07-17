"""Scratch: validate the health-property hash (0x4171D3C3) against our own
already-trusted round-clock time and kill-feed decoder. Not committed as
product code - throwaway research instrument.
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
    # r.offset is right after the 4-byte hash (scan() convention).
    val = r.bytes(4)
    entity = r.bytes(4)
    tag = r.bytes(4)
    st.health_events.append({
        "time": st.time, "time_raw": st.time_raw,
        "entity": entity.hex(), "value": f32(val), "tag": int.from_bytes(tag, "little"),
    })


def decode_bundle(stream: bytes, unit_off: int) -> dict:
    """unit_off = offset of the hash's first byte for one known unit in a
    bundle. Walk backward/forward in 16-byte steps while entity+tag match,
    to recover every hash in this entity's property bundle."""
    entity = stream[unit_off+8:unit_off+12]
    tag = stream[unit_off+12:unit_off+16]

    def unit_at(p):
        if p < 0 or p + 16 > len(stream):
            return None
        if stream[p+8:p+12] != entity or stream[p+12:p+16] != tag:
            return None
        h = int.from_bytes(stream[p:p+4], "little")
        v = f32(stream[p+4:p+8])
        return h, v

    bundle = {}
    p = unit_off
    while (u := unit_at(p)) is not None:
        bundle[u[0]] = u[1]
        p -= 16
    p = unit_off + 16
    while (u := unit_at(p)) is not None:
        bundle[u[0]] = u[1]
        p += 16
    return {"entity": entity.hex(), "tag": int.from_bytes(tag, "little"), "props": bundle}


KNOWN_NAMES = {
    0x4171D3C3: "health", 0xC2D846F8: "maxHealth", 0x475BB68B: "damageRate",
    0xF634093A: "hitCounter", 0x848F67CF: "healthTime",
}


def main():
    rec_path = Path(sys.argv[1])
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    stream, _ = decompress_stream(data, r.offset)

    from recparser.scan import scan as _scan
    hh = _scan(stream, [HEALTH_HASH])
    print("=== full property bundles for entities with non-100/non-0 (real damage) health values ===")
    seen_bundles = set()
    for h in hh:
        unit_off = h.offset - 4
        b = decode_bundle(stream, unit_off)
        key = (b["entity"], b["tag"])
        if key in seen_bundles:
            continue
        seen_bundles.add(key)
        hp = b["props"].get(0x4171D3C3)
        if hp is not None and hp not in (0.0, 100.0):
            named = {KNOWN_NAMES.get(k, hex(k)): round(v, 4) for k, v in b["props"].items()}
            print(f"entity={b['entity']} tag={b['tag']}: {named}")
    print()

    patterns = list(PATTERNS) + [("health", HEALTH_HASH, read_health)]
    hits = scan(stream, [sig for _, sig, _ in patterns])

    st = RoundState(header=header)
    st.combat = CombatState()
    st.health_events = []
    for h in hits:
        name, _, listener = patterns[h.pattern_index]
        try:
            listener(ByteReader(stream, h.offset), st)
        except EndOfStream:
            break
        except StreamError:
            continue

    derive_kill_flags(st)
    try:
        derive_loadout_attribution(st)
    except StreamError:
        pass

    kills = [h for h in st.combat.hits if h.is_kill]
    print(f"{len(kills)} kills (footage-verified round-feed), {len(st.health_events)} health events")
    print()
    for k in kills:
        print(f"KILL {k.shooter} -> {k.victim} at {k.time} ({k.time_in_seconds}s) headshot={k.headshot}")

    print()
    print("=== health events: value transitions to/near 0.0, filtered to maxHealth==100 (player-plausible) ===")
    by_entity = {}
    order = 0
    for ev in st.health_events:
        ev["_order"] = order
        order += 1
        by_entity.setdefault(ev["entity"], []).append(ev)

    hh = scan(stream, [HEALTH_HASH])
    maxhealth_by_entity = {}
    for h in hh:
        b = decode_bundle(stream, h.offset - 4)
        mh = b["props"].get(0xC2D846F8)
        if mh is not None:
            maxhealth_by_entity.setdefault(b["entity"], set()).add(mh)

    zero_transitions = []
    for entity, seq in by_entity.items():
        seq.sort(key=lambda e: e["_order"])
        for i in range(1, len(seq)):
            if seq[i]["value"] == 0.0 and seq[i-1]["value"] != 0.0:
                mh_set = maxhealth_by_entity.get(entity, set())
                zero_transitions.append((entity, seq[i-1], seq[i], mh_set))
    player_like = [t for t in zero_transitions if 100.0 in t[3]]
    print(f"{len(zero_transitions)} total zero-transitions, {len(player_like)} with maxHealth includes 100.0")
    for entity, prev, cur, mh in zero_transitions:
        marker = " <-- player-plausible" if 100.0 in mh else ""
        print(f"  entity={entity} stream_order={prev['_order']}->{cur['_order']} tag={prev['tag']}->{cur['tag']} "
              f"{prev['value']:.2f} -> 0.0  maxHealth={mh}{marker}")

    print()
    print("=== laxer filter: entities whose FIRST reading==100.0 AND LAST reading==0.0 ===")
    candidates = []
    for entity, seq in by_entity.items():
        seq.sort(key=lambda e: e["_order"])
        if seq[0]["value"] == 100.0 and seq[-1]["value"] == 0.0 and len(seq) >= 2:
            candidates.append((entity, seq))
    print(f"{len(candidates)} candidates (vs 9 known real kills this round)")
    for entity, seq in candidates:
        vals = [round(e["value"], 2) for e in seq]
        tags = sorted(set(e["tag"] for e in seq))
        orders = [e["_order"] for e in seq]
        print(f"  entity={entity} tags={tags} order={orders} values={vals}")


if __name__ == "__main__":
    sys.exit(main())
