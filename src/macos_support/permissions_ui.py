"""macOS first-launch and on-demand permissions onboarding dialog."""

import os
import sys

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)
import shiboken6

from ok.util.logger import Logger
from src.macos_support.notifications import _locale_bucket, get_ui_locale_name
from src.macos_support.permissions import (
    get_macos_permissions_status,
    has_completed_first_launch_permissions_check,
    mark_first_launch_permissions_checked,
    open_privacy_settings,
    request_all_macos_permissions,
)

logger = Logger.get_logger(__name__)

_STRINGS = {
    'zh_TW': {
        'title': 'OK-WW macOS 權限設定',
        'subtitle': '為了擷取遊戲畫面、模擬操作與發送外部通知，請授予以下 macOS 權限。',
        'screen_recording': '螢幕與系統音訊錄製',
        'screen_recording_desc': '用於擷取鳴潮視窗畫面進行辨識。',
        'accessibility': '輔助使用',
        'accessibility_desc': '用於模擬鍵鼠操作與自動化任務。',
        'notifications': '通知中心',
        'notifications_desc': '用於在 macOS 通知中心顯示任務完成與異常提醒。',
        'status_granted': '已授權',
        'status_missing': '未授權',
        'status_denied': '已拒絕',
        'status_not_determined': '尚未要求',
        'status_unavailable': '需從 OK-WW.app 執行',
        'open_settings': '開啟系統設定',
        'request_all': '要求全部權限',
        'recheck': '重新檢查',
        'done': '完成',
        'restart_note': '提示：在「系統設定」開啟螢幕錄製或輔助使用權限後，請重新啟動 OK-WW 以套用變更。',
    },
    'zh_CN': {
        'title': 'OK-WW macOS 权限设置',
        'subtitle': '为了截取游戏画面、模拟操作与发送外部通知，请授予以下 macOS 权限。',
        'screen_recording': '屏幕与系统音频录制',
        'screen_recording_desc': '用于截取鸣潮窗口画面进行识别。',
        'accessibility': '辅助功能',
        'accessibility_desc': '用于模拟键鼠操作与自动化任务。',
        'notifications': '通知中心',
        'notifications_desc': '用于在 macOS 通知中心显示任务完成与异常提醒。',
        'status_granted': '已授权',
        'status_missing': '未授权',
        'status_denied': '已拒绝',
        'status_not_determined': '尚未请求',
        'status_unavailable': '需从 OK-WW.app 运行',
        'open_settings': '打开系统设置',
        'request_all': '请求全部权限',
        'recheck': '重新检查',
        'done': '完成',
        'restart_note': '提示：在“系统设置”开启屏幕录制或辅助功能权限后，请重新启动 OK-WW 以应用更改。',
    },
    'en': {
        'title': 'OK-WW macOS Permissions',
        'subtitle': 'Grant the following macOS permissions so OK-WW can capture the game, send inputs, and show Notification Center alerts.',
        'screen_recording': 'Screen & System Audio Recording',
        'screen_recording_desc': 'Required to capture the Wuthering Waves window.',
        'accessibility': 'Accessibility',
        'accessibility_desc': 'Required to send keyboard and mouse actions.',
        'notifications': 'Notifications',
        'notifications_desc': 'Required to show external alerts in macOS Notification Center.',
        'status_granted': 'Granted',
        'status_missing': 'Missing',
        'status_denied': 'Denied',
        'status_not_determined': 'Not Requested',
        'status_unavailable': 'Requires OK-WW.app',
        'open_settings': 'Open Settings',
        'request_all': 'Request All Permissions',
        'recheck': 'Recheck',
        'done': 'Done',
        'restart_note': 'Note: After enabling Screen Recording or Accessibility in System Settings, restart OK-WW to apply changes.',
    },
}


def _perm_strings(locale_name: str | None = None) -> dict[str, str]:
    loc = locale_name if locale_name is not None else get_ui_locale_name()
    return _STRINGS[_locale_bucket(loc)]


