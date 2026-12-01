"""Обёртка над Win32 API: DPI awareness, активное окно и его границы."""

from __future__ import annotations

import ctypes
import logging
from ctypes import wintypes
from typing import Optional, Tuple

LOGGER = logging.getLogger(__name__)

DWMWA_EXTENDED_FRAME_BOUNDS = 9

#: (left, top, right, bottom) в физических пикселях экрана
Rect = Tuple[int, int, int, int]


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


try:  # на не-Windows ctypes.windll отсутствует
    _user32 = ctypes.windll.user32
    _dwmapi = ctypes.windll.dwmapi
except AttributeError:  # pragma: no cover - приложение рассчитано на Windows
    _user32 = None
    _dwmapi = None


def _setup_prototypes() -> None:
    """Явно задаём типы, иначе на 64-битной системе HWND может обрезаться до int."""
    if _user32 is None:
        return
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL
    if _dwmapi is not None:
        _dwmapi.DwmGetWindowAttribute.argtypes = [
            wintypes.HWND,
            wintypes.DWORD,
            ctypes.c_void_p,
            wintypes.DWORD,
        ]
        _dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long


_setup_prototypes()


def enable_dpi_awareness() -> None:
    """Включает per-monitor DPI awareness.

    Без этого tkinter работает в логических пикселях, а mss — в физических,
    из-за чего снимок области «съезжает» при масштабировании 125–200 %.
    """
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:  # noqa: BLE001 - Windows 7 / уже установлено
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:  # noqa: BLE001
        LOGGER.debug("Не удалось включить DPI awareness", exc_info=True)


def get_foreground_window() -> int:
    """HWND активного окна (0, если определить не удалось)."""
    if _user32 is None:
        return 0
    return int(_user32.GetForegroundWindow() or 0)


def is_window_valid(hwnd: int) -> bool:
    return bool(_user32 is not None and hwnd and _user32.IsWindow(hwnd))


def is_window_minimized(hwnd: int) -> bool:
    return bool(_user32 is not None and hwnd and _user32.IsIconic(hwnd))


def get_window_title(hwnd: int) -> str:
    if _user32 is None or not hwnd:
        return ""
    length = _user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buffer = ctypes.create_unicode_buffer(length + 1)
    _user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


def get_window_rect(hwnd: int) -> Optional[Rect]:
    """Границы окна без невидимых теней DWM.

    Сначала пробуем ``DwmGetWindowAttribute(DWMWA_EXTENDED_FRAME_BOUNDS)``,
    при неудаче — классический ``GetWindowRect``.
    """
    if _user32 is None or not hwnd:
        return None

    rect = _RECT()
    hr = -1
    if _dwmapi is not None:
        try:
            hr = _dwmapi.DwmGetWindowAttribute(
                hwnd,
                DWMWA_EXTENDED_FRAME_BOUNDS,
                ctypes.byref(rect),
                ctypes.sizeof(rect),
            )
        except Exception:  # noqa: BLE001
            hr = -1

    if hr != 0:
        rect = _RECT()
        if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None

    if rect.right <= rect.left or rect.bottom <= rect.top:
        return None

    return rect.left, rect.top, rect.right, rect.bottom
