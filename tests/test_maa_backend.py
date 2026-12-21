import json
import os

import pytest

from arknights_ai import maa_backend


def test_find_maa_root_from_environment(tmp_path, monkeypatch):
    root = tmp_path / "MAA-test"
    root.mkdir()
    (root / "MaaCore.dll").write_bytes(b"fixture")
    (root / "MaaWin32ControlUnit.dll").write_bytes(b"fixture")
    (root / "resource").mkdir()
    monkeypatch.setenv("ARKNIGHTS_AI_MAA_ROOT", str(root))
    monkeypatch.setattr(maa_backend, "_cached_root", None)

    try:
        assert maa_backend.find_maa_root(refresh=True) == root
    finally:
        monkeypatch.setattr(maa_backend, "_cached_root", None)


def test_build_roguelike_task_has_fixed_start_defaults():
    task = maa_backend.build_roguelike_task(
        {"core_char": "维什戴尔", "starts_count": 1, "difficulty": 0}
    )

    assert task["theme"] == "Phantom"
    assert task["squad"] == "后勤分队"
    assert task["roles"] == "稳扎稳打"
    assert task["core_char"] == "维什戴尔"
    assert task["starts_count"] == 1
    assert task["investment_enabled"] is False


@pytest.mark.parametrize(
    "settings,message",
    [
        ({"theme": "unknown"}, "不支持的集成战略主题"),
        ({"mode": 9}, "不支持的肉鸽模式"),
        ({"starts_count": 0}, "探索次数或难度无效"),
        ({"difficulty": -1}, "探索次数或难度无效"),
    ],
)
def test_build_roguelike_task_rejects_invalid_settings(settings, message):
    with pytest.raises(ValueError, match=message):
        maa_backend.build_roguelike_task(settings)


def test_start_refuses_missing_elevation_before_spawning(monkeypatch):
    monkeypatch.setattr(maa_backend.automation, "_is_elevated", lambda: False)

    with pytest.raises(ValueError, match="elevation_required"):
        maa_backend.start_maa_worker({"core_char": "维什戴尔"})


