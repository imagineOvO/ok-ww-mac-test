"""Native macOS top system menu bar controller replacing in-window page headers and filter bars."""

from PySide6.QtCore import QObject
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import QMenuBar
import shiboken6

from ok.util.logger import Logger
from src.macos_support.notifications import _locale_bucket, get_ui_locale_name

logger = Logger.get_logger(__name__)

_SHARED_MENU_BAR: QMenuBar | None = None

_STRINGS = {
    'zh_TW': {
        'about': '關於 OK-WW',
        'check_updates': '檢查更新…',
        'settings': '設定…',
        'check_permissions': '檢查權限…',
        'quit': '退出 OK-WW',
        'menu_view': '檢視',
        'menu_tasks': '任務',
        'menu_page': '頁面',
        'menu_window': '視窗',
        'show_sidebar': '顯示側邊欄',
        'hide_sidebar': '隱藏側邊欄',
        'minimize': '最小化',
        'toggle_fullscreen': '切換全螢幕',
        'bring_to_front': '將 OK-WW 移至最前',
        'log_level': '日誌等級',
        'pause': '暫停',
        'resume': '繼續',
        'clear': '清除',
        'export_logs': '匯出日誌',
        'boxes': '標註框',
        'original': '原始畫面',
        'capture': '擷取',
        'ocr': 'OCR',
        'dump_threads': '傾印執行緒',
        'save': '儲存',
        'create_task': '建立任務',
        'copy_task': '複製任務',
        'delete_task': '刪除任務',
        'export_script': '匯出腳本',
        'import_script': '匯入腳本',
        'screenshot': '截圖',
    },
    'zh_CN': {
        'about': '关于 OK-WW',
        'check_updates': '检查更新…',
        'settings': '设置…',
        'check_permissions': '检查权限…',
        'quit': '退出 OK-WW',
        'menu_view': '视图',
        'menu_tasks': '任务',
        'menu_page': '页面',
        'menu_window': '窗口',
        'show_sidebar': '显示侧边栏',
        'hide_sidebar': '隐藏侧边栏',
        'minimize': '最小化',
        'toggle_fullscreen': '切换全屏',
        'bring_to_front': '将 OK-WW 移至最前',
        'log_level': '日志等级',
        'pause': '暂停',
        'resume': '继续',
        'clear': '清除',
        'export_logs': '导出日志',
        'boxes': '标注框',
        'original': '原始画面',
        'capture': '截取',
        'ocr': 'OCR',
        'dump_threads': '转储线程',
        'save': '保存',
        'create_task': '创建任务',
        'copy_task': '复制任务',
        'delete_task': '删除任务',
        'export_script': '导出脚本',
        'import_script': '导入脚本',
        'screenshot': '截图',
    },
    'en': {
        'about': 'About OK-WW',
        'check_updates': 'Check for Updates…',
        'settings': 'Settings…',
        'check_permissions': 'Check Permissions…',
        'quit': 'Quit OK-WW',
        'menu_view': 'View',
        'menu_tasks': 'Tasks',
        'menu_page': 'Page',
        'menu_window': 'Window',
        'show_sidebar': 'Show Sidebar',
        'hide_sidebar': 'Hide Sidebar',
        'minimize': 'Minimize',
        'toggle_fullscreen': 'Toggle Full Screen',
        'bring_to_front': 'Bring OK-WW to Front',
        'log_level': 'Log Level',
        'pause': 'Pause',
        'resume': 'Resume',
        'clear': 'Clear',
        'export_logs': 'Export Logs',
        'boxes': 'Boxes',
        'original': 'Original',
        'capture': 'Capture',
        'ocr': 'OCR',
        'dump_threads': 'Dump Threads',
        'save': 'Save',
        'create_task': 'Create Task',
        'copy_task': 'Copy Task',
        'delete_task': 'Delete Task',
        'export_script': 'Export Script',
        'import_script': 'Import Script',
        'screenshot': 'Screenshot',
    },
    'es': {
        'about': 'Acerca de OK-WW',
        'check_updates': 'Buscar actualizaciones…',
        'settings': 'Ajustes…',
        'check_permissions': 'Comprobar permisos…',
        'quit': 'Salir de OK-WW',
        'menu_view': 'Ver',
        'menu_tasks': 'Tareas',
        'menu_page': 'Página',
        'menu_window': 'Ventana',
        'show_sidebar': 'Mostrar barra lateral',
        'hide_sidebar': 'Ocultar barra lateral',
        'minimize': 'Minimizar',
        'toggle_fullscreen': 'Alternar pantalla completa',
        'bring_to_front': 'Traer OK-WW al frente',
        'log_level': 'Nivel de registro',
        'pause': 'Pausar',
        'resume': 'Reanudar',
        'clear': 'Limpiar',
        'export_logs': 'Exportar registros',
        'boxes': 'Recuadros',
        'original': 'Original',
        'capture': 'Capturar',
        'ocr': 'OCR',
        'dump_threads': 'Volcar hilos',
        'save': 'Guardar',
        'create_task': 'Crear tarea',
        'copy_task': 'Copiar tarea',
        'delete_task': 'Eliminar tarea',
        'export_script': 'Exportar script',
        'import_script': 'Importar script',
        'screenshot': 'Captura de pantalla',
    },
    'ja': {
        'about': 'OK-WW について',
        'check_updates': 'アップデートを確認…',
        'settings': '設定…',
        'check_permissions': '権限を確認…',
        'quit': 'OK-WW を終了',
        'menu_view': '表示',
        'menu_tasks': 'タスク',
        'menu_page': 'ページ',
        'menu_window': 'ウインドウ',
        'show_sidebar': 'サイドバーを表示',
        'hide_sidebar': 'サイドバーを非表示',
        'minimize': 'しまう',
        'toggle_fullscreen': 'フルスクリーンを切り替え',
        'bring_to_front': 'OK-WW を前面に表示',
        'log_level': 'ログレベル',
        'pause': '一時停止',
        'resume': '再開',
        'clear': '消去',
        'export_logs': 'ログを書き出す',
        'boxes': '検出枠',
        'original': '元画像',
        'capture': 'キャプチャ',
        'ocr': 'OCR',
        'dump_threads': 'スレッドをダンプ',
        'save': '保存',
        'create_task': 'タスクを作成',
        'copy_task': 'タスクをコピー',
        'delete_task': 'タスクを削除',
        'export_script': 'スクリプトを書き出す',
        'import_script': 'スクリプトを読み込む',
        'screenshot': 'スクリーンショット',
    },
    'ko': {
        'about': 'OK-WW 정보',
        'check_updates': '업데이트 확인…',
        'settings': '설정…',
        'check_permissions': '권한 확인…',
        'quit': 'OK-WW 종료',
        'menu_view': '보기',
        'menu_tasks': '작업',
        'menu_page': '페이지',
        'menu_window': '윈도우',
        'show_sidebar': '사이드바 표시',
        'hide_sidebar': '사이드바 숨기기',
        'minimize': '최소화',
        'toggle_fullscreen': '전체 화면 전환',
        'bring_to_front': 'OK-WW 앞으로 가져오기',
        'log_level': '로그 수준',
        'pause': '일시 정지',
        'resume': '재개',
        'clear': '지우기',
        'export_logs': '로그 내보내기',
        'boxes': '표시 상자',
        'original': '원본 화면',
        'capture': '캡처',
        'ocr': 'OCR',
        'dump_threads': '스레드 덤프',
        'save': '저장',
        'create_task': '작업 생성',
        'copy_task': '작업 복사',
        'delete_task': '작업 삭제',
        'export_script': '스크립트 내보내기',
        'import_script': '스크립트 가져오기',
        'screenshot': '스크린샷',
    },
}


