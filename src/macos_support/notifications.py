"""macOS Notification Center delivery and separate finished/caution task notifications."""

from collections import OrderedDict
import os
import re
import subprocess
import threading
import time
import uuid

from ok.util.logger import Logger

logger = Logger.get_logger(__name__)

PRESTART_CAUTION_TTL_SECONDS = 15.0
MAX_PENDING_TOAST_TONES = 32
RECENT_UNCONSUMED_TTL_SECONDS = 5.0
MAX_RECENT_UNCONSUMED = 8

CAUTION_INFO_PATTERN = re.compile(
    r'exceeded recovery retries|超过恢复重试|超過恢復重試|'
    r'death recovered|死亡恢复|死亡恢復|'
    r'unreachable|无法到达|無法到達|'
    r'died \d+ times|'
    r'requires Simplified Chinese|需要简体中文|需要簡體中文|'
    r'Could not read daily activity|无法读取活跃度|無法讀取活躍度|'
    r'Resolution .* check failed',
    re.IGNORECASE,
)

_OSASCRIPT_NOTIFY = (
    'on run argv\n'
    '    set notifTitle to item 1 of argv\n'
    '    set notifBody to item 2 of argv\n'
    '    set soundName to item 3 of argv\n'
    '    if soundName is not "" then\n'
    '        display notification notifBody with title notifTitle sound name soundName\n'
    '    else\n'
    '        display notification notifBody with title notifTitle\n'
    '    end if\n'
    'end run\n'
)


def get_ui_locale_name() -> str:
    """Return the active UI locale name (e.g. 'zh_TW', 'zh_CN', 'en_US')."""
    try:
        from ok import og
        app = getattr(og, 'app', None)
        locale = getattr(app, 'locale', None)
        if locale is not None:
            return locale.name() if hasattr(locale, 'name') else str(locale)
    except Exception:
        pass
    try:
        from PySide6.QtCore import QLocale
        return QLocale().name()
    except Exception:
        return 'en_US'


def _translate_text(text: str) -> str:
    if not text:
        return ''
    try:
        from ok import og
        app = getattr(og, 'app', None)
        tr = getattr(app, 'tr', None)
        if callable(tr):
            translated = tr(text)
            if translated:
                return str(translated)
    except Exception:
        pass
    return str(text)


_CANONICAL_LOCALES = {
    'zh_TW': 'zh_TW',
    'zh_CN': 'zh_CN',
    'ja': 'ja_JP',
    'ko': 'ko_KR',
    'es': 'es_ES',
    'en': 'en_US',
}

_NOTIF_STRINGS = {
    'zh_TW': {
        'stopped_reason': '任務已停止',
        'finished_title': '{name} 已完成',
        'finished_body': '耗時：{dur}',
        'disrupted_title': '注意 · {name} 已中斷',
        'elapsed_line': '耗時：{dur}',
        'reason_line': '原因：{reason}',
        'cautions_header': '注意事項（{count}）：',
        'extra_line': '…另有 {extra} 項',
        'run_disruption_title': '注意 · {name} 執行異常',
        'run_disruption_header': '執行過程發生中斷或異常（{count}）：',
    },
    'zh_CN': {
        'stopped_reason': '任务已停止',
        'finished_title': '{name} 已完成',
        'finished_body': '耗时：{dur}',
        'disrupted_title': '注意 · {name} 已中断',
        'elapsed_line': '耗时：{dur}',
        'reason_line': '原因：{reason}',
        'cautions_header': '注意事项（{count}）：',
        'extra_line': '…另有 {extra} 项',
        'run_disruption_title': '注意 · {name} 执行异常',
        'run_disruption_header': '执行过程发生中断或异常（{count}）：',
    },
    'en': {
        'stopped_reason': 'Task stopped',
        'finished_title': '{name} Finished',
        'finished_body': 'Time taken: {dur}',
        'disrupted_title': 'Caution · {name} Disrupted',
        'elapsed_line': 'Time taken: {dur}',
        'reason_line': 'Reason: {reason}',
        'cautions_header': 'Cautions ({count}):',
        'extra_line': '... (+{extra} more)',
        'run_disruption_title': 'Caution · {name} Disruption',
        'run_disruption_header': 'Disruptions during run ({count}):',
    },
    'es': {
        'stopped_reason': 'Tarea detenida',
        'finished_title': '{name} completada',
        'finished_body': 'Tiempo empleado: {dur}',
        'disrupted_title': 'Atención · {name} interrumpida',
        'elapsed_line': 'Tiempo empleado: {dur}',
        'reason_line': 'Motivo: {reason}',
        'cautions_header': 'Avisos ({count}):',
        'extra_line': '... (+{extra} más)',
        'run_disruption_title': 'Atención · Incidencia en {name}',
        'run_disruption_header': 'Incidencias durante la ejecución ({count}):',
    },
    'ja': {
        'stopped_reason': 'タスクが停止しました',
        'finished_title': '{name} 完了',
        'finished_body': '所要時間：{dur}',
        'disrupted_title': '注意 · {name} が中断されました',
        'elapsed_line': '所要時間：{dur}',
        'reason_line': '理由：{reason}',
        'cautions_header': '注意事項（{count}）：',
        'extra_line': '…ほか {extra} 件',
        'run_disruption_title': '注意 · {name} 実行中の異常',
        'run_disruption_header': '実行中に中断または異常が発生しました（{count}）：',
    },
    'ko': {
        'stopped_reason': '작업이 중지되었습니다',
        'finished_title': '{name} 완료',
        'finished_body': '소요 시간: {dur}',
        'disrupted_title': '주의 · {name} 중단됨',
        'elapsed_line': '소요 시간: {dur}',
        'reason_line': '사유: {reason}',
        'cautions_header': '주의 사항 ({count}):',
        'extra_line': '…외 {extra}건',
        'run_disruption_title': '주의 · {name} 실행 이상',
        'run_disruption_header': '실행 중 중단 또는 이상 발생 ({count}):',
    },
}


