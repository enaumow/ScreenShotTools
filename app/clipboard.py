"""Копирование изображения в буфер обмена Windows.

Буфер заполняется форматом ``CF_DIB`` (24 бита, строки снизу вверх) — его
понимают проводник, Word, Paint, Telegram, Chrome и другие программы.
"""

from __future__ import annotations

import ctypes
import logging
import os
import struct
import time
from typing import Optional

from PIL import Image

LOGGER = logging.getLogger(__name__)

CF_DIB = 8
GMEM_MOVEABLE = 0x0002
#: Сколько раз пробуем открыть буфер, если его держит другая программа
OPEN_ATTEMPTS = 5
OPEN_RETRY_DELAY = 0.06

_IS_WINDOWS = os.name == "nt"

#: Кэш Win32-функций: (user32, kernel32)
_API: Optional[object] = None


def dib_bytes(image: Image.Image) -> bytes:
    """Готовит содержимое ``CF_DIB``: BITMAPINFOHEADER + пиксели BGR.

    Строки идут снизу вверх (как того требует формат), каждая строка
    выровнена по 4 байта.
    """
    rgb = image.convert("RGB")
    width, height = rgb.size
    stride = (width * 3 + 3) // 4 * 4

    header = struct.pack(
        "<IiiHHIIiiII",
        40,  # biSize — размер BITMAPINFOHEADER
        width,  # biWidth
        height,  # biHeight (положительная — снизу вверх)
        1,  # biPlanes
        24,  # biBitCount
        0,  # biCompression = BI_RGB
        stride * height,  # biSizeImage
        2835,  # biXPelsPerMeter (~72 dpi)
        2835,  # biYPelsPerMeter
        0,  # biClrUsed
        0,  # biClrImportant
    )

    raw = rgb.tobytes()
    padding = b"\x00" * (stride - width * 3)
    line_size = width * 3
    rows = []
    for y in range(height - 1, -1, -1):
        line = raw[y * line_size : (y + 1) * line_size]
        bgr = bytearray(line_size)
        bgr[0::3] = line[2::3]  # B
        bgr[1::3] = line[1::3]  # G
        bgr[2::3] = line[0::3]  # R
        rows.append(bytes(bgr) + padding)
    return header + b"".join(rows)


def _api() -> Optional["tuple[ctypes.WinDLL, ctypes.WinDLL]"]:  # type: ignore[name-defined]
    """Готовит прототипы Win32-функций (один раз за процесс)."""
    global _API
    if not _IS_WINDOWS:
        return None
    if _API is not None:
        return _API

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_bool
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = ctypes.c_bool
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = ctypes.c_bool

    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_bool
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p

    _API = (user32, kernel32)
    return _API

def copy_image(image: Image.Image) -> bool:
    """Кладёт изображение в буфер обмена.

    :return: ``True``, если буфер обновлён.
    :raises OSError: если буфер занят другой программой или Windows недоступна.
    """
    api = _api()
    if api is None:  # pragma: no cover - приложение рассчитано на Windows
        raise OSError("Буфер обмена доступен только в Windows")
    user32, kernel32 = api

    payload = dib_bytes(image)

    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(payload))
    if not handle:
        raise OSError("Не удалось выделить память для буфера обмена")
    pointer = kernel32.GlobalLock(handle)
    if not pointer:
        kernel32.GlobalFree(handle)
        raise OSError("Не удалось заблокировать память буфера обмена")
    try:
        ctypes.memmove(pointer, payload, len(payload))
    finally:
        kernel32.GlobalUnlock(handle)

    opened = False
    for attempt in range(OPEN_ATTEMPTS):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(OPEN_RETRY_DELAY * (attempt + 1))
    if not opened:
        kernel32.GlobalFree(handle)
        raise OSError("Буфер обмена занят другой программой")

    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_DIB, handle):
            raise OSError("Не удалось поместить изображение в буфер обмена")
        handle = None  # владение перешло к системному буферу
    finally:
        user32.CloseClipboard()
        if handle:
            kernel32.GlobalFree(handle)

    LOGGER.info("Снимок %s×%s скопирован в буфер обмена", *image.size)
    return True

