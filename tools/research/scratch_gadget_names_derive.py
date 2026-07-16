"""Scratch: independently derive a GameID->gadget-name table by correlating
our own file-derived loadout-block GameIDs against r6data's own name strings
across the full GT corpus - no data taken from any literature source.

Extends scratch_weapon_names_derive.py's block-anchor trick (locate a
player's 6-slot block via their leaked raw-hex melee GameID string in
r6data's `gadgets` array) to the OperatorGadget/SecondaryGadget slots.

Methodology note (important, see docs/research/phase-2-findings.md for the
full writeup): an initial hypothesis that the `OperatorGadget` auxHash slot
holds a name that's FIXED per operator (their "signature ability") was
tested and looked falsified (e.g. Ash's OperatorGadget-tagged GameID
correlated with 8 different name strings) - but that was a wrong
*validation* expectation about game mechanics, not evidence the underlying
GameID->name correlation is wrong. The real invariant that matters for this
project is simpler and doesn't require understanding *why* a slot varies:
a specific numeric GameID should always mean the same real item, full stop,
regardless of which auxHash slot or which operator it's seen under. Simple
positional pairing (`OperatorGadget`-tagged GameID <-> the array's first
leftover name string, `SecondaryGadget`-tagged <-> the second, when exactly
2 names remain after stripping known weapon names / REINFORCEMENT literal /
melee hex leak) validated cleanly against that real invariant: 198 distinct
GameIDs, 0 conflicting names, across 657 player-round samples - same
consistency bar as the weapon-name table. Not committed as product code.
"""
import json
from pathlib import Path
from collections import defaultdict
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.stream import ByteReader

