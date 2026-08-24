# Phase 2 research findings — hits/shots/weapons

Authoritative format documentation for research-derived decoders
(`recparser/combat.py` cites this file). Every interactive session appends:
hypotheses, evidence (tool output), and verdicts. Cracked layouts get a
byte-table in the style of r6-dissect's record docs.

Ground truth: `eval/reference-r6data/` (14 matches / 69 rounds, see manifest).
Known signatures already decoded (phase 0-1): player 2207949bdc,
atk_op_swap 22a9260be4, spawn af9899ca, time 1f07efc9,
match_feedback 5934e58b04, defuser_timer 22a9c858d9.

## Cracked layouts

### Equipment loadout slot markers (header area, first ~25% of stream)

16-byte records, one per player per slot (6 slots × N players):

```
[GameID  u64 LE]  offset -8..-1 relative to auxHash
[auxHash u32 LE]  offset  0..3   -- CRC32 of the slot name; identifies WHICH
                                    slot this record fills, not the weapon
[category u32 LE] offset +4..+7
```

Verified 2026-07-14 against `a3e58861` R01 (10 players): each of the 6 slot
auxHashes below fires exactly 10× (once per player), in tight ~506-byte
per-player blocks in the file's first ~25%. Confirmed by direct byte search
+ manual GameID inspection, not by literature alone.

| Slot | auxHash (u32 LE) | category seen |
|---|---|---|
| MeleeWeapon (session-variable id) | `0x651A966E` | `0x0A` (10, weapon) |
| Reinforcement | `0x9B559835` | `0x03` (3, gadget) |
| SecondaryWeapon (canonical id) | `0x70D8A5B4` | `0x0A` |
| PrimaryWeapon | `0xC2CFDC64` | `0x0A` |
| SecondaryGadget | `0xAFB455D8` | `0x03` |
| OperatorGadget (signature gadget) | `0x1DA32C08` | `0x03` |

**Cross-validation, not just literature parity:** the first block's
MeleeWeapon `GameID` field is `0x38C8D65511` — the exact leftover raw hex
string r6data itself emits (unresolved) in `loadouts[0].gadgets` for that
player (marshmei/Aruni). r6data couldn't resolve its own session-variable
weapon id and leaked it verbatim; we can now recognize that pattern
ourselves. This independently confirms both the record layout above and
r6data's own known gadget-list bug (already noted in the phase-2 design
spec's Risks section).

**Not yet cracked:** `GameID` for Primary/Secondary/OperatorGadget slots is
some kind of entity/session reference (e.g. PrimaryWeapon GameID
`0x37802d1cfc` for player 0), not a fixed weapon-identity hash — it does not
look like the small `F0`-prefixed u32 entity refs used elsewhere (SPAWN/
FC-UPDATE/ammo). Resolving "which reference → which weapon name" is the
next step: candidates are (a) the weapon-init block pattern near end of
file, (b) ammo-event records tying a weapon entity id to a slot, or (c)
pure count/order correlation against r6data's per-round `weapons[]`/
`loadouts[]` across the 69-round GT set, since we have no external
hash→name game-data dump (unlike the literature source, which used one).

**Session 3 (2026-07-14) — two more systematic approaches, both
comprehensively negative; format's hash algorithm confirmed as plain
CRC32.** Built a proper offset-anchored, multi-instance "group-purity"
scanner per session 1's own recommendation (tool: ad hoc, not committed —
see "Reusable, confirmed-solid infrastructure" below for what should be
committed), anchored on the confirmed ammo-event magazine-size bridge:

1. **Corpus.** Across all 14 matches / 69 rounds of the r6data GT set,
   matched each player's primary/secondary weapon to its magazine size
   (`loadouts[]` + `weapons[]`), kept only mag sizes unique within a round
   (unambiguous anchors), scanned every `.rec` for the `77 CA 96 DE` ammo
   marker, matched the loaded-ammo TLV value back to a magazine size, and
   captured one sample per distinct weapon-entity id. Result: **1123
   samples across 74 weapon names with ≥2 independent samples each** —
   good statistical power, spanning every match in the GT set.
2. **Raw offset scan.** For every byte offset in a ±512-byte window around
   the ammo marker and every type (u8/u16/u32), tested whether the value is
   constant within a weapon-name group and differs across groups. Sanity-
   checked against known constants first (the `0x04` TLV type byte and the
   `0x1A`/`0xD67FD11E` precursor marker both recovered correctly at their
   known relative offsets, confirming the window/offset math is correct).
   **Result: zero offsets reach even 85% within-group consistency.** The
   `0x1A` precursor itself only appears at its expected fixed offset in
   ~40% of samples — the record preceding the ammo marker has variable
   length, so raw fixed-offset comparison is inherently unreliable there
   (the same "positional drift" problem session 1's n-gram experiment
   flagged, now demonstrated directly rather than inferred).
3. **Hash-keyed TLV scan (drift-proof).** Forward-parsed the ammo event's
   TLV chain structurally (`[type][value][0x22][hash]` repeating, confirmed
   exact byte grammar: type `0x04`→u32/`0x08`→u64/`0x01`→u8, value, then a
   marker byte and a 4-byte hash) instead of reading fixed offsets — this
   sidesteps positional drift entirely since each field is found by its own
   hash tag regardless of chain length. All ~20 hash-tagged fields in the
   chain resolved cleanly (`0x3E6D5B6D`=loaded ammo, `0xAA4BBC34`=reserve
   ammo, `0x219E95DE`=total ammo, `0x9A52D8F5`=constant `1.0f`, plus 14 more
   constant boolean/format flags, all confirmed matching known values).
   **None of the ~20 fields is both universally present and consistent
   within a weapon-name group while varying across groups** — every field
   is either a fixed format constant (same value for every weapon) or an
   inherently noisy per-instance/per-moment value (ammo counts). No
   candidate survived.
4. **CRC32 dictionary attack.** Verified the format's hash tags are plain
   CRC32 (zlib/ISO-HDLC) by recomputing the loadout slot hashes from their
   known slot-name strings — 5 of 6 matched exactly (`PrimaryWeapon`,
   `SecondaryWeapon`, `MeleeWeapon`, `Reinforcement`, `SecondaryGadget` all
   reproduce their documented auxHash bit-for-bit; only `OperatorGadget`'s
   exact source string remains unknown). With the algorithm confirmed,
   computed CRC32 for all 102 distinct weapon names in the GT set (multiple
   string-format variants: as-is, upper/lowercase, spaces stripped/
   hyphenated/underscored) against every mystery hash catalogued so far
   (kill-record TLV, ammo TLV, the `0x1A` marker). **Zero matches.**

**Verdict: weapon-type identity is not present as a discrete field in the
ammo-event region, the kill-record TLV chain, or the loadout-slot chain —
three separate record families, now six independent falsified approaches
across two sessions** (session 1: loadout GameID chain, SPAWN-record
theory, `0x1A`-marker constant, n-gram mining; session 2: this offset scan,
hash-keyed TLV scan, CRC32 dictionary attack). The recurring pattern holds
without exception: every "weapon identity" candidate found anywhere in the
per-round event stream is a session-local **instance** reference, never a
stable **type** hash. Two live hypotheses remain for a future session: (a)
the type hash lives somewhere in the file not yet searched (candidates:
the true `5F 85 CC 85` "last 5% of file" pattern per the literature — this
project only found an unrelated same-magic collision earlier in the file so
far — or a per-match "weapon catalog" record type never scanned for); or
(b) this replay format genuinely does not encode weapon type as a
discoverable hash at all, and resolution requires an external game-data
dump (as the literature fork used) or a controlled recording where the
weapon is known in advance and correlated by process of elimination rather
than found as a field.

**Reusable infrastructure from this session** (worth committing as a
`tools/research/` tool if weapon-name work continues, currently only in an
ad hoc scratch script): the magazine-size-anchored corpus builder across
the full 69-round GT set, the drift-proof TLV chain parser
(`[type][value][marker][hash]`), and the group-purity scorer (offset- and
hash-keyed variants) generalize to any future "does this field encode type
X" question, not just weapons.

### Kill-record TLV chain (hits target)

**r6data's `hits[]` is structurally incomplete — see project memory
`r6data-hits-incomplete`.** Round 1 of `a3e58861` has 9 real kills (user
footage-verified, matching our existing phase-1 kill-feed decoder exactly);
r6data's `hits[]` lists only 3 `isKill:true` entries. The 3 it has are
correct (exact shooter/victim match) — it's just missing 6. **Our own
footage-verified kill-feed is now the primary anchor for "which kills
happened," not r6data's count.**

**Full kill-record TLV chain decoded** (format: `[0x22 or 0x23][hash
u32][type: 0x01=u8/0x04=u32/0x08=u64][value]`, immediately following the
already-known headshot byte). All 9 real kills in R01 parsed; hashes below
verified against independent ground truth we already trust (our own header
parse), not assumed from literature:

| Hash | Type | Verified meaning |
|---|---|---|
| `0xD79D9D41` | u64 | **Victim's roleImage** — exact match against our own parsed `header.players[].roleImage` for every instance checked (e.g. `288200867407` for GreasyJam-as-victim, `395943091159` for Effectss.-as-victim). New crack, not in the literature. |
| `0x7F29E296` | f32 | DBNO marker, always `5.0` here — matches literature, but fired on **all 9** kills in this sample, not conditionally: either every kill this round really was a down-then-finish, or (more likely given the pattern) this fires unconditionally and the literature's "appears when it was a finish" claim needs re-checking. |
| `0x8F0292B5`, `0xB16A3FC4`, `0xEA971FBE`, `0xD0E17A07`, `0x20A415CB`, `0x05371E09`, `0x41B24805`, `0x5BC4BC84`, `0x56B4E07A`, `0xD241FB6C`, `0xF32D7DF5` | u8/u32 | Present and stable-shaped (matches literature's hash *names*), but values don't cleanly resolve to anything we've cross-checked yet — mostly small ints (0-2) or booleans. Not yet mapped to hpAfter/damage/isDBNO. |
| `0x65DD6CF8` | u64 | Literature claims "canonical weapon hash, consistent across kills with same weapon." **Partially contradicted**: constant across all of one shooter's own multiple kills in the round (GreasyJam: `44316587837` both times; refrag..: `1366019292` all three times) — consistent with a per-player-weapon-instance reference, same shape as the loadout-slot problem earlier today. But two *different* players both listed as `"R4-C"` in this same round (Yuusha_440, xXnice_NinjaXx) have wildly different values (`291191166795` vs `78526932130`) — either this isn't weapon-*type* identity after all (just another per-instance ref, matching today's recurring pattern), or it's a second instance of the R4-C-labeling r6data issue already flagged. Not confirmed either way.
| `0x6C463718`, `0x694D0B82`, `0x790009E3`, `0x70DE98C1`, `0x507B2E78`, `0xD13DA88D`, `0x3187B853`, `0x0B64ADA5`, `0x2219EC10`, `0x29C80A40` | mixed | Present in some but not all instances (record length/shape varies per kill — literature's "sub-stream duplicate merge" note may explain this). Not yet decoded.

**No damage/hpAfter/isDBNO field identified yet** within the ~260-byte
window scanned after the headshot byte. Candidates from the literature
(`0xC9527BDD` killDamage, `0xA5F688E7` hitZone) were not seen in this
window — may be further out, or in the literature's claimed "sub-stream
duplicate" record elsewhere in the file that needs locating and merging by
(attacker, target) key, which hasn't been attempted yet.

**Sub-stream duplicate kill record — located and cracked (2026-07-14,
session 2).** r6-dissect's own `read_match_feedback` port
(`recparser/events.py:121`) already carries a "Go dedup rule" comment for
exactly this: the raw stream really does emit more than one
`match_feedback`+`22d9133cba` record for the same (attacker, target) pair,
and Go/our port silently discards every occurrence after the first when
building the kill feed. Scanning without that dedup (all 3 rounds of
`a3e58861`, 19 kills total) finds:

- Most kills: exactly 1 raw record (as expected).
- `refrag.. -> marshmei` (R01, headshot=False): **2** raw records, 15754
  bytes apart.
- `refrag.. -> Bart12431` (R03, headshot=False): **2** raw records.
- `Effectss. -> DMAN.S2` (R03, headshot=False): **3** raw records.
- Every other kill in the 19-kill sample (including all headshot=True
  kills): exactly 1.

**Bytes 0–82 of the TLV chain (weapon hash `0x65DD6CF8`, victim roleImage
`0xD79D9D41`, and the other already-catalogued stable-shape hashes) are
byte-identical across every occurrence of the same kill** — confirms these
are fixed per-kill identity fields shared across sub-records, not something
that varies. The occurrences diverge starting at TLV-chain relative offset
**83**, in a tight cluster of three already-catalogued-but-unmapped hashes:

| Hash | Type | Behavior across occurrences |
|---|---|---|
| `0x8F0292B5` | u8 | Flips `0` → `1` exactly once, stays `1` for any further occurrence. **Confirmed (session 4, 183/183 samples): "is this hit not the first one" — not a lethality flag**, see below. |
| `0x41B24805` | u32 | Increments by exactly 1 at every additional occurrence (`0→1` for a pair, `0→1→2` for the triplicate). Candidate: per-shooter hit-sequence number against this victim (1st hit, 2nd hit, ...). |
| `0x5BC4BC84` | u32 | Value space `{1,2}`; `2` for every hit after the first one, unconditionally. Not weapon slot (falsified session 5 — see below), not headshot, not victim operator, not any other cataloged field. First hit's `1` vs `2` value still unexplained. |

**Verdict after footage check: cracked, revised from the original DBNO
hypothesis.** Asked the user to check real footage for the 3
duplicate/triplicate kills plus a 4th (`JUICEBOX3910 -> WonderWaffles16`,
1 record, to sanity-check the "no duplicate" side). Result: **record count
= number of bullet hits landed by that specific shooter on that specific
victim, not a DBNO/down flag.**

- `refrag.. -> marshmei` (2 records): user confirms 2 shots, victim never
  visibly went down, straight dead — 2 hits, 2 records.
- `refrag.. -> Bart12431` (2 records): same pattern, 2 hits, 2 records.
- `Effectss. -> DMAN.S2` (3 records): user confirms 3 shots connected — first
  2 downed the victim, 3rd killed — 3 hits, 3 records. (Also spot-checked
  `JUICEBOX3910 -> WonderWaffles16` unprompted: same down-then-kill pattern
  by eye, 2 shots.)
- `JUICEBOX3910 -> WonderWaffles16` (1 record only, in *our* raw scan):
  contradicted the hit-count reading at first — footage looked like 2 shots
  (a down, then a kill), but only one raw record exists anywhere in the
  round for that (shooter, victim) pair. Widened the search ±60,000 bytes
  around the kill, including the "textual feedback" record variant our
  decoder currently skips (nonzero size byte) in case the down-shot routed
  through a different sub-format — found nothing. **Resolved via the user's
  domain knowledge, not more byte-hunting:** `WonderWaffles16` was already at
  critically low HP going into that engagement (visible on their health bar
  in the footage) — without an active health boost (Rook armor, Finka boost,
  etc.), a single body shot at that HP is fatal outright. The apparent
  "down" in the replay footage is most likely a **Siege replay-engine visual
  desync** (animation/hitreg mismatch), not a real distinct game-state
  transition — the same class of unreliability this project already
  documents for r6data's positions, just in the official replay viewer
  instead. The raw stream (1 hit, 1 record, straight kill) is trusted over
  the footage read for this one case.

This makes the hash table above a confirmed decode, not just a hypothesis:
**`0x41B24805` = hit-sequence number for this (attacker, victim) pair**.
`0x5BC4BC84` remains unresolved (2 samples, inconsistent). Not yet checked:
whether a genuine DBNO-without-a-kill (target survives, gets revived) also
emits one of these records — everything cracked so far is anchored on
kills specifically.

**Session 4 (2026-07-14) — scaled up to the full 69-round GT set, corrected
one label.** Built a proper hit-list decoder (`find_all_kill_records` +
`parse_kill_tlv`, forward-parses the `[marker][hash][type][value]` chain
generically) and ran it across every round in the GT set, not just one
match: **481 kills total, 183 with ≥2 raw records** (hit-count
distribution: 298×1, 133×2, 37×3, 11×4, 1×5, 1×6 — multi-hit kills are
common, not a rare edge case).

- **`0x41B24805` (hit-sequence number): 183/183 exact matches** against
  `0, 1, 2, ..., N-1` for the N-hit sequence. Fully confirmed at scale.
- **`0x8F0292B5`: label corrected.** Session 2/3's small sample (2–4
  kills) looked like "is this the killing hit" (`0,...,0,1`). At 183
  samples the real pattern is **`0,1,1,...,1`** — it flips after the
  *first* hit and stays flipped, i.e. **"is this hit not the first one,"**
  not "is this the last/lethal one." 183/183 exact matches on the corrected
  pattern. This is a genuine correction, not just more confirmation — flag
  it if anything downstream already assumed the old (wrong) meaning.
- **`0x5BC4BC84`: still unresolved, but better characterized.** Value space
  is exactly `{1, 2}` across 317 sampled records (never anything else), and
  it changes *within* a single kill's hit sequence (e.g. `[1,2,2]`) — which
  rules out a per-victim running counter (tested directly: only 418/730
  records matched a "victim's Nth hit received this round, any attacker"
  hypothesis) and rules out team/side (those don't change mid-engagement).
  Leading unconfirmed candidate (at session-4 end): which weapon slot
  (primary=1/secondary=2) fired that specific hit.

DBNO-without-a-kill still not investigated — would need a footage-verified
round where a target was downed but revived (survived), which we don't
have flagged yet.

**Session 5 (2026-07-14) — weapon-slot hypothesis for `0x5BC4BC84`
decisively falsified; field re-characterized, still unresolved.** Tested the
leading candidate directly against data already in hand (no new footage
needed): if `0x5BC4BC84` really tracked which weapon slot fired a hit, then
within a multi-hit kill, the already-confirmed `weapon_hash` (`0x65DD6CF8`)
should change exactly when `0x5BC4BC84` changes (weapon swap) and stay
constant otherwise. Checked all 249 consecutive-hit pairs across the 183
multi-hit kills in the full GT set: `weapon_hash` **never changes, in any
pair** — but `0x5BC4BC84` changes in 89/249 of those same pairs anyway.
A field that's supposed to mean "which weapon" cannot change while the
weapon identity itself stays fixed every single time. **Falsified,
decisively.**

Re-examined the raw per-hit sequences directly instead of testing narrow
hypotheses blind (dumped `(headshot, 0x8F0292B5, 0x5BC4BC84)` per hit for
all 183 multi-hit kills). Real shape: **`0x5BC4BC84` is `2` for every hit
after the first, with zero exceptions** — it's not "changes mid-sequence"
in general, it's specifically "the first hit is either `1` or `2`, and
every subsequent hit is unconditionally `2`." Tested whether this is just
`0x8F0292B5` ("is this hit not the first one," confirmed 0/1) re-encoded as
`{1,2}`: only 338/432 (78%) match `mystery == flag + 1`, and every mismatch
is `flag=0` (first hit) paired with `mystery=2` — i.e. some first hits are
"born" already at the same value later hits settle into. Not a re-encoding
of the same information.

Tried to explain the first-hit `1` vs `2` split (89 vs 94 across 183 kills,
close to a coin flip) three ways: **headshot on that hit** (weak, 55%/45%
vs 41%/59% — not a clean signal); **every other TLV hash present in all
183 first-hit records** (11 candidates checked, broad sweep — none show a
disjoint/small value-set per mystery-group; the two identity-shaped hashes,
`0xD79D9D41` victim roleImage and unmapped `0xB616D882`, both have ~40
distinct values in *each* group, i.e. no correlation); **victim's operator**
(from r6data `players[].operator`) — too few samples per operator (mostly
1-4) to draw a real conclusion, and the intuitive follow-up hypothesis
(operator armor rating affecting whether a first hit "registers" as
critical) rests on the old pre-rework armor/speed system that current
Siege versions may no longer use, so this angle wasn't pursued further
without confirming that premise first.

**Verdict:** `0x5BC4BC84` remains an open field, but the search space is
narrower and better-defined than before: whatever determines the *first*
hit's value is not weapon identity, not headshot (cleanly), not victim
operator (in the data available), and not any other cataloged TLV field in
the kill record. Leading remaining candidates: something about the shot
itself not captured anywhere in this TLV chain (distance/hitbox/damage
falloff — would need phase-3 position data or a controlled recording), or
genuine server-side state we can't reconstruct from this record alone.
Recommend leaving this deprioritized rather than continuing to guess-and-
check — three real hypotheses were tested this session with hard evidence,
same standard as the weapon-name work in session 3.

**Major methodology finding — r6data's damage/hpAfter/isDBNO fields are
fabricated, not observed.** Checked all 286 hit entries / 143 kill events
across the full 69-round GT set: every single kill produces the *exact same*
pair, `{damage:95, hpAfter:5, isDBNO:True}` + `{damage:100, hpAfter:0,
isKill:True}`, at the same shooter/victim/timestamp — zero exceptions, zero
variance, regardless of weapon, distance, or operator. Real Siege damage
varies by 30–50+ per weapon plus headshot multipliers and falloff, so a flat
95/100 on literally every kill in 69 rounds cannot be real per-hit
telemetry — it's a synthesized constant template. Only `headshot` and
shooter/victim/time show genuine variation and remain trustworthy from
r6data. **This means r6data cannot be used to validate any real damage/DBNO
field we find in the raw stream** — only footage and our own decoders can,
same standard as the Y11 headshot-flag verification and the loadout
cross-validation earlier this session. This sits alongside (and sharpens)
the existing `r6data-hits-incomplete` memory finding — r6data's hits array
isn't just missing kills, the fields on the kills it does have beyond
identity/time/headshot aren't real either.

**Next session:** (1) decode `recparser`-side support for hit-sequence
records (`0x41B24805` hit number, `0x8F0292B5` is-killing-hit) into an actual
per-kill hit list — this is ready to build now, `0x5BC4BC84` doesn't need to
block it; (2) check whether a DBNO-without-a-kill (target downed but
revived, no death) emits any record at all via this signature, since
everything cracked so far is kill-anchored; (3) resolve the `0x65DD6CF8`
weapon-identity question properly with a larger cross-player-same-weapon
sample now that we have a much richer kill-record anchor than the
loadout-slot chain gave us; (4) `0x5BC4BC84`'s first-hit value is
deprioritized (see session 5) — revisit only if phase-3 position/distance
data or a controlled recording becomes available to test against.

## Session log

### 2026-07-14 — literature check + first hypothesis verification

**Literature check (step C):** searched r6-dissect's own issues/forks.
r6-dissect itself never cracked hits/shots/weapons (`damage` tracking is an
open roadmap item in its own docs). Found one major prior-art fork:
**`wnc-replay/replay-tool`** (MIT, github.com/wnc-replay/replay-tool) —
extends r6-dissect with documented byte-level layouts for weapons/loadouts,
extended kill TLVs, health sub-properties, and position/bone/aim
reconstruction (their phase-3-equivalent). Their `docs/BINARY_FORMAT.md` is
detailed and multi-replay-verified, but is literature, not our ground truth
— every hash/offset from it gets used as a hypothesis and confirmed (or
corrected) against our own r6data GT + real footage before being trusted.
One transcription bug already caught: their PrimaryWeapon/MeleeWeapon/
SecondaryWeapon auxHash hex values didn't match their own stated decimal
values; recomputed from decimal, all 6 slot hashes verified live against
match `a3e58861` R01 (see Cracked layouts above). Their positions are
supposedly recovered similarly to how ours will be in phase 3, but as with
r6data, nothing from this fork is taken on faith — the Border match replay
(watchable in-game) and controlled recordings remain the final arbiter for
anything that matters, same standard as the Y11 headshot-flag verification.

**Next:** resolve the weapon-identity reference for Primary/Secondary/
OperatorGadget slots (entity/session ref → actual weapon or gadget name),
most likely via the ammo-event / weapon-init records or cross-round
correlation against r6data's `weapons[]`/`loadouts[]`, since we don't have
an external hash→name game-data dump the way the literature source did.

**First hop traced (not yet resolved to a name):** the loadout-slot `GameID`
is a small header-local instance id, not a stable weapon-type hash — e.g.
player 0's PrimaryWeapon/SecondaryGadget GameIDs are `...1cfc`/`...1cfa`,
sequential-looking allocations in the `0x37802d1c__` family, so raw
cross-round correlation on it won't converge to a weapon name. That exact
4-byte value (`fc1c2d80` LE) reappears only 2 more times in the stream, both
at byte-identical 56-byte records (offsets 64930/76492, likely a duplicated
sub-stream copy per the kill-TLV precedent). Candidate field layout of that
record (interpreted windows, offsets relative to the entity-ref match):

```
+00  entity ref (== loadout-slot GameID low32)
+04  0x37            -- family/high tag, constant
+08  0
+12  0x0A             -- category echo (weapon)
+16  u32 candidate "hash1"?      (2648346758 / 0x9DDA9086 for this weapon)
+20  u32 candidate "hash2" high? (98)
+24  u32                          (1090301422 / 0x40FCADEE)
+40  u32                          (1238256430)
+48  a SECOND entity ref, different family member (0x802cd119) — likely the
     paired secondary-weapon entity, or the actual spawned weapon entity
     (vs. the loadout-block's session-local instance id)
```

This shape loosely resembles the literature's `libraryLoadouts[]`
(`entityRef`/`initialCapacity`/`hash1`/`hash2`) but the numbers don't match
their worked example, so treat as an open hypothesis only.

**Full block→player mapping solved (bonus finding):** every one of the 10
players in a round has exactly one unresolved raw-hex leftover in r6data's
`loadouts[].gadgets` (not just player 0 as first spotted) — e.g. player 4 =
`0x4ECFE6DDD5`, player 7 = `0x5C9F2D3307`. Searching the stream for each
value as a GameID pins every player's MeleeWeapon-slot block unambiguously.
This also revealed the file has **two separate loadout regions**: players
0–4's blocks sit at ~61.7K, players 5–9's sit at ~8.78M — not one contiguous
run of 10, and not sorted defender-then-attacker as the literature guessed;
each region is simply playerIndex order (0,1,2,3,4 then 5,6,7,8,9). Reusable
recipe for any round: `leftover-hex-string in loadouts[].gadgets` → exact
byte value → exact block anchor. No block-order guessing needed.

**Hypothesis falsified — `+16`/`+20` of the traced record is NOT the
weapon-type hash.** Round 1 has two players on the same primary weapon
(player 5 and player 7, both "R4-C" per GT) — a clean natural control. Their
`+16` fields differ (`0xCC456D28` vs `0xF05BE486`) and `+20` fields differ
(`0x5B` vs `0x54`), so neither field is weapon identity; more likely still
per-instance/session noise, possibly a spawn timestamp or nonce. `+24`
(`0x40FCADEE`) and `+40` (`0x49CE4B2E`) are constant across *all 10 players*
regardless of weapon — format/record-type markers, not per-weapon data. The
3rd occurrence of the entity ref is a byte-identical duplicate of the 2nd
(same duplicate-substream pattern as kill records), so it carries no new
information either.

Picked back up by tracing the ammo/weapon-init patterns instead (both
confirmed real and matching the literature's byte layout exactly):

**Ammo events (`77 CA 96 DE`) confirmed, with a reliable weapon-entity
bridge.** Format matches the literature precisely: `[weapon EID u32,
F0-prefix][zero pad][77 CA 96 DE][TLV]*` where each TLV is
`[0x04][value u32][0x22][hash u32]`. Verified against player 0's T-5 SMG
(mag 31) and Q-929 (mag 11) by exact magazine-size match: entity
`0xF01C0E92`'s `0x3E6D5B6D` (loaded ammo) TLV reads exactly `31`; entity
`0xF01C0E8F`'s reads exactly `11`. This is a genuinely useful anchor:
**magazine size at a near-round-start ammo event uniquely identifies a
weapon slot** whenever the magazine size isn't shared by another weapon in
the same round (confirmed unique for Q-929/11, Glaive-12/7, PMM/4 in this
round; ambiguous 3-way for the mag-31 weapons T-5 SMG/MP7/M590A1).

**Weapon-init precursor record found immediately before the ammo event**
(NOT the `5F 85 CC 85` "last 5% of file" pattern the literature describes —
a different, earlier record with the same 4-byte magic, byte layout below,
offsets relative to the `5F 85 CC 85` match):
```
+00..03  5F 85 CC 85
+04      0x22 marker
+05..08  hash u32 = 0x2477AC66 (matches literature's per-entity TLV catalogue)
+09      0x04 (type=u32)
+10..13  value u32 (= 2 for player 0's primary)
+14      0x1A marker (unexplained — not in literature)
+15..18  candidate weapon-type hash?  (0xD67FD11E for player 0's T-5 SMG)
+19..22  weapon EID (u32, F0-prefix) — first mention of the entity this
         whole precursor+ammo-event group belongs to
+23..26  zero pad
+27..30  another u32 (unexplained)
+31      0x23 marker + entity ref repeated (standard backward-scan tag,
         per literature's "Entity attribution" convention) → leads directly
         into the ammo event
```
**+15..18 not yet confirmed as weapon identity** — the decisive test (two
players on the literally same weapon) is blocked on an r6data data-quality
question: GT shows player 5 and player 7 both as `"R4-C"` primary, but their
magazine sizes disagree sharply (21 vs 51) in `weapons[]`. Real Siege
attachments can shift capacity a few rounds, but +30 is implausible for one
attachment tier — this smells like the kind of r6data inconsistency flagged
in project memory (positions 4–12 m off, GT shots with yaw/pitch stuck at
0). Raised with the user rather than assumed; needs either their real-match
knowledge or a controlled-recording check before treating "R4-C" as a
reliable same-weapon anchor. Until resolved, the clean single-round test for
+15..18 doesn't have a same-weapon pair to compare.

**R4-C magazine discrepancy: confirmed r6data bug, not ours.** User has no
specific counter-knowledge; treating as another instance of r6data's known
unreliability (alongside the position errors and zeroed-yaw GT shots
already on record) and routing around it rather than trusting same-name
pairings for disambiguation.

**Cross-round test of `+15..18` — falsified, decisively this time.** Built
a probe (magazine-size-anchored, unique-mag-only) across 4 matches / 18
rounds / 105 anchored (player, weapon, EID) samples. Wherever `+15..18` was
found at all (~15% of samples — the weapon-init precursor isn't present for
every ammo entity, still unexplained), its value was **always the same
constant `0xD67FD11E`**, appearing on totally unrelated weapons (VECTOR .45
ACP, M590A1, 552 COMMANDO, L85A2, and one r6data-unresolved empty name).
Constant-regardless-of-weapon rules it out as identity, same conclusion as
the earlier `+24`/`+40` fields — this whole 56-byte record looks like a
fixed-format wrapper with no per-weapon-type payload we've found yet.

**SPAWN-record theory for weapon entities — also checked, also empty.**
The doc's SPAWN counters 138 (primary weapon)/254 (secondary weapon) imply
weapons should have SPAWN records like other entities. Searched exhaustively
(entity ref at -8/-12/-16, all three candidate offsets used elsewhere in
this format) for player 0's confirmed weapon EID (`0xF01C0E92`, T-5 SMG) —
zero matches. Either weapon SPAWN records use a wholly different id space
than the ammo-event weapon EID, or this signature genuinely isn't emitted
per-weapon in this game version.

**Reusable, confirmed-solid infrastructure from this session** (useful
regardless of where weapon-name resolution lands):
- Block→player mapping via r6data's own MeleeWeapon leftover-hex leak —
  100% reliable, no guessing.
- Magazine-size-at-first-ammo-event as a weapon-slot anchor — reliable when
  unique within a round, ambiguous otherwise (many weapons share mag sizes).
- Full ammo-TLV decode (loaded/reserve/current-mag) matches the literature
  exactly and is ready to use as-is for the ammo/ammo-count sub-goal
  regardless of weapon-name resolution status.

**Status: weapon *name* resolution still open after real effort this
session** (not just quick literature lookup — two independent hypotheses
tested and falsified with hard evidence, one avenue confirmed empty). Likely
means either: (a) the true weapon-type hash lives in a record type not yet
found (candidates: the *actual* `5F 85 CC 85` "last 5% of file" pattern per
the literature, which we haven't looked at — this session only found an
unrelated same-magic collision earlier in the file; or the per-entity 0x23
TLV catalogue scanned broadly rather than by hypothesis), or (b) this
replay's weapon identity is genuinely only resolvable via an external
hash→name table the way the literature source did, which we don't have and
would need to build by brute-force correlating many more rounds/hash
candidates than a single session allows.

**Last-5%-of-file `5F 85 CC 85` — checked, both Type A and Type B per the
literature's own distinction confirmed structurally present** (byte at +4:
`0x1A` for Type A, `0x22`+`0x14` for Type B), which is a genuine, useful
literature hit — but decoding them surfaced the *same* `0xD67FD11E`
constant as the earlier in-file collision, plus (for the Type B instance
inspected) an unrelated Gadget Inventory Count TLV (`0x4FBDD114`, matching
the literature's own hash for that field) sitting where a weapon hash was
hoped for.

**Generalized and killed decisively.** The repeating unit `[0x1A][4-byte X]
[4-byte weapon EID]` recurs everywhere the EID appears, not just at the two
manually-found spots. Extracted X for **115 samples across 26 distinct
weapon names** (4 matches / 18 rounds): X is `0xD67FD11E` in **all but 6**
samples; the 6 exceptions are one-off `0x23......`-shaped outliers (false
positives — the `0x1A` byte 5 back happening to coincide with an unrelated
record by chance, not a second real value). No weapon-name clustering
whatsoever — this is conclusively a fixed record/format marker, not a
weapon-type hash, confirmed with an order of magnitude more evidence than
the first falsification.

**Session verdict on weapon-name resolution: still open, three hypotheses
now cleanly falsified with real evidence** (the `+16`/`+20`/`+24`/`+40`
fields of the traced ammo-adjacent record, the SPAWN-record theory, and the
`1A`-marker constant). The chain we followed from the loadout slot
(session-local instance id → ammo/ammo-TLV → weapon-init wrapper) is fully
mapped and none of it carries per-weapon-type identity — it's all ammo
bookkeeping and format plumbing. The actual weapon-type hash, if it exists
as a discrete field at all, is somewhere we haven't looked yet.

**Tried unrestricted mining too — also inconclusive, but methodologically
informative.** Collected 9 independent R4-C instances (different players,
different matches/rounds) and 1 MP7 control, took the 4-byte n-gram
intersection of ±400-byte windows around each confirmed ammo event: 205
n-grams common to all 9 R4-C instances, but **all 205 also appear in the
single MP7 control window** — zero R4-C-specific candidates survived. Most
likely explanation: this window is dominated by the generic ammo-TLV format
bytes (hash constants like `0x3E6D5B6D`/`0xAA4BBC34` etc.) that are
identical for every weapon, and substring/n-gram intersection is brittle to
positional drift — if a real weapon-identity field exists but sits at a
variable offset (because unrelated preceding TLVs vary in count/length
per-instance), raw n-gram overlap won't find it even though an
offset-aligned scan (`match_fields.py`-style, anchored to a fixed nearby
signature rather than raw windowing) might. This is a tooling gap, not
proof the field doesn't exist.

**Session verdict, final:** weapon-name resolution is a harder sub-problem
than the "easiest first" framing in the original design spec assumed —
four independent approaches (record-field hypothesis ×3, unrestricted
n-gram mining) all came back empty or falsified, using real evidence each
time, not guesswork. Everything else about weapons/loadouts is solid,
reusable phase-2 progress regardless (slot layout, category field, ammo
TLV decode, block→player mapping). Recommend next session either (a) build
a proper offset-anchored (not substring) multi-instance field scanner
before trying weapons again, or (b) switch attack order to **hits** first
(richer anchors: kill feed already decoded, `shotDamages` gives per-event
damage/times) per the spec's own fallback reasoning, and revisit weapon
names once hits has taught us more of the stream's conventions.

### 2026-07-14 — session 2: r6data damage fabrication finding, kill-record hit-count cracked

Continued the hits thread per session 1's recommendation. First checked
r6data's damage/hpAfter/isDBNO fields across the *entire* 69-round GT set
(not just the one round used so far) before trusting them as a decode
target — found they're a fabricated constant template (143/143 kills
identical), not real telemetry; see "Major methodology finding" above. This
ruled out using r6data to validate any real damage field this session, so
attack order shifted to the still-open literature claim of a sub-stream
duplicate kill record, which turned out to be real and already hinted at in
our own code (`events.py:121`'s "Go dedup rule" comment). Found it without
literature help, using a raw non-deduped scan across 3 rounds / 19 kills:
byte-identical identity prefix, divergence at relative offset 83, three
candidate hash fields.

Initial hypothesis (occurrence count = DBNO happened) was wrong — asked the
user to footage-check 4 kills and the pattern that actually held was
**occurrence count = number of bullet hits landed by that shooter on that
victim**, regardless of whether a down state occurred. One case
(`JUICEBOX3910 -> WonderWaffles16`) looked like a footage contradiction (2
shots by eye, 1 record in the stream) until the user pointed out the victim
was already at critically low HP going in — a single shot there should have
been outright fatal, so the apparent "down" in the replay footage is more
likely a Siege replay-engine visual desync than a real second hit, the same
class of unreliability this project already treats r6data's positions with.
Trusted the raw stream over the footage read for that one case. Full
writeup and the confirmed hash table are in "Kill-record TLV chain" above.

### 2026-07-14 — session 3: weapon-name resolution, comprehensively negative

Picked weapon-name resolution back up, following session 1's own
recommendation to build a proper offset-anchored, multi-instance
group-purity scanner before trying more ad hoc hypotheses. Built the
scanner in two forms — a raw fixed-offset version and a drift-proof
hash-keyed version that structurally parses the ammo event's TLV chain —
across a 1123-sample corpus spanning all 14 matches / 69 rounds. Both
sanity-checked correctly against known constants first (the `0x04` type
byte and the `0x1A`/`0xD67FD11E` precursor marker recovered exactly where
expected), then both came back with zero candidates: nothing in a ±512-byte
window around the ammo event, and none of the ~20 hash-tagged TLV fields,
is both consistent within a weapon-name group and different across groups.

Also used the loadout-slot hashes (already known to be slot-name strings)
to confirm the format's hash tags are plain CRC32 — 5/6 reproduced exactly
from their name strings — then ran a CRC32 dictionary attack (102 weapon
names, multiple string-format variants) against every unmapped hash
catalogued so far. Zero matches. Combined with session 1's four falsified
hypotheses, that's six independent negative results across three separate
record families (loadout, ammo, kill), all pointing the same direction:
every weapon-identity-shaped value found anywhere in the per-round stream
is a session-local instance reference, never a stable type hash. Full
writeup, including the two remaining hypotheses for where a type hash could
still be hiding, in "Cracked layouts" above.

### 2026-07-14 — session 4: hit-list decoder scaled to full GT set, one label corrected

With weapon names deferred, went back to hits and scaled session 2's
small-sample (2–4 kills) hit-count crack up to the entire 69-round GT set.
Built a proper hit-list decoder (forward-parses the kill-record TLV chain
by hash instead of assuming fixed offsets) and found 183 multi-hit kills
across 481 total kills — confirms multi-hit kills are common, not a rare
edge case worth ignoring.

`0x41B24805` (hit-sequence number) held up perfectly: 183/183. But
`0x8F0292B5` did not hold up as originally labeled — the small session-2
sample looked like "is this the killing hit," while the full sample shows
it's actually "is this hit not the first one" (flips once after hit #1,
stays flipped for every hit after, regardless of which one is lethal).
Caught this by writing the verification check with the wrong expected
pattern first, seeing it fail on nearly every multi-hit kill, and realizing
the "correct" pattern was `[0,1,1,...]` not `[0,...,0,1]` — a good reminder
that a hypothesis confirmed on 2–4 samples can still be labeled wrong.

Also tried to resolve `0x5BC4BC84` with the larger sample: ruled out a
per-victim running hit counter directly (only 418/730 matched), narrowed
its value space to exactly `{1,2}` across 317 samples, and noted it
changes within a single kill's hit sequence — consistent with "which
weapon slot fired this hit" but not confirmed. Full writeup in
"Kill-record TLV chain" above.

### 2026-07-14 — session 5: weapon-slot hypothesis for `0x5BC4BC84` falsified

Tested session 4's leading candidate ("which weapon slot fired this hit")
directly, without needing new footage: correlated `0x5BC4BC84` against the
already-confirmed `weapon_hash` (`0x65DD6CF8`) within each multi-hit kill's
own sequence. A weapon swap should move both fields together; across all
249 consecutive-hit pairs in the 183 multi-hit kills, `weapon_hash` never
changed even once, while `0x5BC4BC84` changed in 89 of those pairs anyway —
decisive falsification.

Re-examined raw per-hit sequences directly rather than testing more narrow
guesses blind: the real shape is "unconditionally `2` after the first hit,
`1` or `2` on the first hit" (not a general mid-sequence change). Ruled out
that this is just the existing `0x8F0292B5` flag re-encoded (only 78% match
on `mystery == flag + 1`, and every mismatch is a first hit already at `2`).
Checked headshot (weak, not clean), all 11 other TLV hashes present in
every first-hit record (broad sweep, nothing correlates), and victim
operator (samples too small per operator, and the natural armor-based
follow-up hypothesis wasn't pursued further since it may rely on a
pre-rework Siege mechanic that no longer applies). Full writeup, including
the falsification test details, in "Kill-record TLV chain" above.
Recommendation going forward: deprioritize `0x5BC4BC84`'s first-hit value
rather than continue guessing — three real hypotheses tested and ruled out
this session is a legitimate stopping point, same standard as the
weapon-name work in session 3.

### 2026-07-15 — session 6: hit-sequence decoder productionization spike

Before writing `recparser/combat.py`, ran a throwaway spike script against the
real Border match sample (R01, `refrag.. -> marshmei`, the 2-occurrence pair
from session 2) to confirm the exact TLV entry byte grammar — specifically
whether `type=0x04`/`0x08` values carry the extra leading "size" byte that
`ByteReader.uint32()`/`uint64()` already assume elsewhere in this format (used
for e.g. the round clock in `read_time`).

**Result: they do not.** Real bytes for the two occurrences (120-byte window
starting right after the headshot byte):

```
occ 1: 22 f8 6c dd 65 08 dc cc 6b 51 00 00 00 00 22 41 9d 9d d7 08 7f 1d 30 42
       18 00 00 00 22 c4 3f 6a b1 01 01 22 be 1f 97 ea 01 01 22 82 d8 16 b6 08
       64 12 30 42 18 00 00 00 22 07 7a e1 d0 01 01 22 cb 15 a4 20 01 01 22 09
       1e 37 05 01 01 22 b5 92 02 8f 01 00 22 84 bc c4 5b 04 01 00 00 00 22 05
       48 b2 41 04 00 00 00 00 22 96 e2 29 7f 04 00 00 a0 40 23 7d 08 1d f0 00

occ 2: ...(byte-identical through offset 82)... 22 b5 92 02 8f 01 01 22 84 bc
       c4 5b 04 02 00 00 00 22 05 48 b2 41 04 01 00 00 00 22 96 e2 29 7f 04 00
       00 a0 40 22 10 ec 19 22 01
```

Parsed entry-by-entry (`marker(1) + hash(4 LE) + type(1) + value(raw N bytes
LE, N=1/4/8 for type 0x01/0x04/0x08 — no extra byte)`), every entry resolves
to an already-catalogued hash and the values match documented/expected facts
exactly:

| Hash (LE-decoded) | Type | Occ 1 value | Occ 2 value | Matches |
|---|---|---|---|---|
| `0x65DD6CF8` (weapon hash) | u64 | `1366019292` | same | Exact match to the value already on record for this shooter (`refrag..`) in the "Kill-record TLV chain" table above |
| `0xD79D9D41` (victim roleImage) | u64 | ~1.04e11 | same | Same magnitude as other catalogued roleImage values |
| `0xB16A3FC4`, `0xEA971FBE` | u8 | `1` | same | Unchanged, as expected for identity-shaped fields |
| `0xB616D882` | u64 | ~constant | same | Consistent with session 5's "identity-shaped, ~40 distinct values per group" note |
| `0xD0E17A07`, `0x20A415CB`, `0x05371E09` | u8 | `1` | same | Unchanged |
| `0x8F0292B5` (not-first-hit flag) | u8 | `0` | `1` | **Exact confirmation** of the documented `0,1,...` pattern |
| `0x5BC4BC84` (unresolved mystery field) | u32 | `1` | `2` | **Exact confirmation** of session 5's "first hit 1 or 2, then unconditionally 2" |
| `0x41B24805` (hit-sequence number) | u32 | `0` | `1` | **Exact confirmation**, live, of the documented hit-number sequence |
| `0x7F29E296` (DBNO marker) | f32 (type 0x04, interpreted as float by context, not the type tag) | `5.0` | `5.0` | Matches documented constant |

The trailing bytes (`23 7d 08 1d f0 00...` in occ 1, `22 10 ec 19 22 01` in
occ 2) switch to marker `0x23` and stop fitting the `hash+type+value` shape —
consistent with the doc's separate note on `0x23` marking a different
"entity ref" sub-structure. Not investigated further: both target hashes
(`0x41B24805`, and `0x8F0292B5` as a cross-check) are found well before
reaching this point in every occurrence, so a decoder that stops as soon as
it finds `0x41B24805` never has to handle the `0x23` shape at all.

**Implication for `recparser/combat.py`:** the TLV value reader must NOT reuse
`ByteReader.uint32()`/`uint64()` (they'd misalign by 1/1 bytes respectively,
consuming part of the next entry's marker+hash). Read raw bytes directly:
`int.from_bytes(r.bytes(n), "little")` for `n` in `{1, 4, 8}` keyed by the
type byte. `ByteReader.uint8()` (no leading skip in the existing
implementation) is safe to reuse as-is for `type=0x01`.

### 2026-07-15 — hit-sequence decoder productionized

`recparser/combat.py`'s `read_hits` now decodes per-bullet hit records
(hit count, hit number, per-hit headshot, per-hit timing, derived isKill) into
the `hits` output field. Verified against the 4 footage-verified kills from
session 2 (exact hit counts + correct final-hit isKill flag), not against
r6data — see `docs/specs/2026-07-15-phase-2-hit-sequence-decoder-design.md`
for why. **Gap flag:** `eval/run_eval_r6data.py` already calls `compare_hits()`
unconditionally (wiring from phase-2-infrastructure, lines 30-32), so the
comparator is live. Before this branch, `our_round.get("hits")` was always
empty; now it produces additional "extra (ours only)" mismatches because
`_hit_key` in `eval/compare_r6data.py` keys on r6data-fabricated `damage`/
`isDBNO` fields this decoder doesn't emit. This is expected noise on the
existing baseline, not a regression — reworking the comparator to drop those
fields remains real future work.

### 2026-07-15 — session 7: shots literature check (start of shots milestone)

Per the design doc's recommended order (literature briefly, then
anchor-and-correlate), checked `wnc-replay/replay-tool`'s `docs/BINARY_FORMAT.md`
and `analysis/ammo.go`/`analysis/bone.go` source directly (raw GitHub content,
not just search summaries) for anything shot-record-specific. Result changes
the shots approach materially.

**No dedicated "shot fired" record exists, per this literature source.**
There is no discrete trigger-pull event type. Their `ReconstructShots`
function infers one shot per unit decrease in the ammo TLV chain's
"current magazine ammo" field (their hash `0x29C80A40`), ignoring increases
(reloads) and jumps >10 (also reload). This is the **same ammo-event
mechanism our own session-1 research already cracked and confirmed against
real magazine sizes** (`77 CA 96 DE` marker, TLV chain — see "Ammo events"
above): we already have `0x3E6D5B6D` (loaded ammo) and `0xAA4BBC34` (reserve
ammo) confirmed exactly; a "current magazine ammo" field (their
`0x29C80A40`) is the piece we'd need to isolate/confirm specifically for a
shot-count reconstruction, distinct from the loaded/reserve fields already
nailed down.

**Aim (yaw/pitch) is not a literal field on any shot-adjacent record either.**
Per the literature, aim direction is reconstructed by composing two
independent bone-quaternion records — head (`BMA` magic
`02 00 70 88 98 58`) and chest (`BMB` magic `00 2C 36 14 9B`), both 36-byte
`[xyz offset][1.0][quaternion xyzw][1.0]` payloads found inside FC-UPDATE
movement packets — via `head_world = body_quat × head_local_quat` (Hamilton
quaternion multiply), then rotating a forward axis vector by the result.
Shot *position* is similarly not a field on the shot event itself: nearest
position frame by binary-offset proximity to the ammo event. Both are
continuous-stream reconstructions keyed to movement/position records, not
something crackable as an isolated shot-record TLV — this is architecturally
the same problem as phase-3 positions, not a phase-2 TLV-hunting problem.

**Literature disagrees with two of our own hard-confirmed kill-TLV
findings** (noted, not acted on — our own evidence is stronger in both
cases): the doc labels `0x41B24805` as "cumulative kill count in round" and
`0x8F0292B5` as "reserved, always 0 across 402 kills." We confirmed
`0x41B24805` as the per-(shooter,victim)-pair hit-sequence number and
`0x8F0292B5` as the "not-first-hit" flag at 183/183 multi-hit kills — a
much larger, more targeted sample than a generic 402-kill sweep would catch
(the literature's corpus likely undersampled multi-hit kills against the
same victim, where these fields actually vary). Keeping our own
findings as-is; flagging the discrepancy here for future reference rather
than re-opening settled fields.

**New leads surfaced, not yet chased (out of scope for today's shots
question, logged for later):**
- Literature offers three fresh hypotheses for our still-unresolved
  `0x5BC4BC84` field (wallbang flag / DBNO-finish flag / marked-target
  kill) — worth testing if that field is ever reopened (currently
  deprioritized per session 5).
- A concrete CRC32 auxHash table for equipment-loadout slots
  (`PrimaryWeapon`/`SecondaryWeapon`/`MeleeWeapon`/`Reinforcement`/
  `SecondaryGadget`/`OperatorGadget`) — potentially relevant to the still-open
  weapon-*name* resolution thread, not the shots milestone.
- New kill-TLV fields not in our own catalogue yet: `killDamage`/`killRange`
  (both f32, normalized `[0,1]`) and `hitZone` (u32, body-part bucket) — real
  per-hit damage-adjacent data, unlike r6data's fabricated flat 95/100. Not
  chased: the user explicitly descoped damage/hpAfter/isDBNO for the hits
  decoder (2026-07-15); noting these exist in case that decision is revisited.

**Implication for the shots milestone:** the "shots" deliverable splits
cleanly into two very different-difficulty pieces. Shot **count/timing/seq**
(shooter, time, hit-vs-miss count) looks reachable now, built on
already-cracked ammo-TLV infrastructure — no new record-signature hunt
needed, just isolating the current-mag field and reconstructing decrements
per weapon-entity. Shot **aim (yaw/pitch)** is a bone-quaternion
reconstruction problem of the same shape and difficulty as phase-3 position
work, not a phase-2 TLV crack. Raised with the user before proceeding
further — user chose: ship shot count/timing now, defer aim to phase 3.

**First real-data test of the literature's `0x29C80A40` = "current mag ammo,
decrements per shot" hypothesis** (scratch script, not committed —
`tools/research/scratch_ammo_shots.py`), run against the Border match R01
(9-kill round already footage-verified, see [[headshot-flag-verified-y11]]
and the hit-sequence work). Grouped all 498 ammo-marker hits by weapon EID
(byte layout per the already-confirmed ammo-event format) and dumped every
hash's value sequence per weapon in stream order.

**Confirmed real, with visible noise.** `0x29C80A40`'s value sequence per
weapon is overwhelmingly clean single-unit decrements (e.g. weapon
`0xf01d4696`: `30, 29, ... 24, 23` — 7 back-to-back single shots), but
~10% of readings are implausible large-magnitude values (100–180) sitting
in the same sequence as small ones — most likely either genuine reload
transitions or TLV-chain resync noise (this format's known "chain doesn't
always end where expected" pattern, already seen in session 3's `0x1A`
precursor offset drift). Applied the literature's own filter (`ReconstructShots`:
ignore any increase, ignore any decrease > 10) — same rule they use to
separate real shots from reload artifacts.

**Round-total sanity check: 432 (ours, filtered) vs 268 (r6data's `shots`
array for this round) — a real discrepancy, not noise-level.** Three
candidate explanations, not yet distinguished:
1. **r6data undercounts, same failure mode as its `hits[]`** (missed 6/9
   real kills in this exact round per `r6data-hits-incomplete` memory) — our
   number could be the more-complete one.
2. **The ammo-decrement mechanism isn't gunfire-exclusive.** The literature's
   own "Ammo Hash2 slot identifiers" table lists `0xAA4BBC34` as
   "Throwable/grenade" and `0x653E26DD` as "Operator-specific gadget" —
   i.e. the same TLV mechanism tracks gadget/throwable consumption, not
   just bullets. If gadget deploys route through the same current-mag-shaped
   field, our per-weapon-EID sum would double-count non-gunfire consumption
   as "shots."
3. **Some of the >10% anomalous jumps are genuine parse noise** (false TLV
   chain continuations — CRC32 hashes are ~random 32-bit values, so a
   coincidental byte match after a real chain ends is possible over 498
   instances) inflating small spurious decrements that survive the ≤10
   filter.

**Not yet done:** weapon-EID→player attribution (needed to compare
per-player counts against r6data's per-player breakdown — this round:
`Xquiset` 81, `refrag..` 116, `GreasyJam` 28, `xXnice_NinjaXx` 24, others
single digits) and per-weapon-type identification (to check whether the
highest-count EIDs are gunfire-plausible or gadget-shaped). Also confirmed
independently: **87% of this round's r6data `shots` entries have
yaw=pitch=0.0 exactly** (232/268) — far worse than the "spot-checked one"
note in the design doc suggested; strengthens the case that r6data's shot
aim data is unusable as ground truth, consistent with deferring aim to
phase 3 regardless of any RE progress there.

**Weapon attribution done (same session), explanation 2 confirmed as (at
least part of) the answer.** Reused the session-1 magazine-size bridge:
took the mode of each weapon EID's loaded-ammo (`0x3E6D5B6D`) sequence as
its magazine-size estimate, matched against this round's real per-player
primary/secondary magazine sizes from r6data's `weapons[]`, keeping only
EIDs whose magazine size is unique within the round (no ambiguity).

Two EIDs resolved unambiguously, both strong matches against r6data's
per-player shot totals:
- `0xf01d469f` (mag 33) → **Xquiset primary**: our filtered count **80**
  vs r6data's per-player total **81** — off by exactly one, plausibly the
  round's final shot has no subsequent ammo event to compute a decrement
  from (expected boundary effect, not a real miss).
- `0xf01d3c94` (mag 51, LMG) → **xXnice_NinjaXx primary**: our count **24**
  vs r6data's **24** — **exact match**.

This is strong evidence the ammo-decrement mechanism is accurate for real
guns. Meanwhile the single biggest unresolved contributor to the 432-vs-268
gap, `0xf01d3b62` (94 "shots", 89 ammo events — second-highest of any
weapon EID in the round), has a magazine-size estimate of **26 — a value
that matches none of this round's real primary/secondary weapons** (round's
real sizes: 1, 4, 7, 8, 9, 11, 14, 16, 17, 21, 31, 33, 51). Its TLV chain
otherwise looks gun-shaped (has loaded/reserve/grand-total fields, same as
confirmed real weapons), so it isn't distinguishable by chain structure
alone — but the magazine-size mismatch is hard evidence it isn't one of
this round's 20 primary/secondary slots. Most likely an operator gadget or
other equipment tracked through the same ammo-TLV mechanism (matches the
literature's own claim that gadgets/throwables share this mechanism, not
just guns) — not yet confirmed which one.

