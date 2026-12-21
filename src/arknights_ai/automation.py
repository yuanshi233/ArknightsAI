from __future__ import annotations

import base64
import ctypes
import io
import os
import tempfile
import time
from pathlib import Path
from typing import Any

from PIL import ImageGrab

GAME_TITLE = "明日方舟"
GAME_EXECUTABLE = "arknights.exe"
ACQUISITION_ANIMATION_WAIT = 0.8
SKIP_BUTTON_RELATIVE = (0.959, 0.101)
CENTER_DISMISS_RELATIVE = (0.5, 0.5)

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

    _enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _user32.EnumWindows.argtypes = (_enum_proc, wintypes.LPARAM)
    _user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.GetWindowThreadProcessId.argtypes = (
        wintypes.HWND,
        ctypes.POINTER(wintypes.DWORD),
    )
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(_Rect))
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
    _user32.ShowWindow.restype = wintypes.BOOL
    _user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
    _user32.SetForegroundWindow.restype = wintypes.BOOL
    _user32.SetWindowPos.argtypes = (
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    )
    _user32.SetWindowPos.restype = wintypes.BOOL
    _user32.SwitchToThisWindow.argtypes = (wintypes.HWND, wintypes.BOOL)
    _user32.keybd_event.argtypes = (
        wintypes.BYTE,
        wintypes.BYTE,
        wintypes.DWORD,
        ctypes.c_void_p,
    )
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.BringWindowToTop.argtypes = (wintypes.HWND,)
    _user32.BringWindowToTop.restype = wintypes.BOOL
    _user32.AttachThreadInput.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.BOOL)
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


def _is_elevated() -> bool:
    if os.name != "nt":
        return False
    token = wintypes.HANDLE()
    if not _advapi32.OpenProcessToken(_kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
        return False
    try:
        elevation = wintypes.DWORD()
        returned = wintypes.DWORD()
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
    process = _kernel32.OpenProcess(0x1000, False, pid)
    if not process:
        return None
    try:
        buffer = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buffer))
        if not _kernel32.QueryFullProcessImageNameW(process, 0, buffer, ctypes.byref(size)):
            return None
        return buffer.value
    finally:
        _kernel32.CloseHandle(process)


def _window_description(hwnd: int) -> dict[str, Any] | None:
    length = _user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return None
    title = ctypes.create_unicode_buffer(length + 1)
    if _user32.GetWindowTextW(hwnd, title, len(title)) and title.value != GAME_TITLE:
        return None
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    image = _process_image(pid.value)
    if image is None or Path(image).name.lower() != GAME_EXECUTABLE:
        return None
    rect = _Rect()
    if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width <= 0 or height <= 0:
        return None
    return {
        "handle": hwnd,
        "process_id": pid.value,
        "title": title.value,
        "left": rect.left,
        "top": rect.top,
        "width": width,
        "height": height,
    }


def _find_game_window() -> dict[str, Any] | None:
    if os.name != "nt":
        return None
    matches: list[dict[str, Any]] = []

    def visit(hwnd, _):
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
    game = _find_game_window()
    if game is None:
        raise ValueError("game_window_not_found")
    return game


def find_game_executable() -> Path | None:
    configured = os.environ.get("ARKNIGHTS_AI_GAME_EXE", "").strip()
    candidates: list[Path] = []
    if configured:
        candidates.append(Path(configured))
    local = os.environ.get("LOCALAPPDATA")
    if local:
        candidates.append(Path(local) / "Arknights" / "Arknights.exe")
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        directory = os.environ.get(variable)
        if directory:
            candidates.append(Path(directory) / "Arknights" / "Arknights.exe")
    for drive in "CDEFGH":
        candidates.append(Path(f"{drive}:/Arknights/Arknights.exe"))
    seen: set[Path] = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if resolved.name.lower() == GAME_EXECUTABLE and resolved.is_file():
            return resolved
    return None


def game_status() -> dict[str, Any]:
    if os.name != "nt":
        return {"platform": "unsupported", "elevated": False, "found": False}
    game = _find_game_window()
    if game is None:
        return {
            "platform": "windows",
            "elevated": _is_elevated(),
            "found": False,
            "foreground": False,
        }
    return {
        "platform": "windows",
        "elevated": _is_elevated(),
        "found": True,
        "foreground": _user32.GetForegroundWindow() == game["handle"],
        "title": game["title"],
        "process_id": game["process_id"],
        "width": game["width"],
        "height": game["height"],
    }