def _menu_strings(locale_name: str | None = None) -> dict[str, str]:
    loc = locale_name if locale_name is not None else get_ui_locale_name()
    return _STRINGS[_locale_bucket(loc)]


def _get_shared_menu_bar() -> QMenuBar:
    global _SHARED_MENU_BAR
    if _SHARED_MENU_BAR is None or not shiboken6.isValid(_SHARED_MENU_BAR):
        # Parentless QMenuBar populates the native macOS top menu bar cleanly.
        _SHARED_MENU_BAR = QMenuBar(None)
    return _SHARED_MENU_BAR


class MacOSMenuBarController(QObject):
    """Populates and syncs the native macOS top menu bar for OK-WW."""

    def __init__(self, main_window, menu_bar: QMenuBar | None = None):
        super().__init__(main_window)
        self.main_window = main_window
        self.menu_bar = menu_bar if menu_bar is not None else _get_shared_menu_bar()
        self._app_menu = None
        self._view_menu = None
        self._tasks_menu = None
        self._page_menu = None
        self._window_menu = None
        self._sidebar_action: QAction | None = None
        self._nav_actions: dict[str, QAction] = {}
        self._task_filter_actions: dict[str, QAction] = {}
        self._nav_group: QActionGroup | None = None
        self._filter_group: QActionGroup | None = None
        self._log_level_group: QActionGroup | None = None
        self._diag_kind_group: QActionGroup | None = None
        self.rebuild()
        self._connect_signals()

    def _connect_signals(self) -> None:
        nav = getattr(self.main_window, 'navigation', None)
        if nav is not None and hasattr(nav, 'current_changed'):
            nav.current_changed.connect(lambda _key: self.refresh_dynamic())
        tasks_page = getattr(self.main_window, 'tasks_page', None)
        if tasks_page is not None and hasattr(tasks_page, 'filter_tabs'):
            ft = tasks_page.filter_tabs
            if hasattr(ft, 'current_changed'):
                ft.current_changed.connect(lambda _key: self.rebuild_tasks_menu())

    def rebuild(self) -> None:
        if not shiboken6.isValid(self.main_window) or not shiboken6.isValid(self.menu_bar):
            return
        self.menu_bar.clear()
        s = _menu_strings()

        # App menu roles (macOS merges these into the  OK-WW menu automatically)
        self._app_menu = self.menu_bar.addMenu('OK-WW')
        about_act = QAction(s['about'], self._app_menu)
        about_act.setMenuRole(QAction.MenuRole.AboutRole)
        about_act.triggered.connect(self._show_about)
        self._app_menu.addAction(about_act)

        update_act = QAction(s['check_updates'], self._app_menu)
        update_act.setMenuRole(QAction.MenuRole.ApplicationSpecificRole)
        update_act.triggered.connect(self._check_updates)
        self._app_menu.addAction(update_act)

        settings_act = QAction(s['settings'], self._app_menu)
        settings_act.setMenuRole(QAction.MenuRole.PreferencesRole)
        settings_act.setShortcut(QKeySequence('Ctrl+,'))
        settings_act.triggered.connect(self._show_settings)
        self._app_menu.addAction(settings_act)

        perm_act = QAction(s['check_permissions'], self._app_menu)
        perm_act.setMenuRole(QAction.MenuRole.ApplicationSpecificRole)
        perm_act.triggered.connect(self._open_permissions)
        self._app_menu.addAction(perm_act)

        quit_act = QAction(s['quit'], self._app_menu)
        quit_act.setMenuRole(QAction.MenuRole.QuitRole)
        quit_act.setShortcut(QKeySequence('Ctrl+Q'))
        quit_act.triggered.connect(self._quit_app)
        self._app_menu.addAction(quit_act)

        # View menu
        self._view_menu = self.menu_bar.addMenu(s['menu_view'])
        self._tasks_menu = self.menu_bar.addMenu(s['menu_tasks'])
        self._page_menu = self.menu_bar.addMenu(s['menu_page'])
        self._window_menu = self.menu_bar.addMenu(s['menu_window'])

        self._window_menu.addAction(s['minimize'], self._minimize_window, QKeySequence('Ctrl+M'))
        self._window_menu.addAction(s['toggle_fullscreen'], self._toggle_fullscreen)
        self._window_menu.addSeparator()
        self._window_menu.addAction(s['bring_to_front'], self._bring_to_front)

        self.refresh_dynamic()

    def refresh_dynamic(self) -> None:
        if not shiboken6.isValid(self.main_window) or not shiboken6.isValid(self.menu_bar):
            return
        self.rebuild_view_menu()
        self.rebuild_tasks_menu()
        self.rebuild_page_menu()

    def rebuild_view_menu(self) -> None:
        if self._view_menu is None or not shiboken6.isValid(self._view_menu):
            return
        s = _menu_strings()
        self._view_menu.clear()
        self._nav_actions.clear()

        nav = getattr(self.main_window, 'navigation', None)
        sidebar_visible = bool(nav is not None and nav.isVisible())
        toggle_label = s['hide_sidebar'] if sidebar_visible else s['show_sidebar']
        self._sidebar_action = QAction(toggle_label, self._view_menu)
        self._sidebar_action.setShortcut(QKeySequence('Ctrl+\\'))
        self._sidebar_action.triggered.connect(self._toggle_sidebar)
        self._view_menu.addAction(self._sidebar_action)

        self._view_menu.addSeparator()
        self._nav_group = QActionGroup(self._view_menu)
        self._nav_group.setExclusive(True)
        pages = getattr(self.main_window, '_pages', {}) or {}
        current_key = nav.current_key() if nav is not None and hasattr(nav, 'current_key') else None
        if nav is not None and hasattr(nav, 'keys'):
            for key in nav.keys():
                item = nav.item(key)
                label = item.text() if hasattr(item, 'text') else key
                act = QAction(label, self._view_menu)
                act.setCheckable(True)
                act.setChecked(key == current_key)
                act.triggered.connect(lambda _c=False, k=key, p=pages.get(key): self._switch_page(k, p))
                self._nav_group.addAction(act)
                self._view_menu.addAction(act)
                self._nav_actions[key] = act

    def rebuild_tasks_menu(self) -> None:
        if self._tasks_menu is None or not shiboken6.isValid(self._tasks_menu):
            return
        self._tasks_menu.clear()
        self._task_filter_actions.clear()

        tasks_page = getattr(self.main_window, 'tasks_page', None)
        if tasks_page is None or not shiboken6.isValid(tasks_page):
            return
        ft = getattr(tasks_page, 'filter_tabs', None)
        if ft is None or not hasattr(ft, 'keys'):
            return

        current_filter = tasks_page.current_filter() if hasattr(tasks_page, 'current_filter') else None
        self._filter_group = QActionGroup(self._tasks_menu)
        self._filter_group.setExclusive(True)
        keys = ft.keys()
        added_group_sep = False
        for key in keys:
            if not added_group_sep and str(key).startswith('group:'):
                self._tasks_menu.addSeparator()
                added_group_sep = True
            item = ft.item(key)
            text = item.text() if hasattr(item, 'text') else str(key)
            count_lbl = getattr(item, 'count_label', None)
            count_text = count_lbl.text().strip() if count_lbl is not None else ''
            label = f'{text} ({count_text})' if count_text else text
            act = QAction(label, self._tasks_menu)
            act.setCheckable(True)
            act.setChecked(key == current_filter)
            act.triggered.connect(lambda _c=False, k=key: self._select_task_filter(k))
            self._filter_group.addAction(act)
            self._tasks_menu.addAction(act)
            self._task_filter_actions[key] = act

    def rebuild_page_menu(self) -> None:
        if self._page_menu is None or not shiboken6.isValid(self._page_menu):
            return
        s = _menu_strings()
        self._page_menu.clear()

        page = self.main_window.current_page() if hasattr(self.main_window, 'current_page') else None
        if page is not None and hasattr(page, 'widget') and callable(getattr(page, 'ensure_loaded', None)):
            # LazyPage wrapper: inspect inner built widget if loaded
            inner = getattr(page, '_widget', None)
            if inner is not None:
                page = inner

        cls_name = type(page).__name__ if page is not None else ''

        if cls_name == 'SettingsPage':
            anchors = getattr(page, 'anchors', ()) or ()
            for anchor in anchors:
                target = getattr(anchor, 'target', None)
                act = self._page_menu.addAction(anchor.text())
                if target is not None:
                    act.triggered.connect(lambda _c=False, p=page, t=target: p.scroll_to(t))
            if not anchors:
                self._add_fallback_page_items(page, s)
            return

        if cls_name == 'LogPage':
            combo = getattr(page, 'level_combo', None)
            if combo is not None:
                lvl_menu = self._page_menu.addMenu(s['log_level'])
                self._log_level_group = QActionGroup(lvl_menu)
                self._log_level_group.setExclusive(True)
                cur_idx = combo.currentIndex()
                for idx in range(combo.count()):
                    act = QAction(combo.itemText(idx), lvl_menu)
                    act.setCheckable(True)
                    act.setChecked(idx == cur_idx)
                    act.triggered.connect(lambda _c=False, c=combo, i=idx: c.setCurrentIndex(i))
                    self._log_level_group.addAction(act)
                    lvl_menu.addAction(act)
                self._page_menu.addSeparator()
            paused = bool(getattr(page, '_paused', False))
            self._page_menu.addAction(s['resume'] if paused else s['pause'], page.toggle_pause)
            self._page_menu.addAction(s['clear'], page.clear)
            export_btn = getattr(page, 'export_button', None)
            if export_btn is not None:
                self._page_menu.addAction(s['export_logs'], export_btn.click)
            return

        if cls_name == 'DiagnosisPage':
            tabs = getattr(page, 'kind_tabs', None)
            if tabs is not None and hasattr(tabs, 'current_key'):
                self._diag_kind_group = QActionGroup(self._page_menu)
                self._diag_kind_group.setExclusive(True)
                cur = tabs.current_key()
                for key, label in (('boxed', s['boxes']), ('original', s['original'])):
                    act = QAction(label, self._page_menu)
                    act.setCheckable(True)
                    act.setChecked(cur == key)
                    act.triggered.connect(lambda _c=False, t=tabs, k=key: t.set_current(k))
                    self._diag_kind_group.addAction(act)
                    self._page_menu.addAction(act)
                self._page_menu.addSeparator()
            for attr, key in (('capture_button', 'capture'), ('ocr_button', 'ocr'), ('dump_button', 'dump_threads')):
                btn = getattr(page, attr, None)
                if btn is not None:
                    self._page_menu.addAction(s[key], btn.click)
            return

        if cls_name == 'EditTaskTab':
            for attr, key in (
                ('save_action', 'save'),
                ('create_action', 'create_task'),
                ('copy_action', 'copy_task'),
                ('delete_action', 'delete_task'),
                ('export_action', 'export_script'),
                ('import_action', 'import_script'),
            ):
                src_act = getattr(page, attr, None)
                if src_act is not None:
                    self._page_menu.addAction(s[key], src_act.trigger)
            return

        if cls_name == 'TemplateTab':
            shot_btn = getattr(page, 'screenshot_btn', None)
            if shot_btn is not None:
                self._page_menu.addAction(s['screenshot'], shot_btn.click)
            save_btn = getattr(page, 'save_btn', None)
            if save_btn is not None:
                self._page_menu.addAction(s['save'], save_btn.click)
            return

        self._add_fallback_page_items(page, s)

    def _add_fallback_page_items(self, page, s: dict[str, str]) -> None:
        nav = getattr(self.main_window, 'navigation', None)
        cur_key = nav.current_key() if nav is not None and hasattr(nav, 'current_key') else None
        title = 'OK-WW'
        if cur_key and nav is not None and hasattr(nav, 'has_item') and nav.has_item(cur_key):
            title = nav.item(cur_key).text()
        header = self._page_menu.addAction(title)
        header.setEnabled(False)
        self._page_menu.addSeparator()
        self._page_menu.addAction(s['check_permissions'], self._open_permissions)

    def _switch_page(self, key: str, page) -> None:
        if page is not None and hasattr(self.main_window, 'switch_to'):
            self.main_window.switch_to(page)
        self.refresh_dynamic()

    def _select_task_filter(self, key: str) -> None:
        tasks_page = getattr(self.main_window, 'tasks_page', None)
        if tasks_page is None:
            return
        if hasattr(self.main_window, 'switch_to'):
            self.main_window.switch_to(tasks_page)
        if hasattr(tasks_page, 'set_filter'):
            tasks_page.set_filter(key)
        self.refresh_dynamic()

    def _toggle_sidebar(self) -> None:
        toggle = getattr(self.main_window, '_toggle_macos_sidebar', None)
        if callable(toggle):
            toggle()
        self.rebuild_view_menu()

    def _show_about(self) -> None:
        about_tab = getattr(self.main_window, 'about_tab', None)
        if about_tab is not None and hasattr(self.main_window, 'switch_to'):
            self.main_window.switch_to(about_tab)
        self._bring_to_front()

    def _show_settings(self) -> None:
        setting_tab = getattr(self.main_window, 'setting_tab', None)
        if setting_tab is not None and hasattr(self.main_window, 'switch_to'):
            self.main_window.switch_to(setting_tab)
        self._bring_to_front()

    def _open_permissions(self) -> None:
        if not shiboken6.isValid(self.main_window):
            return
        from src.macos_support.permissions_ui import show_macos_permissions_dialog
        show_macos_permissions_dialog(self.main_window, auto_request=False, mark_completed=False)

    def _check_updates(self) -> None:
        if not shiboken6.isValid(self.main_window):
            return
        from src.macos_support.updater import check_for_updates_manual
        check_for_updates_manual(self.main_window)

    def _quit_app(self) -> None:
        quit_fn = getattr(self.main_window, 'tray_quit', None)
        if callable(quit_fn):
            quit_fn()

    def _minimize_window(self) -> None:
        if shiboken6.isValid(self.main_window):
            self.main_window.showMinimized()

    def _toggle_fullscreen(self) -> None:
        if not shiboken6.isValid(self.main_window):
            return
        if self.main_window.isFullScreen():
            self.main_window.showNormal()
        else:
            self.main_window.showFullScreen()

    def _bring_to_front(self) -> None:
        if not shiboken6.isValid(self.main_window):
            return
        try:
            import AppKit
            ns_app = AppKit.NSApplication.sharedApplication()
            if ns_app is not None and hasattr(ns_app, 'activateIgnoringOtherApps_'):
                ns_app.activateIgnoringOtherApps_(True)
        except Exception:
            pass
        if hasattr(self.main_window, 'isMinimized') and self.main_window.isMinimized():
            self.main_window.showNormal()
        self.main_window.show()
        bring = getattr(self.main_window, 'bring_to_front', None)
        if callable(bring):
            bring()
        else:
            self.main_window.raise_()
            self.main_window.activateWindow()


def install_macos_menu_bar(main_window, menu_bar: QMenuBar | None = None) -> MacOSMenuBarController | None:
    """Attach ``MacOSMenuBarController`` to the native macOS system menu bar."""
    if main_window is None:
        return None
    try:
        return MacOSMenuBarController(main_window, menu_bar=menu_bar)
    except Exception as error:
        logger.debug(f'Could not install macOS menu bar: {error}')
        return None
