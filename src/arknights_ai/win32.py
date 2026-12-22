from __future__ import annotations

import ctypes
import os
import time
from pathlib import Path
from typing import Any

from PIL import ImageGrab

from .protocol import Action, ActionKind, InputStep, Observation, WindowInfo

GAME_TITLE = "明日方舟"
GAME_EXECUTABLE = "arknights.exe"
DEFAULT_SWIPE_DURATION_MS = 280
SWIPE_STEPS = 18

_KEY_CODES = {
    "esc": 0x1B,
    "escape": 0x1B,
    "enter": 0x0D,
    "return": 0x0D,
    "space": 0x20,
    "tab": 0x09,
    "backspace": 0x08,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "a": 0x41,
    "d": 0x44,
    "e": 0x45,
    "q": 0x51,
    "s": 0x53,
    "w": 0x57,
    "1": 0x31,
    "2": 0x32,
    "3": 0x33,
}


if os.name == "nt":
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

    class _Rect(ctypes.Structure):
        _fields_ = [
            ("left", wintypes.LONG),
            ("top", wintypes.LONG),
            ("right", wintypes.LONG),
            ("bottom", wintypes.LONG),
        ]

    class _Point(ctypes.Structure):
        _fields_ = [
            ("x", wintypes.LONG),
            ("y", wintypes.LONG),
        ]

    _enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _user32.EnumWindows.argtypes = (_enum_proc, wintypes.LPARAM)
    _user32.EnumWindows.restype = wintypes.BOOL
    _user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.GetWindowThreadProcessId.argtypes = (
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    )
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(_Rect))
    _user32.GetClientRect.restype = wintypes.BOOL
    _user32.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(_Point))
    _user32.ClientToScreen.restype = wintypes.BOOL
    _user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    _user32.ShowWindow.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = (wintypes.HWND,)
    _user32.IsIconic.restype = wintypes.BOOL
    _user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
    _user32.SetForegroundWindow.restype = wintypes.BOOL
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.BringWindowToTop.argtypes = (wintypes.HWND,)
    _user32.BringWindowToTop.restype = wintypes.BOOL
    _user32.AttachThreadInput.argtypes = (
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.BOOL,
    )
    _user32.AttachThreadInput.restype = wintypes.BOOL
    _user32.SetCursorPos.argtypes = (ctypes.c_int, ctypes.c_int)
    _user32.SetCursorPos.restype = wintypes.BOOL
    _user32.mouse_event.argtypes = (
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.c_void_p,
    )
    _user32.mouse_event.restype = None
    _user32.keybd_event.argtypes = (
        wintypes.BYTE,
        wintypes.BYTE,
        wintypes.DWORD,
        ctypes.c_void_p,
    )
    _user32.keybd_event.restype = None
    if hasattr(_user32, "GetDpiForWindow"):
        _user32.GetDpiForWindow.argtypes = (wintypes.HWND,)
        _user32.GetDpiForWindow.restype = wintypes.UINT

    _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    _kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.QueryFullProcessImageNameW.argtypes = (
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    )
    _kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _kernel32.CloseHandle.restype = wintypes.BOOL

    _advapi32.OpenProcessToken.argtypes = (
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    )
    _advapi32.OpenProcessToken.restype = wintypes.BOOL
    _advapi32.GetTokenInformation.argtypes = (
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
    )
    _advapi32.GetTokenInformation.restype = wintypes.BOOL
else:
    _user32 = None
    _kernel32 = None
    _advapi32 = None


def is_elevated() -> bool:
    if os.name != "nt" or _advapi32 is None or _kernel32 is None:
        return False
    token = ctypes.c_void_p()
    if not _advapi32.OpenProcessToken(_kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        return False
    try:
        elevation = ctypes.c_uint32()
        returned = ctypes.c_uint32()
        if not _advapi32.GetTokenInformation(
            token,
            20,
            ctypes.byref(elevation),
            ctypes.sizeof(elevation),
            ctypes.byref(returned),
        ):
            return False
        return elevation.value != 0
    finally:
        _kernel32.CloseHandle(token)


def _process_image(pid: int) -> str | None:
    if os.name != "nt" or _kernel32 is None:
        return None
    process = _kernel32.OpenProcess(0x1000, False, pid)
    if not process:
        return None
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        size = ctypes.c_uint32(len(buffer))
        if not _kernel32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size)):
            return None
        return buffer.value
    finally:
        _kernel32.CloseHandle(process)


