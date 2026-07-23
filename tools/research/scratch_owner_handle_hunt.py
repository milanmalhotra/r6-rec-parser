"""Follow-up to scratch_weapon_owner_hunt.py: that script found tracker_direct
and weapon_direct are BOTH 0 across the whole corpus (no literal 4-byte
equality between hit-tracker/weapon handles and movement pawn handles), but
tracker_to_username's VALUES cover 100% of currently-unbound survivors
(306/306) - hits.py's identity chain already knows every player's username
independent of position attribution.

This script re-derives hits.py._build_identity_chain's INTERMEDIATE values
(not just its final tracker_to_username dict) to check one level up: does
the "owner" handle (the per-player state entity found via full_form_handle
at each player's own UUID_PROP record, upstream of the tracker-pointer hop)
equal, or sit in byte-proximity to, a movement pawn handle? Also checks
proximity (not just exact equality) using the same BINDING_WINDOW/
BINDING_MAX_GAP proximity rule positions.py's own needle_binds_pawn-style
checks use elsewhere in this project.

Read-only, prints raw hex for manual inspection on the known 1v1 match only
(fast ground truth) - not a corpus sweep.

Usage: venv\\Scripts\\python tools\\research\\scratch_owner_handle_hunt.py
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

from recparser.container import decompress_stream, read_header_magic  # noqa: E402
from recparser.header import read_header  # noqa: E402
from recparser.stream import ByteReader  # noqa: E402
from recparser.errors import StreamError  # noqa: E402
from recparser.proplog import (  # noqa: E402
    ClockTable, find_all, full_form_handle, read_length_prefixed_string,
)
from recparser.hits import PLAYER_SIG, UUID_PROP, TRACKER_PTR_PROP  # noqa: E402
from recparser.movement import classify_handles, walk_movement  # noqa: E402

KNOWN_MATCH = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Tom Clancy's Rainbow Six Siege"
    r"\MatchReplay\Match-2026-07-19_17-09-26-5760")

BINDING_WINDOW = 16
BINDING_MAX_GAP = 8


def needle_near(stream: bytes, needle: bytes, target: bytes, scan_end: int) -> bool:
    i = stream.find(target, 0, scan_end)
    while i != -1:
        window = stream[max(0, i - BINDING_WINDOW):i]
        j = window.find(needle)
        if j != -1 and (len(window) - j - len(needle)) <= BINDING_MAX_GAP:
            return True
        i = stream.find(target, i + 1, scan_end)
    return False


def dump(rec_path: Path) -> None:
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    clock = ClockTable(stream)

    players: list[tuple[int, str]] = []
    for i in find_all(stream, PLAYER_SIG):
        try:
            name, _ = read_length_prefixed_string(stream, i + 5)
        except StreamError:
            continue
        players.append((i, name))

    uuid_owners: list[tuple[int, bytes]] = []
    for i in find_all(stream, UUID_PROP):
        if i + 4 >= len(stream) or stream[i + 4] != 0x24:
            continue
        try:
            uuid_str, _ = read_length_prefixed_string(stream, i + 4)
        except StreamError:
            continue
        if uuid_str.count("-") != 4:
            continue
        owner = full_form_handle(stream, i)
        if owner is None:
            continue
        uuid_owners.append((i, owner))

    ptrs: list[tuple[bytes, bytes]] = []
    seen_ptr_owners: set[bytes] = set()
    for i in find_all(stream, TRACKER_PTR_PROP):
        if i < 8 or stream[i - 4:i] != b"\x00\x00\x00\x00":
            continue
        owner = stream[i - 8:i - 4]
        if i + 8 > len(stream):
            continue
        if owner in seen_ptr_owners:
            continue
        seen_ptr_owners.add(owner)
        ptrs.append((owner, stream[i + 4:i + 8]))

    owner_to_username: dict[bytes, str] = {}
    resolved_owners: set[bytes] = set()
    for uoff, owner in uuid_owners:
        if owner in resolved_owners:
            continue
        preceding = None
        for poff, name in players:
            if poff <= uoff:
                preceding = name
            else:
                break
        if preceding is None:
            continue
        resolved_owners.add(owner)
        owner_to_username[owner] = preceding

    groups = walk_movement(stream, 0, clock.region_start, False, [])
    census = classify_handles(stream, groups)

    print(f"\n=== {rec_path.name} ===")
    print(f"players (PLAYER_SIG): {players}")
    print(f"owner_to_username (per-player state-entity handle): "
          f"{{{', '.join(f'{o.hex()}: {u}' for o, u in owner_to_username.items())}}}")
    print(f"tracker pointer chain (owner -> tracker target): "
          f"{[(o.hex(), t.hex()) for o, t in ptrs]}")
    print(f"movement pawn handles (F0 family): {[h.hex() for h in census.pawns]}")
    print(f"movement container handles (30 family): {[h.hex() for h in census.containers]}")

    print("\n--- direct equality checks ---")
    for owner, username in owner_to_username.items():
        in_pawns = owner in census.pawns
        in_containers = owner in census.containers
        print(f"  owner {owner.hex()} ({username}): "
              f"== pawn handle? {in_pawns}  == container handle? {in_containers}")

    print("\n--- proximity checks (owner handle within 16B before a pawn handle) ---")
    for owner, username in owner_to_username.items():
        for pawn in census.pawns:
            if needle_near(stream, owner, pawn, len(stream)):
                print(f"  owner {owner.hex()} ({username}) sits near pawn {pawn.hex()}")

    print("\n--- proximity checks (pawn handle within 16B before an owner handle) ---")
    for owner, username in owner_to_username.items():
        for pawn in census.pawns:
            if needle_near(stream, pawn, owner, len(stream)):
                print(f"  pawn {pawn.hex()} sits near owner {owner.hex()} ({username})")


def main() -> int:
    for f in sorted(KNOWN_MATCH.glob("*.rec")):
        dump(f)
    return 0


if __name__ == "__main__":
    sys.exit(main())
