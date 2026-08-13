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
    """
    def key(e: dict) -> tuple:
        return tuple(e.get(f) for f in key_fields)

    verdicts = {key(t): t.get("verdict") for t in triage_entries}
    counts: dict[str, int] = {}
    unexplained: list[dict] = []
    for m in mismatches:
        v = verdicts.get(key(m))
        if v in known_verdicts:
            counts[v] = counts.get(v, 0) + 1
        else:
            unexplained.append(m)
    return {"counts": counts, "unexplained": unexplained}
