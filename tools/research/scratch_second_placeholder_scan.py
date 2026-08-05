"""Scratch: corpus-wide scan for loadout-attribution leftover cases (2nd
placeholder-operator-id investigation, 2026-08-04 session). For every round
in every locally-available match, decode raw loadouts + header players,
replicate derive_loadout_attribution's deterministic single-match pass
(without the Solid Snake / Sentry-Striker special cases), and report any
leftover (unmatched player, unmatched loadout) pairs: header operator
id/name vs the leftover loadout's actual exclusive-gadget name. Not
committed as product code.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from recparser.container import decompress_stream, read_header_magic
from recparser.header import read_header
from recparser.ids import OPERATORS
from recparser.operator_gadget_ids import OPERATOR_GADGET_IDS
from recparser.round import PATTERNS
from recparser.scan import scan
from recparser.combat import CombatState
from recparser.events import RoundState
from recparser.stream import ByteReader

ROOTS = json.loads(Path("eval/roots.local.json").read_text())["roots"]


def parse_round_raw(path):
    data = Path(path).read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    header = read_header(r)
    stream, _ = decompress_stream(data, r.offset)
    hits = scan(stream, [sig for _, sig, _ in PATTERNS])
    st = RoundState(header=header)
    st.combat = CombatState()
    for h in hits:
        _, _, listener = PATTERNS[h.pattern_index]
        try:
            listener(ByteReader(stream, h.offset), st)
        except Exception:
            pass
    return header, st.combat.loadouts


def main():
    leftovers = []
    match_dirs = []
    for root in ROOTS:
        p = Path(root)
        if not p.is_dir():
            continue
        for d in sorted(p.iterdir()):
            if d.is_dir() and list(d.glob("*-R*.rec")):
                match_dirs.append(d)

    print(f"scanning {len(match_dirs)} matches", flush=True)
    for mi, matchdir in enumerate(match_dirs):
        for recfile in sorted(matchdir.glob("*-R*.rec")):
            try:
                header, loadouts = parse_round_raw(recfile)
            except Exception as e:
                continue
            players = header.players
            unmatched_loadouts = list(loadouts)
            unmatched_idxs = list(range(len(players)))
            for i in list(unmatched_idxs):
                expected_gid = OPERATOR_GADGET_IDS.get(players[i].operator)
                if expected_gid is None:
                    continue
                matches = [lo for lo in unmatched_loadouts
                          if lo.operator_gadget_gid == expected_gid]
                if len(matches) != 1:
                    continue
                lo = matches[0]
                unmatched_loadouts.remove(lo)
                unmatched_idxs.remove(i)
            if unmatched_idxs:
                entry = {
                    "match": matchdir.name,
                    "rec": recfile.name,
                    "unmatched_players": [
                        {"username": players[i].username,
                         "operator_id": players[i].operator,
                         "operator_name": OPERATORS.get(players[i].operator)}
                        for i in unmatched_idxs
                    ],
                    "leftover_loadouts": [
                        {"operator_gadget": lo.operator_gadget,
                         "operator_gadget_gid": lo.operator_gadget_gid,
                         "primary": lo.primary_weapon,
                         "secondary": lo.secondary_weapon}
                        for lo in unmatched_loadouts
                    ],
                }
                leftovers.append(entry)
        print(f"  [{mi+1}/{len(match_dirs)}] {matchdir.name} done, "
              f"{len(leftovers)} leftover-rounds so far", flush=True)

    out_path = Path("tools/research/second_placeholder_scan_results.json")
    out_path.write_text(json.dumps(leftovers, indent=2))
    print(f"wrote {len(leftovers)} leftover-round entries to {out_path}")


if __name__ == "__main__":
    sys.exit(main())
