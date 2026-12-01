"""Окно настроек (tkinter + ttk).

Особенности:

* горячие клавиши не набираются текстом — поле «слушает» клавиатуру и
  запоминает нажатое сочетание (см. :mod:`app.hotkey_field`);
* любое изменение сразу (через небольшую паузу) применяется и сохраняется
  в ``config.json`` — кнопки «Сохранить» нет, есть только «Закрыть».
"""

from __future__ import annotations

import logging
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

from .hotkey_field import HotkeyField
from .hotkeys import HotkeyError, format_combo
from .hotkeys import validate as validate_hotkey

if TYPE_CHECKING:  # pragma: no cover
    from .application import Application

LOGGER = logging.getLogger(__name__)

#: Пауза после последнего изменения, по истечении которой настройки сохраняются
AUTOSAVE_DELAY_MS = 500

STATUS_NEUTRAL = "#555555"
STATUS_OK = "#177245"
STATUS_ERROR = "#b00020"


class SettingsWindow:
    """Единственное окно настроек (открывается из трея)."""

    MODES = (
        ("full", "Весь экран"),
        ("window", "Активное окно"),
        ("region", "Произвольная область"),
    )

    def __init__(self, app: "Application") -> None:
        self._app = app
        self._window: Optional[tk.Toplevel] = None
        self._hotkey_vars: Dict[str, tk.StringVar] = {}
        self._hotkey_fields: List[HotkeyField] = []
        self._dir_var: Optional[tk.StringVar] = None
        self._max_var: Optional[tk.IntVar] = None
        self._delay_var: Optional[tk.DoubleVar] = None
        self._open_var: Optional[tk.BooleanVar] = None
        self._clipboard_var: Optional[tk.BooleanVar] = None
        self._notify_var: Optional[tk.BooleanVar] = None
        self._confirm_var: Optional[tk.BooleanVar] = None
        self._status_var: Optional[tk.StringVar] = None
        self._status_label: Optional[ttk.Label] = None
        self._save_job: Optional[str] = None
        self._hotkeys_suspended = False

    # ------------------------------------------------------------------ открытие
    def open(self) -> None:
        if self._window is not None and self._window.winfo_exists():
            self._window.deiconify()
            self._window.lift()
            self._window.focus_force()
            return
        self._build()

    # ------------------------------------------------------------------ построение
    def _build(self) -> None:
        config = self._app.config

        win = tk.Toplevel(self._app.root)
        self._window = win
        win.title("ScreenShot Tool — настройки")
        win.resizable(False, False)
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.bind("<Escape>", lambda _event: self.close())

        container = ttk.Frame(win, padding=16)
        container.pack(fill="both", expand=True)
        container.columnconfigure(1, weight=1)

        row = 0
        ttk.Label(
            container, text="Горячие клавиши", font=("Segoe UI", 11, "bold")
        ).grid(row=row, column=0, columnspan=3, sticky="w", pady=(0, 8))
        row += 1

        hotkeys = config.hotkeys
        for mode, title in self.MODES:
            ttk.Label(container, text=f"{title}:").grid(row=row, column=0, sticky="w", pady=2)
            var = tk.StringVar(value=hotkeys.get(mode, ""))
            field = HotkeyField(
                container,
                var,
                on_capture_start=self._suspend_hotkeys,
                on_capture_end=self._resume_hotkeys,
                on_commit=self._make_hotkey_validator(mode),
                on_error=self._report_error,
            )
            field.grid(row=row, column=1, sticky="w", padx=(8, 8), pady=2)
            var.trace_add("write", self._on_change)
            self._hotkey_vars[mode] = var
            self._hotkey_fields.append(field)
            row += 1

        ttk.Label(
            container,
            text=(
                "Нажмите на поле — и введите комбинацию на клавиатуре (например, Ctrl+Alt+F).\n"
                "Комбинации с клавишей Win система перехватывает — их лучше не использовать."
            ),
            foreground=STATUS_NEUTRAL,
            wraplength=440,
            justify="left",
        ).grid(row=row, column=0, columnspan=3, sticky="w", pady=(4, 10))
        row += 1

        ttk.Separator(container).grid(row=row, column=0, columnspan=3, sticky="ew", pady=8)
        row += 1

        ttk.Label(container, text="Папка сохранения:").grid(row=row, column=0, sticky="w", pady=2)
        self._dir_var = tk.StringVar(value=str(config.save_dir))
        dir_entry = ttk.Entry(container, textvariable=self._dir_var, width=44)
        dir_entry.grid(row=row, column=1, sticky="we", padx=(8, 8), pady=2)
        # Папку применяем после того, как пользователь закончил ввод,
        # иначе половина пути создавала бы папки на диске.
        dir_entry.bind("<Return>", lambda _event: self._autosave_now())
        dir_entry.bind("<FocusOut>", lambda _event: self._autosave_now())
        ttk.Button(container, text="Обзор…", command=self._browse).grid(row=row, column=2, sticky="w")
        row += 1

        ttk.Label(container, text="Лимит файлов (0 — без лимита):").grid(
            row=row, column=0, sticky="w", pady=2
        )
        self._max_var = tk.IntVar(value=config.max_files)
        ttk.Spinbox(
            container, from_=0, to=100000, textvariable=self._max_var, width=10
        ).grid(row=row, column=1, sticky="w", padx=(8, 8), pady=2)
        self._max_var.trace_add("write", self._on_change)
        row += 1

        ttk.Label(container, text="Задержка для «Окна», сек:").grid(
            row=row, column=0, sticky="w", pady=2
        )
        self._delay_var = tk.DoubleVar(value=config.window_capture_delay)
        ttk.Spinbox(
            container, from_=0.0, to=30.0, increment=0.5, textvariable=self._delay_var, width=10
        ).grid(row=row, column=1, sticky="w", padx=(8, 8), pady=2)
        self._delay_var.trace_add("write", self._on_change)
        row += 1

        self._clipboard_var = tk.BooleanVar(value=config.copy_to_clipboard)
        self._check(container, "Копировать снимок в буфер обмена", self._clipboard_var, row)
        row += 1

        self._open_var = tk.BooleanVar(value=config.open_folder_after_save)
        self._check(
            container,
            "Открывать папку с выделенным файлом после сохранения",
            self._open_var,
            row,
        )
        row += 1

        self._notify_var = tk.BooleanVar(value=config.show_notifications)
        self._check(
            container,
            "Показывать уведомления Windows о снимках",
            self._notify_var,
            row,
        )
        row += 1

        self._confirm_var = tk.BooleanVar(value=config.region_confirm)
        self._check(
            container,
            "Подтверждать область кнопкой «Сделать» (иначе снимок сразу после отпускания мыши)",
            self._confirm_var,
            row,
        )
        row += 1

        footer = ttk.Frame(container)
        footer.grid(row=row, column=0, columnspan=3, sticky="ew", pady=(14, 0))
        footer.columnconfigure(0, weight=1)

        self._status_var = tk.StringVar(value="Изменения сохраняются автоматически")
        self._status_label = ttk.Label(
            footer,
            textvariable=self._status_var,
            foreground=STATUS_NEUTRAL,
            wraplength=330,
            justify="left",
        )
        self._status_label.grid(row=0, column=0, sticky="w")
        ttk.Button(footer, text="Закрыть", command=self.close).grid(row=0, column=1, sticky="e")

        win.update_idletasks()
        self._center(win)
        win.lift()
        win.focus_force()

    def _check(
        self,
        container: ttk.Frame,
        text: str,
        variable: tk.BooleanVar,
        row: int,
    ) -> None:
        """Чекбокс, изменение которого сразу попадает в автосохранение."""
        ttk.Checkbutton(container, text=text, variable=variable).grid(
            row=row, column=0, columnspan=3, sticky="w", pady=2
        )
        variable.trace_add("write", self._on_change)

    @staticmethod
    def _center(win: tk.Toplevel) -> None:
        width = win.winfo_reqwidth()
        height = win.winfo_reqheight()
        x = max(0, (win.winfo_screenwidth() - width) // 2)
        y = max(0, (win.winfo_screenheight() - height) // 3)
        win.geometry(f"+{x}+{y}")


    # ------------------------------------------------------------------ действия
    def _browse(self) -> None:
        if self._dir_var is None:
            return
        initial = self._dir_var.get().strip() or str(Path.home())
        folder = filedialog.askdirectory(
            parent=self._window,
            initialdir=initial,
            title="Папка для сохранения скриншотов",
        )
        if folder:
            self._dir_var.set(folder)
            self._autosave_now()

    def _make_hotkey_validator(self, mode: str):
        """Проверяет, что комбинация не занята другим режимом."""

        def validator(combo: str) -> Optional[str]:
            for other_mode, title in self.MODES:
                if other_mode == mode:
                    continue
                other = self._hotkey_vars.get(other_mode)
                if other is not None and (other.get() or "").strip() == combo:
                    return f"{format_combo(combo)} уже назначена для «{title}»"
            return None

        return validator

    # --------------------------------------------------- пауза глобальных хоткеев
    def _suspend_hotkeys(self) -> None:
        """Пока пользователь вводит комбинацию, глобальные хоткеи выключены."""
        self._hotkeys_suspended = True
        self._cancel_pending()
        self._set_status("Хоткеи временно отключены — нажмите комбинацию", STATUS_NEUTRAL)
        try:
            self._app.suspend_hotkeys()
        except Exception:  # noqa: BLE001 - не критично для работы окна
            LOGGER.debug("Не удалось приостановить хоткеи", exc_info=True)

    def _resume_hotkeys(self) -> None:
        if not self._hotkeys_suspended:
            return
        self._hotkeys_suspended = False
        try:
            self._app.resume_hotkeys()
        except Exception:  # noqa: BLE001
            LOGGER.debug("Не удалось вернуть хоткеи", exc_info=True)
        self._autosave_now()

    # ------------------------------------------------------------ автосохранение
    def _on_change(self, *_args: Any) -> None:
        """Любое изменение полей планирует сохранение через небольшую паузу."""
        if self._window is None:
            return
        try:
            if not self._window.winfo_exists():
                return
        except tk.TclError:  # pragma: no cover - окно уже уничтожено
            return

        self._cancel_pending()
        try:
            self._save_job = self._window.after(AUTOSAVE_DELAY_MS, self._autosave)
        except tk.TclError:  # pragma: no cover
            self._save_job = None
        self._set_status("Сохраняем…", STATUS_NEUTRAL)

    def _autosave_now(self) -> None:
        self._cancel_pending()
        self._autosave()

    def _cancel_pending(self) -> None:
        job, self._save_job = self._save_job, None
        if job is None or self._window is None:
            return
        try:
            self._window.after_cancel(job)
        except tk.TclError:  # pragma: no cover
            pass

    def _autosave(self) -> None:
        """Проверяет значения, применяет их и пишет в ``config.json``."""
        self._save_job = None
        if self._window is None:
            return
        try:
            if not self._window.winfo_exists():
                return
        except tk.TclError:  # pragma: no cover
            return

        values, errors = self._collect()
        if errors:
            self._set_status("Не сохранено: " + "; ".join(errors), STATUS_ERROR)
            LOGGER.info("Настройки не сохранены: %s", "; ".join(errors))
            return

        _applied, problems = self._app.apply_settings(values)
        if problems:
            self._set_status(
                "Сохранено с замечаниями: " + "; ".join(problems),
                STATUS_ERROR,
            )
            return

        self._set_status(f"Сохранено в {time.strftime('%H:%M:%S')}", STATUS_OK)
        LOGGER.debug("Настройки сохранены автоматически")

    # ------------------------------------------------------------------ сбор данных
    def _collect(self) -> Tuple[Dict[str, Any], List[str]]:
        """Собирает значения из полей, возвращает (значения, список проблем)."""
        errors: List[str] = []
        hotkeys: Dict[str, str] = {}
        used: Dict[str, str] = {}

        for mode, title in self.MODES:
            raw = (self._hotkey_vars[mode].get() or "").strip()
            try:
                combo = validate_hotkey(raw)
            except HotkeyError as exc:
                errors.append(f"«{title}»: {exc}")
                continue
            if combo in used:
                errors.append(f"{format_combo(combo)} уже используется для «{used[combo]}»")
                continue
            used[combo] = title
            hotkeys[mode] = combo

        folder_text = (self._dir_var.get() if self._dir_var else "").strip()
        folder: Optional[Path] = None
        if not folder_text:
            errors.append("Укажите папку для сохранения")
        else:
            folder = Path(folder_text).expanduser()
            try:
                folder.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                errors.append(f"Не удалось открыть папку: {exc}")

        max_files = 0
        try:
            max_files = int(self._max_var.get()) if self._max_var is not None else 0
            if max_files < 0:
                errors.append("Лимит файлов не может быть отрицательным")
        except (tk.TclError, ValueError):
            errors.append("Лимит файлов должен быть целым числом")

        delay = 0.0
        try:
            delay = float(self._delay_var.get()) if self._delay_var is not None else 0.0
            if delay < 0:
                errors.append("Задержка не может быть отрицательной")
        except (tk.TclError, ValueError):
            errors.append("Задержка должна быть числом")

        values: Dict[str, Any] = {
            "hotkeys": hotkeys,
            "save_dir": str(folder) if folder is not None else folder_text,
            "max_files": max_files,
            "window_capture_delay": delay,
            "open_folder_after_save": bool(self._open_var.get()) if self._open_var else True,
            "copy_to_clipboard": bool(self._clipboard_var.get()) if self._clipboard_var else True,
            "show_notifications": bool(self._notify_var.get()) if self._notify_var else False,
            "region_confirm": bool(self._confirm_var.get()) if self._confirm_var else False,
        }
        return values, errors

    # ------------------------------------------------------------------ статус
    def _set_status(self, text: str, color: str = STATUS_NEUTRAL) -> None:
        if self._status_var is not None:
            try:
                self._status_var.set(text)
            except tk.TclError:  # pragma: no cover
                pass
        if self._status_label is not None:
            try:
                self._status_label.configure(foreground=color)
            except tk.TclError:  # pragma: no cover
                pass

    def _report_error(self, message: str) -> None:
        """Сообщение об отклонённой комбинации клавиш."""
        self._set_status(message, STATUS_ERROR)
        LOGGER.info("Комбинация отклонена: %s", message)

    # ------------------------------------------------------------------ закрытие
    def close(self) -> None:
        # Сначала завершаем запись комбинации: это вернёт глобальные хоткеи.
        for field in list(self._hotkey_fields):
            field.cancel_recording()
        self._hotkey_fields.clear()

        # Досохраняем то, что не успело попасть в config.json.
        self._cancel_pending()
        self._autosave()

        self._resume_hotkeys()

        window, self._window = self._window, None
        self._save_job = None
        if window is not None:
            try:
                window.destroy()
            except tk.TclError:  # pragma: no cover
                pass

