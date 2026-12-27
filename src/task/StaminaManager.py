"""4-way backup stamina policy and Astrite-safe Waveplate replenishment helper."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ok import Logger
from src.echo_builder.models import StaminaMode

logger = Logger.get_logger(__name__)

WAVEPLATE_CRYSTAL_TEXT = re.compile(r'結晶單質|结晶单质|Waveplate\s*Crystal', re.IGNORECASE)
CRYSTAL_SOLVENT_TEXT = re.compile(r'結晶溶劑|结晶溶剂|Crystal\s*Solvent', re.IGNORECASE)
ASTRITE_TEXT = re.compile(r'星聲|星声|Astrite', re.IGNORECASE)

_EMPTY_QTY_TEXT = re.compile(r'(?:^|\s)0\s*(?:/|$)|不足|Insufficient|None', re.IGNORECASE)


@dataclass(frozen=True)
class StaminaPolicy:
    mode: StaminaMode = StaminaMode.NONE
    allow_astrite: bool = False

    def __post_init__(self):
        if self.allow_astrite:
            raise ValueError('Astrite stamina replenishment is strictly forbidden.')

    @classmethod
    def from_label(cls, label: str) -> StaminaPolicy:
        text = (label or '').strip()
        for mode in StaminaMode:
            if text == mode.value or text.lower() == mode.name.lower():
                return cls(mode=mode, allow_astrite=False)
        return cls(mode=StaminaMode.NONE, allow_astrite=False)


def has_enough_stamina_to_enter(
    current: int,
    back_up: int,
    once: int,
    policy: StaminaPolicy,
    solvent_exhausted: bool = False,
) -> bool:
    """Return True if regular Waveplates or an allowed backup source can cover `once`."""
    if current >= once:
        return True
    if policy.mode == StaminaMode.NONE:
        return False
    if policy.mode in (StaminaMode.WAVEPLATE_CRYSTAL, StaminaMode.BOTH):
        if current + max(0, back_up) >= once:
            return True
    if policy.mode in (StaminaMode.CRYSTAL_SOLVENT, StaminaMode.BOTH):
        if not solvent_exhausted:
            return True
    return False


def decide_replenish_source(
    current: int,
    back_up: int,
    once: int,
    policy: StaminaPolicy,
    solvent_exhausted: bool = False,
) -> str | None:
    """Choose which allowed backup source to replenish from, or None to stop."""
    if current >= once:
        return None
    if policy.mode == StaminaMode.NONE:
        return None
    if policy.mode in (StaminaMode.WAVEPLATE_CRYSTAL, StaminaMode.BOTH):
        if current + max(0, back_up) >= once:
            return 'waveplate_crystal'
    if policy.mode in (StaminaMode.CRYSTAL_SOLVENT, StaminaMode.BOTH):
        if not solvent_exhausted:
            return 'crystal_solvent'
    return None


def replenish_stamina_dialog(task, source: str) -> bool:
    """Safely replenish Waveplates from an open dialog tab. Never spends Astrite."""
    if source == 'waveplate_crystal':
        pattern = WAVEPLATE_CRYSTAL_TEXT
    elif source == 'crystal_solvent':
        pattern = CRYSTAL_SOLVENT_TEXT
    else:
        return False

    try:
        tab_boxes = task.ocr(0.15, 0.18, 0.85, 0.55)
    except Exception as error:
        logger.warning(f'Could not OCR replenish dialog tabs: {error}')
        return False

    target_tabs = [b for b in (tab_boxes or []) if pattern.search(str(getattr(b, 'name', '')))]
    if not target_tabs:
        logger.warning(f'Backup stamina tab {source} not found in dialog; aborting safely.')
        return False

    chosen_tab = target_tabs[0]
    if ASTRITE_TEXT.search(str(getattr(chosen_tab, 'name', ''))):
        logger.error('Astrite guard triggered on tab selection; aborting replenishment!')
        return False

    task.click(chosen_tab, after_sleep=0.5)

    try:
        body_boxes = task.ocr(0.20, 0.25, 0.82, 0.78)
    except Exception as error:
        logger.warning(f'Could not verify replenish dialog body: {error}')
        return False

    body_text = ' '.join(str(getattr(b, 'name', '')) for b in (body_boxes or []))
    if ASTRITE_TEXT.search(body_text):
        logger.error('Astrite guard triggered on replenish dialog body; aborting without confirming!')
        return False
    if source == 'crystal_solvent' and not body_text.strip():
        return False
    if source == 'crystal_solvent' and _EMPTY_QTY_TEXT.search(body_text) and '60' not in body_text:
        logger.info('No Crystal Solvents remaining.')
        return False

    task.click_dialog_right_button()
    task.sleep(0.8)
    return True
