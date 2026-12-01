"""Проводник Windows: показать снимок, активировать уже открытую папку.

Если папка со снимками уже открыта в проводнике, новое окно не создаётся —
найденное окно разворачивается и выводится на передний план. Для поиска
используется COM-объект ``ShellWindows`` (он же ``shell.Windows`` в скриптах),
который отдаёт список открытых окон вместе с их путями.
"""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import urllib.parse
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, List, Optional, Tuple

LOGGER = logging.getLogger(__name__)

SW_RESTORE = 9
CLSCTX_LOCAL_SERVER = 0x4
CLSCTX_INPROC_SERVER = 0x1
COINIT_APARTMENTTHREADED = 0x2

CLSID_SHELL_WINDOWS = "{9BA05972-F6A8-11CF-A442-00A0C90A8F39}"
IID_IDISPATCH = "{00020400-0000-0000-C000-000000000046}"
IID_NULL = "{00000000-0000-0000-0000-000000000000}"

DISPATCH_METHOD = 1
DISPATCH_PROPERTYGET = 2

VT_I4 = 3
VT_BSTR = 8
VT_DISPATCH = 9

#: Типы VARIANT, из которых можно достать целое число
_INTEGER_VT = {2, 3, 4, 18, 19, 20, 21}
_BYREF_INTEGER_VT = {0x4002, 0x4003, 0x4004, 0x4014, 0x4015}

_IS_WINDOWS = os.name == "nt"


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    def __init__(self, text: str) -> None:
        super().__init__()
        ole32 = _ole32()
        if ole32 is None or ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(self)) != 0:
            raise OSError(f"Некорректный идентификатор COM: {text}")


class _VARIANT(ctypes.Structure):
    """Упрощённый VARIANT: нам нужны только I4, BSTR и IDispatch."""

    _fields_ = [
        ("vt", ctypes.c_uint16),
        ("reserved1", ctypes.c_uint16),
        ("reserved2", ctypes.c_uint16),
        ("reserved3", ctypes.c_uint16),
        ("value", ctypes.c_int64),
        ("padding", ctypes.c_int64),
    ]


class _DISPPARAMS(ctypes.Structure):
    _fields_ = [
        ("rgvarg", ctypes.POINTER(_VARIANT)),
        ("rgdispidNamedArgs", ctypes.POINTER(ctypes.c_long)),
        ("cArgs", ctypes.c_uint),
        ("cNamedArgs", ctypes.c_uint),
    ]


class _EXCEPINFO(ctypes.Structure):
    _fields_ = [
        ("wCode", ctypes.c_uint16),
        ("wReserved", ctypes.c_uint16),
        ("bstrSource", ctypes.c_void_p),
        ("bstrDescription", ctypes.c_void_p),
        ("bstrHelpFile", ctypes.c_void_p),
        ("dwHelpContext", ctypes.c_uint32),
        ("pvReserved", ctypes.c_void_p),
        ("pfnDeferredFillIn", ctypes.c_void_p),
        ("scode", ctypes.c_long),
    ]

_OLE32: Optional[object] = None


def _ole32() -> Optional[object]:
    """ole32.dll с настроенными прототипами (или ``None`` вне Windows)."""
    global _OLE32
    if not _IS_WINDOWS:
        return None
    if _OLE32 is None:
        ole32 = ctypes.OleDLL("ole32")
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoUninitialize.argtypes = []
        ole32.CoUninitialize.restype = None
        ole32.CoCreateInstance.argtypes = [
            ctypes.POINTER(_GUID),
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(_GUID),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        ole32.CoCreateInstance.restype = ctypes.c_long
        ole32.CLSIDFromString.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(_GUID)]
        ole32.CLSIDFromString.restype = ctypes.c_long
        _OLE32 = ole32
    return _OLE32


