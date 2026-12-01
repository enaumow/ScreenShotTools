"""Главный класс приложения: связывает трей, хоткеи, захват и настройки."""

from __future__ import annotations

import logging
import threading
import time
import tkinter as tk
from typing import Any, Dict, List, Optional, Tuple

from . import win32util
from .capture import ScreenCapturer
from .clipboard import copy_image
from .config import BASE_DIR, Config
from .dispatcher import Dispatcher
from .hotkeys import HotkeyManager, format_combo
from .logging_setup import setup_logging
from .overlay import Box, RegionOverlay
from .settings_window import SettingsWindow
from .storage import Storage
from .tray import TrayIcon

LOGGER = logging.getLogger(__name__)

MODE_TITLES = {
    "full": "Весь экран",
    "window": "Активное окно",
    "region": "Область",
}


class Application:
    """Собирает все подсистемы и управляет их жизненным циклом."""

    def __init__(self) -> None:
        self.config = Config.load()

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("ScreenShot Tool")

        self.dispatcher = Dispatcher(self.root)
        self.capturer = ScreenCapturer()
        self.storage = Storage(self.config)
        self.hotkeys = HotkeyManager()
        self.tray = TrayIcon(self)
        self.settings: Optional[SettingsWindow] = None

        self._overlay: Optional[RegionOverlay] = None
        self._busy = False
        self._shutting_down = False
        self._hotkeys_suspended = False

    # ================================================================ запуск
    def run(self) -> None:
        try:
            self.storage.ensure_folder()
        except OSError as exc:
            LOGGER.error("Папка сохранения недоступна: %s", exc)
            self.tray.notify(f"Папка сохранения недоступна: {exc}")

        self.dispatcher.start()
        self._register_hotkeys()

        self.tray.start()
        LOGGER.info("ScreenShot Tool запущен, папка сохранения: %s", self.config.save_dir)
        self.root.mainloop()

    # ================================================================ хоткеи
    def _register_hotkeys(self) -> Dict[str, str]:
        """Регистрирует хоткеи из конфига, возвращает ошибки по режимам."""
        _registered, errors = self.hotkeys.register(self.config.hotkeys, self._on_hotkey)
        for mode, message in errors.items():
            LOGGER.warning("Хоткей «%s» не назначен: %s", MODE_TITLES.get(mode, mode), message)
        return errors

    def suspend_hotkeys(self) -> None:
        """Временно отключает глобальные хоткеи (пока пользователь вводит новую комбинацию).

        Иначе нажатие «старой» комбинации прямо в окне настроек запускало бы снимок.
        """
        if self._hotkeys_suspended:
            return
        self._hotkeys_suspended = True
        self.hotkeys.unregister_all()
        LOGGER.debug("Глобальные хоткеи временно отключены")

    def resume_hotkeys(self) -> None:
        """Возвращает глобальные хоткеи после записи комбинации."""
        if not self._hotkeys_suspended:
            return
        self._hotkeys_suspended = False
        self._register_hotkeys()
        LOGGER.debug("Глобальные хоткеи включены заново")

    def _on_hotkey(self, mode: str) -> None:
        """Вызывается из потока библиотеки keyboard."""
        self.dispatcher.call_soon(self._handle_mode, mode)

    def _handle_mode(self, mode: str) -> None:
        """Запуск режима съёмки (в главном потоке)."""
        if self._shutting_down:
            return
        if mode not in MODE_TITLES:
            LOGGER.warning("Неизвестный режим: %s", mode)
            return
        if self._busy:
            self.tray.notify("Снимок уже выполняется — дождитесь завершения")
            return

        self._busy = True
        try:
            if mode == "region":
                self._open_region_overlay()
            else:
                self._start_capture(mode)
        except Exception:  # noqa: BLE001
            self._busy = False
            LOGGER.exception("Не удалось запустить режим %s", mode)

    # ================================================================ область
    def _open_region_overlay(self) -> None:
        left, top, width, height = self.capturer.virtual_screen()
        self._overlay = RegionOverlay(
            self.root,
            on_done=self._on_region_done,
            on_cancel=self._on_region_cancel,
            confirm=self.config.region_confirm,
            virtual_screen=(left, top, width, height),
        )
        self._overlay.show()

    def _on_region_done(self, box: Box) -> None:
        self._overlay = None
        self._start_capture("region", box)

    def _on_region_cancel(self) -> None:
        self._overlay = None
        self._busy = False

    # ================================================================ захват
    def _start_capture(self, mode: str, box: Optional[Box] = None) -> None:
        thread = threading.Thread(
            target=self._capture_worker,
            args=(mode, box),
            name=f"capture-{mode}",
            daemon=True,
        )
        thread.start()

    def _capture_worker(self, mode: str, box: Optional[Box]) -> None:
        """Выполняется в отдельном потоке: захват, сохранение, проводник."""
        try:
            if mode == "region":
                # Даём оверлею исчезнуть, иначе он попадёт в снимок.
                time.sleep(0.15)
            elif mode == "window":
                # Пользователь должен успеть переключиться на нужное окно.
                time.sleep(self.config.window_capture_delay)

            if mode == "full":
                result = self.capturer.capture_full()
            elif mode == "region":
                if box is None:
                    raise ValueError("Не переданы координаты области")
                result = self.capturer.capture_region(box)
            elif mode == "window":
                result = self.capturer.capture_window()
            else:  # pragma: no cover - защита от опечаток
                raise ValueError(f"Неизвестный режим: {mode}")

            path = self.storage.save_image(result.image, mode)

            copied = False
            if self.config.copy_to_clipboard:
                try:
                    copied = copy_image(result.image)
                except Exception as exc:  # noqa: BLE001 - буфер не должен ломать снимок
                    LOGGER.warning("Не удалось скопировать снимок в буфер обмена: %s", exc)

            if self.config.open_folder_after_save:
                Storage.reveal(path)

            suffix = ", в буфере обмена" if copied else ""
            self.tray.notify(f"{result.description} — {path.name}{suffix}", "Снимок сохранён")
            LOGGER.info(
                "Снимок (%s) сохранён: %s%s",
                result.description,
                path,
                " (скопирован в буфер обмена)" if copied else "",
            )
        except Exception as exc:  # noqa: BLE001 - любая ошибка не должна убивать программу
            LOGGER.exception("Ошибка захвата (%s)", mode)
            self.tray.notify(f"Не удалось сделать снимок: {exc}", "ScreenShot Tool")
        finally:
            self.dispatcher.call_soon(self._release_busy)

    def _release_busy(self) -> None:
        self._busy = False

    # ================================================================ настройки
    def hotkey_label(self, mode: str) -> str:
        return format_combo(self.config.hotkeys.get(mode, ""))

    def apply_settings(self, values: Dict[str, Any]) -> Tuple[bool, List[str]]:
        """Применяет новые настройки без перезапуска (хоткеи — сразу)."""
        errors: List[str] = []
        previous_hotkeys = self.config.hotkeys
        self.config.update(values)

        try:
            folder = self.config.save_dir
            folder.mkdir(parents=True, exist_ok=True)
            probe = folder / ".screenshot_tool_write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError as exc:
            errors.append(f"Папка сохранения недоступна для записи: {exc}")

        try:
            self.config.save()
        except OSError as exc:
            errors.append(f"Не удалось сохранить config.json: {exc}")

        # Пока пользователь записывает новую комбинацию, хоткеи отключены —
        # регистрировать их заново в этот момент нельзя.
        if not self._hotkeys_suspended and self.config.hotkeys != previous_hotkeys:
            for mode, message in self._register_hotkeys().items():
                errors.append(f"«{MODE_TITLES.get(mode, mode)}»: {message}")

        try:
            self.storage.enforce_limit()
        except OSError as exc:
            errors.append(f"Не удалось применить лимит файлов: {exc}")

        self.tray.refresh()
        LOGGER.info("Настройки применены: %s", self.config.as_dict())
        return (not errors, errors)

    def _open_settings(self) -> None:
        if self._shutting_down:
            return
        if self.settings is None:
            self.settings = SettingsWindow(self)
        self.settings.open()

    # ================================================================ запросы из трея
    def request_mode(self, mode: str) -> None:
        self.dispatcher.call_soon(self._handle_mode, mode)

    def request_settings(self) -> None:
        self.dispatcher.call_soon(self._open_settings)

    def request_open_folder(self) -> None:
        self.dispatcher.call_soon(self._open_folder)

    def request_quit(self) -> None:
        self.dispatcher.call_soon(self.shutdown)

    def _open_folder(self) -> None:
        try:
            self.storage.open_folder()
        except OSError as exc:
            LOGGER.warning("Не удалось открыть папку: %s", exc)
            self.tray.notify(f"Не удалось открыть папку: {exc}")

    # ================================================================ завершение
    def shutdown(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        LOGGER.info("Завершение работы ScreenShot Tool")

        try:
            self.hotkeys.unregister_all()
        except Exception:  # noqa: BLE001
            LOGGER.debug("Ошибка при снятии хоткеев", exc_info=True)

        try:
            self.tray.stop()
        except Exception:  # noqa: BLE001
            LOGGER.debug("Ошибка при остановке трея", exc_info=True)

        self.dispatcher.stop()

        if self.settings is not None:
            try:
                self.settings.close()
            except Exception:  # noqa: BLE001
                pass

        try:
            self.root.quit()
            self.root.destroy()
        except tk.TclError:
            pass


def run() -> int:
    """Точка входа приложения (вызывается из main.py)."""
    win32util.enable_dpi_awareness()
    log_path = setup_logging(BASE_DIR)
    logger = logging.getLogger("application")
    logger.info("Запуск ScreenShot Tool (лог: %s)", log_path)

    app = Application()
    try:
        app.run()
    except Exception:  # noqa: BLE001
        logger.exception("Критическая ошибка приложения")
        return 1
    return 0
