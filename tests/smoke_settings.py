"""Дымовой тест окна настроек: запись комбинации с клавиатуры и автосохранение.

Запуск (вручную, не через unittest):

    py tests/smoke_settings.py

Скрипт открывает окно настроек на время проверки, «нажимает» комбинации
программно и проверяет, что значения попали в config.json без кнопки
«Сохранить». Приложение при этом не запускается (трей и хоткеи не нужны).
"""

from __future__ import annotations

import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path
from typing import Any, Dict, List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Config  # noqa: E402
from app.settings_window import SettingsWindow  # noqa: E402

AUTOSAVE_WAIT = 1.0


class FakeApp:
    """Заглушка приложения: запоминает применённые настройки."""

    def __init__(self, config: Config, root: tk.Tk) -> None:
        self.config = config
        self.root = root
        self.applied: List[Dict[str, Any]] = []
        self.suspended = 0

    def apply_settings(self, values: Dict[str, Any]) -> Tuple[bool, List[str]]:
        self.applied.append(dict(values))
        self.config.update(values)
        self.config.save()
        return True, []

    def suspend_hotkeys(self) -> None:
        self.suspended += 1

    def resume_hotkeys(self) -> None:
        self.suspended -= 1


def press(window: tk.Toplevel, keycode: int, keysym: str) -> None:
    window.event_generate("<KeyPress>", keycode=keycode, keysym=keysym, when="now")
    window.update()


def release(window: tk.Toplevel, keycode: int, keysym: str) -> None:
    window.event_generate("<KeyRelease>", keycode=keycode, keysym=keysym, when="now")
    window.update()


def type_combo(window: tk.Toplevel, keys: Tuple[Tuple[int, str], ...]) -> None:
    """Нажимает модификаторы, затем клавишу, затем отпускает модификаторы."""
    modifiers, key = keys[:-1], keys[-1]
    for keycode, keysym in modifiers:
        press(window, keycode, keysym)
    press(window, *key)
    for keycode, keysym in reversed(modifiers):
        release(window, keycode, keysym)


def main() -> int:
    failures: List[str] = []

    def check(condition: bool, message: str) -> None:
        if condition:
            print(f"  ok   {message}")
        else:
            print(f"  FAIL {message}")
            failures.append(message)

    with tempfile.TemporaryDirectory() as tmp:
        root = tk.Tk()
        root.withdraw()

        config_path = Path(tmp) / "config.json"
        config = Config.load(config_path)
        config.update({"save_dir": str(Path(tmp) / "shots")})
        config.save()

        app = FakeApp(config, root)
        window = SettingsWindow(app)  # type: ignore[arg-type]
        window.open()
        toplevel = window._window
        assert toplevel is not None

        fields = window._hotkey_fields
        check(len(fields) == 3, "в окне три поля горячих клавиш")
        check(all(field.instate(["readonly"]) for field in fields), "поля нельзя набирать текстом")

        first = fields[0]
        first.start_recording()
        check(first.recording, "поле переходит в режим записи комбинации")
        check(app.suspended == 1, "глобальные хоткеи приостановлены на время записи")

        type_combo(toplevel, ((0x11, "Control_L"), (0x12, "Alt_L"), (0x51, "q")))
        check(not first.recording, "запись завершилась после нажатия клавиши")
        check(window._hotkey_vars["full"].get() == "ctrl+alt+q", "комбинация считана с клавиатуры")
        check(app.suspended == 0, "глобальные хоткеи включены обратно")

        time.sleep(AUTOSAVE_WAIT)
        root.update()
        saved = Config.load(config_path)
        check(saved.hotkeys["full"] == "ctrl+alt+q", "комбинация сохранена без кнопки «Сохранить»")

        # Дубликат комбинации должен быть отклонён.
        second = fields[1]
        second.start_recording()
        type_combo(toplevel, ((0x11, "Control_L"), (0x12, "Alt_L"), (0x51, "q")))
        check(window._hotkey_vars["window"].get() == "ctrl+alt+w", "дубликат комбинации отклонён")

        # Чекбокс копирования в буфер обмена сохраняется автоматически.
        window._clipboard_var.set(False)
        time.sleep(AUTOSAVE_WAIT)
        root.update()
        check(Config.load(config_path).copy_to_clipboard is False, "настройка буфера обмена сохранена")

        window._dir_var.set(str(Path(tmp) / "other_shots"))
        window._autosave_now()
        check(
            Config.load(config_path).save_dir == Path(tmp) / "other_shots",
            "смена папки применяется сразу",
        )
        check((Path(tmp) / "other_shots").is_dir(), "папка создана")

        window.close()

    root.destroy()
    print()
    if failures:
        print(f"GUI smoke test FAILED: {len(failures)} проверок не прошло")
        return 1
    print("GUI smoke test OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
