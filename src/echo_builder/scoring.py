"""Prydwen-weighted Echo Fit Score calculator with exact branch-and-bound pruning."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from src.echo_builder.models import (
    SUBSTAT_ROLL_RANGES,
    CharacterBuild,
    EvalDecision,
    EvalStatus,
    QualityPreset,
    SubstatId,
    SubstatPriorityEntry,
)

USEFUL_WEIGHT_THRESHOLD = 0.35
DOUBLE_CRIT_WEIGHT_THRESHOLD = 0.75
ER_THRESHOLD_RANK0_WEIGHT = 0.90
DECAY_GREATER = 0.72
DECAY_SOFT_GREATER = 0.85

_PRESET_DEFAULTS: dict[QualityPreset, tuple[float, int, bool]] = {
    QualityPreset.USABLE: (38.0, 2, False),
    QualityPreset.GOOD: (56.0, 3, True),
    QualityPreset.ENDGAME: (68.0, 4, True),
}


@dataclass(frozen=True)
class CustomScoringConfig:
    min_score: float = 56.0
    min_useful_substats: int = 3
    require_double_crit: bool | None = None
    strict_early_cut: bool = True


def compile_substat_weights(priority: Sequence[SubstatPriorityEntry]) -> dict[SubstatId, float]:
    """Compile a Prydwen substat priority chain into normalized weights in [0.0, 1.0]."""
    weights: dict[SubstatId, float] = {stat: 0.0 for stat in SubstatId}
    if not priority:
        return weights

    anchor_weight = 1.0
    skip_next_decay = False
    for idx, entry in enumerate(priority):
        if idx == 0:
            if entry.stat == SubstatId.ENERGY_REGEN and entry.threshold_note:
                weights[entry.stat] = max(weights[entry.stat], ER_THRESHOLD_RANK0_WEIGHT)
                anchor_weight = 1.0
                skip_next_decay = True
                continue
            weights[entry.stat] = max(weights[entry.stat], 1.0)
            anchor_weight = 1.0
            continue

        if skip_next_decay:
            skip_next_decay = False
            weights[entry.stat] = max(weights[entry.stat], anchor_weight)
            continue

        if entry.tied_with_prev:
            weights[entry.stat] = max(weights[entry.stat], anchor_weight)
        else:
            factor = DECAY_SOFT_GREATER if entry.soft_greater else DECAY_GREATER
            anchor_weight *= factor
            weights[entry.stat] = max(weights[entry.stat], anchor_weight)

    return weights


def roll_quality(stat: SubstatId, value: float) -> float:
    """Return normalized roll quality in [0.5, 1.0] using Prydwen Rank 5 roll ranges."""
    rng = SUBSTAT_ROLL_RANGES[stat]
    span = rng.max_val - rng.min_val
    if span <= 0:
        return 1.0
    pct = (float(value) - rng.min_val) / span
    clamped = max(0.0, min(1.0, pct))
    return 0.5 + 0.5 * clamped


class EchoScorer:
    """Scores an Echo's substats against a Prydwen character build and prunes early."""

    def __init__(
        self,
        build: CharacterBuild,
        preset: QualityPreset = QualityPreset.GOOD,
        custom: CustomScoringConfig | None = None,
    ):
        self.build = build
        self.preset = preset
        self.weights: dict[SubstatId, float] = compile_substat_weights(build.substat_priority)
        sorted_w = sorted(self.weights.values(), reverse=True)
        self._max_5_sum = sum(sorted_w[:5]) if sum(sorted_w[:5]) > 0 else 1.0

        auto_double_crit = (
            self.weights.get(SubstatId.CRIT_RATE, 0.0) >= DOUBLE_CRIT_WEIGHT_THRESHOLD
            and self.weights.get(SubstatId.CRIT_DMG, 0.0) >= DOUBLE_CRIT_WEIGHT_THRESHOLD
        )

        if preset == QualityPreset.CUSTOM and custom is not None:
            self.min_score = float(custom.min_score)
            self.min_useful = int(custom.min_useful_substats)
            self.requires_double_crit = (
                auto_double_crit if custom.require_double_crit is None else bool(custom.require_double_crit)
            )
            self.strict_early_cut = bool(custom.strict_early_cut)
        else:
            default_score, default_useful, default_cut = _PRESET_DEFAULTS.get(
                preset, _PRESET_DEFAULTS[QualityPreset.GOOD]
            )
            self.min_score = default_score
            self.min_useful = default_useful
            self.requires_double_crit = False if preset == QualityPreset.USABLE else auto_double_crit
            self.strict_early_cut = default_cut

    def score_substats(self, substats: Sequence[tuple[SubstatId, float]]) -> float:
        total = 0.0
        seen: set[SubstatId] = set()
        for stat, value in substats:
            if stat in seen:
                continue
            seen.add(stat)
            total += self.weights.get(stat, 0.0) * roll_quality(stat, value)
        return 100.0 * total / self._max_5_sum

    def evaluate(self, substats: Sequence[tuple[SubstatId, float]]) -> EvalDecision:
        unique: list[tuple[SubstatId, float]] = []
        seen: set[SubstatId] = set()
        for stat, value in substats:
            if stat not in seen:
                seen.add(stat)
                unique.append((stat, value))

        k = len(unique)
        rem = max(0, 5 - k)
        score = self.score_substats(unique)
        useful_so_far = sum(1 for stat, _ in unique if self.weights.get(stat, 0.0) >= USEFUL_WEIGHT_THRESHOLD)
        has_cr = SubstatId.CRIT_RATE in seen
        has_cd = SubstatId.CRIT_DMG in seen
        crit_count = (1 if has_cr else 0) + (1 if has_cd else 0)

        remaining_weights = sorted(
            (w for stat, w in self.weights.items() if stat not in seen),
            reverse=True,
        )[:rem]
        max_possible_score = score + 100.0 * sum(remaining_weights) / self._max_5_sum
        max_possible_useful = useful_so_far + sum(1 for w in remaining_weights if w >= USEFUL_WEIGHT_THRESHOLD)
        missing_crits = ((0 if has_cr else 1) + (0 if has_cd else 1)) if self.requires_double_crit else 0

        if self.strict_early_cut:
            if k == 1 and self.weights.get(unique[0][0], 0.0) == 0.0:
                return EvalDecision(EvalStatus.FAIL, score, max_possible_score, useful_so_far, 'dead first substat')
            if k == 2:
                if useful_so_far == 0:
                    return EvalDecision(EvalStatus.FAIL, score, max_possible_score, useful_so_far, '0 useful substats at +10')
                if self.preset == QualityPreset.ENDGAME and self.requires_double_crit and crit_count == 0:
                    return EvalDecision(EvalStatus.FAIL, score, max_possible_score, useful_so_far, '0 crit substats at +10 (Endgame)')

        if missing_crits > rem:
            return EvalDecision(
                EvalStatus.FAIL,
                score,
                max_possible_score,
                useful_so_far,
                f'cannot complete double crit ({missing_crits} missing, {rem} slots left)',
            )
        if max_possible_useful < self.min_useful:
            return EvalDecision(
                EvalStatus.FAIL,
                score,
                max_possible_score,
                useful_so_far,
                f'max useful substats {max_possible_useful} < {self.min_useful}',
            )
        if max_possible_score < self.min_score:
            return EvalDecision(
                EvalStatus.FAIL,
                score,
                max_possible_score,
                useful_so_far,
                f'max possible score {max_possible_score:.1f} < {self.min_score:.1f}',
            )

        if k >= 5:
            return EvalDecision(EvalStatus.KEEP, score, score, useful_so_far, 'meets target criteria')
        return EvalDecision(EvalStatus.CONTINUE, score, max_possible_score, useful_so_far, 'viable')
