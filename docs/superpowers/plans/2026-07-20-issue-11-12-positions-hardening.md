# Issues #11/#12 Positions Attribution Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Harden `recparser/positions.py` attribution against a known
false-positive window (issue #11) and increase binding-attribution coverage
via two new evidence sources (issue #12, items #1 and #2), all validated
against the diagnostic sweep in
`docs/specs/2026-07-20-issue-11-12-positions-hardening-design.md`.

**Architecture:** Three independent additions to the existing
binding → death-time → elimination → honest-error attribution pipeline in
`attribute_pawns`. Each adds *evidence* (more binding needles, one more
plausibility check) — none introduces a best-effort guess. The needle
sources thread new optional keyword parameters down the existing call chain
(`parse_match` → `parse_round` → `read_positions` → `attribute_pawns`); every
new parameter defaults to `None`/absent so all 24 existing call sites of
`parse_round`/`parse_match`/`read_positions`/`attribute_pawns` are
unaffected unless they opt in.

**Tech Stack:** Pure Python 3.14 (stdlib only), pytest for tests.

## Global Constraints

- Run all Python via `venv\Scripts\python` (bare `python` on this machine is
  a broken 3.8).
- Zero runtime dependencies — pytest is dev-only, do not add packages.
- Never commit `.rec` files or decompressed streams. All tests here use
  synthetic byte fixtures built in test code, following the established
  patterns in `tests/test_positions.py` and `tests/test_round.py`.
- Parsers must not guess silently: strict mode raises with context, lenient
  mode records a per-record error. This plan's changes must preserve that
  contract exactly — an edge that fails the new gate falls through to
  elimination or an honest error, never a silent guess.
- Mirror the project's existing code style: dataclasses, `struct.pack`,
  docstrings citing the originating finding/session where a design choice
  needs justification.
- Commit after each task (this branch, `issue-11-12-positions-hardening`,
  is a standing exception to the "ask before commit" rule per
  `CLAUDE.md`/subagent-driven execution).

---

### Task 1: `TimeBridge.end_ms` + round-end-proximity gate on death-time edges

**Files:**
- Modify: `recparser/positions.py:24-41` (`TimeBridge.__init__`), `:67-158`
  (`attribute_pawns`)
- Test: `tests/test_positions.py`

**Interfaces:**
- Consumes: nothing new (uses existing `TimeBridge`, `attribute_pawns`
  signature).
- Produces: `TimeBridge.end_ms: float` (the last `ms` value in the bridge's
  table). `attribute_pawns` gains a new optional keyword-only parameter
  `bridge_end_s: float | None = None`. Later tasks (Task 2) will pass this
  through from `read_positions`.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_positions.py` (near the existing `TimeBridge` tests,
after `test_build_bridge_filters_clock_reset_pairs`):

```python
def test_bridge_exposes_end_ms():
    b = TimeBridge([(100, 5000), (200, 4000), (400, 3900)])
    assert b.end_ms == pytest.approx(3900.0)
```

Add near the existing `test_death_time_*` tests (after
`test_death_time_then_elimination`):

```python
def test_death_time_gate_rejects_round_end_coincidence():
    # Reproduces issue #11's false-positive shape: alice's TRUE pawn (PAWN_A)
    # stopped early (stationary before death, 4 s short - outside tolerance
    # either way), so she is legitimately unmatched on her own pawn. An
    # unrelated SURVIVING player's pawn (PAWN_B, frank) naturally stops
    # tracking near round end (51.9 s) - which, without the gate, coincidentally
    # falls within DEATH_TOLERANCE_S of alice's much-earlier death (50.0 s) and
    # gets accepted as a confident but wrong "death-time" match. The gate must
    # reject it: PAWN_B's trace-end is near round_end_s (53.0, from bridge_end_s)
    # while alice's own death (50.0) is not.
    stream = b"\x00" * 200   # no binding records anywhere
    h = _header((1111, "alice"), (2222, "frank"))
    death = {0: 50.0}   # only alice died; frank survives (never in this dict)
    ends = {PAWN_A: 46.0, PAWN_B: 51.9}
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=False,
                          errors=errors, death_s_by_player=death,
                          trace_end_s=ends, bridge_end_s=53.0)
    # Neither pawn is attributed: PAWN_B's edge is gated out (round-end
    # coincidence), PAWN_A never matched (outside tolerance either way), and
    # elimination cannot resolve 2 leftover pawns against 2 leftover players.
    assert out == {}
    assert len(errors) == 2


def test_death_time_gate_allows_genuine_round_ending_death():
    # Regression guard: when the death itself genuinely IS near round end
    # (alice is the round-deciding kill, her own pawn's trace naturally stops
    # right there too), the gate must NOT reject the match.
    stream = b"\x00" * 200
    h = _header((1111, "alice"),)
    death = {0: 170.0}
    ends = {PAWN_A: 170.05}
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A], strict=True, errors=errors,
                          death_s_by_player=death, trace_end_s=ends,
                          bridge_end_s=170.1)
    assert out == {PAWN_A: (0, "death-time")}
    assert errors == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -k "end_ms or gate" -v`
Expected: FAIL — `end_ms` doesn't exist yet; `attribute_pawns()` raises
`TypeError: unexpected keyword argument 'bridge_end_s'`.

- [ ] **Step 3: Implement `TimeBridge.end_ms`**

In `recparser/positions.py`, in `TimeBridge.__init__` (after the existing
`self._ms = [by_seq[s] for s in self._seqs]` line):

```python
        self.end_ms = self._ms[-1]
