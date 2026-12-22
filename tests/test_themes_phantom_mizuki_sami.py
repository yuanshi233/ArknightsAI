from __future__ import annotations

from arknights_ai.config import AppConfig, Theme
from arknights_ai.engine.themes import base as theme_base
from arknights_ai.engine.themes.mizuki import MizukiPlugin
from arknights_ai.engine.themes.phantom import PhantomPlugin
from arknights_ai.engine.themes.sami import SamiPlugin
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


def element(
    element_id: str,
    kind: ElementKind,
    label: str,
    *,
    data: dict | None = None,
) -> Element:
    return Element(
        id=element_id,
        kind=kind,
        label=label,
        bounds=Bounds(x=0.2, y=0.2, width=0.2, height=0.1),
        confidence=0.9,
        data=data or {},
    )


def observation(
    screen: ScreenKind,
    elements: list[Element] | None = None,
    *,
    seq: int = 1,
    resources: Resources | None = None,
    battle: BattleState | None = None,
) -> Observation:
    return Observation(
        run_id="run-theme",
        seq=seq,
        window=WindowInfo(width=1280, height=720, foreground=True),
        screen=screen,
        confidence=0.95,
        elements=elements or [],
        resources=resources or Resources(),
        battle=battle,
    )


def test_three_theme_classes_register_in_theme_registry():
    assert theme_base._REGISTRY[Theme.PHANTOM] is PhantomPlugin
    assert theme_base._REGISTRY[Theme.MIZUKI] is MizukiPlugin
    assert theme_base._REGISTRY[Theme.SAMI] is SamiPlugin


def test_phantom_priorities_follow_node_type_and_life():
    plugin = PhantomPlugin()
    config = AppConfig(theme=Theme.PHANTOM)
    state = plugin.initial_state("run-theme", config)
    boss = element("node.boss", ElementKind.NODE, "险路恶敌")
    combat = element("node.combat", ElementKind.NODE, "作战")
    safe = element("node.safe", ElementKind.NODE, "安全的角落")
    emergency = element("node.emergency", ElementKind.NODE, "紧急作战")
    obs = observation(
        ScreenKind.MAP,
        [boss, combat, safe, emergency],
        resources=Resources(floor=1, life=2),
    )

    assert plugin.node_priority(state, boss, obs, config) > plugin.node_priority(
        state, combat, obs, config
    )
    assert plugin.node_priority(state, safe, obs, config) > plugin.node_priority(
        state, emergency, obs, config
    )
    plugin.observe_theme(state, obs, config)
    assert state.values["phantom_floor"] == 1
    assert state.values["phantom_difficulty"] == 0


def test_phantom_map_decision_mentions_theme_and_ranks_nodes():
    plugin = PhantomPlugin()
    config = AppConfig(theme=Theme.PHANTOM)
    state = plugin.initial_state("run-theme", config)
    obs = observation(
        ScreenKind.MAP,
        [
            element("node.combat", ElementKind.NODE, "作战"),
            element("node.boss", ElementKind.NODE, "领袖"),
        ],
        resources=Resources(floor=3, life=6),
    )

    turn = plugin.step(state, obs, config)

    assert turn.decision is not None
    assert "傀影与猩红孤钻" in turn.decision.instruction
    assert turn.decision.candidates[0].candidate_id == "map.node.boss"


def test_mizuki_reads_theme_resources_and_prefers_survival_when_low_life():
    plugin = MizukiPlugin()
    config = AppConfig(theme=Theme.MIZUKI)
    state = plugin.initial_state("run-theme", config)
    safe = element("node.safe", ElementKind.NODE, "安全的角落")
    emergency = element("node.emergency", ElementKind.NODE, "紧急作战")
    dice_item = element("item.dice", ElementKind.ITEM, "骰子补给")
    generic = element("item.generic", ElementKind.ITEM, "通用补给")
    obs = observation(
        ScreenKind.MAP,
        [safe, emergency],
        resources=Resources(floor=2, life=2, values={"dice": 2, "light": 1}),
    )

    plugin.observe_theme(state, obs, config)
    assert state.values["mizuki_dice"] == 2
    assert state.values["mizuki_light"] == 1
    assert plugin.node_priority(state, safe, obs, config) > plugin.node_priority(
        state, emergency, obs, config
    )
    assert plugin.shop_priority(state, dice_item, obs, config) > plugin.shop_priority(
        state, generic, obs, config
    )

    turn = plugin.step(
        state,
        observation(
            ScreenKind.ENCOUNTER,
            [
                element("opt.reroll", ElementKind.OPTION, "重掷骰子"),
                element("opt.leave", ElementKind.OPTION, "离开"),
            ],
            seq=2,
            resources=Resources(values={"dice": 2}),
        ),
        config,
    )
    assert turn.decision is not None
    assert "水月与深蓝之树" in turn.decision.instruction
    assert turn.decision.candidates[0].candidate_id == "encounter.opt.reroll"


