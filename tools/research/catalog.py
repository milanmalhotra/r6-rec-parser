"""Look up static Rainbow Six game facts in the Siege Coach catalog database.

Answers the questions this project keeps guessing at: is that an operator,
how big is that magazine, which operators carry that weapon or gadget, is
that a real map. Reads the sibling Siege Coach project's Postgres catalog,
scraped from Ubisoft's public pages and r6data's catalog endpoints.

Authoritative for static game facts only. Ground truth about match events
stays with controlled recordings (see CLAUDE.md); a catalog fact that
disagrees with parser output is a question to investigate, not a verdict.

Read-only is enforced by Postgres, not by inspecting the SQL: the connection
applies Siege Coach's AGENT_CONN_OPTIONS (read-only transaction mode plus a
statement timeout) before the first query runs. It does not use that project's
get_agent_conn(), whose SELECT-only role is granted only on the tables its RAG
layer documents and so cannot read operator_gadgets or operator_abilities.

psycopg2 lives only in that project's venv, which keeps this repo's
zero-dependency rule intact:

  "C:/Users/mnm04/Desktop/Siege Coach/venv/Scripts/python" tools/research/catalog.py weapon R4-C

Subcommands: weapon, operator, gadget, map, sql. Names match loosely and
case-insensitively, so `operator ash` and `weapon r4` both work.
"""
import argparse
import os
import sys
from pathlib import Path

SIEGE_COACH_ROOT = Path(
    os.getenv("SIEGE_COACH_ROOT", r"C:\Users\mnm04\Desktop\Siege Coach")
)


def _load_env() -> None:
    """Populate AGENT_DATABASE_URL/DATABASE_URL from Siege Coach's .env.

    Existing environment values win, matching how the app resolves them.
    """
    env_file = SIEGE_COACH_ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _connect():
    if not SIEGE_COACH_ROOT.is_dir():
        sys.exit(
            f"Siege Coach not found at {SIEGE_COACH_ROOT}. "
            "Set SIEGE_COACH_ROOT to its path."
        )
    sys.path.insert(0, str(SIEGE_COACH_ROOT))
    _load_env()
    try:
        import psycopg2

        # Imported for its module-level DECIMAL -> float type registration.
        from siege_coach_backend.data.connection import AGENT_CONN_OPTIONS
    except ImportError as exc:
        interpreter = SIEGE_COACH_ROOT / "venv" / "Scripts" / "python"
        sys.exit(
            f"Cannot import Siege Coach's connection helper ({exc}). Run this "
            f'script with Siege Coach\'s interpreter: "{interpreter}"'
        )
    url = os.getenv("DATABASE_URL", "postgresql://localhost/siege_coach")
    try:
        return psycopg2.connect(url, options=AGENT_CONN_OPTIONS)
    except Exception as exc:
        sys.exit(
            f"Siege Coach's Postgres is not reachable ({exc}). Start Siege "
            "Coach so its embedded server comes up, then retry. There is no "
            "offline fallback on purpose: a stale answer is worse than none."
        )


def _query(conn, sql: str, params: tuple = ()) -> tuple[list[str], list[tuple]]:
    with conn.cursor() as cur:
        cur.execute(sql, params)
        if cur.description is None:
            return [], []
        return [c.name for c in cur.description], cur.fetchall()


def _print_table(headers: list[str], rows: list[tuple]) -> None:
    if not rows:
        print("  (none)")
        return
    cells = [[("" if v is None else str(v)) for v in row] for row in rows]
    widths = [
        max([len(h)] + [len(c[i]) for c in cells]) for i, h in enumerate(headers)
    ]
    print("  " + "  ".join(h.ljust(widths[i]) for i, h in enumerate(headers)))
    print("  " + "  ".join("-" * w for w in widths))
    for row in cells:
        print("  " + "  ".join(row[i].ljust(widths[i]) for i in range(len(headers))))


def _section(title: str, headers: list[str], rows: list[tuple]) -> None:
    print(f"\n{title}")
    _print_table(headers, rows)


def _like(name: str) -> str:
    return f"%{name}%"


