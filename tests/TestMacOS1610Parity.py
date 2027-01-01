"""Automated macOS 16:10 parity gate for templates, geometry, ratio checks, and Windows isolation."""

import ast
import copy
import os
from pathlib import Path
import re
import sys
import types
import unittest
from unittest.mock import patch

import cv2
import numpy as np

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import config as app_config
from ok.feature.Box import Box
from ok.feature.FeatureSet import FeatureSet, _parse_crop_filename, scale_by_anchor
import src.macos_support as macos_support
from src.macos_support import tall_viewport

REPO_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = REPO_ROOT / 'assets' / 'templates'
SRC_DIR = REPO_ROOT / 'src'
SRC_TASK_DIR = SRC_DIR / 'task'

EXPECTED_MACOS_VCENTER_FEATURES = frozenset({
    'claim_stamina_sign',
    'gem_add_stamina',
    'gray_confirm_exit_button',
    'skip_quest_confirm',
    'skip_quest_confirm_new',
    'skip_dialog_confirm',
    'message_dialog',
    'login_close',
    'echo_enhance_confirm',
    'map_way_point_pop_up_box',
    'garden_confirm',
    'garden_continue_game',
    'garden_new_stage',
    'garden_unpause',
    'garden_get_gold',
    'garden_get_purple',
    'garden_get_skip',
    'garden_get_confirm_gray',
    'garden_not_interested_confirm',
    'garden_tip_close',
    'garden_shop_buy',
    'garden_shop_close',
    'a_garden_back',
    'a_garden_restart',
})

# Top-anchored templates whose reference y > 0.5 (FeatureSet bottom-anchors them unless
# the caller supplies an explicit top-anchored / full-column box).
TOP_BELOW_HALF_BOX_GUARDED = frozenset({
    'gray_book_all_monsters',
    'echo_box_sidebar_anchor',
    'echo_box_special_normal',
    'echo_box_special_hover',
    'echo_box_special_selected',
    'echo_box_item_6',
    'echo_box_item_7',
    'new_realm_4',
})

# Mid-screen templates searched with an explicit caller box= or wide vertical_variance,
# or known non-vcenter / letterboxed overlays with dedicated search handling.
EXPLICIT_BOX_OR_WIDE_VARIANCE = frozenset({
    'abyss_start_marker',
    'abyss_tower_start_marker',
    'arrow',
    'big_map_diamond',
    'big_map_star',
    'boss_check_mark',
    'boss_no_check_mark',
    'boss_proceed',
    'box_gray_book',
    'btn_dialog_3dots',
    'btn_dialog_arrow',
    'dialog_3_dots',
    'douling_gen',
    'douling_zhen',
    'echo_box_item_1',
    'echo_box_item_1_selected',
    'echo_box_item_2',
    'echo_box_item_3',
    'echo_box_item_4',
    'echo_box_item_5',
    'echo_dropped',
    'echo_locked',
    'echo_not_dropped',
    'echo_not_locked',
    'f_break',
    'garden_not_interested',
    'gray_book_boss',
    'gray_book_quest',
    'map_way_point',
    'map_way_point_big',
    'merge_echo_check',
    'pick_up_xinyao_icon',
    'skip_dialog_new',
    'star',
    'switch_account',
    'treasure_icon',
    'wheel_levitator',
})

# Templates loaded directly via read_feature_crops(adjust=False) and scaled by caller code.
CALLER_SCALED = frozenset({
    *(f'boss_picker_field_{i:02d}' for i in range(1, 26)),
    *(f'boss_picker_weekly_{i:02d}' for i in range(1, 13)),
    'echo_fusion_discard',
    'echo_fusion_minus',
    'guide_discord',
    'guide_nightmare',
    'guide_tacet',
})

