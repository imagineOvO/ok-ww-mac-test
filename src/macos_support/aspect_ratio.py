"""macOS screen aspect ratio configuration and resolution/window geometry helpers."""

from ok.util.logger import Logger

logger = Logger.get_logger(__name__)

ASPECT_RATIO_AUTO = 'Auto'
ASPECT_RATIO_16_10 = '16:10'
ASPECT_RATIO_16_9 = '16:9'
ASPECT_RATIO_OPTIONS = (ASPECT_RATIO_AUTO, ASPECT_RATIO_16_10, ASPECT_RATIO_16_9)

RATIO_16_9 = 16.0 / 9.0
RATIO_16_10 = 16.0 / 10.0

# Covers notched and windowed MacBook displays:
#   1280x832 = 1.5385, 2560x1664 = 1.5385, 3024x1964 = 1.5397,
#   2880x1864 = 1.5451, 3456x2234 = 1.5470, 2940x1846 = 1.5926,
#   2560x1607 = 1.5930, 1280x800 = 1.6000.
MACBOOK_16_10_MIN_RATIO = 1.52
MACBOOK_16_10_MAX_RATIO = 1.65

# Covers standard 16:9 displays (1280x720, 1600x900, 1920x1080, 2560x1440, 3840x2160).
RATIO_16_9_TOLERANCE = 0.02

AUTO_16_10_THRESHOLD = 1.68


def normalize_aspect_ratio_setting(value) -> str:
    """Normalize a configured aspect ratio setting to Auto, 16:10, or 16:9."""
    if value is None:
        return ASPECT_RATIO_AUTO
    text = str(value).strip()
    if text in (ASPECT_RATIO_16_10, '16x10'):
        return ASPECT_RATIO_16_10
    if text in (ASPECT_RATIO_16_9, '16x9'):
        return ASPECT_RATIO_16_9
    if text.casefold() == ASPECT_RATIO_AUTO.casefold():
        return ASPECT_RATIO_AUTO
    return ASPECT_RATIO_AUTO


def get_configured_aspect_ratio(global_config=None) -> str:
    """Read the user's Screen Aspect Ratio choice from macOS Config."""
    cfg_obj = global_config
    if cfg_obj is None:
        try:
            from ok import og
            cfg_obj = getattr(og, 'global_config', None)
        except Exception:
            cfg_obj = None
    if cfg_obj is None:
        return ASPECT_RATIO_AUTO
    try:
        mac_cfg = cfg_obj.get_config('macOS Config')
        if mac_cfg:
            return normalize_aspect_ratio_setting(mac_cfg.get('Screen Aspect Ratio'))
    except Exception as error:
        logger.debug(f'Could not read macOS Config Screen Aspect Ratio: {error}')
    return ASPECT_RATIO_AUTO


def resolve_effective_aspect_ratio(width, height, configured=None, global_config=None) -> str:
    """Return '16:10' or '16:9' for the active configuration and frame size."""
    setting = normalize_aspect_ratio_setting(
        configured if configured is not None else get_configured_aspect_ratio(global_config)
    )
    if setting in (ASPECT_RATIO_16_10, ASPECT_RATIO_16_9):
        return setting
    if width and height and float(height) > 0:
        return ASPECT_RATIO_16_10 if (float(width) / float(height)) <= AUTO_16_10_THRESHOLD else ASPECT_RATIO_16_9
    return ASPECT_RATIO_16_10


def is_16_10_ratio(width, height) -> bool:
    """True when (width, height) matches a MacBook ~16:10 aspect ratio."""
    if not width or not height or width <= 0 or height <= 0:
        return False
    ratio = float(width) / float(height)
    return MACBOOK_16_10_MIN_RATIO <= ratio <= MACBOOK_16_10_MAX_RATIO


def is_16_9_ratio(width, height) -> bool:
    """True when (width, height) matches a standard 16:9 aspect ratio."""
    if not width or not height or width <= 0 or height <= 0:
        return False
    ratio = float(width) / float(height)
    return abs(ratio - RATIO_16_9) <= RATIO_16_9_TOLERANCE * RATIO_16_9


def is_supported_macos_resolution(
    width,
    height,
    configured=None,
    min_size=(1280, 720),
    global_config=None,
) -> tuple[bool, str]:
    """Validate frame dimensions against the configured macOS aspect ratio profile.

    Returns ``(supported, expected_ratio_label)``.
    """
    setting = normalize_aspect_ratio_setting(
        configured if configured is not None else get_configured_aspect_ratio(global_config)
    )
    if setting == ASPECT_RATIO_16_10:
        expected_label = ASPECT_RATIO_16_10
    elif setting == ASPECT_RATIO_16_9:
        expected_label = ASPECT_RATIO_16_9
    else:
        expected_label = f'{ASPECT_RATIO_16_10} / {ASPECT_RATIO_16_9}'

    if not width or not height or width <= 0 or height <= 0:
        return False, expected_label

    if setting == ASPECT_RATIO_16_10:
        ratio_ok = is_16_10_ratio(width, height)
    elif setting == ASPECT_RATIO_16_9:
        ratio_ok = is_16_9_ratio(width, height)
    else:
        ratio_ok = is_16_10_ratio(width, height) or is_16_9_ratio(width, height)

    if not ratio_ok:
        return False, expected_label

    if min_size is not None and (width < min_size[0] or height < min_size[1]):
        return False, expected_label

    return True, expected_label


def candidate_height_ratios(configured=None, global_config=None) -> tuple[float, ...]:
    """Return preferred ``height / width`` ratios for stripping windowed title bars."""
    setting = normalize_aspect_ratio_setting(
        configured if configured is not None else get_configured_aspect_ratio(global_config)
    )
    if setting == ASPECT_RATIO_16_9:
        return (9.0 / 16.0, 10.0 / 16.0)
    return (10.0 / 16.0, 9.0 / 16.0)
