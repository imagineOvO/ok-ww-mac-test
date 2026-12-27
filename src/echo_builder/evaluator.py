"""Direct substat checklist evaluator with exact branch-and-bound pruning at every +5 step."""

from __future__ import annotations

from typing import Sequence

from src.echo_builder.models import (
    ChecklistEvaluation,
    ChecklistRuleConfig,
    EchoCardSpec,
    EvalStatus,
    SUBSTAT_ROLL_RANGES,
    SubstatId,
)

_MAX_CRIT_RATE = SUBSTAT_ROLL_RANGES[SubstatId.CRIT_RATE].max_val  # 10.5
_MAX_CRIT_DMG = SUBSTAT_ROLL_RANGES[SubstatId.CRIT_DMG].max_val  # 21.0


class EchoChecklistEvaluator:
    """Evaluates an Echo's revealed substats against a single EchoCardSpec."""

    def __init__(self, rules: ChecklistRuleConfig | None = None):
        self.rules = rules or ChecklistRuleConfig()

    def effective_min_useful(self, card: EchoCardSpec) -> int:
        if not card.useful_substats:
            return 0
        clamped = max(1, min(5, int(self.rules.min_useful_substats)))
        return min(clamped, len(card.useful_substats))

    def double_crit_applies(self, card: EchoCardSpec) -> bool:
        if not self.rules.require_double_crit:
            return False
        useful = set(card.useful_substats)
        return SubstatId.CRIT_RATE in useful and SubstatId.CRIT_DMG in useful

    def evaluate(
        self,
        card: EchoCardSpec,
        substats: Sequence[tuple[SubstatId, float]],
    ) -> ChecklistEvaluation:
        revealed = tuple(substats)[:5]
        k = len(revealed)
        rem = 5 - k
        card_useful = set(card.useful_substats)
        effective_min = self.effective_min_useful(card)
        need_double_crit = self.double_crit_applies(card)

        stats_seen = {s for s, _ in revealed}
        has_cr = SubstatId.CRIT_RATE in stats_seen
        has_cd = SubstatId.CRIT_DMG in stats_seen
        double_crit_met = (has_cr and has_cd) if need_double_crit else True

        current_cv = 0.0
        for s, val in revealed:
            if s == SubstatId.CRIT_RATE:
                current_cv += float(val)
            elif s == SubstatId.CRIT_DMG:
                current_cv += float(val) / 2.0

        useful = sum(1 for s, _ in revealed if s in card_useful)

        # 1. Zero checked substats means match Cost + Set + Main Stat only.
        if effective_min == 0:
            if k < 5:
                return ChecklistEvaluation(EvalStatus.CONTINUE, useful, 0, current_cv, True, 'no_substat_filter')
            return ChecklistEvaluation(EvalStatus.KEEP, useful, 0, current_cv, True, 'no_substat_filter_keep')

        # 3. First substat must be useful at +5.
        if k == 1 and self.rules.first_substat_must_be_useful and useful == 0:
            return ChecklistEvaluation(EvalStatus.FAIL, useful, effective_min, current_cv, False, 'first_substat_dead')

        # 4. Double crit reachability & early-cut before any crit appears.
        if need_double_crit:
            missing_crit = int(not has_cr) + int(not has_cd)
            if missing_crit > rem:
                return ChecklistEvaluation(
                    EvalStatus.FAIL, useful, effective_min, current_cv, False, 'double_crit_unreachable'
                )
            if self.rules.early_cut_before_double_crit and missing_crit == 2 and useful < k:
                return ChecklistEvaluation(
                    EvalStatus.FAIL, useful, effective_min, current_cv, False, 'early_cut_before_crit'
                )

        # 5. Useful substat count reachability.
        if useful + rem < effective_min:
            return ChecklistEvaluation(
                EvalStatus.FAIL, useful, effective_min, current_cv, double_crit_met, 'min_useful_unreachable'
            )

        # 6. Optional minimum Crit Value branch-and-bound.
        min_cv = float(self.rules.min_crit_value or 0.0)
        if min_cv > 0.0 and need_double_crit:
            max_possible_cv = current_cv + (0.0 if has_cr else _MAX_CRIT_RATE) + (0.0 if has_cd else _MAX_CRIT_DMG / 2.0)
            if max_possible_cv + 1e-6 < min_cv:
                return ChecklistEvaluation(
                    EvalStatus.FAIL, useful, effective_min, current_cv, double_crit_met, 'min_cv_unreachable'
                )

        # 7. Not yet +25.
        if k < 5:
            return ChecklistEvaluation(EvalStatus.CONTINUE, useful, effective_min, current_cv, double_crit_met, 'viable')

        # 8. Final check at +25.
        if useful < effective_min:
            return ChecklistEvaluation(EvalStatus.FAIL, useful, effective_min, current_cv, double_crit_met, 'min_useful_missed')
        if need_double_crit and not double_crit_met:
            return ChecklistEvaluation(EvalStatus.FAIL, useful, effective_min, current_cv, False, 'double_crit_missed')
        if min_cv > 0.0 and need_double_crit and current_cv + 1e-6 < min_cv:
            return ChecklistEvaluation(EvalStatus.FAIL, useful, effective_min, current_cv, double_crit_met, 'min_cv_missed')
        return ChecklistEvaluation(EvalStatus.KEEP, useful, effective_min, current_cv, double_crit_met, 'keep')
