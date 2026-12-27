import os
import subprocess
import sys
from pathlib import Path

from ok import Box, ConfigOption, Icon
from ok.util.GlobalConfig import create_basic_options
from src.task.process_feature import process_feature
from src.task.redeem_codes import codes_active
from src.task.task_icons import task_icon

version = os.environ.get("OK_WW_APP_VERSION") or "dev"


def _find_macos_game_app(running_path=None):
    if running_path:
        path = Path(running_path)
        for candidate in (path, *path.parents):
            if candidate.suffix == '.app' and candidate.exists():
                return str(candidate)
        if path.exists():
            return str(path)

    candidates = [
        Path('/Applications/WutheringWaves.app'),
        Path.home() / 'Applications' / 'WutheringWaves.app',
        Path('/Applications/鸣潮.app'),
        Path.home() / 'Applications' / '鸣潮.app',
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)

    for bundle_id in ('com.kurogame.wutheringwaves.global', 'com.kurogame.mingchao'):
        try:
            result = subprocess.run(
                ['mdfind', f'kMDItemCFBundleIdentifier == "{bundle_id}"'],
                capture_output=True, text=True, timeout=2, check=False,
            )
            for line in result.stdout.splitlines():
                line = line.strip()
                if line and Path(line).exists():
                    return line
        except Exception:
            pass
    return None


def calculate_pc_exe_path(running_path=None):
    return _find_macos_game_app(running_path)


def blur_area(width, height):
    blur_width = int(0.12 * width)
    blur_height = int(0.024 * height)
    return Box(width * 0.879, height * 0.976, blur_width * 0.973, blur_height * 0.994)


basic_config_option = create_basic_options(enable_blur=True)

key_config_option = ConfigOption('Game Hotkey', {
    'Echo Key': 'q',
    'Liberation Key': 'r',
    'Resonance Key': 'e',
    'Tool Key': 't',
    'Jump Key': 'space',
    'Dodge Key': 'lshift',
    'Wheel Key': 'tab',
    'Guidebook Key': 'f2',
    'Bag Key': 'b',
}, description='In Game Hotkey for Skills', config_description={
    'Bag Key': 'In-game hotkey used to open the Bag.',
}, show_at_tab=True, icon=Icon.GAME)

char_config_option = ConfigOption('Character Config', {
    'Iuno C6': False,
    'Roccia C6': False,
    'Chisa DPS': False,
    'Suoming DPS': False,
}, description='Character Config', show_at_tab=True, icon=Icon.PEOPLE)

monthly_card_config_option = ConfigOption('Monthly Card Config', {
    'Check Monthly Card': True,
    'Monthly Card Time': 4
}, description='Turn on to avoid interruption by monthly card when executing tasks', config_description={
    'Check Monthly Card': 'Check for monthly card to avoid interruption of tasks',
    'Monthly Card Time': 'Your computer\'s local time when the monthly card will popup, hour in (1-24)'
})

macos_config_option = ConfigOption('macOS Config', {
    'Game Language': 'Auto',
    'Screen Aspect Ratio': 'Auto',
    'Floating Mode on Launch': True,
    'Floating Panel Shortcut': 'Option+Space',
}, config_type={
    'Game Language': {
        'type': 'drop_down',
        'options': ['Auto', 'zh_CN', 'en_US', 'zh_TW'],
    },
    'Screen Aspect Ratio': {
        'type': 'drop_down',
        'options': ['Auto', '16:10', '16:9'],
    },
    'Floating Panel Shortcut': {
        'type': 'drop_down',
        'options': ['Option+Space', 'Cmd+Shift+O', 'Option+Backquote', 'Option+K', 'Disabled'],
    },
}, config_description={
    'Game Language': 'Override the detected in-game UI language when using the Mac App Store client (e.g. zh_CN for Simplified Chinese).',
    'Screen Aspect Ratio': 'Screen aspect ratio profile: Auto adapts to MacBook 16:10 displays and external 16:9 monitors automatically; choose 16:10 for MacBook built-in screen or 16:9 when outputting to a 16:9 display.',
    'Floating Mode on Launch': 'Open directly into the compact floating overlay panel when OK-WW launches (Full Window stays available from the expand button or menu bar).',
    'Floating Panel Shortcut': 'Global shortcut to show or hide the floating panel (even over full-screen Wuthering Waves).',
})

