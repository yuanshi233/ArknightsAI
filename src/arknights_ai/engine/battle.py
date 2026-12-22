from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..config import AppConfig
from ..protocol import (
    Action,
    ActionKind,
    BattleOperator,
    BattleTile,
    Element,
    ElementKind,
    InputStep,
    Observation,
)
from .themes.base import Candidate, DecisionPoint, ThemeState, ThemeTurn

MAX_BATTLE_CANDIDATES = 24
DIRECTIONS = ("right", "up", "left", "down")


def _element_map(observation: Observation) -> dict[str, Element]:
    return {element.id: element for element in observation.elements}


def _normalized(text: str) -> str:
    return "".join(text.split()).lower()


def _find_button(observation: Observation, keywords: tuple[str, ...]) -> Element | None:
    for element in observation.elements:
        if not element.enabled or element.kind not in (ElementKind.BUTTON, ElementKind.OPTION):
            continue
        label = _normalized(element.label)
        if any(_normalized(keyword) in label for keyword in keywords):
            return element
    return None


def _click_element(element: Element) -> InputStep:
    return InputStep(op="click", element_id=element.id)


def _wait_action(observation: Observation, duration_ms: int, reason: str) -> ThemeTurn:
    return ThemeTurn(
        action=Action(
            observation_seq=observation.seq,
            kind=ActionKind.WAIT,
            steps=[InputStep(op="wait", duration_ms=duration_ms)],
            reason=reason,
            metadata={"source": "battle_wait"},
        )
    )


def _operator_element(observation: Observation, operator: BattleOperator) -> Element | None:
    elements = _element_map(observation)
    if operator.element_id and operator.element_id in elements:
        return elements[operator.element_id]
    target = _normalized(operator.name)
    for element in observation.elements:
        if element.enabled and element.kind == ElementKind.OPERATOR:
            if target and target in _normalized(element.label):
                return element
    return None


def _tile_element(observation: Observation, tile: BattleTile) -> Element | None:
    elements = _element_map(observation)
    if tile.element_id and tile.element_id in elements:
        return elements[tile.element_id]
    target = _normalized(tile.id)
    for element in observation.elements:
        if element.enabled and element.kind == ElementKind.TILE:
            if target and (
                target == _normalized(element.id) or target in _normalized(element.label)
            ):
                return element
    return None


def _operator_cost(
    observation: Observation, operator: BattleOperator, element: Element | None
) -> int:
    candidates: list[Any] = []
    if element is not None:
        candidates.append(element.data.get("cost"))
    candidates.extend(
        value
        for value in (operator.model_extra.get("cost") if operator.model_extra else None,)
        if value is not None
    )
    for value in candidates:
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)):
            return max(0, int(value))
    return 0


def _direction_for(
    observation: Observation, operator_element: Element, tile_element: Element, tile: BattleTile
) -> tuple[str, str | None]:
    recommended = tile_element.data.get("recommended_direction") or operator_element.data.get(
        "recommended_direction"
    )
    direction = str(recommended) if recommended in DIRECTIONS else "right"
    directions = tile_element.data.get("direction_element_ids")
    if isinstance(directions, dict):
        target = directions.get(direction)
        elements = _element_map(observation)
        if isinstance(target, str) and target in elements:
            return direction, target
    return direction, None


def _operator_has_skill(operator: BattleOperator, element: Element | None) -> bool:
    if operator.skill_ready:
        return True
    if element is not None and bool(element.data.get("skill_ready")):
        return True
    return False