```

- [ ] **Step 4: Implement the round-end-proximity gate**

In `recparser/positions.py`, change the `attribute_pawns` signature (the
`*,` keyword-only section) to add `bridge_end_s`:

```python
def attribute_pawns(stream: bytes, header, pawns: list[bytes],
                    strict: bool, errors: list[dict], *,
                    death_s_by_player: dict[int, float] | None = None,
                    trace_end_s: dict[bytes, float] | None = None,
                    bridge_end_s: float | None = None,
                    ) -> dict[bytes, tuple[int, str]]:
```

Update the docstring's death-time paragraph (after the existing "Caveat:
keyframes go silent..." sentence) to add:

```
    Round-end-proximity gate (issue #11): bidirectional uniqueness alone only
    protects an edge when the TRUE victim's pawn is still in the leftover
    set. If it isn't (stationary-before-death or an overrun), a different
    leftover pawn whose trace naturally stops near round end can coincide
    with an unrelated, earlier death by chance and get accepted as a
    confident wrong answer. An edge is additionally rejected when the
    pawn's trace-end is near `round_end_s` (the later of every death this
    round, or `bridge_end_s` if given) while the player's own death is not -
    i.e. the pawn's trace ended because the round ended, not because this
    player died here.
```

Replace the death-time `while` loop body (the block starting
`while death_s_by_player and trace_end_s:` through the loop's `if not
accepted: break`) with:

```python
    round_end_candidates = list(death_s_by_player.values())
    if bridge_end_s is not None:
        round_end_candidates.append(bridge_end_s)
    round_end_s = max(round_end_candidates) if round_end_candidates else None

    def _near_round_end(t: float) -> bool:
        return round_end_s is not None and abs(t - round_end_s) <= DEATH_TOLERANCE_S

    while death_s_by_player and trace_end_s:
        taken = {idx for idx, _ in result.values()}
        left_pawns = [h for h in pawns if h not in result and h in trace_end_s]
        left_players = [i for i in range(len(header.players))
                        if i not in taken and i in death_s_by_player]
        edges = {h: [i for i in left_players
                     if abs(trace_end_s[h] - death_s_by_player[i]) <= DEATH_TOLERANCE_S
                     and not (_near_round_end(trace_end_s[h])
                              and not _near_round_end(death_s_by_player[i]))]
                 for h in left_pawns}
        accepted = [(h, cand[0]) for h, cand in edges.items()
                    if len(cand) == 1
                    and sum(cand[0] in c for c in edges.values()) == 1]
        if not accepted:
            break
        for h, i in accepted:
            result[h] = (i, "death-time")
```

(`DEATH_TOLERANCE_S` is defined later in the file, after `attribute_pawns`
— it's already in module scope by the time these functions run, same as the
existing code already relies on.)

- [ ] **Step 5: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -v`
Expected: PASS — all tests in the file, including the two new ones and
every pre-existing `test_death_time_*`/`test_bridge_*` test (unaffected:
work through the algebra in the design doc if any fail — they should not).

- [ ] **Step 6: Commit**

```bash
git add recparser/positions.py tests/test_positions.py
git commit -m "feat: round-end-proximity gate on death-time attribution edges (#11)"
```

---

### Task 2: Wire `bridge_end_s` from `read_positions` into `attribute_pawns`

**Files:**
- Modify: `recparser/positions.py:236-274` (`read_positions`)
- Test: `tests/test_positions.py`

**Interfaces:**
- Consumes: `TimeBridge.end_ms` (Task 1), `attribute_pawns(...,
  bridge_end_s=...)` (Task 1).
