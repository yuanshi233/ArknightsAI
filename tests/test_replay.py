from __future__ import annotations

from arknights_ai.config import AppConfig, Theme
from arknights_ai.jev import JevError
from arknights_ai.protocol import (
    BattleOperator,
    BattleState,
    BattleTile,
    Bounds,
    Element,
    ElementKind,
    Observation,
    Resources,
    ScreenKind,
    WindowInfo,
)
from arknights_ai.replay import run_replay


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


def obs(
    seq: int,
    screen: ScreenKind,
    elements: list[Element],
    *,
    theme: Theme = Theme.SARKAZ,
    resources: Resources | None = None,
    battle: BattleState | None = None,
    evidence: list[str] | None = None,
    run_id: str = "replay-run",
) -> Observation:
    return Observation(
        run_id=run_id,
        seq=seq,
        window=WindowInfo(width=1280, height=720),
        screen=screen,
        confidence=0.96,
        theme_hint=theme.value,
        elements=elements,
        resources=resources or Resources(),
        battle=battle,
        evidence=evidence or [],
    )


def sarkaz_full_sequence() -> list[Observation]:
    battle = BattleState(
        active=True,
        dp=12,
        speed=1,
        operators=[
            BattleOperator(
                id="op-1",
                name="维什戴尔",
                available=True,
                element_id="operator-1",
            )
        ],
        tiles=[
            BattleTile(
                id="tile-1",
                row=2,
                col=3,
                kind="melee",
                element_id="tile-1",
            ),
            BattleTile(
                id="tile-2",
                row=2,
                col=4,
                kind="ranged",
                element_id="tile-2",
            ),
        ],
    )
    return [
        obs(1, ScreenKind.TITLE, [element("start", "开始游戏")]),
        obs(2, ScreenKind.MAIN_MENU, [element("explore", "开始探索")]),
        obs(
            3,
            ScreenKind.THEME_SELECT,
            [
                element("theme-sarkaz", "萨卡兹的羯磨", ElementKind.OPTION),
                element("theme-jie", "岁的界园志异", ElementKind.OPTION, x=0.5),
            ],
        ),
        obs(
            4,
            ScreenKind.DIFFICULTY,
            [
                element("diff-0", "难度 0", ElementKind.OPTION),
                element("diff-1", "难度 1", ElementKind.OPTION, x=0.5),
            ],
        ),
        obs(
            5,
            ScreenKind.SQUAD,
            [
                element("squad-a", "后勤分队", ElementKind.OPTION),
                element("squad-b", "指挥分队", ElementKind.OPTION, x=0.5),
            ],
        ),
        obs(
            6,
            ScreenKind.ROLES,
            [
                element("roles-a", "稳扎稳打", ElementKind.OPTION),
                element("roles-b", "灵活部署", ElementKind.OPTION, x=0.5),
            ],
        ),
        obs(
            7,
            ScreenKind.OPENING_RECRUIT,
            [
                element("op-core", "维什戴尔", ElementKind.OPERATOR),
                element("op-other", "普通干员", ElementKind.OPERATOR, x=0.5),
            ],
            resources=Resources(hope=5),
        ),
        obs(8, ScreenKind.CONFIRM, [element("confirm", "确认")]),
        obs(9, ScreenKind.ANIMATION, [element("skip", "跳过")]),
        obs(
            10,
            ScreenKind.MAP,
            [
                element(
                    "node-emergency",
                    "紧急作战",
                    ElementKind.NODE,
                    data={"node_kind": "EmergencyOps"},
                ),
                element(
                    "node-encounter",
                    "不期而遇",
                    ElementKind.NODE,
                    data={"node_kind": "Encounter"},
                    x=0.5,
                ),
            ],
            resources=Resources(floor=2, life=4, hope=3, values={"构想": 2, "负荷": 1}),
        ),
        obs(
            11,
            ScreenKind.ENCOUNTER,
            [
                element("opt-risk", "增加负荷，获得收藏品", ElementKind.OPTION),
                element("opt-good", "获得构想与收藏品", ElementKind.OPTION, x=0.5),
            ],
        ),
        obs(
            12,
            ScreenKind.BATTLE,
            [
                element("operator-1", "维什戴尔", ElementKind.OPERATOR, data={"cost": 8}),
                element("tile-1", "tile-1", ElementKind.TILE),
                element("tile-2", "tile-2", ElementKind.TILE, x=0.5),
                element("speed", "二倍速"),
            ],
            battle=battle,
        ),
        obs(
            13,
            ScreenKind.BATTLE_RESULT,
            [element("battle-next", "继续")],
            evidence=["作战成功"],
        ),
        obs(14, ScreenKind.REWARD, [element("reward-next", "继续")]),
        obs(
            15,
            ScreenKind.SETTLEMENT,
            [element("settle-confirm", "确认")],
            evidence=["探索成功"],
        ),
        obs(
            16,
            ScreenKind.SETTLEMENT,
            [element("settle-confirm-2", "确认")],
            evidence=["探索成功"],
        ),
    ]