def cmd_weapon(conn, name: str) -> int:
    headers, rows = _query(
        conn,
        "select name, type, ammo as magazine, max_ammo, damage, fire_rate, "
        "difficulty from weapons where name ilike %s order by name",
        (_like(name),),
    )
    if not rows:
        print(f"No weapon matching '{name}'.")
        return 1
    _section(f"weapons matching '{name}'", headers, rows)
    _section(
        "carried by",
        *_query(
            conn,
            "select w.name as weapon, o.name as operator, o.side from weapons w "
            "join operator_weapons ow on ow.weapon_id = w.id "
            "join operators o on o.id = ow.operator_id "
            "where w.name ilike %s order by w.name, o.name",
            (_like(name),),
        ),
    )
    return 0


def cmd_operator(conn, name: str) -> int:
    headers, rows = _query(
        conn,
        "select id, name, side, season_introduced, health, speed, unit, roles "
        "from operators where name ilike %s or safename ilike %s order by name",
        (_like(name), _like(name)),
    )
    if not rows:
        print(f"No operator matching '{name}'.")
        return 1
    _section(f"operators matching '{name}'", headers[1:], [r[1:] for r in rows])
    ids = tuple(r[0] for r in rows)
    _section(
        "weapons",
        *_query(
            conn,
            "select o.name as operator, w.name as weapon, w.type, "
            "w.ammo as magazine from operators o "
            "join operator_weapons ow on ow.operator_id = o.id "
            "join weapons w on w.id = ow.weapon_id "
            "where o.id in %s order by o.name, w.type, w.name",
            (ids,),
        ),
    )
    _section(
        "unique ability",
        *_query(
            conn,
            "select o.name as operator, a.ability_name from operators o "
            "join operator_abilities a on a.operator_id = o.id "
            "where o.id in %s order by o.name",
            (ids,),
        ),
    )
    _section(
        "gadgets and ability items",
        *_query(
            conn,
            "select o.name as operator, g.gadget_name from operators o "
            "join operator_gadgets g on g.operator_id = o.id "
            "where o.id in %s order by o.name, g.gadget_name",
            (ids,),
        ),
    )
    return 0


def cmd_gadget(conn, name: str) -> int:
    headers, rows = _query(
        conn,
        "select g.gadget_name, o.name as operator, o.side from operator_gadgets g "
        "join operators o on o.id = g.operator_id "
        "where g.gadget_name ilike %s order by g.gadget_name, o.name",
        (_like(name),),
    )
    if not rows:
        print(f"No gadget or ability item matching '{name}'.")
        return 1
    _section(f"carriers of items matching '{name}'", headers, rows)
    return 0


def cmd_map(conn, name: str) -> int:
    headers, rows = _query(
        conn,
        "select name, safename, location, release_date, playlists, map_reworked "
        "from maps where name ilike %s or safename ilike %s order by name",
        (_like(name), _like(name)),
    )
    if not rows:
        print(f"No map matching '{name}'.")
        return 1
    _section(f"maps matching '{name}'", headers, rows)
    return 0


def cmd_sql(conn, statement: str) -> int:
    # No string check that the statement is a SELECT. AGENT_CONN_OPTIONS opens
    # the session read-only, so Postgres rejects a write itself; a prefix check
    # would add a bypassable second answer to a settled question.
    headers, rows = _query(conn, statement)
    _print_table(headers, rows)
    print(f"\n  {len(rows)} row(s)")
    return 0


COMMANDS = {
    "weapon": (cmd_weapon, "weapon name or fragment"),
    "operator": (cmd_operator, "operator name or fragment"),
    "gadget": (cmd_gadget, "gadget or ability item name or fragment"),
    "map": (cmd_map, "map name or fragment"),
    "sql": (cmd_sql, "a read-only SQL statement"),
}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name, (_, help_text) in COMMANDS.items():
        sub = subparsers.add_parser(name, help=help_text)
        sub.add_argument("value", help=help_text)
    args = parser.parse_args(argv)

    # Tubarão, Capitão, Nøkk and Jäger mangle under the console's default
    # codepage on Windows.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    conn = _connect()
    try:
        return COMMANDS[args.command][0](conn, args.value)
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
