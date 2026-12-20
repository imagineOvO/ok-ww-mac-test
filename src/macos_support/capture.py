"""macOS screen capture backends (ScreenCaptureKit & CGWindow) for ok-script."""

import ctypes
import threading
import time

import CoreMedia
import numpy as np
import objc
import Quartz
import ScreenCaptureKit
from Foundation import NSObject

from ok.device.capture_methods.base import BaseWindowsCaptureMethod
from ok.util.logger import Logger

logger = Logger.get_logger(__name__)

MAX_CAPTURE_WIDTH = 2560
SCK_CONTENT_TIMEOUT = 3.0


def _create_gcd_serial_queue(label: bytes = b'com.okww.sck'):
    try:
        lib = ctypes.cdll.LoadLibrary('/usr/lib/libSystem.B.dylib')
        lib.dispatch_queue_create.argtypes = [ctypes.c_char_p, ctypes.c_void_p]
        lib.dispatch_queue_create.restype = ctypes.c_void_p
        ptr = lib.dispatch_queue_create(label, None)
        if ptr:
            return objc.objc_object(c_void_p=ptr)
    except Exception as error:
        logger.debug(f'Failed to create GCD queue {label!r}: {error}')
    return None


def _title_bar_ratio(hwnd_window) -> float:
    if hwnd_window is None:
        return 0.0
    win_h = getattr(hwnd_window, 'window_height', 0) or 0
    title_pt = getattr(hwnd_window, 'title_bar_pt', 0) or 0
    if win_h <= 0 or title_pt <= 0:
        return 0.0
    return max(0.0, min(0.25, float(title_pt) / float(win_h)))


def _crop_title_bar(frame: np.ndarray, title_bar_ratio: float) -> np.ndarray:
    if frame is None or title_bar_ratio <= 0.0:
        return frame
    crop_rows = int(round(frame.shape[0] * title_bar_ratio))
    if 0 < crop_rows < frame.shape[0] - 10:
        return np.ascontiguousarray(frame[crop_rows:])
    return frame


def detect_title_bar_px(frame: np.ndarray, scaling: float = 1.0) -> int:
    """Detect a macOS window title-bar band at the top of a captured frame."""
    if frame is None or frame.ndim != 3 or frame.shape[0] < 100 or frame.shape[1] < 100:
        return 0
    scale = max(1.0, float(scaling or 1.0))
    h, w = frame.shape[:2]
    min_row = max(2, int(round(20 * scale)))
    max_row = min(h - 10, int(round(44 * scale)))
    if max_row <= min_row:
        return 0

    x0 = int(w * 0.25)
    x1 = max(x0 + 1, int(w * 0.95))
    strip = frame[:max_row + 2, x0:x1].astype(np.float32)
    gray = strip[:, :, 0] * 0.114 + strip[:, :, 1] * 0.587 + strip[:, :, 2] * 0.299
    row_stds = gray.std(axis=1)
    diffs = np.abs(np.diff(gray, axis=0)).mean(axis=1)
    if diffs.shape[0] < max_row:
        return 0

    window_diffs = diffs[min_row - 1:max_row]
    if window_diffs.size == 0:
        return 0
    k = min_row + int(np.argmax(window_diffs))
    if float(diffs[k - 1]) < 20.0:
        return 0

    start = min(max(0, int(round(6 * scale))), max(0, k - 3))
    end = max(start + 1, k - 2)
    band_std = float(row_stds[start:end].mean())
    band_diff = float(diffs[start:end - 1].mean()) if end - start > 1 else 0.0
    if band_std < 12.0 and band_diff < 6.0:
        return k
    return 0


