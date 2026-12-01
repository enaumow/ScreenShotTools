"""Дымовой тест GUI: запускает приложение и закрывает его через 2 секунды.

Запуск (вручную, не через unittest):
    py tests/smoke_gui.py

На ~2 секунды появится иконка в трее, затем приложение штатно завершится.
Если скрипт напечатал «GUI smoke test OK» — трей, хоткеи, диспетчер и
завершение работают без ошибок.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import win32util  # noqa: E402
from app.application import Application  # noqa: E402
from app.config import BASE_DIR  # noqa: E402
from app.logging_setup import setup_logging  # noqa: E402


def main() -> int:
    win32util.enable_dpi_awareness()
    setup_logging(BASE_DIR)
    app = Application()
    app.root.after(2000, app.shutdown)
    app.run()
    print("GUI smoke test OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