def _locale_bucket(locale_name: str) -> str:
    norm = str(locale_name or 'en_US').strip().replace('-', '_').lower()
    if norm.startswith(('zh_tw', 'zh_hk', 'zh_mo')) or norm == 'zh_hant' or norm.startswith('zh_hant_'):
        return 'zh_TW'
    if norm == 'zh' or norm.startswith('zh_'):
        return 'zh_CN'
    if norm in ('ja', 'jp') or norm.startswith(('ja_', 'jp_')):
        return 'ja'
    if norm in ('ko', 'kr') or norm.startswith(('ko_', 'kr_')):
        return 'ko'
    if norm == 'es' or norm.startswith('es_'):
        return 'es'
    return 'en'


def canonical_locale_name(locale_name: str) -> str:
    """Map any locale variant/alias to its canonical Qt/gettext catalog name."""
    return _CANONICAL_LOCALES[_locale_bucket(locale_name)]


def format_duration(seconds: float, locale_name: str = 'en_US') -> str:
    """Format elapsed seconds in zh_TW, zh_CN, ja, ko, es, or English."""
    total = int(round(max(0.0, float(seconds or 0.0))))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    bucket = _locale_bucket(locale_name)
    if bucket == 'zh_TW':
        if hours > 0:
            return f'{hours}小時{mins:02d}分{secs:02d}秒'
        if mins > 0:
            return f'{mins}分{secs}秒'
        return f'{secs}秒'
    if bucket == 'zh_CN':
        if hours > 0:
            return f'{hours}小时{mins:02d}分{secs:02d}秒'
        if mins > 0:
            return f'{mins}分{secs}秒'
        return f'{secs}秒'
    if bucket == 'ja':
        if hours > 0:
            return f'{hours}時間{mins:02d}分{secs:02d}秒'
        if mins > 0:
            return f'{mins}分{secs}秒'
        return f'{secs}秒'
    if bucket == 'ko':
        if hours > 0:
            return f'{hours}시간 {mins:02d}분 {secs:02d}초'
        if mins > 0:
            return f'{mins}분 {secs}초'
        return f'{secs}초'
    if hours > 0:
        return f'{hours}h {mins:02d}m {secs:02d}s'
    if mins > 0:
        return f'{mins}m {secs}s'
    return f'{secs}s'


def is_caution_info_message(message: str) -> bool:
    """Return True when an info-level log message represents a real task disruption."""
    return bool(message) and bool(CAUTION_INFO_PATTERN.search(str(message)))


def normalize_caution_text(message: str, max_len: int = 120) -> str:
    """Collapse a caution/reason message to one trimmed line capped at ``max_len``."""
    if not message:
        return ''
    first_line = ''
    for raw_line in str(message).splitlines():
        stripped = ' '.join(raw_line.split())
        if stripped:
            first_line = stripped
            break
    if not first_line:
        return ''
    if max_len > 3 and len(first_line) > max_len:
        return first_line[:max_len - 3].rstrip() + '...'
    return first_line


