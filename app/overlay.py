"""Полупрозрачный оверлей для выбора прямоугольной области экрана.

Оверлей — окно без рамки (``overrideredirect``) на весь виртуальный экран
(все мониторы) с прозрачностью. Пользователь тянет прямоугольник мышью:

* сразу после отпускания кнопки — снимок (режим по умолчанию);
* если включён ``region_confirm`` — появляется панель «Сделать / Отмена».

Esc (или правая кнопка мыши) — отмена в любой момент.
"""

from __future__ import annotations

import logging
import tkinter as tk
from typing import Callable, Optional, Tuple

LOGGER = logging.getLogger(__name__)

#: (left, top, width, height) в абсолютных координатах экрана
Box = Tuple[int, int, int, int]

HINT_TEXT = "Выделите область мышью  •  Esc / правая кнопка — отмена"
MIN_SIZE = 4  # пикселей, меньше — считаем случайным кликом


class RegionOverlay:
    """Оверлей выделения области. Все методы вызываются из главного потока."""

    def __init__(
        self,
        root: tk.Misc,
        on_done: Callable[[Box], None],
        on_cancel: Callable[[], None],
        *,
        confirm: bool = False,
        virtual_screen: Optional[Box] = None,
    ) -> None:
        self._root = root
        self._on_done = on_done
        self._on_cancel = on_cancel
        self._confirm = confirm

        if virtual_screen:
            self._vleft, self._vtop, self._vwidth, self._vheight = virtual_screen
        else:
            self._vleft, self._vtop = 0, 0
            self._vwidth = int(root.winfo_screenwidth())
            self._vheight = int(root.winfo_screenheight())

        self._window: Optional[tk.Toplevel] = None
        self._toolbar: Optional[tk.Toplevel] = None
        self._canvas: Optional[tk.Canvas] = None
        self._rect_id: Optional[int] = None
        self._size_id: Optional[int] = None
        self._hint_id: Optional[int] = None

        self._start: Optional[Tuple[int, int]] = None
        self._box: Optional[Tuple[int, int, int, int]] = None  # локальные x, y, w, h
        self._finished = False

    # ------------------------------------------------------------------ показ
    def show(self) -> None:
        if self._window is not None:
            return

        win = tk.Toplevel(self._root)
        self._window = win
        win.withdraw()
        win.overrideredirect(True)
        win.configure(bg="black", cursor="crosshair")
        win.geometry(f"{self._vwidth}x{self._vheight}{self._vleft:+d}{self._vtop:+d}")
        try:
            win.attributes("-topmost", True)
            win.attributes("-alpha", 0.35)
        except tk.TclError:  # pragma: no cover - зависит от оконного менеджера
            LOGGER.debug("Не удалось включить прозрачность оверлея")

        canvas = tk.Canvas(win, bg="black", highlightthickness=0, bd=0, cursor="crosshair")
        canvas.pack(fill="both", expand=True)
        self._canvas = canvas

        self._hint_id = canvas.create_text(
            self._vwidth // 2,
            48,
            text=HINT_TEXT,
            fill="#ffffff",
            font=("Segoe UI", 15, "bold"),
        )

        canvas.bind("<ButtonPress-1>", self._on_press)
        canvas.bind("<B1-Motion>", self._on_drag)
        canvas.bind("<ButtonRelease-1>", self._on_release)
        canvas.bind("<ButtonPress-3>", lambda _event: self.cancel())
        win.bind("<Escape>", lambda _event: self.cancel())
        canvas.bind("<Escape>", lambda _event: self.cancel())

        win.deiconify()
        win.lift()
        win.focus_force()

    # ------------------------------------------------------------------ мышь
    def _clamp(self, event: "tk.Event") -> Tuple[int, int]:
        x = min(max(int(event.x), 0), self._vwidth - 1)
        y = min(max(int(event.y), 0), self._vheight - 1)
        return x, y

    def _on_press(self, event: "tk.Event") -> None:
        if self._finished or self._canvas is None:
            return
        self._close_toolbar()
        self._start = self._clamp(event)
        x, y = self._start

        if self._rect_id is not None:
            self._canvas.delete(self._rect_id)
        self._rect_id = self._canvas.create_rectangle(
            x, y, x, y, outline="#00e5ff", width=2
        )
        if self._size_id is not None:
            self._canvas.delete(self._size_id)
        self._size_id = None
        if self._hint_id is not None:
            self._canvas.itemconfigure(self._hint_id, text="")

    def _on_drag(self, event: "tk.Event") -> None:
        if self._finished or self._start is None or self._canvas is None:
            return
        canvas = self._canvas
        rect_id = self._rect_id
        hint_id = self._hint_id
        if rect_id is None or hint_id is None:
            return
        x, y = self._clamp(event)
        x0, y0 = self._start
        canvas.coords(rect_id, x0, y0, x, y)
        width, height = abs(x - x0), abs(y - y0)
        canvas.itemconfigure(hint_id, text=f"{width} × {height}", fill="#00e5ff")
        canvas.coords(hint_id, (x0 + x) // 2, max(24, min(y0, y) - 18))

    def _on_release(self, event: "tk.Event") -> None:
        if self._finished or self._start is None:
            return
        x, y = self._clamp(event)
        x0, y0 = self._start
        left, top = min(x0, x), min(y0, y)
        width, height = abs(x - x0), abs(y - y0)

        if width < MIN_SIZE or height < MIN_SIZE:
            # Случайный клик — сбрасываем выделение и ждём нормального drag.
            self._start = None
            if self._canvas is not None and self._rect_id is not None:
                self._canvas.delete(self._rect_id)
                self._rect_id = None
            if self._canvas is not None and self._hint_id is not None:
                self._canvas.itemconfigure(self._hint_id, text=HINT_TEXT)
                self._canvas.coords(self._hint_id, self._vwidth // 2, 48)
            return

        self._box = (left, top, width, height)
        if self._confirm:
            self._show_toolbar(*self._box)
        else:
            self._finish()

    # ------------------------------------------------------------------ панель
    def _show_toolbar(self, left: int, top: int, width: int, height: int) -> None:
        assert self._window is not None
        self._close_toolbar()

        toolbar = tk.Toplevel(self._window)
        self._toolbar = toolbar
        toolbar.overrideredirect(True)
        toolbar.configure(bg="#1f1f1f")
        try:
            toolbar.attributes("-topmost", True)
        except tk.TclError:
            pass

        frame = tk.Frame(toolbar, bg="#1f1f1f", padx=8, pady=6)
        frame.pack()

        tk.Label(
            frame,
            text=f"{width} × {height}",
            fg="#e0e0e0",
            bg="#1f1f1f",
            font=("Segoe UI", 10),
        ).pack(side="left", padx=(2, 12))

        tk.Button(
            frame,
            text="Сделать",
            command=self._finish,
            bg="#2e7d32",
            fg="white",
            activebackground="#388e3c",
            activeforeground="white",
            relief="flat",
            padx=12,
            cursor="hand2",
        ).pack(side="left", padx=(0, 6))

        tk.Button(
            frame,
            text="Отмена",
            command=self.cancel,
            bg="#424242",
            fg="white",
            activebackground="#505050",
            activeforeground="white",
            relief="flat",
            padx=12,
            cursor="hand2",
        ).pack(side="left")

        toolbar.bind("<Escape>", lambda _event: self.cancel())
        toolbar.update_idletasks()

        tb_width = toolbar.winfo_reqwidth()
        tb_height = toolbar.winfo_reqheight()

        screen_x = self._vleft + left + width - tb_width
        screen_y = self._vtop + top + height + 8
        if screen_y + tb_height > self._vtop + self._vheight:
            screen_y = self._vtop + top + height - tb_height - 8
        if screen_y < self._vtop:
            screen_y = self._vtop + top + 8
        screen_x = max(
            self._vleft + 4,
            min(screen_x, self._vleft + self._vwidth - tb_width - 4),
        )

        toolbar.geometry(f"+{int(screen_x)}+{int(screen_y)}")
        toolbar.lift()

    # ------------------------------------------------------------------ финал
    def _finish(self) -> None:
        if self._finished or self._box is None:
            return
        self._finished = True
        left, top, width, height = self._box
        self._destroy()
        absolute: Box = (self._vleft + left, self._vtop + top, width, height)
        LOGGER.info("Область выбрана: %s", absolute)
        self._on_done(absolute)

    def cancel(self) -> None:
        if self._finished:
            return
        self._finished = True
        self._destroy()
        LOGGER.info("Выделение области отменено")
        self._on_cancel()

    def _close_toolbar(self) -> None:
        if self._toolbar is not None:
            try:
                self._toolbar.destroy()
            except tk.TclError:
                pass
            self._toolbar = None

    def _destroy(self) -> None:
        self._close_toolbar()
        if self._window is not None:
            try:
                self._window.destroy()
            except tk.TclError:
                pass
        self._window = None
        self._canvas = None
        self._rect_id = None
        self._size_id = None
        self._hint_id = None
