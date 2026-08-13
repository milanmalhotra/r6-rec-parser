def apply_triage(mismatches: list[dict], triage_entries: list[dict],
                 key_fields: tuple[str, ...],
                 known_verdicts: tuple[str, ...]) -> dict:
    """Split mismatches into per-verdict counts and an unexplained list.

    A mismatch is explained only when a triage entry matches it on every key
    field AND carries a verdict in `known_verdicts`. A verdict outside that set -
    a typo, or a vocabulary someone invented - is treated as unexplained rather
    than as an excuse, so a malformed entry cannot silently absolve a mismatch.

    `known_verdicts` is REQUIRED and has no default on purpose. Each caller owns
    a different vocabulary, and a default spanning both would let one eval's
    verdict be recognised here while its caller drops it when mapping counts -
    the mismatch would then appear in no bucket at all and escape an
    `unexplained == 0` gate. Every mismatch must land in exactly one bucket.

    The returned dict also carries `"unmatched"`: the key tuples (as lists, so
    they are JSON-serialisable) of triage entries whose verdict is in
    `known_verdicts` but which matched no mismatch. This is the dangerous
    direction the counts alone cannot see: a triage entry keys an EXPECTED
    divergence, so an entry that matches nothing means the divergence
    disappeared - usually because our output changed, possibly a reverted
    deliberate fix that put us back in agreement with a buggy reference.
    Callers that own a complete triage file should treat unmatched entries as
    a failure; callers whose triage file is legitimately partial or stale
    (the r6data eval) may ignore the key.
    """
    def key(e: dict) -> tuple:
        return tuple(e.get(f) for f in key_fields)

    verdicts = {key(t): t.get("verdict") for t in triage_entries}
    counts: dict[str, int] = {}
    unexplained: list[dict] = []
    matched_keys: set[tuple] = set()
    for m in mismatches:
        k = key(m)
        v = verdicts.get(k)
        if v in known_verdicts:
            counts[v] = counts.get(v, 0) + 1
            matched_keys.add(k)
        else:
            unexplained.append(m)
    unmatched = [list(k) for k, v in verdicts.items()
                 if v in known_verdicts and k not in matched_keys]
    return {"counts": counts, "unexplained": unexplained,
            "unmatched": unmatched}
