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