def _dpi_scale(hwnd: int) -> float:
    if _user32 is None or not hasattr(_user32, "GetDpiForWindow"):
        return 1.0
    try:
        dpi = int(_user32.GetDpiForWindow(hwnd))
    except (AttributeError, OSError, TypeError, ValueError):
        return 1.0
    if dpi <= 0:
        return 1.0
    return dpi / 96.0


def _window_description(hwnd: int) -> dict[str, Any] | None:
    if os.name != "nt" or _user32 is None or _kernel32 is None:
        return None
    length = _user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return None
    title = ctypes.create_unicode_buffer(length + 1)
    if not _user32.GetWindowTextW(hwnd, title, len(title)):
        return None
    if title.value != GAME_TITLE:
        return None
    pid = ctypes.c_uint32()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    image = _process_image(int(pid.value))
    if image is None or Path(image).name.lower() != GAME_EXECUTABLE:
        return None
    if _user32.IsIconic(hwnd):
        return {
            "handle": int(hwnd),
            "process_id": int(pid.value),
            "title": title.value,
            "left": 0,
            "top": 0,
            "width": 0,
            "height": 0,
            "dpi_scale": _dpi_scale(hwnd),
            "minimized": True,
        }
    client = _Rect()
    if not _user32.GetClientRect(hwnd, ctypes.byref(client)):
        return None
    origin = _Point()
    if not _user32.ClientToScreen(hwnd, ctypes.byref(origin)):
        return None
    width = int(client.right - client.left)
    height = int(client.bottom - client.top)
    if width <= 0 or height <= 0:
        return None
    return {
        "handle": int(hwnd),
        "process_id": int(pid.value),
        "title": title.value,
        "left": int(origin.x),
        "top": int(origin.y),
        "width": width,
        "height": height,
        "dpi_scale": _dpi_scale(hwnd),
        "minimized": False,
    }


def find_game_window() -> dict[str, Any] | None:
    if os.name != "nt" or _user32 is None:
        return None
    matches: list[dict[str, Any]] = []

    def visit(hwnd, _lparam):
        description = _window_description(hwnd)
        if description is not None:
            matches.append(description)
        return True

    callback = _enum_proc(visit)
    if not _user32.EnumWindows(callback, 0):
        return None
    return matches[0] if len(matches) == 1 else None


def _require_game() -> dict[str, Any]:
    if os.name != "nt":
        raise ValueError("automation_requires_windows")
    game = find_game_window()
    if game is None:
        raise ValueError("game_window_not_found")
    if game.get("minimized") or int(game["width"]) <= 0 or int(game["height"]) <= 0:
        raise ValueError("game_minimized")
    return game


def window_info_from_game(game: dict[str, Any], *, foreground: bool | None = None) -> WindowInfo:
    if foreground is None:
        foreground = bool(game.get("foreground", False))
        if os.name == "nt" and _user32 is not None and game.get("handle"):
            foreground = _user32.GetForegroundWindow() == game["handle"]
    return WindowInfo(
        title=str(game.get("title") or GAME_TITLE),
        width=int(game["width"]),
        height=int(game["height"]),
        dpi_scale=float(game.get("dpi_scale") or 1.0),
        foreground=foreground,
    )


def game_status() -> dict[str, Any]:
    if os.name != "nt":
        return {"platform": "unsupported", "elevated": False, "found": False}
    game = find_game_window()
    if game is None:
        return {
            "platform": "windows",
            "elevated": is_elevated(),
            "found": False,
            "foreground": False,
        }
    return {
        "platform": "windows",
        "elevated": is_elevated(),
        "found": True,
        "foreground": _user32.GetForegroundWindow() == game["handle"],
        "title": game["title"],
        "process_id": game["process_id"],
        "left": game["left"],
        "top": game["top"],
        "width": game["width"],
        "height": game["height"],
        "dpi_scale": game.get("dpi_scale", 1.0),
        "minimized": bool(game.get("minimized")),
    }