@contextmanager
def _com() -> Iterator[bool]:
    """Инициализирует COM в текущем потоке.

    Внутри отдаёт ``True``, если COM готов к работе.
    """
    ole32 = _ole32()
    if ole32 is None:
        yield False
        return

    result = int(ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED))
    #: S_OK (0) и S_FALSE (1) — инициализация наша; RPC_E_CHANGED_MODE (0x80010106)
    #: означает, что поток уже инициализирован иначе — работать всё равно можно.
    owns_init = result in (0, 1)
    try:
        yield True
    finally:
        if owns_init:
            ole32.CoUninitialize()


def _method(interface: ctypes.c_void_p, index: int, restype: object, argtypes: tuple) -> object:
    vtbl = ctypes.cast(interface, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    prototype = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    return prototype(vtbl[index])


def _call(interface: ctypes.c_void_p, index: int, restype: object, argtypes: tuple, *args: object) -> object:
    return _method(interface, index, restype, argtypes)(interface, *args)


def _release(interface: ctypes.c_void_p) -> None:
    try:
        _call(interface, 2, ctypes.c_ulong, ())
    except Exception:  # noqa: BLE001 - освобождение не должно ломать сценарий
        LOGGER.debug("Не удалось освободить COM-объект", exc_info=True)


def _get_dispid(interface: ctypes.c_void_p, name: str) -> int:
    """DISPID свойства/метода по имени."""
    dispid = ctypes.c_long(-1)
    names = (ctypes.c_wchar_p * 1)(name)
    result = _call(
        interface,
        5,  # IDispatch::GetIDsOfNames
        ctypes.c_long,
        (
            ctypes.POINTER(_GUID),
            ctypes.POINTER(ctypes.c_wchar_p),
            ctypes.c_uint,
            ctypes.c_uint32,
            ctypes.POINTER(ctypes.c_long),
        ),
        ctypes.byref(_GUID(IID_NULL)),
        names,
        1,
        0,
        ctypes.byref(dispid),
    )
    if int(result) != 0:
        raise OSError(f"Свойство «{name}» не найдено (0x{int(result) & 0xFFFFFFFF:08X})")
    return dispid.value


def _invoke(interface: ctypes.c_void_p, name: str, *args: _VARIANT) -> _VARIANT:
    """Читает свойство или вызывает метод COM-объекта через IDispatch."""
    dispid = _get_dispid(interface, name)

    buffer = (_VARIANT * max(1, len(args)))()
    for position, argument in enumerate(reversed(args)):
        buffer[position] = argument
    params = _DISPPARAMS(buffer, None, len(args), 0)

    result = _VARIANT()
    exception = _EXCEPINFO()
    argument_error = ctypes.c_uint(0)
    hresult = _call(
        interface,
        6,  # IDispatch::Invoke
        ctypes.c_long,
        (
            ctypes.c_long,
            ctypes.POINTER(_GUID),
            ctypes.c_uint32,
            ctypes.c_uint16,
            ctypes.POINTER(_DISPPARAMS),
            ctypes.POINTER(_VARIANT),
            ctypes.POINTER(_EXCEPINFO),
            ctypes.POINTER(ctypes.c_uint),
        ),
        dispid,
        ctypes.byref(_GUID(IID_NULL)),
        0,
        DISPATCH_METHOD | DISPATCH_PROPERTYGET,
        ctypes.byref(params),
        ctypes.byref(result),
        ctypes.byref(exception),
        ctypes.byref(argument_error),
    )
    if int(hresult) != 0:
        raise OSError(
            f"Вызов «{name}» не удался (0x{int(hresult) & 0xFFFFFFFF:08X}, "
            f"argErr={argument_error.value})"
        )
    return result


def _variant_i4(value: int) -> _VARIANT:
    variant = _VARIANT()
    variant.vt = VT_I4
    variant.value = int(value)
    return variant


def _variant_int(variant: _VARIANT) -> int:
    """Целое из VARIANT (HWND приходит как VT_I8, Count — как VT_I4)."""
    if variant.vt in _BYREF_INTEGER_VT and variant.value:
        try:
            return int(ctypes.cast(ctypes.c_void_p(variant.value), ctypes.POINTER(ctypes.c_int64))[0])
        except (ValueError, TypeError):  # pragma: no cover - защита от мусора
            return 0
    if variant.vt in _INTEGER_VT:
        return int(variant.value)
    return 0


_OLEAUT32: Optional[object] = None


def _oleaut32() -> Optional[object]:
    """oleaut32.dll с прототипами (для освобождения BSTR)."""
    global _OLEAUT32
    if not _IS_WINDOWS:
        return None
    if _OLEAUT32 is None:
        oleaut32 = ctypes.OleDLL("oleaut32")
        oleaut32.SysFreeString.argtypes = [ctypes.c_void_p]
        oleaut32.SysFreeString.restype = None
        _OLEAUT32 = oleaut32
    return _OLEAUT32


def _variant_text(variant: _VARIANT) -> str:
    """Текст из BSTR, с освобождением строки."""
    if variant.vt != VT_BSTR or not variant.value:
        return ""
    try:
        return str(ctypes.wstring_at(variant.value))
    finally:
        oleaut32 = _oleaut32()
        if oleaut32 is not None:
            try:
                oleaut32.SysFreeString(ctypes.c_void_p(variant.value))
            except Exception:  # noqa: BLE001 - утечка одной строки не критична
                LOGGER.debug("Не удалось освободить BSTR", exc_info=True)


def _create_shell_windows() -> Optional[ctypes.c_void_p]:
    """Экземпляр COM-объекта ``ShellWindows``."""
    ole32 = _ole32()
    if ole32 is None:
        return None
    pointer = ctypes.c_void_p()
    result = int(
        ole32.CoCreateInstance(
            ctypes.byref(_GUID(CLSID_SHELL_WINDOWS)),
            None,
            CLSCTX_LOCAL_SERVER | CLSCTX_INPROC_SERVER,
            ctypes.byref(_GUID(IID_IDISPATCH)),
            ctypes.byref(pointer),
        )
    )
    if result != 0 or not pointer.value:
        raise OSError(f"ShellWindows недоступен (0x{result & 0xFFFFFFFF:08X})")
    return pointer


def normalize_path(path: object) -> str:
    """Приводит путь к виду, пригодному для сравнения."""
    if not path:
        return ""
    try:
        return os.path.normcase(os.path.normpath(str(path)))
    except (TypeError, ValueError):
        return ""


def url_to_path(url: str) -> str:
    """``file:///D:/Папка`` → ``d:\\папка`` (в нормализованном виде)."""
    if not url:
        return ""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "file":
        return ""
    path = urllib.parse.unquote(parsed.path)
    if parsed.netloc:
        path = f"//{parsed.netloc}{path}"
    elif path.startswith("/") and len(path) > 2 and path[2] == ":":
        path = path[1:]  # /D:/dir → D:/dir
    return normalize_path(path.replace("/", "\\"))


def open_windows() -> List[Tuple[int, str]]:
    """Открытые окна проводника: список ``(hwnd, нормализованный путь)``."""
    windows: List[Tuple[int, str]] = []
    if not _IS_WINDOWS:
        return windows

    try:
        with _com() as ready:
            if not ready:
                return windows
            shell_windows = _create_shell_windows()
            if shell_windows is None:
                return windows
            try:
                count = _variant_int(_invoke(shell_windows, "Count"))
                for index in range(max(0, count)):
                    item = _invoke(shell_windows, "Item", _variant_i4(index))
                    if item.vt != VT_DISPATCH or not item.value:
                        continue
                    window = ctypes.c_void_p(item.value)
                    try:
                        hwnd = _variant_int(_invoke(window, "HWND"))
                        folder = url_to_path(_variant_text(_invoke(window, "LocationURL")))
                        if hwnd and folder:
                            windows.append((hwnd, folder))
                    except OSError as exc:
                        LOGGER.debug("Окно проводника пропущено: %s", exc)
                    finally:
                        _release(window)
            finally:
                _release(shell_windows)
    except OSError as exc:
        LOGGER.debug("Не удалось перечислить окна проводника: %s", exc)
    return windows


def find_window(folder: object) -> Optional[int]:
    """HWND уже открытого окна проводника с указанной папкой."""
    target = normalize_path(folder)
    if not target:
        return None
    for hwnd, path in open_windows():
        if normalize_path(path) == target:
            return hwnd
    return None


_WIN32: Optional[Tuple[object, object]] = None


def _win32() -> "Tuple[object, object] | Tuple[None, None]":
    """user32/kernel32 с прототипами (или ``(None, None)`` вне Windows)."""
    global _WIN32
    if not _IS_WINDOWS:
        return None, None
    if _WIN32 is None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.ShowWindow.restype = ctypes.c_bool
        user32.IsIconic.argtypes = [ctypes.c_void_p]
        user32.IsIconic.restype = ctypes.c_bool
        user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        user32.SetForegroundWindow.restype = ctypes.c_bool
        user32.BringWindowToTop.argtypes = [ctypes.c_void_p]
        user32.BringWindowToTop.restype = ctypes.c_bool
        user32.GetForegroundWindow.argtypes = []
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        user32.GetWindowThreadProcessId.restype = ctypes.c_uint32
        user32.AttachThreadInput.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_bool]
        user32.AttachThreadInput.restype = ctypes.c_bool
        user32.SwitchToThisWindow.argtypes = [ctypes.c_void_p, ctypes.c_bool]
        user32.SwitchToThisWindow.restype = None

        kernel32.GetCurrentThreadId.argtypes = []
        kernel32.GetCurrentThreadId.restype = ctypes.c_uint32

        _WIN32 = (user32, kernel32)
    return _WIN32


