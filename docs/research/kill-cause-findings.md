# Kill-cause research findings

Goal: decode which weapon, gadget, or unique ability caused each kill.
Method and phase plan: specced 2026-08-10 (phase A = passive corpus evidence,
phase B = controlled recording ground truth, phase C = organic re-verification).

## Session 1 (2026-08-10) - Phase A: the kill record's hidden tail

Corpus: 181 rounds under the three eval roots; 1633 raw kill records,
1065-1070 deduped kills (dedup key: file + killer + victim, first record wins,
mirroring the Go dedup rule).

Tools: `tools/research/scratch_kill_cause.py` (variance + GameID scan),
`scratch_kill_cause2.py` (TLV decode + tail census), `scratch_kill_cause3.py`
(dedup + ownership), `scratch_kill_cause4.py` (loadout join),
`scratch_kill_cause5.py` (exception analysis).

### Finding 1: the two unknown skips are TLV chains, and they are NOT the cause

`events.py:111`'s 15-byte skip and `events.py:124`'s 56-byte skip decode as
standard `[22][hash4][type][value]` prop chains:

| region | prop hash | type | value | meaning |
|---|---|---|---|---|
| R1 | `c198de70` | 04 | 1 or 2 (0 on Death records) | unknown; ~50/50, does NOT match killer team (602/1433) |
| R2 | `782e7b50` | 04 | 1 or 2 | unknown; ~50/50 (839/1433 vs killer team - not it) |
| R2 | `8da83dd1` | 04 | 1 or 2 | **killer team_index + 1** (1433/1433) |
| R2 | `53b88731` | 04 | 1 or 2 | **victim team_index + 1** (1448/1449) |
| R2 | `a5ad640b` | 04 | 0 | constant |
| R2 | `903ebf37` | 04 | 1 | constant |
| R2 | `c35ba44e` | 01 | headshot bool | already decoded (the byte events.py reads) |

No weapon/gadget GameIDs anywhere in R1/R2 at any alignment. H1-in-R1/R2
falsified; H2 partially confirmed (team enums, not cause).

### Finding 2: the record continues past the headshot byte - 12-14 more props

`read_match_feedback` stops after the headshot byte, but the record continues
with a TLV chain (`scratch_kill_cause2.py` census, all 1633 records):

| prop hash | type | distinct values | meaning (evidence below) |
|---|---|---|---|
| `f86cdd65` | 08 | 91, never 0 | **CAUSE ITEM ID - the weapon/gadget used for the kill** |
| `419d9dd7` | 08 | 75, 0 in ~22% | victim-linked id (74/74 ids map to exactly one victim operator) |
| `c43f6ab1` | 01 | 0/1 | presence flag for `419d9dd7` (0 exactly when it is 0) |
| `be1f97ea` | 01 | 1 | constant |
| `82d816b6` | 08 | 72, 0 in ~22% | killer-linked id, round-constant per killer (71/71 operator-consistent) |
| `077ae1d0` | 01 | 0/1 | presence flag for `82d816b6` |
| `cb15a420` | 01 | 1 | constant |
| `091e3705` | 01 | 1 | constant |
| `b592028f` | 01 | 0/1 | changes across retransmissions of the same kill (393 groups) - state, not identity |
| `84bcc45b` | 04 | 1 or 2 | changes across dups in 182 groups |
| `0548b241` | 04 | 0-5 | small counter; changes across dups; 0 in 2/3 of kills |
| `96e2297f` | 04 | 1084227584 (float 5.0) | constant |
| `10ec1922` | 01 | 1 | only present when `b592028f`=1 (chain grows 12 -> 13) |
| `fecc7e4c` | 01 | 1 | rare (x3), 14-prop chains |

Duplicate kill records are retransmissions: 393/1065 kills appear 2-6 times;
only `b592028f`/`10ec1922`/`0548b241`/`84bcc45b` differ across copies.
Candidates for the mutating fields: DBNO-then-confirm state, assist count -
unresolved, needs ground truth.

### Finding 3: f86cdd65 is the kill-cause item id

Evidence (deduped kills, loadouts joined via the phase-2 loadout decoder):

- Killer-owned: constant per (round, killer) for 94% of multi-kill killers;
  the 6% that vary are weapon-switchers (e.g. primary then secondary values).
- 74 of ~93 observed ids map to exactly ONE weapon name covering every
  appearance corpus-wide (e.g. `78526932130` = SMG-12 in 64/64 kills,
  `1366019316` = R4-C in 51/51, `1366019400` = SMG-11 in 46/46 - note these
  are SECONDARY weapons when used, so it tracks the item used, not a loadout
  slot).
- The id space is skin-independent and static across matches/players (same
  id recurs corpus-wide), but it is NOT the loadout GameID space: zero
  overlap with `weapon_names.py`/`gadget_names.py` tables, no consistent
  arithmetic offset.
- One organic operator-gadget kill id confirmed by vote: `371820933471`
  x5 kills, headshot 0/5, all four killers ran QUILL GRENADE. (Adjacent to
  the QUILL operator's `82d816b6` context id `371820933516` - the gadget
  cause ids appear to live near the operator ids.)
- `133651070294` (x11, headshot 0/11, killers' loadouts share only nitro
  cell variants) is the leading NITRO CELL (C4) candidate; vote fragmented
  by per-operator name variants ("NITRO CELL (BANDIT)" etc.).