def focus_game() -> dict[str, Any]:
    game = find_game_window()
    if game is None:
        raise ValueError("game_window_not_found")
    target = int(game["handle"])
    if game.get("minimized"):
        _user32.ShowWindow(target, 9)
        time.sleep(0.4)
        game = _require_game()
    foreground = _user32.GetForegroundWindow()
    target_thread = _user32.GetWindowThreadProcessId(target, None)
    foreground_thread = _user32.GetWindowThreadProcessId(foreground, None)
    current_thread = _kernel32.GetCurrentThreadId()
    attached: list[tuple[int, int]] = []
    for other in {int(foreground_thread), int(target_thread)}:
        if (
            other
            and other != current_thread
            and _user32.AttachThreadInput(current_thread, other, True)
        ):
            attached.append((current_thread, other))
    try:
        _user32.ShowWindow(target, 9)
        _user32.BringWindowToTop(target)
        _user32.SetForegroundWindow(target)
    finally:
        for current, other in attached:
            _user32.AttachThreadInput(current, other, False)
    time.sleep(0.25)
    if _user32.GetForegroundWindow() != target:
        _user32.ShowWindow(target, 6)
        time.sleep(0.1)
        _user32.ShowWindow(target, 9)
        _user32.SetForegroundWindow(target)
        time.sleep(0.25)
    focused = _user32.GetForegroundWindow() == target
    refreshed = find_game_window() or game
    info = window_info_from_game(refreshed, foreground=focused)
    return {
        **game_status(),
        "focused": focused,
        "window": info.model_dump(mode="json"),
        "title": refreshed.get("title", GAME_TITLE),
        "width": refreshed["width"],
        "height": refreshed["height"],
    }


def _capture_raw(*, require_foreground: bool = True) -> tuple[Any, dict[str, Any]]:
    game = _require_game()
    if require_foreground and _user32.GetForegroundWindow() != game["handle"]:
        raise ValueError("game_not_foreground")
    image = ImageGrab.grab(
        bbox=(
            game["left"],
            game["top"],
            game["left"] + game["width"],
            game["top"] + game["height"],
        ),
        all_screens=True,
    )
    return image, game


def capture_game_image(*, require_foreground: bool = True) -> tuple[Any, WindowInfo]:
    image, game = _capture_raw(require_foreground=require_foreground)
    return image, window_info_from_game(game, foreground=True)


def clamp_pixel(value: float, size: int) -> int:
    if size <= 0:
        raise ValueError("invalid_window_size")
    return max(0, min(size - 1, int(round(value * size))))


def normalized_to_pixel(x: float, y: float, width: int, height: int) -> tuple[int, int]:
    return clamp_pixel(x, width), clamp_pixel(y, height)


def _foreground_game() -> dict[str, Any]:
    game = _require_game()
    if _user32.GetForegroundWindow() != game["handle"]:
        raise ValueError("game_not_foreground")
    return game


def click_client(x: int, y: int) -> dict[str, Any]:
    if os.name != "nt":
        raise ValueError("automation_requires_windows")
    game = _foreground_game()
    if not is_elevated():
        raise ValueError("elevation_required")
    if not 0 <= x < game["width"] or not 0 <= y < game["height"]:
        raise ValueError("click_out_of_bounds")
    absolute_x = int(game["left"]) + int(x)
    absolute_y = int(game["top"]) + int(y)
    if not _user32.SetCursorPos(absolute_x, absolute_y):
        raise ValueError("cursor_move_failed")
    time.sleep(0.05)
    _user32.mouse_event(0x0002, 0, 0, 0, None)
    time.sleep(0.04)
    _user32.mouse_event(0x0004, 0, 0, 0, None)
    time.sleep(0.18)
    return {
        "clicked": True,
        "x": absolute_x,
        "y": absolute_y,
        "window": {"width": game["width"], "height": game["height"]},
    }


def swipe_client(
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    duration_ms: int = DEFAULT_SWIPE_DURATION_MS,
) -> dict[str, Any]:
    if os.name != "nt":
        raise ValueError("automation_requires_windows")
    game = _foreground_game()
    if not is_elevated():
        raise ValueError("elevation_required")
    width, height = int(game["width"]), int(game["height"])
    start_x = max(0, min(width - 1, int(x1)))
    start_y = max(0, min(height - 1, int(y1)))
    end_x = max(0, min(width - 1, int(x2)))
    end_y = max(0, min(height - 1, int(y2)))
    duration_ms = duration_ms if duration_ms > 0 else DEFAULT_SWIPE_DURATION_MS
    left, top = int(game["left"]), int(game["top"])
    if not _user32.SetCursorPos(left + start_x, top + start_y):
        raise ValueError("cursor_move_failed")
    _user32.mouse_event(0x0002, 0, 0, 0, None)
    try:
        steps = max(2, SWIPE_STEPS)
        delay = duration_ms / 1000 / steps
        for index in range(1, steps + 1):
            ratio = index / steps
            current_x = round(start_x + (end_x - start_x) * ratio)
            current_y = round(start_y + (end_y - start_y) * ratio)
            _user32.SetCursorPos(left + current_x, top + current_y)
            time.sleep(delay)
    finally:
        _user32.mouse_event(0x0004, 0, 0, 0, None)
    time.sleep(0.1)
    return {
        "swiped": True,
        "from": [start_x, start_y],
        "to": [end_x, end_y],
        "duration_ms": duration_ms,
    }


