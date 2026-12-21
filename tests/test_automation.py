import os

import pytest
from PIL import Image

from arknights_ai import automation, perception


@pytest.mark.skipif(os.name != "nt", reason="Windows automation adapter")
def test_click_requires_elevation(monkeypatch):
    monkeypatch.setattr(
        automation,
        "_require_game",
        lambda: {"handle": 1, "left": 10, "top": 20, "width": 800, "height": 600},
    )
    monkeypatch.setattr(automation, "_is_elevated", lambda: False)
    with pytest.raises(ValueError, match="elevation_required"):
        automation.click_game(100, 200)


@pytest.mark.skipif(os.name != "nt", reason="Windows automation adapter")
def test_click_rejects_out_of_bounds_before_input(monkeypatch):
    monkeypatch.setattr(
        automation,
        "_require_game",
        lambda: {"handle": 1, "left": 10, "top": 20, "width": 800, "height": 600},
    )
    monkeypatch.setattr(automation, "_is_elevated", lambda: True)
    with pytest.raises(ValueError, match="click_out_of_bounds"):
        automation.click_game(800, 200)


@pytest.mark.skipif(os.name != "nt", reason="Windows automation adapter")
def test_click_targets_game_window(monkeypatch):
    events = []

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

    monkeypatch.setattr(automation, "_user32", FakeUser32)
    monkeypatch.setattr(automation.time, "sleep", lambda _: None)
    monkeypatch.setattr(automation, "_is_elevated", lambda: True)
    monkeypatch.setattr(
        automation,
        "_require_game",
        lambda: {
            "handle": 123,
            "left": 50,
            "top": 60,
            "width": 1000,
            "height": 700,
            "title": "明日方舟",
        },
    )

    result = automation.click_game(120, 240)

    assert result == {
        "clicked": True,
        "x": 170,
        "y": 300,
        "window": {"width": 1000, "height": 700},
    }
    assert events == [
        ("cursor", 170, 300),
        ("mouse", 0x0002, 0, 0, 0, None),
        ("mouse", 0x0004, 0, 0, 0, None),
    ]


@pytest.mark.skipif(os.name != "nt", reason="Windows automation adapter")
def test_advance_stops_on_unknown_screen(monkeypatch):
    game = {"handle": 123, "left": 0, "top": 0, "width": 1616, "height": 939}

    class FakeUser32:
        @staticmethod
        def GetForegroundWindow():
            return 123

    monkeypatch.setattr(automation, "_require_game", lambda: game)
    monkeypatch.setattr(automation, "focus_game", lambda: {"focused": True})
    monkeypatch.setattr(automation, "_user32", FakeUser32)
    monkeypatch.setattr(
        automation, "capture_game_image", lambda: (Image.new("RGB", (1616, 939)), game)
    )
    monkeypatch.setattr(
        perception,
        "inspect_image",
        lambda *args, **kwargs: {
            "status": "ok",
            "text": [{"text": "未知界面", "confidence": 0.9, "bounds": (1, 2, 3, 4)}],
        },
    )

    result = automation.advance_game("chi_sim", "维什戴尔")

    assert result["state"] == "unknown"
    assert result["action"] == "stopped"


@pytest.mark.skipif(os.name != "nt", reason="Windows automation adapter")
def test_advance_clicks_main_menu_start(monkeypatch):
    game = {"handle": 123, "left": 0, "top": 0, "width": 1616, "height": 939}
    clicks = []

    class FakeUser32:
        @staticmethod
        def GetForegroundWindow():
            return 123

    monkeypatch.setattr(automation, "_require_game", lambda: game)
    monkeypatch.setattr(automation, "focus_game", lambda: {"focused": True})
    monkeypatch.setattr(automation, "_user32", FakeUser32)
    monkeypatch.setattr(
        automation, "capture_game_image", lambda: (Image.new("RGB", (1616, 939)), game)
    )
    monkeypatch.setattr(
        perception,
        "inspect_image",
        lambda *args, **kwargs: {
            "status": "ok",
            "text": [{"text": "开始探索", "confidence": 0.9, "bounds": (1, 2, 3, 4)}],
        },
    )
    monkeypatch.setattr(
        automation,
        "click_game",
        lambda x, y: clicks.append((x, y)) or {"clicked": True, "x": x, "y": y},
    )

    result = automation.advance_game("chi_sim", "维什戴尔")

    assert result["state"] == "main_menu"
    assert result["action"] == "开始探索"
    assert clicks == [(1475, 808)]


