"""Research-derived combat decoders — NOT a faithful r6-dissect port (compare
events.py, which is). Format authority: docs/research/phase-2-findings.md.
Byte-level TLV grammar confirmed against real data in that doc's Session 6."""
from dataclasses import dataclass, field


@dataclass
class Hit:
    shooter: str
    victim: str
    hit_number: int
    time: str = ""
    time_in_seconds: float = 0.0
    headshot: bool = False
    is_kill: bool = False


@dataclass
class CombatState:
    hits: list[Hit] = field(default_factory=list)
