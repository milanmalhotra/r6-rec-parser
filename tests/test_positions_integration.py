"""Integration against the phase-3 controlled recordings, asserting facts
pre-registered in docs/research/phase-3-findings.md BEFORE this parser
existed. Skipped when the local samples are absent (they are never
committed)."""
from pathlib import Path

import pytest

from recparser.round import parse_round

_LOCATIONS = [
    Path(r"C:\Users\mnm04\Desktop\Saved GT Matches"),
    Path(r"C:\Program Files (x86)\Steam\steamapps\common"
         r"\Tom Clancy's Rainbow Six Siege\MatchReplay"),
]


def _find(name: str) -> Path | None:
    for loc in _LOCATIONS:
        if (loc / name).is_dir():
            return loc / name
    return None


def _rec(folder: Path, n: int) -> Path:
    return folder / f"{folder.name}-R{n:02d}.rec"


S1 = _find("Match-2026-07-19_11-01-16-5776")
S4 = _find("Match-2026-07-19_17-09-26-5760")
S5 = _find("Match-2026-07-18_17-08-15-30520")


@pytest.mark.skipif(S1 is None, reason="session-1 controlled recording absent")
def test_session1_solo_trajectory():
    rd = parse_round(_rec(S1, 1), strict=False)
    pp = rd["positions"]["players"]
    assert len(pp) == 1
    tr = pp[0]["trace"]
    # Full session-1 keyframe census capture (findings s1: b001 x194 +
    # b801 x21 + b803 x73 + bc01 x1 = 289; the plan's ">500" had no
    # findings basis).
    assert len(tr) == 289
    # spawn 2F Archives (findings s1: 95.88, -62.24, 4.200)
    assert abs(tr[0][1] - 95.88) < 1.0 and abs(tr[0][2] + 62.24) < 1.0
    # corner 1 visited (findings s1: 91.55, -71.65)
    assert any(abs(x - 91.55) < 0.5 and abs(y + 71.65) < 0.5
               for _, x, y, _ in tr)
    # z pinned to 2F floor height (4.200) through crouch/prone
    assert all(3.5 < z < 5.0 for _, _, _, z in tr)
    # scripted turns produced yaw records
    assert len(pp[0]["yaw"]) > 50


@pytest.mark.skipif(S4 is None, reason="session-4 2-player recording absent")
def test_session4_two_player_attribution():
    # Multi-id rotation quirk (findings s4): the remote player's real
    # binding id is listed only in R02's roster; R01 lists the anonymized
    # 0x5859B422... placeholder for them (and R02 does the same for the
    # recorder). In R01 binding covers only the recorder, so the remote
    # resolves via the death-time fallback. In R02 the recorder's roster id
    # is the placeholder, but since #12.1 the header's recordingplayerid is
    # an extra binding needle, so both players resolve via binding there.
    expected = {1: {"binding", "death-time"}, 2: {"binding"}}
    for n in (1, 2):
        rd = parse_round(_rec(S4, n), strict=False)
        pp = rd["positions"]["players"]
        assert len(pp) == 2, f"R{n:02d}: expected both players attributed"
        assert {p["attribution"] for p in pp} == expected[n], f"R{n:02d}"
        for ev in rd["matchFeedback"]:
            # Post-round-kill clock reset (findings s4): the clock property
            # resets to ~0 after the round-deciding kill, and R02's kill
            # record decodes at timeInSeconds 0.0 - its death position is
            # honestly null by design, so only t > 0 kills are checked.
            if ev["type"]["name"] != "Kill" or ev["timeInSeconds"] <= 0:
                continue
            victim = next(p for p in pp if p["username"] == ev["target"])
            assert victim["death"] is not None, \
                f"R{n:02d}: no death position for {ev['target']}"


@pytest.mark.skipif(S5 is None, reason="session-5 ranked recording absent")
def test_session5_ranked_scale():
    rd = parse_round(_rec(S5, 1), strict=False)
    pp = rd["positions"]["players"]
    assert len(pp) == 10, "expected all 10 ranked players attributed"
    assert sum(1 for p in pp if p["attribution"] == "binding") >= 8
    by_name = {p["username"]: p for p in pp}
    kills = [ev for ev in rd["matchFeedback"] if ev["type"]["name"] == "Kill"]
    assert len(kills) >= 7
    for ev in kills:
        victim = by_name[ev["target"]]
        assert victim["death"] is not None, f"no death for {ev['target']}"
        # findings s5: trace stop within +/-0.6 s of the quantized kill time
        last_t = victim["trace"][-1][0]
        assert abs(last_t - ev["timeInSeconds"]) <= 1.0, ev["target"]


S2 = _find("Match-2026-07-19_14-24-49-8216")


@pytest.mark.skipif(S2 is None, reason="session-2 controlled recording absent")
def test_session2_lean_matches_the_logged_windows_both_sides():
    # Ground truth: docs/research/phase-3-findings.md session 2's action
    # log (game-clock mm:ss, counting down). Findings s15 read the signed
    # lean field against it: three lean-LEFT and two lean-RIGHT windows.
    rd = parse_round(_rec(S2, 1), strict=False)
    pp = next(p for p in rd["positions"]["players"] if p["username"] == "GreasyJam")
    lean = pp["lean"]

    def mmss_to_s(s: str) -> float:
        m, sec = s.split(":")
        return int(m) * 60 + int(sec)

    # the field switches on the tick; the margin only covers the
    # second-precision human timestamps (the measured 28:33 run ends at
    # 28:28.3 against a logged "center 28:27")
    MARGIN_S = 1.4
    windows = [("28:33", "28:27", -1), ("28:25", "28:21", 1), ("28:19", "28:16", -1),
               ("28:16", "28:12", 1), ("28:12", "28:06", -1), ("28:06", "28:02", 0)]
    for hi, lo, side in windows:
        hi_s, lo_s = mmss_to_s(hi), mmss_to_s(lo)
        mid = [v for t, v in lean if lo_s + MARGIN_S <= t <= hi_s - MARGIN_S]
        assert mid, f"window {hi}-{lo} too narrow after the margin"
        assert all(v == side for v in mid), f"window {hi}-{lo} not held at {side}: {mid}"
