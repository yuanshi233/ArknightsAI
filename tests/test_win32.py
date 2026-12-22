from __future__ import annotations

from datetime import UTC, datetime

import pytest
from PIL import Image

from arknights_ai import win32
from arknights_ai.protocol import (
    Action,
    ActionKind,
    Bounds,
    Element,
    ElementKind,
    InputStep,
    Observation,
    WindowInfo,
)


def make_observation(
    *,
    seq: int = 1,
    elements: list[Element] | None = None,
) -> Observation:
    return Observation(
        run_id="run-1",
        seq=seq,
        captured_at=datetime.now(UTC),
        window=WindowInfo(width=1000, height=500, foreground=True),
        elements=elements
        if elements is not None
        else [
            Element(
                id="button-start",
                kind=ElementKind.BUTTON,
                label="开始探索",
                bounds=Bounds(x=0.1, y=0.2, width=0.2, height=0.2),
                confidence=0.95,
            ),
            Element(
                id="button-disabled",
                kind=ElementKind.BUTTON,
                label="不可用",
                bounds=Bounds(x=0.5, y=0.5, width=0.1, height=0.1),
                enabled=False,
            ),
        ],
    )


def test_normalized_to_pixel_clamps_to_client_area():
    assert win32.normalized_to_pixel(0.0, 0.0, 1000, 500) == (0, 0)
    assert win32.normalized_to_pixel(0.5, 0.5, 1000, 500) == (500, 250)
    assert win32.normalized_to_pixel(1.0, 1.0, 1000, 500) == (999, 499)


def test_click_resolution_uses_element_center():
    observation = make_observation()
    step = InputStep(op="click", element_id="button-start")
    assert win32._resolve_click_point(observation, step) == (200, 150)


def test_dry_run_validates_without_sending_input(monkeypatch):
    observation = make_observation()
    action = Action(
        observation_seq=1,
        kind=ActionKind.CLICK,
        steps=[InputStep(op="click", element_id="button-start")],
    )
    monkeypatch.setattr(win32, "click_client", lambda *_: pytest.fail("input sent in dry-run"))
    monkeypatch.setattr(win32, "swipe_client", lambda *_: pytest.fail("input sent in dry-run"))
    monkeypatch.setattr(win32, "press_key", lambda *_: pytest.fail("input sent in dry-run"))

    success, executed, error = win32.execute_action(observation, action, live=False)

    assert (success, executed, error) == (True, 1, None)


def test_execute_rejects_stale_observation():
    observation = make_observation(seq=2)
    action = Action(
        observation_seq=1,
        kind=ActionKind.CLICK,
        steps=[InputStep(op="click", element_id="button-start")],
    )

    assert win32.execute_action(observation, action, live=False) == (
        False,
        0,
        "stale_observation",
    )


def test_execute_rejects_missing_or_disabled_elements():
    observation = make_observation()
    missing = Action(
        observation_seq=1,
        kind=ActionKind.CLICK,
        steps=[InputStep(op="click", element_id="missing")],
    )
    disabled = Action(
        observation_seq=1,
        kind=ActionKind.CLICK,
        steps=[InputStep(op="click", element_id="button-disabled")],
    )

    assert win32.execute_action(observation, missing, live=False) == (
        False,
        0,
        "element_not_found",
    )
    assert win32.execute_action(observation, disabled, live=False) == (
        False,
        0,
        "element_disabled",
    )


def test_terminal_actions_succeed_without_steps():
    observation = make_observation()
    action = Action(observation_seq=1, kind=ActionKind.STOP)
    assert win32.execute_action(observation, action, live=True) == (True, 0, None)


@pytest.mark.skipif(win32.os.name != "nt", reason="Windows input adapter")
def test_live_click_requires_foreground_and_sends_bounded_input(monkeypatch):
    observation = make_observation()
    action = Action(
        observation_seq=1,
        kind=ActionKind.CLICK,
        steps=[InputStep(op="click", element_id="button-start")],
    )
    events: list[tuple] = []

    class FakeUser32:
        @staticmethod
        def GetForegroundWindow():
            return 123

        @staticmethod
        def SetCursorPos(x, y):
            events.append(("cursor", x, y))
            return True

        @staticmethod
        def mouse_event(flags, dx, dy, data, extra):
            events.append(("mouse", flags, dx, dy, data, extra))

    game = {
        "handle": 123,
        "process_id": 1,
        "title": "明日方舟",
        "left": 50,
        "top": 60,
        "width": 1000,
        "height": 500,
        "dpi_scale": 1.5,
        "foreground": True,
    }
    monkeypatch.setattr(win32, "_user32", FakeUser32)
    monkeypatch.setattr(win32, "find_game_window", lambda: game)
    monkeypatch.setattr(win32, "is_elevated", lambda: True)
    monkeypatch.setattr(win32.time, "sleep", lambda _: None)

    assert win32.execute_action(observation, action, live=True) == (True, 1, None)
    assert events == [
        ("cursor", 250, 210),
        ("mouse", 0x0002, 0, 0, 0, None),
        ("mouse", 0x0004, 0, 0, 0, None),
    ]