def _crop_frame_for_window(frame: np.ndarray, hwnd_window) -> np.ndarray:
    if frame is None:
        return None
    ratio = _title_bar_ratio(hwnd_window)
    if ratio > 0.0:
        return _crop_title_bar(frame, ratio)
    if hwnd_window is not None and not getattr(hwnd_window, 'is_fullscreen', False):
        scaling = float(getattr(hwnd_window, 'scaling', 1.0) or 1.0)
        win_w = float(getattr(hwnd_window, 'window_width', 0.0) or 0.0)
        if win_w > 0.0 and frame.shape[1] > 0:
            effective_scale = float(frame.shape[1]) / win_w
        else:
            effective_scale = scaling
        crop_px = detect_title_bar_px(frame, effective_scale)
        if 0 < crop_px < frame.shape[0] - 10:
            report_pt = getattr(hwnd_window, 'report_title_bar_pt', None)
            if callable(report_pt) and effective_scale > 0.0:
                report_pt(crop_px / effective_scale)
            return np.ascontiguousarray(frame[crop_px:])
    return frame


def cgimage_to_srgb_bgr(cg_image, max_width: int = MAX_CAPTURE_WIDTH, title_bar_ratio: float = 0.0):
    """Render a ``CGImage`` into an sRGB BGR ``ndarray``, optionally scaling and cropping the title bar."""
    if cg_image is None:
        return None
    src_w = int(Quartz.CGImageGetWidth(cg_image))
    src_h = int(Quartz.CGImageGetHeight(cg_image))
    if src_w <= 10 or src_h <= 10:
        return None

    out_w, out_h = src_w, src_h
    if max_width and src_w > max_width:
        scale = float(max_width) / float(src_w)
        out_w = int(round(src_w * scale))
        out_h = max(1, int(round(src_h * scale)))

    bytes_per_row = out_w * 4
    buf = bytearray(bytes_per_row * out_h)
    color_space = Quartz.CGColorSpaceCreateWithName(Quartz.kCGColorSpaceSRGB)
    bitmap_info = Quartz.kCGImageAlphaPremultipliedFirst | Quartz.kCGBitmapByteOrder32Little
    ctx = Quartz.CGBitmapContextCreate(buf, out_w, out_h, 8, bytes_per_row, color_space, bitmap_info)
    if ctx is None:
        return None
    Quartz.CGContextSetInterpolationQuality(ctx, Quartz.kCGInterpolationMedium)
    Quartz.CGContextDrawImage(ctx, Quartz.CGRectMake(0, 0, out_w, out_h), cg_image)

    arr = np.frombuffer(buf, dtype=np.uint8).reshape(out_h, out_w, 4)
    bgr = np.ascontiguousarray(arr[:, :, :3])
    return _crop_title_bar(bgr, title_bar_ratio)


class MacCGWindowCaptureMethod(BaseWindowsCaptureMethod):
    """Fallback macOS capture via ``CGWindowListCreateImage`` in sRGB BGR."""

    name = "CGWindow"
    description = "macOS Quartz window capture (sRGB BGR, foreground or background)"

    def do_get_frame(self):
        if self._hwnd_window is None or not self._hwnd_window.hwnd:
            return None
        hwnd = int(self._hwnd_window.hwnd)
        cg_image = Quartz.CGWindowListCreateImage(
            Quartz.CGRectNull,
            Quartz.kCGWindowListOptionIncludingWindow,
            hwnd,
            Quartz.kCGWindowImageBoundsIgnoreFraming,
        )
        if cg_image is None:
            return None
        bgr = cgimage_to_srgb_bgr(
            cg_image,
            max_width=MAX_CAPTURE_WIDTH,
            title_bar_ratio=0.0,
        )
        return _crop_frame_for_window(bgr, self._hwnd_window)


try:
    _SCStreamOutputProtocol = objc.protocolNamed('SCStreamOutput')
except objc.error:
    _SCStreamOutputProtocol = None