def focus_game() -> dict[str, Any]:
    game = _require_game()
    target = game["handle"]
    foreground = _user32.GetForegroundWindow()
    target_thread = _user32.GetWindowThreadProcessId(target, None)
    foreground_thread = _user32.GetWindowThreadProcessId(foreground, None)
    current_thread = _kernel32.GetCurrentThreadId()
    attached: list[tuple[int, int]] = []
    for other in {foreground_thread, target_thread}:
        if (
            other
            and other != current_thread
            and _user32.AttachThreadInput(current_thread, other, True)
        ):
            attached.append((current_thread, other))
    try:
        _user32.keybd_event(0x12, 0, 0, None)
        _user32.ShowWindow(target, 9)
        _user32.BringWindowToTop(target)
        _user32.SetForegroundWindow(target)
        _user32.keybd_event(0x12, 0, 0x0002, None)
    finally:
        _user32.keybd_event(0x12, 0, 0x0002, None)
        for current, other in attached:
            _user32.AttachThreadInput(current, other, False)
    time.sleep(0.25)
    if _user32.GetForegroundWindow() != target:
        _user32.ShowWindow(target, 6)
        time.sleep(0.1)
        _user32.ShowWindow(target, 9)
        _user32.keybd_event(0x12, 0, 0, None)
        _user32.SetForegroundWindow(target)
        _user32.keybd_event(0x12, 0, 0x0002, None)
        _user32.SetWindowPos(target, -1, 0, 0, 0, 0, 0x0003)
        _user32.SetWindowPos(target, -2, 0, 0, 0, 0, 0x0003)
        _user32.SwitchToThisWindow(target, True)
        time.sleep(0.25)
    focused = _user32.GetForegroundWindow() == target
    return {**game_status(), "focused": focused}


def capture_game_image():
    game = _require_game()
    if _user32.GetForegroundWindow() != game["handle"]:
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


def capture_game() -> dict[str, Any]:
    image, game = capture_game_image()
    output = io.BytesIO()
    image.convert("RGB").save(output, format="JPEG", quality=90)
    return {
        "size": [image.width, image.height],
        "preview": "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii"),
        "window": {
            "title": game["title"],
            "left": game["left"],
            "top": game["top"],
            "width": game["width"],
            "height": game["height"],
        },
    }


def click_game(relative_x: int, relative_y: int) -> dict[str, Any]:
    game = _require_game()
    if not _is_elevated():
        raise ValueError("elevation_required")
    if not 0 <= relative_x < game["width"] or not 0 <= relative_y < game["height"]:
        raise ValueError("click_out_of_bounds")
    if _user32.GetForegroundWindow() != game["handle"]:
        raise ValueError("game_not_foreground")
    absolute_x = game["left"] + relative_x
    absolute_y = game["top"] + relative_y
    if not _user32.SetCursorPos(absolute_x, absolute_y):
        raise ValueError("cursor_move_failed")
    time.sleep(0.08)
    _user32.mouse_event(0x0002, 0, 0, 0, None)
    time.sleep(0.06)
    _user32.mouse_event(0x0004, 0, 0, 0, None)
    time.sleep(0.25)
    return {
        "clicked": True,
        "x": absolute_x,
        "y": absolute_y,
        "window": {"width": game["width"], "height": game["height"]},
    }


def _compact(text: str) -> str:
    return "".join(text.split())


def _click_ratio(ratios: dict[str, float], x: float, y: float) -> dict[str, Any]:
    width = round(ratios["width"] * x)
    height = round(ratios["height"] * y)
    result = click_game(width, height)
    return {"x": width, "y": height, "result": result}