config = {
    'debug': False,  # Optional, default: False
    'custom_tasks': True,
    "gui": {
        "type": "qt",
    },
    'task_category_icons': {
        'all': task_icon('category-all'),
        'onetime': task_icon('category-onetime'),
        'trigger': task_icon('category-trigger'),
    },
    'task_category_colors': {
        'all': {'light': '#526174', 'dark': '#B5BECF'},
        'onetime': {'light': '#087C70', 'dark': '#72D9CC'},
        'trigger': {'light': '#AC3652', 'dark': '#F09AA8'},
        'group:Daily Activities': {'light': '#2668AA', 'dark': '#8ABCF0'},
        'group:Echo Management': {'light': '#8C651A', 'dark': '#E8C27C'},
        'group:Multi-account': {'light': '#7650A5', 'dark': '#C2A3EA'},
    },
    'config_folder': 'configs',
    'blur_area': blur_area,
    'gui_icon': 'icons/icon.png',
    'global_configs': [basic_config_option, key_config_option, char_config_option, monthly_card_config_option, macos_config_option],
    'ocr': {
        'lib': 'onnxocr',
        'auto_simplify': True,
        'params': {
            'use_openvino': False,
            'use_npu': False,
        }
    },
    'plugin': False,
    'my_app': ['src.globals', 'Globals'],
    'start_timeout': 120,  # default 60
    'wait_until_settle_time': 0,
    # required if using feature detection
    'template_matching': {
        'template_folder': os.path.join('assets', 'templates'),
        'default_horizontal_variance': 0.002,
        'default_vertical_variance': 0.002,
        'default_threshold': 0.8,
        'feature_processor': process_feature,
        'vcenter_features': [
            'monthly_card', 'skip_dialog_check', 'claim_stamina_sign',
            'gem_add_stamina', 'gray_confirm_exit_button', 'message_dialog',
            'skip_dialog_confirm', 'skip_quest_confirm', 'skip_quest_confirm_new',
            'login_close', 'echo_enhance_confirm',
            'garden_confirm', 'garden_continue_game', 'garden_unpause',
            'garden_new_stage', 'garden_not_interested', 'garden_not_interested_confirm',
            'garden_get_gold', 'garden_get_purple', 'garden_shop_buy', 'garden_shop_close',
            'a_garden_restart', 'a_garden_back',
        ],
        'hcenter_features': ['monthly_card', 'suisui_forte3', 'message_dialog', 'claim_stamina_sign',
                             'gem_add_stamina', 'gray_confirm_exit_button', 'skip_dialog_confirm',
                             'echo_enhance_confirm',
                             'skip_dialog_check', 'skip_quest_confirm', 'skip_quest_confirm_new',
                             'login_close', 'garden_confirm', 'garden_continue_game',
                             'garden_unpause', 'garden_get_gold', 'garden_get_purple', 'garden_get_skip',
                             'garden_not_interested_confirm', 'garden_not_interested', 'a_garden_back',
                             'garden_get_confirm_gray', 'the_garden_max', 'garden_shop_buy',
                             'garden_shop_close', 'garden_new_stage',
                             'a_garden_restart', 'suisui_forte2', 'e_forte', 'f_break_full', 'anna_phantom']
    },
    # ok-script DeviceManager expects desktop window configuration under the 'windows' key.
    'windows': {
        'calculate_pc_exe_path': calculate_pc_exe_path,
        'launch_arguments': lambda: '',
        'exe': ['Client-Mac-Shipping', 'WutheringWaves', 'Wuthering Waves', '鳴潮', '鸣潮', '명조:워더링 웨이브'],
        'hwnd_class': None,
        'top_hwnd_class': None,
        'interaction': ['Quartz'],
        'capture_method': ['SCK', 'CGWindow'],
        'check_hdr': False,
        'force_no_hdr': False,
        'check_auto_hdr': False,
        'check_night_light': False,
        'force_no_night_light': False,
    },
    'window_size': {
        'width': 920,
        'height': 620,
        'min_width': 760,
        'min_height': 520,
    },
    'supported_resolution': {
        'ratio': '16:9',
        'resize_to': [(2560, 1600), (1920, 1200), (1280, 800), (2560, 1440), (1920, 1080), (1600, 900), (1280, 720)],
        'min_size': (1280, 720)
    },
    'links': {
        'default': {
            'github': 'https://github.com/ok-oldking/ok-wuthering-waves',
            'discord': 'https://discord.gg/vVyCatEBgA',
            'faq': 'https://ok-script.com/ok-ww/'
        },
        'zh_CN': {
            'github': 'https://github.com/ok-oldking/ok-wuthering-waves',
            'discord': 'https://discord.gg/vVyCatEBgA',
            'faq': 'https://ok-script.com/ok-ww',
        },
    },
    'about': """
    <p style="color:red;">
    <strong>本软件是免费开源的。</strong> 如果你被收费，请立即退款。
    </p>
    <p style="color:red;">
        <strong>本软件仅供个人使用，用于学习Python编程、计算机视觉、UI自动化等。</strong> 请勿将其用于任何营利性或商业用途。
    </p>
    <p style="color:red;">
        <strong>使用本软件可能会导致账号被封。</strong> 请在了解风险后再使用。
    </p>
""",
    'screenshots_folder': "screenshots",
    'gui_title': 'OK-WW',  # Optional
    'game_name': 'Wuthering Waves',
    # 'coco_feature_folder': get_path(__file__, 'assets/coco_feature'),  # required if using feature detection
    'log_file': 'logs/ok-ww.log',  # Optional, auto rotating every day
    'error_log_file': 'logs/ok-ww_error.log',
    'launcher_log_file': 'logs/launcher.log',
    'launcher_error_log_file': 'logs/launcher_error.log',
    'version': version,
    'onetime_tasks': [  # tasks to execute
        ["src.task.DailyTask", "DailyTask"],
        # Listed only until the hard-coded codes expire.
        *([["src.task.RedeemCodeTask", "RedeemCodeTask"]] if codes_active() else []),
        ["src.task.FarmEchoTask", "FarmEchoTask"],
        ["src.task.NightmareNestTask", "NightmareNestTask"],
        ["src.task.TacetTask", "TacetTask"],
        ["src.task.ForgeryTask", "ForgeryTask"],
        ["src.task.SimulationTask", "SimulationTask"],
        ["src.task.CultivationTask", "CultivationTask"],
        ["src.task.MultiAccountDailyTask", "MultiAccountDailyTask"],
        ["src.task.MultiAccountConfigTask", "MultiAccountConfigTask"],
        ["src.task.MergeEchoTask", "MergeEchoTask"],
        ["src.task.CharacterEchoTask", "CharacterEchoTask"],
        ["src.task.ChangeEchoTask", "ChangeEchoTask"],
        ["src.task.GardenTask", "GardenTask"],
        # ["src.task.DiagnosisTask", "DiagnosisTask"],
    ], 'trigger_tasks': [
        ["src.task.AutoCombatTask", "AutoCombatTask"],
        ["src.task.AutoPickTask", "AutoPickTask"],
        ["src.task.AutoLoginTask", "AutoLoginTask"],
        ["src.task.SkipDialogTask", "AutoDialogTask"],
        ["src.task.FastTravelTask", "FastTravelTask"],
    ], 'scene': ["src.scene.WWScene", "WWScene"],
}

if sys.platform == 'darwin':
    from src.macos_support import install_macos_support

    install_macos_support(config)