def test_sami_reads_foldartal_collapse_and_interference():
    plugin = SamiPlugin()
    config = AppConfig(theme=Theme.SAMI)
    state = plugin.initial_state("run-theme", config)
    safe = element("node.safe", ElementKind.NODE, "安全的角落")
    emergency = element("node.emergency", ElementKind.NODE, "紧急作战")
    obs = observation(
        ScreenKind.MAP,
        [safe, emergency],
        resources=Resources(
            floor=4,
            life=4,
            values={"collapse": 6, "interference": 0, "foldartal": 2},
        ),
    )

    plugin.observe_theme(state, obs, config)
    assert state.values["sami_collapse"] == 6
    assert state.values["sami_interference"] == 0
    assert state.values["sami_foldartals"] == 2
    assert plugin.node_priority(state, safe, obs, config) > plugin.node_priority(
        state, emergency, obs, config
    )

    foldartal = element("opt.fold", ElementKind.OPTION, "使用密文板")
    worsened = element("opt.worse", ElementKind.OPTION, "增加坍缩")
    leave = element("opt.leave", ElementKind.OPTION, "离开")
    assert plugin.encounter_priority(state, foldartal, obs, config) > plugin.encounter_priority(
        state, leave, obs, config
    )
    assert plugin.encounter_priority(state, worsened, obs, config) < plugin.encounter_priority(
        state, leave, obs, config
    )

    collectible = plugin.step(
        state,
        observation(
            ScreenKind.COLLECTIBLE,
            [
                element("item.fold", ElementKind.ITEM, "密文板"),
                element("item.generic", ElementKind.ITEM, "通用收藏品"),
            ],
            seq=2,
            resources=Resources(values={"collapse": 6, "interference": 0}),
        ),
        config,
    )
    assert collectible.decision is not None
    assert collectible.decision.candidates[0].candidate_id == "collectible.item.fold"
    assert "萨米" in collectible.decision.instruction


def test_theme_battle_priorities_differ_for_retreat():
    battle = BattleState(
        dp=4,
        operators=[
            BattleOperator(
                id="op.1",
                name="维什戴尔",
                tile_id="tile.1",
                skill_ready=False,
                retreat_available=True,
                element_id="el.op",
            )
        ],
        tiles=[BattleTile(id="tile.1", row=0, col=0, kind="melee", element_id="el.tile")],
    )
    obs = observation(
        ScreenKind.BATTLE,
        [
            element("el.op", ElementKind.OPERATOR, "维什戴尔"),
            element("el.tile", ElementKind.TILE, "格子"),
        ],
        resources=Resources(life=1),
        battle=battle,
    )
    state_phantom = PhantomPlugin().initial_state("run-theme", AppConfig(theme=Theme.PHANTOM))
    state_mizuki = MizukiPlugin().initial_state("run-theme", AppConfig(theme=Theme.MIZUKI))
    state_mizuki.values["mizuki_light"] = 1
    metadata = {"battle_action": "retreat"}

    phantom_score = PhantomPlugin().battle_priority(
        metadata, state_phantom, obs, state_phantom.config
    )
    mizuki_score = MizukiPlugin().battle_priority(metadata, state_mizuki, obs, state_mizuki.config)
    assert mizuki_score == phantom_score + 25

    sami_state = SamiPlugin().initial_state("run-theme", AppConfig(theme=Theme.SAMI))
    sami_state.values["sami_collapse"] = 6
    sami_score = SamiPlugin().battle_priority(metadata, sami_state, obs, sami_state.config)
    assert sami_score == phantom_score + 15
