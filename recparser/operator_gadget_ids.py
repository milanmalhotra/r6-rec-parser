"""Operator -> unique-gadget-GameID table, derived purely from cross-round
data (not hand-typed domain knowledge - see
docs/specs/2026-07-23-issue-18-loadout-attribution-fix-design.md for the
derivation method and docs/research/phase-2-findings.md session 12/13 for
the investigation that found the loadout-attribution bug this closes).

Each operator's `operator_gadget` slot (AUX 0x1DA32C08 in combat.py) is
exclusive to them by Siege's own game design - no two operators share a
gadget there. This table was built by tallying, across every local match
(135 usable rounds), which GameID appears in that slot whenever an operator
is present, keeping only entries where one candidate dominates (>=70% of
that operator's rounds, beating the runner-up by >=2 occurrences). 56
operator ids cleared that bar with zero GID collisions - a strong
internal-consistency check - but one of the 56, id 444310693746, is
r6data's known anonymized "Solid Snake" placeholder (a pre-existing,
documented gap in recparser/ids.py's OPERATORS table, unrelated to this
fix) rather than a stable single real operator across matches, so it is
excluded here. 55 entries below.

Deliberately NOT exhaustive: operators with too little local data to clear
the confidence bar are left out rather than guessed - recparser/round.py's
derive_loadout_attribution() falls back to safe elimination / an honest
per-player error for anyone missing here. Extend this table the same way
(more replay data -> re-run the derivation) rather than adding entries by
hand.

2026-08-05: 13 more entries added (Amaru, Capitao, Clash, Frost, Hibana, IQ,
Jackal, Maestro, Maverick, Mira, Nokk, Rook, Sledge) via a second, distinct
derivation method: the project owner supplied a ground-truth operator ->
gadget-name mapping (Postgres export), cross-referenced against
recparser/gadget_names.py's already corpus-derived GAMEID_TO_GADGET_NAME
table. Each of these 13 GIDs had already been independently decoded from
real match data under an unambiguous single name; this just links the
known GID to its operator. These were the operators most frequently
dropped from loadout output entirely (no exclusive-gadget entry meant
derive_loadout_attribution's primary matching pass could never place them),
which was the dominant cause of the "missing loadout" bug investigated the
same session - see CHANGELOG.md.

2026-08-05: 6 more entries added (Iana, Oryx, Pulse, Sens, Skopos, Tachanka)
via a third, distinct derivation method: controlled, single-round custom
games where the project owner picked one of these operators immediately
with no mid-round swap, then let derive_loadout_attribution's own
single-leftover elimination pair the one real player against the one real
loadout block - safe by construction (mathematically forced, not a
statistical vote), same mechanism already trusted elsewhere in this
module. Only possible after two prerequisite bugs were fixed the same
session (see CHANGELOG.md v0.2.4/v0.2.5): mid-round operator-swap
misattribution, and loadout-block detection silently missing data in
custom games (a fixed byte offset and an assumed-constant event counter
both turned out to vary). Skopos's GID (408633399920, PANTHEON SHELLS)
resolves to an already corpus-derived name in gadget_names.py; the other
five don't yet have a resolved name there (insufficient corpus samples
under the name-correlation method), consistent with why they were among
the hardest gaps to close.
"""

