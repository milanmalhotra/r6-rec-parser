"""Static cause-id -> item-name lookup table.

The cause id is the f86cdd65 tail prop of a kill record (see
recparser/events.py:_read_cause_id) and identifies the weapon, gadget, or
ability that caused a kill. This id space is its OWN: it has zero overlap with
the loadout GameID space used by weapon_names.py and gadget_names.py, and no
consistent arithmetic relation to it, so neither of those tables can be reused
(docs/research/kill-cause-findings.md:74-77).

Entries are admitted two ways, both documented in
docs/specs/2026-08-12-kill-cause-ship-design.md:

1. Ground truth - a 12-round controlled match where the cause of every kill
   was written down before parsing (findings doc, phase B).
2. Corpus derivation - intersecting the resolved loadout item names of every
   killer across every appearance of an id, admitted only when that
   intersection is a singleton and the id clears a sample floor. Regenerate
   with tools/research/derive_cause_names.py.

Deliberately NOT admitted: 70077334926. It is GT-confirmed as the Fuze cluster
charge, yet 8 organic kills by operators who cannot use cluster charges share
it. One name would be wrong for most of its appearances, so it stays unnamed.

Covers 37 distinct ids: 7 from ground truth plus 30 corpus-only entries
(derivation run 2026-08-12: 181 unique rounds scanned after
cross-root folder dedup, 90 distinct ids seen,
31 admitted, 59 rejected; the 31st admitted id, 44316587837, agrees with
its ground-truth entry and is listed once, in the GT block). Two
ground-truth ids are omitted pending verification of their exact name
strings: 133651070306 (breach charge) and 291437347555 (Tachanka's
Shumikha launcher). Each appears exactly once in the corpus, both only in
the controlled ground-truth match Match-2026-08-10_22-26-50-37808, in
R08/R12 (roundNumber 7/11), and never in a real matchmaking replay. They
stay unnamed because a single appearance cannot clear the sample floor,
and because that recording's loadouts do not decode. A cause id absent
from this table resolves to None, never a guess - the same contract
weapon_names.py and gadget_names.py hold.
"""

CAUSE_ID_TO_NAME: dict[int, str] = {
    # --- ground truth (controlled match 73e7454c-..., 2026-08-10) ---
    3099101909: 'MELEE',  # deliberate new string: melee has no loadout item
    1366019448: 'M45 MEUSOC',
    44316587837: 'PDW9',
    133651069300: 'ENTRY DENIAL DEVICE',
    133651069306: 'GU MINE',
    133651070294: 'NITRO CELL',
    133651070436: 'FRAG GRENADE',
    # --- corpus-derived (added by Task 5) ---
    # 44316587837 (PDW9) was also admitted by the derivation, agreeing with
    # its ground-truth entry above; it is not repeated here.
    1366019220: 'AK-12',
    1366019244: 'F2',
    1366019292: '417',
    1366019304: 'L85A2',
    1366019316: 'R4-C',
    1366019328: '552 COMMANDO',
    1366019340: '556XI',
    1366019364: 'PMM',
    1366019400: 'SMG-11',
    1366019472: 'P9',
    1366019604: 'MP5',
    1366019616: 'MP7',
    1366019628: 'P90',
    1366019652: '9x19VSN',
    34160268747: 'MPX',
    38581443640: 'PARA-308',
    44316587819: 'VECTOR .45 ACP',
    53995319813: 'T-95 LSW',
    55586802095: 'ACS12',
    68967567430: 'RG15',
    68967567508: 'SCORPION EVO 3 A1',
    78526932091: 'Mk 14 EBR',
    78526932130: 'SMG-12',
    139558931653: 'AR-15.50',
    139558931671: 'M4',
    139558932060: 'SPSMG9',
    161289761740: 'AK-74M',
    161289761794: 'TCSG12',
    168013421995: 'P10 RONI',
    371820933471: 'QUILL GRENADE',
}