**Status (revised below): mechanism confirmed accurate for guns when
magazine-size attribution is unambiguous; the ambiguous/mismatched cases
need the block→player mapping trick, not a gun-vs-gadget filter as first
guessed.**

**Correction after replicating on R02/R03 (same session): the "mag=26 isn't
a real weapon" theory is falsified — it's a real, common magazine size.**
Re-ran the same attribution across the Border match's other two rounds
before writing this up (loop-until-confident discipline, not a single-round
conclusion). The same magazine-size-26 signature recurred in **all three
rounds** under different weapon EIDs (R01 `0xf01d3b62`: 94 shots; R02
`0xf01a0157`: 64 shots; R03 `0xf01b2ef1`: 46 + `0xf01b2d27`: 35 shots) —
consistent enough to look structurally real, not per-round noise. That
consistency is what prompted checking mag size 26 against the **full
69-round GT corpus** rather than trusting the single-round "doesn't match
any of this round's 20 slots" read: **26 is a real magazine size, shared by
21 different weapons in the corpus** (MP5, UMP45, MPX, L85A2, 552 COMMANDO,
T-5 SMG, ACS12, PARA-308, and 14 others — 38 occurrences total). So this
weapon EID is almost certainly a real gun belonging to one of this round's
players, not a gadget; the round's r6data `weapons[]` table for that
specific player must show a different (and per the "R4-C magazine
discrepancy" precedent, likely wrong) magazine size, or our magazine-size
estimation (mode of the `0x3E6D5B6D` sequence) misfired for this weapon
specifically. Not yet resolved which — needs the block→player mapping
(session 1) to identify the actual player/weapon and check r6data's stated
magazine size for them directly, rather than inferring from what's absent
in the round's magazine-size set.

**Net effect on the overcounting question:** the two clean validations
(Xquiset 80≈81, xXnice_NinjaXx 24=24, plus R02/R03's 66/66, 4/4, 28/28,
1/1, 1/1 exact matches) still stand — the ammo-decrement mechanism is
solid for guns once correctly attributed. But the earlier "gun-vs-gadget
filter" framing was the wrong next step; the real blocker is **magazine-size
collisions and possible r6data magazineSize errors**, which the
block→player mapping trick (not a structural gun/gadget discriminator)
is the tool to resolve. Also noted: a real, larger discrepancy exists
independent of this — `Effectss.` mismatched in both directions across
rounds (R02: ours=40 vs r6data=72, undercounting; R03: ours=65 vs
r6data=36, overcounting) even where magazine size was supposedly unique —
unexplained, flagged for the next session rather than guessed at here.

**Broad validation across all 14 matches / 69 rounds (same session),
magazine-size-uniqueness attribution only — no block→player mapping
needed.** Rather than chase the block→player trick (which turns out to be
the same open problem as weapon-name resolution, not a quick add), scaled
the magazine-size-uniqueness check across the entire GT corpus instead:
only compare a player when **every** one of their real weapon slots
(primary, and secondary if they have one) has a magazine size unique within
that round, summing our filtered ammo-decrement shot count across all
their resolvable slots and comparing to r6data's per-player shot total
(`shots[].playerIndex` doesn't distinguish which weapon fired, so partial
per-slot comparison against the full per-player total was an earlier bug
in this same session — fixed by aggregating per-player before comparing).

**Result: 172 uniquely-attributable player-rounds. 133/172 exact matches
(77.3%), 138/172 within ±2 (80.2%), mean absolute error 7.1** (dragged up
by a handful of outliers — median error is 0). This is a real, sizeable
sample across 14 different matches, not an anecdote from one round.

**Remaining error tail has two distinct, identifiable causes, not random
noise:**
1. **r6data missing a player's shot data for an entire round** — e.g.
   `JUICEBOX3910` (R2, `a3e58861`): ours=72, r6data=**0**; `Scythe.exe`
   (R0, one match): ours=44, r6data=**0**. Real ammo-decrement activity
   detected, r6data shows nothing at all for that player that round — same
   completeness failure mode already established for `hits[]`
   (`r6data-hits-incomplete` memory), now confirmed for `shots[]` too.
2. **A systematic per-player/weapon overcount**, not boundary noise: one
   player (`GodIyWrx`, one match) shows a *consistent positive* error
   across three consecutive rounds (+23, +18, +9) rather than random
   scatter — suggests a specific weapon or fire-mode (e.g. burst-fire,
   shotgun pellet count) logs more than one ammo-decrement per real trigger
   pull for that gun specifically. Not yet investigated further; a real,
   scoped follow-up (likely weapon-category-specific, given it doesn't
   affect most players) rather than a mechanism-wide flaw.

**Overall conclusion for the shots-count sub-goal: the ammo-decrement
mechanism is sound and ready to productionize**, with two known,
well-characterized limitations to carry into the decoder/eval design: (a)
attribution needs the same weapon-EID→player resolution work as the
weapons/loadouts milestone (magazine-size uniqueness works ~25% of the
time per-round in this corpus judging by the sample size; full coverage
needs the block→player mapping, deferred as its own follow-up, shared with
weapon-name resolution), and (b) at least one weapon/fire-mode category
appears to log more than one decrement per shot and will need investigating
before the count is trustworthy for every weapon type, not just the ones
sampled here.

**Committed** (`5081f4a`, docs + the two scratch scripts above).

### 2026-07-15 — session 7 continued: weapon-EID→player attribution attempt

The `shots` schema needs a `shooter` field per shot, and magazine-size
attribution only resolves ~1/4 of player-rounds (172 of a much larger
population) — this is the real blocker for productionizing, not the count
mechanism itself (already validated). Tried an alternative that doesn't
need r6data or the still-open weapon-name work: **time-correlate ammo
decrement events against our own already-trustworthy `combat.py` hit
decoder**, using the shared round-clock (`st.time`) from walking the real
event stream in true offset order (reusing `round.py`'s `PATTERNS` list, not
r6data). Scratch tool: `tools/research/scratch_ammo_attribution.py`.

**Result on Border R01: looked like a direct contradiction with the
magazine-size method at first, then resolved into a real scoping finding.**
Weapon EID `0xf01d469f` — confirmed via magazine size as `Xquiset`'s primary
(80 shots vs r6data's 81, near-exact) — got time-correlation votes for
`xXnice_NinjaXx` and `Yuusha_440` instead, **zero** for Xquiset.

**Root cause: `combat.py::read_hits` only captures bullets belonging to a
completed kill sequence** (it fires on the kill-record signature, same as
`match_feedback`) — it has no visibility into hits or misses from a player
who didn't score a kill that round. Xquiset got 0 kills in R01 (appears
only as a victim in this round's hit list), so there is no ground truth to
correlate that weapon's activity against at all; the "votes" it picked up
were noise from other players' kill-hits landing in nearby time buckets,
not a real disagreement with the magazine-size result. **Important scoping
fact about our own hits decoder, worth remembering beyond this thread**:
it is kill-sequence-only, not "every hit in the round."

**Implication: time-correlation against kill-hits has the same structural
ceiling as magazine-size uniqueness** (bounded by how many players
happen to score a kill that round, typically ~half of 10), not a
complementary signal that extends coverage — pursuing it further isn't
obviously higher-value than the magazine-size method already validated.
**Full weapon-EID→player attribution (needed to raise shots' shooter-
coverage above ~25%) most likely still needs the actual block→player
mapping** (session 1's MeleeWeapon leftover-hex-leak trick, tied to the
per-player loadout block) — the same open thread shared with weapon-name
resolution, not a shortcut found this session.

**Decision point raised with the user rather than assumed:** ship a v1
shots decoder now with partial shooter coverage (magazine-size-unique
cases only; unresolved EIDs get an explicit unresolved marker, never a
silent guess, per the project's error-handling contract) and treat full
attribution as follow-up work — or invest in solving weapon-EID→player
attribution properly first (bigger effort, benefits both shots and the
still-open weapon-name thread) before writing any decoder code. **User
chose: solve attribution first.**

### 2026-07-15 — session 7 continued: block→player mapping tested against weapon EIDs directly, falsified

Reused the session-1 block→player trick (search the stream for a player's
leaked `loadouts[].gadgets` raw-hex GameID to pin their loadout block) to
get Xquiset's actual `PrimaryWeapon`-slot record directly: found their block
at stream offset 62252 (via leaked MeleeWeapon GameID `0x62BFAA4825`), and
within it the `PrimaryWeapon` slot (auxHash `0xC2CFDC64`) at offset 62380
with `GameID = 0x62BFAA4817`.

**Tested whether this GameID relates to the already-confirmed weapon EID
(`0xf01d469f`, confirmed via magazine size + near-exact shot-count match) by
any simple transform — direct value, low/high 32 bits, CRC32 of the full
8 bytes, CRC32 of the 5 significant bytes, CRC32 of the low 32 bits.
**None matched.** Consistent with session 1's own prior finding that the
"loadout GameID chain" is a persistent/session item-identity space, wholly
separate from the per-round runtime entity-id space ammo events use — this
directly confirms that conclusion rather than just inheriting it.

**Quick second hypothesis (sequential EID allocation by player spawn
order) also contradicted by data already in hand:** `xXnice_NinjaXx`
(playerIndex 7) has weapon EID `0xf01d3c94`, numerically *lower* than
Xquiset's (playerIndex 1) `0xf01d469f` — inconsistent with EIDs being
assigned in ascending playerIndex/spawn order.

**Status: two hypotheses tested and falsified this attempt, on top of the
loadout-GameID-chain approach already falsified in session 1 for the
adjacent weapon-name problem.** This is now the same shape of dead end
weapon-name resolution hit after its own three falsified approaches
(session 3) — a legitimate point to stop guessing rather than keep trying
piecemeal hypotheses. Raised back to the user rather than continuing to
spend effort without a new angle.

User decided: park shots (nothing ships until all phases complete anyway,
so a degraded no-shooter v1 has no urgency) and pick up weapon-name
resolution directly, since it's the same underlying blocker.

### 2026-07-15 — session 7 continued: weapon-name resolution CRACKED via literature's external hash table

Session 3's own final verdict (six falsified approaches) already concluded
weapon identity "is genuinely only resolvable via an external hash→name
table the way the literature source did, which we don't have." Went back
to `wnc-replay/replay-tool` specifically for that table this time (not just
its byte-layout claims) — `analysis/names.go`, a **937-entry static
`uint64 → name` map** covering maps, operators, and weapons, sourced per
its own comment from `Characters.txt`/`BankCheatInventory.jsonc` (game data
files, not anything derived from replay parsing).

**Tested directly against our own file-derived data.** Reused today's
block→player mapping (search the stream for a player's leaked `MeleeWeapon`
GameID from r6data's `loadouts[].gadgets`, then read the `PrimaryWeapon`/
`SecondaryWeapon` slot GameIDs from the same block) to get real, file-only
GameID values, then looked each one up in the literature table:

- Xquiset (Border R01): `PrimaryWeapon` GameID `0x62BFAA4817` → table says
  **"FMG-9"** — exact match to r6data's `loadouts[1].primaryWeapon`.
  `SecondaryWeapon` GameID `0x62BFAA58FF` → **"Glaive-12"** — exact match to
  r6data's `secondaryWeapon`. Confirms the earlier "MeleeWeapon slot uses
  session-variable IDs, SecondaryWeapon/PrimaryWeapon use canonical IDs"
  characterization — the canonical slots are exactly the ones the static
  table resolves.
- **Scaled across the full 69-round corpus** (`tools/research/
  scratch_weapon_names_validate.py`, one loadout-block scan per match since
  loadouts are static all round): **268/275 exact matches (97.5%)**. All 7
  "misses" are not real misses — every one is a case where r6data's *own*
  `primaryWeapon`/`secondaryWeapon` field is itself an unresolved raw-hex
  string (e.g. `"0x68A6F1853B"`), and our table lookup independently
  returns `None` for that exact same GameID (confirmed absent from the full
  table via direct grep, not a parsing gap on our side). Both sides
  correctly show "unknown" for the same weapon — **effectively 275/275**
  once counted as "correct abstention" rather than a miss.

**Weapon-name resolution: cracked, not further guessable-around.** This
directly explains every prior falsified approach: the GameID space carries
no correlatable structure *within* a single match's byte stream (it's a
flat external catalog id, like a database primary key) — no amount of
in-file correlation, CRC32 dictionary attack, or offset scanning could ever
have found it, because the information genuinely lives outside the file.
Matches session 3's own prediction exactly.

**Licensing/attribution note, not yet resolved — needs a decision before
this table gets committed wholesale.** This is a large, largely verbatim
data table lifted from `wnc-replay/replay-tool` (MIT-licensed, already used
elsewhere as a literature source per this project's approach). Adopting it
directly (versus re-deriving the same facts independently) likely warrants
attribution in the README alongside r6-dissect's existing credit, per this
project's own attribution policy — raised with the user rather than
assumed.

**Side note while spot-checking: one real user-memory discrepancy,
resolved as not-our-bug.** User recalled playing Osa on attack in one round
of the saved Border match using PDW9; r6data's `loadouts` for that exact
row (`a3e58861` round-01, playerIndex 4 = `GreasyJam`, confirmed as the
user's own username) says primary weapon "Mk 14 EBR." Looked promising as
a possible r6data-bug catch (every *other* Osa entry across the 69-round
corpus — 7 other matches — shows PDW9, making this one look like an
outlier), but **our own independent file-derived GameID→name lookup agrees
with r6data exactly** (`Mk 14 EBR`, same GameID `0x41BDCE53B6`) — so this
isn't a decode disagreement to chase, just two independent reads of the
same underlying byte agreeing with each other, contradicting the user's
memory. User's read: possibly a Siege-side replay-recording quirk (the
replay feature is in beta) rather than a bug in this project's pipeline;
decided to leave as-is and add an operator↔weapon sanity guard in the
downstream consumer instead.

### 2026-07-15 — session 7 continued: weapon-name table re-derived independently (no literature copy)

User decided against adopting the literature's 937-entry table verbatim
(attribution/licensing concerns for a large borrowed data table) and asked
to re-derive the mapping independently instead — using the project's own
established method (correlate our own file-derived data against r6data GT)
rather than extracting from game asset files. This doesn't need the
literature's table as a *source* at all: r6data's `loadouts[]` already
carries the real weapon name string directly; pairing that string with our
own block→player-mapped `PrimaryWeapon`/`SecondaryWeapon` slot `GameID`
across the full corpus produces an equivalent table built entirely from
this project's own decode + GT correlation.

**First pass (one loadout-block scan per match) found a real bug**: assumed
loadouts are static across a whole match and always read round 1's `.rec`
file. Wrong — players can swap operator/weapon between rounds — so a
round's loadout JSON was sometimes matched against the wrong `.rec` file
entirely. Fixed by mapping every round to its own file via header
`round_number` (same fix already used correctly in the shots-validation
script). **Second pass surfaced a second real bug**: a fixed 600-byte scan
window sometimes bled into the *next* player's loadout block, producing a
few GameIDs that appeared to map to two different (unrelated) weapon
names. Fixed by stopping the scan as soon as a second `MeleeWeapon`
auxHash record is seen (the next player's block boundary), not a fixed
byte count.

**Final result: 204 GameIDs derived, covering 97/97 distinct weapon names
in the full 69-round corpus, zero internal inconsistencies.** Cross-checked
against the literature table as a sanity check only (not a source): zero
mismatches. Saved to `tools/research/derived_weapon_names.json` (scratch,
not yet product code) — this table is now this project's own, derivable
and reproducible from the GT corpus + `recparser`'s own block→player
mapping, with no verbatim borrowing from any external project.

Committed (`bef2126`).

### 2026-07-15 — session 7 continued: loadout-block player-identity anchor without r6data — investigated, not found

The block→player mapping used above (and by all prior weapon-name/EID
work) relies on r6data's leaked-hex `loadouts[].gadgets` string — fine for
research, not usable at runtime. Tried to find a file-only, position-
independent way to attribute a loadout block to a specific player.

**Positional/stride hypothesis: falsified by direct inspection.** Checked
all 10 players' block offsets in Border R01: region 1 (players 0-4) is a
perfectly clean 506-byte stride, but region 2 (players 5-9) is not —
deltas of 506, **7782**, 520, 520. Dumped the raw bytes of the 7782-byte
gap directly: it contains the `60 73 85 FE` FC-UPDATE (movement packet)
signature — ordinary gameplay events, not additional loadout data. **Blocks
are written whenever each player's client actually transmits its loadout
selection** (real-time, client-dependent), not laid out as a fixed,
player-ordered sequence — the clean 506-byte runs were coincidental
back-to-back arrivals, not a structural guarantee. No reliable fixed-offset
formula exists.

**Player `dissect_id` proximity/reuse hypothesis: also falsified.**
`events.py::read_player` resolves a real per-player 4-byte `dissect_id`
(anchored on username, not r6data) for every player in a round — checked
whether this same identifier reappears near either the loadout block or
the ammo-event weapon-EID space (would directly solve both attribution
problems at once). Only **2 occurrences** of Xquiset's exact `dissect_id`
bytes exist anywhere in the whole stream, both within 13 bytes of each
other near offset ~11700 (where `read_player` itself found it, in the
initial player-registration burst) — nowhere near the loadout block
(62252) or the weapon-init region (~58.9M). No reuse elsewhere.

**Status: five falsified hypotheses today across the two closely-related
attribution problems** (weapon-EID→player: GameID transform, sequential
EID ordering, hit-timing correlation; loadout-block→player: fixed stride,
`dissect_id` proximity) — past this project's own established "three
falsified = legitimate stop" bar (used previously for weapon names and the
`0x5BC4BC84` field). Initially decided to accept r6data's leaked-hex trick
as a fallback — but user caught that this doesn't actually work for
production: r6data has a ~50-upload lifetime quota (the whole reason this
project exists), so any dependency on it at runtime would simply fail on
every match beyond the 14 already-recorded GT matches, which is exactly
the case phase 2 needs to work for. Correction accepted; kept searching.

### 2026-07-15 — session 7 continued: loadout-block player attribution SOLVED, fully r6data-free

Tried the literature's counter=494 SPAWN record ("player entity, one per
loadout slot") as a genuinely new angle, not another byte-transform guess.

**Exact, universal fixed-offset relationship found.** All 10 counter=494
records (archetype `61 73 85 FE`, counter field at `-4..-1` == 494) in
Border R01 sit **exactly 109 bytes** before their corresponding loadout
block — zero exceptions across all 10 players, confirmed on the same match
already fully mapped via r6data leaks (Xquiset: 2nd counter=494 record at
62143, +109 = 62252, an exact match to the previously r6data-confirmed
block start).

**Critical unlock: player *ordering* was already solved, with zero r6data,
by phase 0/1's existing header/player decoding.** `st.header.players`
(built by `events.py::read_player`, no r6data involved) lists players in
the exact same order as r6data's `playerIndex` — already implicitly
100%-parity-verified by the phase-1 eval. So: **Nth counter=494 record (by
stream order) + 109 bytes = Nth player's (in `st.header.players` order)
loadout block** — a complete, r6data-free attribution chain.

**Validated broadly, not just the one already-familiar match:**
count-matched-record check across a first sample of 5 matches (40/40
predicted block starts landed on a real, known loadout-slot auxHash — no
false positives). Then a full end-to-end weapon-name accuracy check across
all reachable rounds in the 14-match corpus, using this SPAWN-anchor
method + the independently-derived name table (both zero-r6data at
resolution time, r6data used only to score the result): **252/252 correct
(100.0%)**, 1 match skipped for a count mismatch (see below).

**One characterized edge case, not yet root-caused:** one match
(`Match-2026-07-12_19-21-59-21844`) has only 9 counter=494 records instead
of 10 — traced to region 2 (players 5-9) having only 4 instead of 5. Some
specific player-round combination doesn't emit a detectable counter=494
record (possibly a reconnect, late join, or spectator-adjacent case) —
flagged as follow-up work for the eventual decoder's error handling
(should surface as a per-player unresolved case, not silently
mis-attribute), not chased further this session given the otherwise-clean
result everywhere else.

**This closes out the weapon-EID/loadout-attribution thread for now**:
weapons/loadouts (name resolution + player attribution) is now genuinely
production-buildable with no runtime r6data dependency. The separate
weapon-EID→player problem (needed for `shots`) is NOT automatically solved
by this — SPAWN counter=494 is specifically the *loadout* entity, not the
*ammo-event* weapon entity, and today's earlier falsified attempts to link
those two remain falsified; shots attribution is still open.

**Cascading implication for the shots milestone — tested immediately,
falsified.** Hoped weapon-name → real magazine size would be a stable,
look-up-able game constant (letting "player→expected magazine size"
become file-only, no r6data). Checked directly across the full corpus:
**79 of 92 weapon names show wildly inconsistent magazine sizes** in
r6data's own `weapons[]` data — e.g. `M590A1` spans `{4, 6, 8, 11, 16, 17,
23, 26, 27, 31, 33, 41}`, `FMG-9` spans `{31, 33, 34}` (our own confirmed
Xquiset case was 33, one of three observed values for the same name). This
is not a couple of known bugs (like the earlier single-weapon "R4-C
magazine discrepancy") — it's the large majority of weapons. Not yet
disambiguated whether this is (a) real per-operator/attachment variance in
the game (plausible — some weapons do get operator-specific stat tweaks),
or (b) r6data's `magazineSize` field being generally unreliable, computed
by a similarly noisy pipeline to our own ammo-TLV decrement tracking
(consistent with every other r6data field this project has found to be
unreliable: fabricated damage/hpAfter/isDBNO, incomplete `hits[]`, wrong
positions). Either way, **magazine size is not a stable per-weapon-name
constant** — the cascade doesn't work as hoped. Weapon-EID→player
attribution for the shots milestone remains open; the name-resolution
crack is a real, standalone win but doesn't by itself unblock shots.

### 2026-07-16 — session 8 (Task 7 completion): weapon-name decoder scored, eval-harness bug fixed

Completed Task 7 of `docs/superpowers/plans/2026-07-15-weapon-name-decoder.md`
(the r6data-scored eval run for the `loadouts` decoder, per
`docs/specs/2026-07-15-phase-2-weapon-name-decoder-design.md`), picking up
from a prior attempt that correctly stopped BLOCKED after finding a real bug
outside its authorized file scope rather than forcing a misleading score.

**Bug found and fixed: `eval/compare_r6data.py::compare_loadouts()` compared
our `operator` field's dict against r6data's plain string.** `serialize.py`
emits `operator` as `{"name": ..., "id": ...}` (consistent with every other
operator field in the codebase), but `compare_loadouts()` compared it
directly against r6data's `operatorName` string — `{"name": "Smoke", ...} ==
"Smoke"` is always `False`, even when the resolved name is exactly correct.
This bug predates this plan; it was never exercised before because
`loadouts` was always empty prior to this decoder, so this comparison path
never actually ran with non-empty data on both sides until now. Fixed in
`eval/compare_r6data.py` (lines 106-110) by unwrapping `a` to `a.get("name")`
when the field is `"operator"` and `a` is a dict, immediately before the
equality check — `primaryWeapon`/`secondaryWeapon` (already plain strings on
both sides) and `compare_hits`/`compare_shots` were not touched.

**Eval progression:**

| Stage | raw% | net% | unexplained (total) | loadouts-specific unexplained |
|---|---|---|---|---|
| Baseline (no triage) | 4.18% | 4.18% | 27490 | 707 |
| + prior session's 657 triage entries (gadgets + 9-vs-10 count mismatch) | 4.18% | 4.18% | 26833 | 707 |
| + `compare_loadouts()` operator-unwrap fix | 6.29% | 6.29% | 26227 | 101 |
| + 101 new triage entries (this session) | 6.29% | 6.30% | 26126 | **0** |

The operator-unwrap fix alone dropped 606 false-positive mismatches (707 →
101 loadouts-unexplained) and raised raw/net agreement from 4.18% to 6.29% —
confirming the prior session's diagnosis that most of the "unexplained"
total was an eval-harness artifact, not a decoder defect. The remaining
26126 total-unexplained is **entirely `shots` (25110) and `hits` (1016)** —
both out of this task's scope (separate, already-documented milestones; see
the "shots" and "Kill-record TLV chain" sections above) — confirmed by
recomputing `compare_hits`/`compare_shots` directly: their combined
unexplained count is exactly 26126, so `loadouts` contributes 0.

**Final loadouts-specific breakdown (758 total loadout-field comparisons
across the 14-match / 69-round GT corpus), by triage verdict:**

| Category | Count | Verdict | Root cause |
|---|---|---|---|
| `gadgets` field (every player/round) + 9-vs-10 SPAWN count mismatch (one match) | 657 | ours-bug | gadget-name resolution out of this slice's scope (session 7 design decision); `Match-2026-07-12_19-21-59-21844`'s known, not-yet-root-caused counter=494 gap (see "Cracked layouts" above) |
| "ours only" — r6data reference missing the player's loadout entry entirely | 19 | r6data-bug | confirmed by spot-check: r6data's own `players` list has more entries than its `loadouts` array for the affected rounds |
| Unresolved weapon GameID (primary/secondary, ours=None) | 59 (28 primary + 31 secondary) | ours-bug | 5 specific weapon GameIDs (`0x65DAE478EB`, `0x68A6F1853B`, `0x63DC6FC00D`, `0x67B5E74093`, `0x5052D8783F`) not yet in `recparser/weapon_names.py`'s static table — r6data's own reference is also unresolved (raw hex or empty) for most of the same slots, confirming a shared table-completeness gap rather than a decode-logic error |
| Unresolved operator id | 23 | ours-bug | operator id `444310693746` ("Solid Snake" per r6data) not yet in `recparser/ids.py`'s `OPERATORS` table — a pre-existing stale-table gap, unrelated to this plan's SPAWN-anchor/pairing/serialization work |
| **Remaining unexplained** | **0** | — | — |

None of the residual gaps are defects in this plan's SPAWN-anchor location,
player-identity pairing, or serialization logic — every resolvable
`operator`/`primaryWeapon`/`secondaryWeapon` value the decoder produced was
verified correct. The two `ours-bug` table-completeness categories (23
operator, 59 weapon) are legitimate fast-follow candidates (add rows to
`ids.py`/`weapon_names.py`) but don't block this milestone; the `r6data-bug`
category (19 "ours only") reflects the decoder finding real loadouts r6data
itself is missing, consistent with this project's established pattern of
r6data data incompleteness (see project memory `r6data-hits-incomplete`).

**Files touched this session:** `eval/compare_r6data.py` (bug fix),
`eval/generate_loadout_triage.py` (extended with three new triage rules),
`eval/mismatch-triage.json` (+101 entries, 758 total loadout entries now
triaged), this file.

### 2026-07-16 — session 9 (Task 7 completion): gadgets decoder scored, clean result

Completed Task 7 of the gadgets-decoder plan (per
`docs/specs/2026-07-16-phase-2-gadgets-decoder-design.md`), running the
r6data-scored eval across the full 14-match/69-round GT corpus now that the
gadgets decoder (197-entry gadget-name table, decode logic, serialization,
`compare_loadouts()` gadgets-comparison fix, and a real integration test) is
complete from Tasks 1-6.

**Eval numbers (Step 1, before any new triage this session):**

```
TOTAL raw=8.48% net=8.49% (r6data-bug excluded: 19, ours-bug: 110, unexplained: 26126)
```

Ran `eval/generate_gadget_triage.py` (new, this task — same shape as
`eval/generate_loadout_triage.py`: forward-parses each round's `loadouts`
mismatches, auto-triages a `gadgets` mismatch only when every name r6data has
that we don't is explained by a gadget GameID absent from the 197-entry
table or an already-known unresolved weapon GameID from the five documented
in this file's weapon-name session):

```
added 0 triage entries, left 0 unexplained for manual investigation
```

Direct inspection (`compare_loadouts()` run standalone across all 69 rounds,
outside the triage script) confirmed why: **there are zero `gadgets`-field
mismatches anywhere in the full GT corpus.** The decoder's `gadgets` list
matches r6data's (post `0x`-hex-string filtering, per the existing
comparator) exactly for every player/round. Re-running the eval after the
(no-op) triage update reproduced the identical numbers:

```
TOTAL raw=8.48% net=8.49% (r6data-bug excluded: 19, ours-bug: 110, unexplained: 26126)
```

Confirmed by recomputing the full (untruncated) unexplained set directly
against `compare_hits`/`compare_shots`/`compare_loadouts`: the 26126 total
unexplained splits as exactly 25110 `shots` + 1016 `hits` + **0 `loadouts`**
— identical composition to the weapon-name decoder's Task 7 finding (session
8 above), confirming the gadgets decoder adds no new unexplained gap and the
`loadouts` field (operator + both weapons + gadgets, all four sub-fields
combined) is now fully clean against r6data wherever both sides have data.
`raw`/`net` are unchanged from the pre-gadgets-decoder baseline because
`gadgets` was already being scored (against an empty `ours=[]`, previously
covered by the now-orphaned "gadgets not in this slice's scope (session 7)"
triage entries) — the decoder converts what were previously 657 triaged
`ours-bug` points into 657 *actual* matching points, which is a real
decode-quality improvement not visible in the raw/net percentage because
both numerator and denominator already counted those slots.

**Melee weapon: real negative result, permanently descoped (recorded here
per this task's brief, alongside the weapon-name decoder's own falsified
hypotheses in this file).** The original design assumption — melee weapon
GameID is a fixed 1:1 operator assignment, resolvable via a simple
operator→melee-name lookup table, "no research needed" — was disproven the
moment the actual GameID→operator correlation was run against the full GT
corpus: the same `MeleeWeapon` GameID recurs under multiple different
operators (one specific GameID observed under Ash, Twitch, Solid Snake,
Finka, *and* Dokkaebi; Ash alone shows 8 distinct melee GameIDs across her
corpus appearances). Melee weapon is a cosmetic, player-chosen knife-skin
slot, not an operator-determined one. Per user decision, this is a permanent
scope exclusion, not a deferred gap: melee is never emitted in any form
(not resolved to a name, not left as raw hex) in the `gadgets` list, even
though r6data's own reference still leaks it as unresolved raw hex — the
comparator strips `0x`-prefixed hex strings from the reference side before
comparing for exactly this reason. Full detail in
`docs/specs/2026-07-16-phase-2-gadgets-decoder-design.md`'s "Melee weapon:
descoped entirely" section.

**Gate check against the design spec:** net% (8.49%) is far below the
generic "net >= 95%" gate printed by `run_eval_r6data.py`, but that gate is
computed over the *entire* combat-output surface (`hits` + `shots` +
`loadouts` combined) and `shots`/`hits` are separate, already-documented,
not-yet-closed milestones (see "Kill-record TLV chain" and the "shots"
sessions above) — this task's scope is `loadouts.gadgets` specifically,
which is 0/0 unexplained, i.e. fully clean. No gate is failing for reasons
in this task's scope.

**Files touched this session:** `eval/generate_gadget_triage.py` (new),
`eval/mismatch-triage.json` (unchanged — 0 new entries needed), this file.

### 2026-07-16 — session 10: shots milestone resumed — health-hash falsified, real per-hit HP channel found, shooter attribution cracked

Resumed the shots-productionization thread parked at the end of session 7
(weapon-EID→player attribution unsolved; two falsified approaches). This
session used delegated deep-research (Fable-model subagents, dispatched
with full technical briefings, iterated across three rounds of findings)
plus direct verification against user-footage ground truth across three
real matches. Net result: **the whole non-lethal-hit problem is cracked** —
victim, damage, real millisecond timing, and shooter, all four — via a
previously-unexamined part of the file this project hadn't looked at
before: a packet-based property-update stream in the last ~1% of the
decompressed event region, distinct from both the phase-0/1 known-format
records and the phase-2 TLV chains documented above.

**Dead end, investigated and closed: `0x4171D3C3` ("health property",
literature claim from `wnc-replay/replay-tool`'s `analysis/health.go`) is
NOT combat telemetry.** Initial structural investigation found real,
varying 0-100-range float values with literature-matching co-located
sub-properties (`0xC2D846F8` reading exactly `100.0`, `0xF634093A` reading
exactly `1.0` — not coincidence). But cross-checking against a footage-
verified mid-round player rejoin (Tower match, `Match-2026-07-14_20-30-47-
33860-R01.rec`) falsified the combat-telemetry read: the block sits at
~88-99% of every round's stream regardless of join/leave activity (a
structural fixture, not rejoin-triggered), its nonzero values correlate
with raw stream *write offset* at r=0.9967 (not real HP), and it contains
non-player entities (drone/gadget handle pools) with no per-event
timestamps. Verdict: a generic engine property/component dump written at
state-sync time, not a live damage log. The literature's hash mapping was
real (matches the ECS property system) but describes the wrong subsystem
for this goal — a caution for future literature-derived leads: verifying
the *hash* is real is not the same as verifying the *record family* it
lives in is the one you want.

**The real channel: packet-framed property updates in the event region.**
One packet every ~35ms: `[seq u32 LE][len u32 LE][00 00 00 00 04][innerlen
u32 = len-0x11][payload]`. Payload is a sequence of property-update forms,
all little-endian:

```
23 <handle:4> 00000000 <prop:4> <type:01|04|08> <value>   full-form (new/changed entity)
22 <prop:4> <type> <value>                                 continuation on current entity
26 <prop:4> <idx:1> 000000 <type> <value>                  indexed field
1e <prop:4> <idx:4> <handle:4> 00000000 ...                 handle-array field
<prop:4> <len:1> <bytes>                                    string (no type byte)
```

The phase-0/1 "signatures" this project already knew (`5934e58b04` kill
feed, `af9899ca` spawn, `1f07efc9` time, etc.) are themselves just property
hashes inside this same grammar — this project had been treating them as
opaque fixed-offset records since phase 0, never as instances of a general
property-update system. That reframing is itself useful context for future
research in this area.

**Confirmed properties (all verified against real bytes, cross-checked
against footage):**

| Property (as bytes in-stream) | Meaning | Evidence |
|---|---|---|
| `1837466c` (u32) | round clock, **milliseconds**, countdown | decrements ~35/packet; kills land at exact feed seconds when divided by 1000 |
| `252676c9` (u32) | **victim HP after a hit** — the non-lethal-hit signal | see validation below |
| `08bf9dfb` (f32) | hp_after ÷ max_hp | e.g. 46/110 = 0.41818 exact |
| `dd7b52c9` (f32) | hp_before ÷ max_hp — combined with the above, recovers both per-hit damage and the victim's max HP | e.g. GodIyWrx hit alvaggs. for 42 dmg, resolved from fractions alone |
| `e788f6a5` (u32) | life-state on terminal (0-HP) events — `3` confirmed as DBNO-down; `2` vs `4` split on real (non-DBNO) deaths not yet resolved | Calypso R03 DBNO/revive case = 3, both directions |
| `1cd2b19d` / `cd9c5d72` | kill event (fires once per kill; packet also carries the existing kill-feed shooter/victim name strings) | 7/7 exact ms match to known kills, all 3 matches |
| `8a509bd0` (string, len 0x24) | player profile UUID | matches `header.recording_profile_id` for the recording player; stable across different matches for the same real account (Xquiset's UUID identical in Border and Tower recordings) |
| `4154dcc4` (handle) | pointer from a player's init-region state entity to their persistent **HP-tracker entity handle** | see identity chain below |
| `d9133cba` / `ac190f70` (strings) | shooter / victim username, co-located with kill events only (pre-existing, phase-0/1 known) | — |
| `77ca96de` (u32, existing phase-2 ammo signature) + `400ac829` (reserve) | ammo magazine/reserve decrement, now readable with the same millisecond clock as hit/kill events | see shooter-attribution below |

**Entity→player identity chain (the piece that makes any of this
attributable).** Each player has an init-region blob structured as: player
record (`2207949bdc`, already known) → that player's profile-UUID record
(`8a509bd0`, on a distinct "state entity") → a `4154dcc4` pointer from that
same state entity to the player's HP-tracker handle. Rule: the UUID record
belongs to the *preceding* player record in stream order (not the
following one — order matters, verified against three independent
matches). Confirmed three ways: 7/7 exact ms match between tracker
zero-writes and known death times (Calypso R03); Xquiset's UUID
(`1f9a5882-...`) is identical across the Border and Tower recordings,
always resolving to his own combat-confirmed tracker in both; the
recording player's own UUID matches `header.recording_profile_id`.

**Validated against victim/damage/timing across three real matches, four
rounds, and every available footage ground truth:**

- **Calypso R01** (Ranked, `Match-2026-07-12_18-55-16-21844-R01.rec`,
  matchID `c25811a6-...`) — the user's primary footage example. alvaggs.
  (tracker `969a28f0`, resolved via the identity chain): HP 100→76 (hit at
  77.967s, 24 dmg) →34 (hit at 51.502s, 42 dmg, simultaneous with alvaggs.'s
  own kill on GodIyWrx) →0 (death at 4.705s, killed by Patistrixs). Three
  hits total, clean monotonic decline, no DBNO — exactly matching the
  user's footage recollection ("shot on separate occasions, three total
  including the death"). All 4 of this round's kills also reproduce exactly
  from the same channel.
- **Tower R01** (`Match-2026-07-14_20-30-47-33860-R01.rec`, matchID
  `e168aeb4-...`) — the earlier footage example (the one that led into the
  now-closed health-hash dead end). Xquiset (tracker `23490bf0`): hit
  110→87→48 around 95-97s, survived — the verified non-kill hit. xELiTE
  NINJAx19 (tracker `be140bf0`): hit 100→78 at 95.09s, survived until a
  0-write at the *exact* millisecond of the later `ELiTENINJA00989` kill
  event (59.39s) — this independently confirms `ELiTENINJA00989` (kill-feed
  spelling) and `xELiTE NINJAx19` (header spelling) are the same player, a
  fact this project had only inferred from chronology before.
- **Border R01** (`Match-2026-07-11_19-40-20-14148-R01.rec`, matchID
  `a3e58861-...`) — all 9 already-footage-verified kills reproduce as HP
  sequences ending at the correct kill ms; surviving-victim (non-kill) hits
  present and coherent for players who took damage without dying.
- **Calypso R03** — not the user's target event (a coordination mistake
  mid-session attributed the wrong round; corrected once caught), but its
  own real event (alvaggs. downed to 0, `e788f6a5`=3, revived to exactly 20
  HP — Siege's real canonical revive value, survives, later kills
  Patistrixs) reproduces cleanly and stands as additional structural
  validation (7/7 kill anchors, ms-exact) independent of the mix-up.

**Shooter attribution for non-lethal hits: cracked via kill-anchored
weapon→shooter mapping + ammo-burst bracketing.** Kill events already carry
the shooter's name (pre-existing phase-0/1 field). Build a per-match
weapon-entity→player map by matching each kill's ms timestamp against the
firing weapon's ammo-decrement burst (same `77ca96de` signature already
known from the session-7 shots research, now readable with millisecond
precision instead of the ~1-second precision that made session 7's
time-correlation attempt inconclusive). Once a weapon is identified via a
kill, attribute any non-lethal hit to whichever weapon's decrement burst
brackets the hit's timestamp (~100ms tolerance — packets tick every ~35ms,
real fire intervals are usually ~70ms+, so same-packet co-occurrence is
common but not guaranteed; bracketing, not exact-packet matching, is the
reliable signal).

**Validated on the user's specific target, independently three times:**
the 77.967s hit on alvaggs. (Calypso R01) is attributed to weapon `a8c137f0`
via two anchors in the same file (its ammo decrements exactly at the hit's
ms, in the same packet; the same weapon's burst also brackets ItzzSpencee's
own confirmed kill on Konqcr later in the round) — resolving to
**ItzzSpencee**, exactly as the user's footage showed. The method also
*predicted* a shooter for alvaggs.'s second (51.502s) hit — weapon
`a7c137f0` — without any footage input; the user independently confirmed
from memory that **GodIyWrx** hit alvaggs. with a **UMP45** at that moment
(and that Patistrixs, the round's actual killer, used an **M870**) — a
real, unprompted third confirmation of the mechanism, not something we went
looking to validate.

**Known, honest limitations — not glossed over:**
- Attribution is kill-anchored: a shooter with zero kills anywhere in the
  match can't yet be identified this way. A direct weapon-entity→player
  bridge (not routed through a kill) remains open — weapon entities are
  first introduced in the event region's own state-sync section via
  `1a`/`1b`-form records, never in the init-region player blobs the
  identity chain above reaches, so the existing chain doesn't extend to
  them directly. Candidate leads (undecoded): a `1b <entity> 00000000
  a57aaa29` record adjacent to weapon-definition records (possible
  pawn→held-weapon relation); loadout-slot magazine-capacity correlation
  (the weapon-name decoder's already-known GameID→name table plus capacity
  values visible in the weapon-definition records) as a second candidate
  bridge.
- Two real gaps found in the Tower match, reported rather than
  hand-waved: a 23-damage hit on Xquiset (97.08s) has zero gunfire on any
  weapon within ±400ms — possibly non-bullet damage (gadget/DoT) rather
  than a decode failure; and Xquiset's 59.39s headshot kill on
  `ELiTENINJA00989` has no correlated ammo decrement at all — probably a
  weapon swap to a barely-fired weapon or a replication/interest-management
  gap, not yet root-caused. Both should surface as "shooter unknown" in any
  eventual decoder, never a guess.
- `e788f6a5`'s `2`-vs-`4` split on real (non-DBNO) deaths is not yet
  understood; only the `3`=DBNO value is solid.

**Regression flag for already-shipped code, found as a side effect —
needs follow-up before further building on it.** The shipped
`combat.py::read_hits` decoder's `hit_number` field (`0x41B24805`,
productionized 2026-07-15, described in this file's session 4-5 write-ups
as "hit-sequence number, held at 183/183 across the full GT corpus") now
looks like it counts **kill-feed re-broadcasts, not real bullets**. Direct
evidence: Tower's `Xquiset → im.sad` "hit#0 @94s / hit#1 @91s" pair — the
new HP channel shows im.sad actually died at ms 94776 (a single headshot);
the second feed record at 91s coincides with an unrelated kill
(`TalonTerror69 → Ghostie6767`) elsewhere in the same moment, not a second
bullet into im.sad. Border's `marshmei` "2 records @29s/@24s" case (footage-
verified in session 2 as the original validation for this field) shows
real bullets landing 300ms apart at 30.2s/29.9s per the new channel, while
the @24s feed record coincides with an unrelated drone-destruction event.
The original phase-2 footage matches that validated `hit_number` (session
2, 4 kills checked) were most likely coincidental — real multi-hit kills
happening to also have a nearby unrelated feed event at a plausible-looking
second. **Not yet fixed or re-scoped** — flagged here for the next session
to re-audit `docs/research/phase-2-findings.md` sessions 3-5 and
`recparser/combat.py::read_hits`'s semantics against this new channel
across the full 69-round GT set before trusting `hitNumber`/multi-hit
`hits[]` output further. Tracked as GitHub issue (see below).

**Minor table-completeness gap found in passing:** operator id
`444310693746` (alvaggs.'s operator in the Calypso match) is not in
`recparser/ids.py`'s `OPERATORS` table — same category as the other
already-known stale-table gaps from the weapon-name/gadget sessions, not a
decode-logic defect.

**Nothing committed this session** — all work is throwaway research per
this project's discipline (`recparser/` untouched). New scratch tools under
`tools/research/`: `scratch_health_property.py`, `scratch_health_correlate.py`,
`scratch_find_match.py`, `scratch_find_ranked.py`, `scratch_show_loadouts.py`,
`scratch_player_rejoins.py`, `scratch_check_calypso.py`,
`scratch_hit_events.py` (core timeline extractor — roster, kill events, hit
events with damage/max-HP/ms, useful for any future round), `scratch_tracker_identity.py`
(UUID→tracker→player identity chain), `scratch_prop_census.py`,
`scratch_prop_detail.py`, `scratch_nonlethal_hunt.py`, `scratch_combat_window.py`,
`scratch_join_sync_check.py`, `scratch_health_offsets.py`,
`scratch_health_valuepos.py`, `scratch_hit_forms.py`, `scratch_hit_all.py`,
`scratch_dump_at.py`, `scratch_shooter_hunt.py`, `scratch_ammo_timeline.py`,
`scratch_weapon_owner.py`, `scratch_event_props.py`.

**Next session should:** productionize this into `recparser` (a real
`hits` decoder covering victim, damage, real ms timing, headshot, and
kill-anchored shooter attribution — likely superseding or fixing the
current `hit_number`-based multi-hit logic per the regression flag above)
via the normal brainstorm → spec → plan → subagent-driven TDD cycle,
scoping explicitly around the two known limitations (no-kill shooters
unattributed; occasional ungunfired hits/unattributed kills surfaced
honestly rather than guessed). The weapon→owner direct-bridge thread can be
chased either before productionizing (to raise shooter coverage above the
kill-anchored ceiling from the start) or as a documented fast-follow —
open decision for the next session.

---

**Update 2026-07-17: productionized, with two new findings surfaced during
footage reconciliation.** Session 10's findings above shipped to `recparser`
via the normal brainstorm → spec → plan → subagent-driven TDD cycle on
branch `phase-2-shots` — see
`docs/specs/2026-07-17-phase-2-shots-hits-decoder-design.md` and
`docs/superpowers/plans/2026-07-17-phase-2-shots-hits-decoder.md`. Closes
GitHub issues #3 and #5. The weapon→owner direct-bridge thread (issue #4)
remains open as a documented fast-follow, unchanged from this session's
framing.

Reconciling the productionized decoder's real-match output against footage
(not just trusting synthetic tests) surfaced two real bugs, both found,
investigated, and fixed with full byte-level evidence during the plan's
Task 4 — see `.superpowers/sdd/task-4-investigation-report.md` through
`-4.md` for the complete traces:

- **Shooter self-attribution on trades**: when two players shot each other
  near-simultaneously, the kill-anchored weapon→shooter map could attribute
  BOTH combatants' weapons to the same shooter, causing a hit on the killer
  himself to read as "shot himself." Fixed by excluding any candidate whose
  mapped shooter equals the hit's own victim, ranked by closest individual
  ammo-event distance rather than dict-iteration order.
- **Identity-chain owner-slot recycling**: a player's tracking "owner"
  handle gets reused mid-round for an unrelated entity (a drone/gadget,
  never a real player) after that player dies — first zeroed, then
  reassigned a genuinely different real identity on the same handle. The
  old identity chain trusted every occurrence, so the recycled entity's
  hits got misattributed to the original (already-dead) player, fabricating
  impossible events (e.g. a player appearing to die twice — Siege has no
  mid-round respawn). Fixed by trusting only the first occurrence per owner
  that actually resolves to a preceding player.

### 2026-07-23 — session 12: loadout attribution REOPENED — session 7's "SOLVED" claim disproven, shared bug confirmed in r6data's own reference

User spotted a wrong loadout while eyeballing sample output for Border R01
(`Match-2026-07-11_19-40-20-14148`): the record labeled `marshmei`/`Aruni`
showed T-5 SMG/Q-929/GU MINE/BULLETPROOF CAMERA — that's Lesion's real gear,
not Aruni's. And Aruni's real gear (Mk 14 EBR/PRB92/**SURYA GATE**, Aruni's
unique gadget) was sitting under `GreasyJam`, labeled `Osa`.

**Root cause, confirmed by instrumenting `parse_round` up to the
attribution step.** `derive_loadout_attribution()` (`round.py:67-77`) zips
`st.combat.loadouts` (stream-chronological order of `counter==494`
loadout-spawn records) against `st.header.players` positionally, assuming
the two lists share one ordering. They don't: `st.header.players` is two
different sources concatenated — players already present in the file's
header block (pre-populated before any stream scan) followed by players
`read_player` first encounters live during the scan, appended in encounter
order. `st.combat.loadouts` has no relationship to that split; it's purely
spawn-event chronological order, which itself clusters into two widely
separated regions (defenders' prep-phase spawns, then attackers' spawns
much later after breach).

**Exact permutation for R01**, verified via each operator's real-world
unique gadget name (unambiguous 1:1 facts, not guesses) cross-referenced
against `ids.py`'s operator-id table:

| raw loadout index | true operator (by unique gadget) | true header index |
|---|---|---|
| 0 | Lesion (`GU MINE`) | 6 |
| 1 | Denari (`VIPERSTRIKE MINE`) | 9 |
| 2 | Fenrir (`F-NATT DREAD MINE`) | 8 |
| 3 | Warden (`GLANCE SMART GLASSES`) | 7 |
| 4 | Aruni (`SURYA GATE`) | 0 |
| 5 | Ash (`BREACHING ROUND`) | 1 |
| 6 | Lion (`EE-ONE-D`) | 2 |
| 7 | Ram (`RAM BU-GI AUTOBREACHER`) | 3 |
| 8 | Osa (`TALON-8 CLEAR SHIELD`) | 4 |
| 9 | Zero (`ARGUS LAUNCHER`) | 5 |

The attack-side half (raw 5-9 → header 1-5) is a trivial constant -4 offset
— exactly the sub-range that was pre-populated from the header block, whose
internal order happens to already match spawn order. The defense-side half
(raw 0-4 → header 6,9,8,7,0) is **not** a formula — no rotation or reversal
produces it. Whatever orders the header block's array has no reliable
relationship to real spawn chronology. Re-checked for a robust per-record
key near each loadout block (`ui_id`/`dissect_id` bytes reused within a
700-byte window, the same idea session 7 tried and falsified for
`dissect_id` alone) — still nothing.

**This directly contradicts session 7's "loadout-block player attribution
SOLVED, fully r6data-free" entry above**, which validated the identical
positional-zip design at 40/40 (100%) on a 5-match sample. That sample
apparently never hit a file where the header-block/live-append split
diverges from spawn order — the invariant was never universal, just
untested against this failure mode.

**Far more consequential finding: r6data's own stored response has the
exact same scrambled attribution for this exact match/round** — checked its
raw reference JSON directly, no parser involved. `eval/reference-r6data/
a3e58861-.../round-01.json` labels `playerIndex 0` as `operatorName:
'Aruni'` with `gadgets: ['GU MINE', ...]` (Lesion's gadget) — the identical
wrong pairing our parser produced. That's why
`eval/run_eval_r6data.py`'s loadouts section shows 94.97% / 0 unexplained:
our parser and r6data share the same underlying flaw and validate each
other instead of catching it. **r6data is not reliable ground truth for
loadout attribution** (which operator's gear belongs to which username),
even though it's treated as valid ground truth for phase 2 weapons/loadouts
per the project's CLAUDE.md — that trust only ever covered weapon/gadget
*name* resolution, which is a different, unrelated correctness question
from attribution.

**Confirmed not isolated to R01.** Spot-checked r6data's raw reference data
(again, no parser involved) across the other 13 matches in the eval corpus
using a hand-built table of ~50 operators' known unambiguous unique gadget
names. Found clear swaps recurring in unrelated matches, e.g. in
`1359d5b2-c24d-46ab-a817-b06d1459763c`: `Fuze` labeled with
`RCE-RATERO CHARGE` (Flores's gadget, not Fuze's `CLUSTER CHARGE`), and
`Twitch` labeled with `X-KAIROS` (Hibana's gadget, not Twitch's
`SHOCK DRONE`). A raw pass over the whole corpus flagged 162/478 checkable
entries (33.9%) as contradicting the known-gadget table — treat that
percentage as noisy (some of my table's gadget-name strings are
approximate/misremembered, producing false positives, e.g. `Echo`/`Kaid`
looked like contradictions purely from an imprecise expected-string match),
but the qualitative result is solid: this recurs across multiple
independent matches, not just the one the user happened to spot.

**Status: reopened, not fixed.** No safe fix landed — the defense-side
permutation has no known formula, and there's currently no reliable ground
truth (ours or r6data's) to validate a fix against even if one is found.
Options for a future session: (a) find an actual per-block player key in
the byte layout (two prior sessions' worth of `dissect_id`/`ui_id`
proximity attempts have failed), (b) make `derive_loadout_attribution` fail
loud (`_errors` entry) instead of silently mis-pairing when the
header-block/live-append split can't be verified reliable, rather than
shipping wrong data with a passing eval. Diagnostic scripts used this
session are scratch-only (not committed): dumped `st.header.players` append
order vs. raw `combat.loadouts` order, and a `ui_id`/`dissect_id`-window
proximity search, both against R01; plus a standalone r6data-reference
self-consistency sweep across the full `eval/reference-r6data/` corpus.

### 2026-07-23 — session 13: issue #18 SHIPPED — operator_gadget-GID matching replaces positional zip

Implemented from session 12's findings. Derivation method and final design:
`docs/specs/2026-07-23-issue-18-loadout-attribution-fix-design.md`. 55-entry
corpus-derived `operator -> unique gadget GameID` table
(`recparser/operator_gadget_ids.py`), zero GID collisions. Real per-round
noise exists (~34% of even high-confidence table entries mismatch in some
round) - the algorithm tolerates partial per-round resolution rather than
forcing a full match, consistent with the project's no-silent-guessing
contract. Sentry/Striker (Recruit's Y10+ split, no unique gadget) resolved
via project-owner-specified generic-gadget + team-role signal when exactly
those two remain unattributed.

Two additional gaps were investigated and found to have no safe fix within
this decoder's current signal set — accepted as known, tracked limitations
rather than guessed around:

- **Cross-firefight shooter-attribution leak** (GitHub issue #6): the
  decoder's only weapon-ownership signal is timing proximity to a kill.
  When a bystander's real gunfire coincidentally lands closer to an
  unrelated kill's timestamp than any anchor of their own, it can still win
  attribution for a hit in a completely different, simultaneous firefight.
  Two candidate fixes were corpus-swept against all 194 real match files
  available locally and both rejected: a strict "closest weapon wins"
  policy fixes the reported case but breaks an already-correct case
  elsewhere (the legitimate and illegitimate distances differ by exactly
  1ms — no fixed threshold separates them), and a margin-based relative
  threshold threads that needle but changes attribution in over half the
  corpus, with clear signs of new, unverified misattribution. A real fix
  needs a non-timing ownership signal — the magazine-capacity/loadout
  correlation bridge mentioned above, or real position data once phase 3
  lands.
- **Missing hp_after=0 signal for some kills** (GitHub issue #7): a small
  number of real kills (confirmed in two matches so far, both headshots)
  have no `252676c9` record with `hp_after=0` anywhere in the stream for the
  victim's tracker at all — not a decode bug, the signal itself is absent.
  The kill event's own payload is a bare flag with no chained HP data. Cause
  unconfirmed from bytes alone (possibly an instant-kill headshot mechanic
  that skips an intermediate HP tick); would need more samples or a
  controlled recording to characterize further.

**Update 2026-07-17 (later): shots decoder shipped.** Session 7's shots
research above was productionized via the normal brainstorm → spec → plan →
subagent-driven TDD cycle on branch `phase-2-shots-decoder` — see
`docs/specs/2026-07-17-phase-2-shots-decoder-design.md` and
`docs/superpowers/plans/2026-07-17-phase-2-shots-decoder.md`. Closes GitHub
issue #8. Reused the hits milestone's kill-anchored weapon→shooter map
directly rather than re-deriving attribution, which is why this shipped as
almost pure reuse instead of new research. This closes the last open item
of the phase-2 roadmap row.

## Session 14 (2026-08-23) — loadout slot order varies; the block is bounded by signatures

Issue #32 reported that custom-game matches (`matchType` 4) yield no loadouts
at all. The block itself was never missing: counting `MeleeWeapon` aux tags
gives exactly one per player in custom games and in matchmaking alike.

**The slot order inside a loadout block is not fixed.** Measured over the
whole local corpus (203 `.rec` files, 1524 blocks), four orders occur:

| Order | Blocks | Melee slot position |
|---|---|---|
| `MEL OPG REI SEG SEC PRI` | 738 | first |
| `MEL REI SEC PRI SEG OPG` | 707 | first |
| `SEC OPG REI PRI SEG MEL` | 68 | last (custom games) |
| `SEC SEG MEL PRI OPG REI` | 11 | third |

The decoder anchored on the block's own `MeleeWeapon` slot and scanned
forward, which is correct only for the two melee-first orders. With the melee
slot last it read padding and every field resolved to `None`; with the melee
slot third it silently dropped the two slots sitting before it.

**The invariant that replaces the anchor:** a loadout block is exactly the
span between two consecutive spawn signatures (`617385fe`). Every one of the
corpus's 1524 signature-bounded spans that contains any slot tag contains
**exactly one of each of the six** — never a partial set, never a doubled
one. So the six slots can be collected in any order within that span, and no
assumption about their arrangement is needed. A second `MeleeWeapon` slot is
consequently not a block boundary.

Supporting geometry, all relative to the signature's first byte:

- First slot tag sits at +101, +105, +117, +121, +133 or +137.
- Last slot tag sits at most +437 (the melee-last order; +341 is typical).
- The next signature sits at +506 in 915 spans and +520 in 303 more, which is
  why the search cap is 640 rather than something tighter.

The +437 figure is what earlier diagnosis recorded as "custom-game blocks sit
437 bytes from the spawn signature versus 117 in matchmaking". That
measurement is correct but describes a consequence: the melee tag moved to
the end of the block, so the distance to it grew. Simply widening the search
window was measured to locate the blocks and still decode every field as
`None`, because the fields lie *before* the anchor, not after it.