# operator_id -> unique operator_gadget GameID
OPERATOR_GADGET_IDS: dict[int, int] = {
    104189664390: 263102439738,  # Ace
    104189662071: 348621050630,  # Alibi
    104189663607: 365494665476,  # Amaru
    104189664704: 282357292860,  # Aruni
    92270642656: 310236830759,  # Ash
    378305069945: 373332376744,  # Azami
    92270642526: 382651791603,  # Bandit
    92270642136: 412054322144,  # Blackbeard
    92270642539: 303618727677,  # Blitz
    288200866821: 392233470736,  # Brava
    92270642474: 248730155884,  # Buck
    92270644215: 310236839723,  # Capitao
    92270642682: 363107682601,  # Castle
    92270644241: 238373640504,  # Caveira
    104189662280: 415620825710,  # Clash
    374667787816: 402828613593,  # Deimos
    374667787937: 424122402879,  # Denari
    92270644007: 310236847762,  # Doc
    92270644267: 319577383929,  # Dokkaebi
    92270642214: 238373640722,  # Echo
    92270644163: 238373640774,  # Ela
    288200867339: 393596493700,  # Fenrir
    104189661965: 319577384001,  # Finka
    328397386974: 319577330914,  # Flores
    92270642500: 238373640875,  # Frost
    92270642032: 238373640936,  # Fuze
    92270642084: 327947389287,  # Glaz
    104189663698: 375624856243,  # Goyo
    174977508808: 238373641084,  # Gridlock
    374667788042: 385049526227,  # Grim
    92270642240: 310236853957,  # Hibana
    104189664038: 261951860696,  # Iana
    92270642578: 238373641179,  # IQ
    92270644345: 325532626269,  # Jackal
    92270642604: 238373641295,  # Jager
    161289666230: 238373641367,  # Kaid
    104189663920: 238373639946,  # Kali
    92270641980: 367232063010,  # Kapkan
    92270642266: 348621045299,  # Lesion
    104189661861: 319577384075,  # Lion
    104189662175: 238373641564,  # Maestro
    104189662384: 310236856380,  # Maverick
    104189664273: 357494096310,  # Melusi
    92270644319: 238373641646,  # Mira
    92270644033: 238373641701,  # Montagne
    174977508820: 310236856488,  # Mozzie
    92270642318: 238373641786,  # Mute
    104189663024: 238373641880,  # Nokk
    161289666248: 248730227053,  # Nomad
    104189664155: 263102425208,  # Oryx
    288200867444: 365494634552,  # Osa
    92270642708: 362853856579,  # Pulse
    395943091136: 397807658736,  # Ram
    386098331923: 413521668058,  # Rauora
    92270644059: 238373642106,  # Rook
    384797789346: 376357912467,  # Sens
    386098331713: 408633399920,  # Skopos
    92270642344: 238373642167,  # Sledge
    92270642396: 339570004345,  # Smoke
    391752120891: 387456837682,  # Solis
    291437347686: 310236858956,  # Tachanka
    92270642422: 434312742685,  # Thatcher
    92270642760: 238373642425,  # Thermite
    373711624351: 365494678721,  # Thorn
    288200867351: 357187766713,  # Thunderbird
    288200867549: 399508320710,  # Tubarao
    92270644111: 238373642489,  # Twitch
    92270642188: 238373642557,  # Valkyrie
    92270644293: 288832246294,  # Vigil
    104189663803: 238373639961,  # Wamai
    104189662920: 238373642676,  # Warden
    92270642292: 354800321934,  # Ying
    291191151607: 310236857403,  # Zero
    92270644189: 310236859030,  # Zofia
}

# Recruit's Y10+ split - flexible-loadout operators with no unique gadget by
# design. Confirmed by the derivation itself (both show flat, near-random
# vote distributions across every candidate) and by the project owner.
# NEVER add these to OPERATOR_GADGET_IDS - see derive_loadout_attribution's
# dedicated fallback pass instead.
SENTRY_ID = 409899350403
STRIKER_ID = 409899350463

# The shared/common secondary-gadget pool available to (most) DEFENSE-side
# operators - used only to disambiguate a Sentry-vs-Striker leftover pair
# when both remain unattributed after the main table pass (project-owner
# guidance, issue #18).
DEFENDER_GENERIC_GADGETS = frozenset({
    "BARBED WIRE", "BULLETPROOF CAMERA", "DEPLOYABLE SHIELD",
    "OBSERVATION BLOCKER", "IMPACT GRENADE", "NITRO CELL",
    "PROXIMITY ALARM",
})

# 444310693746 ("Solid Snake" - recparser/ids.py's MANUAL_OPERATOR_SUPPLEMENT)
# is not a decode bug and not one operator's real id - it's a game-side
# placeholder the .rec header writes into some Attack-side players' operator
# field instead of their real pick (confirmed by direct byte-tracing: the
# "player" record's structure and offsets are identical to a normal,
# correctly-resolved record - same field, genuinely this value in the file).
# Corpus evidence across 49 local matches, 16 sentinel instances, all
# Attack-side: 12/16 share one stable exclusive-gadget signature (F2 primary
# + SOLITON RADAR MK III, GameID 433965828034) - confirmed by the project
# owner to be the real Solid Snake operator - and the other 4/16 are
# misfiled real operators (Zofia, Finka, and an Osa skin-variant gadget id)
# recoverable via their own already-known gadget signatures.
# NEVER add this id to OPERATOR_GADGET_IDS above - see
# derive_loadout_attribution's dedicated correction pass instead: it trusts
# the sentinel only when no other operator's gadget name explains the
# loadout, so it self-corrects the misfiled cases instead of mislabeling
# them "Solid Snake" too.
SOLID_SNAKE_PLACEHOLDER_ID = 444310693746
