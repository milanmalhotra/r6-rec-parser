"""RoundState -> r6-dissect-parity JSON dict. Field names and omit-empty
behavior mirror the Go struct tags exactly (the differential eval depends on
byte-identical key names)."""
from .cause_names import CAUSE_ID_TO_NAME
from .combat import Loadout
from .hits import Hit
from .shots import Shot
from .events import MatchUpdate, RoundState
from .header import HeaderPlayer
from .ids import gamemode_ref, map_ref, matchtype_ref, operator_ref
from .positions import PlayerPositions
from .rays import ShotRay

MATCH_UPDATE_TYPE_IDS = {
    "Kill": 0, "Death": 1, "DefuserPlantStart": 2, "DefuserPlantComplete": 3,
    "DefuserDisableStart": 4, "DefuserDisableComplete": 5, "LocateObjective": 6,
    "OperatorSwap": 7, "Battleye": 8, "PlayerLeave": 9, "Other": 10,
}


def _player_to_dict(p: HeaderPlayer) -> dict:
    d: dict = {}
    if p.id:
        d["id"] = p.id
    if p.profile_id:
        d["profileID"] = p.profile_id
    d["username"] = p.username
    d["teamIndex"] = p.team_index
    d["operator"] = operator_ref(p.operator)
    if p.hero_name:
        d["heroName"] = p.hero_name
    d["alliance"] = p.alliance
    if p.role_image:
        d["roleImage"] = p.role_image
    if p.role_name:
        d["roleName"] = p.role_name
    if p.role_portrait:
        d["rolePortrait"] = p.role_portrait
    if p.spawn:
        d["spawn"] = p.spawn
    return d


def _ray_to_dict(r: ShotRay) -> dict:
    return {
        "timeSecs": r.time_in_seconds, "shooter": r.shooter,
        "shooterUnknownReason": r.shooter_unknown_reason,
        "attribution": r.attribution,
        "origin": list(r.origin), "direction": list(r.direction),
        "yawDeg": r.yaw_deg, "pitchDeg": r.pitch_deg,
        "rangeM": r.range_m, "shotIndex": r.shot_index,
        "hitIndex": r.hit_index, "hitLink": r.hit_link,
        "target": None if r.target is None else dict(r.target),
    }


def _update_to_dict(u: MatchUpdate) -> dict:
    d: dict = {"type": {"name": u.type, "id": MATCH_UPDATE_TYPE_IDS[u.type]}}
    if u.username:
        d["username"] = u.username
    if u.target:
        d["target"] = u.target
    if u.headshot is not None:
        d["headshot"] = u.headshot
    if u.cause_id:
        # Same {name, id} shape as the operator field below. name is None for a
        # decoded-but-unnamed id: honest unknown, never a guess.
        d["cause"] = {"name": CAUSE_ID_TO_NAME.get(u.cause_id), "id": u.cause_id}
    d["time"] = u.time
    d["timeInSeconds"] = u.time_in_seconds
    if u.operator:
        d["operator"] = operator_ref(u.operator)
    return d


def _hit_to_dict(h: Hit) -> dict:
    return {
        "shooter": h.shooter, "victim": h.victim, "timeSecs": h.time_in_seconds,
        "hpBefore": h.hp_before, "hpAfter": h.hp_after, "maxHp": h.max_hp,
        "damage": h.damage, "headshot": h.headshot, "isKill": h.is_kill,
        "shooterUnknownReason": h.shooter_unknown_reason, "derived": h.derived,
        "isDBNO": h.is_dbno,
    }


def _shot_to_dict(s: Shot) -> dict:
    return {
        "shooter": s.shooter, "shooterUnknownReason": s.shooter_unknown_reason,
        "timeSecs": s.time_in_seconds,
        "hit": ({"victim": s.hit.victim, "damage": s.hit.damage, "isKill": s.hit.is_kill}
                if s.hit is not None else None),
    }


def _loadout_to_dict(lo: Loadout) -> dict:
    gadgets: list[str] = []
    if lo.operator_gadget:
        gadgets.append(lo.operator_gadget)
    if lo.secondary_gadget:
        gadgets.append(lo.secondary_gadget)
    if lo.has_reinforcement:
        gadgets.append("REINFORCEMENT")
    if lo.secondary_weapon:
        gadgets.append(lo.secondary_weapon)
    if lo.primary_weapon:
        gadgets.append(lo.primary_weapon)
    return {
        "username": lo.username,
        "operator": operator_ref(lo.operator),
        "primaryWeapon": lo.primary_weapon,
        "secondaryWeapon": lo.secondary_weapon,
        "gadgets": gadgets,
    }


def _player_positions_to_dict(pp: PlayerPositions) -> dict:
    return {
        "username": pp.username,
        "attribution": pp.attribution,
        "trace": [list(e) for e in pp.trace],
        "yaw": [list(e) for e in pp.yaw],
        "death": pp.death,
        "lean": [list(e) for e in pp.lean],
        "pitch": [list(e) for e in pp.pitch],
    }


def round_to_dict(st: RoundState, census_d: dict, errors: list[dict]) -> dict:
    h = st.header
    teams = []
    for t in h.teams:
        td: dict = {"name": t.name, "startingScore": t.starting_score,
                    "score": t.score, "won": t.won}
        if t.win_condition:
            td["winCondition"] = t.win_condition
        if t.role:
            td["role"] = t.role
        teams.append(td)
    d: dict = {
        "gameVersion": h.game_version,
        "codeVersion": h.code_version,
        "timestamp": h.timestamp.strftime("%Y-%m-%dT%H:%M:%SZ") if h.timestamp else "",
        "matchType": matchtype_ref(h.match_type),
        "map": map_ref(h.map_id),
    }
    if h.site:
        d["site"] = h.site
    d["recordingPlayerID"] = h.recording_player_id
    if h.recording_profile_id:
        d["recordingProfileID"] = h.recording_profile_id
    d["additionalTags"] = h.additional_tags
    d["gamemode"] = gamemode_ref(h.game_mode)
    d["roundsPerMatch"] = h.rounds_per_match
    d["roundsPerMatchOvertime"] = h.rounds_per_match_overtime
    d["roundNumber"] = h.round_number
    d["overtimeRoundNumber"] = h.overtime_round_number
    d["teams"] = teams
    d["players"] = [_player_to_dict(p) for p in h.players]
    d["gmSettings"] = h.gm_settings
    if h.playlist_category:
        d["playlistCategory"] = h.playlist_category
    d["matchID"] = h.match_id
    d["matchFeedback"] = [_update_to_dict(u) for u in st.match_feedback]
    d["hits"] = [_hit_to_dict(h) for h in st.combat.hits] if st.combat else []
    d["shots"] = [_shot_to_dict(s) for s in st.combat.shots] if st.combat else []
    d["shotRays"] = [_ray_to_dict(r) for r in st.rays]
    d["loadouts"] = [_loadout_to_dict(lo) for lo in st.combat.loadouts] if st.combat else []
    d["positions"] = {
        "players": [_player_positions_to_dict(pp) for pp in st.positions]}
    d["_census"] = census_d
    d["_errors"] = errors
    return d