# Legacy / unreferenced templates in assets/templates/ (not searched by src/).
UNUSED_TEMPLATES = frozenset({
    'absorb_en_US',
    'absorb_zh_CN',
    'account_close',
    'account_drop_down',
    'big_map_skull',
    'book_wuyin',
    'box_arrow',
    'box_char1_switch_wave',
    'box_char2_switch_wave',
    'box_char3_switch_wave',
    'char_1_lib_check_mark',
    'char_2_lib_check_mark',
    'char_3_lib_check_mark',
    'char_4_text',
    'con_full_electric',
    'con_full_fire',
    'con_full_havoc',
    'con_full_ice',
    'con_full_spectro',
    'con_full_wind',
    'con_mark_char_1',
    'con_mark_char_2',
    'con_mark_char_3',
    'echo_enhance_success',
    'echo_enhance_to',
    'gray_book_boss_highlight',
    'gray_book_weekly',
    'gray_combat_count_down',
    'gray_crownless_battle',
    'gray_custom_way_point',
    'login_account',
    'map_my_location',
    'purple_target_distance_icon',
    'red_dot',
    'set_name_9',
    'set_name_10',
    'set_name_11',
    'set_name_12',
    'set_name_13',
    'target_enemy_white',
    'teleport_port',
    'ww',
})


def _load_template_metadata():
    entries = {}
    for path in sorted(TEMPLATE_DIR.iterdir()):
        if not path.is_file() or path.suffix.lower() != '.png':
            continue
        name, iw, ih, x, y = _parse_crop_filename(path.name)
        img = cv2.imread(str(path))
        assert img is not None, f'Failed to decode template {path}'
        h, w = img.shape[:2]
        entries[name] = {
            'path': path,
            'iw': iw,
            'ih': ih,
            'x': x,
            'y': y,
            'w': w,
            'h': h,
            'cx': (x + w / 2.0) / iw,
            'cy': (y + h / 2.0) / ih,
            'img': img,
        }
    return entries


def _macos_template_matching_config():
    cfg = copy.deepcopy(app_config.config)
    macos_support.apply_macos_config(cfg)
    return dict(cfg['template_matching'])


def _build_macos_feature_set():
    matching = _macos_template_matching_config()
    return FeatureSet(
        debug=False,
        coco_json='',
        default_horizontal_variance=matching['default_horizontal_variance'],
        default_vertical_variance=matching['default_vertical_variance'],
        default_threshold=matching['default_threshold'],
        feature_processor=matching['feature_processor'],
        hcenter_features=matching['hcenter_features'],
        vcenter_features=matching['vcenter_features'],
        template_folder=str(TEMPLATE_DIR),
    )


def _is_top_hud_char_or_box(name: str, y: int, ih: int) -> bool:
    if y > ih / 2:
        return False
    return (
        name.startswith('char_')
        or name.startswith('box_char_')
        or name.startswith('lib_mark_char_')
        or name.startswith('lib_ready_')
        or name in ('Augusta', 'yangyang_sp', 'chang_changli', 'box_minimap')
    )


def _is_bottom_hud_combat_template(name: str, y: int, ih: int) -> bool:
    if y <= ih / 2:
        return False
    return (
        name.startswith('box_')
        or name.startswith('has_target')
        or name.startswith('no_target')
        or name.startswith('con_')
        or name in ('gray_button_challenge', 'gray_start_battle', 'team_start_challenge')
    )


