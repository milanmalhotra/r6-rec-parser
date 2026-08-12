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

A cause id absent from this table resolves to None, never a guess - the same
contract weapon_names.py and gadget_names.py hold.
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
}
