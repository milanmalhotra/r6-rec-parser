"""Header property decode. Faithful port of header.go readHeader/readHeaderString.

Two load-bearing quirks verified against a real Y11S2 file:
- Unknown keys inside an open player block fall through to the GLOBAL props
  map. teamscore0/1 can arrive mid-player-block; without the fallthrough the
  loop never sees 'teamscore1' and runs off the end of the header.
- A player block still open when the loop ends is DROPPED. The event stream's
  player records (events.read_player) are the authoritative player list.
"""
from dataclasses import dataclass, field
from datetime import datetime

from .errors import InvalidRecFile, UnsupportedVersion
from .ids import MIN_SUPPORTED_CODE
from .stream import ByteReader

_SEP = b"\x00" * 7
_PLAYER_KEYS = {
    "playerid", "playername", "team", "heroname", "alliance",
    "roleimage", "rolename", "roleportrait",
}


@dataclass
class Team:
    name: str = ""
    starting_score: int = 0
    score: int = 0
    won: bool = False
    win_condition: str = ""
    role: str = ""


@dataclass
class HeaderPlayer:
    id: int = 0
    profile_id: str = ""
    username: str = ""
    team_index: int = 0
    operator: int = 0
    hero_name: int = 0
    alliance: int = 0
    role_image: int = 0
    role_name: str = ""
    role_portrait: int = 0
    spawn: str = ""
    dissect_id: bytes = b""
    ui_id: int = 0


@dataclass
class Header:
    game_version: str = ""
    code_version: int = 0
    timestamp: datetime | None = None
    match_type: int = 0
    map_id: int = 0
    site: str = ""
    recording_player_id: int = 0
    recording_profile_id: str = ""
    additional_tags: str = ""
    game_mode: int = 0
    rounds_per_match: int = 0
    rounds_per_match_overtime: int = 0
    round_number: int = 0
    overtime_round_number: int = 0
    teams: list[Team] = field(default_factory=lambda: [Team(), Team()])
    players: list[HeaderPlayer] = field(default_factory=list)
    gm_settings: list[int] = field(default_factory=list)
    playlist_category: int = 0
    match_id: str = ""


def read_header_string(r: ByteReader) -> str:
    size = r.uint8()
    if r.bytes(7) != _SEP:
        raise InvalidRecFile(f"invalid header string separator at offset {r.offset}")
    return r.bytes(size).decode("utf-8", errors="replace")


_PLAYER_INT_FIELDS = {
    "playerid": "id", "team": "team_index", "heroname": "hero_name",
    "alliance": "alliance", "roleimage": "role_image", "roleportrait": "role_portrait",
}


def read_header(r: ByteReader) -> Header:
    props: dict[str, str] = {}
    gm_settings: list[int] = []
    players: list[HeaderPlayer] = []
    current: HeaderPlayer | None = None

    while "teamscore1" not in props:
        k = read_header_string(r)
        v = read_header_string(r)
        if k == "playerid":
            if current is not None:
                players.append(current)
            current = HeaderPlayer()
        if k in ("playlistcategory", "id") and current is not None:
            players.append(current)
            current = None
        if current is None:
            if k == "gmsetting":
                gm_settings.append(int(v))
            else:
                props[k] = v
        else:
            if k in _PLAYER_INT_FIELDS:
                setattr(current, _PLAYER_INT_FIELDS[k], int(v))
            elif k == "playername":
                current.username = v
            elif k == "rolename":
                current.role_name = v
            else:
                props[k] = v  # fallthrough - terminates the loop (see docstring)

    h = Header(players=players, gm_settings=gm_settings)
    h.game_version = props["version"]
    h.code_version = int(props["code"])
    if h.code_version < MIN_SUPPORTED_CODE:
        raise UnsupportedVersion(
            f"codeVersion {h.code_version} < {MIN_SUPPORTED_CODE} (Y9S4); not supported"
        )
    h.timestamp = datetime.strptime(props["datetime"], "%Y-%m-%d-%H-%M-%S")
    h.match_type = int(props["matchtype"])
    h.map_id = int(props["worldid"])
    h.recording_player_id = int(props["recordingplayerid"])
    h.recording_profile_id = props.get("recordingprofileid", "")
    h.additional_tags = props.get("additionaltags", "")
    h.game_mode = int(props["gamemodeid"])
    h.rounds_per_match = int(props["roundspermatch"])
    h.rounds_per_match_overtime = int(props["roundspermatchovertime"])
    h.round_number = int(props["roundnumber"])
    h.overtime_round_number = int(props["overtimeroundnumber"])
    h.teams[0].name = props.get("teamname0", "")
    h.teams[1].name = props.get("teamname1", "")
    if props.get("playlistcategory"):
        try:
            h.playlist_category = int(props["playlistcategory"])
        except ValueError:
            pass  # Go logs and omits; mirror
    h.match_id = props.get("id", "")
    h.teams[0].score = int(props["teamscore0"])
    h.teams[1].score = int(props["teamscore1"])
    # Y9S4+ always (we don't support older):
    h.teams[0].starting_score = int(props["startingteamscore0"])
    h.teams[1].starting_score = int(props["startingteamscore1"])
    return h


def player_index_by_username(h: Header, username: str) -> int:
    for i, p in enumerate(h.players):
        if p.username == username:
            return i
    return -1


def player_index_by_dissect_id(h: Header, dissect_id: bytes) -> int:
    for i, p in enumerate(h.players):
        if p.dissect_id and p.dissect_id == dissect_id:
            return i
    return -1
