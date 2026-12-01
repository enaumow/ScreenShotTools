"""Быстрые автотесты ядра ScreenShot Tool (без GUI).

Запуск:
    py -m unittest discover -s tests -v
"""

from __future__ import annotations

import re
import struct
import tempfile
import types
import unittest
from pathlib import Path
from typing import List, Tuple

from PIL import Image

from app import explorer
from app.application import format_combo
from app.capture import ScreenCapturer
from app.clipboard import dib_bytes
from app.config import Config
from app.hotkey_field import key_name, modifier_name
from app.hotkeys import HotkeyError, build_combo, normalize, validate
from app.storage import Storage
from app.tray import TrayIcon


class ConfigTests(unittest.TestCase):
    def test_defaults_created_and_loaded(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            config = Config.load(path)

            self.assertTrue(path.exists(), "config.json должен создаваться автоматически")
            self.assertEqual(config.hotkeys["full"], "ctrl+alt+f")
            self.assertEqual(config.hotkeys["window"], "ctrl+alt+w")
            self.assertEqual(config.hotkeys["region"], "ctrl+alt+r")
            self.assertEqual(config.max_files, 50)
            self.assertTrue(config.open_folder_after_save)

            again = Config.load(path)
            self.assertEqual(again.as_dict(), config.as_dict())

    def test_invalid_values_are_normalized(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = Config.load(Path(tmp) / "config.json")
            config.update(
                {
                    "max_files": -5,
                    "window_capture_delay": "abc",
                    "hotkeys": {"full": "  CTRL+ALT+Q  "},
                }
            )

            self.assertEqual(config.max_files, 0)
            self.assertEqual(config.window_capture_delay, 1.5)
            self.assertEqual(config.hotkeys["full"], "ctrl+alt+q")
            self.assertEqual(config.hotkeys["region"], "ctrl+alt+r")

    def test_save_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            config = Config.load(path)
            config.update({"max_files": 7, "region_confirm": True})
            config.save()

            reloaded = Config.load(path)
            self.assertEqual(reloaded.max_files, 7)
            self.assertTrue(reloaded.region_confirm)

    def test_copy_to_clipboard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            config = Config.load(path)
            self.assertTrue(config.copy_to_clipboard, "по умолчанию снимок копируется в буфер")

            config.update({"copy_to_clipboard": False})
            config.save()
            self.assertFalse(Config.load(path).copy_to_clipboard)

            config.update({"copy_to_clipboard": "нет"})
            self.assertFalse(config.copy_to_clipboard)
            config.update({"copy_to_clipboard": "да"})
            self.assertTrue(config.copy_to_clipboard)

    def test_notifications_are_off_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.json"
            config = Config.load(path)
            self.assertFalse(config.show_notifications, "уведомления по умолчанию выключены")

            config.update({"show_notifications": True})
            config.save()
            self.assertTrue(Config.load(path).show_notifications)

            config.update({"show_notifications": "нет"})
            self.assertFalse(config.show_notifications)


class StorageTests(unittest.TestCase):
    def _make_storage(self, tmp: str, limit: int = 0) -> Storage:
        config = Config.load(Path(tmp) / "config.json")
        config.update({"save_dir": str(Path(tmp) / "shots"), "max_files": limit})
        return Storage(config)

    def test_file_name_and_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = self._make_storage(tmp)
            image = Image.new("RGB", (8, 8), "red")

            full = storage.save_image(image, "full")
            window = storage.save_image(image, "window")
            region = storage.save_image(image, "region")

            self.assertTrue(full.name.startswith("fs_"))
            self.assertTrue(window.name.startswith("win_"))
            self.assertTrue(region.name.startswith("reg_"))
            for path in (full, window, region):
                self.assertRegex(path.name, r"^[a-z]+_\d{8}_\d{6}(_\d+)?\.png$")
                self.assertTrue(path.exists())
                self.assertEqual(path.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

    def test_limit_keeps_newest_and_spares_foreign_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            storage = self._make_storage(tmp, limit=2)
            folder = storage.ensure_folder()
            foreign = folder / "important.png"
            foreign.write_bytes(b"not ours")

            image = Image.new("RGB", (4, 4), "blue")
            created = [storage.save_image(image, "region") for _ in range(4)]

            own = [p for p in folder.glob("*.png") if p.name != foreign.name]
            self.assertEqual(len(own), 2)
            self.assertTrue(foreign.exists(), "чужие файлы удалять нельзя")
            self.assertTrue(created[-1].exists(), "последний снимок должен остаться")


class HotkeyTests(unittest.TestCase):
    def test_normalize(self) -> None:
        self.assertEqual(normalize(" Ctrl + Alt + F "), "ctrl+alt+f")

    def test_normalize_keeps_spaces_in_key_names(self) -> None:
        self.assertEqual(normalize("Ctrl + Alt + Print Screen"), "ctrl+alt+print screen")
        self.assertEqual(normalize("ctrl+alt+page  up"), "ctrl+alt+page up")
        self.assertEqual(validate("ctrl+alt+print screen"), "ctrl+alt+print screen")

    def test_validate_ok(self) -> None:
        self.assertEqual(validate("Ctrl+Alt+F"), "ctrl+alt+f")
        self.assertEqual(validate("ctrl+shift+s"), "ctrl+shift+s")

    def test_win_key_rejected(self) -> None:
        with self.assertRaises(HotkeyError):
            validate("win+shift+s")

    def test_modifier_required(self) -> None:
        with self.assertRaises(HotkeyError):
            validate("f")

    def test_regular_key_required(self) -> None:
        with self.assertRaises(HotkeyError):
            validate("ctrl+alt")

    def test_unknown_key_rejected(self) -> None:
        with self.assertRaises(HotkeyError):
            validate("ctrl+alt+nonexistentkey")

    def test_format_combo(self) -> None:
        self.assertEqual(format_combo("ctrl+alt+f"), "Ctrl+Alt+F")
        self.assertEqual(format_combo(""), "(не задано)")


class CaptureTests(unittest.TestCase):
    def test_full_screen_capture(self) -> None:
        capturer = ScreenCapturer()
        try:
            result = capturer.capture_full()
        except Exception as exc:  # noqa: BLE001 - например, нет рабочего стола
            raise unittest.SkipTest(f"Захват экрана недоступен: {exc}")

        width, height = result.image.size
        self.assertGreater(width, 0)
        self.assertGreater(height, 0)
        self.assertEqual(result.image.mode, "RGB")

    def test_region_capture_size(self) -> None:
        capturer = ScreenCapturer()
        try:
            result = capturer.capture_region((0, 0, 40, 30))
        except Exception as exc:  # noqa: BLE001
            raise unittest.SkipTest(f"Захват области недоступен: {exc}")

        self.assertEqual(result.image.size, (40, 30))
        self.assertIn("40×30", result.description)


class HotkeyFieldTests(unittest.TestCase):
    """Распознавание клавиш для поля ввода хоткея (VK-коды Windows)."""

    def test_modifiers(self) -> None:
        self.assertEqual(modifier_name(0x11), "ctrl")
        self.assertEqual(modifier_name(0xA3), "ctrl")
        self.assertEqual(modifier_name(0x12), "alt")
        self.assertEqual(modifier_name(0xA5), "alt")
        self.assertEqual(modifier_name(0x10), "shift")
        self.assertIsNone(modifier_name(0x46))

    def test_keys_by_virtual_code(self) -> None:
        self.assertEqual(key_name(0x46), "f")  # клавиша F
        self.assertEqual(key_name(0x5A), "z")
        self.assertEqual(key_name(0x33), "3")
        self.assertEqual(key_name(0x60), "0")  # NumPad 0
        self.assertEqual(key_name(0x70), "f1")
        self.assertEqual(key_name(0x74), "f5")
        self.assertEqual(key_name(0x87), "f24")
        self.assertEqual(key_name(0x25), "left")
        self.assertEqual(key_name(0x2C), "print screen")
        self.assertEqual(key_name(0x1B), "esc")

    def test_layout_independent(self) -> None:
        # На русской раскладке keysym будет «ф», но VK-код остаётся 0x46.
        self.assertEqual(key_name(0x46, "Cyrillic_ef"), "f")

    def test_keysym_fallback(self) -> None:
        self.assertEqual(key_name(0, "F7"), "f7")
        self.assertEqual(key_name(0, "space"), "space")
        self.assertEqual(key_name(0, "Return"), "enter")
        self.assertIsNone(key_name(0, "bracketleft"))

    def test_build_combo_order(self) -> None:
        self.assertEqual(build_combo({"shift", "ctrl"}, "f"), "ctrl+shift+f")
        self.assertEqual(build_combo({"alt", "ctrl"}, "3"), "ctrl+alt+3")
        self.assertEqual(build_combo({"ctrl", "alt"}, "print screen"), "ctrl+alt+print screen")

    def test_captured_combos_are_accepted_by_keyboard(self) -> None:
        for combo in (
            build_combo({"ctrl", "alt"}, "f"),
            build_combo({"ctrl", "shift"}, "f5"),
            build_combo({"ctrl", "alt"}, "print screen"),
            build_combo({"ctrl", "alt"}, "page down"),
        ):
            self.assertEqual(validate(combo), combo)


class ClipboardTests(unittest.TestCase):
    def test_dib_header(self) -> None:
        data = dib_bytes(Image.new("RGB", (3, 2), (10, 20, 30)))

        size, width, height, planes, bit_count = struct.unpack("<IiiHH", data[:16])
        self.assertEqual((size, width, height, planes, bit_count), (40, 3, 2, 1, 24))

        stride = (3 * 3 + 3) // 4 * 4
        self.assertEqual(len(data), 40 + stride * 2)

    def test_dib_is_bgr_and_bottom_up(self) -> None:
        image = Image.new("RGB", (2, 2), (0, 0, 0))
        image.putpixel((0, 0), (255, 0, 0))  # верхний левый угол — красный
        data = dib_bytes(image)

        stride = 8
        top_row = data[40:]
        bottom_row = data[40 + stride :]
        self.assertEqual(top_row[0:3], b"\x00\x00\x00", "в DIB последняя строка — нижняя")
        self.assertEqual(bottom_row[0:3], b"\x00\x00\xff", "красный должен стать BGR")


class ExplorerTests(unittest.TestCase):
    def test_url_to_path(self) -> None:
        self.assertEqual(
            explorer.url_to_path("file:///D:/_Wibe/ScreenShotTool"),
            explorer.normalize_path("D:\\_Wibe\\ScreenShotTool"),
        )

    def test_url_to_path_unicode(self) -> None:
        self.assertEqual(
            explorer.url_to_path("file:///D:/%D0%9F%D0%B0%D0%BF%D0%BA%D0%B0"),
            explorer.normalize_path("D:\\Папка"),
        )

    def test_url_to_path_skips_web_urls(self) -> None:
        self.assertEqual(explorer.url_to_path("https://example.com"), "")
        self.assertEqual(explorer.url_to_path(""), "")

    def test_find_window_returns_hwnd_or_none(self) -> None:
        folder = Path(tempfile.gettempdir()) / "definitely-not-open-folder"
        self.assertIsNone(explorer.find_window(folder))

    def test_open_windows_format(self) -> None:
        for hwnd, path in explorer.open_windows():
            self.assertIsInstance(hwnd, int)
            self.assertGreater(hwnd, 0)
            self.assertTrue(path)
            self.assertEqual(path, explorer.normalize_path(path))


class NotificationTests(unittest.TestCase):
    """Всплывающие уведомления трея можно отключить."""

    class _Recorder:
        def __init__(self) -> None:
            self.calls: List[Tuple[str, str]] = []

        def notify(self, message: str, title: str = "") -> None:
            self.calls.append((message, title))

    def _make_tray(self, show: bool) -> Tuple[TrayIcon, "NotificationTests._Recorder"]:
        with tempfile.TemporaryDirectory() as tmp:
            config = Config.load(Path(tmp) / "config.json")
        config.update({"show_notifications": show})
        app = types.SimpleNamespace(config=config)
        tray = TrayIcon(app)  # type: ignore[arg-type]
        recorder = self._Recorder()
        tray._icon = recorder  # type: ignore[assignment]
        return tray, recorder

    def test_notification_is_skipped_when_disabled(self) -> None:
        tray, recorder = self._make_tray(show=False)
        tray.notify("Снимок сохранён", "ScreenShot Tool")
        self.assertEqual(recorder.calls, [], "при выключенных уведомлениях трей молчит")

    def test_notification_is_shown_when_enabled(self) -> None:
        tray, recorder = self._make_tray(show=True)
        tray.notify("Снимок сохранён", "ScreenShot Tool")
        self.assertEqual(recorder.calls, [("Снимок сохранён", "ScreenShot Tool")])


if __name__ == "__main__":
    unittest.main()