- Produces: `read_positions` now computes and threads a real
  `bridge_end_s` — no new public interface, but later end-to-end tests can
  now rely on the gate being live through the full `read_positions` path.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_positions.py`, near `test_read_positions_end_to_end`:

```python
def test_read_positions_threads_bridge_end_s(monkeypatch):
    import recparser.positions as positions_mod
    captured = {}
    orig = positions_mod.attribute_pawns

    def spy(*args, **kwargs):
        captured.update(kwargs)
        return orig(*args, **kwargs)

    monkeypatch.setattr(positions_mod, "attribute_pawns", spy)
    stream = _build_round_stream()
    read_positions(stream, _round_header(), _kill_feed(), strict=True, errors=[])
    # end of this stream's clock table: seq 3100 -> ms 180000-(3100-100)*10=150000
    assert captured["bridge_end_s"] == pytest.approx(150.0)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -k threads_bridge_end_s -v`
Expected: FAIL — `KeyError: 'bridge_end_s'` (not passed yet).

- [ ] **Step 3: Wire it through**

In `recparser/positions.py`, in `read_positions`, after the existing
`bridge = build_bridge(stream, clock)` line, no change needed there — the
change is at the `attribute_pawns(...)` call site. Change:

```python
    attribution = attribute_pawns(stream, header, real_pawns, strict, errors,
                                  death_s_by_player=death_s_by_player,
                                  trace_end_s=trace_end_s)
```

to:

```python
    attribution = attribute_pawns(stream, header, real_pawns, strict, errors,
                                  death_s_by_player=death_s_by_player,
                                  trace_end_s=trace_end_s,
                                  bridge_end_s=bridge.end_ms / 1000.0)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -v`
Expected: PASS — all tests, including every existing `test_read_positions_*`
and `test_death_time_*` end-to-end test (unaffected; the gate is inert for
their fixtures per the design doc's algebra).

- [ ] **Step 5: Commit**

```bash
git add recparser/positions.py tests/test_positions.py
git commit -m "feat: thread bridge_end_s from read_positions into the death-time gate (#11)"
```

---

### Task 3: `recording_player_id` as an extra binding needle

**Files:**
- Modify: `recparser/positions.py:67-117` (`attribute_pawns`, the
  `id_needles` construction)
- Test: `tests/test_positions.py`

**Interfaces:**
- Consumes: `header.recording_profile_id: str`, `header.recording_player_id:
  int`, `header.players[i].profile_id: str` (all already exist on `Header`/
  `HeaderPlayer`, `recparser/header.py`).
- Produces: no new signature — `attribute_pawns`'s existing `id_needles`
  dict silently gains one more entry when applicable.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_positions.py`, near `test_binding_records_attribute_both_players`:

```python
def test_recording_player_id_binds_when_roster_id_does_not():
    # alice's roster-declared id (PLACEHOLDER) has no binding record in the
    # stream at all, but her recording_player_id (REAL_ID) does - the needle
    # this task adds should resolve her via binding, same as any other id.
    PLACEHOLDER = 0x5859B42200000000
    REAL_ID = 4660
    stream = _binding(REAL_ID, b"\x39\x04\x00", PAWN_A) + b"\x00" * 200
    h = Header(players=[
        HeaderPlayer(id=PLACEHOLDER, username="alice", profile_id="prof-A"),
    ], recording_profile_id="prof-A", recording_player_id=REAL_ID)
    out = attribute_pawns(stream, h, [PAWN_A], strict=True, errors=[])
    assert out == {PAWN_A: (0, "binding")}


def test_recording_player_id_noop_when_profile_not_set():
    # header.recording_profile_id empty (older format / not captured): the
    # needle must never be added, even if recording_player_id is nonzero -
    # there is no reliable way to know which player it belongs to. Two
    # players/pawns, neither otherwise bindable, so single-remainder
    # elimination can't mask a missing-guard bug (with only one player left
    # over, elimination would resolve it regardless of whether the needle
    # was (wrongly) added - this shape forces the assertion to depend on
    # binding actually failing).
    stream = _binding(4660, b"\x39\x04\x00", PAWN_A) + b"\x00" * 200
    h = Header(players=[
        HeaderPlayer(id=0x5859B42200000000, username="alice"),
        HeaderPlayer(id=2222, username="bob"),
    ], recording_profile_id="", recording_player_id=4660)
    errors: list[dict] = []
    out = attribute_pawns(stream, h, [PAWN_A, PAWN_B], strict=False, errors=errors)
    assert out == {}
    assert len(errors) == 2
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -k recording_player_id -v`
Expected: FAIL — `test_recording_player_id_binds_when_roster_id_does_not`
gets `out == {}` (alice unattributed: single leftover pawn/player would
actually make elimination resolve her — check this doesn't accidentally
pass for the wrong reason. If elimination resolves it as `"elimination"`
instead of `"binding"`, the assertion `out == {PAWN_A: (0, "binding")}`
still correctly FAILS, proving the needle isn't wired yet.)

- [ ] **Step 3: Implement the needle**

In `recparser/positions.py`, in `attribute_pawns`, after the existing
`id_needles = {...}` construction:

```python
    id_needles = {struct.pack("<Q", p.id): i
                  for i, p in enumerate(header.players) if p.id}
    if header.recording_profile_id and header.recording_player_id:
        rec_idx = next((i for i, p in enumerate(header.players)
                        if p.profile_id == header.recording_profile_id), None)
        if rec_idx is not None:
            id_needles.setdefault(
                struct.pack("<Q", header.recording_player_id), rec_idx)
```

Update the `attribute_pawns` docstring's binding paragraph (the one
starting "Binding records...") to add, after the existing duplicate-id
sentence:

```
    The recording player's own id (`header.recording_player_id`) is also
    tried as a needle, bound to whichever player's `profile_id` matches
    `header.recording_profile_id` - this id lives outside the roster and
    can resolve a binding even when that player's own listed roster id is
    the anonymized placeholder (2026-07-20 diagnostic: 1 additional clean
    binding recovered across 49 candidate rounds in the local corpus).
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -v`
Expected: PASS — all tests.

- [ ] **Step 5: Commit**

```bash
git add recparser/positions.py tests/test_positions.py
git commit -m "feat: recording_player_id as an extra binding needle (#12.1)"
```

---

### Task 4: `extra_ids_by_idx` — cross-round id needles in `attribute_pawns`

**Files:**
- Modify: `recparser/positions.py:67-117` (`attribute_pawns`)
- Test: `tests/test_positions.py`

**Interfaces:**
- Consumes: nothing new.
- Produces: `attribute_pawns` gains keyword-only parameter
  `extra_ids_by_idx: dict[int, set[int]] | None = None` — later tasks
  (Task 5) populate this from a per-match id union.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_positions.py`:

```python
def test_extra_ids_by_idx_binds_fresh_pawn():
    PLACEHOLDER = 0x5859B42200000000
    ALT_ID = 7777
    stream = _binding(ALT_ID, b"\x39\x04\x00", PAWN_A) + b"\x00" * 200
    h = _header((PLACEHOLDER, "alice"))
    out = attribute_pawns(stream, h, [PAWN_A], strict=True, errors=[],
                          extra_ids_by_idx={0: {ALT_ID}})
    assert out == {PAWN_A: (0, "binding")}


def test_extra_ids_by_idx_never_overrides_roster_id():
    # ALT_ID collides with bob's OWN roster id. The roster-built id_needles
    # entry must win (setdefault) - the extra-ids pass must not steal bob's
    # needle and hand it to alice.
    ALT_ID = 2222   # == bob's roster id below
    stream = _binding(ALT_ID, b"\x01\x04", PAWN_B) + b"\x00" * 200
    h = _header((1111, "alice"), (2222, "bob"))
    out = attribute_pawns(stream, h, [PAWN_B], strict=True, errors=[],
                          extra_ids_by_idx={0: {ALT_ID}})
    assert out == {PAWN_B: (1, "binding")}   # bob, not alice
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -k extra_ids_by_idx -v`
Expected: FAIL — `TypeError: unexpected keyword argument 'extra_ids_by_idx'`.

- [ ] **Step 3: Implement it**

In `recparser/positions.py`, change the `attribute_pawns` signature again
to add `extra_ids_by_idx`:

```python
def attribute_pawns(stream: bytes, header, pawns: list[bytes],
                    strict: bool, errors: list[dict], *,
                    death_s_by_player: dict[int, float] | None = None,
                    trace_end_s: dict[bytes, float] | None = None,
                    bridge_end_s: float | None = None,
                    extra_ids_by_idx: dict[int, set[int]] | None = None,
                    ) -> dict[bytes, tuple[int, str]]:
```

After the `recording_player_id` block added in Task 3, add:

```python
    for i, alt_ids in (extra_ids_by_idx or {}).items():
        for alt_id in alt_ids:
            id_needles.setdefault(struct.pack("<Q", alt_id), i)
