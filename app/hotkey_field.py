"""Поле выбора горячей клавиши: комбинация считывается с клавиатуры.

Пользователь не набирает текст вручную — он нажимает нужное сочетание,
а поле запоминает его. Распознавание идёт по виртуальным кодам Windows
(``event.keycode``), поэтому комбинация не зависит от раскладки клавиатуры
и всегда совпадает с тем, что понимает библиотека ``keyboard``.
"""

from __future__ import annotations

import logging
import tkinter as tk
from tkinter import ttk
from typing import Callable, Dict, Optional, Set

from .hotkeys import HotkeyError, build_combo
from .hotkeys import validate as validate_hotkey

LOGGER = logging.getLogger(__name__)

#: Что показывается, когда комбинация не задана
IDLE_HINT = "не задано"
#: Подсказка во время записи комбинации
RECORD_HINT = "Нажмите комбинацию…"

#: Виртуальные коды модификаторов → имена, принятые в библиотеке keyboard
MODIFIER_CODES: Dict[int, str] = {
    0x10: "shift",  # VK_SHIFT
    0xA0: "shift",  # VK_LSHIFT
    0xA1: "shift",  # VK_RSHIFT
    0x11: "ctrl",  # VK_CONTROL
    0xA2: "ctrl",  # VK_LCONTROL
    0xA3: "ctrl",  # VK_RCONTROL
    0x12: "alt",  # VK_MENU
    0xA4: "alt",  # VK_LMENU
    0xA5: "alt",  # VK_RMENU / AltGr
}

#: Виртуальные коды «обычных» клавиш → имена, принятые в библиотеке keyboard
KEY_CODES: Dict[int, str] = {
    0x08: "backspace",
    0x09: "tab",
    0x0D: "enter",
    0x13: "pause",
    0x14: "caps lock",
    0x1B: "esc",
    0x20: "space",
    0x21: "page up",
    0x22: "page down",
    0x23: "end",
    0x24: "home",
    0x25: "left",
    0x26: "up",
    0x27: "right",
    0x28: "down",
    0x2C: "print screen",
    0x2D: "insert",
    0x2E: "delete",
    0x5D: "menu",  # клавиша контекстного меню
    0x90: "num lock",
    0x91: "scroll lock",
}

#: Запасной вариант на случай нестандартного keycode — распознаём по keysym
KEYSYM_NAMES: Dict[str, str] = {
    "backspace": "backspace",
    "tab": "tab",
    "return": "enter",
    "kp_enter": "enter",
    "escape": "esc",
    "space": "space",
    "prior": "page up",
    "next": "page down",
    "end": "end",
    "home": "home",
    "left": "left",
    "up": "up",
    "right": "right",
    "down": "down",
    "print": "print screen",
    "insert": "insert",
    "delete": "delete",
    "menu": "menu",
    "num_lock": "num lock",
    "scroll_lock": "scroll lock",
    "pause": "pause",
    "caps_lock": "caps lock",
}

#: Имена модификаторов по keysym (если VK-код не пришёл)
KEYSYM_MODIFIERS: Dict[str, str] = {
    "shift_l": "shift",
    "shift_r": "shift",
    "control_l": "ctrl",
    "control_r": "ctrl",
    "alt_l": "alt",
    "alt_r": "alt",
    "iso_level3_shift": "alt",
}

HINTS = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift"}

UNSUPPORTED_KEY_MESSAGE = (
    "Эта клавиша не поддерживается — используйте буквы, цифры, F1–F24 "
    "или служебные клавиши (Tab, Space, Enter, стрелки…)"
)


def modifier_name(keycode: int, keysym: str = "") -> Optional[str]:
    """Имя модификатора для нажатой клавиши или ``None``."""
    name = MODIFIER_CODES.get(int(keycode))
    if name:
        return name
    return KEYSYM_MODIFIERS.get(str(keysym).lower())


def key_name(keycode: int, keysym: str = "") -> Optional[str]:
    """Имя «обычной» клавиши в терминах библиотеки keyboard.

    ``None`` означает, что клавиша не поддерживается.
    """
    keycode = int(keycode)
    name = KEY_CODES.get(keycode)
    if name:
        return name
    if 0x41 <= keycode <= 0x5A:  # A–Z
        return chr(keycode).lower()
    if 0x30 <= keycode <= 0x39:  # 0–9 (верхний ряд)
        return chr(keycode)
    if 0x60 <= keycode <= 0x69:  # цифры цифрового блока
        return chr(keycode - 0x60 + ord("0"))
    if 0x70 <= keycode <= 0x87:  # F1–F24
        return f"f{keycode - 0x70 + 1}"

    lowered = str(keysym).lower()
    if lowered in KEYSYM_NAMES:
        return KEYSYM_NAMES[lowered]
    if len(lowered) == 1 and lowered.isascii() and lowered.isalnum():
        return lowered
    if lowered.startswith("f") and lowered[1:].isdigit():
        return lowered
    return None


