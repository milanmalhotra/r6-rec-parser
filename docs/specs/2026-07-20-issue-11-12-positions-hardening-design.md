# Positions attribution hardening: issues #11 (core) and #12 (#1, #2) — design

Date: 2026-07-20
Branch: `issue-11-12-positions-hardening`
Status: approved, pending implementation plan

## Scope

Three fixes to `recparser/positions.py` (`attribute_pawns` and friends), all
grounded in a diagnostic sweep of the full local corpus (49 matches, 201
rounds; `tools/research/scratch_issue11_12_diag.py`):

1. **#11 core** — round-end-proximity plausibility gate on death-time edges
   (the "single-leftover false-positive window").
2. **#12.1** — `recording_player_id` as an extra binding needle.
3. **#12.2** — union of roster ids across a match's rounds as extra binding
   needles.

Out of scope, staying open on the issues as filed:
- **#11.2** — 20-50s trace-overrun-after-kill / DBNO semantics. Needs footage
  or a controlled recording of a DBNO-then-revived sequence; no data to
  validate against right now.
- **#12.3** — survivor-ambiguity (multiple surviving anonymized players).
  Needs a new signal (spawn-side/team inference); not a mechanical fix.

## Diagnostic evidence

Run via `tools/research/scratch_issue11_12_diag.py` (monkeypatches
`attribute_pawns`/`build_bridge` to capture per-round context across a full
`parse_match` sweep of `eval/roots.local.json`; read-only, no production code
changed):

- **Death-time gate regression check:** 496 currently-accepted death-time
  edges in the corpus; **0** would be rejected by the proposed round-end
  gate. Pure hardening on this corpus, no observed regression.
- **`recording_player_id` needle:** 201 rounds have `recording_profile_id`
  set; `header.players[i].profile_id` resolves to the recording player in
  all 201 (0 misses). 152/201 already bind by roster id. Of the 49 that
  don't, the needle cleanly resolves exactly 1 additional pawn; 7 rounds
  produce a multi-hit needle, which the existing duplicate-invalidation pass
  already handles safely (no new ambiguity logic needed).
- **Union-of-roster-ids:** 40/49 matches have at least one player whose
  roster id rotates between rounds. Matching alt-round ids against each
  round's stream cleanly recovers 53 additional bindings, against 292
  currently-unattributed roster entries in the corpus (~+2.8 points of
  attribution%).

## Design

### #11 — round-end-proximity gate on death-time edges

`TimeBridge` gets a public `end_ms` attribute, set in `__init__` from
`self._ms[-1]` (today only accessible via the private `_ms` list):

```python
class TimeBridge:
    def __init__(self, pairs):
        ...
        self.end_ms = self._ms[-1]
```

`read_positions` passes `bridge_end_s = bridge.end_ms / 1000.0` into
`attribute_pawns` as a new optional keyword, `bridge_end_s: float | None`.

Inside `attribute_pawns`'s death-time while-loop, compute once (it does not
change across fixpoint iterations, since it derives from the full
`death_s_by_player` input, not the shrinking leftover sets):

```python
round_end_candidates = list(death_s_by_player.values())
if bridge_end_s is not None:
    round_end_candidates.append(bridge_end_s)
round_end_s = max(round_end_candidates) if round_end_candidates else None

def _near_round_end(t):
    return round_end_s is not None and abs(t - round_end_s) <= DEATH_TOLERANCE_S
```

The edge-candidate filter gains one more condition: a pawn `h` is a
candidate for player `i` only if, in addition to the existing tolerance
check, it is not the case that `h`'s trace-end is near `round_end_s` while
`i`'s own death is not. Concretely: `_near_round_end(trace_end_s[h]) and not
_near_round_end(death_s_by_player[i])` disqualifies the edge. This is the
"pawn's trace simply ran out because the round ended, not because this
specific player died here" case the issue describes — a pawn that
overran-or-was-stationary-early leaves the true victim unmatched, and an
unrelated surviving/late-death pawn's natural round-end trace-stop
coincidentally lands within tolerance of an earlier, unrelated death.

No other behavior changes: bidirectional uniqueness, fixpoint iteration, and
the elimination/error fallbacks are untouched.

### #12.1 — `recording_player_id` as an extra binding needle

In `attribute_pawns`, after building `id_needles` from `header.players[i].id`
(existing code), resolve the recording player's index:

```python
rec_idx = next((i for i, p in enumerate(header.players)
                if p.profile_id == header.recording_profile_id), None)
