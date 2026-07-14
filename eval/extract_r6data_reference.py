"""One-shot extraction of r6data ground truth for phase 2.

Reads the 14 replay_matches.raw_response rows from the Siege Coach Postgres DB
(read-only), slims each round to the fields phase 2 scores against, aligns
DB match UUIDs to local .rec folders via the .rec header's own matchID, and
writes eval/reference-r6data/<uuid>/round-NN.json + manifest.json (committed).

MUST run under the Siege Coach venv (it has psycopg2; also Python 3.14):
  & "C:\\Users\\mnm04\\Desktop\\Siege Coach\\venv\\Scripts\\python.exe" eval\\extract_r6data_reference.py
"""
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from recparser.container import read_header_magic  # noqa: E402
from recparser.header import read_header  # noqa: E402
from recparser.stream import ByteReader  # noqa: E402

SIEGE_COACH_ENV = Path(r"C:\Users\mnm04\Desktop\Siege Coach\.env")
KEEP_ANALYSIS = ("hits", "shots", "shotDamages", "weapons", "loadouts",
                 "equipmentSwitches", "players")
PLAYER_IDENTITY_FIELDS = ("playerIndex", "username", "operator", "teamIndex", "isAttacker")
KNOWN_BAD_FIELDS = ["shotX", "shotY", "shotZ", "x", "y", "z"]


def slim_round(round_obj: dict) -> dict:
    """Scored arrays + alignment header only; drops positions and player frames."""
    analysis = round_obj.get("analysis") or {}
    slim = {k: (analysis.get(k) or []) for k in KEEP_ANALYSIS}
    slim["players"] = [{f: p.get(f) for f in PLAYER_IDENTITY_FIELDS}
                       for p in slim["players"]]
    header = round_obj.get("header") or {}
    slim["header"] = {
        "matchID": header.get("matchID"),
        "map": (header.get("map") or {}).get("name"),
        "roundNumber": header.get("roundNumber"),
    }
    return slim


def read_database_url(env_path: Path) -> str:
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("DATABASE_URL="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise KeyError(f"DATABASE_URL not found in {env_path}")


def folder_match_id(folder: Path) -> str:
    """Header-only parse of the first .rec — no zstd walk, so it's fast."""
    data = sorted(folder.glob("*.rec"))[0].read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    return read_header(r).match_id


def main() -> int:
    import psycopg2  # deliberately inside main: tests import this module without it

    roots = json.loads((REPO / "eval" / "roots.local.json").read_text())["roots"]
    uuid_to_folder: dict[str, str] = {}
    for root in roots:
        for f in sorted(Path(root).glob("Match-*")):
            if f.is_dir() and list(f.glob("*.rec")):
                uuid_to_folder[folder_match_id(f)] = f.name

    conn = psycopg2.connect(read_database_url(SIEGE_COACH_ENV))
    cur = conn.cursor()
    cur.execute("SELECT match_id, raw_response FROM replay_matches "
                "WHERE raw_response IS NOT NULL ORDER BY match_id")
    rows = cur.fetchall()
    conn.close()

    out_dir = REPO / "eval" / "reference-r6data"
    manifest: dict = {"knownBadFields": KNOWN_BAD_FIELDS, "matches": {}}
    written = 0
    for match_id, response in rows:
        if isinstance(response, str):
            response = json.loads(response)
        if match_id not in uuid_to_folder:
            print(f"WARN: no local folder for {match_id} — skipped")
            continue
        rounds = response.get("rounds", [])
        rec_count = len(list((_find_root(roots, uuid_to_folder[match_id])).glob("*.rec")))
        if rec_count != len(rounds):
            print(f"WARN: {match_id}: {rec_count} .rec files vs "
                  f"{len(rounds)} r6data rounds — check alignment")
        match_dir = out_dir / match_id
        match_dir.mkdir(parents=True, exist_ok=True)
        for i, round_obj in enumerate(rounds):
            n = round_obj.get("header", {}).get("roundNumber", i)
            (match_dir / f"round-{n:02d}.json").write_text(
                json.dumps(slim_round(round_obj), indent=1), encoding="utf-8")
            written += 1
        manifest["matches"][match_id] = uuid_to_folder[match_id]
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"{len(manifest['matches'])} matches, {written} rounds -> {out_dir}")
    return 0


def _find_root(roots: list[str], folder_name: str) -> Path:
    for root in roots:
        p = Path(root) / folder_name
        if p.is_dir():
            return p
    raise FileNotFoundError(folder_name)


if __name__ == "__main__":
    sys.exit(main())
