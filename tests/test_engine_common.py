from __future__ import annotations

from arknights_ai.config import AppConfig, Theme
from arknights_ai.engine.common import BaseThemePlugin, settlement_outcome
from arknights_ai.protocol import (
    ActionKind,
    Bounds,
    Element,
    ElementKind,
    Observation,
    Outcome,
    Resources,
    RunComplete,
    ScreenKind,
    WindowInfo,
)


class MinimalPlugin(BaseThemePlugin):
    theme = Theme.PHANTOM
    display_name = "测试主题"


def element(
    element_id: str,
    kind: ElementKind,
    label: str,
    *,
    x: float = 0.2,
    y: float = 0.2,
    data: dict | None = None,
    enabled: bool = True,
) -> Element:
    return Element(
        id=element_id,
        kind=kind,
        label=label,
        bounds=Bounds(x=x, y=y, width=0.2, height=0.1),
        confidence=0.9,
        enabled=enabled,
        data=data or {},
    )


def observation(
    screen: ScreenKind,
    elements: list[Element] | None = None,
    *,
    seq: int = 1,
    confidence: float = 0.9,
    resources: Resources | None = None,
    evidence: list[str] | None = None,
    battle=None,
) -> Observation:
    return Observation(
        run_id="run-test",
        seq=seq,
        window=WindowInfo(width=1280, height=720, foreground=True),
        screen=screen,
        confidence=confidence,
        elements=elements or [],
        resources=resources or Resources(),
        evidence=evidence or [],
        battle=battle,
    )


def plugin() -> MinimalPlugin:
    return MinimalPlugin()


def test_unknown_and_low_confidence_screen_stop_safely():
    instance = plugin()
    state = instance.initial_state("run-test", AppConfig())

    unknown = instance.step(state, observation(ScreenKind.UNKNOWN), state.config)
    assert unknown.action is not None
    assert unknown.action.kind == ActionKind.STOP
    assert unknown.action.metadata["error"] == "unknown_screen"

    low = instance.step(
        state,
        observation(
            ScreenKind.MAP,
            [element("node.1", ElementKind.NODE, "作战")],
            confidence=0.1,
        ),
        state.config,
    )
    assert low.action is not None
    assert low.action.kind == ActionKind.STOP
    assert low.action.metadata["error"] == "low_confidence_screen"


def test_title_confirm_and_menu_clicks_use_element_ids():
    instance = plugin()
    config = AppConfig()
    state = instance.initial_state("run-test", config)

    title = instance.step(
        state,
        observation(ScreenKind.TITLE, [element("btn.start", ElementKind.BUTTON, "开始游戏")]),
        config,
    )
    assert title.action is not None
    assert title.action.steps[0].element_id == "btn.start"

    menu = instance.step(
        state,
        observation(
            ScreenKind.MAIN_MENU,
            [element("btn.explore", ElementKind.BUTTON, "开始探索")],
            seq=2,
        ),
        config,
    )
    assert menu.action is not None
    assert menu.action.steps[0].element_id == "btn.explore"

    confirm = instance.step(
        state,
        observation(
            ScreenKind.CONFIRM,
            [
                element("btn.cancel", ElementKind.BUTTON, "取消"),
                element("btn.ok", ElementKind.BUTTON, "确认招募"),
            ],
            seq=3,
        ),
        config,
    )
    assert confirm.action is not None
    assert confirm.action.steps[0].element_id == "btn.ok"


def test_map_multiple_nodes_decide_and_single_node_acts():
    instance = plugin()
    config = AppConfig()
    state = instance.initial_state("run-test", config)
    nodes = [
        element("node.combat", ElementKind.NODE, "作战", y=0.4),
        element("node.encounter", ElementKind.NODE, "不期而遇", y=0.2),
    ]

    turn = instance.step(state, observation(ScreenKind.MAP, nodes), config)

    assert turn.decision is not None
    assert turn.decision.kind == "strategy"
    assert len(turn.decision.candidates) == 2
    assert {candidate.candidate_id for candidate in turn.decision.candidates} == {
        "map.node.combat",
        "map.node.encounter",
    }
    assert all(
        candidate.action.observation_seq == 1
        and candidate.action.kind == ActionKind.SELECT_NODE
        and candidate.action.steps[0].element_id
        for candidate in turn.decision.candidates
    )

    single = instance.step(
        state,
        observation(ScreenKind.MAP, [nodes[0]], seq=2),
        config,
    )
    assert single.decision is None
    assert single.action is not None
    assert single.action.kind == ActionKind.SELECT_NODE


def test_recruit_core_operator_is_local_and_unknown_list_is_decision():
    config = AppConfig(core_char="维什戴尔")
    instance = plugin()
    state = instance.initial_state("run-test", config)
    operators = [
        element("op.a", ElementKind.OPERATOR, "泡普卡"),
        element("op.b", ElementKind.OPERATOR, "维什戴尔"),
    ]

    core = instance.step(state, observation(ScreenKind.RECRUIT, operators), config)
    assert core.action is not None
    assert core.action.kind == ActionKind.RECRUIT
    assert core.action.steps[0].element_id == "op.b"

    other = instance.step(
        state,
        observation(
            ScreenKind.RECRUIT,
            [
                element("op.c", ElementKind.OPERATOR, "泡普卡"),
                element("op.d", ElementKind.OPERATOR, "安赛尔"),
            ],
            seq=2,
        ),
        config,
    )
    assert other.decision is not None
    assert {candidate.candidate_id for candidate in other.decision.candidates} == {
        "recruit.op.c",
        "recruit.op.d",
    }


