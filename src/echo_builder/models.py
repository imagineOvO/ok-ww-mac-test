"""Pure-Python data models, enums, EXP tables, and Rank 5 roll ranges for Echo building."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class SubstatId(str, Enum):
    CRIT_RATE = 'CRIT Rate'
    CRIT_DMG = 'CRIT DMG'
    ATK_PCT = 'ATK%'
    ATK_FLAT = 'ATK'
    HP_PCT = 'HP%'
    HP_FLAT = 'HP'
    DEF_PCT = 'DEF%'
    DEF_FLAT = 'DEF'
    ENERGY_REGEN = 'Energy Regen'
    BASIC_DMG = 'Basic Attack DMG Bonus'
    HEAVY_DMG = 'Heavy Attack DMG Bonus'
    SKILL_DMG = 'Resonance Skill DMG Bonus'
    LIBERATION_DMG = 'Resonance Liberation DMG Bonus'


class MainStatId(str, Enum):
    CRIT_RATE = 'CRIT Rate'
    CRIT_DMG = 'CRIT DMG'
    HEALING_BONUS = 'Healing Bonus'
    ATK_PCT = 'ATK%'
    HP_PCT = 'HP%'
    DEF_PCT = 'DEF%'
    ENERGY_REGEN = 'Energy Regen'
    AERO_DMG = 'Aero DMG'
    GLACIO_DMG = 'Glacio DMG'
    FUSION_DMG = 'Fusion DMG'
    ELECTRO_DMG = 'Electro DMG'
    HAVOC_DMG = 'Havoc DMG'
    SPECTRO_DMG = 'Spectro DMG'


class StaminaMode(str, Enum):
    NONE = 'None'
    WAVEPLATE_CRYSTAL = 'Waveplate Crystal Only'
    CRYSTAL_SOLVENT = 'Crystal Solvent Only'
    BOTH = 'Both'


class SlotStatus(str, Enum):
    PENDING = 'PENDING'
    COMPLETED = 'COMPLETED'
    SKIPPED = 'SKIPPED'


class EvalStatus(str, Enum):
    KEEP = 'KEEP'
    CONTINUE = 'CONTINUE'
    FAIL = 'FAIL'


class PlannerActionKind(str, Enum):
    COMPLETE = 'COMPLETE'
    SALVAGE_FAILED = 'SALVAGE_FAILED'
    RESUME_IN_PROGRESS = 'RESUME_IN_PROGRESS'
    UPGRADE_BAG = 'UPGRADE_BAG'
    FARM_NIGHTMARE = 'FARM_NIGHTMARE'
    FARM_4C_BOSS = 'FARM_4C_BOSS'
    FARM_TACET = 'FARM_TACET'
    STOP_EXHAUSTED = 'STOP_EXHAUSTED'


# Rank 5 Echo EXP curve per +5 checkpoint.
RANK5_STEP_EXP: dict[int, int] = {
    5: 4400,
    10: 12100,
    15: 23100,
    20: 39500,
    25: 63500,
}

RANK5_CUM_EXP: dict[int, int] = {
    0: 0,
    5: 4400,
    10: 16500,
    15: 39600,
    20: 79100,
    25: 142600,
}

ECHO_EXP_REFUND_RATE = 0.75

VALID_MAIN_STATS_BY_COST: dict[int, tuple[MainStatId, ...]] = {
    4: (
        MainStatId.CRIT_RATE,
        MainStatId.CRIT_DMG,
        MainStatId.HEALING_BONUS,
        MainStatId.ATK_PCT,
        MainStatId.HP_PCT,
        MainStatId.DEF_PCT,
    ),
    3: (
        MainStatId.AERO_DMG,
        MainStatId.GLACIO_DMG,
        MainStatId.FUSION_DMG,
        MainStatId.ELECTRO_DMG,
        MainStatId.HAVOC_DMG,
        MainStatId.SPECTRO_DMG,
        MainStatId.ATK_PCT,
        MainStatId.HP_PCT,
        MainStatId.DEF_PCT,
        MainStatId.ENERGY_REGEN,
    ),
    1: (
        MainStatId.ATK_PCT,
        MainStatId.HP_PCT,
        MainStatId.DEF_PCT,
    ),
}

DEFAULT_MAIN_STAT_BY_COST: dict[int, MainStatId] = {
    4: MainStatId.CRIT_RATE,
    3: MainStatId.ATK_PCT,
    1: MainStatId.ATK_PCT,
}

DEFAULT_USEFUL_SUBSTATS: tuple[SubstatId, ...] = (
    SubstatId.CRIT_RATE,
    SubstatId.CRIT_DMG,
    SubstatId.ATK_PCT,
    SubstatId.ENERGY_REGEN,
)


def valid_main_stats_for_cost(cost: int) -> tuple[MainStatId, ...]:
    return VALID_MAIN_STATS_BY_COST.get(int(cost), VALID_MAIN_STATS_BY_COST[3])


def default_main_stat_for_cost(cost: int) -> MainStatId:
    return DEFAULT_MAIN_STAT_BY_COST.get(int(cost), MainStatId.ATK_PCT)


@dataclass(frozen=True)
class SubstatRollRange:
    stat: SubstatId
    min_val: float
    max_val: float
    is_percent: bool


# Rank 5 Echo substat roll ranges.
SUBSTAT_ROLL_RANGES: dict[SubstatId, SubstatRollRange] = {
    SubstatId.HP_FLAT: SubstatRollRange(SubstatId.HP_FLAT, 320.0, 580.0, False),
    SubstatId.ATK_FLAT: SubstatRollRange(SubstatId.ATK_FLAT, 30.0, 60.0, False),
    SubstatId.DEF_FLAT: SubstatRollRange(SubstatId.DEF_FLAT, 40.0, 70.0, False),
    SubstatId.HP_PCT: SubstatRollRange(SubstatId.HP_PCT, 6.4, 11.6, True),
    SubstatId.ATK_PCT: SubstatRollRange(SubstatId.ATK_PCT, 6.4, 11.6, True),
    SubstatId.DEF_PCT: SubstatRollRange(SubstatId.DEF_PCT, 8.1, 14.7, True),
    SubstatId.CRIT_RATE: SubstatRollRange(SubstatId.CRIT_RATE, 6.3, 10.5, True),
    SubstatId.CRIT_DMG: SubstatRollRange(SubstatId.CRIT_DMG, 12.6, 21.0, True),
    SubstatId.ENERGY_REGEN: SubstatRollRange(SubstatId.ENERGY_REGEN, 6.8, 12.4, True),
    SubstatId.BASIC_DMG: SubstatRollRange(SubstatId.BASIC_DMG, 6.4, 11.6, True),
    SubstatId.HEAVY_DMG: SubstatRollRange(SubstatId.HEAVY_DMG, 6.4, 11.6, True),
    SubstatId.SKILL_DMG: SubstatRollRange(SubstatId.SKILL_DMG, 6.4, 11.6, True),
    SubstatId.LIBERATION_DMG: SubstatRollRange(SubstatId.LIBERATION_DMG, 6.4, 11.6, True),
}


@dataclass(frozen=True)
class EchoCardSpec:
    slot_index: int
    cost: int
    sonata_set: str
    boss_4c: str = 'Any'
    main_stat: MainStatId = MainStatId.CRIT_RATE
    useful_substats: tuple[SubstatId, ...] = DEFAULT_USEFUL_SUBSTATS
    skipped: bool = False

    def signature(self) -> tuple[int, str, str, str]:
        """Core farming target signature; changing substats alone does not invalidate a slot."""
        boss = self.boss_4c if self.cost == 4 else 'Any'
        return (self.cost, self.sonata_set, boss, self.main_stat.value)

    def to_dict(self) -> dict:
        return {
            'slot_index': self.slot_index,
            'cost': self.cost,
            'sonata_set': self.sonata_set,
            'boss_4c': self.boss_4c if self.cost == 4 else 'Any',
            'main_stat': self.main_stat.value,
            'useful_substats': [s.value for s in self.useful_substats],
            'skipped': bool(self.skipped),
        }

    @classmethod
    def from_dict(cls, data: dict, slot_index: int, fallback: EchoCardSpec | None = None) -> EchoCardSpec:
        from src.echo_builder.glossary import ECHO_LOCALIZATION, SONATA_LOCALIZATION

        base = fallback or _default_card_specs()[slot_index % 5]
        raw = data if isinstance(data, dict) else {}

        try:
            cost = int(raw.get('cost', base.cost))
        except (TypeError, ValueError):
            cost = base.cost
        if cost not in (4, 3, 1):
            cost = base.cost

        raw_sonata = str(raw.get('sonata_set', base.sonata_set) or '').strip()
        sonata_set = raw_sonata if raw_sonata in SONATA_LOCALIZATION else base.sonata_set

        if cost == 4:
            raw_boss = str(raw.get('boss_4c', base.boss_4c) or 'Any').strip()
            boss_4c = raw_boss if (raw_boss == 'Any' or raw_boss in ECHO_LOCALIZATION) else 'Any'
        else:
            boss_4c = 'Any'

        allowed_mains = valid_main_stats_for_cost(cost)
        raw_main = raw.get('main_stat', base.main_stat.value)
        main_stat: MainStatId | None = None
        for ms in allowed_mains:
            if raw_main == ms or raw_main == ms.value or raw_main == ms.name:
                main_stat = ms
                break
        if main_stat is None:
            main_stat = default_main_stat_for_cost(cost)

        if 'useful_substats' in raw and isinstance(raw.get('useful_substats'), (list, tuple)):
            seen: list[SubstatId] = []
            for item in raw['useful_substats']:
                matched = None
                for sid in SubstatId:
                    if item == sid or item == sid.value or item == sid.name:
                        matched = sid
                        break
                if matched is not None and matched not in seen:
                    seen.append(matched)
            useful_substats = tuple(seen)
        else:
            useful_substats = base.useful_substats

        skipped = bool(raw.get('skipped', False))
        return cls(
            slot_index=slot_index,
            cost=cost,
            sonata_set=sonata_set,
            boss_4c=boss_4c,
            main_stat=main_stat,
            useful_substats=useful_substats,
            skipped=skipped,
        )


def _default_card_specs() -> list[EchoCardSpec]:
    return [
        EchoCardSpec(0, 4, 'Celestial Light', 'Jué', MainStatId.CRIT_RATE, DEFAULT_USEFUL_SUBSTATS, False),
        EchoCardSpec(1, 3, 'Celestial Light', 'Any', MainStatId.SPECTRO_DMG, DEFAULT_USEFUL_SUBSTATS, False),
        EchoCardSpec(2, 3, 'Celestial Light', 'Any', MainStatId.SPECTRO_DMG, DEFAULT_USEFUL_SUBSTATS, False),
        EchoCardSpec(3, 1, 'Celestial Light', 'Any', MainStatId.ATK_PCT, DEFAULT_USEFUL_SUBSTATS, False),
        EchoCardSpec(4, 1, 'Celestial Light', 'Any', MainStatId.ATK_PCT, DEFAULT_USEFUL_SUBSTATS, False),
    ]


def default_echo_cards() -> list[dict]:
    """Return the default 5-card build (4-3-3-1-1 Celestial Light + Jué)."""
    return [card.to_dict() for card in _default_card_specs()]


def parse_echo_cards(raw) -> list[EchoCardSpec]:
    """Validate and coerce any raw config value into exactly 5 EchoCardSpec objects."""
    defaults = _default_card_specs()
    items = raw if isinstance(raw, (list, tuple)) else []
    cards: list[EchoCardSpec] = []
    for idx in range(5):
        entry = items[idx] if idx < len(items) and isinstance(items[idx], dict) else {}
        cards.append(EchoCardSpec.from_dict(entry, slot_index=idx, fallback=defaults[idx]))
    return cards


def normalize_echo_cards(raw) -> list[dict]:
    """Validate and coerce any raw config value into exactly 5 plain JSON dicts."""
    return [card.to_dict() for card in parse_echo_cards(raw)]


@dataclass(frozen=True)
class ChecklistRuleConfig:
    min_useful_substats: int = 3
    require_double_crit: bool = True
    first_substat_must_be_useful: bool = True
    early_cut_before_double_crit: bool = True
    min_crit_value: float = 0.0


@dataclass(frozen=True)
class ChecklistEvaluation:
    status: EvalStatus
    useful_count: int
    effective_min: int
    crit_value: float
    double_crit_met: bool
    reason: str


@dataclass(frozen=True)
class EchoCandidate:
    name: str
    cost: int
    sonata_set: str
    main_stat: MainStatId
    level: int = 0
    substats: tuple[tuple[SubstatId, float], ...] = ()
    locked: bool = False
    discarded: bool = False
    equipped: bool = False


@dataclass(frozen=True)
class InProgressEcho:
    slot_index: int
    name: str
    cost: int
    sonata_set: str
    main_stat: MainStatId
    level: int
    substats: tuple[tuple[SubstatId, float], ...] = ()

    def to_dict(self) -> dict:
        return {
            'slot_index': self.slot_index,
            'name': self.name,
            'cost': self.cost,
            'sonata_set': self.sonata_set,
            'main_stat': self.main_stat.value,
            'level': self.level,
            'substats': [[s.value, float(v)] for s, v in self.substats],
        }

    @classmethod
    def from_dict(cls, data: dict) -> InProgressEcho | None:
        if not isinstance(data, dict):
            return None
        try:
            main_stat = MainStatId(data['main_stat'])
            substats: list[tuple[SubstatId, float]] = []
            for pair in data.get('substats') or ():
                if isinstance(pair, (list, tuple)) and len(pair) == 2:
                    substats.append((SubstatId(pair[0]), float(pair[1])))
            return cls(
                slot_index=int(data['slot_index']),
                name=str(data.get('name', '')),
                cost=int(data['cost']),
                sonata_set=str(data.get('sonata_set', '')),
                main_stat=main_stat,
                level=int(data.get('level', 0)),
                substats=tuple(substats),
            )
        except (KeyError, TypeError, ValueError):
            return None


@dataclass
class SlotProgress:
    slot_index: int
    card_signature: tuple[int, str, str, str] = (0, '', 'Any', '')
    status: SlotStatus = SlotStatus.PENDING
    echo_name: str = ''
    cost: int = 0
    sonata_set: str = ''
    main_stat: str = ''
    substats: tuple[tuple[str, float], ...] = ()
    completed_at: str = ''

    def has_valid_completion(self) -> bool:
        return bool(self.echo_name and self.completed_at)

    def to_dict(self) -> dict:
        return {
            'slot_index': self.slot_index,
            'card_signature': list(self.card_signature),
            'status': self.status.value,
            'echo_name': self.echo_name,
            'cost': self.cost,
            'sonata_set': self.sonata_set,
            'main_stat': self.main_stat,
            'substats': [[k, float(v)] for k, v in self.substats],
            'completed_at': self.completed_at,
        }

    @classmethod
    def from_dict(cls, data: dict, fallback_index: int) -> SlotProgress:
        if not isinstance(data, dict):
            return cls(slot_index=fallback_index)
        raw_sig = data.get('card_signature')
        if isinstance(raw_sig, (list, tuple)) and len(raw_sig) == 4:
            try:
                sig = (int(raw_sig[0]), str(raw_sig[1]), str(raw_sig[2]), str(raw_sig[3]))
            except (TypeError, ValueError):
                sig = (0, '', 'Any', '')
        else:
            sig = (0, '', 'Any', '')
        try:
            status = SlotStatus(data.get('status', SlotStatus.PENDING.value))
        except ValueError:
            status = SlotStatus.PENDING
        subs: list[tuple[str, float]] = []
        for pair in data.get('substats') or ():
            if isinstance(pair, (list, tuple)) and len(pair) == 2:
                try:
                    subs.append((str(pair[0]), float(pair[1])))
                except (TypeError, ValueError):
                    continue
        try:
            cost = int(data.get('cost', 0) or 0)
        except (TypeError, ValueError):
            cost = 0
        return cls(
            slot_index=int(data.get('slot_index', fallback_index)),
            card_signature=sig,
            status=status,
            echo_name=str(data.get('echo_name', '')),
            cost=cost,
            sonata_set=str(data.get('sonata_set', '')),
            main_stat=str(data.get('main_stat', '')),
            substats=tuple(subs),
            completed_at=str(data.get('completed_at', '')),
        )


def _empty_slots() -> list[SlotProgress]:
    return [SlotProgress(slot_index=i) for i in range(5)]


@dataclass
class BuildCheckpoint:
    version: int = 2
    slots: list[SlotProgress] = field(default_factory=_empty_slots)
    in_progress_echo: InProgressEcho | None = None
    pending_salvage_levels: list[int] = field(default_factory=list)
    needs_immediate_salvage: bool = False
    total_upgraded: int = 0
    total_recycled: int = 0
    nightmare_done_date: str | None = None

    def to_dict(self) -> dict:
        return {
            'version': self.version,
            'slots': [s.to_dict() for s in self.slots[:5]],
            'in_progress_echo': self.in_progress_echo.to_dict() if self.in_progress_echo else None,
            'pending_salvage_levels': [int(lvl) for lvl in self.pending_salvage_levels],
            'needs_immediate_salvage': bool(self.needs_immediate_salvage),
            'total_upgraded': int(self.total_upgraded),
            'total_recycled': int(self.total_recycled),
            'nightmare_done_date': self.nightmare_done_date,
        }

    @classmethod
    def from_dict(cls, data: dict) -> BuildCheckpoint:
        if not isinstance(data, dict) or data.get('version') != 2:
            return cls()
        raw_slots = data.get('slots')
        slots: list[SlotProgress] = []
        if isinstance(raw_slots, list):
            for i in range(5):
                entry = raw_slots[i] if i < len(raw_slots) else {}
                slots.append(SlotProgress.from_dict(entry, fallback_index=i))
        else:
            slots = _empty_slots()
        raw_levels = data.get('pending_salvage_levels')
        levels: list[int] = []
        if isinstance(raw_levels, list):
            for item in raw_levels:
                try:
                    levels.append(int(item))
                except (TypeError, ValueError):
                    continue
        try:
            total_upgraded = int(data.get('total_upgraded', 0) or 0)
        except (TypeError, ValueError):
            total_upgraded = 0
        try:
            total_recycled = int(data.get('total_recycled', 0) or 0)
        except (TypeError, ValueError):
            total_recycled = 0
        return cls(
            version=2,
            slots=slots,
            in_progress_echo=InProgressEcho.from_dict(data.get('in_progress_echo')),
            pending_salvage_levels=levels,
            needs_immediate_salvage=bool(data.get('needs_immediate_salvage', False)),
            total_upgraded=total_upgraded,
            total_recycled=total_recycled,
            nightmare_done_date=(
                str(data['nightmare_done_date']) if data.get('nightmare_done_date') else None
            ),
        )


@dataclass(frozen=True)
class PlannerAction:
    kind: PlannerActionKind
    slot_index: int | None = None
    target_sonata: str | None = None
    target_boss: str | None = None
    reason: str = ''