class TestMacOS1610Parity(unittest.TestCase):
    def test_all_templates_in_danger_zone_are_explicitly_classified(self):
        templates = _load_template_metadata()
        self.assertGreaterEqual(len(templates), 350)

        mac_cfg = _macos_template_matching_config()
        vcenter_set = set(mac_cfg['vcenter_features'])
        for expected in EXPECTED_MACOS_VCENTER_FEATURES:
            self.assertIn(expected, macos_support._MACOS_VCENTER_FEATURES)
            self.assertIn(expected, vcenter_set)

        unclassified = []
        for name, meta in templates.items():
            cy = meta['cy']
            if not (0.12 <= cy <= 0.88):
                continue
            is_vcenter = ('vcenter' in name) or (name in vcenter_set)
            is_top = meta['y'] <= meta['ih'] / 2 and (
                _is_top_hud_char_or_box(name, meta['y'], meta['ih'])
            )
            is_bottom = meta['y'] > meta['ih'] / 2 and (
                _is_bottom_hud_combat_template(name, meta['y'], meta['ih'])
            )
            classified = (
                is_vcenter
                or is_top
                or is_bottom
                or name in TOP_BELOW_HALF_BOX_GUARDED
                or name in EXPLICIT_BOX_OR_WIDE_VARIANCE
                or name in CALLER_SCALED
                or name in UNUSED_TEMPLATES
            )
            if not classified:
                unclassified.append((name, round(cy, 3), meta['y'] / meta['ih']))

        self.assertEqual(
            unclassified,
            [],
            f'Unclassified mid-screen templates (0.12 <= cy <= 0.88) found: {unclassified}',
        )

    def test_macos_vcenter_templates_parity_at_1080p_and_tall_1610(self):
        win_cfg = dict(app_config.config['template_matching'])
        win_fs = FeatureSet(
            debug=False,
            coco_json='',
            default_horizontal_variance=win_cfg['default_horizontal_variance'],
            default_vertical_variance=win_cfg['default_vertical_variance'],
            default_threshold=win_cfg['default_threshold'],
            feature_processor=win_cfg['feature_processor'],
            hcenter_features=win_cfg['hcenter_features'],
            vcenter_features=win_cfg['vcenter_features'],
            template_folder=str(TEMPLATE_DIR),
        )
        mac_fs = _build_macos_feature_set()
        templates = _load_template_metadata()

        for name in sorted(EXPECTED_MACOS_VCENTER_FEATURES):
            self.assertIn(name, templates)
            meta = templates[name]
            iw, ih, x, y, w, h = meta['iw'], meta['ih'], meta['x'], meta['y'], meta['w'], meta['h']

            # At 1920x1080 (Windows 16:9), macOS FeatureSet must match Windows 0-px identically.
            win_box = win_fs.get_box_for_size(1920, 1080, name)
            mac_box_1080 = mac_fs.get_box_for_size(1920, 1080, name)
            self.assertIsNotNone(win_box, name)
            self.assertIsNotNone(mac_box_1080, name)
            self.assertEqual(
                (mac_box_1080.x, mac_box_1080.y, mac_box_1080.width, mac_box_1080.height),
                (win_box.x, win_box.y, win_box.width, win_box.height),
                f'1920x1080 parity mismatch for {name}',
            )

            # At tall 16:10 resolutions (2560x1607 notched & 2560x1663 14" MBP), y must be vcenter-anchored.
            for sw, sh in ((2560, 1607), (2560, 1663)):
                box = mac_fs.get_box_for_size(sw, sh, name)
                scale = min(sw / iw, sh / ih)
                expected_y = scale_by_anchor(y, ih, sh, scale, center=True)
                self.assertEqual(box.y, expected_y, f'{name} at {sw}x{sh}: {box.y} != {expected_y}')

    def test_synthetic_centered_modals_match_on_2560x1607(self):
        mac_fs = _build_macos_feature_set()
        templates = _load_template_metadata()
        sw, sh = 2560, 1607

        modal_names = (
            'claim_stamina_sign',
            'echo_enhance_confirm',
            'gray_confirm_exit_button',
            'garden_confirm',
            'a_garden_restart',
        )
        for name in modal_names:
            with self.subTest(template=name):
                meta = templates[name]
                iw, ih = meta['iw'], meta['ih']
                scale = min(sw / iw, sh / ih)
                tw = max(1, round(meta['w'] * scale))
                th = max(1, round(meta['h'] * scale))
                scaled_crop = cv2.resize(meta['img'], (tw, th))

                is_hcenter = ('hcenter' in name) or (name in mac_fs.hcenter_features)
                px = scale_by_anchor(meta['x'], iw, sw, scale, center=is_hcenter)
                py = scale_by_anchor(meta['y'], ih, sh, scale, center=True)

                frame = np.zeros((sh, sw, 3), dtype=np.uint8)
                frame[py:py + th, px:px + tw] = scaled_crop

                matches = mac_fs.find_one_feature(frame, name, threshold=0.8)
                self.assertTrue(matches, f'{name} failed to match centered synthetic 2560x1607 frame')
                self.assertAlmostEqual(matches[0].x, px, delta=1)
                self.assertAlmostEqual(matches[0].y, py, delta=1)
                self.assertGreaterEqual(float(matches[0].confidence), 0.95)

    def test_no_hard_16_9_ratio_blocks_remain_in_src_tasks(self):
        # Verify key modules accept 16:10 tall viewports and no unexpected 16:9-only rejection exists.
        from src.task import guide_targets
        for w, h in ((1920, 1080), (2560, 1440), (2560, 1600), (2560, 1607), (2560, 1663), (1920, 1200), (1280, 800)):
            self.assertTrue(guide_targets.is_supported_guide_ratio(w, h), (w, h))

        # Verify boss_picker.normal accepts 16:10 frames (2560x1607, 2560x1663) without RuntimeError.
        from src.task import boss_picker
        for w, h in ((2560, 1607), (2560, 1663)):
            norm = boss_picker.normal(np.zeros((h, w, 3), dtype=np.uint8))
            self.assertEqual(norm.shape[:2], (1080, 1920))

        # Verify standard_fusion.visible_discarded does not reject 16:10 strictly on aspect ratio.
        fusion_src = (SRC_TASK_DIR / 'standard_fusion.py').read_text(encoding='utf-8')
        self.assertNotRegex(
            fusion_src,
            r'abs\(\s*frame\.shape\[1\]\s*/\s*frame\.shape\[0\]\s*-\s*16\s*/\s*9\s*\)\s*>\s*\.?0?2',
        )

        # Verify CultivationTask.py does not hard-reject 16:10 with abs(width / height - 16 / 9) > 0.01.
        cult_src = (SRC_TASK_DIR / 'CultivationTask.py').read_text(encoding='utf-8')
        self.assertNotRegex(
            cult_src,
            r'abs\(\s*self\.width\s*/\s*self\.height\s*-\s*16\s*/\s*9\s*\)\s*>\s*0\.01',
        )

        # Verify BaseWWTask._field_boss_target does not disable itself on 16:10 with raw 16/9 check.
        base_ww_src = (SRC_TASK_DIR / 'BaseWWTask.py').read_text(encoding='utf-8')
        match = re.search(r'def _field_boss_target\(.*?\n(?=    def |\Z)', base_ww_src, re.DOTALL)
        self.assertIsNotNone(match)
        self.assertNotRegex(
            match.group(0),
            r'abs\(\s*width\s*/\s*height\s*-\s*16\s*/\s*9\s*\)\s*>\s*\.?0?2',
        )

    def test_base_ww_task_click_forwards_hcenter_and_vcenter(self):
        from ok.task.task import BaseTask
        from src.task.BaseWWTask import BaseWWTask

        task = BaseWWTask.__new__(BaseWWTask)
        captured = {}

        def fake_super_click(self_arg, x=-1, y=-1, move_back=False, name=None, interval=-1,
                             move=True, down_time=0.02, after_sleep=0, key='left',
                             hcenter=False, vcenter=False):
            captured.update({
                'x': x, 'y': y, 'move_back': move_back, 'name': name,
                'interval': interval, 'move': move, 'down_time': down_time,
                'after_sleep': after_sleep, 'key': key,
                'hcenter': hcenter, 'vcenter': vcenter,
            })
            return True

        with patch.object(BaseTask, 'click', fake_super_click):
            ok = task.click(0.49, 0.55, hcenter=True, vcenter=True, after_sleep=0.5, name='confirm')

        self.assertTrue(ok)
        self.assertEqual(captured['x'], 0.49)
        self.assertEqual(captured['y'], 0.55)
        self.assertTrue(captured['hcenter'])
        self.assertTrue(captured['vcenter'])
        self.assertEqual(captured['down_time'], 0.2)

    def test_combat_check_boss_hp_bar_is_top_anchored_not_vcenter(self):
        from src.combat.CombatCheck import CombatCheck

        for sw, sh in ((2560, 1607), (2560, 1663)):
            with self.subTest(resolution=(sw, sh)):
                checker = CombatCheck.__new__(CombatCheck)
                checker._in_combat = False
                checker.is_browser = lambda: False
                checker.draw_boxes = lambda *a, **kw: None
                checker._executor = types.SimpleNamespace(
                    frame=np.zeros((sh, sw, 3), dtype=np.uint8),
                    method=types.SimpleNamespace(width=sw, height=sh),
                    device_manager=types.SimpleNamespace(supported_ratio=16 / 9),
                )
                seen_boxes = []

                def fake_find_color_rectangles(frame, color, min_w, min_h, max_height=-1, threshold=0.95, box=None):
                    if box is not None:
                        seen_boxes.append(box)
                    return []

                with patch('src.combat.CombatCheck.find_color_rectangles', side_effect=fake_find_color_rectangles):
                    checker.has_health_bar()

                self.assertEqual(len(seen_boxes), 1)
                boss_box = seen_boxes[0]
                self.assertLessEqual(boss_box.y, 45, f'Boss HP box shifted down (likely vcenter=True): {boss_box}')
                self.assertGreaterEqual(boss_box.y + boss_box.height, 130)
                self.assertLess(boss_box.y + boss_box.height, 160)

    def test_tall_viewport_extends_y_eq_half_span_boxes_and_noops_on_16_9(self):
        # y1 == 0.5 < y2 (e.g. SCREEN_REGIONS['bottom_right'] and BaseCombatTask [0.5..0.75])
        for sw, sh, expected_bottom in (
            (2560, 1607, 1607),
            (2560, 1663, 1663),
        ):
            scale = tall_viewport.tall_viewport_scale(sw, sh, 16 / 9)
            self.assertIsNotNone(scale)
            initial_br = Box(sw // 2, round(0.5 * sh * scale), sw - sw // 2, round(0.5 * sh * scale))
            extended_br = tall_viewport.adjust_tall_span_box(
                initial_br, 0.5, 1.0, 0.0, False, sw, sh, 16 / 9,
            )
            self.assertEqual(extended_br.y + extended_br.height, expected_bottom)

            initial_mid = Box(sw // 2, round(0.5 * sh * scale), round(0.3 * sw), round(0.25 * sh * scale))
            extended_mid = tall_viewport.adjust_tall_span_box(
                initial_mid, 0.5, 0.75, 0.0, False, sw, sh, 16 / 9,
            )
            expected_mid_bottom = sh - round(0.25 * sh * scale)
            self.assertEqual(extended_mid.y + extended_mid.height, expected_mid_bottom)

        # 16:9 resolutions must remain exact 0-px no-ops.
        for sw, sh in ((1920, 1080), (2560, 1440), (2560, 1080)):
            box = Box(sw // 2, sh // 2, sw // 2, sh // 2)
            result = tall_viewport.adjust_tall_span_box(box, 0.5, 1.0, 0.0, False, sw, sh, 16 / 9)
            self.assertEqual((result.x, result.y, result.width, result.height), (box.x, box.y, box.width, box.height))

    def test_no_unguarded_os_startfile_calls_in_src(self):
        unguarded = []
        for py_file in sorted(SRC_DIR.rglob('*.py')):
            text = py_file.read_text(encoding='utf-8', errors='replace')
            tree = ast.parse(text, filename=str(py_file))
            lines = text.splitlines()
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == 'startfile'
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == 'os'
                ):
                    ctx = '\n'.join(lines[max(0, node.lineno - 5):node.lineno + 1])
                    if "hasattr(os, 'startfile')" not in ctx and 'hasattr(os, "startfile")' not in ctx and "win32" not in ctx:
                        unguarded.append(f'{py_file.relative_to(REPO_ROOT)}:{node.lineno}')
        self.assertEqual(unguarded, [], f'Unguarded os.startfile calls found: {unguarded}')

    def test_windows_config_untouched_on_non_darwin(self):
        if sys.platform == 'darwin':
            self.skipTest('Windows isolation check runs on non-darwin hosts')
        self.assertEqual(app_config.config['supported_resolution']['ratio'], '16:9')
        self.assertEqual(app_config.config['windows']['interaction'], ['PostMessage', 'Pynput'])
        self.assertEqual(app_config.config['template_matching']['vcenter_features'], ['monthly_card', 'skip_dialog_check'])
        self.assertNotIn('macOS Config', [opt.name for opt in app_config.config['global_configs']])

    def test_no_local_function_keyword_mismatches_in_src(self):
        mismatches = []
        for py_file in sorted(SRC_DIR.rglob('*.py')):
            tree = ast.parse(py_file.read_text(encoding='utf-8', errors='replace'), filename=str(py_file))
            mod_defs = {}
            for node in tree.body:
                if isinstance(node, ast.FunctionDef):
                    args = node.args
                    arg_names = {a.arg for a in (args.posonlyargs + args.args + args.kwonlyargs)}
                    mod_defs[node.name] = (arg_names, args.kwarg is not None, node.lineno)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    fn = node.func.id
                    if fn in mod_defs:
                        arg_names, has_kw, def_line = mod_defs[fn]
                        if not has_kw:
                            for kw in node.keywords:
                                if kw.arg is not None and kw.arg not in arg_names:
                                    mismatches.append(
                                        f'{py_file.relative_to(REPO_ROOT)}:{node.lineno}: '
                                        f'{fn}(..., {kw.arg}=...) not in def at line {def_line}'
                                    )
        self.assertEqual(mismatches, [], f'Local function keyword mismatches: {mismatches}')


if __name__ == '__main__':
    unittest.main()
