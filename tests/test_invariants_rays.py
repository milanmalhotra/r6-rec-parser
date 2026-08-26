import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "eval"))
from invariants import ALL_CHECKS, check_shot_rays  # noqa: E402


def _ray(**kw):
    d = {"timeSecs": 100.0, "shooter": "A", "shooterUnknownReason": None,
         "attribution": "geometric", "origin": [0.0, 0.0, 0.0],
         "direction": [0.0, 1.0, 0.0], "yawDeg": 0.0, "pitchDeg": 0.0,
         "rangeM": 10.0, "shotIndex": None}
    d.update(kw)
    return d


def _round(rays, shots=()):
    return {"shotRays": rays, "shots": list(shots)}


def test_check_is_registered():
    assert check_shot_rays in ALL_CHECKS


def test_clean_rays_pass():
    assert check_shot_rays(_round([_ray(), _ray(timeSecs=99.0)])) == []


def test_missing_key_passes():
    assert check_shot_rays({"shots": []}) == []


def test_direction_must_be_unit():
    names = [n for n, _ in check_shot_rays(_round([_ray(direction=[0.0, 2.0, 0.0])]))]
    assert names == ["ray.direction-not-unit"]


def test_origin_must_be_finite():
    names = [n for n, _ in check_shot_rays(_round([_ray(origin=[float("nan"), 0.0, 0.0])]))]
    assert names == ["ray.origin-not-finite"]


def test_rays_sorted_by_descending_time():
    names = [n for n, _ in check_shot_rays(_round([_ray(timeSecs=99.0), _ray(timeSecs=100.0)]))]
    assert names == ["ray.unsorted"]


def test_shot_index_points_at_same_shooter():
    shots = [{"shooter": "B", "timeSecs": 100.0}]
    names = [n for n, _ in check_shot_rays(_round([_ray(shotIndex=0)], shots))]
    assert names == ["ray.shot-index-shooter-mismatch"]
    assert check_shot_rays(_round([_ray(shotIndex=0)], [{"shooter": "A"}])) == []


def test_shot_index_out_of_range_is_a_mismatch():
    names = [n for n, _ in check_shot_rays(_round([_ray(shotIndex=3)], [{"shooter": "A"}]))]
    assert names == ["ray.shot-index-shooter-mismatch"]


def test_range_never_at_or_above_sentinel():
    names = [n for n, _ in check_shot_rays(_round([_ray(rangeM=150.0)]))]
    assert names == ["ray.range-is-sentinel"]


def test_attribution_must_be_a_known_method():
    names = [n for n, _ in check_shot_rays(_round([_ray(attribution="magic")]))]
    assert names == ["ray.bad-attribution"]


def test_unknown_reason_must_be_allowed():
    names = [n for n, _ in check_shot_rays(_round([_ray(shooter=None, shooterUnknownReason="because")]))]
    assert names == ["ray.bad-unknown-reason"]


def test_handle_attribution_requires_a_shooter():
    names = [n for n, _ in check_shot_rays(_round([_ray(shooter=None, attribution="handle",
                                                        shooterUnknownReason=None)]))]
    assert "ray.handle-without-shooter" in names


def test_handle_and_unnamed_owner_are_allowed():
    assert check_shot_rays(_round([_ray(attribution="handle", shooter="A")])) == []
    assert check_shot_rays(_round([_ray(shooter=None, attribution="geometric",
                                        shooterUnknownReason="unnamed_owner")])) == []