@pytest.mark.skipif(os.name != "nt", reason="Windows automation adapter")
def test_advance_selects_named_operator_and_confirms(monkeypatch):
    game = {"handle": 123, "left": 0, "top": 0, "width": 1616, "height": 939}
    clicks = []

    class FakeUser32:
        @staticmethod
        def GetForegroundWindow():
            return 123

    rows = [
        {"text": "维什戴尔", "confidence": 0.9, "bounds": (707, 276, 781, 294)},
        {"text": "招募", "confidence": 0.9, "bounds": (716, 222, 750, 239)},
        {"text": "招募", "confidence": 0.9, "bounds": (1155, 222, 1188, 239)},
        {"text": "招募", "confidence": 0.9, "bounds": (716, 377, 750, 393)},
        {"text": "招募", "confidence": 0.9, "bounds": (1155, 377, 1189, 393)},
    ]
    monkeypatch.setattr(automation, "_require_game", lambda: game)
    monkeypatch.setattr(automation, "focus_game", lambda: {"focused": True})
    monkeypatch.setattr(automation, "_user32", FakeUser32)
    monkeypatch.setattr(automation.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        automation, "capture_game_image", lambda: (Image.new("RGB", (1616, 939)), game)
    )
    monkeypatch.setattr(
        perception,
        "inspect_image",
        lambda *args, **kwargs: {"status": "ok", "text": rows},
    )
    monkeypatch.setattr(
        automation,
        "click_game",
        lambda x, y: clicks.append((x, y)) or {"clicked": True, "x": x, "y": y},
    )

    result = automation.advance_game("chi_sim", "维什戴尔")

    assert result["state"] == "operator_recruit"
    assert result["action"] == "recruited"
    assert result["operator"] == "维什戴尔"
    assert result["animation_skipped"]["result"]["clicked"] is True
    assert clicks == [(733, 230), (1479, 887), (1550, 95)]


@pytest.mark.skipif(os.name != "nt", reason="Windows automation adapter")
def test_advance_clicks_checkmark_below_confirmation(monkeypatch):
    game = {"handle": 123, "left": 0, "top": 0, "width": 1616, "height": 939}
    clicks = []

    monkeypatch.setattr(automation, "_require_game", lambda: game)
    monkeypatch.setattr(automation, "focus_game", lambda: {"focused": True})
    monkeypatch.setattr(
        automation, "capture_game_image", lambda: (Image.new("RGB", (1616, 939)), game)
    )
    monkeypatch.setattr(
        perception,
        "inspect_image",
        lambda *args, **kwargs: {
            "status": "ok",
            "text": [
                {
                    "text": "你确定要这么做?",
                    "confidence": 0.8,
                    "bounds": (750, 740, 910, 770),
                }
            ],
        },
    )
    monkeypatch.setattr(
        automation,
        "click_game",
        lambda x, y: clicks.append((x, y)) or {"clicked": True, "x": x, "y": y},
    )

    result = automation.advance_game("chi_sim", "维什戴尔")

    assert result["state"] == "confirm"
    assert result["action"] == "confirmed"
    assert clicks == [(830, 798)]


@pytest.mark.skipif(os.name != "nt", reason="Windows automation adapter")
def test_advance_selects_initial_voucher(monkeypatch):
    game = {"handle": 123, "left": 0, "top": 0, "width": 1616, "height": 939}
    clicks = []

    monkeypatch.setattr(automation, "_require_game", lambda: game)
    monkeypatch.setattr(automation, "focus_game", lambda: {"focused": True})
    monkeypatch.setattr(
        automation, "capture_game_image", lambda: (Image.new("RGB", (1616, 939)), game)
    )
    monkeypatch.setattr(
        perception,
        "inspect_image",
        lambda *args, **kwargs: {
            "status": "ok",
            "text": [
                {
                    "text": "初始招募",
                    "confidence": 0.8,
                    "bounds": (797, 58, 891, 80),
                },
                {
                    "text": "招募一个重装干员",
                    "confidence": 0.7,
                    "bounds": (404, 544, 565, 575),
                },
                {
                    "text": "招募一个术师干员",
                    "confidence": 0.85,
                    "bounds": (729, 544, 890, 575),
                },
            ],
        },
    )
    monkeypatch.setattr(
        automation,
        "click_game",
        lambda x, y: clicks.append((x, y)) or {"clicked": True, "x": x, "y": y},
    )

    result = automation.advance_game("chi_sim", "维什戴尔")

    assert result["state"] == "initial_recruit"
    assert result["action"] == "voucher_selected"
    assert clicks == [(484, 695)]


