import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from triage import apply_triage  # noqa: E402

KEYS = ("match", "round", "field", "detail")
VERDICTS = ("reference-bug", "ours-bug")


def _mm(field="map.name", detail="ours='A' ref='B'", match="M1", round_=1):
    return {"match": match, "round": round_, "field": field, "detail": detail}


def _entry(verdict, **over):
    e = {"match": "M1", "round": 1, "field": "map.name",
         "detail": "ours='A' ref='B'", "verdict": verdict}
    e.update(over)
    return e


def test_counts_by_verdict():
    out = apply_triage([_mm()], [_entry("reference-bug")], KEYS, VERDICTS)
    assert out["counts"] == {"reference-bug": 1}
    assert out["unexplained"] == []


def test_distinguishes_verdicts():
    mms = [_mm(), _mm(field="feedback", detail="missing=[] extra=[1]")]
    entries = [_entry("reference-bug"),
               _entry("ours-bug", field="feedback", detail="missing=[] extra=[1]")]
    out = apply_triage(mms, entries, KEYS, VERDICTS)
    assert out["counts"] == {"reference-bug": 1, "ours-bug": 1}
    assert out["unexplained"] == []


def test_unmatched_mismatch_is_unexplained():
    out = apply_triage([_mm(detail="ours='X' ref='B'")], [_entry("reference-bug")], KEYS, VERDICTS)
    assert out["counts"] == {}
    assert out["unexplained"] == [_mm(detail="ours='X' ref='B'")]


def test_detail_change_breaks_the_key():
    # The protection against a real regression hiding behind a stale entry: any
    # change to the observed value yields a different key.
    out = apply_triage([_mm(detail="ours='REGRESSED' ref='B'")],
                       [_entry("reference-bug")], KEYS, VERDICTS)
    assert out["unexplained"]


def test_unrecognised_verdict_is_unexplained_not_excused():
    out = apply_triage([_mm()], [_entry("probably-fine")], KEYS, VERDICTS)
    assert out["counts"] == {}
    assert out["unexplained"] == [_mm()]


def test_r6data_adapter_preserves_its_contract():
    from compare_r6data import apply_triage as r6

    mms = [{"matchId": "u1", "round": 0, "field": "hits", "detail": "d"},
           {"matchId": "u1", "round": 0, "field": "shots", "detail": "e"},
           {"matchId": "u1", "round": 0, "field": "kills", "detail": "g"},
           {"matchId": "u1", "round": 0, "field": "loadouts", "detail": "f"}]
    entries = [{"matchId": "u1", "round": 0, "field": "hits", "detail": "d",
                "verdict": "r6data-bug"},
               {"matchId": "u1", "round": 0, "field": "kills", "detail": "g",
                "verdict": "r6data-bug"},
               {"matchId": "u1", "round": 0, "field": "shots", "detail": "e",
                "verdict": "ours-bug"}]
    out = r6(mms, entries)
    assert out["r6dataBug"] == 2
    assert out["oursBug"] == 1
    assert out["unexplained"] == [mms[3]]


def test_cross_vocabulary_verdict_does_not_vanish():
    # A dissect-vocabulary verdict sitting in the r6data triage file must fall to
    # unexplained, not disappear from every bucket.
    from compare_r6data import apply_triage as r6

    mms = [{"matchId": "u1", "round": 0, "field": "hits", "detail": "d"}]
    entries = [{"matchId": "u1", "round": 0, "field": "hits", "detail": "d",
                "verdict": "reference-bug"}]
    out = r6(mms, entries)
    assert out["r6dataBug"] == 0 and out["oursBug"] == 0
    assert out["unexplained"] == mms


def test_vanished_mismatch_leaves_orphaned_entries():
    # The direction the gate was blind to: if a deliberate fix is reverted, our
    # output re-agrees with the buggy reference, the expected mismatches stop
    # existing, and the triage entries that keyed them match nothing. They must
    # surface as unmatched, not silently disappear into a clean-looking run.
    entries = [_entry("reference-bug"),
               _entry("reference-bug", field="player.operator",
                      detail="player P ours='A' ref='B'")]
    out = apply_triage([], entries, KEYS, VERDICTS)
    assert out["counts"] == {}
    assert out["unexplained"] == []
    assert sorted(out["unmatched"]) == sorted(
        [["M1", 1, "map.name", "ours='A' ref='B'"],
         ["M1", 1, "player.operator", "player P ours='A' ref='B'"]])


def test_absent_or_empty_verdict_is_unexplained():
    for verdict in (None, ""):
        entry = {"match": "M1", "round": 1, "field": "map.name",
                 "detail": "ours='A' ref='B'"}
        if verdict is not None:
            entry["verdict"] = verdict
        out = apply_triage([_mm()], [entry], KEYS, VERDICTS)
        assert out["counts"] == {}
        assert out["unexplained"] == [_mm()]
