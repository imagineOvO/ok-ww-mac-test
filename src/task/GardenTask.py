import re

from ok import Logger, run_task
from config import config
from src.Labels import Labels
from src.task.BaseWWTask import BaseWWTask
from src.task.WWOneTimeTask import WWOneTimeTask
from src.task.task_icons import task_icon

logger = Logger.get_logger(__name__)


class GardenTask(WWOneTimeTask, BaseWWTask):
    GARDEN_TARGET_POINTS = re.compile('6000')
    GARDEN_CONFIRM_TEXT = re.compile(r'^(?:确[认定]|確[認定]|Confirm)$', re.IGNORECASE)
    GARDEN_SHOP_TITLE_TEXT = re.compile(r'(?:樂園商店|乐园商店|Garden\s*Shop|Shop)', re.IGNORECASE)
    GARDEN_SHOP_BUY_TEXT = re.compile(r'(?:購買|购买|Buy)', re.IGNORECASE)
    GARDEN_SHOP_CLOSE_TEXT = re.compile(r'^(?:關閉|关闭|Close)$', re.IGNORECASE)
    GARDEN_BLESSING_TITLE_TEXT = re.compile(r'(?:幻夢祝福|幻梦祝福|Dream\s*Blessing|Blessing)', re.IGNORECASE)
    SHOP_GRID_COL_XS = (0.195, 0.275, 0.355, 0.435, 0.515, 0.595)
    SHOP_GRID_ROW_YS = (0.35, 0.52)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "🎡 自动周常乐园"
        self.icon = task_icon('garden')
        self.group_name = 'Daily Activities'
        self.group_icon = task_icon('category-daily')
        self.description = "Detect and click garden actions until the task is stopped."
        self.garden_features = [
            label.value for label in Labels
            if label.value.startswith("garden_")
        ]
        self.garden_priority_features = [
            "garden_get_skip",
            "garden_not_interested_confirm",
        ]

    def run(self):
        WWOneTimeTask.run(self)
        self.ensure_main()
        self.open_garden_weekly_page()
        if self.is_weekly_garden_completed():
            self.log_info(self.tr('Garden task completed; limit reached'), notify=True)
            return
        self.click(0.246, 0.486, after_sleep=1)
        while True:
            self.sleep(0.1)
            target = self.find_best_garden_feature()
            self.sleep(0.2)
            if target:
                self.info_set("current task", target.name)
                if target.name == 'garden_get_skip':
                    self.sleep(1)
                    self.log_info(self.tr('click garden_get_confirm'))
                    if gold := self.find_one('garden_get_gold', horizontal_variance=0.9, vertical_variance=0.15):
                        self.click(gold, after_sleep=1)
                    elif purple := self.find_one('garden_get_purple', horizontal_variance=0.9, vertical_variance=0.15):
                        self.click(purple, after_sleep=1)
                    else:
                        self.click(0.5, 0.45, after_sleep=1)
                    self._click_garden_get_confirm(target)
                    continue
                elif target.name == 'garden_not_interested':
                    not_interested = self.find_feature('garden_not_interested', vertical_variance=0.4)
                    self.click(not_interested[-1], after_sleep=1)
                    self.click(self.get_box_by_name('garden_not_interested_confirm'), after_sleep=1)
                    continue
                elif target.name in ('garden_shop_buy', 'garden_shop_close'):
                    self._handle_garden_shop()
                    continue
                elif target.name == 'garden_start_game':
                    # At Garden Entrance, choose blessing1
                    self._choose_first_blessing()
                self.log_info(self.tr('click {name} {confidence:.3f}').format(name=target.name, confidence=target.confidence))
                self.click(target, after_sleep=1)
            else:
                if self._is_garden_shop_open():
                    self._handle_garden_shop()
                    continue
                if self._is_garden_blessing_open():
                    self._select_and_confirm_blessing()
                    continue
                garden_restart = self.find_one('a_garden_restart')
                garden_back = self.find_one('a_garden_back')
                if garden_restart and garden_back:
                    # 避免因点击太快，导致[挑战失败]页面中点击[返回主页]失败
                    self.sleep(2)
                    texts = self.ocr(0.373, 0.346, 0.859, 0.615)
                    self.log_info(self.tr('Garden finished: {texts}').format(texts=texts))
                    if self.is_garden_done(texts):
                        self.click(garden_back, after_sleep=1)
                        if self.wait_feature('garden_start_game', settle_time=1, time_out=5):
                            self.back(after_sleep=1)
                        if self.wait_book('gray_book_quest', time_out=30):
                            self.click(0.927, 0.893, after_sleep=2)
                            self.click(0.927, 0.893, after_sleep=1)
                        break
                    else:
                        self.click(garden_restart, after_sleep=1)
                self.sleep(0.2)
        self.log_info(self.tr('Garden task completed; limit reached'), notify=True)

    def open_garden_weekly_page(self):
        self.openF2Book('gray_book_quest')
        self.sleep(1)
        self.click(0.343, 0.129, after_sleep=1)
        self.click(0.927, 0.893, after_sleep=3)
        self.click(0.927, 0.893, after_sleep=2)

    def is_weekly_garden_completed(self):
        current = self.ocr(0.102, 0.793, 0.284, 0.956, match=self.GARDEN_TARGET_POINTS)
        self.log_info(self.tr('Garden current: {current}').format(current=current))
        return bool(current)

    def is_garden_done(self, texts):
        text = " ".join(str(getattr(box, "name", box)) for box in texts)
        return text.count(self.GARDEN_TARGET_POINTS.pattern) != 1

    def find_best_garden_feature(self):
        matches = []
        for feature_name in self.garden_features:
            if not self.feature_exists(feature_name):
                continue
            if feature_name == 'garden_get_confirm_gray' or feature_name == 'garden_not_interested_confirm':
                continue
            if feature_name == 'garden_not_interested':
                matches.extend(self.find_feature(feature_name, vertical_variance=0.4))
            elif feature_name in ('garden_get_skip', 'garden_shop_buy', 'garden_shop_close'):
                matches.extend(self.find_feature(feature_name, vertical_variance=0.15))
            else:
                matches.extend(self.find_feature(feature_name))
        for priority_feature in self.garden_priority_features:
            priority_matches = [
                match for match in matches
                if match.name == priority_feature
            ]
            if priority_matches:
                return max(priority_matches, key=lambda box: box.confidence)
        return max(matches, key=lambda box: box.confidence, default=None)

    def _is_garden_shop_open(self) -> bool:
        if self.ocr(0.12, 0.08, 0.40, 0.18, match=self.GARDEN_SHOP_TITLE_TEXT):
            return True
        has_close = bool(self.ocr(0.76, 0.08, 0.90, 0.17, match=self.GARDEN_SHOP_CLOSE_TEXT))
        has_buy = bool(self.ocr(0.64, 0.61, 0.88, 0.73, match=self.GARDEN_SHOP_BUY_TEXT))
        return has_close and has_buy

    def _read_shop_crystals(self) -> int | None:
        boxes = self.ocr(0.67, 0.08, 0.80, 0.17) or []
        for box in boxes:
            text = str(getattr(box, 'name', box)).strip()
            match = re.search(r'\d+', text)
            if match:
                return int(match.group(0))
        return None

    def _estimate_slot_rarity(self, col_idx: int, row_idx: int) -> int:
        frame = getattr(self, 'frame', None)
        if frame is None:
            return 0
        try:
            shape = getattr(frame, 'shape', None)
            if not shape or len(shape) < 3:
                return 0
            h, w = int(shape[0]), int(shape[1])
            if h <= 0 or w <= 0:
                return 0
            cx = self.SHOP_GRID_COL_XS[col_idx]
            bar_y = self.SHOP_GRID_ROW_YS[row_idx] + 0.036
            x1 = max(0, min(w - 1, int((cx - 0.02) * w)))
            x2 = max(x1 + 1, min(w, int((cx + 0.02) * w)))
            y1 = max(0, min(h - 1, int((bar_y - 0.008) * h)))
            y2 = max(y1 + 1, min(h, int((bar_y + 0.008) * h)))
            patch = frame[y1:y2, x1:x2]
            if getattr(patch, 'size', 0) == 0:
                return 0
            import cv2
            import numpy as np
            hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
            sat = hsv[:, :, 1]
            val = hsv[:, :, 2]
            mask = (sat >= 55) & (val >= 100)
            if int(np.count_nonzero(mask)) == 0:
                return 0
            hue = float(np.median(hsv[:, :, 0][mask]))
            med_sat = float(np.median(sat[mask]))
            med_val = float(np.median(val[mask]))
            if 12 <= hue <= 36 and med_sat >= 80 and med_val >= 130:
                return 3  # Gold / Amber
            if 125 <= hue <= 165 and med_sat >= 60 and med_val >= 110:
                return 2  # Purple / Violet
            if 92 <= hue <= 124 and med_sat >= 65 and med_val >= 120:
                return 1  # Blue
            return 0
        except Exception:
            return 0

    def _scan_shop_items(self) -> list[dict]:
        boxes = self.ocr(0.15, 0.26, 0.64, 0.62) or []
        width = float(getattr(self, 'width', 0) or 0)
        height = float(getattr(self, 'height', 0) or 0)
        frame = getattr(self, 'frame', None)
        if (width <= 0 or height <= 0) and frame is not None:
            shape = getattr(frame, 'shape', None)
            if shape and len(shape) >= 2:
                height = float(shape[0])
                width = float(shape[1])
        if width <= 0 or height <= 0:
            return []

        slot_map: dict[tuple[int, int], dict] = {}
        for box in boxes:
            text = str(getattr(box, 'name', box)).strip()
            if not text or not re.fullmatch(r'[\d\s]+', text):
                continue
            match = re.search(r'\d+', text)
            if not match:
                continue
            cost = int(match.group(0))
            if not (1 <= cost <= 99):
                continue
            bx = float(getattr(box, 'x', 0)) + float(getattr(box, 'width', 0)) / 2.0
            by = float(getattr(box, 'y', 0)) + float(getattr(box, 'height', 0)) / 2.0
            norm_x = bx / width - 0.02
            norm_y = by / height - 0.055

            best_slot = None
            best_dist = 999.0
            for col_idx, cx in enumerate(self.SHOP_GRID_COL_XS):
                for row_idx, ry in enumerate(self.SHOP_GRID_ROW_YS):
                    dist = ((norm_x - cx) ** 2 + (norm_y - ry) ** 2) ** 0.5
                    if dist < best_dist:
                        best_dist = dist
                        best_slot = (col_idx, row_idx)
            if best_slot is None or best_dist > 0.085:
                continue
            existing = slot_map.get(best_slot)
            if existing is None or cost < existing['cost']:
                col_idx, row_idx = best_slot
                slot_map[best_slot] = {
                    'col': col_idx,
                    'row': row_idx,
                    'cost': cost,
                    'rarity': self._estimate_slot_rarity(col_idx, row_idx),
                    'click_x': self.SHOP_GRID_COL_XS[col_idx],
                    'click_y': self.SHOP_GRID_ROW_YS[row_idx],
                }
        return list(slot_map.values())

    def _click_garden_shop_buy(self) -> bool:
        buy_matches = self.ocr(0.64, 0.61, 0.88, 0.73, match=self.GARDEN_SHOP_BUY_TEXT)
        if buy_matches:
            self.click(buy_matches[0], after_sleep=0.8)
            return True
        buy_box = self.find_one(
            'garden_shop_buy',
            horizontal_variance=0.1,
            vertical_variance=0.15,
            threshold=0.7,
        )
        if buy_box:
            self.click(buy_box, after_sleep=0.8)
            return True
        self.click(0.76, 0.67, after_sleep=0.8)
        return True

    def _click_garden_shop_close(self) -> bool:
        close_matches = self.ocr(0.76, 0.08, 0.90, 0.17, match=self.GARDEN_SHOP_CLOSE_TEXT)
        if close_matches:
            self.click(close_matches[0], after_sleep=1.0)
            return True
        close_box = self.find_one(
            'garden_shop_close',
            horizontal_variance=0.1,
            vertical_variance=0.15,
            threshold=0.7,
        )
        if close_box:
            self.click(close_box, after_sleep=1.0)
            return True
        self.click(0.822, 0.125, after_sleep=1.0)
        return True

    def _handle_garden_shop(self) -> int:
        bought_count = 0
        skipped_slots: set[tuple[int, int]] = set()
        for _ in range(8):
            crystals = self._read_shop_crystals()
            if crystals is None or crystals <= 0:
                self.log_info(f'Garden shop crystals unavailable or depleted ({crystals}); closing shop')
                break
            items = self._scan_shop_items()
            affordable = [
                it for it in items
                if 0 < it['cost'] <= crystals and (it['col'], it['row']) not in skipped_slots
            ]
            if not affordable:
                self.log_info(f'Garden shop has no affordable items for {crystals} crystals; closing shop')
                break
            best = max(affordable, key=lambda it: (it['rarity'], it['cost'], -it['row'], -it['col']))
            self.log_info(
                f"Garden shop buying slot ({best['row']}, {best['col']}) "
                f"rarity={best['rarity']} cost={best['cost']} crystals={crystals}"
            )
            self.click(best['click_x'], best['click_y'], after_sleep=0.6)
            self._click_garden_shop_buy()
            after_crystals = self._read_shop_crystals()
            if after_crystals is not None and after_crystals >= crystals:
                skipped_slots.add((best['col'], best['row']))
            else:
                bought_count += 1

        self._click_garden_shop_close()
        self.sleep(0.5)
        if self._is_garden_shop_open():
            self._click_garden_shop_close()
        return bought_count

    def _is_garden_blessing_open(self) -> bool:
        return bool(self.ocr(0.40, 0.20, 0.84, 0.33, match=self.GARDEN_BLESSING_TITLE_TEXT))

    def _click_blessing_confirm(self) -> bool:
        confirm_matches = self.ocr(0.68, 0.74, 0.96, 0.92, match=self.GARDEN_CONFIRM_TEXT)
        if confirm_matches:
            self.click(confirm_matches[0], after_sleep=1.5)
            return True
        self.click(0.83, 0.825, after_sleep=1.5)
        return True

    def _select_and_confirm_blessing(self) -> None:
        self.click(0.37, 0.52, after_sleep=1.0)
        self._click_blessing_confirm()

    def _click_garden_get_confirm(self, skip_box=None):
        confirm_matches = self.ocr(0.62, 0.72, 0.92, 0.94, match=self.GARDEN_CONFIRM_TEXT)
        if confirm_matches:
            self.click(confirm_matches[0], after_sleep=1)
            return True

        confirm_box = self.find_one(
            'garden_get_confirm_gray',
            horizontal_variance=0.08,
            vertical_variance=0.15,
            threshold=0.7,
        )
        if confirm_box:
            width = getattr(self, 'width', 0)
            click_x = int(confirm_box.x + confirm_box.width * 2)
            if width > 0:
                click_x = min(click_x, int(width * 0.88))
            click_y = int(confirm_box.y + confirm_box.height / 2)
            self.click(click_x, click_y, after_sleep=1)
            return True

        width = getattr(self, 'width', 0)
        if skip_box is not None and width > 0:
            self.click(int(width * 0.77), int(skip_box.y + skip_box.height / 2), after_sleep=1)
            return True

        self.click(self.get_box_by_name('garden_get_confirm_gray'), after_sleep=1)
        return True

    def _choose_first_blessing(self):
        """At Garden Entrance, choose first blessing and click bottom-right Confirm."""
        self.click(965 / 1920, 860 / 1080, after_sleep=2)
        self._select_and_confirm_blessing()
        if self._is_garden_blessing_open():
            self._select_and_confirm_blessing()


if __name__ == "__main__":
    run_task(config, task=GardenTask, debug=True)