def _dedupe_cautions(cautions) -> list[str]:
    counts = OrderedDict()
    for raw in cautions or ():
        item = normalize_caution_text(raw)
        if not item:
            continue
        counts[item] = counts.get(item, 0) + 1
    return [f'{text} (×{count})' if count > 1 else text for text, count in counts.items()]


def _default_stopped_reason(locale_name: str) -> str:
    return _NOTIF_STRINGS[_locale_bucket(locale_name)]['stopped_reason']


def build_task_finished_notification(
    task_name: str,
    elapsed_seconds: float,
    *,
    locale_name: str = 'en_US',
) -> tuple[str, str, str]:
    """Build ``(title, body, 'success')`` for a normal finished task (status + time taken only)."""
    s = _NOTIF_STRINGS[_locale_bucket(locale_name)]
    name = str(task_name or 'Task')
    dur = format_duration(elapsed_seconds, locale_name=locale_name)
    return s['finished_title'].format(name=name), s['finished_body'].format(dur=dur), 'success'


def build_task_caution_notification(
    task_name: str,
    elapsed_seconds: float,
    cautions: list[str] | None = None,
    *,
    reason: str | None = None,
    error: bool = False,
    locale_name: str = 'en_US',
    max_cautions: int = 4,
) -> tuple[str, str, str] | None:
    """Build a separate ``(title, body, tone)`` caution notification when a disruption occurred.

    Returns ``None`` when neither ``reason`` nor any non-empty ``cautions`` are present.
    """
    reason_text = normalize_caution_text(reason) if reason else ''
    raw_cautions = []
    for item in (cautions or ()):
        norm = normalize_caution_text(item)
        if not norm:
            continue
        if reason_text and norm == reason_text:
            continue
        raw_cautions.append(norm)
    deduped = _dedupe_cautions(raw_cautions)
    if not reason_text and not deduped:
        return None

    s = _NOTIF_STRINGS[_locale_bucket(locale_name)]
    name = str(task_name or 'Task')
    dur = format_duration(elapsed_seconds, locale_name=locale_name)
    total_cautions = len(deduped)
    shown = deduped[:max(0, int(max_cautions))]
    extra = total_cautions - len(shown)
    tone = 'danger' if error else 'warning'

    if reason_text:
        title = s['disrupted_title'].format(name=name)
        lines = [
            s['elapsed_line'].format(dur=dur),
            s['reason_line'].format(reason=reason_text),
        ]
        if shown:
            lines.append(s['cautions_header'].format(count=total_cautions))
            lines.extend(f'• {item}' for item in shown)
            if extra > 0:
                lines.append(s['extra_line'].format(extra=extra))
        return title, '\n'.join(lines), tone

    title = s['run_disruption_title'].format(name=name)
    lines = [s['run_disruption_header'].format(count=total_cautions)]
    lines.extend(f'• {item}' for item in shown)
    if extra > 0:
        lines.append(s['extra_line'].format(extra=extra))
    return title, '\n'.join(lines), tone


