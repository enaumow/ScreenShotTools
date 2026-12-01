"""ScreenShot Tool — точка входа.

Запуск:
    python main.py          (с консолью — удобно для отладки)
    pythonw main.py         (без консоли)
    ScreenShotTool.exe      (сборка PyInstaller, см. README.md)
"""

from __future__ import annotations

import importlib
import sys

#: (имя модуля для импорта, имя пакета для pip)
REQUIRED_MODULES = (
    ("mss", "mss"),
    ("PIL", "Pillow"),
    ("pystray", "pystray"),
    ("keyboard", "keyboard"),
)


def _show_error(message: str) -> None:
    """Показывает ошибку даже в режиме без консоли."""
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("ScreenShot Tool", message)
        root.destroy()
        return
    except Exception:  # noqa: BLE001 - tkinter может быть недоступен
        pass

    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, message, "ScreenShot Tool", 0x10)
        return
    except Exception:  # noqa: BLE001
        pass

    stream = getattr(sys, "stderr", None)
    if stream is not None:
        print(message, file=stream)


def _check_dependencies() -> list[str]:
    missing: list[str] = []
    for module_name, package_name in REQUIRED_MODULES:
        try:
            importlib.import_module(module_name)
        except Exception:  # noqa: BLE001
            missing.append(package_name)
    return missing


def main() -> int:
    missing = _check_dependencies()
    if missing:
        _show_error(
            "Не установлены зависимости: "
            + ", ".join(missing)
            + "\n\nВыполните в папке проекта:\n    pip install -r requirements.txt"
        )
        return 1

    from app.application import run

    return run()


if __name__ == "__main__":
    sys.exit(main())