GT_ROOT = Path("eval/reference-r6data")
MATCH_ROOTS = [
    Path(r"C:\Users\mnm04\Desktop\Saved GT Matches"),
    Path(r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"),
]

PRIMARY_AUX = 0xC2CFDC64
SECONDARY_AUX = 0x70D8A5B4
MELEE_AUX = 0x651A966E
OPERATOR_GADGET_AUX = 0x1DA32C08
SECONDARY_GADGET_AUX = 0xAFB455D8
REINFORCEMENT_AUX = 0x9B559835


def find_rec(folder_name: str, round_number: int):
    for root in MATCH_ROOTS:
        d = root / folder_name
        if not d.is_dir():
            continue
        for f in d.glob(f"{folder_name}-R*.rec"):
            data = f.read_bytes()
            r = ByteReader(data)
            read_header_magic(r)
            h = read_header(r)
            if h.round_number == round_number:
                return f
    return None


def find_player_slots(stream: bytes, leak_hex: str):
    leak_bytes = int(leak_hex, 16).to_bytes(8, "little")
    idx = stream.find(leak_bytes)
    if idx == -1:
        return None
    window = stream[idx:idx + 600]
    out = {}
    for off in range(0, len(window) - 16):
        gid = int.from_bytes(window[off:off + 8], "little")
        aux = int.from_bytes(window[off + 8:off + 12], "little")
        if off > 0 and aux == MELEE_AUX:
            break  # entered the next player's block - stop here
        if off == 0 and aux == MELEE_AUX:
            out["melee"] = gid
        elif aux == PRIMARY_AUX:
            out["primary"] = gid
        elif aux == SECONDARY_AUX:
            out["secondary"] = gid
        elif aux == OPERATOR_GADGET_AUX:
            out["operator_gadget"] = gid
        elif aux == SECONDARY_GADGET_AUX:
            out["secondary_gadget"] = gid
        elif aux == REINFORCEMENT_AUX:
            out["reinforcement"] = True
    return out


def split_gadget_list(gadgets: list[str], primary_name, secondary_name):
    remaining = list(gadgets)
    for name in (primary_name, secondary_name):
        if name in remaining:
            remaining.remove(name)
    hex_leaks = [g for g in remaining if g.startswith("0x")]
    melee_hex = hex_leaks[0] if hex_leaks else None
    if melee_hex:
        remaining.remove(melee_hex)
    has_reinforcement = "REINFORCEMENT" in remaining
    if has_reinforcement:
        remaining.remove("REINFORCEMENT")
    return remaining, has_reinforcement, melee_hex


def main():
    manifest = json.load(open(GT_ROOT / "manifest.json"))
    derived_gadget = defaultdict(set)  # gameid -> {names seen}
    melee_gid_to_ops = defaultdict(set)  # melee gameid -> {operators seen with it}
    reinforcement_mismatches = 0
    slot_count_mismatches = 0
    total_players = 0
    unlocatable = 0

    for uuid, folder in manifest["matches"].items():
        round_files = sorted((GT_ROOT / uuid).glob("round-*.json"))
        for rf in round_files:
            d = json.load(open(rf))
            round_number = d["header"]["roundNumber"]
            rec_path = find_rec(folder, round_number)
            if rec_path is None:
                continue
            data = rec_path.read_bytes()
            r = ByteReader(data)
            read_header_magic(r)
            read_header(r)
            stream, _ = decompress_stream(data, r.offset)

            for l in d["loadouts"]:
                total_players += 1
                gadgets = l.get("gadgets") or []
                leaks = [g for g in gadgets if g.startswith("0x")]
                if not leaks:
                    unlocatable += 1
                    continue
                slots = find_player_slots(stream, leaks[0])
                if not slots:
                    unlocatable += 1
                    continue

                leading, has_reinforcement, melee_hex = split_gadget_list(
                    gadgets, l.get("primaryWeapon"), l.get("secondaryWeapon"))

                if has_reinforcement != slots.get("reinforcement", False):
                    reinforcement_mismatches += 1

                if "melee" in slots:
                    melee_gid_to_ops[slots["melee"]].add(l.get("operatorName"))

                if len(leading) == 2 and "operator_gadget" in slots and "secondary_gadget" in slots:
                    # A leading name can itself be a raw-hex leak when
                    # r6data fails to resolve THAT gadget slot too (not
                    # just melee) - never treat hex as a name.
                    if not leading[0].startswith("0x"):
                        derived_gadget[slots["operator_gadget"]].add(leading[0])
                    if not leading[1].startswith("0x"):
                        derived_gadget[slots["secondary_gadget"]].add(leading[1])
                elif len(leading) > 0:
                    slot_count_mismatches += 1

    print(f"total players scanned: {total_players}, unlocatable: {unlocatable}")
    print(f"reinforcement presence mismatches: {reinforcement_mismatches}")
    print(f"slot/name count mismatches (skipped): {slot_count_mismatches}")

    inconsistent = {g: n for g, n in derived_gadget.items() if len(n) > 1}
    print(f"\n=== gadget table: {len(derived_gadget)} distinct GameIDs, "
          f"{len(inconsistent)} inconsistent ===")
    for g, n in inconsistent.items():
        print(f"  {g:#012x}: {n}")

    clean = {hex(g): next(iter(n)) for g, n in derived_gadget.items() if len(n) == 1}
    out_path = Path("tools/research/derived_gadget_names.json")
    out_path.write_text(json.dumps(clean, indent=2, sort_keys=True))
    print(f"Saved {len(clean)} clean gadget entries to {out_path}")

    # Melee: r6data never resolves this slot (always raw hex), so there's no
    # name signal to correlate against here - only operator attribution.
    # Real names must come from an independent source (public game facts).
    # Check for the one thing that WOULD break a per-operator name table
    # even with GameID variety (skins): the same melee GameID must never be
    # shared across two DIFFERENT operators.
    cross_operator = {g: ops for g, ops in melee_gid_to_ops.items() if len(ops) > 1}
    print(f"\n=== melee: {len(melee_gid_to_ops)} distinct GameIDs across all operators ===")
    print(f"GameIDs shared across >1 operator (would break per-operator naming): "
          f"{len(cross_operator)}")
    for g, ops in list(cross_operator.items())[:10]:
        print(f"  {g:#012x}: {ops}")

    # distinct GameID count per operator (skin-variant evidence)
    op_to_gids = defaultdict(set)
    for g, ops in melee_gid_to_ops.items():
        for op in ops:
            op_to_gids[op].add(g)
    variety = sorted(((len(gids), op) for op, gids in op_to_gids.items()), reverse=True)
    print(f"\noperators with the most distinct melee GameIDs (skin-variant evidence):")
    for n, op in variety[:10]:
        print(f"  {op}: {n} distinct GameIDs")

    melee_path = Path("tools/research/derived_melee_gameids_by_operator.json")
    melee_path.write_text(json.dumps(
        {op: sorted(hex(g) for g in gids) for op, gids in op_to_gids.items()},
        indent=2, sort_keys=True))
    print(f"Saved operator->[melee GameIDs] map to {melee_path}")


if __name__ == "__main__":
    sys.exit(main())