if rec_idx is not None and header.recording_player_id:
    id_needles.setdefault(struct.pack("<Q", header.recording_player_id), rec_idx)
```

`setdefault` so a real roster-id needle already occupying that key (an
extremely unlikely u64 collision) is never overwritten. Everything
downstream — the binding scan, duplicate invalidation — is unchanged; this
is purely one more entry in the needle table.

### #12.2 — union of roster ids across the match

New cheap pre-pass in `parse_match` (`recparser/match.py`): before the
existing per-round `parse_round` loop, read just the header of each round
file (new small helper reusing `read_header_magic` + `read_header`, no
decompression) and accumulate:

```python
ids_by_username: dict[str, set[int]] = {}
for f in rec_files:
    try:
        header = read_header_only(f)
    except Exception:
        continue  # pre-pass is an optimization input, never fatal here
    for p in header.players:
        if p.id:
            ids_by_username.setdefault(p.username, set()).add(p.id)
```

A pre-pass failure on one file just excludes that round's ids from the
union — it does not affect that round's real parse, which still runs
`parse_round`'s own strict/lenient error handling independently afterward.

`parse_match` passes `ids_by_username` into
`parse_round(f, strict=strict, sample_hz=sample_hz,
extra_ids_by_username=ids_by_username)`, a new optional keyword (default
`None`, so all 24 existing call sites are unaffected). `parse_round` threads
it into `read_positions(..., extra_ids_by_username=extra_ids_by_username)`,
which resolves it per-round to `extra_ids_by_idx: dict[int, set[int]]` (via
`header.players[i].username`) and passes that to `attribute_pawns`:

```python
for i, alt_ids in (extra_ids_by_idx or {}).items():
    for alt_id in alt_ids - {header.players[i].id}:
        id_needles.setdefault(struct.pack("<Q", alt_id), i)
```

Again `setdefault`: the round's own roster id always wins over a
cross-round-sourced one on collision. No change to duplicate invalidation,
death-time, or elimination logic — this only enlarges the needle table
`attribute_pawns` already builds.

Accepted trade-off: each `.rec` file's bytes get read twice (once for the
header-only pre-pass, once inside `parse_round`'s normal flow) rather than
restructuring `parse_round` to accept pre-read bytes and avoid the double
I/O. Simpler, and does not break any of the 24 existing `parse_round`/
`parse_match` call sites' signatures.

## Testing

- `tests/test_positions.py`: new unit tests per fix, following the existing
  `test_death_time_*` / `test_binding_*` synthetic-fixture patterns —
  round-end-gate rejects the described false-positive shape and does not
  affect a genuine round-ending death; `recording_player_id` needle binds
  when the roster id doesn't; `extra_ids_by_idx` needle binds via a
  cross-round id.
- `tests/test_match.py` (or `test_round.py`): a synthetic two-round match
  fixture proving the `ids_by_username` pre-pass recovers a binding in round
  1 using round 2's roster id.
- Full eval re-run (`eval/run_eval_positions.py`) after implementation:
  confirm attribution% improves (directionally toward the corpus's measured
  +53/1871 ≈ +2.8 points from #12.2, plus a small #12.1 bump) and death-align
  / spawn-coherence do not regress.

## Error-handling contract

No change to the no-silent-guessing contract. All three fixes add *evidence*
(more binding needles, a plausibility check) to the existing
binding → death-time → elimination → honest-error pipeline; none of them
introduce a best-effort guess. An edge that fails the new gate falls through
to elimination or an honest per-pawn error exactly as an edge that fails the
existing tolerance check does today.