```

Add one sentence to the docstring's binding paragraph, after the
`recording_player_id` sentence added in Task 3:

```
    `extra_ids_by_idx` (issue #12.2) adds needles sourced from OTHER rounds
    of the same match - rosters rotate which u64 id they list per round
    (findings s4/s6), so a player's id from round 2 can bind their pawn in
    round 1 even though round 1's own roster declares a different (possibly
    anonymized) id for them. Both new sources use `setdefault`: a real
    roster-id needle already occupying that key always wins.
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -v`
Expected: PASS — all tests.

- [ ] **Step 5: Commit**

```bash
git add recparser/positions.py tests/test_positions.py
git commit -m "feat: extra_ids_by_idx cross-round binding needles in attribute_pawns (#12.2)"
```

---

### Task 5: `read_positions` resolves `extra_ids_by_username` to `extra_ids_by_idx`

**Files:**
- Modify: `recparser/positions.py:236-274` (`read_positions`)
- Test: `tests/test_positions.py`

**Interfaces:**
- Consumes: `attribute_pawns(..., extra_ids_by_idx=...)` (Task 4).
- Produces: `read_positions` gains keyword parameter
  `extra_ids_by_username: dict[str, set[int]] | None = None`. Later tasks
  (Task 6, 7) thread this from `parse_round`/`parse_match`.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_positions.py`, near `test_death_time_attribution_unique_match`:

```python
def test_read_positions_extra_ids_by_username_resolves_by_round():
    # carol's roster id this round is the anonymized DUP_ID (binding
    # impossible, shared with dave - see _build_dup_id_stream), but her
    # stream ALSO carries a binding record for her real id from another
    # round, which extra_ids_by_username surfaces here.
    REAL_CAROL_ID = 9999
    stream = (struct.pack("<Q", REAL_CAROL_ID) + b"\x39\x04\x00" + PAWN_D1
              + _build_dup_id_stream())
    header = _header((DUP_ID, "carol"), (DUP_ID, "dave"))
    errors: list[dict] = []
    out = read_positions(stream, header, [], strict=True, errors=errors,
                         extra_ids_by_username={"carol": {REAL_CAROL_ID}})
    by_name = {pp.username: pp for pp in out}
    assert by_name["carol"].attribution == "binding"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -k extra_ids_by_username_resolves -v`
Expected: FAIL — `TypeError: unexpected keyword argument 'extra_ids_by_username'`.

- [ ] **Step 3: Implement it**

In `recparser/positions.py`, change `read_positions`'s signature:

```python
def read_positions(stream: bytes, header, match_feedback,
                   strict: bool, errors: list[dict],
                   sample_hz: float | None = None,
                   extra_ids_by_username: dict[str, set[int]] | None = None,
                   ) -> list[PlayerPositions]:
```

Before the `attribution = attribute_pawns(...)` call, add:

```python
    extra_ids_by_idx = {
        i: alt_ids for i, p in enumerate(header.players)
        if (alt_ids := (extra_ids_by_username or {}).get(p.username, set())
                        - {p.id})
    }
```

and change the call to:

```python
    attribution = attribute_pawns(stream, header, real_pawns, strict, errors,
                                  death_s_by_player=death_s_by_player,
                                  trace_end_s=trace_end_s,
                                  bridge_end_s=bridge.end_ms / 1000.0,
                                  extra_ids_by_idx=extra_ids_by_idx)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_positions.py -v`
Expected: PASS — all tests.

- [ ] **Step 5: Commit**

```bash
git add recparser/positions.py tests/test_positions.py
git commit -m "feat: read_positions resolves extra_ids_by_username per round (#12.2)"
```

---

### Task 6: `read_header_only` + `parse_round` threads `extra_ids_by_username`

