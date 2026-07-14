"""Field-layout scoring: given N record payloads and the N ground-truth
values expected inside them (aligned by order), report which byte offset +
interpretation reproduces the expected value in every record (spec:
anchor-and-correlate lever 2). Import from a REPL during research sessions:

  from tools.research.match_fields import field_scores
  field_scores(records, [h["damage"] for h in gt_hits], "u8")
"""
import struct

_SIZES = {"u8": 1, "u16": 2, "u32": 4, "f32": 4}


def value_at(payload: bytes, offset: int, kind: str) -> int | float | None:
    size = _SIZES[kind]
    if offset + size > len(payload):
        return None
    w = payload[offset:offset + size]
    if kind == "f32":
        return struct.unpack("<f", w)[0]
    return int.from_bytes(w, "little")


def field_scores(records: list[bytes], expected: list[float | int],
                 kind: str, tol: float = 0.0) -> dict[int, float]:
    if len(records) != len(expected):
        raise ValueError(f"{len(records)} records vs {len(expected)} expected values")
    max_len = max((len(r) for r in records), default=0)
    scores: dict[int, float] = {}
    for offset in range(max_len - _SIZES[kind] + 1):
        hits = total = 0
        for rec, want in zip(records, expected):
            got = value_at(rec, offset, kind)
            if got is None:
                continue
            total += 1
            if abs(got - want) <= tol:
                hits += 1
        if total:
            scores[offset] = hits / total
    return scores