@pytest.mark.skipif(os.name != "nt", reason="Windows automation adapter")
def test_advance_falls_back_when_target_not_on_operator_screen(monkeypatch):
    game = {"handle": 123, "left": 0, "top": 0, "width": 1616, "height": 939}
    clicks = []

    rows = [
        {"text": "初始招募", "confidence": 0.85, "bounds": (797, 58, 891, 80)},
        {"text": "招募", "confidence": 0.9, "bounds": (707, 222, 741, 239)},
        {"text": "招募", "confidence": 0.9, "bounds": (1050, 222, 1084, 239)},
        {"text": "招募", "confidence": 0.9, "bounds": (1390, 222, 1424, 239)},
        {"text": "坚雷", "confidence": 0.75, "bounds": (697, 276, 750, 296)},
        {"text": "0", "confidence": 0.99, "bounds": (1035, 245, 1045, 260)},
        {"text": "蛇屠箱", "confidence": 0.91, "bounds": (1035, 276, 1101, 296)},
        {"text": "古米", "confidence": 0.82, "bounds": (1380, 276, 1435, 296)},
    ]
    monkeypatch.setattr(automation, "_require_game", lambda: game)
    monkeypatch.setattr(automation, "focus_game", lambda: {"focused": True})
    monkeypatch.setattr(automation.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        automation, "capture_game_image", lambda: (Image.new("RGB", (1616, 939)), game)
    )
    monkeypatch.setattr(
        perception,
        "inspect_image",
        lambda *args, **kwargs: {"status": "ok", "text": rows},
    )
    monkeypatch.setattr(
        automation,
        "click_game",
        lambda x, y: clicks.append((x, y)) or {"clicked": True, "x": x, "y": y},
    )

    result = automation.advance_game("chi_sim", "维什戴尔")

    assert result["state"] == "operator_recruit"
    assert result["action"] == "recruited"
    assert result["fallback_selection"] is True
    assert result["label_evidence"]["text"] == "蛇屠箱"
    assert clicks == [(1067, 230), (1479, 887), (1550, 95)]


@pytest.mark.skipif(os.name != "nt", reason="Windows automation adapter")
def test_advance_clicks_center_if_animation_remains_after_skip(monkeypatch):
    game = {"handle": 123, "left": 0, "top": 0, "width": 1616, "height": 939}
    clicks = []
    drafts = [
        {
            "status": "ok",
            "text": [
                {"text": "初始招募", "confidence": 0.9, "bounds": (797, 58, 891, 80)},
                {"text": "招募", "confidence": 0.9, "bounds": (707, 222, 741, 239)},
                {"text": "招募", "confidence": 0.9, "bounds": (1050, 222, 1084, 239)},
                {"text": "招募", "confidence": 0.9, "bounds": (1390, 222, 1424, 239)},
                {"text": "泡 泡", "confidence": 0.93, "bounds": (1035, 276, 1101, 293)},
            ],
        },
        {
            "status": "ok",
            "text": [{"text": "泡 泡", "confidence": 0.93, "bounds": (860, 620, 1000, 680)}],
        },
    ]
    monkeypatch.setattr(automation, "_require_game", lambda: game)
    monkeypatch.setattr(automation, "focus_game", lambda: {"focused": True})
    monkeypatch.setattr(automation.time, "sleep", lambda _: None)
    monkeypatch.setattr(
        automation, "capture_game_image", lambda: (Image.new("RGB", (1616, 939)), game)
    )
    monkeypatch.setattr(
        perception,
        "inspect_image",
        lambda *args, **kwargs: drafts.pop(0),
    )
    monkeypatch.setattr(
        automation,
        "click_game",
        lambda x, y: clicks.append((x, y)) or {"clicked": True, "x": x, "y": y},
    )

    result = automation.advance_game("chi_sim", "维什戴尔")

    assert result["animation_skipped"]["result"]["clicked"] is True
    assert result["animation_closed"]["result"]["clicked"] is True
    assert clicks == [(1067, 230), (1479, 887), (1550, 95), (808, 470)]


@pytest.mark.skipif(os.name != "nt", reason="Windows automation adapter")
def test_advance_enters_castle_after_initial_recruit(monkeypatch):
    game = {"handle": 123, "left": 0, "top": 0, "width": 1616, "height": 939}
    clicks = []

    monkeypatch.setattr(automation, "_require_game", lambda: game)
    monkeypatch.setattr(automation, "focus_game", lambda: {"focused": True})
    monkeypatch.setattr(
        automation, "capture_game_image", lambda: (Image.new("RGB", (1616, 939)), game)
    )
    monkeypatch.setattr(
        perception,
        "inspect_image",
        lambda *args, **kwargs: {
            "status": "ok",
            "text": [
                {"text": "初始招募", "confidence": 0.9, "bounds": (797, 58, 890, 80)},
                {"text": "入", "confidence": 0.96, "bounds": (1523, 424, 1569, 470)},
            ],
        },
    )
    monkeypatch.setattr(
        automation,
        "click_game",
        lambda x, y: clicks.append((x, y)) or {"clicked": True, "x": x, "y": y},
    )

    result = automation.advance_game("chi_sim", "维什戴尔")

    assert result["state"] == "initial_recruit_complete"
    assert result["action"] == "进入古堡"
    assert clicks == [(1535, 479)]


def test_find_game_executable_from_environment(tmp_path, monkeypatch):
    executable = tmp_path / "Arknights.exe"
    executable.write_bytes(b"fixture")
    monkeypatch.setenv("ARKNIGHTS_AI_GAME_EXE", str(executable))

    assert automation.find_game_executable() == executable.resolve()
