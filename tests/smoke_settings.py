"""Р”С‹РјРѕРІРѕР№ С‚РµСЃС‚ РѕРєРЅР° РЅР°СЃС‚СЂРѕРµРє: Р·Р°РїРёСЃСЊ РєРѕРјР±РёРЅР°С†РёРё СЃ РєР»Р°РІРёР°С‚СѓСЂС‹ Рё Р°РІС‚РѕСЃРѕС…СЂР°РЅРµРЅРёРµ.

Р—Р°РїСѓСЃРє (РІСЂСѓС‡РЅСѓСЋ, РЅРµ С‡РµСЂРµР· unittest):

    py tests/smoke_settings.py

РЎРєСЂРёРїС‚ РѕС‚РєСЂС‹РІР°РµС‚ РѕРєРЅРѕ РЅР°СЃС‚СЂРѕРµРє РЅР° РІСЂРµРјСЏ РїСЂРѕРІРµСЂРєРё, В«РЅР°Р¶РёРјР°РµС‚В» РєРѕРјР±РёРЅР°С†РёРё
РїСЂРѕРіСЂР°РјРјРЅРѕ Рё РїСЂРѕРІРµСЂСЏРµС‚, С‡С‚Рѕ Р·РЅР°С‡РµРЅРёСЏ РїРѕРїР°Р»Рё РІ config.json Р±РµР· РєРЅРѕРїРєРё
В«РЎРѕС…СЂР°РЅРёС‚СЊВ». РџСЂРёР»РѕР¶РµРЅРёРµ РїСЂРё СЌС‚РѕРј РЅРµ Р·Р°РїСѓСЃРєР°РµС‚СЃСЏ (С‚СЂРµР№ Рё С…РѕС‚РєРµРё РЅРµ РЅСѓР¶РЅС‹).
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
    """Р—Р°РіР»СѓС€РєР° РїСЂРёР»РѕР¶РµРЅРёСЏ: Р·Р°РїРѕРјРёРЅР°РµС‚ РїСЂРёРјРµРЅС‘РЅРЅС‹Рµ РЅР°СЃС‚СЂРѕР№РєРё."""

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


def press(window: tk.Toplevel, keycode: int) -> None:
    """РќР°Р¶Р°С‚РёРµ РєР»Р°РІРёС€Рё РїРѕ РµС‘ РІРёСЂС‚СѓР°Р»СЊРЅРѕРјСѓ РєРѕРґСѓ (РЅРµ Р·Р°РІРёСЃРёС‚ РѕС‚ СЂР°СЃРєР»Р°РґРєРё)."""
    window.event_generate("<KeyPress>", keycode=keycode, when="now")
    window.update()


def release(window: tk.Toplevel, keycode: int) -> None:
    window.event_generate("<KeyRelease>", keycode=keycode, when="now")
    window.update()


def type_combo(window: tk.Toplevel, keys: Tuple[int, ...]) -> None:
    """РќР°Р¶РёРјР°РµС‚ РјРѕРґРёС„РёРєР°С‚РѕСЂС‹, Р·Р°С‚РµРј РєР»Р°РІРёС€Сѓ, Р·Р°С‚РµРј РѕС‚РїСѓСЃРєР°РµС‚ РјРѕРґРёС„РёРєР°С‚РѕСЂС‹."""
    modifiers, key = keys[:-1], keys[-1]
    for keycode in modifiers:
        press(window, keycode)
    press(window, key)
    for keycode in reversed(modifiers):
        release(window, keycode)


CTRL, ALT, Q = 0x11, 0x12, 0x51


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
        check(len(fields) == 3, "РІ РѕРєРЅРµ С‚СЂРё РїРѕР»СЏ РіРѕСЂСЏС‡РёС… РєР»Р°РІРёС€")
        check(all(field.instate(["readonly"]) for field in fields), "РїРѕР»СЏ РЅРµР»СЊР·СЏ РЅР°Р±РёСЂР°С‚СЊ С‚РµРєСЃС‚РѕРј")

        first = fields[0]
        first.start_recording()
        check(first.recording, "РїРѕР»Рµ РїРµСЂРµС…РѕРґРёС‚ РІ СЂРµР¶РёРј Р·Р°РїРёСЃРё РєРѕРјР±РёРЅР°С†РёРё")
        check(app.suspended == 1, "РіР»РѕР±Р°Р»СЊРЅС‹Рµ С…РѕС‚РєРµРё РїСЂРёРѕСЃС‚Р°РЅРѕРІР»РµРЅС‹ РЅР° РІСЂРµРјСЏ Р·Р°РїРёСЃРё")

        type_combo(toplevel, (CTRL, ALT, Q))
        check(not first.recording, "Р·Р°РїРёСЃСЊ Р·Р°РІРµСЂС€РёР»Р°СЃСЊ РїРѕСЃР»Рµ РЅР°Р¶Р°С‚РёСЏ РєР»Р°РІРёС€Рё")
        check(window._hotkey_vars["full"].get() == "ctrl+alt+q", "РєРѕРјР±РёРЅР°С†РёСЏ СЃС‡РёС‚Р°РЅР° СЃ РєР»Р°РІРёР°С‚СѓСЂС‹")
        check(app.suspended == 0, "РіР»РѕР±Р°Р»СЊРЅС‹Рµ С…РѕС‚РєРµРё РІРєР»СЋС‡РµРЅС‹ РѕР±СЂР°С‚РЅРѕ")

        time.sleep(AUTOSAVE_WAIT)
        root.update()
        saved = Config.load(config_path)
        check(saved.hotkeys["full"] == "ctrl+alt+q", "РєРѕРјР±РёРЅР°С†РёСЏ СЃРѕС…СЂР°РЅРµРЅР° Р±РµР· РєРЅРѕРїРєРё В«РЎРѕС…СЂР°РЅРёС‚СЊВ»")

        # Р”СѓР±Р»РёРєР°С‚ РєРѕРјР±РёРЅР°С†РёРё РґРѕР»Р¶РµРЅ Р±С‹С‚СЊ РѕС‚РєР»РѕРЅС‘РЅ.
        second = fields[1]
        second.start_recording()
        type_combo(toplevel, (CTRL, ALT, Q))
        check(window._hotkey_vars["window"].get() == "ctrl+alt+w", "РґСѓР±Р»РёРєР°С‚ РєРѕРјР±РёРЅР°С†РёРё РѕС‚РєР»РѕРЅС‘РЅ")

        # Р§РµРєР±РѕРєСЃ РєРѕРїРёСЂРѕРІР°РЅРёСЏ РІ Р±СѓС„РµСЂ РѕР±РјРµРЅР° СЃРѕС…СЂР°РЅСЏРµС‚СЃСЏ Р°РІС‚РѕРјР°С‚РёС‡РµСЃРєРё.
        window._clipboard_var.set(False)
        time.sleep(AUTOSAVE_WAIT)
        root.update()
        check(Config.load(config_path).copy_to_clipboard is False, "РЅР°СЃС‚СЂРѕР№РєР° Р±СѓС„РµСЂР° РѕР±РјРµРЅР° СЃРѕС…СЂР°РЅРµРЅР°")

        # РЈРІРµРґРѕРјР»РµРЅРёСЏ РїРѕ СѓРјРѕР»С‡Р°РЅРёСЋ РІС‹РєР»СЋС‡РµРЅС‹, РЅРѕ РёС… РјРѕР¶РЅРѕ РІРєР»СЋС‡РёС‚СЊ.
        check(window._notify_var.get() is False, "СѓРІРµРґРѕРјР»РµРЅРёСЏ РїРѕ СѓРјРѕР»С‡Р°РЅРёСЋ РІС‹РєР»СЋС‡РµРЅС‹")
        window._notify_var.set(True)
        time.sleep(AUTOSAVE_WAIT)
        root.update()
        check(Config.load(config_path).show_notifications is True, "РІРєР»СЋС‡РµРЅРёРµ СѓРІРµРґРѕРјР»РµРЅРёР№ СЃРѕС…СЂР°РЅРµРЅРѕ")
        window._notify_var.set(False)
        time.sleep(AUTOSAVE_WAIT)
        root.update()
        check(Config.load(config_path).show_notifications is False, "РІС‹РєР»СЋС‡РµРЅРёРµ СѓРІРµРґРѕРјР»РµРЅРёР№ СЃРѕС…СЂР°РЅРµРЅРѕ")

        window._dir_var.set(str(Path(tmp) / "other_shots"))
        window._autosave_now()
        check(
            Config.load(config_path).save_dir == Path(tmp) / "other_shots",
            "СЃРјРµРЅР° РїР°РїРєРё РїСЂРёРјРµРЅСЏРµС‚СЃСЏ СЃСЂР°Р·Сѓ",
        )
        check((Path(tmp) / "other_shots").is_dir(), "РїР°РїРєР° СЃРѕР·РґР°РЅР°")

        window.close()

    root.destroy()
    print()
    if failures:
        print(f"GUI smoke test FAILED: {len(failures)} РїСЂРѕРІРµСЂРѕРє РЅРµ РїСЂРѕС€Р»Рѕ")
        return 1
    print("GUI smoke test OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())

