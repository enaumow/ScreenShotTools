"""Настройка логирования в файл (важно для режима без консоли)."""

from __future__ import annotations

import logging
import sys
import tempfile
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Optional

_LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"


def setup_logging(base_dir: Path, filename: str = "screenshot_tool.log") -> Optional[Path]:
    """Создаёт файловый обработчик логов.

    Пытается писать рядом с программой, при отсутствии прав — во временную папку.
    Возвращает путь к файлу лога (или ``None``, если файл создать не удалось).
    """
    formatter = logging.Formatter(_LOG_FORMAT)
    root = logging.getLogger()
    root.setLevel(logging.INFO)

    candidates = [Path(base_dir) / filename, Path(tempfile.gettempdir()) / filename]
    log_path: Optional[Path] = None

    for candidate in candidates:
        try:
            handler = RotatingFileHandler(
                candidate, maxBytes=512 * 1024, backupCount=2, encoding="utf-8"
            )
        except OSError:
            continue
        handler.setFormatter(formatter)
        root.addHandler(handler)
        log_path = candidate
        break

    # В режиме --windowed (pythonw / .exe) sys.stderr может быть None.
    stream = getattr(sys, "stderr", None)
    if stream is not None:
        console = logging.StreamHandler(stream)
        console.setFormatter(formatter)
        root.addHandler(console)

    return log_path