class TaskRunTracker:
    """Thread-safe tracker for the active one-time task's elapsed time and disruptions."""

    def __init__(self):
        self._lock = threading.Lock()
        self._active_task = None
        self._active_thread_id = None
        self._start_monotonic = None
        self._cautions: list[str] = []
        self._prestart_cautions: list[tuple[float, str]] = []
        self._recent_unconsumed: list[dict] = []
        self._pending_toast_tones: OrderedDict[tuple[str, str], str] = OrderedDict()

    def _prune_recent_locked(self, ts: float) -> None:
        self._recent_unconsumed = [
            entry for entry in self._recent_unconsumed
            if (ts - entry['archived_at']) <= RECENT_UNCONSUMED_TTL_SECONDS
        ]

    def record_prestart_caution(self, message: str, now: float | None = None) -> None:
        norm = normalize_caution_text(message)
        if not norm:
            return
        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            self._prestart_cautions = [
                (t, m) for t, m in self._prestart_cautions
                if (ts - t) <= PRESTART_CAUTION_TTL_SECONDS
            ]
            self._prestart_cautions.append((ts, norm))

    def begin(self, task, now: float | None = None) -> None:
        ts = time.monotonic() if now is None else float(now)
        thread_id = threading.get_ident()
        with self._lock:
            self._active_task = task
            self._active_thread_id = thread_id
            self._start_monotonic = ts
            self._cautions = [
                m for t, m in self._prestart_cautions
                if (ts - t) <= PRESTART_CAUTION_TTL_SECONDS
            ]
            self._prestart_cautions.clear()

    def record_caution(self, message: str, *, require_active_thread: bool = True) -> None:
        norm = normalize_caution_text(message)
        if not norm:
            return
        thread_id = threading.get_ident()
        with self._lock:
            if self._active_task is None:
                return
            if require_active_thread and self._active_thread_id is not None and thread_id != self._active_thread_id:
                return
            self._cautions.append(norm)

    def get_active_task_if_named(self, name: str | None, now: float | None = None):
        if not name:
            return None
        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            self._prune_recent_locked(ts)
            recent_tasks = [entry['task'] for entry in self._recent_unconsumed]
            active_task = self._active_task
        for candidate in (*recent_tasks, active_task):
            if candidate is None:
                continue
            task_name = getattr(candidate, 'name', None)
            if task_name == name or _translate_text(task_name) == name:
                return candidate
        return None

    def register_toast_tone(self, title: str, body: str, tone: str) -> None:
        key = (str(title or ''), str(body or ''))
        with self._lock:
            self._pending_toast_tones[key] = tone
            self._pending_toast_tones.move_to_end(key)
            while len(self._pending_toast_tones) > MAX_PENDING_TOAST_TONES:
                self._pending_toast_tones.popitem(last=False)

    def pop_toast_tone(self, title: str, body: str) -> str | None:
        key = (str(title or ''), str(body or ''))
        with self._lock:
            return self._pending_toast_tones.pop(key, None)

    def archive_if_active(self, task, now: float | None = None) -> None:
        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            self._prune_recent_locked(ts)
            if self._active_task is task:
                self._recent_unconsumed.append({
                    'task': task,
                    'start_monotonic': self._start_monotonic,
                    'archived_at': ts,
                    'cautions': list(self._cautions),
                })
                if len(self._recent_unconsumed) > MAX_RECENT_UNCONSUMED:
                    self._recent_unconsumed = self._recent_unconsumed[-MAX_RECENT_UNCONSUMED:]
                self._active_task = None
                self._active_thread_id = None
                self._start_monotonic = None
                self._cautions = []

    def clear_if_active(self, task) -> None:
        with self._lock:
            if self._active_task is task:
                self._active_task = None
                self._active_thread_id = None
                self._start_monotonic = None
                self._cautions = []
            self._recent_unconsumed = [
                entry for entry in self._recent_unconsumed
                if entry['task'] is not task
            ]

    def _consume_state(self, task, now: float | None = None) -> tuple[float, list[str]]:
        ts = time.monotonic() if now is None else float(now)
        with self._lock:
            self._prune_recent_locked(ts)
            recent_idx = next(
                (i for i, entry in enumerate(self._recent_unconsumed) if entry['task'] is task),
                None,
            )
            if recent_idx is not None:
                entry = self._recent_unconsumed.pop(recent_idx)
                start_mono = entry['start_monotonic']
                end_ts = entry['archived_at'] if now is None else ts
                cautions = list(entry['cautions'])
            elif self._active_task is task:
                start_mono = self._start_monotonic
                end_ts = ts
                cautions = list(self._cautions)
                self._active_task = None
                self._active_thread_id = None
                self._start_monotonic = None
                self._cautions = []
            else:
                start_mono = None
                end_ts = ts
                cautions = []

        if start_mono is not None:
            elapsed = max(0.0, end_ts - start_mono)
        else:
            start_wall = float(getattr(task, 'start_time', 0.0) or 0.0)
            elapsed = max(0.0, time.time() - start_wall) if start_wall > 0 else 0.0

        info = getattr(task, 'info', None)
        if isinstance(info, dict):
            for key in ('Warning', 'Error'):
                val = info.get(key)
                if val:
                    cautions.append(str(val))
        return elapsed, cautions

    def finish_normal(
        self,
        task,
        *,
        now: float | None = None,
        locale_name: str | None = None,
    ) -> tuple[tuple[str, str, str], tuple[str, str, str] | None]:
        elapsed, cautions = self._consume_state(task, now=now)
        raw_name = getattr(task, 'name', '') or type(task).__name__
        display_name = _translate_text(raw_name)
        loc = locale_name if locale_name is not None else get_ui_locale_name()

        finished = build_task_finished_notification(display_name, elapsed, locale_name=loc)
        self.register_toast_tone(finished[0], finished[1], finished[2])

        caution = build_task_caution_notification(
            display_name, elapsed, cautions, reason=None, error=False, locale_name=loc,
        )
        if caution is not None:
            self.register_toast_tone(caution[0], caution[1], caution[2])
        return finished, caution

    def finish_disrupted(
        self,
        task,
        *,
        reason: str | None = None,
        error: bool = True,
        now: float | None = None,
        locale_name: str | None = None,
    ) -> tuple[str, str, str]:
        elapsed, cautions = self._consume_state(task, now=now)
        raw_name = getattr(task, 'name', '') or type(task).__name__
        display_name = _translate_text(raw_name)
        loc = locale_name if locale_name is not None else get_ui_locale_name()
        effective_reason = reason or _default_stopped_reason(loc)
        result = build_task_caution_notification(
            display_name, elapsed, cautions, reason=effective_reason, error=error, locale_name=loc,
        )
        self.register_toast_tone(result[0], result[1], result[2])
        return result


