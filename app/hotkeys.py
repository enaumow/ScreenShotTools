"""Глобальные горячие клавиши (библиотека keyboard)."""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Iterable, List, Tuple

LOGGER = logging.getLogger(__name__)

#: Порядок модификаторов в подписях и комбинациях
MODIFIER_ORDER = ("ctrl", "alt", "shift")

try:  # библиотека использует низкоуровневые хуки Windows
    import keyboard
except Exception:  # noqa: BLE001 - отсутствие библиотеки обрабатывается мягко
    keyboard = None  # type: ignore[assignment]
    LOGGER.warning("Библиотека keyboard недоступна — горячие клавиши не работают")

MODIFIERS = {"ctrl", "alt", "shift"}
#: Комбинации с Win перехватываются системой раньше нас.
FORBIDDEN_PARTS = {"windows", "win", "left windows", "right windows", "left win", "right win"}


def format_combo(combo: str) -> str:
    """``ctrl+alt+f`` → ``Ctrl+Alt+F`` (для меню трея и окна настроек)."""
    parts: List[str] = []
    for raw_part in str(combo).split("+"):
        part = raw_part.strip()
        if not part:
            continue
        lowered = part.lower()
        if lowered in {"ctrl", "alt", "shift", "windows"}:
            parts.append(lowered.capitalize())
        elif len(part) == 1:
            parts.append(part.upper())
        else:
            # «print screen» → «Print Screen», «f5» → «F5»
            parts.append(" ".join(word.capitalize() for word in lowered.split()))
    return "+".join(parts) or "(не задано)"


def build_combo(modifiers: "Iterable[str]", key: str) -> str:
    """Собирает комбинацию из модификаторов и клавиши в порядке ``ctrl+alt+shift``."""
    pressed = {str(item).lower() for item in modifiers}
    ordered = [name for name in MODIFIER_ORDER if name in pressed]
    extra = sorted(pressed.difference(MODIFIER_ORDER))
    return "+".join([*ordered, *extra, key])


class HotkeyError(ValueError):
    """Некорректная или недопустимая комбинация клавиш."""


def normalize(combo: str) -> str:
    """Приводит строку к виду ``ctrl+alt+f`` (пробелы внутри имён сохраняются)."""
    parts: List[str] = []
    for raw in str(combo).split("+"):
        # Имена составных клавиш содержат пробел: «print screen», «page up».
        part = " ".join(raw.split()).lower()
        if part:
            parts.append(part)
    if not parts:
        raise HotkeyError("Комбинация клавиш пустая")
    return "+".join(parts)


def validate(combo: str) -> str:
    """Проверяет комбинацию и возвращает её нормализованный вид.

    Бросает :class:`HotkeyError` с понятным пользователю текстом.
    """
    normalized = normalize(combo)
    parts = normalized.split("+")

    if any(part in FORBIDDEN_PARTS or part.startswith("win") for part in parts):
        raise HotkeyError(
            "Комбинации с клавишей Win перехватываются системой — используйте Ctrl+Alt+<клавиша>"
        )
    if not any(part in MODIFIERS for part in parts):
        raise HotkeyError("Добавьте хотя бы один модификатор: ctrl, alt или shift")
    if not any(part not in MODIFIERS for part in parts):
        raise HotkeyError("Нужна хотя бы одна «обычная» клавиша, например F или R")
    if keyboard is None:
        raise HotkeyError("Библиотека keyboard не установлена (pip install keyboard)")

    try:
        keyboard.parse_hotkey(normalized)
    except Exception as exc:  # noqa: BLE001
        raise HotkeyError(f"Неизвестная клавиша в комбинации «{combo}»") from exc

    return normalized


class HotkeyManager:
    """Регистрирует и снимает глобальные горячие клавиши."""

    def __init__(self) -> None:
        self._handles: List[Any] = []
        self._registered: Dict[str, str] = {}

    @property
    def registered(self) -> Dict[str, str]:
        return dict(self._registered)

    def register(
        self,
        mapping: Dict[str, str],
        callback: Callable[[str], None],
    ) -> Tuple[Dict[str, str], Dict[str, str]]:
        """Переназначает все хоткеи.

        :param mapping: ``{"full": "ctrl+alt+f", ...}``
        :param callback: функция, получающая имя режима
        :return: (успешно зарегистрированные, словарь ошибок по режимам)
        """
        self.unregister_all()
        ok: Dict[str, str] = {}
        errors: Dict[str, str] = {}

        if keyboard is None:
            return ok, {mode: "Библиотека keyboard не установлена" for mode in mapping}

        used: Dict[str, str] = {}
        for mode, combo in mapping.items():
            try:
                normalized = validate(combo)
            except HotkeyError as exc:
                errors[mode] = str(exc)
                continue

            if normalized in used:
                errors[mode] = f"Комбинация {normalized} уже занята режимом «{used[normalized]}»"
                continue

            try:
                handle = keyboard.add_hotkey(normalized, lambda m=mode: callback(m))
            except Exception as exc:  # noqa: BLE001
                errors[mode] = f"Не удалось назначить {normalized}: {exc}"
                continue

            used[normalized] = mode
            self._handles.append(handle)
            self._registered[mode] = normalized
            ok[mode] = normalized
            LOGGER.info("Хоткей %s → %s", mode, normalized)

        return ok, errors

    def unregister_all(self) -> None:
        if keyboard is None:
            return
        for handle in self._handles:
            try:
                keyboard.remove_hotkey(handle)
            except (KeyError, ValueError):
                pass
            except Exception:  # noqa: BLE001
                LOGGER.debug("Не удалось снять хоткей", exc_info=True)
        self._handles.clear()
        self._registered.clear()
