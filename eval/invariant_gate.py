"""Pass/fail logic for the invariants eval, separated so it is testable
without parsing a replay.

No parameter has a default. A default would let a future caller disable a
check by omitting an argument, which is a trap this repo has already had to
close once in eval/run_eval.py.
"""


def gate_failures(metrics: dict[str, float], floors: dict[str, float],
                  violations: dict[str, int], known: dict[str, int],
                  pinned_count: int, pinned_floor: int) -> list[str]:
    """Reasons this run should fail, empty when it passes.

    Floors are a minimum, so an improved metric passes; the same holds for
    the pinned-corpus count. Violation counts are an equality in both
    directions: a growing count is a regression, and a shrinking one means
    the recorded count is stale and should be lowered in a reviewed commit.
    """
    reasons = []

    if pinned_count < pinned_floor:
        reasons.append(
            f"pinned corpus holds {pinned_count} match(es), below the "
            f"recorded floor {pinned_floor}. A lost pinned match can RAISE "
            f"the metric aggregate, so this is the only check that sees it; "
            f"see eval/invariant-floors.json")

    for name in sorted(metrics):
        if name not in floors:
            reasons.append(
                f"metric {name} has no floor recorded - an ungated metric is "
                f"the decay this file exists to prevent; add it deliberately")
            continue
        if metrics[name] < floors[name]:
            reasons.append(
                f"metric {name} is {metrics[name]}, below its recorded floor "
                f"{floors[name]}")

    for name in sorted(set(floors) - set(metrics)):
        reasons.append(
            f"floor {name} has no reported metric; a floor whose metric is "
            f"never reported gates nothing, so retire it deliberately")

    for name in sorted(set(violations) | set(known)):
        found, expected = violations.get(name, 0), known.get(name, 0)
        if found == expected:
            continue
        if name not in known:
            reasons.append(
                f"invariant {name} violated {found} time(s) with no recorded "
                f"allowance - this is a structural defect, not a divergence")
        elif found > expected:
            reasons.append(
                f"invariant {name} violated {found} time(s), up from the "
                f"recorded {expected}")
        else:
            reasons.append(
                f"invariant {name} violated {found} time(s), down from the "
                f"recorded {expected} - the recorded count is stale, lower it "
                f"deliberately")

    return reasons