def test_status_detects_live_and_stale_workers(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    paths = maa_backend._paths()
    status = {
        "state": "running",
        "pid": os.getpid(),
        "task": {"theme": "Phantom"},
        "updated_at": 123.0,
    }
    maa_backend._write_json(paths["status"], status)

    live = maa_backend.maa_status(tmp_path / "MAA")
    assert live["running"] is True
    assert live["state"] == "running"
    assert live["task"] == {"theme": "Phantom"}

    monkeypatch.setattr(maa_backend, "_pid_alive", lambda _: False)
    stale = maa_backend.maa_status(tmp_path / "MAA")
    assert stale["running"] is False
    assert stale["state"] == "stale"
    assert stale["pid"] == 0


def test_worker_reports_error_for_incomplete_resource(tmp_path):
    status_path = tmp_path / "status.json"
    stop_path = tmp_path / "stop.flag"
    user_dir = tmp_path / "user"
    config_path = tmp_path / "config.json"
    config = {
        "root": str(tmp_path / "missing"),
        "hwnd": 1,
        "task": {"theme": "Phantom"},
        "status_path": str(status_path),
        "stop_path": str(stop_path),
        "user_dir": str(user_dir),
    }
    config_path.write_text(json.dumps(config), encoding="utf-8")

    assert maa_backend.run_worker(config_path) == 1
    saved = json.loads(status_path.read_text(encoding="utf-8"))
    assert saved["state"] == "error"
    assert saved["message"] == "ValueError: maa_resource_missing"
    assert not stop_path.exists()


def test_worker_waits_for_elevated_game_launch(tmp_path, monkeypatch):
    executable = tmp_path / "Arknights.exe"
    executable.write_bytes(b"fixture")
    stop_path = tmp_path / "stop.flag"
    status_path = tmp_path / "status.json"
    state = {
        "state": "starting",
        "pid": 1,
        "started_at": 1.0,
        "updated_at": 1.0,
        "message": "测试",
    }
    monkeypatch.setattr(maa_backend.automation, "_find_game_window", lambda: None)
    monkeypatch.setattr(maa_backend.automation, "_is_elevated", lambda: False)

    with pytest.raises(ValueError, match="elevation_required"):
        maa_backend._wait_for_game_window(
            {"game_exe": str(executable)}, state, status_path, stop_path
        )


def test_worker_honors_stop_before_attaching_existing_game(tmp_path, monkeypatch):
    stop_path = tmp_path / "stop.flag"
    stop_path.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(
        maa_backend.automation,
        "_find_game_window",
        lambda: pytest.fail("stop flag must be checked before window lookup"),
    )

    with pytest.raises(maa_backend._StopRequested):
        maa_backend._wait_for_game_window(
            {}, {"state": "starting"}, tmp_path / "status.json", stop_path
        )


def test_start_worker_allows_background_game_launch(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    game_exe = tmp_path / "Arknights.exe"
    game_exe.write_bytes(b"fixture")
    root = tmp_path / "MAA"
    root.mkdir()
    captured = {}

    class FakeProcess:
        pid = 4242

    def fake_popen(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return FakeProcess()

    monkeypatch.setattr(maa_backend.automation, "_is_elevated", lambda: True)
    monkeypatch.setattr(maa_backend, "find_maa_root", lambda refresh=False: root)
    monkeypatch.setattr(
        maa_backend,
        "maa_status",
        lambda _root=None: {"available": True, "running": False},
    )
    monkeypatch.setattr(maa_backend.automation, "_find_game_window", lambda: None)
    monkeypatch.setattr(maa_backend.automation, "find_game_executable", lambda: game_exe)
    monkeypatch.setattr(maa_backend.subprocess, "Popen", fake_popen)

    result = maa_backend.start_maa_worker(
        {"theme": "Phantom", "core_char": "维什戴尔"}, executable="worker.exe"
    )

    config = json.loads(maa_backend._paths()["config"].read_text(encoding="utf-8"))
    assert result == {"available": True, "running": False}
    assert config["hwnd"] == 0
    assert config["game_exe"] == str(game_exe)
    assert config["task"]["squad"] == "后勤分队"
    assert captured["command"][0] == "worker.exe"
    assert "arknights_ai.maa_backend" in captured["command"]
    assert "--worker" in captured["command"]
    assert captured["command"][-1] == str(maa_backend._paths()["config"])


def test_wait_for_window_launches_game_then_attaches(tmp_path, monkeypatch):
    game_exe = tmp_path / "Arknights.exe"
    game_exe.write_bytes(b"fixture")
    responses = iter([None, {"handle": 9876}])
    launched = {}

    class FakeProcess:
        @staticmethod
        def poll():
            return None

    def fake_popen(command, **kwargs):
        launched["command"] = command
        launched["cwd"] = kwargs["cwd"]
        return FakeProcess()

    monkeypatch.setattr(maa_backend.automation, "_find_game_window", lambda: next(responses))
    monkeypatch.setattr(maa_backend.automation, "_is_elevated", lambda: True)
    monkeypatch.setattr(maa_backend.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(maa_backend.time, "sleep", lambda _: None)
    state = {"state": "starting", "message": "正在连接游戏窗口"}

    handle = maa_backend._wait_for_game_window(
        {"game_exe": str(game_exe)},
        state,
        tmp_path / "status.json",
        tmp_path / "stop.flag",
    )

    assert handle == 9876
    assert launched["command"] == [str(game_exe)]
    assert launched["cwd"] == str(tmp_path)
    assert "正在启动" in state["message"]


def test_wait_for_window_can_stop_during_game_startup(tmp_path, monkeypatch):
    game_exe = tmp_path / "Arknights.exe"
    game_exe.write_bytes(b"fixture")
    stop_path = tmp_path / "stop.flag"
    calls = [0]

    class FakeProcess:
        @staticmethod
        def poll():
            return None

    def find_window():
        calls[0] += 1
        if calls[0] >= 2:
            stop_path.write_text("{}", encoding="utf-8")
        return None

    monkeypatch.setattr(maa_backend.automation, "_find_game_window", find_window)
    monkeypatch.setattr(maa_backend.automation, "_is_elevated", lambda: True)
    monkeypatch.setattr(maa_backend.subprocess, "Popen", lambda *args, **kwargs: FakeProcess())
    monkeypatch.setattr(maa_backend.time, "sleep", lambda _: None)

    with pytest.raises(maa_backend._StopRequested):
        maa_backend._wait_for_game_window(
            {"game_exe": str(game_exe)},
            {"state": "starting"},
            tmp_path / "status.json",
            stop_path,
        )
