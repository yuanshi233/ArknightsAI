from __future__ import annotations

from pathlib import Path

import pytest

from arknights_ai.config import AppConfig, Theme
from arknights_ai.frontend import SubprocessTransport, run_frontend_loop
from arknights_ai.protocol import (
    BattleOperator,
    BattleState,
    BattleTile,
    Bounds,
    Element,
    ElementKind,
    Observation,
    Outcome,
    Resources,
    ScreenKind,
    WindowInfo,
)

THEME_LABELS = {
    Theme.PHANTOM: "傀影与猩红孤钻",
    Theme.MIZUKI: "水月与深蓝之树",
    Theme.SAMI: "探索者的银凇止境",
    Theme.SARKAZ: "萨卡兹的羯磨",
    Theme.JIEGARDEN: "岁的界园志异",
}


def element(
    element_id: str,
    label: str,
    kind: ElementKind = ElementKind.BUTTON,
    *,
    data: dict | None = None,
    x: float = 0.1,
) -> Element:
    return Element(
        id=element_id,
        kind=kind,
        label=label,
        bounds=Bounds(x=x, y=0.2, width=0.2, height=0.1),
        data=data or {},
    )


def observation(
    seq: int,
    screen: ScreenKind,
    elements: list[Element],
    theme: Theme,
    *,
    resources: Resources | None = None,
    battle: BattleState | None = None,
    evidence: list[str] | None = None,
    run_id: str = "cli-run",
) -> Observation:
    return Observation(
        run_id=run_id,
        seq=seq,
        window=WindowInfo(width=1280, height=720),
        screen=screen,
        confidence=0.97,
        theme_hint=theme.value,
        elements=elements,
        resources=resources or Resources(),
        battle=battle,
        evidence=evidence or [],
    )


def full_sequence(theme: Theme) -> list[Observation]:
    battle = BattleState(
        active=True,
        dp=15,
        speed=1,
        operators=[
            BattleOperator(
                id="op-1",
                name="维什戴尔",
                available=True,
                element_id="operator-1",
                skill_ready=True,
            )
        ],
        tiles=[
            BattleTile(id="tile-1", row=2, col=3, kind="melee", element_id="tile-1"),
            BattleTile(id="tile-2", row=2, col=4, kind="ranged", element_id="tile-2"),
        ],
    )
    label = THEME_LABELS[theme]
    common_second_half = [
        observation(8, ScreenKind.CONFIRM, [element("confirm", "确认")], theme),
        observation(
            9,
            ScreenKind.MAP,
            [element("node-map", "不期而遇", ElementKind.NODE)],
            theme,
            resources=Resources(floor=1, life=5, hope=4),
        ),
        observation(
            10,
            ScreenKind.ENCOUNTER,
            [
                element("opt-a", "继续前进", ElementKind.OPTION),
                element("opt-b", "离开", ElementKind.OPTION, x=0.5),
            ],
            theme,
        ),
        observation(
            11,
            ScreenKind.BATTLE,
            [
                element("operator-1", "维什戴尔", ElementKind.OPERATOR, data={"cost": 8}),
                element("tile-1", "tile-1", ElementKind.TILE),
                element("tile-2", "tile-2", ElementKind.TILE, x=0.5),
            ],
            theme,
            battle=battle,
        ),
        observation(
            12,
            ScreenKind.BATTLE_RESULT,
            [element("continue", "继续")],
            theme,
            evidence=["作战成功"],
        ),
        observation(13, ScreenKind.REWARD, [element("reward", "继续")], theme),
        observation(
            14, ScreenKind.SETTLEMENT, [element("settle", "确认")], theme, evidence=["探索成功"]
        ),
        observation(15, ScreenKind.MAIN_MENU, [element("explore", "开始探索")], theme),
        observation(
            16, ScreenKind.THEME_SELECT, [element("theme-option", label, ElementKind.OPTION)], theme
        ),
        observation(
            17,
            ScreenKind.DIFFICULTY,
            [element("difficulty-0", "难度 0", ElementKind.OPTION)],
            theme,
        ),
        observation(
            18, ScreenKind.SQUAD, [element("squad", "后勤分队", ElementKind.OPTION)], theme
        ),
        observation(
            19, ScreenKind.ROLES, [element("roles", "稳扎稳打", ElementKind.OPTION)], theme
        ),
        observation(
            20,
            ScreenKind.OPENING_RECRUIT,
            [element("core", "维什戴尔", ElementKind.OPERATOR)],
            theme,
        ),
        observation(21, ScreenKind.CONFIRM, [element("confirm-2", "确认")], theme),
        observation(
            22,
            ScreenKind.MAP,
            [element("node-map-2", "不期而遇", ElementKind.NODE)],
            theme,
            resources=Resources(floor=1, life=5, hope=4),
        ),
        observation(
            23, ScreenKind.SETTLEMENT, [element("settle-2", "确认")], theme, evidence=["探索成功"]
        ),
    ]
    return [
        observation(0, ScreenKind.TITLE, [element("start", "开始游戏")], theme),
        observation(1, ScreenKind.MAIN_MENU, [element("explore", "开始探索")], theme),
        observation(
            2, ScreenKind.THEME_SELECT, [element("theme-option", label, ElementKind.OPTION)], theme
        ),
        observation(
            3, ScreenKind.DIFFICULTY, [element("difficulty-0", "难度 0", ElementKind.OPTION)], theme
        ),
        observation(4, ScreenKind.SQUAD, [element("squad", "后勤分队", ElementKind.OPTION)], theme),
        observation(5, ScreenKind.ROLES, [element("roles", "稳扎稳打", ElementKind.OPTION)], theme),
        observation(
            6,
            ScreenKind.OPENING_RECRUIT,
            [element("core", "维什戴尔", ElementKind.OPERATOR)],
            theme,
        ),
        observation(7, ScreenKind.CONFIRM, [element("confirm", "确认")], theme),
        *common_second_half,
    ]


@pytest.mark.parametrize("theme", list(Theme))
def test_frontend_spawns_cli_backend_and_completes_two_runs_for_every_theme(
    theme: Theme, tmp_path: Path
) -> None:
    sequence = full_sequence(theme)
    config = AppConfig(
        theme=theme,
        starts_count=2,
        step_interval_ms=50,
        log_dir=tmp_path / "logs",
        capture_dir=tmp_path / "captures",
        action_timeout_ms=10_000,
        max_iterations=40,
    )
    transport = SubprocessTransport(config, provider="mock")
    executed: list[tuple[str, bool]] = []

    def capture(cfg: AppConfig, run_id: str, seq: int) -> Observation:
        if seq >= len(sequence):
            raise ValueError(f"observation sequence exhausted at {seq}")
        item = sequence[seq].model_copy(update={"run_id": run_id, "seq": seq})
        return item

    def execute(obs: Observation, action, live: bool) -> tuple[bool, int, str | None]:
        executed.append((action.kind.value, live))
        return True, len(action.steps), None

    try:
        result = run_frontend_loop(
            config,
            transport,
            live=False,
            capture_fn=capture,
            execute_fn=execute,
            run_id="cli-run",
            sleep_fn=lambda _: None,
        )
    finally:
        transport.close()

    assert result.outcome == Outcome.PASSED, result.message
    assert result.completed_runs == 2
    assert result.remaining_runs == 0
    assert executed
    assert all(live is False for _, live in executed)
    assert any(kind == "restart" for kind, _ in executed)
    assert (config.log_dir / "session-cli-run.jsonl").is_file()