**Files:**
- Modify: `recparser/round.py` (add `read_header_only`, extend
  `parse_round`'s signature and its `read_positions` call)
- Test: `tests/test_round.py`

**Interfaces:**
- Consumes: `read_positions(..., extra_ids_by_username=...)` (Task 5),
  existing `read_header_magic`/`read_header`/`ByteReader` (already imported
  in `round.py`).
- Produces: `read_header_only(path: str | Path) -> Header` (new, importable
  from `recparser.round`). `parse_round` gains keyword parameter
  `extra_ids_by_username: dict[str, set[int]] | None = None`. Later task
  (Task 7) uses both from `parse_match`.

- [ ] **Step 1: Write the failing tests**

Add to `tests/test_round.py`, after the existing `_write_synthetic_rec`
helper (reuse its `_magic_blob`/`_props`/`_hstr`/`_HEADER_BASE`):

```python
def test_read_header_only_reads_just_the_header(tmp_path):
    player_keys = [
        ("playerid", "9999"), ("playername", "eve"), ("team", "0"),
        ("heroname", "0"), ("alliance", "0"), ("roleimage", "0"),
        ("rolename", "X"), ("roleportrait", "0"),
        ("playerid", "1"), ("playername", "filler"), ("team", "1"),
    ]
    header = _props(*_HEADER_BASE, *player_keys,
                    ("startingteamscore0", "0"), ("startingteamscore1", "1"),
                    ("teamscore0", "1"), ("teamscore1", "1"))
    path = tmp_path / "header_only.rec"
    path.write_bytes(_magic_blob() + header + _compress(b""))

    from recparser.round import read_header_only
    h = read_header_only(path)
    assert [p.username for p in h.players] == ["eve"]
    assert h.players[0].id == 9999


def test_parse_round_threads_extra_ids_by_username(tmp_path, monkeypatch):
    # eve's roster id this round is PLACEHOLDER (no binding record for it),
    # but her stream ALSO has a binding record for REAL_ID; parse_round must
    # forward extra_ids_by_username all the way to read_positions/
    # attribute_pawns to resolve her via binding.
    PLACEHOLDER = 0x5859B42200000000
    REAL_ID = 4321
    binding = struct.pack("<Q", REAL_ID) + b"\x39\x04\x00" + _STUB_PAWN
    raw_stream = _ROSTER_SIG + binding + _CLOCK_STUB + _positions_stub()
    path = _write_synthetic_rec(tmp_path, raw_stream)

    def _eve_roster(r, st):
        st.header.players = [HeaderPlayer(id=PLACEHOLDER, username="eve")]
        st.combat.loadouts.append(Loadout())

    monkeypatch.setattr(round_module, "PATTERNS",
                        [("roster", _ROSTER_SIG, _eve_roster)])
    d = parse_round(path, strict=True,
                    extra_ids_by_username={"eve": {REAL_ID}})

    pos_players = d["positions"]["players"]
    assert len(pos_players) == 1
    assert pos_players[0]["attribution"] == "binding"
```

`Loadout` is already imported in `tests/test_round.py`'s later sections
(`from recparser.combat import Loadout`) — add that import near the top of
the file (with the other `recparser` imports) if it isn't already in scope
when this test runs; check the existing `import` block before adding a
duplicate.

- [ ] **Step 2: Run tests to verify they fail**

Run: `venv\Scripts\python -m pytest tests/test_round.py -k "read_header_only or threads_extra_ids" -v`
Expected: FAIL — `ImportError: cannot import name 'read_header_only'`, then
(after that's fixed in Step 3) `TypeError: unexpected keyword argument
'extra_ids_by_username'` for the second test.

- [ ] **Step 3: Implement `read_header_only` and thread the parameter**

In `recparser/round.py`, add after the existing imports (no new imports
needed — `Path`, `ByteReader`, `read_header_magic`, `read_header` are
already imported):

```python
def read_header_only(path: str | Path) -> "Header":
    data = Path(path).read_bytes()
    r = ByteReader(data)
    read_header_magic(r)
    return read_header(r)
```

(`Header` is only used here as a return-type annotation; `read_header`
already returns one, so no new import is required if the annotation is
left as a bare string or simply omitted — omit the annotation to avoid an
unused-import lint issue: `def read_header_only(path: str | Path):`.)

Change `parse_round`'s signature:

```python
def parse_round(path: str | Path, strict: bool = True,
                sample_hz: float | None = None,
                extra_ids_by_username: dict[str, set[int]] | None = None,
                ) -> dict:
```

Change the `read_positions` call inside `parse_round`:

```python
        st.positions = read_positions(
            stream, st.header, st.match_feedback, strict, errors, sample_hz,
            extra_ids_by_username=extra_ids_by_username)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_round.py -v`
Expected: PASS — all tests, including every pre-existing `test_parse_round_*`.

- [ ] **Step 5: Commit**

```bash
git add recparser/round.py tests/test_round.py
git commit -m "feat: read_header_only + parse_round threads extra_ids_by_username (#12.2)"
```

---

### Task 7: `parse_match` pre-pass builds the cross-round id union

**Files:**
- Modify: `recparser/match.py`
- Test: `tests/test_match.py`

**Interfaces:**
- Consumes: `read_header_only` (Task 6), `parse_round(...,
  extra_ids_by_username=...)` (Task 6).
- Produces: no new public interface — `parse_match`'s existing behavior is
  extended internally; its signature is unchanged.

- [ ] **Step 1: Write the failing test**

Add to `tests/test_match.py`:

```python
def test_parse_match_unions_roster_ids_across_rounds(tmp_path, monkeypatch):
    # Round 1: eve's roster id is the anonymized PLACEHOLDER (no binding
    # record for it anywhere), but her stream's binding record uses her
    # REAL id instead (the id round 2's header declares for her).
    # Round 2: header-only file declaring eve's REAL id (its own stream
    # content is irrelevant to this test - it's never asserted on).
    import struct as struct_mod
    from recparser.header import HeaderPlayer
    from recparser.combat import Loadout

    PLACEHOLDER = 0x5859B42200000000
    REAL_ID = 8765

    binding = struct_mod.pack("<Q", REAL_ID) + b"\x39\x04\x00" + _STUB_PAWN
    raw_stream = _ROSTER_SIG + binding + _CLOCK_STUB + _positions_stub()
    _write_synthetic_rec(tmp_path, raw_stream)
    (tmp_path / "synthetic.rec").rename(tmp_path / "R01.rec")

    player_keys = [
        ("playerid", str(REAL_ID)), ("playername", "eve"), ("team", "0"),
        ("heroname", "0"), ("alliance", "0"), ("roleimage", "0"),
        ("rolename", "X"), ("roleportrait", "0"),
        ("playerid", "1"), ("playername", "filler"), ("team", "1"),
    ]
    header2 = _props(*_HEADER_BASE, *player_keys,
                     ("startingteamscore0", "0"), ("startingteamscore1", "1"),
                     ("teamscore0", "1"), ("teamscore1", "1"))
    (tmp_path / "R02.rec").write_bytes(_magic_blob() + header2 + _compress(b""))

    def _eve_roster(r, st):
        st.header.players = [HeaderPlayer(id=PLACEHOLDER, username="eve")]
        st.combat.loadouts.append(Loadout())

    monkeypatch.setattr(round_module, "PATTERNS",
                        [("roster", _ROSTER_SIG, _eve_roster)])
    match = parse_match(tmp_path, strict=False)

    assert len(match["rounds"]) == 2
    r1 = match["rounds"][0]
    assert "error" not in r1, r1.get("error")
    pos_players = r1["positions"]["players"]
    assert len(pos_players) == 1
    assert pos_players[0]["attribution"] == "binding"
```

Add the necessary imports at the top of `tests/test_match.py` alongside the
existing ones (`from recparser.match import parse_match`):

```python
import recparser.round as round_module
from test_positions import _clock_record, _frame, _pos_payload, _rec, _tail
from test_round import (
    _CLOCK_STUB, _ROSTER_SIG, _STUB_PAWN, _compress, _HEADER_BASE,
    _magic_blob, _props, _positions_stub, _write_synthetic_rec,
)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `venv\Scripts\python -m pytest tests/test_match.py -k unions_roster_ids -v`
Expected: FAIL — `pos_players[0]["attribution"] == "elimination"` (or the
pawn is unattributed), not `"binding"` — `parse_match` doesn't build or
forward the id union yet.

- [ ] **Step 3: Implement the pre-pass**

In `recparser/match.py`, change the import line:

```python
from .round import parse_round, read_header_only
```

Replace the body of `parse_match` (after the existing `rec_files = sorted(...)`
and its empty-check) with:

```python
    ids_by_username: dict[str, set[int]] = {}
    for f in rec_files:
        try:
            header = read_header_only(f)
        except Exception:
            continue   # pre-pass is an optimization input, never fatal here
        for p in header.players:
            if p.id:
                ids_by_username.setdefault(p.username, set()).add(p.id)
    rounds: list[dict] = []
    for f in rec_files:
        try:
            rounds.append(parse_round(f, strict=strict, sample_hz=sample_hz,
                                      extra_ids_by_username=ids_by_username))
        except Exception as e:
            if strict:
                raise
            rounds.append({"error": str(e), "file": f.name})
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `venv\Scripts\python -m pytest tests/test_match.py -v`
Expected: PASS — all tests, including
`test_parse_match_real_folder`/`test_cli_round_trip` (skipped if the real
sample folder is absent on this machine — both remain unaffected either
way).

- [ ] **Step 5: Run the full test suite**

Run: `venv\Scripts\python -m pytest -q`
Expected: PASS — no regressions anywhere in the suite.

- [ ] **Step 6: Commit**

```bash
git add recparser/match.py tests/test_match.py
git commit -m "feat: parse_match unions roster ids across a match's rounds (#12.2)"
```

---

### Task 8: Eval re-run + CHANGELOG/docs update

**Files:**
- Run: `eval/run_eval_positions.py` (no code changes)
- Modify: `CHANGELOG.md`
- Modify: `docs/research/phase-3-findings.md` (append a short session note)

**Interfaces:**
- Consumes: nothing new — this task validates and documents the previous
  seven.
- Produces: an eval results JSON in `eval/results/`, a `CHANGELOG.md` entry.

- [ ] **Step 1: Re-run the eval**

Run: `venv\Scripts\python eval\run_eval_positions.py`

Record the printed `attributionPct`, `deathAlignPct`, `spawnCoherencePct`
and compare against the 2026-07-20 baseline (84.39% / 78.12% / 93.1%,
`eval/results/positions-2026-07-20_192042.json`). Expect attribution% to
rise (diagnostic evidence: +53 from union-of-ids, +1 from
recording_player_id, against 1871 roster entries — roughly +2.9 points,
i.e. ~87.2%); death-align and spawn-coherence should not regress (the gate
showed 0/496 rejections on this corpus).

- [ ] **Step 2: Update CHANGELOG.md**

Add a new entry under `## Unreleased`, above the existing "Phase 3 shipped"
entry, in `CHANGELOG.md`:

```markdown
### Positions attribution hardening: issues #11/#12 (2026-07-20)

- `attribute_pawns` gained a round-end-proximity plausibility gate on
  death-time edges (#11): an edge is now also rejected when the candidate
  pawn's trace-end is near round end while the target player's own death is
  not - closing the single-leftover false-positive window where bidirectional
  uniqueness alone could accept a confident but wrong match. Validated
  against the full local corpus: 0/496 currently-accepted death-time edges
  were affected.
- Two new binding-needle sources (#12.1, #12.2): the recording player's own
  id (`header.recording_player_id`, matched via `profile_id`) and the union
  of roster ids a player carries across every round of the same match
  (rosters rotate which id they list per round - findings s4/s6). Diagnostic
  sweep (49 local matches): +1 and +53 additional clean bindings
  respectively.
- Eval (eval/run_eval_positions.py): attribution <FILL IN measured %>
  (<FILL IN a/b>, up from 84.39%), death alignment <FILL IN %> (up from
  78.12%), spawn coherence <FILL IN %> (up from 93.1%).
- Design: `docs/specs/2026-07-20-issue-11-12-positions-hardening-design.md`.
  Diagnostic: `tools/research/scratch_issue11_12_diag.py`.
```

Replace the `<FILL IN ...>` placeholders with the actual numbers from Step
1's eval run before committing — this is the one place in this plan where a
number can't be known ahead of running the code.

- [ ] **Step 3: Append a short session note to the findings doc**

Add to `docs/research/phase-3-findings.md`, after the existing "Session 6"
section (end of file):

```markdown

## Session 7 (2026-07-20) — issue #11/#12 hardening shipped

Implemented from the session-6 findings' own "Known limit" and fix-direction
notes: a round-end-proximity plausibility gate on death-time edges (#11),
plus `recording_player_id` and cross-round roster-id-union binding needles
(#12.1/#12.2). All three validated pre-implementation against the full
local corpus via `tools/research/scratch_issue11_12_diag.py` (0/496 gate
regressions, +1 and +53 recovered bindings respectively) before being
coded — see `docs/specs/2026-07-20-issue-11-12-positions-hardening-design.md`
for the full design and evidence.

Remaining open from #11/#12, not attempted this session: #11's 20-50s
trace-overrun-after-kill / DBNO semantics question (needs footage or a new
controlled recording), and #12's survivor-ambiguity case (needs a new
spawn-side/team-inference signal).
```

- [ ] **Step 4: Commit**

```bash
git add CHANGELOG.md docs/research/phase-3-findings.md
git commit -m "docs: eval results + findings note for issues #11/#12 hardening"
```

---

## Self-Review Notes (for the plan author, not a task to execute)

- **Spec coverage:** #11 core (round-end gate) → Tasks 1-2. #12.1
  (recording_player_id) → Task 3. #12.2 (union-of-roster-ids) → Tasks 4-7.
  Eval + docs → Task 8. All three spec items and the testing/error-handling
  sections are covered.
- **Type consistency:** `bridge_end_s: float | None`, `extra_ids_by_idx:
  dict[int, set[int]] | None`, `extra_ids_by_username: dict[str, set[int]]
  | None` are used with the same names and types everywhere they're
  threaded (Tasks 1/2, 4/5, 5/6/7 respectively).
- **No placeholders** except the eval-number fill-ins in Task 8 Step 2,
  which are explicitly called out as the one value that can't be known
  before running the code.