def _locate_recruit_button(
    text_rows: list[dict[str, Any]], target_operator: str
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    target = _compact(target_operator)
    labels = [row for row in text_rows if target and target in _compact(row.get("text", ""))]
    if not labels:
        return None
    label = max(labels, key=lambda row: row.get("confidence", 0))
    label_bounds = label["bounds"]
    target_x = (label_bounds[0] + label_bounds[2]) / 2
    target_y = label_bounds[1]
    buttons = [
        row
        for row in text_rows
        if _compact(row.get("text", "")) == "招募"
        and row["bounds"][3] <= target_y + 8
        and abs((row["bounds"][0] + row["bounds"][2]) / 2 - target_x) < 120
    ]
    if not buttons:
        return None
    button = min(
        buttons,
        key=lambda row: (
            target_y - row["bounds"][3],
            abs((row["bounds"][0] + row["bounds"][2]) / 2 - target_x),
        ),
    )
    return label, button


def _operator_buttons(text_rows: list[dict[str, Any]], height: int) -> list[dict[str, Any]]:
    return [
        row
        for row in text_rows
        if _compact(row.get("text", "")) == "招募"
        and (row["bounds"][1] + row["bounds"][3]) / 2 < height * 0.55
    ]


def _locate_any_operator_button(
    text_rows: list[dict[str, Any]], height: int
) -> tuple[dict[str, Any] | None, dict[str, Any]] | None:
    buttons = _operator_buttons(text_rows, height)
    if not buttons:
        return None
    candidates: list[tuple[float, dict[str, Any], dict[str, Any]]] = []
    for button in buttons:
        left, top, right, bottom = button["bounds"]
        center_x = (left + right) / 2
        labels = []
        for row in text_rows:
            text = _compact(row.get("text", ""))
            row_left, row_top, row_right, row_bottom = row["bounds"]
            row_center_x = (row_left + row_right) / 2
            if (
                text
                and text != "招募"
                and any(character.isalpha() for character in text)
                and bottom - 4 <= row_top <= bottom + round(height * 0.16)
                and abs(row_center_x - center_x) < 95
            ):
                labels.append(row)
        if labels:
            label = max(labels, key=lambda row: row.get("confidence", 0))
            candidates.append((label.get("confidence", 0), label, button))
    if not candidates:
        return None, min(
            buttons,
            key=lambda row: (row["bounds"][0], row["bounds"][1]),
        )
    _, label, button = max(candidates, key=lambda item: item[0])
    return label, button


def _locate_voucher_button(
    text_rows: list[dict[str, Any]], height: int
) -> tuple[dict[str, Any], dict[str, Any]] | None:
    descriptions = []
    for row in text_rows:
        text = _compact(row.get("text", ""))
        if (
            "招募一个" in text
            and "干员" in text
            and row.get("confidence", 0) >= 0.45
            and row["bounds"][1] > height * 0.40
        ):
            descriptions.append(row)
    if not descriptions:
        return None
    description = min(
        descriptions,
        key=lambda row: (row["bounds"][0], row["bounds"][1]),
    )
    left, _, right, bottom = description["bounds"]
    center_x = round((left + right) / 2)
    center_y = min(height - 1, bottom + round(height * 0.128))
    return description, {
        "bounds": (center_x, center_y, center_x, center_y),
        "text": "招募",
        "confidence": 1.0,
    }


def _recognized_screen(rows: list[dict[str, Any]], width: int, height: int) -> bool:
    text = _compact("".join(row.get("text", "") for row in rows))
    anchors = (
        "干员的招募",
        "确定要这么做",
        "选择分队",
        "选择招募组合",
        "初始招募",
        "进入古堡",
        "正式调查",
        "开始探索",
        "常规行动",
        "清除缓存",
        "网络检测",
        "确认招募",
    )
    return (
        any(anchor in text for anchor in anchors)
        or _has_enter_castle_button(rows, width, height)
        or len(_operator_buttons(rows, height)) >= 3
    )


def _has_enter_castle_button(rows: list[dict[str, Any]], width: int, height: int) -> bool:
    for row in rows:
        text = _compact(row.get("text", ""))
        left, top, right, bottom = row["bounds"]
        if (
            row.get("confidence", 0) >= 0.6
            and left > width * 0.77
            and height * 0.37 <= (top + bottom) / 2 <= height * 0.66
            and any(token in text for token in ("入", "古堡", "进入"))
        ):
            return True
    return False


def advance_game(language: str, target_operator: str) -> dict[str, Any]:
    from .perception import inspect_image

    focused = focus_game()
    if not focused.get("focused"):
        raise ValueError("focus_failed")
    game = _require_game()

    def inspect_current() -> dict[str, Any]:
        image, _ = capture_game_image()
        with tempfile.TemporaryDirectory(prefix="arknights-auto-") as tmp:
            path = Path(tmp) / "capture.jpg"
            image.convert("RGB").save(path, format="JPEG", quality=90)
            return inspect_image(path, None, language, include_preview=False)

    draft = inspect_current()
    if draft["status"] != "ok":
        return {"state": "unknown", "action": "stopped", "reason": draft["status"]}

    rows = draft["text"]
    text = _compact("".join(row["text"] for row in rows))
    operator_buttons = _operator_buttons(rows, game["height"])
    ratios = {"width": game["width"], "height": game["height"]}

    def has(value: str) -> bool:
        return _compact(value) in text

    def click(relative_x: float, relative_y: float) -> dict[str, Any]:
        focused_now = focus_game()
        if not focused_now.get("focused"):
            raise ValueError("focus_failed")
        return _click_ratio(ratios, relative_x, relative_y)

    if has("干员的招募") and has("关闭"):
        action = click(0.150, 0.215)
        return {"state": "tutorial", "action": "closed", **action}
    confirm_rows = [row for row in rows if "确定要这么做" in _compact(row["text"])]
    if confirm_rows:
        confirm = confirm_rows[0]
        left, _, right, bottom = confirm["bounds"]
        action = click(
            ((left + right) / 2) / game["width"],
            min(game["height"] - 1, bottom + round(game["height"] * 0.03)) / game["height"],
        )
        return {"state": "confirm", "action": "confirmed", **action}
    if has("选择分队"):
        action = click(0.506, 0.554)
        return {"state": "squad", "action": "后勤分队", **action}
    if has("选择招募组合"):
        action = click(0.399, 0.554)
        return {"state": "recruit_combo", "action": "稳扎稳打", **action}
    if has("进入古堡") or _has_enter_castle_button(rows, game["width"], game["height"]):
        action = click(0.95, 0.51)
        return {"state": "initial_recruit_complete", "action": "进入古堡", **action}
    if len(operator_buttons) >= 4 or (has("初始招募") and len(operator_buttons) >= 3):
        located = _locate_recruit_button(rows, target_operator)
        fallback = False
        if located is None:
            fallback_result = _locate_any_operator_button(rows, game["height"])
            if fallback_result is not None:
                located = fallback_result
                fallback = True
        if located is None:
            return {
                "state": "operator_recruit",
                "action": "stopped",
                "reason": "operator_not_locatable",
            }
        label, button = located
        bounds = button["bounds"]
        selected = click(
            ((bounds[0] + bounds[2]) / 2) / game["width"],
            ((bounds[1] + bounds[3]) / 2) / game["height"],
        )
        time.sleep(0.4)
        confirm = click(0.915, 0.945)
        time.sleep(ACQUISITION_ANIMATION_WAIT)
        skipped = click(*SKIP_BUTTON_RELATIVE)
        time.sleep(0.8)
        post_animation = inspect_current()
        post_rows = post_animation.get("text", [])
        animation_closed = None
        if post_animation.get("status") != "ok" or not _recognized_screen(
            post_rows, game["width"], game["height"]
        ):
            animation_closed = click(*CENTER_DISMISS_RELATIVE)
        return {
            "state": "operator_recruit",
            "action": "recruited",
            "operator": target_operator,
            "fallback_selection": fallback,
            "label_evidence": label,
            "selected": selected,
            "confirmed": confirm,
            "animation_skipped": skipped,
            "animation_closed": animation_closed,
        }
    if has("初始招募"):
        voucher = _locate_voucher_button(rows, game["height"])
        if voucher is not None:
            description, button = voucher
            bounds = button["bounds"]
            action = click(
                ((bounds[0] + bounds[2]) / 2) / game["width"],
                ((bounds[1] + bounds[3]) / 2) / game["height"],
            )
            return {
                "state": "initial_recruit",
                "action": "voucher_selected",
                "voucher_evidence": description,
                **action,
            }
        return {
            "state": "initial_recruit",
            "action": "stopped",
            "reason": "voucher_or_operator_list_not_recognized",
        }
    if has("正式调查") and has("选择"):
        action = click(0.923, 0.538)
        return {"state": "difficulty", "action": "正式调查", **action}
    if has("开始探索") or has("常规行动"):
        action = click(0.913, 0.861)
        return {"state": "main_menu", "action": "开始探索", **action}
    if has("清除缓存") or has("网络检测"):
        action = click(0.502, 0.937)
        return {"state": "title", "action": "start", **action}
    return {
        "state": "unknown",
        "action": "stopped",
        "reason": "screen_not_recognized",
        "text_sample": [row["text"] for row in rows[:20]],
    }
