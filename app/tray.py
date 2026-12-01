"""Иконка в системном трее (pystray)."""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING, Optional

import pystray
from PIL import Image, ImageDraw

if TYPE_CHECKING:  # pragma: no cover
    from .application import Application

LOGGER = logging.getLogger(__name__)


def create_icon_image(size: int = 64) -> Image.Image:
    """Рисует иконку «рамка выделения» программно — без внешних файлов."""
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    draw.rounded_rectangle((2, 2, size - 3, size - 3), radius=14, fill=(30, 90, 180, 255))

    inset = int(size * 0.24)
    # Рамка будущего снимка
    draw.rectangle((inset, inset, size - inset - 1, size - inset - 1), outline="white", width=3)
    # «Уголки» выделения
    corner = int(size * 0.16)
    accent = (255, 196, 0, 255)
    draw.line((inset, inset, inset + corner, inset), fill=accent, width=4)
    draw.line((inset, inset, inset, inset + corner), fill=accent, width=4)
    draw.line((size - inset - 1, size - inset - 1, size - inset - 1 - corner, size - inset - 1), fill=accent, width=4)
    draw.line((size - inset - 1, size - inset - 1, size - inset - 1, size - inset - 1 - corner), fill=accent, width=4)
    return image


class TrayIcon:
    """Иконка в трее: меню режимов, настройки, выход."""

    def __init__(self, app: "Application", title: str = "ScreenShot Tool") -> None:
        self._app = app
        self._title = title
        self._icon = pystray.Icon(
            "screenshot_tool",
            create_icon_image(),
            title,
            menu=self._build_menu(),
        )
        self._thread: Optional[threading.Thread] = None

    # ------------------------------------------------------------------ меню
    def _build_menu(self) -> pystray.Menu:
        app = self._app
        return pystray.Menu(
            pystray.MenuItem(
                lambda _item: f"Весь экран        {app.hotkey_label('full')}",
                lambda _icon=None, _item=None: app.request_mode("full"),
            ),
            pystray.MenuItem(
                lambda _item: f"Активное окно     {app.hotkey_label('window')}",
                lambda _icon=None, _item=None: app.request_mode("window"),
            ),
            pystray.MenuItem(
                lambda _item: f"Область           {app.hotkey_label('region')}",
                lambda _icon=None, _item=None: app.request_mode("region"),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                "Настройки…",
                lambda _icon=None, _item=None: app.request_settings(),
                default=True,
            ),
            pystray.MenuItem(
                "Открыть папку сохранения",
                lambda _icon=None, _item=None: app.request_open_folder(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Выход", lambda _icon=None, _item=None: app.request_quit()),
        )

    # ------------------------------------------------------------------ цикл
    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="tray", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            self._icon.run()
        except Exception:  # noqa: BLE001
            LOGGER.exception("Иконка трея остановлена из-за ошибки")

    def refresh(self) -> None:
        """Обновляет подписи меню после смены настроек."""
        try:
            self._icon.update_menu()
        except Exception:  # noqa: BLE001
            LOGGER.debug("Не удалось обновить меню трея", exc_info=True)

    def notifications_enabled(self) -> bool:
        """Включены ли всплывающие уведомления в настройках."""
        try:
            return bool(self._app.config.show_notifications)
        except Exception:  # noqa: BLE001 - конфиг не должен ломать уведомления
            return False

    def notify(self, message: str, title: Optional[str] = None) -> None:
        """Показывает уведомление, если они не отключены в настройках."""
        if not self.notifications_enabled():
            LOGGER.debug("Уведомление отключено в настройках: %s", message)
            return
        try:
            self._icon.notify(message, title or self._title)
        except Exception:  # noqa: BLE001 - уведомления не критичны
            LOGGER.debug("Уведомление трея недоступно", exc_info=True)

    def stop(self) -> None:
        try:
            self._icon.stop()
        except Exception:  # noqa: BLE001
            LOGGER.debug("Не удалось остановить иконку трея", exc_info=True)