TASK_RUN_TRACKER = TaskRunTracker()


def enrich_disrupted_notification(
    message: str,
    title: str | None,
    error: bool,
    translated_message: str | None = None,
    translated_title: str | None = None,
) -> tuple[str, str, str] | None:
    """Enrich an active-task error or mid-run stop notification into a caution notification."""
    if not title:
        return None
    is_error = bool(error)
    is_stopped = (not is_error) and str(message or '') == 'Stopped'
    if not is_error and not is_stopped:
        return None
    active_task = TASK_RUN_TRACKER.get_active_task_if_named(title) or (
        TASK_RUN_TRACKER.get_active_task_if_named(translated_title)
        if translated_title and translated_title != title
        else None
    )
    if active_task is None:
        return None
    reason = (translated_message or message) if is_error else None
    enriched = TASK_RUN_TRACKER.finish_disrupted(active_task, reason=reason, error=is_error)
    TASK_RUN_TRACKER.pop_toast_tone(enriched[0], enriched[1])
    return enriched


_UN_DELEGATE = None
_UN_DELEGATE_LOCK = threading.Lock()


def _ensure_un_delegate(center):
    """Attach a singleton UNUserNotificationCenterDelegate so alerts show while foregrounded."""
    global _UN_DELEGATE
    if center is None:
        return None
    with _UN_DELEGATE_LOCK:
        if _UN_DELEGATE is None:
            try:
                import objc
                from Foundation import NSObject
                import UserNotifications

                proto = None
                try:
                    proto = objc.protocolNamed('UNUserNotificationCenterDelegate')
                except Exception:
                    proto = None

                opt_sound = int(getattr(UserNotifications, 'UNNotificationPresentationOptionSound', 1 << 1))
                opt_list = int(getattr(UserNotifications, 'UNNotificationPresentationOptionList', 1 << 3))
                opt_banner = int(getattr(UserNotifications, 'UNNotificationPresentationOptionBanner', 1 << 4))
                present_options = opt_banner | opt_list | opt_sound

                bases = [NSObject]
                protocols = [proto] if proto is not None else []

                class _OKWWNotificationDelegate(*bases, protocols=protocols):
                    def userNotificationCenter_willPresentNotification_withCompletionHandler_(
                        self, _center, _notification, completion_handler
                    ):
                        try:
                            completion_handler(present_options)
                        except Exception:
                            pass

                _UN_DELEGATE = _OKWWNotificationDelegate.alloc().init()
            except Exception as exc:
                logger.debug(f'Could not create UNUserNotificationCenterDelegate: {exc}')
                return None
        delegate = _UN_DELEGATE
    try:
        center.setDelegate_(delegate)
    except Exception as exc:
        logger.debug(f'Could not attach UNUserNotificationCenterDelegate: {exc}')
    return delegate


