"""Retired lean detectors kept for the research scripts that compare
against them (findings s12 to s15). Not product code: recparser.positions
now decodes lean from the signed field behind LEAN_ANCHOR."""
BMA_TAG = bytes.fromhex("020070889858")
LEAN_LEFT_OFFSET = 30          # s12: one component of the BMA + 22 quaternion
LEAN_LEFT_THRESHOLD = 0.40
LEAN_LEFT_MIN_HOLD_MS = 900


def _filter_lean_holds(ticks: list) -> list:
    """s12 hold filter: True runs shorter than LEAN_LEFT_MIN_HOLD_MS become False."""
    out = []
    i, n = 0, len(ticks)
    while i < n:
        ms, flag = ticks[i]
        if not flag:
            out.append((ms, False))
            i += 1
            continue
        j = i
        while j < n and ticks[j][1]:
            j += 1
        held = ticks[i][0] - ticks[j - 1][0] >= LEAN_LEFT_MIN_HOLD_MS
        out.extend((ticks[k][0], held) for k in range(i, j))
        i = j
    return out
