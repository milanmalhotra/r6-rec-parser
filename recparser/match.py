from pathlib import Path

from . import PARSER_VERSION
from .round import parse_round, read_header_only


def parse_match(folder: str | Path, strict: bool = True,
                sample_hz: float | None = None) -> dict:
    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError(f"not a match folder: {folder}")
    rec_files = sorted(folder.glob("*.rec"))
    if not rec_files:
        raise ValueError(f"no .rec files in {folder}")
    ids_by_username: dict[str, set[int]] = {}
    for f in rec_files:
        try:
            header = read_header_only(f)
        except Exception:
            continue   # pre-pass is an optimization input, never fatal here
        for p in header.players:
            if p.id:
                ids_by_username.setdefault(p.username, set()).add(p.id)
    # An id listed for multiple usernames (the anonymized-placeholder pattern,
    # findings s6) is not a per-player needle: it could bind a pawn to the
    # wrong player with confidence, and attribute_pawns' duplicate net only
    # catches an id claimed by >=2 pawns, not this cross-username shape.
    id_owner_counts: dict[int, int] = {}
    for ids in ids_by_username.values():
        for i in ids:
            id_owner_counts[i] = id_owner_counts.get(i, 0) + 1
    shared_ids = {i for i, count in id_owner_counts.items() if count > 1}
    for ids in ids_by_username.values():
        ids -= shared_ids
    rounds: list[dict] = []
    for f in rec_files:
        try:
            rounds.append(parse_round(f, strict=strict, sample_hz=sample_hz,
                                      extra_ids_by_username=ids_by_username))
        except Exception as e:
            if strict:
                raise
            rounds.append({"error": str(e), "file": f.name})
    match_id = next((r.get("matchID") for r in rounds if "matchID" in r), "")
    return {"parserVersion": PARSER_VERSION, "matchID": match_id, "rounds": rounds}
