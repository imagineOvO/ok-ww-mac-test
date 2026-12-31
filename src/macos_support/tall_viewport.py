"""macOS-only tall-viewport (e.g. 2560x1607 / 16:10) box_of_screen vertical-span patch."""

from ok import Box

_INSTALLED = False


def tall_viewport_scale(width, height, supported_ratio) -> float | None:
    """Return ``width / (supported_ratio * height)`` when viewport is taller than ``supported_ratio``."""
    try:
        w = float(width or 0.0)
        h = float(height or 0.0)
        ratio = float(supported_ratio or 0.0)
    except (TypeError, ValueError):
        return None
    if w <= 0.0 or h <= 0.0 or ratio <= 0.0:
        return None
    actual = w / h
    if abs(actual - ratio) <= 0.01 or actual >= ratio:
        return None
    return w / (ratio * h)


def adjust_tall_span_box(box, y, to_y, height_arg, vcenter, screen_width, screen_height, supported_ratio):
    """Extend vertical-span boxes crossing ``y = 0.5`` to their bottom-anchored edge on tall screens."""
    if box is None or vcenter or float(height_arg or 0.0) != 0.0:
        return box
    try:
        y1 = float(y)
        y2 = float(to_y)
    except (TypeError, ValueError):
        return box
    if not (y1 <= 0.5 < y2):
        return box
    scale = tall_viewport_scale(screen_width, screen_height, supported_ratio)
    if scale is None:
        return box
    sh = int(screen_height)
    bottom_y = min(sh, sh - round((1.0 - y2) * float(sh) * scale))
    if bottom_y > box.y + box.height:
        return Box(box.x, box.y, box.width, bottom_y - box.y, name=box.name, confidence=box.confidence)
    return box


def install_macos_tall_viewport_patches() -> None:
    """Idempotently patch ``BaseTask.box_of_screen`` so vertical-span boxes do not clip on tall screens."""
    global _INSTALLED
    if _INSTALLED:
        return
    import ok.task.task as ok_task

    BT = ok_task.BaseTask
    if getattr(BT.box_of_screen, '_macos_tall_viewport', False):
        _INSTALLED = True
        return
    orig_box_of_screen = BT.box_of_screen

    def mac_box_of_screen(self, x, y, to_x=1.0, to_y=1.0, width=0.0, height=0.0, name=None,
                          hcenter=False, vcenter=False, confidence=1.0):
        box = orig_box_of_screen(
            self, x, y, to_x=to_x, to_y=to_y, width=width, height=height,
            name=name, hcenter=hcenter, vcenter=vcenter, confidence=confidence,
        )
        executor = getattr(self, 'executor', None)
        dm = getattr(executor, 'device_manager', None)
        supported_ratio = getattr(dm, 'supported_ratio', None)
        return adjust_tall_span_box(
            box, y, to_y, height, vcenter,
            getattr(self, 'screen_width', getattr(self, 'width', 0)),
            getattr(self, 'screen_height', getattr(self, 'height', 0)),
            supported_ratio,
        )

    mac_box_of_screen._macos_tall_viewport = True
    BT.box_of_screen = mac_box_of_screen
    _INSTALLED = True