class HotkeyField(ttk.Entry):
    """Поле «только для чтения», которое записывает нажатое сочетание клавиш."""

    def __init__(
        self,
        master: tk.Misc,
        value_var: tk.StringVar,
        *,
        on_capture_start: Optional[Callable[[], None]] = None,
        on_capture_end: Optional[Callable[[], None]] = None,
        on_commit: Optional[Callable[[str], Optional[str]]] = None,
        on_error: Optional[Callable[[str], None]] = None,
        **kwargs: object,
    ) -> None:
        kwargs.setdefault("width", 22)
        kwargs.setdefault("justify", "center")
        self._value_var = value_var
        self._display_var = tk.StringVar(value=self._current_text())
        super().__init__(
            master,
            textvariable=self._display_var,
            state="readonly",
            takefocus=True,
            cursor="hand2",
            **kwargs,  # type: ignore[arg-type]
        )

        self._on_capture_start = on_capture_start
        self._on_capture_end = on_capture_end
        self._on_commit = on_commit
        self._on_error = on_error

        self._recording = False
        self._modifiers: Set[str] = set()

        self.bind("<Button-1>", self.start_recording)
        self.bind("<Return>", self.start_recording)
        self.bind("<space>", self.start_recording)
        self.bind("<FocusOut>", self._on_focus_out)

        # Клавиши ловим на уровне окна: событие всплывает от виджета к toplevel.
        toplevel = self.winfo_toplevel()
        toplevel.bind("<KeyPress>", self._on_key_press, add="+")
        toplevel.bind("<KeyRelease>", self._on_key_release, add="+")

    # ------------------------------------------------------------------ запись
    @property
    def recording(self) -> bool:
        """Идёт ли сейчас ожидание комбинации."""
        return self._recording

    def start_recording(self, _event: object = None) -> str:
        """Переводит поле в режим ожидания комбинации."""
        if self._recording:
            return "break"
        self._recording = True
        self._modifiers.clear()
        try:
            self.focus_set()
        except tk.TclError:  # pragma: no cover - окно могло закрыться
            self._recording = False
            return "break"
        self._display_var.set(RECORD_HINT)
        self._notify(self._on_capture_start)
        LOGGER.debug("Ожидание комбинации клавиш")
        return "break"

    def cancel_recording(self) -> None:
        """Прерывает запись, оставляя прежнее значение."""
        if self._recording:
            self._stop_recording()
            LOGGER.debug("Запись комбинации отменена")

    def _stop_recording(self) -> None:
        self._recording = False
        self._modifiers.clear()
        self._display_var.set(self._current_text())
        self._notify(self._on_capture_end)

    def _current_text(self) -> str:
        return str(self._value_var.get() or "").strip() or IDLE_HINT

    # ------------------------------------------------------------------ события
    def _on_focus_out(self, _event: object = None) -> None:
        self.cancel_recording()

    def _on_key_press(self, event: object) -> Optional[str]:
        if not self._recording:
            return None

        keycode = int(getattr(event, "keycode", 0) or 0)
        keysym = str(getattr(event, "keysym", "") or "")

        modifier = modifier_name(keycode, keysym)
        if modifier:
            self._modifiers.add(modifier)
            self._display_var.set(self._preview())
            return "break"

        name = key_name(keycode, keysym)

        if name == "esc" and not self._modifiers:
            self.cancel_recording()
            return "break"

        if name is None:
            self._reject(UNSUPPORTED_KEY_MESSAGE)
            return "break"

        if not self._modifiers:
            self._show_error("Добавьте модификатор: удерживайте Ctrl, Alt или Shift")
            self._display_var.set(RECORD_HINT)
            return "break"

        combo = build_combo(self._modifiers, name)
        try:
            normalized = validate_hotkey(combo)
        except HotkeyError as exc:
            self._reject(str(exc))
            return "break"

        if self._on_commit is not None:
            problem = self._on_commit(normalized)
            if problem:
                self._reject(problem)
                return "break"

        self._value_var.set(normalized)
        self._stop_recording()
        LOGGER.debug("Назначена комбинация %s", normalized)
        return "break"

    def _on_key_release(self, event: object) -> Optional[str]:
        if not self._recording:
            return None
        modifier = modifier_name(
            int(getattr(event, "keycode", 0) or 0),
            str(getattr(event, "keysym", "") or ""),
        )
        if modifier:
            self._modifiers.discard(modifier)
            self._display_var.set(self._preview())
            return "break"
        return None

    # ------------------------------------------------------------------ служебное
    def _reject(self, message: str) -> None:
        """Показывает ошибку и продолжает ждать другую комбинацию."""
        self._show_error(message)
        self._modifiers.clear()
        self._display_var.set(RECORD_HINT)

    def _preview(self) -> str:
        parts = [HINTS[name] for name in ("ctrl", "alt", "shift") if name in self._modifiers]
        return "+".join([*parts, "…"]) if parts else RECORD_HINT

    def _show_error(self, message: str) -> None:
        LOGGER.debug("Комбинация отклонена: %s", message)
        self._notify(self._on_error, message)

    @staticmethod
    def _notify(callback: Optional[Callable[..., None]], *args: object) -> None:
        if callback is None:
            return
        try:
            callback(*args)
        except Exception:  # noqa: BLE001 - колбэк не должен ломать ввод
            LOGGER.debug("Ошибка в обработчике поля хоткея", exc_info=True)

