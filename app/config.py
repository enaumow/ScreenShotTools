"""Настройки приложения: значения по умолчанию, чтение и запись JSON."""

from __future__ import annotations

import copy
import json
import logging
from pathlib import Path
from typing import Any, Dict, Mapping

LOGGER = logging.getLogger(__name__)

#: Корень проекта — папка, в которой лежит main.py
BASE_DIR = Path(__file__).resolve().parent.parent

DEFAULT_HOTKEYS: Dict[str, str] = {
    "full": "ctrl+alt+f",
    "window": "ctrl+alt+w",
    "region": "ctrl+alt+r",
}

DEFAULT_CONFIG: Dict[str, Any] = {
    # Папка для снимков. Относительный путь считается от корня проекта.
    "save_dir": "screenshots",
    # Максимальное количество файлов (0 — не ограничивать).
    "max_files": 50,
    # Открывать проводник с выделенным последним файлом.
    "open_folder_after_save": True,
    # Дополнительно копировать снимок в буфер обмена.
    "copy_to_clipboard": True,
    # Показывать всплывающие уведомления Windows о снимках.
    "show_notifications": False,
    # Задержка перед снимком окна (секунды) — чтобы успеть переключиться.
    "window_capture_delay": 1.5,
    # Требовать подтверждения области кнопкой «Сохранить».
    "region_confirm": False,
    "hotkeys": DEFAULT_HOTKEYS,
}


def _merge(base: Dict[str, Any], patch: Mapping[str, Any]) -> None:
    """Рекурсивно накладывает ``patch`` на ``base`` (словари — по ключам)."""
    for key, value in patch.items():
        if isinstance(value, Mapping) and isinstance(base.get(key), dict):
            _merge(base[key], value)  # type: ignore[arg-type]
        else:
            base[key] = value


def _as_bool(value: Any, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "да"}
    return default


def _as_int(value: Any, default: int, minimum: int = 0, maximum: int = 1_000_000) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, result))


def _as_float(value: Any, default: float, minimum: float = 0.0, maximum: float = 60.0) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, result))


class Config:
    """Обёртка над словарём настроек с сохранением в JSON-файл."""

    def __init__(self, data: Dict[str, Any], path: Path) -> None:
        self._data = data
        self.path = path

    # ------------------------------------------------------------------ загрузка
    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        """Читает конфиг, дополняя отсутствующие ключи значениями по умолчанию."""
        path = Path(path) if path else BASE_DIR / "config.json"
        data: Dict[str, Any] = copy.deepcopy(DEFAULT_CONFIG)

        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    _merge(data, raw)
                else:
                    LOGGER.warning("config.json имеет неверный формат — используются настройки по умолчанию")
            except (OSError, json.JSONDecodeError) as exc:
                LOGGER.warning("Не удалось прочитать %s: %s", path, exc)

        config = cls(data, path)
        config._normalize()

        if not path.exists():
            try:
                config.save()
            except OSError as exc:
                LOGGER.warning("Не удалось создать config.json: %s", exc)

        return config

    # ------------------------------------------------------------------ свойства
    @property
    def save_dir(self) -> Path:
        raw = str(self._data.get("save_dir") or "screenshots")
        folder = Path(raw).expanduser()
        if not folder.is_absolute():
            folder = BASE_DIR / folder
        return folder

    @property
    def max_files(self) -> int:
        return _as_int(self._data.get("max_files"), 50, 0, 100_000)

    @property
    def open_folder_after_save(self) -> bool:
        return _as_bool(self._data.get("open_folder_after_save"), True)

    @property
    def copy_to_clipboard(self) -> bool:
        return _as_bool(self._data.get("copy_to_clipboard"), True)

    @property
    def show_notifications(self) -> bool:
        return _as_bool(self._data.get("show_notifications"), False)

    @property
    def window_capture_delay(self) -> float:
        return _as_float(self._data.get("window_capture_delay"), 1.5, 0.0, 30.0)

    @property
    def region_confirm(self) -> bool:
        return _as_bool(self._data.get("region_confirm"), False)

    @property
    def hotkeys(self) -> Dict[str, str]:
        hotkeys = self._data.get("hotkeys")
        if not isinstance(hotkeys, dict):
            return dict(DEFAULT_HOTKEYS)
        return {mode: str(hotkeys.get(mode, combo)) for mode, combo in DEFAULT_HOTKEYS.items()}

    # ------------------------------------------------------------------ изменение
    def update(self, patch: Mapping[str, Any]) -> None:
        """Накладывает изменения и нормализует значения."""
        _merge(self._data, patch)
        self._normalize()

    def save(self) -> None:
        """Записывает конфиг на диск (может бросить OSError)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self._data, ensure_ascii=False, indent=2)
        self.path.write_text(payload + "\n", encoding="utf-8")
        LOGGER.info("Настройки сохранены в %s", self.path)

    # ------------------------------------------------------------------ служебное
    def _normalize(self) -> None:
        data = self._data
        data["save_dir"] = str(data.get("save_dir") or "screenshots")
        data["max_files"] = _as_int(data.get("max_files", 50), 50, 0, 100_000)
        data["open_folder_after_save"] = _as_bool(data.get("open_folder_after_save", True), True)
        data["copy_to_clipboard"] = _as_bool(data.get("copy_to_clipboard", True), True)
        data["show_notifications"] = _as_bool(data.get("show_notifications", False), False)
        data["region_confirm"] = _as_bool(data.get("region_confirm", False), False)
        data["window_capture_delay"] = _as_float(data.get("window_capture_delay", 1.5), 1.5, 0.0, 30.0)

        hotkeys = data.get("hotkeys")
        if not isinstance(hotkeys, dict):
            hotkeys = {}
        normalized: Dict[str, str] = {}
        for mode, default in DEFAULT_HOTKEYS.items():
            value = hotkeys.get(mode, default)
            normalized[mode] = value.strip().lower() if isinstance(value, str) and value.strip() else default
        data["hotkeys"] = normalized

    def as_dict(self) -> Dict[str, Any]:
        return copy.deepcopy(self._data)
