# tests/test_recoil_correlate.py
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.research.recoil_gt import LabeledShot  # noqa: E402
from tools.research.recoil_correlate import (  # noqa: E402
    vertical_report, yaw_agreement,
)


def _lab(aim, clock, target=None):
    return LabeledShot(clock_secs=clock, aim=aim, target=target, ads=True,
                       spot="P1", block=1)


def test_vertical_report_passes_on_clean_separation():
    samples = [(_lab("up-clamp", 100), 0.95), (_lab("up-clamp", 90), 0.93),
               (_lab("down-clamp", 80), -0.94), (_lab("down-clamp", 70), -0.96),
               (_lab("level", 60, 1), 0.01), (_lab("level", 50, 2), -0.02)]
    r = vertical_report(samples)
    assert r.ordered is True
    assert r.passes is True
    assert r.separation > 1.8


def test_vertical_report_fails_a_frozen_field():
    # The exact shape session 11's bone quaternions produced: identical values
    # across genuinely different look angles.
    samples = [(_lab("up-clamp", 100), 0.5001), (_lab("down-clamp", 90), 0.4999),
               (_lab("level", 80, 1), 0.5000)]
    r = vertical_report(samples)
    assert r.passes is False


def test_vertical_report_fails_when_ordering_is_inverted():
    samples = [(_lab("up-clamp", 100), -0.9), (_lab("down-clamp", 90), 0.9),
               (_lab("level", 80, 1), 0.0)]
    r = vertical_report(samples)
    assert r.ordered is False
    assert r.passes is False


def test_vertical_report_fails_when_level_noise_exceeds_separation():
    samples = [(_lab("up-clamp", 100), 0.30), (_lab("down-clamp", 90), -0.30),
               (_lab("level", 80, 1), 0.60), (_lab("level", 70, 2), -0.60)]
    r = vertical_report(samples)
    assert r.ordered is True
    assert r.separation >= 0.5
    assert r.level_spread > r.separation
    assert r.passes is False


def test_vertical_report_fails_with_too_few_level_samples():
    samples = [(_lab("up-clamp", 100), 0.95), (_lab("down-clamp", 90), -0.95),
               (_lab("level", 80, 1), 0.0)]
    r = vertical_report(samples)
    assert r.n_level == 1
    assert r.passes is False


def test_yaw_agreement_counts_only_level_shots():
    samples = [(_lab("level", 100, 1), 10.0), (_lab("level", 90, 2), 100.0),
               (_lab("up-clamp", 80), 999.0)]
    assert yaw_agreement(samples, {100: 12.0, 90: 98.0, 80: 0.0}) == 1.0


def test_yaw_agreement_wraps_around_360():
    samples = [(_lab("level", 100, 1), 359.0)]
    assert yaw_agreement(samples, {100: 1.0}) == 1.0