class MacOSPermissionsDialog(QDialog):
    """Non-blocking dialog showing live macOS TCC permissions with quick-action buttons."""

    _refresh_requested = Signal()

    def __init__(self, parent=None, *, locale_name: str | None = None):
        super().__init__(parent)
        self._strings = _perm_strings(locale_name)
        self._status_labels: dict[str, QLabel] = {}
        self.setWindowTitle(self._strings['title'])
        self.setMinimumWidth(520)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self._refresh_requested.connect(self.refresh_status)
        self._build_ui()
        self.refresh_status()

    def _build_ui(self) -> None:
        s = self._strings
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)

        subtitle = QLabel(s['subtitle'])
        subtitle.setWordWrap(True)
        layout.addWidget(subtitle)

        rows = (
            ('screen_recording', 'ScreenCapture', s['screen_recording'], s['screen_recording_desc']),
            ('accessibility', 'Accessibility', s['accessibility'], s['accessibility_desc']),
            ('notifications', 'Notifications', s['notifications'], s['notifications_desc']),
        )
        for key, pane, label_text, desc_text in rows:
            row_layout = QHBoxLayout()
            row_layout.setSpacing(10)

            info_col = QVBoxLayout()
            info_col.setSpacing(2)
            name_label = QLabel(f'<b>{label_text}</b>')
            desc_label = QLabel(desc_text)
            desc_label.setWordWrap(True)
            desc_label.setStyleSheet('color: #6b7280; font-size: 12px;')
            info_col.addWidget(name_label)
            info_col.addWidget(desc_label)
            row_layout.addLayout(info_col, 1)

            status_label = QLabel()
            status_label.setMinimumWidth(96)
            status_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self._status_labels[key] = status_label
            row_layout.addWidget(status_label)

            open_btn = QPushButton(s['open_settings'])
            open_btn.clicked.connect(lambda _checked=False, p=pane: open_privacy_settings(p, force=True))
            row_layout.addWidget(open_btn)

            layout.addLayout(row_layout)

        note = QLabel(s['restart_note'])
        note.setWordWrap(True)
        note.setStyleSheet('color: #6b7280; font-size: 12px; padding-top: 4px;')
        layout.addWidget(note)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.request_all_btn = QPushButton(s['request_all'])
        self.request_all_btn.clicked.connect(self.request_all)
        self.recheck_btn = QPushButton(s['recheck'])
        self.recheck_btn.clicked.connect(self.refresh_status)
        self.done_btn = QPushButton(s['done'])
        self.done_btn.setDefault(True)
        self.done_btn.clicked.connect(self.accept)

        btn_row.addWidget(self.request_all_btn)
        btn_row.addWidget(self.recheck_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.done_btn)
        layout.addLayout(btn_row)

    def _apply_badge(self, label: QLabel, text: str, state: str) -> None:
        colors = {
            'ok': '#15803d',
            'warn': '#b45309',
            'err': '#b91c1c',
            'muted': '#6b7280',
        }
        color = colors.get(state, '#6b7280')
        label.setText(text)
        label.setStyleSheet(f'color: {color}; font-weight: 600;')

    def refresh_status(self) -> dict:
        s = self._strings
        status = get_macos_permissions_status()

        if status['screen_recording']:
            self._apply_badge(self._status_labels['screen_recording'], s['status_granted'], 'ok')
        else:
            self._apply_badge(self._status_labels['screen_recording'], s['status_missing'], 'err')

        if status['accessibility']:
            self._apply_badge(self._status_labels['accessibility'], s['status_granted'], 'ok')
        else:
            self._apply_badge(self._status_labels['accessibility'], s['status_missing'], 'err')

        notif_state = status['notifications']
        if notif_state == 'authorized':
            self._apply_badge(self._status_labels['notifications'], s['status_granted'], 'ok')
        elif notif_state == 'denied':
            self._apply_badge(self._status_labels['notifications'], s['status_denied'], 'err')
        elif notif_state == 'not_determined':
            self._apply_badge(self._status_labels['notifications'], s['status_not_determined'], 'warn')
        else:
            self._apply_badge(self._status_labels['notifications'], s['status_unavailable'], 'muted')
        return status

    def request_all(self) -> dict:
        def _on_notif_done(_granted: bool) -> None:
            try:
                if shiboken6.isValid(self):
                    self._refresh_requested.emit()
            except Exception:
                pass

        request_all_macos_permissions(
            on_notification_complete=_on_notif_done,
            open_settings_for_missing=False,
        )
        return self.refresh_status()


def show_macos_permissions_dialog(
    parent=None,
    *,
    auto_request: bool = False,
    mark_completed: bool = False,
    config_dir: str = 'configs',
) -> MacOSPermissionsDialog:
    """Open the macOS permissions dialog non-blockingly and optionally trigger prompts."""
    if mark_completed:
        mark_first_launch_permissions_checked(config_dir)

    existing = getattr(parent, '_macos_permissions_dialog', None) if parent is not None else None
    if existing is not None and shiboken6.isValid(existing):
        dialog = existing
        dialog.refresh_status()
    else:
        dialog = MacOSPermissionsDialog(parent)
        if parent is not None:
            parent._macos_permissions_dialog = dialog

    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    if auto_request:
        dialog.request_all()
    return dialog


def maybe_prompt_first_launch_permissions(main_window, config_dir: str = 'configs') -> bool:
    """On first launch, request all missing macOS permissions and show the status dialog."""
    if sys.platform != 'darwin':
        return False
    if (
        os.environ.get('PYTEST_CURRENT_TEST')
        or os.environ.get('QT_QPA_PLATFORM') == 'offscreen'
        or os.environ.get('OK_DISABLE_PERMISSION_PROMPT') == '1'
    ):
        return False
    if has_completed_first_launch_permissions_check(config_dir):
        return False

    status = get_macos_permissions_status()
    if status.get('all_granted'):
        mark_first_launch_permissions_checked(config_dir)
        return False

    mark_first_launch_permissions_checked(config_dir)
    logger.info('First launch detected with missing macOS permissions; opening permissions dialog')
    show_macos_permissions_dialog(
        main_window,
        auto_request=True,
        mark_completed=False,
        config_dir=config_dir,
    )
    return True