def enumerate_battle_candidates(
    state: ThemeState,
    observation: Observation,
    config: AppConfig,
    priority_fn: Callable[[dict[str, Any], ThemeState, Observation, AppConfig], int] | None = None,
) -> list[Candidate]:
    battle = observation.battle
    if battle is None or not battle.active:
        return []

    candidates: list[Candidate] = []
    seen_ids: set[str] = set()
    elements = _element_map(observation)
    deployed = [operator for operator in battle.operators if operator.tile_id]
    undeployed = [operator for operator in battle.operators if not operator.tile_id]

    def add(candidate: Candidate) -> None:
        if candidate.candidate_id in seen_ids:
            return
        seen_ids.add(candidate.candidate_id)
        candidates.append(candidate)

    def score(metadata: dict[str, Any], fallback: int) -> int:
        if priority_fn is None:
            return fallback
        try:
            return int(priority_fn(metadata, state, observation, config))
        except Exception:
            return fallback

    for operator in deployed:
        operator_element = _operator_element(observation, operator)
        if operator_element is None:
            continue
        if _operator_has_skill(operator, operator_element):
            metadata = {
                "battle_action": "skill",
                "operator_id": operator.id,
                "operator_name": operator.name,
            }
            add(
                Candidate(
                    candidate_id=f"battle.skill.{operator.id}",
                    label=f"使用技能：{operator.name}",
                    description="当前技能已就绪，点击场上干员释放技能。",
                    action=Action(
                        observation_seq=observation.seq,
                        kind=ActionKind.SKILL,
                        steps=[_click_element(operator_element)],
                        reason=f"skill ready for {operator.name}",
                        metadata=metadata,
                    ),
                    priority=score(metadata, 90),
                    tags=["battle", "skill"],
                )
            )
        if operator.retreat_available:
            metadata = {
                "battle_action": "retreat",
                "operator_id": operator.id,
                "operator_name": operator.name,
            }
            add(
                Candidate(
                    candidate_id=f"battle.retreat.{operator.id}",
                    label=f"撤退：{operator.name}",
                    description="撤退场上干员，回收部署位并等待再部署。",
                    action=Action(
                        observation_seq=observation.seq,
                        kind=ActionKind.RETREAT,
                        steps=[_click_element(operator_element)],
                        reason=f"retreat {operator.name}",
                        metadata=metadata,
                    ),
                    priority=score(metadata, 60),
                    tags=["battle", "retreat"],
                )
            )

    dp = battle.dp
    open_tiles = [
        tile
        for tile in battle.tiles
        if tile.reachable
        and tile.occupied_by is None
        and tile.kind != "forbidden"
        and _tile_element(observation, tile) is not None
    ]
    open_tiles.sort(key=lambda tile: (tile.row, tile.col, tile.id))

    for operator in undeployed:
        if not operator.available:
            continue
        operator_element = _operator_element(observation, operator)
        if operator_element is None:
            continue
        cost = _operator_cost(observation, operator, operator_element)
        if dp is not None and cost > dp:
            continue
        for tile in open_tiles[:8]:
            tile_element = _tile_element(observation, tile)
            if tile_element is None:
                continue
            direction, direction_element_id = _direction_for(
                observation, operator_element, tile_element, tile
            )
            metadata = {
                "battle_action": "deploy",
                "operator_id": operator.id,
                "operator_name": operator.name,
                "tile_id": tile.id,
                "row": tile.row,
                "col": tile.col,
                "direction": direction,
                "cost": cost,
            }
            steps = [_click_element(operator_element), _click_element(tile_element)]
            if direction_element_id and direction_element_id in elements:
                steps.append(_click_element(elements[direction_element_id]))
            base_priority = 85 - min(cost, 40)
            if tile.kind in ("melee", "ranged", "all"):
                base_priority += 3
            add(
                Candidate(
                    candidate_id=f"battle.deploy.{operator.id}.{tile.id}.{direction}",
                    label=f"部署 {operator.name} 到 {tile.row},{tile.col} 朝{direction}",
                    description=f"费用 {cost}，部署位 {tile.id}。",
                    action=Action(
                        observation_seq=observation.seq,
                        kind=ActionKind.DEPLOY,
                        steps=steps,
                        reason=f"deploy {operator.name} at {tile.id}",
                        metadata=metadata,
                    ),
                    priority=score(metadata, base_priority),
                    tags=["battle", "deploy", tile.kind],
                )
            )

    speed_element = _find_button(observation, ("加速", "2x", "2倍", "倍速", "spd"))
    if speed_element is not None and battle.speed < 2:
        metadata = {"battle_action": "speed", "speed": battle.speed}
        add(
            Candidate(
                candidate_id="battle.speed",
                label="切换二倍速",
                description="提高战斗演出速度，不改变部署决策。",
                action=Action(
                    observation_seq=observation.seq,
                    kind=ActionKind.SPEED,
                    steps=[_click_element(speed_element)],
                    reason="enable battle speed",
                    metadata=metadata,
                ),
                priority=score(metadata, 20),
                tags=["battle", "speed"],
            )
        )

    metadata = {"battle_action": "wait", "paused": battle.paused}
    add(
        Candidate(
            candidate_id="battle.wait",
            label="等待战场变化",
            description="等待费用恢复或敌人进入可处理位置。",
            action=Action(
                observation_seq=observation.seq,
                kind=ActionKind.WAIT,
                steps=[InputStep(op="wait", duration_ms=500)],
                reason="wait for battle state change",
                metadata=metadata,
            ),
            priority=score(metadata, 10),
            tags=["battle", "wait"],
        )
    )

    candidates.sort(key=lambda candidate: (-candidate.priority, candidate.candidate_id))
    return candidates[:MAX_BATTLE_CANDIDATES]


def build_battle_turn(
    state: ThemeState,
    observation: Observation,
    config: AppConfig,
    priority_fn: Callable[[dict[str, Any], ThemeState, Observation, AppConfig], int] | None = None,
) -> ThemeTurn:
    battle = observation.battle
    if battle is None or not battle.active:
        return _wait_action(observation, 500, "battle state unavailable")

    if battle.paused:
        resume = _find_button(observation, ("继续", "恢复", "resume"))
        if resume is not None:
            return ThemeTurn(
                action=Action(
                    observation_seq=observation.seq,
                    kind=ActionKind.RESUME,
                    steps=[_click_element(resume)],
                    reason="resume paused battle",
                    metadata={"battle_action": "resume"},
                )
            )
        return _wait_action(observation, 500, "battle paused without resume control")

    candidates = enumerate_battle_candidates(state, observation, config, priority_fn)
    if not candidates:
        speed_element = _find_button(observation, ("加速", "2x", "2倍", "倍速", "spd"))
        if speed_element is not None and battle.speed < 2:
            return ThemeTurn(
                action=Action(
                    observation_seq=observation.seq,
                    kind=ActionKind.SPEED,
                    steps=[_click_element(speed_element)],
                    reason="accelerate while waiting",
                    metadata={"battle_action": "speed"},
                )
            )
        return _wait_action(observation, 500, "no legal battle action")

    if len(candidates) == 1:
        return ThemeTurn(action=candidates[0].action)

    decision = DecisionPoint(
        decision_id=f"battle.{observation.run_id}.{observation.seq}",
        observation_seq=observation.seq,
        kind="battle",
        instruction=(
            "根据当前费用、可部署地块、干员技能与敌人压力选择一个合法战斗动作。"
            "只能从候选中选择，不得虚构干员、地块或技能状态。"
        ),
        candidates=candidates,
    )
    return ThemeTurn(decision=decision)