class MacOSSystemNotifier:
    """Native macOS Notification Center notifier (UNUserNotificationCenter with osascript fallback)."""

    def __init__(self, app_name: str = 'OK-WW', fallback_notifier=None, runner=None, async_dispatch: bool = True):
        self.app_name = str(app_name or 'OK-WW')
        self.fallback_notifier = fallback_notifier
        self._runner = runner
        self._async_dispatch = bool(async_dispatch)

    def _build_title(self, title: str | None) -> str:
        text = str(title or '').strip()
        if not text:
            return self.app_name
        if self.app_name in text:
            return text
        return f'{self.app_name} · {text}'

    def _dispatch_user_notification(self, notif_title: str, notif_body: str, error: bool) -> bool:
        try:
            import UserNotifications
            from src.macos_support.permissions import (
                get_notification_permission_status,
                request_notification_permission,
            )

            center = UserNotifications.UNUserNotificationCenter.currentNotificationCenter()
            if center is None:
                return False
            _ensure_un_delegate(center)

            status = get_notification_permission_status()
            if status == 'not_determined':
                granted = request_notification_permission(wait=True, timeout=15.0)
                if not granted:
                    logger.debug('UNUserNotificationCenter authorization was not granted')
                    return False
            elif status == 'denied':
                logger.debug('UNUserNotificationCenter authorization denied; falling back')
                return False

            content = UserNotifications.UNMutableNotificationContent.alloc().init()
            content.setTitle_(notif_title)
            content.setBody_(notif_body)
            if error:
                sound = UserNotifications.UNNotificationSound.soundNamed_('Basso')
            else:
                sound = UserNotifications.UNNotificationSound.defaultSound()
            if sound is not None:
                content.setSound_(sound)

            request = UserNotifications.UNNotificationRequest.requestWithIdentifier_content_trigger_(
                str(uuid.uuid4()), content, None,
            )
            done = threading.Event()
            holder: dict[str, object] = {'error': None}

            def _on_add(err):
                holder['error'] = err
                done.set()

            center.addNotificationRequest_withCompletionHandler_(request, _on_add)
            if not done.wait(timeout=3.0):
                logger.debug('UNUserNotificationCenter delivery timed out; falling back')
                return False
            if holder['error'] is not None:
                logger.debug(f'UNUserNotificationCenter delivery failed: {holder["error"]}')
                return False
            return True
        except Exception as exc:
            logger.debug(f'UNUserNotificationCenter raised: {exc}')
            return False

    def _dispatch(self, cmd: list[str], title: str | None, message: str, error: bool) -> bool:
        runner = self._runner
        try:
            if runner is not None:
                result = runner(cmd)
            else:
                result = subprocess.run(
                    cmd, capture_output=True, text=True, timeout=5, check=False,
                )
            rc = getattr(result, 'returncode', 0)
            if rc != 0:
                stderr = getattr(result, 'stderr', '') or ''
                logger.debug(f'osascript notification failed (rc={rc}): {stderr.strip()}')
                if self.fallback_notifier is not None:
                    return bool(self.fallback_notifier.show(title, message, error))
                return False
            return True
        except Exception as exc:
            logger.debug(f'osascript notification raised: {exc}')
            if self.fallback_notifier is not None:
                try:
                    return bool(self.fallback_notifier.show(title, message, error))
                except Exception:
                    return False
            return False

    def _deliver(self, cmd: list[str], notif_title: str, title: str | None, message: str, error: bool) -> bool:
        from src.macos_support.permissions import is_macos_app_bundle

        if self._runner is None and is_macos_app_bundle():
            if self._dispatch_user_notification(notif_title, message, error):
                return True
        return self._dispatch(cmd, title, message, error)

    def show(self, title, message, error: bool = False) -> bool:
        if self._runner is None and (
            os.environ.get('PYTEST_CURRENT_TEST')
            or os.environ.get('OK_DISABLE_SYSTEM_NOTIFICATIONS') == '1'
        ):
            return True

        notif_title = self._build_title(title)
        notif_body = str(message or '')
        sound = 'Basso' if error else 'Glass'
        cmd = ['/usr/bin/osascript', '-e', _OSASCRIPT_NOTIFY, notif_title, notif_body, sound]

        if self._async_dispatch and self._runner is None:
            thread = threading.Thread(
                target=self._deliver,
                args=(cmd, notif_title, title, notif_body, error),
                name='MacOSNotification',
                daemon=True,
            )
            thread.start()
            return True
        return self._deliver(cmd, notif_title, title, notif_body, error)

    def close(self):
        if self.fallback_notifier is not None:
            try:
                self.fallback_notifier.close()
            except Exception:
                pass