def activate(hwnd: int) -> bool:
    """Разворачивает окно и выводит его на передний план."""
    if not hwnd:
        return False
    user32, kernel32 = _win32()
    if user32 is None or kernel32 is None:  # pragma: no cover - только Windows
        return False

    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)

    if user32.SetForegroundWindow(hwnd):
        user32.BringWindowToTop(hwnd)
        return True

    # Windows не всегда разрешает смену активного окна «из фона» —
    # временно присоединяемся к потоку текущего активного окна.
    foreground = user32.GetForegroundWindow() or 0
    foreground_thread = user32.GetWindowThreadProcessId(foreground, None) if foreground else 0
    current_thread = kernel32.GetCurrentThreadId()
    attached = False
    if foreground_thread and foreground_thread != current_thread:
        attached = bool(user32.AttachThreadInput(current_thread, foreground_thread, True))

    try:
        user32.BringWindowToTop(hwnd)
        result = bool(user32.SetForegroundWindow(hwnd))
    finally:
        if attached:
            user32.AttachThreadInput(current_thread, foreground_thread, False)

    if not result:
        user32.SwitchToThisWindow(hwnd, True)
        result = int(user32.GetForegroundWindow() or 0) == int(hwnd)
    return result


def _run(command: str) -> None:
    try:
        subprocess.Popen(command)
    except OSError as exc:
        LOGGER.warning("Не удалось запустить проводник: %s", exc)


def reveal(path: Path) -> None:
    """Показывает файл в проводнике, используя уже открытое окно папки."""
    path = Path(path)
    folder = path.parent

    hwnd = find_window(folder)
    if hwnd and activate(hwnd):
        LOGGER.info("Проводник уже открыт на %s — окно активировано", folder)
        return

    _run(f'explorer /select,"{path}"')


def open_folder(folder: Path) -> None:
    """Открывает папку (или активирует уже открытую)."""
    folder = Path(folder)

    hwnd = find_window(folder)
    if hwnd and activate(hwnd):
        LOGGER.info("Папка %s уже открыта — окно активировано", folder)
        return

    _run(f'explorer "{folder}"')

