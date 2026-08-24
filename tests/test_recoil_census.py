import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from recparser.proplog import ClockTable  # noqa: E402
from tests._stream_builders import _clock_record  # noqa: E402
from tools.research.recoil_census import census, window_coverage  # noqa: E402

PLANT = bytes.fromhex("deadbeef")
NOISE = bytes.fromhex("01020304")


def test_window_coverage_merges_overlapping_windows():
    # Two shots 100ms apart with 500ms windows cover one merged 1100ms span.
    assert window_coverage([2000, 1900], 500, (1000, 3000)) == 1100 / 2000


def test_window_coverage_clamps_to_span():
    assert window_coverage([1000], 500, (900, 1100)) == 1.0


def _stream_with(plant_at_ms, noise_at_ms, tick_ms):
    """Clock records every tick_ms, counting down, with PLANT or NOISE
    inserted immediately after the clock record for the listed ms values."""
    out = b""
    for ms in tick_ms:
        out += _clock_record(ms)
        if ms in plant_at_ms:
            out += PLANT
        if ms in noise_at_ms:
            out += NOISE
    return out


def test_census_ranks_shot_clustered_signature_first():
    ticks = list(range(3000, 0, -100))
    shots = [2000, 1500, 1000]
    stream = _stream_with(set(shots), set(ticks[::4]), ticks)
    clock = ClockTable(stream)
    out = census(stream, clock, shots, [PLANT, NOISE], window_ms=200)
    assert out[0].sig == PLANT
    assert out[0].in_window == 3
    assert out[0].frac == 1.0
    assert out[0].enrichment > out[1].enrichment


def test_census_reports_zero_enrichment_for_absent_signature():
    ticks = list(range(3000, 0, -100))
    stream = _stream_with(set(), set(), ticks)
    clock = ClockTable(stream)
    out = census(stream, clock, [2000], [PLANT], window_ms=200)
    assert out[0].total == 0
    assert out[0].enrichment == 0.0
