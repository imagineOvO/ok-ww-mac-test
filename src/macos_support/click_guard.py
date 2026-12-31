"""macOS-only page-settle and post-click page-change verification guard (no PyObjC imports)."""

import time

import cv2
import numpy as np

from ok import TaskDisabledException
from ok.util.logger import Logger

logger = Logger.get_logger(__name__)

_INSTALLED = False


def _to_gray(frame: np.ndarray) -> np.ndarray:
    if frame.ndim == 2:
        return frame
    return cv2.cvtColor(frame[:, :, :3], cv2.COLOR_BGR2GRAY)


def frame_diff_score(frame_a, frame_b, click_xy=None, local_radius: int = 60) -> tuple[float, float]:
    """Return ``(full_diff, local_diff)`` mean absolute grayscale pixel differences in ``[0..255]``."""
    if (not isinstance(frame_a, np.ndarray) or not isinstance(frame_b, np.ndarray)
            or frame_a.ndim not in (2, 3) or frame_b.ndim not in (2, 3)):
        return 255.0, 255.0
    if frame_a.shape != frame_b.shape or frame_a.size == 0:
        return 255.0, 255.0

    gray_a = _to_gray(frame_a)
    gray_b = _to_gray(frame_b)
    h, w = gray_a.shape[:2]

    if w > 320:
        small_h = max(1, int(round(h * 320.0 / w)))
        small_a = cv2.resize(gray_a, (320, small_h), interpolation=cv2.INTER_AREA)
        small_b = cv2.resize(gray_b, (320, small_h), interpolation=cv2.INTER_AREA)
    else:
        small_a, small_b = gray_a, gray_b
    full_diff = float(cv2.absdiff(small_a, small_b).mean())

    local_diff = full_diff
    if click_xy is not None:
        cx, cy = int(click_xy[0]), int(click_xy[1])
        scale = max(0.5, float(w) / 1920.0)
        r = max(1, int(round(local_radius * scale)))
        x0, x1 = max(0, cx - r), min(w, cx + r)
        y0, y1 = max(0, cy - r), min(h, cy + r)
        if x1 > x0 and y1 > y0:
            local_diff = float(cv2.absdiff(gray_a[y0:y1, x0:x1], gray_b[y0:y1, x0:x1]).mean())

    return full_diff, local_diff


def inner_diff_score(frame_a, frame_b, click_xy, inner_radius: int = 24) -> float:
    """Return tight inner patch mean absolute grayscale diff around ``click_xy`` for small controls."""
    if (click_xy is None or not isinstance(frame_a, np.ndarray) or not isinstance(frame_b, np.ndarray)
            or frame_a.ndim not in (2, 3) or frame_b.ndim not in (2, 3)):
        return 255.0
    if frame_a.shape != frame_b.shape or frame_a.size == 0:
        return 255.0
    gray_a = _to_gray(frame_a)
    gray_b = _to_gray(frame_b)
    h, w = gray_a.shape[:2]
    cx, cy = int(click_xy[0]), int(click_xy[1])
    scale = max(0.5, float(w) / 1920.0)
    r = max(1, int(round(inner_radius * scale)))
    x0, x1 = max(0, cx - r), min(w, cx + r)
    y0, y1 = max(0, cy - r), min(h, cy + r)
    if x1 <= x0 or y1 <= y0:
        return 255.0
    return float(cv2.absdiff(gray_a[y0:y1, x0:x1], gray_b[y0:y1, x0:x1]).mean())


def wait_page_settled(
    get_frame,
    sleep_fn,
    max_wait: float = 0.36,
    poll_interval: float = 0.06,
    settle_threshold: float = 2.0,
    initial_frame=None,
):
    """Wait briefly until consecutive frames settle before dispatching a UI click."""
    prev = initial_frame if isinstance(initial_frame, np.ndarray) else get_frame()
    if not isinstance(prev, np.ndarray):
        return None
    elapsed = 0.0
    while elapsed < max_wait:
        wait = min(poll_interval, max_wait - elapsed)
        sleep_fn(wait)
        elapsed += wait
        curr = get_frame()
        if not isinstance(curr, np.ndarray):
            return prev
        full_diff, _ = frame_diff_score(prev, curr)
        if full_diff < settle_threshold:
            return curr
        prev = curr
    return prev


def should_guard_click(x, y, key, after_sleep, move=True, down_time=0.02) -> bool:
    """Guard only positioned UI left-clicks with an expected post-click transition pause."""
    if not (isinstance(x, (int, np.integer)) and isinstance(y, (int, np.integer))):
        return False
    if isinstance(x, bool) or isinstance(y, bool):
        return False
    if int(x) < 0 or int(y) < 0:
        return False
    if str(key).lower() != 'left':
        return False
    try:
        if not move and float(down_time or 0.0) <= 0.02:
            return False
        return float(after_sleep or 0.0) >= 0.2
    except (TypeError, ValueError):
        return False


def _safe_get_frame(get_frame):
    try:
        return get_frame()
    except TaskDisabledException:
        raise
    except Exception:
        return None