def press_key(key: str) -> dict[str, Any]:
    if os.name != "nt":
        raise ValueError("automation_requires_windows")
    _foreground_game()
    if not is_elevated():
        raise ValueError("elevation_required")
    normalized = key.strip().lower()
    if normalized not in _KEY_CODES:
        raise ValueError("unsupported_key")
    virtual_key = _KEY_CODES[normalized]
    _user32.keybd_event(virtual_key, 0, 0, None)
    time.sleep(0.05)
    _user32.keybd_event(virtual_key, 0, 0x0002, None)
    time.sleep(0.1)
    return {"pressed": normalized}


def _resolve_click_point(
    observation: Observation,
    step: InputStep,
) -> tuple[int, int]:
    if step.element_id is not None:
        element = next(
            (item for item in observation.elements if item.id == step.element_id),
            None,
        )
        if element is None:
            raise ValueError("element_not_found")
        if not element.enabled:
            raise ValueError("element_disabled")
        center_x = element.bounds.x + element.bounds.width / 2
        center_y = element.bounds.y + element.bounds.height / 2
    else:
        if step.x is None or step.y is None:
            raise ValueError("click_point_missing")
        center_x, center_y = step.x, step.y
    return normalized_to_pixel(
        center_x,
        center_y,
        observation.window.width,
        observation.window.height,
    )


def _validate_step(observation: Observation, step: InputStep) -> None:
    if step.op == "click":
        _resolve_click_point(observation, step)
    elif step.op == "swipe":
        assert step.x is not None and step.y is not None
        assert step.to_x is not None and step.to_y is not None
        normalized_to_pixel(step.x, step.y, observation.window.width, observation.window.height)
        normalized_to_pixel(
            step.to_x,
            step.to_y,
            observation.window.width,
            observation.window.height,
        )
    elif step.op == "key":
        if not step.key or step.key.strip().lower() not in _KEY_CODES:
            raise ValueError("unsupported_key")
    elif step.op == "wait":
        if step.duration_ms <= 0:
            raise ValueError("invalid_wait")


def execute_action(
    observation: Observation,
    action: Action,
    live: bool = False,
) -> tuple[bool, int, str | None]:
    if action.observation_seq != observation.seq:
        return False, 0, "stale_observation"
    if action.kind in {ActionKind.STOP, ActionKind.NOOP}:
        return True, 0, None
    for index, step in enumerate(action.steps):
        try:
            _validate_step(observation, step)
        except ValueError as exc:
            return False, index, str(exc)
    if not live:
        return True, len(action.steps), None
    executed = 0
    try:
        game = _foreground_game()
        if not is_elevated():
            raise ValueError("elevation_required")
        if (
            int(game["width"]) != observation.window.width
            or int(game["height"]) != observation.window.height
        ):
            raise ValueError("window_dimensions_changed")
        for step in action.steps:
            if step.op == "click":
                x, y = _resolve_click_point(observation, step)
                click_client(x, y)
            elif step.op == "swipe":
                assert step.x is not None and step.y is not None
                assert step.to_x is not None and step.to_y is not None
                x1, y1 = normalized_to_pixel(
                    step.x, step.y, observation.window.width, observation.window.height
                )
                x2, y2 = normalized_to_pixel(
                    step.to_x,
                    step.to_y,
                    observation.window.width,
                    observation.window.height,
                )
                swipe_client(x1, y1, x2, y2, step.duration_ms)
            elif step.op == "key":
                press_key(step.key or "")
            elif step.op == "wait":
                time.sleep(step.duration_ms / 1000)
            _foreground_game()
            executed += 1
    except (OSError, ValueError) as exc:
        return False, executed, str(exc)
    return True, executed, None
