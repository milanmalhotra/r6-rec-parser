"""Multi-signature scan over the decompressed event stream.

r6-dissect scans with per-pattern state machines split across goroutine
blocks (reader.go:164-233). We use bytes.find per pattern (C speed) and merge.
The two approaches are equivalent for non-self-overlapping patterns — which
all registered signatures are (asserted in tests) — and find() additionally
cannot miss matches at block boundaries, a real bug class in the Go scanner.
Hit.offset is the index AFTER the last signature byte, mirroring Go's
`r.offset = entry.offset + 1` before invoking each listener.
"""
from dataclasses import dataclass


@dataclass
class Hit:
    offset: int
    pattern_index: int


def scan(data: bytes, patterns: list[bytes]) -> list[Hit]:
    hits: list[Hit] = []
    for j, p in enumerate(patterns):
        start = 0
        while (i := data.find(p, start)) != -1:
            hits.append(Hit(i + len(p), j))
            start = i + 1
    hits.sort(key=lambda h: h.offset)
    return hits


def census(hits: list[Hit], names: list[str], stream_len: int, zstd_sections: int) -> dict:
    counts = {n: 0 for n in names}
    for h in hits:
        counts[names[h.pattern_index]] += 1
    return {
        "streamBytes": stream_len,
        "zstdSections": zstd_sections,
        "signatureHits": counts,
    }
