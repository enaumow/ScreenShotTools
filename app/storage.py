"""Сохранение снимков: имена файлов, лимит старых файлов, показ в проводнике."""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from PIL import Image

from . import explorer
from .config import Config

LOGGER = logging.getLogger(__name__)

#: Префикс имени файла для каждого режима съёмки
MODE_PREFIX = {"full": "fs", "window": "win", "region": "reg"}


class Storage:
    """Отвечает за папку сохранения и жизненный цикл файлов со снимками."""

    def __init__(self, config: Config) -> None:
        self._config = config

    @property
    def folder(self) -> Path:
        return self._config.save_dir

    def ensure_folder(self) -> Path:
        folder = self.folder
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def build_path(self, mode: str, when: Optional[datetime] = None) -> Path:
        """Формирует уникальное имя вида ``reg_20251127_104501.png``."""
        prefix = MODE_PREFIX.get(mode, "shot")
        stamp = (when or datetime.now()).strftime("%Y%m%d_%H%M%S")
        folder = self.ensure_folder()

        candidate = folder / f"{prefix}_{stamp}.png"
        counter = 1
        while candidate.exists():
            candidate = folder / f"{prefix}_{stamp}_{counter}.png"
            counter += 1
        return candidate

    def save_image(self, image: Image.Image, mode: str) -> Path:
        """Сохраняет PNG, применяет лимит и возвращает путь к файлу."""
        path = self.build_path(mode)
        image.save(path, format="PNG")
        LOGGER.info("Снимок сохранён: %s", path)
        self.enforce_limit()
        return path

    def enforce_limit(self) -> List[Path]:
        """Удаляет самые старые снимки, если их больше ``max_files``.

        ``max_files == 0`` означает «без ограничения».
        Возвращает список удалённых файлов.
        """
        limit = self._config.max_files
        if limit <= 0:
            return []

        folder = self.folder
        if not folder.is_dir():
            return []

        files: List[Path] = []
        for candidate in folder.glob("*.png"):
            if candidate.is_file() and self._is_own_file(candidate):
                files.append(candidate)

        if len(files) <= limit:
            return []

        def _mtime(path: Path) -> float:
            try:
                return path.stat().st_mtime
            except OSError:
                return 0.0

        files.sort(key=_mtime)
        removed: List[Path] = []
        for old_file in files[: len(files) - limit]:
            try:
                old_file.unlink()
                removed.append(old_file)
                LOGGER.info("Удалён старый снимок: %s", old_file)
            except OSError as exc:
                LOGGER.warning("Не удалось удалить %s: %s", old_file, exc)
        return removed

    @staticmethod
    def _is_own_file(path: Path) -> bool:
        """Трогаем только файлы, созданные программой (не чужие PNG в папке)."""
        return any(path.name.startswith(f"{prefix}_") for prefix in MODE_PREFIX.values())

    @staticmethod
    def reveal(path: Path) -> None:
        """Показывает файл в проводнике: открытое окно папки активируется."""
        explorer.reveal(Path(path))

    def open_folder(self) -> None:
        """Открывает папку сохранения в проводнике (или активирует открытую)."""
        folder = self.ensure_folder()
        explorer.open_folder(folder)
