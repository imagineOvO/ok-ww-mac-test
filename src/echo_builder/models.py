"""Frozen data models, enums, EXP tables, and Rank 5 roll ranges for Echo building."""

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


class QualityPreset(str, Enum):
    USABLE = 'Usable'
    GOOD = 'Good'
    ENDGAME = 'Endgame'
    CUSTOM = 'Custom'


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


class RecycleKind(str, Enum):
    NONE = 'NONE'
    DIRECT_FEED = 'DIRECT_FEED'
    SALVAGE_TO_TUBES = 'SALVAGE_TO_TUBES'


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


@dataclass(frozen=True)
class SubstatRollRange:
    stat: SubstatId
    min_val: float
    max_val: float
    is_percent: bool


# Exact Rank 5 substat roll ranges from Prydwen /wuthering-waves/guides/echo-stats.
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
class SubstatPriorityEntry:
    stat: SubstatId
    rank: int
    tied_with_prev: bool = False
    soft_greater: bool = False  # True when operator is '≥' rather than '>'
    threshold_note: str | None = None


@dataclass(frozen=True)
class SonataBuildOption:
    name: str
    is_3pc: bool = False
    secondary_2pc_options: tuple[str, ...] = ()
    main_echoes: tuple[str, ...] = ()
    weight_pct: float | None = None
    rank: int | None = None


@dataclass(frozen=True)
class SlotRecommendation:
    slot_index: int
    cost: int
    preferred_main_stats: tuple[MainStatId, ...]


@dataclass(frozen=True)
class CharacterSummary:
    slug: str
    name: str
    element: str
    rarity: int


@dataclass(frozen=True)
class CharacterBuild:
    slug: str
    name: str
    element: str
    rarity: int
    sonata_options: tuple[SonataBuildOption, ...]
    slots_43311: tuple[SlotRecommendation, ...]
    substat_priority: tuple[SubstatPriorityEntry, ...]
    endgame_targets: dict[str, str] = field(default_factory=dict)
    fetched_at: str = ''


@dataclass(frozen=True)
class EchoCatalogEntry:
    name: str
    cost: int
    echo_class: str
    sonata_sets: tuple[str, ...]


@dataclass(frozen=True)
class EchoCandidate:
    name: str
    cost: int
    sonata_set: str
    main_stat: MainStatId
    level: int = 0
    substats: tuple[tuple[SubstatId, float], ...] = ()
    locked: bool = False
    equipped: bool = False
    discarded: bool = False


@dataclass(frozen=True)
class EvalDecision:
    status: EvalStatus
    score: float
    max_possible_score: float
    useful_count: int
    reason: str = ''


@dataclass
class SlotState:
    slot_index: int
    cost: int
    target_sonata_set: str | None
    allowed_main_stats: tuple[MainStatId, ...]
    preferred_echo_names: tuple[str, ...] = ()
    status: SlotStatus = SlotStatus.PENDING
    completed_echo_name: str | None = None
    completed_main_stat: MainStatId | None = None
    completed_sonata_set: str | None = None
    completed_score: float | None = None


@dataclass(frozen=True)
class InProgressEcho:
    slot_index: int
    name: str
    cost: int
    sonata_set: str
    main_stat: MainStatId
    level: int
    substats: tuple[tuple[SubstatId, float], ...] = ()


@dataclass
class BuildProgress:
    character_slug: str
    character_name: str
    primary_sonata_set: str
    secondary_2pc_set: str | None
    is_3pc_combo: bool
    cost_layout: str
    slots: list[SlotState]
    in_progress_echo: InProgressEcho | None = None
    pending_salvage_levels: list[int] = field(default_factory=list)
    needs_immediate_salvage: bool = False


@dataclass(frozen=True)
class RecycleDecision:
    kind: RecycleKind
    donor_level: int | None = None
    estimated_refund_exp: int = 0
    target_need_exp: int = 0
    reason: str = ''


@dataclass(frozen=True)
class PlannerObservation:
    bag_exhausted: bool = False
    out_of_materials: bool = False
    has_allowed_stamina: bool = True
    has_discarded_leveled_echoes: bool = False
    nightmare_done_today: bool = False


@dataclass(frozen=True)
class PlannerAction:
    kind: PlannerActionKind
    reason: str = ''
    target_sonata: str | None = None
    target_boss: str | None = None
    pending_slots: tuple[int, ...] = ()