def test_shop_skips_unaffordable_items_and_offers_leave():
    instance = plugin()
    config = AppConfig()
    state = instance.initial_state("run-test", config)
    elements = [
        element("item.expensive", ElementKind.ITEM, "昂贵藏品", data={"price": 30}),
        element("item.cheap", ElementKind.ITEM, "希望补给", data={"price": 4}),
        element("btn.leave", ElementKind.BUTTON, "离开商店"),
    ]

    turn = instance.step(
        state,
        observation(
            ScreenKind.SHOP,
            elements,
            resources=Resources(ingots=5),
        ),
        config,
    )

    assert turn.decision is not None
    ids = {candidate.candidate_id for candidate in turn.decision.candidates}
    assert ids == {"shop.item.cheap", "shop.leave.btn.leave"}
    assert any(
        candidate.action.kind == ActionKind.SHOP_BUY for candidate in turn.decision.candidates
    )
    assert any(
        candidate.action.kind == ActionKind.SHOP_LEAVE for candidate in turn.decision.candidates
    )

    only_leave = instance.step(
        state,
        observation(
            ScreenKind.SHOP,
            [element("btn.leave", ElementKind.BUTTON, "离开商店")],
            seq=2,
            resources=Resources(ingots=0),
        ),
        config,
    )
    assert only_leave.action is not None
    assert only_leave.action.kind == ActionKind.SHOP_LEAVE


def test_encounter_and_collectible_are_strategy_decisions():
    instance = plugin()
    config = AppConfig()
    state = instance.initial_state("run-test", config)
    encounter = instance.step(
        state,
        observation(
            ScreenKind.ENCOUNTER,
            [
                element("opt.accept", ElementKind.OPTION, "接受"),
                element("opt.refuse", ElementKind.OPTION, "拒绝"),
            ],
        ),
        config,
    )
    assert encounter.decision is not None
    assert encounter.decision.kind == "strategy"
    assert [candidate.action.kind for candidate in encounter.decision.candidates] == [
        ActionKind.EVENT_CHOICE,
        ActionKind.EVENT_CHOICE,
    ]

    collectible = instance.step(
        state,
        observation(
            ScreenKind.COLLECTIBLE,
            [
                element("item.atk", ElementKind.ITEM, "攻击藏品"),
                element("item.hp", ElementKind.ITEM, "生命藏品"),
            ],
            seq=2,
        ),
        config,
    )
    assert collectible.decision is not None
    assert len(collectible.decision.candidates) == 2


def test_animation_waits_when_skip_is_absent_and_settlement_falls_back():
    instance = plugin()
    config = AppConfig(starts_count=2)
    state = instance.initial_state("run-test", config)

    animation = instance.step(state, observation(ScreenKind.ANIMATION), config)
    assert animation.action is not None
    assert animation.action.kind == ActionKind.WAIT
    assert animation.action.steps[0].duration_ms == 800

    settlement = instance.step(
        state,
        observation(ScreenKind.SETTLEMENT, evidence=["作战失败"], seq=2),
        config,
    )
    assert settlement.action is not None
    assert settlement.action.kind == ActionKind.RESTART
    assert settlement.action.steps[0].x == 0.5
    assert settlement.action.steps[0].y == 0.85
    assert settlement.action.metadata["run_finished"] is True
    assert settlement.action.metadata["outcome"] == "failed"
    assert state.completed_runs == 1


def test_settlement_restart_then_complete_after_last_run():
    instance = plugin()
    config = AppConfig(starts_count=2)
    state = instance.initial_state("run-test", config)

    first = instance.step(
        state,
        observation(
            ScreenKind.SETTLEMENT,
            [element("btn.next", ElementKind.BUTTON, "继续")],
            evidence=["作战失败"],
        ),
        config,
    )
    assert first.action is not None
    assert first.action.kind == ActionKind.RESTART
    assert first.action.steps[0].element_id == "btn.next"

    second = instance.step(
        state,
        observation(ScreenKind.SETTLEMENT, evidence=["探索成功"], seq=2),
        config,
    )
    assert second.complete is not None
    assert isinstance(second.complete, RunComplete)
    assert second.complete.outcome == Outcome.PASSED
    assert second.complete.completed_runs == 2
    assert second.complete.remaining_runs == 0
    assert state.completed_runs == 2


def test_consecutive_failures_stop_loop_before_remaining_runs():
    instance = plugin()
    config = AppConfig(starts_count=5, max_consecutive_failures=2)
    state = instance.initial_state("run-test", config)
    state.consecutive_failures = 1

    turn = instance.step(
        state,
        observation(ScreenKind.SETTLEMENT, evidence=["探索失败"]),
        config,
    )

    assert turn.complete is not None
    assert turn.complete.outcome == Outcome.ERROR
    assert turn.complete.message == "连续 2 局失败，达到停止阈值"
    assert turn.complete.summary["error"] == "consecutive_run_failures"


def test_settlement_outcome_requires_failure_evidence_to_win():
    assert (
        settlement_outcome(observation(ScreenKind.SETTLEMENT, evidence=["探索成功"]))
        == Outcome.PASSED
    )
    assert (
        settlement_outcome(observation(ScreenKind.SETTLEMENT, evidence=["作战失败"]))
        == Outcome.FAILED
    )
    assert settlement_outcome(observation(ScreenKind.SETTLEMENT)) == Outcome.FAILED
