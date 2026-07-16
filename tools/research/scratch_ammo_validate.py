"""Scratch: broad validation of the ammo-decrement shot-count mechanism
across many rounds, using only the magazine-size-uniqueness attribution
(no block->player mapping needed). Reports aggregate error stats, not just
anecdotal single-round examples. Not committed as product code.
"""
import json
import sys
from pathlib import Path
from collections import Counter, defaultdict

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.scan import scan
from recparser.stream import ByteReader
from tools.research.scratch_ammo_shots import parse_tlv_chain

AMMO_SIG = bytes.fromhex("77ca96de")
CURMAG = 0x29C80A40
LOADED = 0x3E6D5B6D

GT_ROOT = Path("eval/reference-r6data")
MATCH_ROOTS = [
    Path(r"C:\Users\mnm04\Desktop\Saved GT Matches"),
    Path(r"C:\Users\mnm04\Desktop\Siege Coach\Saved Border Match"),
]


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


def per_weapon_shot_counts(rec_path: Path):
    data = rec_path.read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    hits = scan(stream, [AMMO_SIG])

    by_weapon = defaultdict(list)
    for h in hits:
        marker_start = h.offset - 4
        eid_off = marker_start - 8
        if eid_off < 0:
            continue
        if stream[marker_start - 4:marker_start] != b"\x00\x00\x00\x00":
            continue
        weapon_eid = int.from_bytes(stream[eid_off:eid_off + 4], "little")
        entries = parse_tlv_chain(stream, h.offset)
        by_weapon[weapon_eid].append(entries)

    out = {}
    for eid, seq in by_weapon.items():
        loaded_vals = [v for entries in seq for h_, t_, v_ in entries if h_ == LOADED for v in [v_]]
        curmag_vals = [v for entries in seq for h_, t_, v_ in entries if h_ == CURMAG for v in [v_]]
        if not loaded_vals:
            continue
        magsize = Counter(loaded_vals).most_common(1)[0][0]
        shots = 0
        prev = None
        for v in curmag_vals:
            if prev is not None and v < prev and (prev - v) <= 10:
                shots += prev - v
            prev = v
        out[eid] = (magsize, shots)
    return out


def main():
    manifest = json.load(open(GT_ROOT / "manifest.json"))
    errors = []
    exact = 0
    within2 = 0
    n = 0
    skipped_rounds = 0
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 8

    for uuid, folder in list(manifest["matches"].items())[:limit]:
        round_files = sorted((GT_ROOT / uuid).glob("round-*.json"))
        for rf in round_files:
            d = json.load(open(rf))
            round_number = d["header"]["roundNumber"]
            rec_path = find_rec(folder, round_number)
            if rec_path is None:
                skipped_rounds += 1
                continue

            players = {p["playerIndex"]: p.get("username") for p in d["players"]}
            gt_per_player = Counter(s["playerIndex"] for s in d["shots"])
            gt_slots_by_player = defaultdict(list)  # pidx -> [magsize, ...]
            for w in d["weapons"]:
                pidx = w["playerIndex"]
                for slotname in ("primary", "secondary"):
                    slot = w.get(slotname)
                    if slot and slot.get("magazineSize"):
                        gt_slots_by_player[pidx].append(slot["magazineSize"])
            magsize_counts = Counter(m for slots in gt_slots_by_player.values() for m in slots)

            weapon_counts = per_weapon_shot_counts(rec_path)
            # Sum ALL weapon EIDs sharing a given magazine size before comparing -
            # a player's real weapon can appear as >1 session-scoped EID within a
            # round (e.g. a near-zero-activity duplicate registration alongside
            # the one that captures the real firing), so per-EID comparison
            # double-counts one player's weapon as multiple samples.
            shots_by_magsize = defaultdict(int)
            for eid, (magsize, shots) in weapon_counts.items():
                shots_by_magsize[magsize] += shots

            # A player's r6data shot total covers ALL their weapon slots combined
            # (shots[].playerIndex doesn't distinguish primary/secondary), so only
            # compare when EVERY one of a player's real slots has a magazine size
            # unique in this round - then sum ours across those slots too.
            for pidx, magsizes in gt_slots_by_player.items():
                if any(magsize_counts[m] != 1 for m in magsizes):
                    continue  # at least one slot ambiguous, skip this player
                shots = sum(shots_by_magsize.get(m, 0) for m in magsizes)
                gt_count = gt_per_player.get(pidx, 0)
                err = shots - gt_count
                errors.append(err)
                n += 1
                if err == 0:
                    exact += 1
                if abs(err) <= 2:
                    within2 += 1
                uname = players.get(pidx)
                print(f"{folder} R{round_number}: {uname:20s} ours={shots:4d} gt={gt_count:4d} err={err:+4d}")

    print(f"\n--- Aggregate over {n} uniquely-attributed weapon-round samples "
          f"({skipped_rounds} rounds skipped, no matching .rec found) ---")
    if n:
        mean_abs_err = sum(abs(e) for e in errors) / n
        print(f"exact matches: {exact}/{n} ({100*exact/n:.1f}%)")
        print(f"within ±2: {within2}/{n} ({100*within2/n:.1f}%)")
        print(f"mean absolute error: {mean_abs_err:.2f}")
        print(f"error distribution: {sorted(Counter(errors).items())}")


if __name__ == "__main__":
    sys.exit(main())