class _SCKStreamDelegate(NSObject, protocols=[_SCStreamOutputProtocol] if _SCStreamOutputProtocol else []):
    def initWithOwner_(self, owner):
        self = objc.super(_SCKStreamDelegate, self).init()
        if self is None:
            return None
        self._owner = owner
        return self

    def stream_didOutputSampleBuffer_ofType_(self, stream, sample_buffer, output_type):
        if output_type != ScreenCaptureKit.SCStreamOutputTypeScreen:
            return
        owner = self._owner
        if owner is not None:
            owner._on_sample_buffer(sample_buffer)

    def stream_didStopWithError_(self, stream, error):
        owner = self._owner
        if owner is not None:
            owner._on_stream_stopped(stream, error)


class MacSCKCaptureMethod(BaseWindowsCaptureMethod):
    """Primary macOS capture using Apple's ScreenCaptureKit (cursor hidden)."""

    name = "SCK"
    description = "macOS ScreenCaptureKit window stream (hides cursor, sRGB BGR)"

    def __init__(self, hwnd_window):
        super().__init__(hwnd_window)
        self._lock = threading.Lock()
        self._stream = None
        self._delegate = None
        self._dispatch_queue = _create_gcd_serial_queue()
        self._sc_window = None
        self._sc_config = None
        self._sc_filter = None
        self._stream_hwnd = 0
        self._stream_size = (0, 0)
        self._latest_frame = None
        self._failed = False
        self._fallback = MacCGWindowCaptureMethod(hwnd_window)

    def _on_sample_buffer(self, sample_buffer):
        pixel_buffer = CoreMedia.CMSampleBufferGetImageBuffer(sample_buffer)
        if pixel_buffer is None:
            return
        flags = Quartz.kCVPixelBufferLock_ReadOnly
        if Quartz.CVPixelBufferLockBaseAddress(pixel_buffer, flags) != 0:
            return
        try:
            width = int(Quartz.CVPixelBufferGetWidth(pixel_buffer))
            height = int(Quartz.CVPixelBufferGetHeight(pixel_buffer))
            bpr = int(Quartz.CVPixelBufferGetBytesPerRow(pixel_buffer))
            if width <= 10 or height <= 10 or bpr < width * 4:
                return
            base = Quartz.CVPixelBufferGetBaseAddress(pixel_buffer)
            if base is None:
                return
            raw = np.frombuffer(base.as_buffer(height * bpr), dtype=np.uint8)
            arr = raw.reshape(height, bpr // 4, 4)[:, :width, :3]
            bgr = np.ascontiguousarray(arr)
            bgr = _crop_frame_for_window(bgr, self._hwnd_window)
            with self._lock:
                self._latest_frame = bgr
        except Exception as error:
            logger.debug(f'SCK frame copy error: {error}')
        finally:
            Quartz.CVPixelBufferUnlockBaseAddress(pixel_buffer, flags)

    def _find_sc_window(self, hwnd: int):
        done = threading.Event()
        holder = {}

        def handler(content, error):
            holder['content'] = content
            holder['error'] = error
            done.set()

        ScreenCaptureKit.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
            True, False, handler
        )
        if not done.wait(timeout=SCK_CONTENT_TIMEOUT):
            return None
        if holder.get('error') is not None or holder.get('content') is None:
            return None
        for win in holder['content'].windows():
            if int(win.windowID()) == int(hwnd):
                return win
        return None

    def _desired_stream_dimensions(self, sc_window):
        hwnd_win = self._hwnd_window
        scaling = float(getattr(hwnd_win, 'scaling', 1.0) or 1.0)
        rect = sc_window.frame()
        raw_w = int(round(rect.size.width * scaling))
        raw_h = int(round(rect.size.height * scaling))
        if raw_w <= 0 or raw_h <= 0:
            from src.macos_support.aspect_ratio import get_configured_aspect_ratio
            return (1280, 720) if get_configured_aspect_ratio() == '16:9' else (1280, 800)
        if raw_w > MAX_CAPTURE_WIDTH:
            ratio = float(MAX_CAPTURE_WIDTH) / float(raw_w)
            return MAX_CAPTURE_WIDTH, max(1, int(round(raw_h * ratio)))
        return raw_w, raw_h

    def _build_stream_config(self, sc_window):
        width, height = self._desired_stream_dimensions(sc_window)
        config = ScreenCaptureKit.SCStreamConfiguration.alloc().init()
        config.setWidth_(width)
        config.setHeight_(height)
        config.setPixelFormat_(Quartz.kCVPixelFormatType_32BGRA)
        config.setShowsCursor_(False)
        config.setColorSpaceName_(Quartz.kCGColorSpaceSRGB)
        config.setMinimumFrameInterval_(CoreMedia.CMTimeMake(1, 30))
        if hasattr(config, 'setIgnoreShadowsSingleWindow_'):
            config.setIgnoreShadowsSingleWindow_(True)
        if hasattr(config, 'setScalesToFit_'):
            config.setScalesToFit_(True)
        return config, width, height

    def _on_stream_stopped(self, stream, error):
        if error is not None:
            logger.warning(f'SCStream stopped with error: {error}')
        if self._stream is stream:
            self._stream = None
            self._delegate = None
            self._sc_filter = None
            self._sc_config = None
            self._stream_hwnd = 0
            self._stream_size = (0, 0)
            with self._lock:
                self._latest_frame = None

    def _ensure_stream(self):
        if self._hwnd_window is None or not self._hwnd_window.hwnd:
            return False
        hwnd = int(self._hwnd_window.hwnd)
        cur_size = (int(self._hwnd_window.window_width), int(self._hwnd_window.window_height))
        if self._stream is not None and self._stream_hwnd == hwnd:
            if cur_size[0] < 400 or cur_size[1] < 250 or self._stream_size == cur_size:
                return True

        self._stop_stream()
        self._failed = False
        try:
            sc_window = self._find_sc_window(hwnd)
            if sc_window is None:
                return False
            config, width, height = self._build_stream_config(sc_window)
            content_filter = ScreenCaptureKit.SCContentFilter.alloc().initWithDesktopIndependentWindow_(sc_window)
            self._sc_window = sc_window
            self._sc_config = config
            self._sc_filter = content_filter

            delegate = _SCKStreamDelegate.alloc().initWithOwner_(self)
            stream = ScreenCaptureKit.SCStream.alloc().initWithFilter_configuration_delegate_(
                content_filter, config, delegate
            )
            if self._dispatch_queue is None:
                self._dispatch_queue = _create_gcd_serial_queue()
            ok_add, add_err = stream.addStreamOutput_type_sampleHandlerQueue_error_(
                delegate, ScreenCaptureKit.SCStreamOutputTypeScreen, self._dispatch_queue, None
            )
            if not ok_add:
                logger.warning(f'SCK addStreamOutput failed: {add_err}')
                return False

            started = threading.Event()
            start_holder = {}

            def on_start(error):
                start_holder['error'] = error
                started.set()

            stream.startCaptureWithCompletionHandler_(on_start)
            if not started.wait(timeout=SCK_CONTENT_TIMEOUT) or start_holder.get('error') is not None:
                logger.warning(f'SCK startCapture failed: {start_holder.get("error")}')
                return False

            self._stream = stream
            self._delegate = delegate
            self._stream_hwnd = hwnd
            self._stream_size = cur_size
            self._failed = False
            logger.info(f'SCK capture stream started for hwnd={hwnd} ({width}x{height})')
            return True
        except Exception as error:
            logger.warning(f'SCK setup failed, falling back to CGWindow: {error}')
            self._failed = True
            return False

    def _capture_sck_screenshot(self):
        screenshot_mgr = getattr(ScreenCaptureKit, 'SCScreenshotManager', None)
        if screenshot_mgr is None:
            return None
        content_filter = self._sc_filter
        config = self._sc_config
        if content_filter is None or config is None:
            if self._hwnd_window is None or not self._hwnd_window.hwnd:
                return None
            sc_window = self._find_sc_window(int(self._hwnd_window.hwnd))
            if sc_window is None:
                return None
            config, _, _ = self._build_stream_config(sc_window)
            content_filter = ScreenCaptureKit.SCContentFilter.alloc().initWithDesktopIndependentWindow_(sc_window)
            self._sc_window = sc_window
            self._sc_config = config
            self._sc_filter = content_filter

        done = threading.Event()
        holder = {}

        def handler(cg_image, error):
            holder['image'] = cg_image
            holder['error'] = error
            done.set()

        try:
            screenshot_mgr.captureImageWithFilter_configuration_completionHandler_(
                content_filter, config, handler
            )
            if not done.wait(timeout=1.0):
                return None
            if holder.get('error') is not None or holder.get('image') is None:
                return None
            bgr = cgimage_to_srgb_bgr(
                holder['image'],
                max_width=MAX_CAPTURE_WIDTH,
                title_bar_ratio=0.0,
            )
            return _crop_frame_for_window(bgr, self._hwnd_window)
        except Exception as error:
            logger.debug(f'SCScreenshotManager capture failed: {error}')
            return None

    def _stop_stream(self):
        stream = self._stream
        self._stream = None
        self._delegate = None
        self._sc_window = None
        self._sc_config = None
        self._sc_filter = None
        self._stream_hwnd = 0
        self._stream_size = (0, 0)
        with self._lock:
            self._latest_frame = None
        if stream is not None:
            done = threading.Event()
            try:
                stream.stopCaptureWithCompletionHandler_(lambda _err: done.set())
                done.wait(timeout=1.5)
            except Exception:
                pass

    def close(self):
        self._stop_stream()
        if self._fallback is not None:
            self._fallback.close()

    def do_get_frame(self):
        if self._hwnd_window is None or not self._hwnd_window.hwnd:
            return None
        hwnd = int(self._hwnd_window.hwnd)
        self._fallback.hwnd_window = self._hwnd_window
        self._fallback.exit_event = self.exit_event
        if hwnd != self._stream_hwnd:
            self._failed = False

        if not self._failed:
            started = self._ensure_stream()
            if not started and self._stream is None and hasattr(self._hwnd_window, 'do_update_window_size'):
                old_hwnd = hwnd
                self._hwnd_window.do_update_window_size()
                new_hwnd = int(getattr(self._hwnd_window, 'hwnd', 0) or 0)
                if new_hwnd and new_hwnd != old_hwnd:
                    self._failed = False
                    started = self._ensure_stream()
            if started:
                with self._lock:
                    frame = self._latest_frame
                if frame is not None:
                    return frame.copy()

                deadline = time.monotonic() + 0.25
                while True:
                    if time.monotonic() >= deadline or (self.exit_event and self.exit_event.is_set()):
                        break
                    time.sleep(0.01)
                    with self._lock:
                        frame = self._latest_frame
                    if frame is not None:
                        return frame.copy()

        shot = self._capture_sck_screenshot()
        if shot is not None:
            return shot

        return self._fallback.do_get_frame()


def update_macos_capture_method(config, capture_method, hwnd, exit_event=None, selected_method=None):
    method_preferences = list(config.get('capture_method', ['SCK', 'CGWindow']))
    if selected_method and selected_method in method_preferences:
        method_preferences = [selected_method] + [m for m in method_preferences if m != selected_method]

    target_cls = MacSCKCaptureMethod
    for method_name in method_preferences:
        if method_name == 'CGWindow':
            target_cls = MacCGWindowCaptureMethod
            break
        if method_name == 'SCK':
            target_cls = MacSCKCaptureMethod
            break

    if not isinstance(capture_method, target_cls):
        if capture_method is not None:
            capture_method.close()
        capture_method = target_cls(hwnd)
    capture_method.hwnd_window = hwnd
    capture_method.exit_event = exit_event
    return capture_method
