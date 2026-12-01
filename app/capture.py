"""Захват экрана, активного окна и произвольной области (через mss)."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional, Tuple

import mss
from PIL import Image

from . import win32util

LOGGER = logging.getLogger(__name__)

#: В mss 10+ класс называется MSS, в 9.x — mss (с DeprecationWarning).
_MSS = getattr(mss, "MSS", mss.mss)

#: (left, top, width, height) в физических пикселях
Box = Tuple[int, int, int, int]


@dataclass(frozen=True)
class CaptureResult:
    """Результат захвата: картинка + человекочитаемое описание."""

    image: Image.Image
    description: str


class ScreenCapturer:
    """Создаёт новый экземпляр mss на каждый вызов (mss не потокобезопасен)."""

    def virtual_screen(self) -> Box:
        """Границы объединённого рабочего пространства всех мониторов."""
        with _MSS() as sct:
            monitor = sct.monitors[0]
            return (
                int(monitor["left"]),
                int(monitor["top"]),
                int(monitor["width"]),
                int(monitor["height"]),
            )

    def capture_full(self) -> CaptureResult:
        """Снимок всего виртуального экрана (все мониторы)."""
        left, top, width, height = self.virtual_screen()
        return CaptureResult(self._grab(left, top, width, height), "весь экран")

    def capture_region(self, box: Box) -> CaptureResult:
        """Снимок прямоугольной области, координаты — абсолютные, экранные."""
        left, top, width, height = box
        if width < 2 or height < 2:
            raise ValueError("Область слишком мала для снимка")
        image = self._grab(left, top, width, height)
        return CaptureResult(image, f"область {width}×{height}")

    def capture_window(self, hwnd: Optional[int] = None) -> CaptureResult:
        """Снимок активного (или указанного) окна.

        Границы окна обрезаются по виртуальному экрану, чтобы mss не падал
        на окнах, частично выходящих за пределы мониторов.
        """
        hwnd = hwnd or win32util.get_foreground_window()
        if not hwnd or not win32util.is_window_valid(hwnd):
            raise RuntimeError("Не удалось определить активное окно")
        if win32util.is_window_minimized(hwnd):
            raise RuntimeError("Активное окно свёрнуто — разверните его и повторите")

        rect = win32util.get_window_rect(hwnd)
        if rect is None:
            raise RuntimeError("Не удалось получить размеры окна")
        left, top, right, bottom = rect

        vleft, vtop, vwidth, vheight = self.virtual_screen()
        left = max(left, vleft)
        top = max(top, vtop)
        right = min(right, vleft + vwidth)
        bottom = min(bottom, vtop + vheight)

        if right - left < 2 or bottom - top < 2:
            raise RuntimeError("Окно находится за пределами экрана")

        title = win32util.get_window_title(hwnd) or "без названия"
        image = self._grab(left, top, right - left, bottom - top)
        return CaptureResult(image, f"окно «{title[:60]}»")

    @staticmethod
    def _grab(left: int, top: int, width: int, height: int) -> Image.Image:
        """Забирает пиксели экрана и превращает их в PIL-изображение."""
        with _MSS() as sct:
            raw = sct.grab({"left": left, "top": top, "width": width, "height": height})
            return Image.frombytes("RGB", raw.size, raw.rgb)
