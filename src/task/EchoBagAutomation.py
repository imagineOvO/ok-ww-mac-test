"""Multi-language (zh_TW / zh_CN / en_US) & 16:10/16:9 Echo Bag automation adapter."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable

from ok import Logger
from ok.feature.Box import get_bounding_box
from src.echo_builder.glossary import (
    match_echo_name,
    match_sonata_name,
    normalize_main_stat,
    normalize_substat,
)
from src.echo_builder.models import EchoCandidate, InProgressEcho, MainStatId, SubstatId
from src.macos_support.aspect_ratio import resolve_effective_aspect_ratio

logger = Logger.get_logger(__name__)

# Verified left-sidebar Echo icon position (matches MergeEchoTask.ECHO_TAB_POS).
ECHO_TAB_POS = (0.034, 0.293)

_DEVELOP_BTN_RE = re.compile(r'培養|培养|Develop|Upgrade', re.IGNORECASE)
_STAGED_ADD_RE = re.compile(r'階段放入|阶段放入|Auto[-\s]?Add|Staged\s*Insert', re.IGNORECASE)
_ENHANCE_TUNE_RE = re.compile(r'強化並調諧|强化并调谐|Enhance\s*(?:&|and)\s*Tune', re.IGNORECASE)
_POPUP_SKIP_RE = re.compile(r'不再提示|調諧成功|调谐成功|Tuned|點擊任|点击任|Tap\s+to\s+close|Click\s+anywhere', re.IGNORECASE)
_OUT_OF_MATS_RE = re.compile(r'不足|不夠|不够|Insufficient|Not\s+enough|Lack', re.IGNORECASE)
_EQUIPPED_RE = re.compile(r'已裝備|已装备|Equipped|裝備中|装备中', re.IGNORECASE)
_DISCARD_RE = re.compile(r'回收|分解|棄置|弃置|Salvage|Recycle|Discard', re.IGNORECASE)
_CONFIRM_RE = re.compile(r'確認|确认|Confirm', re.IGNORECASE)

_NUMBER_RE = re.compile(r'^[\d.,]+[%％]?$')
_LEVEL_RE = re.compile(r'\+\s*(\d{1,2})\b')
_COST_RE = re.compile(r'COST\s*([134])|費用\s*([134])|费用\s*([134])', re.IGNORECASE)

_GRID_COLS = 5
_GRID_ROWS = 5
DEFAULT_MAX_BAG_SCAN_PAGES = 12

_REGIONS_16_9 = {
    'detail_panel': (0.64, 0.10, 0.98, 0.84),
    'enhance_button': (0.80, 0.85, 0.98, 0.96),
    'substats_panel': (0.08, 0.28, 0.42, 0.56),
    'staged_add': (0.08, 0.58, 0.40, 0.86),
    'enhance_action': (0.08, 0.87, 0.34, 0.97),
    'sort_button': (0.31, 0.88, 0.40, 0.95),
    'salvage_button': (0.02, 0.88, 0.10, 0.96),
    'grid_top_left': (0.12, 0.20, 0.16, 0.24),
    'grid_step': (0.085, 0.145, 0.99, 0.99),
}

_REGIONS_16_10 = {
    'detail_panel': (0.64, 0.11, 0.98, 0.83),
    'enhance_button': (0.80, 0.84, 0.98, 0.96),
    'substats_panel': (0.08, 0.29, 0.42, 0.56),
    'staged_add': (0.08, 0.59, 0.40, 0.86),
    'enhance_action': (0.08, 0.86, 0.34, 0.97),
    'sort_button': (0.31, 0.87, 0.40, 0.95),
    'salvage_button': (0.02, 0.87, 0.10, 0.96),
    'grid_top_left': (0.12, 0.21, 0.16, 0.25),
    'grid_step': (0.085, 0.138, 0.99, 0.99),
}


def crop_regions_for_aspect(aspect: str) -> dict[str, tuple[float, float, float, float]]:
    """Return normalized [0, 1] crop rectangles calibrated for 16:10 or 16:9."""
    return dict(_REGIONS_16_10 if aspect == '16:10' else _REGIONS_16_9)


def is_safe_to_recycle(candidate: EchoCandidate) -> bool:
    """Hard safety invariant: only unlocked, unequipped, discarded leveled echoes."""
    return bool(
        candidate.discarded
        and not candidate.locked
        and not candidate.equipped
        and candidate.level > 0
    )


def _parse_float(text: str) -> float:
    cleaned = str(text).strip().replace('％', '%').replace(',', '').rstrip('%')
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def _candidate_key(cand: EchoCandidate) -> tuple[str, int, int, str, str]:
    return (cand.name, cand.cost, cand.level, cand.sonata_set, cand.main_stat.value)


def parse_enhance_substats_ocr(boxes) -> tuple[tuple[SubstatId, float], ...]:
    """Pair OCR stat labels and numeric values by vertical proximity across 3 languages."""
    labels = []
    values = []
    for box in boxes or []:
        text = str(getattr(box, 'name', '')).strip()
        if not text or '輔音' in text or '辅音' in text:
            continue
        if _NUMBER_RE.match(text):
            values.append(box)
        elif normalize_substat(text, '') is not None:
            labels.append(box)

    labels.sort(key=lambda b: b.y)
    unmatched = list(values)
    results: list[tuple[SubstatId, float]] = []
    for lbl in labels:
        val_text = '0'
        if unmatched:
            closest = min(unmatched, key=lambda v: abs(lbl.y - v.y))
            val_text = str(closest.name).strip()
            unmatched.remove(closest)
        stat = normalize_substat(str(lbl.name).strip(), val_text)
        if stat is not None:
            results.append((stat, _parse_float(val_text)))
    return tuple(results)


def parse_echo_detail_ocr(
    boxes,
    width: int,
    height: int,
    *,
    locked: bool = False,
    discarded: bool = False,
) -> EchoCandidate | None:
    """Parse an Echo detail pane OCR result into an EchoCandidate."""
    _ = (width, height)
    if not boxes:
        return None
    texts = [str(getattr(b, 'name', '')).strip() for b in boxes if str(getattr(b, 'name', '')).strip()]
    if not texts:
        return None

    name = ''
    cost = 0
    level = 0
    sonata_set = ''
    main_stat: MainStatId | None = None
    equipped = False

    for text in texts:
        if _EQUIPPED_RE.search(text):
            equipped = True
        if cost == 0:
            cm = _COST_RE.search(text)
            if cm:
                cost = int(next(g for g in cm.groups() if g is not None))
        lm = _LEVEL_RE.search(text)
        if lm and text.replace(' ', '').startswith('+'):
            level = int(lm.group(1))
        if not sonata_set:
            s = match_sonata_name(text)
            if s:
                sonata_set = s
                continue
        if not name:
            e = match_echo_name(text)
            if e:
                name = e
                continue
        if main_stat is None and not _NUMBER_RE.match(text):
            ms = normalize_main_stat(text)
            if ms is not None:
                main_stat = ms

    if not name:
        for text in texts:
            if _COST_RE.search(text) or _LEVEL_RE.match(text) or _NUMBER_RE.match(text):
                continue
            if match_sonata_name(text) or normalize_main_stat(text):
                continue
            name = text
            break

    if not name or cost not in (1, 3, 4) or not sonata_set or main_stat is None:
        return None

    return EchoCandidate(
        name=name,
        cost=cost,
        sonata_set=sonata_set,
        main_stat=main_stat,
        level=level,
        locked=locked,
        equipped=equipped,
        discarded=discarded,
    )


def detect_out_of_materials_ocr(boxes) -> bool:
    """Detect insufficient EXP / Tuner / material OCR warnings in zh_TW, zh_CN, or en_US."""
    for box in boxes or []:
        if _OUT_OF_MATS_RE.search(str(getattr(box, 'name', ''))):
            return True
    return False


class EnhanceStepStatus(Enum):
    OK = 'OK'
    OUT_OF_MATERIALS = 'OUT_OF_MATERIALS'
    FAILED = 'FAILED'


@dataclass(frozen=True)
class EnhanceStepResult:
    status: EnhanceStepStatus
    level: int
    substats: tuple[tuple[SubstatId, float], ...] = ()
    message: str = ''


class EchoBagAutomation:
    """Thin UI adapter for Echo Bag scanning, staged enhancement, safe salvage, and locking."""

    def __init__(self, task):
        self.task = task

    def _regions(self) -> dict[str, tuple[float, float, float, float]]:
        aspect = resolve_effective_aspect_ratio(
            getattr(self.task, 'width', 1920),
            getattr(self.task, 'height', 1200),
        )
        return crop_regions_for_aspect(aspect)

    def _read_lock_and_discard_flags(self) -> tuple[bool, bool]:
        locked = False
        discarded = False
        try:
            lock_box = get_bounding_box([
                self.task.get_box_by_name('echo_locked'),
                self.task.get_box_by_name('echo_not_locked'),
            ]).scale(1.05)
            hit = self.task.find_best_match_in_box(lock_box, ['echo_locked', 'echo_not_locked'], threshold=0.7)
            locked = bool(hit and hit.name == 'echo_locked')
        except Exception:
            pass
        try:
            drop_box = get_bounding_box([
                self.task.get_box_by_name('echo_dropped'),
                self.task.get_box_by_name('echo_not_dropped'),
            ]).scale(1.05)
            hit = self.task.find_best_match_in_box(drop_box, ['echo_dropped', 'echo_not_dropped'], threshold=0.7)
            discarded = bool(hit and hit.name == 'echo_dropped')
        except Exception:
            pass
        return locked, discarded

    def find_develop_button(self):
        r = self._regions()['enhance_button']
        return self.task.ocr(*r, match=_DEVELOP_BTN_RE)

    def open_echo_bag(self, sort_ascending: bool = True) -> bool:
        regions = self._regions()
        if not self.find_develop_button():
            self.task.ensure_main(time_out=30)
            bag_key = self.task.key_config.get('Bag Key', 'b')
            self.task.send_key(bag_key, after_sleep=2.0)
            self.task.click_relative(*ECHO_TAB_POS, after_sleep=1.2)
        if not self.find_develop_button():
            return False
        if not sort_ascending:
            sb = regions['sort_button']
            self.task.click_relative((sb[0] + sb[2]) / 2, (sb[1] + sb[3]) / 2, after_sleep=0.5)
        return True

    def read_selected_echo_info(self) -> EchoCandidate | None:
        r = self._regions()['detail_panel']
        boxes = self.task.ocr(*r)
        locked, discarded = self._read_lock_and_discard_flags()
        return parse_echo_detail_ocr(
            boxes,
            getattr(self.task, 'width', 1920),
            getattr(self.task, 'height', 1200),
            locked=locked,
            discarded=discarded,
        )

    def scan_and_select_candidate(
        self,
        matcher: Callable[[EchoCandidate], list[int]],
        max_pages: int = DEFAULT_MAX_BAG_SCAN_PAGES,
    ) -> tuple[EchoCandidate, list[int]] | None:
        regions = self._regions()
        gx0, gy0 = regions['grid_top_left'][0], regions['grid_top_left'][1]
        dx, dy = regions['grid_step'][0], regions['grid_step'][1]
        pages = max(1, int(max_pages))
        prev_fingerprint = None

        for page in range(pages):
            first_key = None
            last_key = None
            for row in range(_GRID_ROWS):
                for col in range(_GRID_COLS):
                    cx = gx0 + col * dx
                    cy = gy0 + row * dy
                    self.task.click_relative(cx, cy, after_sleep=0.3)
                    cand = self.read_selected_echo_info()
                    if cand is None:
                        continue
                    key = _candidate_key(cand)
                    if first_key is None:
                        first_key = key
                    last_key = key
                    slot_indices = matcher(cand)
                    if slot_indices:
                        return cand, list(slot_indices)
            fingerprint = (first_key, last_key)
            if first_key is None or (prev_fingerprint is not None and fingerprint == prev_fingerprint):
                break
            prev_fingerprint = fingerprint
            if page + 1 < pages:
                self.task.scroll_relative(gx0 + 2 * dx, gy0 + 2 * dy, -5)
                self.task.sleep(0.8)
        return None

    def find_and_select_in_progress(
        self,
        target: InProgressEcho,
        max_pages: int = DEFAULT_MAX_BAG_SCAN_PAGES,
    ) -> EchoCandidate | None:
        if not self.open_echo_bag(sort_ascending=False):
            return None
        regions = self._regions()
        gx0, gy0 = regions['grid_top_left'][0], regions['grid_top_left'][1]
        dx, dy = regions['grid_step'][0], regions['grid_step'][1]
        target_name = (match_echo_name(target.name) or target.name).strip().lower()
        pages = max(1, int(max_pages))
        prev_fingerprint = None

        for page in range(pages):
            first_key = None
            last_key = None
            for row in range(_GRID_ROWS):
                for col in range(_GRID_COLS):
                    self.task.click_relative(gx0 + col * dx, gy0 + row * dy, after_sleep=0.3)
                    cand = self.read_selected_echo_info()
                    if cand is None:
                        continue
                    key = _candidate_key(cand)
                    if first_key is None:
                        first_key = key
                    last_key = key
                    if cand.discarded or cand.locked or cand.equipped:
                        continue
                    cand_name = (match_echo_name(cand.name) or cand.name).strip().lower()
                    if (
                        cand_name == target_name
                        and cand.cost == target.cost
                        and cand.sonata_set == target.sonata_set
                        and cand.main_stat == target.main_stat
                        and cand.level == target.level
                    ):
                        return cand
            fingerprint = (first_key, last_key)
            if first_key is None or (prev_fingerprint is not None and fingerprint == prev_fingerprint):
                break
            prev_fingerprint = fingerprint
            if page + 1 < pages:
                self.task.scroll_relative(gx0 + 2 * dx, gy0 + 2 * dy, -5)
                self.task.sleep(0.8)
        return None

    def enter_enhance_screen(self) -> bool:
        start = time.time()
        while time.time() - start < 5:
            btn = self.find_develop_button()
            if not btn:
                return True
            self.task.click(btn, after_sleep=0.5)
        return not self.find_develop_button()

    def enhance_one_step(self) -> EnhanceStepResult:
        """Advance one +5 checkpoint via Staged Insert (tubes only; failed echoes salvage via Bag)."""
        regions = self._regions()
        sa = regions['staged_add']
        add_btn = self.task.wait_ocr(*sa, match=_STAGED_ADD_RE, time_out=2)
        if not add_btn:
            return EnhanceStepResult(EnhanceStepStatus.OUT_OF_MATERIALS, 0, message='staged add unavailable')
        self.task.click(add_btn, after_sleep=0.35)

        warning_boxes = self.task.ocr(0.15, 0.30, 0.85, 0.85)
        if detect_out_of_materials_ocr(warning_boxes):
            return EnhanceStepResult(EnhanceStepStatus.OUT_OF_MATERIALS, 0, message='insufficient materials')

        ea = regions['enhance_action']
        if not self.task.wait_click_ocr(*ea, match=_ENHANCE_TUNE_RE, settle_time=0.1, after_sleep=1.5):
            return EnhanceStepResult(EnhanceStepStatus.OUT_OF_MATERIALS, 0, message='enhance button unavailable')

        while handle := self.task.wait_ocr(0.24, 0.18, 0.75, 0.98, match=_POPUP_SKIP_RE, time_out=1.8):
            if '不再提示' in handle[0].name:
                self.task.click_skip_dialog_confirm()
            else:
                self.task.click(handle, after_sleep=0.8)

        sub_boxes = self.task.ocr(*regions['substats_panel'])
        substats = parse_enhance_substats_ocr(sub_boxes)
        level = min(25, len(substats) * 5)
        return EnhanceStepResult(EnhanceStepStatus.OK, level=level, substats=substats)

    def _exit_enhance_to_bag(self) -> None:
        start = time.time()
        while not self.find_develop_button() and time.time() - start < 8:
            self.task.send_key('esc', after_sleep=0.5)

    def discard_and_exit_enhance(self) -> None:
        start = time.time()
        while time.time() - start < 4:
            _, discarded = self._read_lock_and_discard_flags()
            if discarded:
                break
            self.task.send_key('z', after_sleep=0.8)
        self._exit_enhance_to_bag()

    def lock_and_exit_enhance(self, screenshot_name: str) -> None:
        start = time.time()
        while time.time() - start < 4:
            locked, _ = self._read_lock_and_discard_flags()
            if locked:
                break
            self.task.send_key('c', after_sleep=0.8)
        try:
            crop = self.task.box_of_screen(0.08, 0.09, 0.38, 0.56).crop_frame(self.task.frame)
            self.task.screenshot(name=screenshot_name, frame=crop)
        except Exception as error:
            logger.debug(f'Could not save completed echo screenshot: {error}')
        self._exit_enhance_to_bag()

    def salvage_discarded_leveled_echoes(self, max_items: int = 20) -> int:
        """Safely salvage ONLY unlocked, unequipped, discarded leveled echoes in Bag."""
        if not self.open_echo_bag(sort_ascending=False):
            return 0
        regions = self._regions()
        sb = regions['salvage_button']
        self.task.click_relative((sb[0] + sb[2]) / 2, (sb[1] + sb[3]) / 2, after_sleep=0.8)
        gx0, gy0 = regions['grid_top_left'][0], regions['grid_top_left'][1]
        dx, dy = regions['grid_step'][0], regions['grid_step'][1]
        selected = 0

        for row in range(_GRID_ROWS):
            for col in range(_GRID_COLS):
                if selected >= max_items:
                    break
                self.task.click_relative(gx0 + col * dx, gy0 + row * dy, after_sleep=0.25)
                cand = self.read_selected_echo_info()
                if cand is None or not is_safe_to_recycle(cand):
                    if cand is not None:
                        self.task.click_relative(gx0 + col * dx, gy0 + row * dy, after_sleep=0.2)
                    continue
                selected += 1

        if selected > 0:
            confirm = self.task.wait_ocr(0.60, 0.80, 0.96, 0.96, match=_DISCARD_RE, time_out=2)
            if confirm:
                self.task.click(confirm, after_sleep=0.6)
                popup = self.task.wait_ocr(0.45, 0.55, 0.85, 0.85, match=_CONFIRM_RE, time_out=2)
                if popup:
                    self.task.click(popup, after_sleep=1.0)
        self._exit_enhance_to_bag()
        return selected
