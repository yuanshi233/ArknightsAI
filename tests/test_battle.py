from __future__ import annotations

from arknights_ai.config import AppConfig, Theme
from arknights_ai.engine.battle import (
    MAX_BATTLE_CANDIDATES,
    build_battle_turn,
    enumerate_battle_candidates,
)
from arknights_ai.engine.themes.base import ThemeState
from arknights_ai.protocol import (
    ActionKind,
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
        bounds=Bounds(x=0.1, y=0.1, width=0.1, height=0.08),
        confidence=0.9,
        data=data or {},
    )


def observation(
    battle: BattleState | None,
    elements: list[Element] | None = None,
    *,
    seq: int = 1,
) -> Observation:
    return Observation(
        run_id="run-battle",
        seq=seq,
        window=WindowInfo(width=1280, height=720, foreground=True),
        screen=ScreenKind.BATTLE,
        confidence=0.95,
        elements=elements or [],
        resources=Resources(),
        battle=battle,
    )


def state() -> ThemeState:
    config = AppConfig(theme=Theme.PHANTOM)
    return ThemeState(run_id="run-battle", theme=Theme.PHANTOM, config=config)


def test_enumerates_deploy_skill_retreat_and_wait_candidates():
    battle = BattleState(
        dp=12,
        enemies_remaining=3,
        operators=[
            BattleOperator(
                id="op.deployed",
                name="维什戴尔",
                tile_id="tile.0",
                skill_ready=True,
                element_id="el.op.deployed",
            ),
            BattleOperator(
                id="op.cost",
                name="桃金娘",
                available=True,
                element_id="el.op.cost",
            ),
        ],
        tiles=[
            BattleTile(
                id="tile.1",
                row=1,
                col=2,
                kind="melee",
                element_id="el.tile.1",
                reachable=True,
            ),
            BattleTile(
                id="tile.2",
                row=2,
                col=3,
                kind="forbidden",
                element_id="el.tile.2",
                reachable=True,
            ),
        ],
    )
    elements = [
        element("el.op.deployed", ElementKind.OPERATOR, "维什戴尔"),
        element("el.op.cost", ElementKind.OPERATOR, "桃金娘", data={"cost": 9}),
        element(
            "el.tile.1",
            ElementKind.TILE,
            "格子1",
            data={"direction_element_ids": {"right": "el.dir.right"}},
        ),
        element("el.tile.2", ElementKind.TILE, "禁放"),
        element("el.dir.right", ElementKind.BUTTON, "朝右"),
        element("el.speed", ElementKind.BUTTON, "2倍速"),
    ]
    obs = observation(battle, elements)

    candidates = enumerate_battle_candidates(state(), obs, AppConfig())
    ids = {candidate.candidate_id for candidate in candidates}

    assert "battle.skill.op.deployed" in ids
    assert "battle.retreat.op.deployed" in ids
    assert "battle.deploy.op.cost.tile.1.right" in ids
    assert "battle.speed" in ids
    assert "battle.wait" in ids
    assert "battle.deploy.op.cost.tile.2.right" not in ids

    deploy = next(
        candidate
        for candidate in candidates
        if candidate.candidate_id == "battle.deploy.op.cost.tile.1.right"
    )
    assert deploy.action.kind == ActionKind.DEPLOY
    assert [step.element_id for step in deploy.action.steps] == [
        "el.op.cost",
        "el.tile.1",
        "el.dir.right",
    ]
    assert deploy.action.observation_seq == 1
    assert deploy.action.metadata["direction"] == "right"
    assert deploy.action.metadata["cost"] == 9


def test_skips_deploy_when_dp_is_insufficient_and_builds_decision():
    battle = BattleState(
        dp=3,
        operators=[
            BattleOperator(
                id="op.cost",
                name="桃金娘",
                available=True,
                element_id="el.op",
            )
        ],
        tiles=[
            BattleTile(
                id="tile.1",
                row=1,
                col=1,
                kind="melee",
                element_id="el.tile",
            )
        ],
    )
    obs = observation(
        battle,
        [
            element("el.op", ElementKind.OPERATOR, "桃金娘", data={"cost": 12}),
            element("el.tile", ElementKind.TILE, "格子"),
        ],
    )

    candidates = enumerate_battle_candidates(state(), obs, AppConfig())
    assert {candidate.candidate_id for candidate in candidates} == {"battle.wait"}
    turn = build_battle_turn(state(), obs, AppConfig())
    assert turn.action is not None
    assert turn.action.kind == ActionKind.WAIT


def test_paused_battle_resumes_when_button_available_else_waits():
    battle = BattleState(paused=True, active=True)
    resume_element = element("el.resume", ElementKind.BUTTON, "继续战斗")
    turn = build_battle_turn(state(), observation(battle, [resume_element]), AppConfig())
    assert turn.action is not None
    assert turn.action.kind == ActionKind.RESUME
    assert turn.action.steps[0].element_id == "el.resume"

    wait_turn = build_battle_turn(state(), observation(battle), AppConfig())
    assert wait_turn.action is not None
    assert wait_turn.action.kind == ActionKind.WAIT


def test_missing_or_inactive_battle_waits():
    assert build_battle_turn(state(), observation(None), AppConfig()).action.kind == ActionKind.WAIT
    inactive = observation(BattleState(active=False))
    assert build_battle_turn(state(), inactive, AppConfig()).action.kind == ActionKind.WAIT


def test_battle_candidate_budget_and_unique_ids():
    operators = [
        BattleOperator(
            id=f"op.{index}",
            name=f"干员{index}",
            available=True,
            element_id=f"el.op.{index}",
        )
        for index in range(8)
    ]
    tiles = [
        BattleTile(
            id=f"tile.{index}",
            row=index,
            col=index,
            kind="melee",
            element_id=f"el.tile.{index}",
        )
        for index in range(8)
    ]
    battle = BattleState(dp=99, operators=operators, tiles=tiles)
    elements = [
        *[element(f"el.op.{index}", ElementKind.OPERATOR, f"干员{index}") for index in range(8)],
        *[element(f"el.tile.{index}", ElementKind.TILE, f"格子{index}") for index in range(8)],
    ]
    obs = observation(battle, elements)

    candidates = enumerate_battle_candidates(state(), obs, AppConfig())

    assert len(candidates) <= MAX_BATTLE_CANDIDATES
    ids = [candidate.candidate_id for candidate in candidates]
    assert len(ids) == len(set(ids))
    assert all(candidate.action.steps for candidate in candidates)
    turn = build_battle_turn(state(), obs, AppConfig())
    assert turn.decision is not None
    assert turn.decision.kind == "battle"
    assert turn.decision.observation_seq == 1
    assert len(turn.decision.candidates) <= MAX_BATTLE_CANDIDATES


def test_priority_override_changes_candidate_order():
    battle = BattleState(
        dp=10,
        operators=[
            BattleOperator(
                id="op.a",
                name="甲",
                available=True,
                element_id="el.op",
            )
        ],
        tiles=[
            BattleTile(
                id="tile.1",
                row=0,
                col=0,
                kind="melee",
                element_id="el.tile",
            )
        ],
    )
    obs = observation(
        battle,
        [
            element("el.op", ElementKind.OPERATOR, "甲"),
            element("el.tile", ElementKind.TILE, "格子"),
        ],
    )

    def prefer_wait(_metadata, _state, _obs, _config):
        return 999 if _metadata.get("battle_action") == "wait" else 1

    candidates = enumerate_battle_candidates(state(), obs, AppConfig(), priority_fn=prefer_wait)
    assert candidates[0].candidate_id == "battle.wait"