@pytest.mark.skipif(win32.os.name != "nt", reason="Windows input adapter")
def test_live_click_rejects_non_foreground_or_unelevated(monkeypatch):
    observation = make_observation()
    action = Action(
        observation_seq=1,
        kind=ActionKind.CLICK,
        steps=[InputStep(op="click", element_id="button-start")],
    )
    game = {
        "handle": 123,
        "process_id": 1,
        "title": "明日方舟",
        "left": 50,
        "top": 60,
        "width": 1000,
        "height": 500,
        "dpi_scale": 1.0,
        "foreground": False,
    }

    class BackgroundUser32:
        @staticmethod
        def GetForegroundWindow():
            return 999

    monkeypatch.setattr(win32, "find_game_window", lambda: game)
    monkeypatch.setattr(win32, "_user32", BackgroundUser32)
    monkeypatch.setattr(win32, "is_elevated", lambda: True)
    assert win32.execute_action(observation, action, live=True) == (
        False,
        0,
        "game_not_foreground",
    )

    class ForegroundUser32:
        @staticmethod
        def GetForegroundWindow():
            return 123

    monkeypatch.setattr(win32, "_user32", ForegroundUser32)
    monkeypatch.setattr(win32, "is_elevated", lambda: False)
    assert win32.execute_action(observation, action, live=True) == (
        False,
        0,
        "elevation_required",
    )


@pytest.mark.skipif(win32.os.name != "nt", reason="Windows capture adapter")
def test_capture_returns_image_and_window_info(monkeypatch):
    class ForegroundUser32:
        @staticmethod
        def GetForegroundWindow():
            return 123

    game = {
        "handle": 123,
        "process_id": 1,
        "title": "明日方舟",
        "left": 10,
        "top": 20,
        "width": 100,
        "height": 50,
        "dpi_scale": 1.25,
        "foreground": True,
    }
    image = Image.new("RGB", (100, 50), "white")
    captured: dict = {}

    def fake_grab(*, bbox, all_screens):
        captured["bbox"] = bbox
        captured["all_screens"] = all_screens
        return image

    monkeypatch.setattr(win32, "_user32", ForegroundUser32)
    monkeypatch.setattr(win32, "find_game_window", lambda: game)
    monkeypatch.setattr(win32.ImageGrab, "grab", fake_grab)

    result_image, window = win32.capture_game_image()

    assert result_image is image
    assert captured == {"bbox": (10, 20, 110, 70), "all_screens": True}
    assert window == WindowInfo(
        title="明日方舟",
        width=100,
        height=50,
        dpi_scale=1.25,
        foreground=True,
    )


def test_minimized_window_is_reported_and_rejected_for_input(monkeypatch):
    minimized = {
        "handle": 123,
        "process_id": 1,
        "title": "明日方舟",
        "left": 0,
        "top": 0,
        "width": 0,
        "height": 0,
        "dpi_scale": 1.0,
        "minimized": True,
    }

    class ForegroundUser32:
        @staticmethod
        def GetForegroundWindow():
            return 999

    monkeypatch.setattr(win32, "find_game_window", lambda: minimized)
    monkeypatch.setattr(win32, "_user32", ForegroundUser32)

    status = win32.game_status()
    assert status["found"] is True
    assert status["minimized"] is True
    assert status["width"] == 0
    with pytest.raises(ValueError, match="game_minimized"):
        win32._require_game()


def test_focus_restores_minimized_window_once(monkeypatch):
    minimized = {
        "handle": 123,
        "process_id": 1,
        "title": "明日方舟",
        "left": 0,
        "top": 0,
        "width": 0,
        "height": 0,
        "dpi_scale": 1.0,
        "minimized": True,
    }
    restored = {
        "handle": 123,
        "process_id": 1,
        "title": "明日方舟",
        "left": 10,
        "top": 20,
        "width": 1000,
        "height": 600,
        "dpi_scale": 1.0,
        "minimized": False,
    }
    calls: list[tuple[str, int, int]] = []

    class FakeUser32:
        @staticmethod
        def ShowWindow(handle, command):
            calls.append(("show", handle, command))
            return 1

        @staticmethod
        def GetForegroundWindow():
            return 123

        @staticmethod
        def GetWindowThreadProcessId(handle, result):
            return 7

        @staticmethod
        def AttachThreadInput(current, other, attach):
            return 1

        @staticmethod
        def BringWindowToTop(handle):
            return 1

        @staticmethod
        def SetForegroundWindow(handle):
            return 1

    class FakeKernel32:
        @staticmethod
        def GetCurrentThreadId():
            return 1

    lookups = {"count": 0}

    def fake_find():
        lookups["count"] += 1
        return minimized if lookups["count"] == 1 else restored

    monkeypatch.setattr(win32, "find_game_window", fake_find)
    monkeypatch.setattr(win32, "_user32", FakeUser32)
    monkeypatch.setattr(win32, "_kernel32", FakeKernel32)
    monkeypatch.setattr(win32.time, "sleep", lambda _: None)
    monkeypatch.setattr(win32, "is_elevated", lambda: True)

    result = win32.focus_game()

    assert result["focused"] is True
    assert result["width"] == 1000
    assert ("show", 123, 9) in calls