def test_replay_runs_full_sarkaz_flow_and_restarts_for_requested_count() -> None:
    cfg = AppConfig(
        theme=Theme.SARKAZ,
        core_char="维什戴尔",
        starts_count=2,
        difficulty=0,
    )
    result = run_replay(sarkaz_full_sequence(), cfg, provider="mock")
    assert result["finished"] is True
    assert result["errors"] == []
    assert result["complete"] is not None
    assert result["complete"]["outcome"] == "passed"
    assert result["complete"]["completed_runs"] == 2
    assert result["complete"]["remaining_runs"] == 0
    assert result["stats"]["observations"] == 16
    assert any(action["kind"] == "restart" for action in result["actions"])
    assert any(action["kind"] == "deploy" for action in result["actions"])
    assert result["stats"]["jev_decisions"] >= 3
    assert all(item["success"] for item in result["results"])


def test_replay_jiegarden_flow_uses_copper_and_finishes(tmp_path) -> None:
    cfg = AppConfig(theme=Theme.JIEGARDEN, starts_count=1, core_char="维什戴尔")
    sequence = [
        obs(
            1,
            ScreenKind.THEME_SELECT,
            [element("theme-jie", "岁的界园志异", ElementKind.OPTION)],
            theme=Theme.JIEGARDEN,
        ),
        obs(
            2,
            ScreenKind.MAP,
            [
                element(
                    "node-play",
                    "常乐节点",
                    ElementKind.NODE,
                    data={"node_kind": "Playtime"},
                ),
                element(
                    "node-shop",
                    "诡异行商",
                    ElementKind.NODE,
                    data={"node_kind": "RogueTrader"},
                    x=0.5,
                ),
            ],
            theme=Theme.JIEGARDEN,
            resources=Resources(floor=1, life=4, ingots=10, values={"票券": 1, "铜钱": 12}),
        ),
        obs(
            3,
            ScreenKind.SETTLEMENT,
            [element("confirm", "确认")],
            theme=Theme.JIEGARDEN,
            evidence=["通关成功"],
        ),
    ]
    result = run_replay(sequence, cfg, provider="mock")
    assert result["complete"] is not None
    assert result["complete"]["outcome"] == "passed"
    assert result["complete"]["completed_runs"] == 1
    assert any(action["kind"] == "select_node" for action in result["actions"])
    assert result["errors"] == []


class FailingClient:
    def __init__(self):
        self.calls = 0

    def choose(self, decision, observation, state):
        self.calls += 1
        raise JevError("model_unavailable", "simulated model failure", retryable=True)


def test_replay_model_failure_never_executes_unvalidated_action() -> None:
    cfg = AppConfig(
        theme=Theme.SARKAZ,
        starts_count=3,
        max_consecutive_failures=2,
    )
    sequence = [
        obs(
            1,
            ScreenKind.MAP,
            [
                element("node-a", "紧急作战", ElementKind.NODE, data={"node_kind": "EmergencyOps"}),
                element(
                    "node-b", "不期而遇", ElementKind.NODE, data={"node_kind": "Encounter"}, x=0.5
                ),
                element("confirm", "确认"),
            ],
        ),
        obs(2, ScreenKind.UNKNOWN, []),
    ]
    client = FailingClient()
    result = run_replay(sequence, cfg, provider="jev", client=client)
    assert client.calls == 1
    assert result["complete"] is not None
    assert result["complete"]["outcome"] == "error"
    assert all(action["kind"] in {"exit_run", "stop"} for action in result["actions"])
    assert result["actions"][0]["metadata"]["recovery"] is True
    assert result["actions"][0]["steps"][0]["element_id"] == "confirm"
    assert result["errors"] == []


class IllegalCandidateClient:
    def choose(self, decision, observation, state):
        return "not-a-real-candidate"


def test_replay_rejects_model_choice_outside_candidates() -> None:
    cfg = AppConfig(theme=Theme.SARKAZ, starts_count=2, max_consecutive_failures=1)
    seq = [
        obs(
            1,
            ScreenKind.MAP,
            [
                element("node-a", "紧急作战", ElementKind.NODE, data={"node_kind": "EmergencyOps"}),
                element(
                    "node-b", "不期而遇", ElementKind.NODE, data={"node_kind": "Encounter"}, x=0.5
                ),
                element("confirm", "确认"),
            ],
        )
    ]
    result = run_replay(seq, cfg, provider="jev", client=IllegalCandidateClient())
    assert result["complete"] is not None
    assert result["complete"]["outcome"] == "error"
    assert all(action["kind"] in {"exit_run", "stop"} for action in result["actions"])
    assert all(
        step.get("element_id") in {"confirm", "node-a", "node-b"}
        for action in result["actions"]
        for step in action["steps"]
    )