- Two generic ids with headshot 0/N across killers sharing NOTHING in
  loadout: `70077334926` (x8) and `3099101909` (x7). Leading hypothesis:
  melee and one other generic cause. Ground truth needed.
- Remaining "uncovered" ids are explained by unresolved loadout slots
  (e.g. IQ's primary decodes as None corpus-wide, so her AR33's cause id
  `1366019268` votes as CLAYMORE) and by picked-up weapons (a kill with a
  gun absent from the killer's own loadout - a real Siege mechanic).

## Session 1, phase B (2026-08-10) - controlled ground truth, 12 rounds

Match `73e7454c-633a-4c08-8711-a21a101d9b62`
(`Match-2026-08-10_22-26-50-37808`, Border, GreasyJam vs YabaDabaDoo4663),
causes written down before parsing (`scratch_kill_cause6.py`):

| round | ground-truth cause | f86cdd65 | notes |
|---|---|---|---|
| R01 | PDW9, body | `44316587837` | matches corpus vote (PDW9 21/23) |
| R02 | PDW9, headshot | `44316587837` | same id; headshot is its own flag |
| R03 | M45 MEUSOC, body | `1366019448` | |
| R04 | M45 MEUSOC, headshot | `1366019448` | |
| R05 | melee | `3099101909` | resolves generic suspect #1; explains its 6 organic kills (hs 0, unrelated loadouts) |
| R06 | frag grenade | `133651070436` | |
| R07 | nitro cell (C4) | `133651070294` | confirms the corpus C4 candidate exactly |
| R08 | breach charge | `133651070306` | |
| R09 | Fuze cluster charge | `70077334926` | see anomaly below |
| R10 | Kapkan EDD trap | `133651069300` | |
| R11 | Lesion Gu mine | `133651069306` | DoT: 5x 12-damage ticks in hits[], then kill |
| R12 | Tachanka Shumikha launcher | `291437347555` | fire DoT, 12-damage ticks |

Confirmed semantics: `f86cdd65` is the cause item id for guns, melee, generic
gadgets, AND unique abilities. Headshot stays a separate flag (R01 vs R02).
`82d816b6` confirmed as the killer's operator-identity id in this same space
(GreasyJam: Osa `288200867407`, Ash `1494825842`, Sentry `409899350066`,
Fuze `1326495659`); `419d9dd7` is the victim's. The second account
(YabaDabaDoo4663) always has 0 there - matches the ~22%-zero rate seen in
organic data; unresolved what makes a player id-less.

### Anomaly: `70077334926` (cluster charge) also appears for non-Fuze kills

R09's hits[] rule out DBNO (victim 125 -> 41 -> 38 -> 0, single terminal
transition, direct kill), so `70077334926` is genuinely awarded for a
cluster-charge kill. But the organic corpus has 8 kills with this exact id
by operators who cannot use cluster charges (Kapkan, Lesion, Doc, Caveira,
Tubarao/QUILL user), all hs=0, no shared loadout item. Two contexts, one id.
Leading hypotheses: (a) it doubles as a generic "indirect/deferred explosive
or bleed-out" cause, (b) DBNO-bleedout kills share it. Needs one more
controlled test: down the second account with gunfire and let them bleed out
with no finish; also re-test cluster for reproducibility.

### Remaining open items

1. `70077334926` dual-context anomaly (above).
2. Semantics of `b592028f`/`10ec1922`/`0548b241` (mutate across
   retransmissions; DBNO-confirm / assist-count candidates).
3. `c198de70` and `782e7b50` (the two ~50/50 enums that are not team).
4. Death-type records (19 in corpus) - environmental causes.
5. Custom-game caveat: killstats bridge missed the fatal hit in R10/R12
   (no_kill_anchor), consistent with known custom-game divergence - phase C
   re-verification on organic data still required before shipping.

### Ship path (post ground truth)

Extend `read_match_feedback` to keep reading the TLV chain past the headshot
byte; new `cause_id` (+ resolved `cause` name via a corpus-derived table like
`gadget_names.py`); PARSER_VERSION bump; differential eval unaffected
(r6-dissect has no cause field - validation is ground-truth-based).

## Shipped (2026-08-12, v0.2.7)

Shipped: `f86cdd65` as `cause: {name, id}` on Kill events
(`events.py:_read_cause_id`), plus `recparser/cause_names.py` with 37 named
ids - 7 from the phase-B ground truth, the other 30 derived by
intersection-to-singleton (`tools/research/derive_cause_names.py`).
Spec: `docs/specs/2026-08-12-kill-cause-ship-design.md`.

NOT shipped, and why:
- `70077334926` ships unnamed. The distinguishing DBNO-bleedout test needs a
  third player (DBNO requires 2+ per team, and a 2-stack means friendly-fire
  interference), so it is not collectable in the current controlled-recording
  setup.
- `82d816b6` / `419d9dd7` (killer/victim identity ids), the
  retransmission-mutating props, `c198de70` / `782e7b50`, and Death-record
  environmental causes remain decoded-but-unshipped research.
- Phase C organic re-verification was not performed.

Residue tracked in issue #20; the stale differential-eval baseline this work
surfaced is tracked in issue #21.
