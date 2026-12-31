"""macOS every-launch and on-demand permissions dialog with Liquid Glass styling."""

import os
import sys

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)
import shiboken6

from ok.util.logger import Logger
from src.macos_support.liquid_glass import apply_macos_liquid_glass
from src.macos_support.notifications import _locale_bucket, get_ui_locale_name
from src.macos_support.permissions import (
    get_macos_permissions_status,
    mark_first_launch_permissions_checked,
    open_privacy_settings,
    request_all_macos_permissions,
)

logger = Logger.get_logger(__name__)

_STRINGS = {
    'zh_TW': {
        'title': 'OK-WW macOS 權限設定',
        'subtitle': '每次啟動 OK-WW 皆會檢查必要權限。為了擷取遊戲畫面、模擬操作與發送外部通知，請授予以下 macOS 權限。',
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
        'subtitle': '每次启动 OK-WW 都会检查必要权限。为了截取游戏画面、模拟操作与发送外部通知，请授予以下 macOS 权限。',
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
        'subtitle': 'OK-WW checks required permissions on every launch. Grant the following macOS permissions so OK-WW can capture the game, send inputs, and show Notification Center alerts.',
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
    'es': {
        'title': 'Permisos de OK-WW en macOS',
        'subtitle': 'OK-WW comprueba los permisos necesarios en cada inicio. Concede los siguientes permisos de macOS para capturar el juego, enviar entradas y mostrar alertas en el Centro de notificaciones.',
        'screen_recording': 'Grabación de pantalla y audio del sistema',
        'screen_recording_desc': 'Necesario para capturar la ventana de Wuthering Waves.',
        'accessibility': 'Accesibilidad',
        'accessibility_desc': 'Necesario para enviar acciones de teclado y ratón.',
        'notifications': 'Notificaciones',
        'notifications_desc': 'Necesario para mostrar alertas externas en el Centro de notificaciones de macOS.',
        'status_granted': 'Concedido',
        'status_missing': 'Falta',
        'status_denied': 'Denegado',
        'status_not_determined': 'Sin solicitar',
        'status_unavailable': 'Requiere OK-WW.app',
        'open_settings': 'Abrir Ajustes',
        'request_all': 'Solicitar todos los permisos',
        'recheck': 'Volver a comprobar',
        'done': 'Listo',
        'restart_note': 'Nota: Después de activar Grabación de pantalla o Accesibilidad en Ajustes del Sistema, reinicia OK-WW para aplicar los cambios.',
    },
    'ja': {
        'title': 'OK-WW macOS 権限設定',
        'subtitle': 'OK-WW は起動時に毎回必要な権限を確認します。ゲーム画面のキャプチャ、操作入力、通知センターへのアラート表示のため、以下の macOS 権限を許可してください。',
        'screen_recording': '画面とシステムオーディオ録音',
        'screen_recording_desc': '鳴潮のウィンドウ画面をキャプチャして認識するために必要です。',
        'accessibility': 'アクセシビリティ',
        'accessibility_desc': 'キーボード・マウス操作を自動化するために必要です。',
        'notifications': '通知センター',
        'notifications_desc': 'タスク完了や異常を macOS 通知センターに表示するために必要です。',
        'status_granted': '許可済み',
        'status_missing': '未許可',
        'status_denied': '拒否',
        'status_not_determined': '未確認',
        'status_unavailable': 'OK-WW.app が必要',
        'open_settings': '設定を開く',
        'request_all': 'すべての権限を要求',
        'recheck': '再確認',
        'done': '完了',
        'restart_note': 'ヒント：「システム設定」で画面収録またはアクセシビリティを有効にした後、変更を適用するには OK-WW を再起動してください。',
    },
    'ko': {
        'title': 'OK-WW macOS 권한 설정',
        'subtitle': 'OK-WW는 시작할 때마다 필수 권한을 확인합니다. 게임 화면 캡처, 입력 전송 및 알림 센터 알림 표시를 위해 다음 macOS 권한을 허용하세요.',
        'screen_recording': '화면 및 시스템 오디오 기록',
        'screen_recording_desc': '명조 창 화면을 캡처하여 인식하는 데 필요합니다.',
        'accessibility': '손쉬운 사용',
        'accessibility_desc': '키보드 및 마우스 입력을 자동화하는 데 필요합니다.',
        'notifications': '알림 센터',
        'notifications_desc': 'macOS 알림 센터에 작업 완료 및 이상 알림을 표시하는 데 필요합니다.',
        'status_granted': '허용됨',
        'status_missing': '미허용',
        'status_denied': '거부됨',
        'status_not_determined': '요청 전',
        'status_unavailable': 'OK-WW.app 필요',
        'open_settings': '설정 열기',
        'request_all': '모든 권한 요청',
        'recheck': '다시 확인',
        'done': '완료',
        'restart_note': '참고: 시스템 설정에서 화면 기록 또는 손쉬운 사용을 켠 후 변경 사항을 적용하려면 OK-WW를 다시 시작하세요.',
    },
}


def _perm_strings(locale_name: str | None = None) -> dict[str, str]:
    loc = locale_name if locale_name is not None else get_ui_locale_name()
    return _STRINGS[_locale_bucket(loc)]


class MacOSPermissionsDialog(QDialog):
    """Non-blocking macOS permissions dialog showing live TCC permissions with quick actions."""

    _refresh_requested = Signal()

    def __init__(self, parent=None, *, locale_name: str | None = None):
        super().__init__(parent)
        self.setObjectName('macosPermissionsDialog')
        self._strings = _perm_strings(locale_name)
        self._status_labels: dict[str, QLabel] = {}
        self._badge_states: dict[str, tuple[str, str]] = {}
        self.setWindowTitle(self._strings['title'])
        self.setMinimumWidth(420)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self._refresh_requested.connect(self.refresh_status)
        self._build_ui()

        from ok.ui.qt.kit.theme import theme as kit_theme
        self._kit_theme = kit_theme
        kit_theme.install(self)
        kit_theme.changed.connect(self._on_theme_changed)

        self.refresh_status()

    def _build_ui(self) -> None:
        from src.macos_support.qt_ui import _create_help_button

        s = self._strings
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(16)

        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel(s['title'])
        title.setObjectName('permTitle')
        header.addWidget(title)
        self.help_button = _create_help_button(
            self,
            lambda: f"{s['subtitle']}\n\n{s['restart_note']}",
        )
        header.addWidget(self.help_button, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addStretch(1)
        layout.addLayout(header)

        cards_layout = QVBoxLayout()
        cards_layout.setContentsMargins(0, 0, 0, 0)
        cards_layout.setSpacing(8)
        rows = (
            ('screen_recording', 'ScreenCapture', s['screen_recording'], s['screen_recording_desc']),
            ('accessibility', 'Accessibility', s['accessibility'], s['accessibility_desc']),
            ('notifications', 'Notifications', s['notifications'], s['notifications_desc']),
        )
        self._row_help_buttons: dict[str, QPushButton] = {}
        for key, pane, label_text, desc_text in rows:
            card = QFrame(self)
            card.setObjectName('permCard')
            row_layout = QHBoxLayout(card)
            row_layout.setContentsMargins(14, 12, 14, 12)
            row_layout.setSpacing(8)

            name_label = QLabel(f'<b>{label_text}</b>')
            row_layout.addWidget(name_label, 0, Qt.AlignmentFlag.AlignVCenter)
            row_help = _create_help_button(card, lambda d=desc_text: d)
            self._row_help_buttons[key] = row_help
            row_layout.addWidget(row_help, 0, Qt.AlignmentFlag.AlignVCenter)
            row_layout.addStretch(1)

            status_label = QLabel()
            status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            status_label.setMinimumWidth(84)
            self._status_labels[key] = status_label
            row_layout.addWidget(status_label, 0, Qt.AlignmentFlag.AlignVCenter)

            open_btn = QPushButton(s['open_settings'])
            open_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            open_btn.clicked.connect(lambda _checked=False, p=pane: open_privacy_settings(p, force=True))
            row_layout.addWidget(open_btn, 0, Qt.AlignmentFlag.AlignVCenter)

            cards_layout.addWidget(card)
        layout.addLayout(cards_layout)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.request_all_btn = QPushButton(s['request_all'])
        self.request_all_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.request_all_btn.clicked.connect(self.request_all)
        self.recheck_btn = QPushButton(s['recheck'])
        self.recheck_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.recheck_btn.clicked.connect(self.refresh_status)
        self.done_btn = QPushButton(s['done'])
        self.done_btn.setObjectName('permPrimaryBtn')
        self.done_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.done_btn.setDefault(True)
        self.done_btn.clicked.connect(self.accept)

        btn_row.addWidget(self.request_all_btn)
        btn_row.addWidget(self.recheck_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.done_btn)
        layout.addLayout(btn_row)

    def _apply_glass(self) -> None:
        if not shiboken6.isValid(self):
            return
        apply_macos_liquid_glass(
            self,
            backdrop='none',
            dark=self._kit_theme.is_dark(),
            unified_titlebar=False,
            corner_radius=16.0,
        )

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._apply_glass()

    def _on_theme_changed(self) -> None:
        if not shiboken6.isValid(self):
            return
        for key, (text, state) in list(self._badge_states.items()):
            label = self._status_labels.get(key)
            if label is not None and shiboken6.isValid(label):
                self._apply_badge(label, text, state)
        if self.isVisible():
            self._apply_glass()

    def _apply_badge(self, label: QLabel, text: str, state: str) -> None:
        dark = bool(self._kit_theme.is_dark()) if hasattr(self, '_kit_theme') else False
        if dark:
            styles = {
                'ok': ('#30D158', 'rgba(48, 209, 88, 46)'),
                'warn': ('#FF9F0A', 'rgba(255, 159, 10, 46)'),
                'err': ('#FF453A', 'rgba(255, 69, 58, 46)'),
                'muted': ('#AEAEB2', 'rgba(174, 174, 178, 38)'),
            }
        else:
            styles = {
                'ok': ('#166534', 'rgba(27, 135, 63, 30)'),
                'warn': ('#92400E', 'rgba(184, 107, 0, 30)'),
                'err': ('#B91C1C', 'rgba(215, 0, 21, 28)'),
                'muted': ('#636366', 'rgba(142, 142, 147, 32)'),
            }
        fg, bg = styles.get(state, styles['muted'])
        label.setText(text)
        label.setStyleSheet(
            f'color: {fg}; background: {bg}; border-radius: 10px; '
            'padding: 3px 10px; font-size: 12px; font-weight: 600;'
        )

    def refresh_status(self) -> dict:
        s = self._strings
        status = get_macos_permissions_status()

        if status['screen_recording']:
            self._badge_states['screen_recording'] = (s['status_granted'], 'ok')
        else:
            self._badge_states['screen_recording'] = (s['status_missing'], 'err')
        self._apply_badge(self._status_labels['screen_recording'], *self._badge_states['screen_recording'])

        if status['accessibility']:
            self._badge_states['accessibility'] = (s['status_granted'], 'ok')
        else:
            self._badge_states['accessibility'] = (s['status_missing'], 'err')
        self._apply_badge(self._status_labels['accessibility'], *self._badge_states['accessibility'])

        notif_state = status['notifications']
        if notif_state == 'authorized':
            self._badge_states['notifications'] = (s['status_granted'], 'ok')
        elif notif_state == 'denied':
            self._badge_states['notifications'] = (s['status_denied'], 'err')
        elif notif_state == 'not_determined':
            self._badge_states['notifications'] = (s['status_not_determined'], 'warn')
        else:
            self._badge_states['notifications'] = (s['status_unavailable'], 'muted')
        self._apply_badge(self._status_labels['notifications'], *self._badge_states['notifications'])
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
        qt_parent = parent
        if parent is not None and callable(getattr(parent, 'isVisible', None)):
            try:
                if not parent.isVisible():
                    qt_parent = None
            except Exception:
                pass
        dialog = MacOSPermissionsDialog(qt_parent)
        if parent is not None:
            parent._macos_permissions_dialog = dialog

    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    if auto_request:
        dialog.request_all()
    return dialog


def check_permissions_on_launch(main_window, config_dir: str = 'configs') -> bool:
    """Check macOS permissions on every launch and show the dialog if any are missing."""
    if sys.platform != 'darwin':
        return False
    if (
        os.environ.get('PYTEST_CURRENT_TEST')
        or os.environ.get('QT_QPA_PLATFORM') == 'offscreen'
        or os.environ.get('OK_DISABLE_PERMISSION_PROMPT') == '1'
    ):
        return False

    status = get_macos_permissions_status()
    if status.get('all_granted'):
        return False

    missing = []
    if not status.get('screen_recording'):
        missing.append('screen_recording')
    if not status.get('accessibility'):
        missing.append('accessibility')
    notif_state = status.get('notifications')
    if notif_state not in ('authorized', 'unavailable'):
        missing.append(f'notifications({notif_state})')
    missing_text = ', '.join(missing) if missing else 'unknown'
    logger.info(f'Missing macOS permissions on launch ({missing_text}); opening permissions dialog')
    show_macos_permissions_dialog(
        main_window,
        auto_request=True,
        mark_completed=False,
        config_dir=config_dir,
    )
    return True


def maybe_prompt_first_launch_permissions(main_window, config_dir: str = 'configs') -> bool:
    """Compatibility alias: delegates to ``check_permissions_on_launch`` so every launch checks permissions."""
    return check_permissions_on_launch(main_window, config_dir=config_dir)
