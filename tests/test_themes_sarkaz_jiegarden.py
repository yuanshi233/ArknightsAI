from __future__ import annotations

from arknights_ai.config import AppConfig, Theme
from arknights_ai.engine.themes import get_theme_plugin, registered_themes
from arknights_ai.protocol import (
    ActionKind,
    Bounds,
    Element,
    ElementKind,
    Observation,
    Outcome,
    Resources,
    ScreenKind,
    WindowInfo,
)


def element(
    element_id: str,
    label: str,
    kind: ElementKind = ElementKind.OPTION,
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
    theme: Theme,
    screen: ScreenKind,
    elements: list[Element],
    *,
    seq: int = 1,
    resources: Resources | None = None,
    evidence: list[str] | None = None,
    run_id: str = "run-theme",
) -> Observation:
    return Observation(
        run_id=run_id,
        seq=seq,
        window=WindowInfo(width=1280, height=720),
        screen=screen,
        confidence=0.95,
        theme_hint=theme.value,
        elements=elements,
        resources=resources or Resources(),
        evidence=evidence or [],
    )


def config(theme: Theme, **overrides) -> AppConfig:
    data = {
        "theme": theme,
        "core_char": "维什戴尔",
        "starts_count": 1,
        "difficulty": 0,
    }
    data.update(overrides)
    return AppConfig(**data)


def test_all_five_themes_are_registered() -> None:
    assert set(registered_themes()) == {
        Theme.PHANTOM,
        Theme.MIZUKI,
        Theme.SAMI,
        Theme.SARKAZ,
        Theme.JIEGARDEN,
    }
    assert get_theme_plugin(Theme.SARKAZ).display_name.startswith("萨卡兹")
    assert get_theme_plugin(Theme.JIEGARDEN).display_name.startswith("界园")


def test_sarkaz_observes_theme_resources_and_prioritizes_nodes() -> None:
    plugin = get_theme_plugin(Theme.SARKAZ)
    cfg = config(Theme.SARKAZ)
    state = plugin.initial_state("run-theme", cfg)
    obs = observation(
        Theme.SARKAZ,
        ScreenKind.MAP,
        [
            element("node-a", "紧急作战", ElementKind.NODE, data={"node_kind": "EmergencyOps"}),
            element(
                "node-b",
                "不期而遇",
                ElementKind.NODE,
                data={"node_kind": "Encounter"},
                x=0.4,
            ),
        ],
        resources=Resources(floor=2, life=4, hope=3, values={"构想": 3, "负荷": 2}),
    )
    turn = plugin.step(state, obs, cfg)
    assert turn.decision is not None
    assert state.values["sarkaz_ideas"] == 3
    assert state.values["sarkaz_burden"] == 2
    ranked = sorted(turn.decision.candidates, key=lambda item: -item.priority)
    assert ranked[0].candidate_id == "map.node-b"
    assert all(candidate.action.steps[0].element_id in {"node-a", "node-b"} for candidate in ranked)


def test_sarkaz_high_burden_changes_shop_encounter_and_collectible_priority() -> None:
    plugin = get_theme_plugin(Theme.SARKAZ)
    cfg = config(Theme.SARKAZ)
    state = plugin.initial_state("run-theme", cfg)
    plugin.observe_theme(
        state,
        observation(
            Theme.SARKAZ,
            ScreenKind.MAP,
            [],
            resources=Resources(ingots=10, values={"负荷": 4, "构想": 1}),
        ),
        cfg,
    )
    safe = element("opt-safe", "降低负荷，获得收藏品")
    risky = element("opt-risk", "增加负荷，获得收藏品")
    assert plugin.encounter_priority(
        state, safe, observation(Theme.SARKAZ, ScreenKind.MAP, []), cfg
    ) > plugin.encounter_priority(state, risky, observation(Theme.SARKAZ, ScreenKind.MAP, []), cfg)
    cheap = element("shop-a", "收藏品", ElementKind.ITEM, data={"price": 3})
    expensive = element("shop-b", "昂贵藏品", ElementKind.ITEM, data={"price": 99})
    shop_obs = observation(
        Theme.SARKAZ,
        ScreenKind.SHOP,
        [cheap, expensive],
        resources=Resources(ingots=10, values={"负荷": 4}),
    )
    assert plugin.shop_priority(state, cheap, shop_obs, cfg) > 50
    assert plugin.shop_priority(state, expensive, shop_obs, cfg) < 0
    burden_item = element("col-b", "负荷 +1 的藏品", ElementKind.ITEM)
    attack_item = element("col-a", "攻击力提升的藏品", ElementKind.ITEM)
    col_obs = observation(
        Theme.SARKAZ,
        ScreenKind.COLLECTIBLE,
        [burden_item, attack_item],
        resources=Resources(values={"负荷": 4}),
    )
    assert plugin.collectible_priority(
        state, attack_item, col_obs, cfg
    ) > plugin.collectible_priority(state, burden_item, col_obs, cfg)


def test_sarkaz_core_operator_and_battle_priority() -> None:
    plugin = get_theme_plugin(Theme.SARKAZ)
    cfg = config(Theme.SARKAZ)
    state = plugin.initial_state("run-theme", cfg)
    core = element("op-core", "维什戴尔", ElementKind.OPERATOR)
    other = element("op-other", "普通干员", ElementKind.OPERATOR)
    obs = observation(
        Theme.SARKAZ, ScreenKind.OPENING_RECRUIT, [core, other], resources=Resources(hope=5)
    )
    assert plugin.recruit_priority(state, core, obs, cfg) > plugin.recruit_priority(
        state, other, obs, cfg
    )
    base = plugin.battle_priority({"battle_action": "wait"}, state, obs, cfg)
    skill = plugin.battle_priority(
        {"battle_action": "skill", "operator_name": "维什戴尔"}, state, obs, cfg
    )
    assert skill > base
    assert (
        plugin.leave_priority(
            state,
            observation(Theme.SARKAZ, ScreenKind.SHOP, [], resources=Resources(ingots=2)),
            cfg,
        )
        >= 60
    )


