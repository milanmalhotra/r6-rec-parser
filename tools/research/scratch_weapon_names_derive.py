"""Scratch: independently derive a GameID->weapon-name table by correlating
our own file-derived loadout-block GameIDs against r6data's own name
strings across the full GT corpus - no data taken from any literature
source. Not committed as product code.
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


def find_rec(folder_name: str, round_number: int):
    # Loadouts (weapon/operator) can change between rounds, so each round's
    # loadout data must be matched against ITS OWN .rec file via the file's
    # own header round_number - NOT assumed static across the match.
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


MELEE_AUX = 0x651A966E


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
        if aux == PRIMARY_AUX:
            out["primary"] = gid
        elif aux == SECONDARY_AUX:
            out["secondary"] = gid
    return out


def main():
    manifest = json.load(open(GT_ROOT / "manifest.json"))
    derived = defaultdict(set)  # gameid -> {names seen}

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
                leaks = [g for g in l["gadgets"] if g.startswith("0x")]
                if not leaks:
                    continue
                slots = find_player_slots(stream, leaks[0])
                if not slots:
                    continue
                for slotname, gt_key in (("primary", "primaryWeapon"), ("secondary", "secondaryWeapon")):
                    gid = slots.get(slotname)
                    gt_name = l.get(gt_key)
                    if gid is not None and gt_name and not gt_name.startswith("0x"):
                        derived[gid].add(gt_name)

    inconsistent = {g: n for g, n in derived.items() if len(n) > 1}
    print(f"{len(derived)} distinct GameIDs derived, {len(inconsistent)} inconsistent")
    for g, n in inconsistent.items():
        print(f"  {g:#012x}: {n}")

    print(f"\nSample of derived table ({min(20, len(derived))} entries):")
    for g, n in list(derived.items())[:20]:
        print(f"  {g:#012x}: {next(iter(n))}")

    # Save the clean (consistent) subset
    clean = {hex(g): next(iter(n)) for g, n in derived.items() if len(n) == 1}
    out_path = Path("tools/research/derived_weapon_names.json")
    out_path.write_text(json.dumps(clean, indent=2, sort_keys=True))
    print(f"\nSaved {len(clean)} clean entries to {out_path}")


if __name__ == "__main__":
    sys.exit(main())
