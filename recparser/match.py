from pathlib import Path

from . import PARSER_VERSION
from .round import parse_round


def parse_match(folder: str | Path, strict: bool = True,
                sample_hz: float | None = None) -> dict:
    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError(f"not a match folder: {folder}")
    rec_files = sorted(folder.glob("*.rec"))
    if not rec_files:
        raise ValueError(f"no .rec files in {folder}")
    rounds: list[dict] = []
    for f in rec_files:
        try:
            rounds.append(parse_round(f, strict=strict, sample_hz=sample_hz))
        except Exception as e:
            if strict:
                raise
            rounds.append({"error": str(e), "file": f.name})
    match_id = next((r.get("matchID") for r in rounds if "matchID" in r), "")
    return {"parserVersion": PARSER_VERSION, "matchID": match_id, "rounds": rounds}
