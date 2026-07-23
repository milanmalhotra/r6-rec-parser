"""Diagnostic for issue #12 item 3 (survivor-ambiguity): for every round's
leftover *unbound* roster entries, check whether they split across both
teams (team_index) or collide within a single team. header.team_index is
already decoded (no new record type needed) - this only asks how much of
the ambiguity a team-side split could resolve if we could infer a pawn's
team from its trace. Read-only; does not modify attribute_pawns. Prints
counts, does not write files.

Usage: venv\\Scripts\\python tools\\research\\scratch_issue12_3_diag.py
"""
import json
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))

import recparser.positions as positions_mod  # noqa: E402
from recparser.match import parse_match  # noqa: E402

_orig_attribute = positions_mod.attribute_pawns
calls = []


def _wrapped_attribute(stream, header, pawns, strict, errors, **kwargs):
    result = _orig_attribute(stream, header, pawns, strict, errors, **kwargs)
    calls.append({
        "header": header,
        "pawns": list(pawns),
        "result": dict(result),
    })
    return result


positions_mod.attribute_pawns = _wrapped_attribute


def main() -> int:
    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    folders = sorted(
        {f for root in roots for f in Path(root).glob("Match-*") if f.is_dir()},
        key=lambda f: f.name)
    print(f"{len(folders)} match folders")

    for folder in folders:
        try:
            parse_match(folder, strict=False)
        except Exception as e:
            print(f"  {folder.name}: match parse failed: {e}")

    print(f"\n{len(calls)} rounds captured with position attribution\n")

    rounds_with_ambiguity = 0
    ambiguity_sizes = Counter()
    cross_team_resolvable = 0  # every unbound player differs from every other by team
    same_team_collisions = 0   # rounds with >=2 unbound players sharing a team_index
    unbound_pawn_vs_player_mismatch = 0  # unbound pawns != unbound players (sanity)

    for c in calls:
        header = c["header"]
        n_players = len(header.players)
        bound_idxs = {idx for idx, _how in c["result"].values()}
        unbound_idxs = [i for i in range(n_players) if i not in bound_idxs]
        n_unbound_pawns = len(c["pawns"]) - len(c["result"])
        if len(unbound_idxs) != n_unbound_pawns:
            unbound_pawn_vs_player_mismatch += 1
        if len(unbound_idxs) < 2:
            continue
        rounds_with_ambiguity += 1
        ambiguity_sizes[len(unbound_idxs)] += 1
        teams = [header.players[i].team_index for i in unbound_idxs]
        team_counts = Counter(teams)
        if max(team_counts.values()) == 1:
            cross_team_resolvable += 1
        else:
            same_team_collisions += 1

    print("=== #12.3 survivor-ambiguity: team-split diagnostic ===")
    print(f"rounds with >=2 unbound roster entries (ambiguity present): "
          f"{rounds_with_ambiguity}")
    print(f"  distribution of ambiguity-group size: {dict(sorted(ambiguity_sizes.items()))}")
    print(f"  fully resolvable by team-side alone (no two unbound players "
          f"share a team): {cross_team_resolvable}")
    print(f"  still collide within a single team even with team-side known: "
          f"{same_team_collisions}")
    print(f"  sanity: rounds where unbound-pawn-count != unbound-player-count: "
          f"{unbound_pawn_vs_player_mismatch}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