def test_jiegarden_coppers_tickets_and_playtime_node() -> None:
    plugin = get_theme_plugin(Theme.JIEGARDEN)
    cfg = config(Theme.JIEGARDEN)
    state = plugin.initial_state("run-theme", cfg)
    obs = observation(
        Theme.JIEGARDEN,
        ScreenKind.MAP,
        [
            element("node-a", "常乐节点", ElementKind.NODE, data={"node_kind": "Playtime"}),
            element(
                "node-b",
                "紧急作战",
                ElementKind.NODE,
                data={"node_kind": "EmergencyOps"},
                x=0.4,
            ),
            element(
                "node-c", "诡异行商", ElementKind.NODE, data={"node_kind": "RogueTrader"}, x=0.7
            ),
        ],
        resources=Resources(floor=2, life=4, ingots=12, values={"票券": 2, "铜钱": 12}),
    )
    turn = plugin.step(state, obs, cfg)
    assert state.values["jie_tickets"] == 2
    assert state.values["jie_coppers"] == 12
    assert turn.decision is not None
    ranked = sorted(turn.decision.candidates, key=lambda item: -item.priority)
    assert ranked[0].candidate_id == "map.node-a"
    assert ranked[0].priority >= 112
    assert turn.decision.candidates[0].action.observation_seq == obs.seq


def test_jiegarden_shop_uses_copper_budget_and_encounter_penalizes_low_life() -> None:
    plugin = get_theme_plugin(Theme.JIEGARDEN)
    cfg = config(Theme.JIEGARDEN)
    state = plugin.initial_state("run-theme", cfg)
    plugin.observe_theme(
        state,
        observation(
            Theme.JIEGARDEN,
            ScreenKind.MAP,
            [],
            resources=Resources(life=2, ingots=3, values={"票券": 0, "铜钱": 8}),
        ),
        cfg,
    )
    affordable = element(
        "shop-a",
        "通宝藏品",
        ElementKind.ITEM,
        data={"price": 5, "currency": "copper"},
    )
    unaffordable = element(
        "shop-b",
        "昂贵通宝",
        ElementKind.ITEM,
        data={"price": 20, "currency": "copper"},
    )
    shop_obs = observation(Theme.JIEGARDEN, ScreenKind.SHOP, [affordable, unaffordable])
    assert plugin.shop_priority(state, affordable, shop_obs, cfg) > 50
    assert plugin.shop_priority(state, unaffordable, shop_obs, cfg) < 0
    lose_life = element("opt-a", "失去生命，获得通宝")
    reward = element("opt-b", "获得通宝与票券", x=0.4)
    encounter_obs = observation(Theme.JIEGARDEN, ScreenKind.ENCOUNTER, [lose_life, reward])
    assert plugin.encounter_priority(state, reward, encounter_obs, cfg) > plugin.encounter_priority(
        state, lose_life, encounter_obs, cfg
    )
    assert plugin.leave_priority(state, shop_obs, cfg) >= 50


def test_theme_settlement_updates_counts_and_preserves_theme_state() -> None:
    for theme in (Theme.SARKAZ, Theme.JIEGARDEN):
        plugin = get_theme_plugin(theme)
        cfg = config(theme, starts_count=2)
        state = plugin.initial_state("run-theme", cfg)
        plugin.observe_theme(
            state,
            observation(
                theme,
                ScreenKind.MAP,
                [],
                resources=Resources(values={"构想": 2, "票券": 1, "铜钱": 4}),
            ),
            cfg,
        )
        settlement = observation(
            theme,
            ScreenKind.SETTLEMENT,
            [element("confirm", "确认", ElementKind.BUTTON)],
            evidence=["探索成功"],
        )
        turn = plugin.step(state, settlement, cfg)
        assert turn.action is not None
        assert turn.action.kind == ActionKind.RESTART
        assert turn.action.metadata["run_finished"] is True
        assert turn.action.metadata["outcome"] == Outcome.PASSED.value
        assert state.completed_runs == 1
        assert state.values.get("sarkaz_ideas") == 2 or state.values.get("jie_tickets") == 1
        final = plugin.step(
            state,
            observation(
                theme,
                ScreenKind.SETTLEMENT,
                [element("confirm", "确认", ElementKind.BUTTON)],
                seq=2,
                evidence=["探索成功"],
            ),
            cfg,
        )
        assert final.complete is not None
        assert final.complete.outcome == Outcome.PASSED
        assert final.complete.completed_runs == 2


def test_failed_settlement_stops_after_consecutive_failures() -> None:
    plugin = get_theme_plugin(Theme.SARKAZ)
    cfg = config(Theme.SARKAZ, starts_count=5, max_consecutive_failures=2)
    state = plugin.initial_state("run-consecutive", cfg)
    for seq in (1, 2):
        turn = plugin.step(
            state,
            observation(
                Theme.SARKAZ,
                ScreenKind.SETTLEMENT,
                [element("confirm", "确认", ElementKind.BUTTON)],
                seq=seq,
                evidence=["探索失败"],
            ),
            cfg,
        )
    assert turn.complete is not None
    assert turn.complete.outcome == Outcome.ERROR
    assert state.consecutive_failures == 2