def install_macos_click_guard() -> None:
    """Idempotently wrap ``BaseTask.click`` on macOS to verify page settle and post-click change."""
    global _INSTALLED
    if _INSTALLED:
        return
    import ok.task.task as ok_task

    BT = ok_task.BaseTask
    if getattr(BT.click, '_macos_click_guard', False):
        _INSTALLED = True
        return
    orig_click = BT.click

    def mac_guarded_click(self, x=-1, y=-1, move_back=False, name=None, interval=-1, move=True,
                          down_time=0.02, after_sleep=0, key='left', hcenter=False, vcenter=False):
        if not should_guard_click(x, y, key, after_sleep, move=move, down_time=down_time):
            return orig_click(
                self, x=x, y=y, move_back=move_back, name=name, interval=interval,
                move=move, down_time=down_time, after_sleep=after_sleep, key=key,
                hcenter=hcenter, vcenter=vcenter,
            )

        if interval and float(interval) > 0.0:
            last_ct = getattr(self, 'last_click_time', None)
            if isinstance(last_ct, (int, float)) and not isinstance(last_ct, bool):
                if time.time() - float(last_ct) < float(interval):
                    return orig_click(
                        self, x=x, y=y, move_back=move_back, name=name, interval=interval,
                        move=move, down_time=down_time, after_sleep=after_sleep, key=key,
                        hcenter=hcenter, vcenter=vcenter,
                    )

        executor = getattr(self, 'executor', None)
        method = getattr(executor, 'method', None)
        get_frame = getattr(method, 'get_frame', None)
        if not callable(get_frame):
            return orig_click(
                self, x=x, y=y, move_back=move_back, name=name, interval=interval,
                move=move, down_time=down_time, after_sleep=after_sleep, key=key,
                hcenter=hcenter, vcenter=vcenter,
            )

        first = _safe_get_frame(get_frame)
        if not isinstance(first, np.ndarray):
            return orig_click(
                self, x=x, y=y, move_back=move_back, name=name, interval=interval,
                move=move, down_time=down_time, after_sleep=after_sleep, key=key,
                hcenter=hcenter, vcenter=vcenter,
            )

        before_frame = wait_page_settled(
            lambda: _safe_get_frame(get_frame),
            self.sleep,
            max_wait=0.36,
            poll_interval=0.06,
            settle_threshold=2.0,
            initial_frame=first,
        )
        if not isinstance(before_frame, np.ndarray):
            before_frame = first

        interaction = getattr(executor, 'interaction', None)
        hover_move = getattr(interaction, 'move', None)
        baseline_frame = before_frame
        click_move = move
        click_down_time = down_time
        if callable(hover_move) and (move or float(down_time or 0.0) >= 0.05):
            try:
                hover_move(int(x), int(y))
                self.sleep(0.05)
                hover_frame = _safe_get_frame(get_frame)
                if isinstance(hover_frame, np.ndarray):
                    baseline_frame = hover_frame
                    click_move = False
                    click_down_time = max(0.05, float(down_time or 0.0))
            except TaskDisabledException:
                raise
            except Exception:
                pass

        ok_clicked = orig_click(
            self, x=x, y=y, move_back=move_back, name=name, interval=interval,
            move=click_move, down_time=click_down_time, after_sleep=0, key=key,
            hcenter=hcenter, vcenter=vcenter,
        )
        if not ok_clicked:
            return False

        total_sleep = float(after_sleep)
        probe_wait = min(0.45, total_sleep)
        self.sleep(probe_wait)
        after_frame = _safe_get_frame(get_frame)
        remaining = max(0.0, total_sleep - probe_wait)

        if isinstance(after_frame, np.ndarray):
            click_pt = (int(x), int(y))
            full_diff, local_diff = frame_diff_score(baseline_frame, after_frame, click_xy=click_pt)
            inner_diff = inner_diff_score(baseline_frame, after_frame, click_xy=click_pt)
            no_change = (
                (full_diff < 1.2 and local_diff < 2.5 and inner_diff < 2.5)
                or (full_diff < 2.5 and local_diff < 1.0 and inner_diff < 1.5)
            )
            if no_change:
                logger.info(
                    f'macOS click guard: no change after click ({int(x)}, {int(y)}) name={name!r} '
                    f'(full={full_diff:.2f}, local={local_diff:.2f}, inner={inner_diff:.2f}), retrying once'
                )
                clickable = getattr(interaction, 'clickable', None)
                if callable(clickable):
                    try:
                        clickable()
                    except Exception:
                        pass
                orig_click(
                    self, x=x, y=y, move_back=move_back, name=name, interval=-1,
                    move=True, down_time=max(0.07, float(down_time)), after_sleep=0, key=key,
                    hcenter=hcenter, vcenter=vcenter,
                )
                retry_wait = max(remaining, min(0.35, total_sleep))
                if retry_wait > 0:
                    self.sleep(retry_wait)
            elif remaining > 0:
                self.sleep(remaining)
        elif remaining > 0:
            self.sleep(remaining)

        if executor is not None and callable(getattr(executor, 'reset_scene', None)):
            executor.reset_scene()
        return True

    mac_guarded_click._macos_click_guard = True
    BT.click = mac_guarded_click
    _INSTALLED = True
