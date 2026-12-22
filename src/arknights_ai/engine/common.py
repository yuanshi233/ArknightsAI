from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any, ClassVar

from ..config import AppConfig, Theme
from ..protocol import (
    Action,
    ActionKind,
    Element,
    ElementKind,
    InputStep,
    Observation,
    Outcome,
    RunComplete,
    ScreenKind,
)
from .battle import build_battle_turn
from .themes.base import Candidate, DecisionPoint, ThemePlugin, ThemeState, ThemeTurn

ButtonKinds = tuple[ElementKind, ...]
DEFAULT_BUTTON_KINDS = (ElementKind.BUTTON, ElementKind.OPTION)
MAX_CANDIDATES = 24

START_KEYWORDS = ("开始探索", "开始行动", "进入探索", "正式调查", "继续探索", "开始")
CONFIRM_KEYWORDS = (
    "确认",
    "确定",
    "招募",
    "出发",
    "开始",
    "接受",
    "继续",
    "下一步",
    "完成",
)
NEGATIVE_KEYWORDS = ("取消", "返回", "放弃", "关闭", "退出", "不招募", "离开")
BACK_KEYWORDS = ("返回", "取消", "关闭", "离开", "退出")


def compact(text: str) -> str:
    return "".join(str(text).split()).lower()


def element_label(element: Element) -> str:
    return compact(element.label)


def _reading_order(element: Element) -> tuple[float, float, str]:
    return (round(element.bounds.y, 4), round(element.bounds.x, 4), element.id)


def enabled_elements(
    observation: Observation, kinds: tuple[ElementKind, ...] | None = None
) -> list[Element]:
    selected = [
        element
        for element in observation.elements
        if element.enabled and (kinds is None or element.kind in kinds)
    ]
    return sorted(selected, key=_reading_order)


def find_elements(
    observation: Observation,
    keywords: Iterable[str],
    *,
    kinds: tuple[ElementKind, ...] | None = None,
    exclude_negative: bool = False,
) -> list[Element]:
    normalized = [compact(keyword) for keyword in keywords if compact(keyword)]
    result = []
    for element in enabled_elements(observation, kinds):
        label = element_label(element)
        if not any(keyword in label for keyword in normalized):
            continue
        if exclude_negative and any(token in label for token in NEGATIVE_KEYWORDS):
            continue
        result.append(element)
    return result


def first_element(
    observation: Observation,
    keywords: Iterable[str],
    *,
    kinds: ButtonKinds | None = None,
    exclude_negative: bool = False,
) -> Element | None:
    matches = find_elements(observation, keywords, kinds=kinds, exclude_negative=exclude_negative)
    return matches[0] if matches else None


def first_button(
    observation: Observation, keywords: Iterable[str], *, exclude_negative: bool = True
) -> Element | None:
    return first_element(
        observation,
        keywords,
        kinds=DEFAULT_BUTTON_KINDS,
        exclude_negative=exclude_negative,
    )


def first_non_negative_button(observation: Observation) -> Element | None:
    for element in enabled_elements(observation, DEFAULT_BUTTON_KINDS):
        label = element_label(element)
        if not any(token in label for token in NEGATIVE_KEYWORDS):
            return element
    return None


def click_step(element: Element) -> InputStep:
    return InputStep(op="click", element_id=element.id)


def click_action(
    observation: Observation,
    kind: ActionKind,
    element: Element,
    *,
    reason: str = "",
    metadata: dict[str, Any] | None = None,
    expected_screen: ScreenKind | None = None,
) -> Action:
    return Action(
        observation_seq=observation.seq,
        kind=kind,
        steps=[click_step(element)],
        expected_screen=expected_screen,
        reason=reason or f"click {element.label or element.id}",
        metadata=metadata or {},
    )


def normalized_click_action(
    observation: Observation,
    kind: ActionKind,
    x: float,
    y: float,
    *,
    reason: str = "",
    metadata: dict[str, Any] | None = None,
) -> Action:
    return Action(
        observation_seq=observation.seq,
        kind=kind,
        steps=[InputStep(op="click", x=x, y=y)],
        reason=reason,
        metadata=metadata or {},
    )


def wait_action(
    observation: Observation,
    duration_ms: int = 500,
    *,
    reason: str = "wait for next frame",
    metadata: dict[str, Any] | None = None,
) -> Action:
    return Action(
        observation_seq=observation.seq,
        kind=ActionKind.WAIT,
        steps=[InputStep(op="wait", duration_ms=max(1, duration_ms))],
        reason=reason,
        metadata=metadata or {},
    )


def stop_action(
    observation: Observation,
    reason: str,
    *,
    error: str = "stopped",
    metadata: dict[str, Any] | None = None,
) -> Action:
    return Action(
        observation_seq=observation.seq,
        kind=ActionKind.STOP,
        reason=reason,
        metadata={"error": error, **(metadata or {})},
    )


def make_candidate(
    observation: Observation,
    candidate_id: str,
    label: str,
    description: str,
    action: Action,
    *,
    priority: int = 0,
    tags: list[str] | None = None,
) -> Candidate:
    return Candidate(
        candidate_id=candidate_id,
        label=label.strip() or candidate_id,
        description=description,
        action=action,
        priority=int(priority),
        tags=tags or [],
    )


def decision_or_action(
    observation: Observation,
    *,
    kind: str,
    instruction: str,
    candidates: list[Candidate],
    decision_prefix: str,
) -> ThemeTurn:
    if not candidates:
        raise ValueError("decision requires at least one candidate")
    ordered = sorted(candidates, key=lambda item: (-item.priority, item.candidate_id))
    if len(ordered) == 1:
        return ThemeTurn(action=ordered[0].action)
    ordered = ordered[:MAX_CANDIDATES]
    return ThemeTurn(
        decision=DecisionPoint(
            decision_id=f"{decision_prefix}.{observation.run_id}.{observation.seq}",
            observation_seq=observation.seq,
            kind=kind,
            instruction=instruction,
            candidates=ordered,
        )
    )


def combine_evidence(observation: Observation) -> str:
    values = [*observation.evidence, *observation.notes]
    values.extend(element.label for element in observation.elements)
    return compact(" ".join(values))


def settlement_outcome(observation: Observation) -> Outcome:
    text = combine_evidence(observation)
    failure_tokens = (
        "探索失败",
        "作战失败",
        "任务失败",
        "未能通关",
        "未通关",
        "未完成",
        "失败",
        "败北",
        "探索终止",
        "中途退出",
    )
    success_tokens = (
        "探索成功",
        "通关成功",
        "任务完成",
        "胜利",
        "通关",
        "凯旋",
        "结局达成",
    )
    if any(token in text for token in failure_tokens):
        return Outcome.FAILED
    if any(token in text for token in success_tokens):
        return Outcome.PASSED
    return Outcome.FAILED


class BaseThemePlugin(ThemePlugin):
    theme: ClassVar[Theme]
    display_name: ClassVar[str]
    theme_aliases: ClassVar[tuple[str, ...]] = ()
    theme_tokens: ClassVar[tuple[str, ...]] = ()
    strategy_label: ClassVar[str] = ""

    def initial_state(self, run_id: str, config: AppConfig) -> ThemeState:
        state = super().initial_state(run_id, config)
        state.values.update(
            {
                "seen_screens": [],
                "last_screen": None,
                "theme": self.theme.value,
                "theme_tokens": list(self.theme_tokens),
                "resources": {},
            }
        )
        return state

    def step(self, state: ThemeState, observation: Observation, config: AppConfig) -> ThemeTurn:
        self._record(state, observation, config)
        if observation.screen in (ScreenKind.UNKNOWN, ScreenKind.ERROR):
            return ThemeTurn(
                action=stop_action(
                    observation,
                    f"unrecognized screen: {observation.screen.value}",
                    error="unknown_screen",
                )
            )
        if observation.confidence < 0.2:
            return ThemeTurn(
                action=stop_action(
                    observation,
                    "screen confidence below safety threshold",
                    error="low_confidence_screen",
                    metadata={"confidence": observation.confidence},
                )
            )

        handler = {
            ScreenKind.TITLE: self._title,
            ScreenKind.MAIN_MENU: self._main_menu,
            ScreenKind.ROGUELIKE_HOME: self._roguelike_home,
            ScreenKind.THEME_SELECT: self._theme_select,
            ScreenKind.DIFFICULTY: self._difficulty,
            ScreenKind.SQUAD: self._squad,
            ScreenKind.ROLES: self._roles,
            ScreenKind.OPENING_RECRUIT: self._recruit_screen,
            ScreenKind.OPERATOR_SELECT: self._recruit_screen,
            ScreenKind.CONFIRM: self._confirm,
            ScreenKind.ANIMATION: self._animation,
            ScreenKind.MAP: self._map,
            ScreenKind.BATTLE: self._battle,
            ScreenKind.BATTLE_RESULT: self._battle_result,
            ScreenKind.REWARD: self._reward,
            ScreenKind.COLLECTIBLE: self._collectible,
            ScreenKind.RECRUIT: self._recruit_screen,
            ScreenKind.SHOP: self._shop,
            ScreenKind.ENCOUNTER: self._encounter,
            ScreenKind.LEVEL_UP: self._level_up,
            ScreenKind.SETTLEMENT: self._settlement,
        }.get(observation.screen)
        if handler is None:
            return ThemeTurn(
                action=stop_action(
                    observation,
                    f"no handler for screen: {observation.screen.value}",
                    error="unsupported_screen",
                )
            )
        return handler(state, observation, config)

    def _record(self, state: ThemeState, observation: Observation, config: AppConfig) -> None:
        state.phase = observation.screen.value
        state.attempts_in_run += 1
        state.values["last_screen"] = observation.screen.value
        seen = state.values.setdefault("seen_screens", [])
        if not seen or seen[-1] != observation.screen.value:
            seen.append(observation.screen.value)
            del seen[:-32]
        resources = dict(observation.resources.values)
        for name in ("floor", "life", "max_life", "hope", "ingots"):
            value = getattr(observation.resources, name)
            if value is not None:
                resources[name] = value
        state.values.setdefault("resources", {}).update(resources)
        state.values["last_confidence"] = observation.confidence
        self.observe_theme(state, observation, config)

    def _theme_match(self, observation: Observation) -> Element | None:
        aliases = [compact(alias) for alias in (self.theme.value, *self.theme_aliases)]
        for element in enabled_elements(observation, (ElementKind.OPTION, ElementKind.BUTTON)):
            label = element_label(element)
            if any(alias and alias in label for alias in aliases):
                return element
        return None

    def _exact_option(self, observation: Observation, configured: str) -> Element | None:
        target = compact(configured)
        if not target:
            return None
        for element in enabled_elements(observation, (ElementKind.OPTION, ElementKind.BUTTON)):
            if target in element_label(element):
                return element
        return None

    def _simple_click(
        self,
        state: ThemeState,
        observation: Observation,
        config: AppConfig,
        *,
        keywords: Iterable[str],
        permit_any_button: bool = False,
        reason: str,
        expected_screen: ScreenKind | None = None,
    ) -> ThemeTurn:
        element = first_button(observation, keywords, exclude_negative=not permit_any_button)
        if element is None and permit_any_button:
            element = first_non_negative_button(observation)
        if element is None:
            return ThemeTurn(
                action=stop_action(
                    observation,
                    f"{reason}: no matching button",
                    error="no_actionable_element",
                )
            )
        return ThemeTurn(
            action=click_action(
                observation,
                ActionKind.CLICK,
                element,
                reason=reason,
                expected_screen=expected_screen,
                metadata={"theme": self.theme.value},
            )
        )

    def _title(self, state: ThemeState, observation: Observation, config: AppConfig) -> ThemeTurn:
        return self._simple_click(
            state,
            observation,
            config,
            keywords=("开始游戏", "点击开始", "登录", "开始", "进入", "确认"),
            permit_any_button=True,
            reason="advance title screen",
        )

    def _main_menu(
        self, state: ThemeState, observation: Observation, config: AppConfig
    ) -> ThemeTurn:
        return self._simple_click(
            state,
            observation,
            config,
            keywords=("开始探索", "集成战略", "探索", "肉鸽"),
            permit_any_button=False,
            reason="open Integrated Strategies",
            expected_screen=ScreenKind.ROGUELIKE_HOME,
        )

    def _roguelike_home(
        self, state: ThemeState, observation: Observation, config: AppConfig
    ) -> ThemeTurn:
        start = first_button(observation, START_KEYWORDS)
        if start is not None:
            return ThemeTurn(
                action=click_action(
                    observation,
                    ActionKind.CLICK,
                    start,
                    reason="start configured roguelike flow",
                    metadata={"theme": self.theme.value, "config_theme": config.theme.value},
                )
            )
        theme_element = self._theme_match(observation)
        if theme_element is not None:
            return ThemeTurn(
                action=click_action(
                    observation,
                    ActionKind.CHOOSE,
                    theme_element,
                    reason=f"select theme {self.theme.value}",
                    metadata={"theme": self.theme.value},
                )
            )
        return self._simple_click(
            state,
            observation,
            config,
            keywords=("探索", "调查", "进入", "模式"),
            permit_any_button=True,
            reason="choose roguelike home action",
        )

    def _theme_select(
        self, state: ThemeState, observation: Observation, config: AppConfig
    ) -> ThemeTurn:
        matched = self._theme_match(observation)
        if matched is not None:
            return ThemeTurn(
                action=click_action(
                    observation,
                    ActionKind.CHOOSE,
                    matched,
                    reason=f"select configured theme {self.theme.value}",
                    metadata={"theme": self.theme.value},
                )
            )
        options = [
            element
            for element in enabled_elements(observation, DEFAULT_BUTTON_KINDS)
            if not any(token in element_label(element) for token in BACK_KEYWORDS)
        ]
        candidates = []
        for element in options:
            action = click_action(
                observation,
                ActionKind.CHOOSE,
                element,
                reason=f"select theme {element.label}",
                metadata={"theme_option": element.id},
            )
            candidates.append(
                make_candidate(
                    observation,
                    f"theme.{element.id}",
                    element.label or f"主题 {element.id}",
                    "从画面可用主题中选择。",
                    action,
                    priority=100 if compact(config.theme.value) in element_label(element) else 10,
                    tags=["strategy", "theme"],
                )
            )
        if not candidates:
            return ThemeTurn(
                action=stop_action(observation, "no theme option", error="no_theme_option")
            )
        return decision_or_action(
            observation,
            kind="strategy",
            instruction="选择与运行配置匹配的集成战略主题；优先保持配置主题不变。",
            candidates=candidates,
            decision_prefix="theme_select",
        )

    def _difficulty(
        self, state: ThemeState, observation: Observation, config: AppConfig
    ) -> ThemeTurn:
        options = [
            element
            for element in enabled_elements(observation, (ElementKind.OPTION,))
            if not any(token in element_label(element) for token in BACK_KEYWORDS)
        ]
        target_difficulty = str(config.difficulty)
        difficulty_pattern = re.compile(rf"(?<!\d){re.escape(target_difficulty)}(?!\d)")
        configured = next(
            (
                element
                for element in options
                if difficulty_pattern.search(element_label(element))
                or difficulty_pattern.search(str(element.data))
            ),
            None,
        )
        if configured is not None:
            return ThemeTurn(
                action=click_action(
                    observation,
                    ActionKind.CHOOSE,
                    configured,
                    reason=f"select difficulty {config.difficulty}",
                    metadata={"difficulty": config.difficulty},
                )
            )
        if options:
            candidates = [
                make_candidate(
                    observation,
                    f"difficulty.{element.id}",
                    element.label or f"难度 {element.id}",
                    "选择本局难度；配置值在画面中找不到时需要模型判断。",
                    click_action(
                        observation,
                        ActionKind.CHOOSE,
                        element,
                        reason=f"select difficulty {element.label}",
                        metadata={"difficulty_option": element.id, "configured": config.difficulty},
                    ),
                    priority=10,
                    tags=["strategy", "difficulty"],
                )
                for element in options
            ]
            return decision_or_action(
                observation,
                kind="strategy",
                instruction=(
                    f"选择画面中的难度。配置目标是 {config.difficulty}；"
                    "若标签没有数字，选择最接近且可确认的难度。"
                ),
                candidates=candidates,
                decision_prefix="difficulty",
            )
        return self._confirm(state, observation, config)

    def _option_choice(
        self,
        observation: Observation,
        *,
        configured: str,
        candidates: list[Candidate],
        instruction: str,
        decision_prefix: str,
    ) -> ThemeTurn | None:
        selected = self._exact_option(observation, configured)
        if selected is not None:
            return ThemeTurn(
                action=click_action(
                    observation,
                    ActionKind.CHOOSE,
                    selected,
                    reason=f"select configured option {configured}",
                    metadata={"configured": configured},
                )
            )
        if not candidates:
            return None
        return decision_or_action(
            observation,
            kind="strategy",
            instruction=instruction,
            candidates=candidates,
            decision_prefix=decision_prefix,
        )

    def _configured_screen(
        self,
        state: ThemeState,
        observation: Observation,
        config: AppConfig,
        *,
        configured: str,
        keywords: tuple[str, ...],
        decision_prefix: str,
        instruction: str,
        tags: list[str],
    ) -> ThemeTurn:
        options = [
            element
            for element in enabled_elements(observation, DEFAULT_BUTTON_KINDS)
            if not any(token in element_label(element) for token in BACK_KEYWORDS)
            and not any(token in element_label(element) for token in ("确认", "确定", "下一步"))
        ]
        candidates = [
            make_candidate(
                observation,
                f"{decision_prefix}.{element.id}",
                element.label or f"选项 {element.id}",
                f"选择{keywords[0]}选项。",
                click_action(
                    observation,
                    ActionKind.CHOOSE,
                    element,
                    reason=f"select {element.label}",
                    metadata={"configured": configured, "option_id": element.id},
                ),
                priority=100 if compact(configured) in element_label(element) else 20,
                tags=tags,
            )
            for element in options
        ]
        chosen = self._option_choice(
            observation,
            configured=configured,
            candidates=candidates,
            instruction=instruction,
            decision_prefix=decision_prefix,
        )
        if chosen is not None:
            return chosen
        return self._confirm(state, observation, config)

    def _squad(self, state: ThemeState, observation: Observation, config: AppConfig) -> ThemeTurn:
        return self._configured_screen(
            state,
            observation,
            config,
            configured=config.squad,
            keywords=("分队", "角色"),
            decision_prefix="squad",
            instruction="选择与配置匹配的分队；无法确认时保持默认推荐。",
            tags=["strategy", "squad"],
        )

    def _roles(self, state: ThemeState, observation: Observation, config: AppConfig) -> ThemeTurn:
        return self._configured_screen(
            state,
            observation,
            config,
            configured=config.roles,
            keywords=("招募组合", "角色"),
            decision_prefix="roles",
            instruction="选择与配置匹配的招募组合；无法确认时保持默认推荐。",
            tags=["strategy", "roles"],
        )

    def _confirm(self, state: ThemeState, observation: Observation, config: AppConfig) -> ThemeTurn:
        element = first_button(observation, CONFIRM_KEYWORDS)
        if element is None:
            element = first_non_negative_button(observation)
        if element is None:
            return ThemeTurn(
                action=stop_action(
                    observation, "confirmation button unavailable", error="no_confirm_button"
                )
            )
        return ThemeTurn(
            action=click_action(
                observation,
                ActionKind.CLICK,
                element,
                reason="confirm current selection",
                metadata={"theme": self.theme.value},
            )
        )

    def _animation(
        self, state: ThemeState, observation: Observation, config: AppConfig
    ) -> ThemeTurn:
        skip = first_button(observation, ("跳过", "skip", "点击继续", "继续"))
        if skip is not None:
            return ThemeTurn(
                action=click_action(
                    observation,
                    ActionKind.CLICK,
                    skip,
                    reason="skip animation",
                    metadata={"skip": True},
                )
            )
        return ThemeTurn(action=wait_action(observation, 800, reason="wait for animation"))

    def _recruit_screen(
        self, state: ThemeState, observation: Observation, config: AppConfig
    ) -> ThemeTurn:
        operators = enabled_elements(observation, (ElementKind.OPERATOR,))
        if not operators:
            operators = [
                element
                for element in enabled_elements(observation, (ElementKind.OPTION,))
                if not any(token in element_label(element) for token in BACK_KEYWORDS)
            ]
        configured = next(
            (
                element
                for element in operators
                if config.core_char and compact(config.core_char) in element_label(element)
            ),
            None,
        )
        if configured is not None:
            return ThemeTurn(
                action=click_action(
                    observation,
                    ActionKind.RECRUIT,
                    configured,
                    reason=f"recruit configured core operator {config.core_char}",
                    metadata={"operator": config.core_char, "theme": self.theme.value},
                )
            )
        candidates: list[Candidate] = []
        for element in operators:
            priority = self.recruit_priority(state, element, observation, config)
            candidates.append(
                make_candidate(
                    observation,
                    f"recruit.{element.id}",
                    element.label or f"干员 {element.id}",
                    str(element.data.get("description", "可招募的干员或招募选项。")),
                    click_action(
                        observation,
                        ActionKind.RECRUIT,
                        element,
                        reason=f"recruit option {element.label}",
                        metadata={
                            "operator_id": element.data.get("operator_id", element.id),
                            "operator_name": element.label,
                            "theme": self.theme.value,
                        },
                    ),
                    priority=priority,
                    tags=["strategy", "recruit"],
                )
            )
        leave = first_button(
            observation,
            ("跳过", "放弃", "不招募", "离开", "返回"),
            exclude_negative=False,
        )
        if leave is not None:
            candidates.append(
                make_candidate(
                    observation,
                    f"recruit.leave.{leave.id}",
                    leave.label or "跳过招募",
                    "放弃本次招募或保留资源。",
                    click_action(
                        observation,
                        ActionKind.CLICK,
                        leave,
                        reason="skip recruitment",
                        metadata={"leave": True},
                    ),
                    priority=-5,
                    tags=["recruit", "leave"],
                )
            )
        if not candidates:
            return self._confirm(state, observation, config)
        return decision_or_action(
            observation,
            kind="strategy",
            instruction=(
                f"主题 {self.display_name}：从当前可招募项中选择。"
                "结合希望、队伍补强和核心干员目标；可以跳过时保留资源。"
            ),
            candidates=candidates,
            decision_prefix="recruit",
        )

    def _map(self, state: ThemeState, observation: Observation, config: AppConfig) -> ThemeTurn:
        nodes = enabled_elements(observation, (ElementKind.NODE,))
        if not nodes:
            nodes = [
                element
                for element in enabled_elements(
                    observation, (ElementKind.OPTION, ElementKind.BUTTON)
                )
                if element.data.get("node_id")
                or element.data.get("node_kind")
                or any(
                    token in element_label(element)
                    for token in (
                        "作战",
                        "不期而遇",
                        "行商",
                        "安全屋",
                        "领袖",
                        "险路",
                    )
                )
            ]
        if not nodes:
            return ThemeTurn(
                action=stop_action(observation, "map nodes unavailable", error="no_map_node")
            )
        candidates = []
        for element in nodes:
            priority = self.node_priority(state, element, observation, config)
            metadata = {
                "node_id": element.data.get("node_id", element.id),
                "node_kind": element.data.get("node_kind"),
                "label": element.label,
                "theme": self.theme.value,
                "floor": observation.resources.floor,
            }
            candidates.append(
                make_candidate(
                    observation,
                    f"map.{element.id}",
                    element.label or f"节点 {element.id}",
                    str(element.data.get("description", "可前往的地图节点。")),
                    click_action(
                        observation,
                        ActionKind.SELECT_NODE,
                        element,
                        reason=f"select map node {element.label}",
                        metadata=metadata,
                    ),
                    priority=priority,
                    tags=["strategy", "map", *self.node_tags(element)],
                )
            )
        return decision_or_action(
            observation,
            kind="strategy",
            instruction=(
                f"主题 {self.display_name}，当前第 {observation.resources.floor} 层。"
                "选择下一步节点，兼顾资源、生命、队伍强度与 Boss 进度。"
            ),
            candidates=candidates,
            decision_prefix="map",
        )

    def _battle(self, state: ThemeState, observation: Observation, config: AppConfig) -> ThemeTurn:
        return build_battle_turn(
            state,
            observation,
            config,
            priority_fn=lambda metadata, _state, _observation, _config: self.battle_priority(
                metadata, state, observation, config
            ),
        )

    def _battle_result(
        self, state: ThemeState, observation: Observation, config: AppConfig
    ) -> ThemeTurn:
        element = first_button(
            observation, ("继续", "确认", "下一步", "完成", "收起", "返回", "结算")
        )
        if element is None:
            return ThemeTurn(
                action=wait_action(observation, 500, reason="wait for battle settlement")
            )
        return ThemeTurn(
            action=click_action(
                observation,
                ActionKind.CLICK,
                element,
                reason="continue after battle",
                metadata={"theme": self.theme.value},
            )
        )

    def _reward(self, state: ThemeState, observation: Observation, config: AppConfig) -> ThemeTurn:
        items = enabled_elements(observation, (ElementKind.ITEM, ElementKind.OPTION))
        if items:
            candidates = []
            for element in items:
                candidates.append(
                    make_candidate(
                        observation,
                        f"reward.{element.id}",
                        element.label or f"奖励 {element.id}",
                        str(element.data.get("description", "可领取或选择的奖励。")),
                        click_action(
                            observation,
                            ActionKind.CHOOSE,
                            element,
                            reason=f"take reward {element.label}",
                            metadata={"reward_id": element.data.get("reward_id", element.id)},
                        ),
                        priority=self.collectible_priority(state, element, observation, config),
                        tags=["strategy", "reward"],
                    )
                )
            return decision_or_action(
                observation,
                kind="strategy",
                instruction="选择奖励；若全部领取按钮存在，也可按确认路径处理。",
                candidates=candidates,
                decision_prefix="reward",
            )
        return self._simple_click(
            state,
            observation,
            config,
            keywords=("全部领取", "领取", "确认", "继续", "下一步", "完成"),
            permit_any_button=True,
            reason="claim battle rewards",
        )

    def _collectible(
        self, state: ThemeState, observation: Observation, config: AppConfig
    ) -> ThemeTurn:
        items = enabled_elements(
            observation, (ElementKind.ITEM, ElementKind.OPTION, ElementKind.BUTTON)
        )
        items = [
            element
            for element in items
            if not any(token in element_label(element) for token in ("确认", "继续", "跳过"))
        ]
        if items:
            candidates = []
            for element in items:
                candidates.append(
                    make_candidate(
                        observation,
                        f"collectible.{element.id}",
                        element.label or f"藏品 {element.id}",
                        str(element.data.get("description", "可选藏品或奖励。")),
                        click_action(
                            observation,
                            ActionKind.CHOOSE,
                            element,
                            reason=f"choose collectible {element.label}",
                            metadata={
                                "collectible_id": element.data.get("collectible_id", element.id)
                            },
                        ),
                        priority=self.collectible_priority(state, element, observation, config),
                        tags=["strategy", "collectible"],
                    )
                )
            return decision_or_action(
                observation,
                kind="strategy",
                instruction=(
                    f"主题 {self.display_name}：选择藏品或奖励。"
                    "结合当前资源、队伍短板与主题机制，不要虚构未列出的效果。"
                ),
                candidates=candidates,
                decision_prefix="collectible",
            )
        return self._simple_click(
            state,
            observation,
            config,
            keywords=("确认", "继续", "领取", "完成", "下一步"),
            permit_any_button=True,
            reason="confirm collectible",
        )

    def _shop(self, state: ThemeState, observation: Observation, config: AppConfig) -> ThemeTurn:
        items = [
            element
            for element in enabled_elements(observation, (ElementKind.ITEM, ElementKind.OPTION))
            if element.data.get("affordable") is not False
            and not any(token in element_label(element) for token in BACK_KEYWORDS)
        ]
        candidates: list[Candidate] = []
        for element in items:
            price = element.data.get("price")
            if (
                config is not None
                and observation.resources.ingots is not None
                and isinstance(price, (int, float))
                and price > observation.resources.ingots
            ):
                continue
            candidates.append(
                make_candidate(
                    observation,
                    f"shop.{element.id}",
                    element.label or f"商品 {element.id}",
                    str(element.data.get("description", "商店商品。")),
                    click_action(
                        observation,
                        ActionKind.SHOP_BUY,
                        element,
                        reason=f"buy shop item {element.label}",
                        metadata={
                            "item_id": element.data.get("item_id", element.id),
                            "price": price,
                        },
                    ),
                    priority=self.shop_priority(state, element, observation, config),
                    tags=["strategy", "shop", "buy"],
                )
            )
        leave = first_button(
            observation,
            ("离开", "放弃", "退出", "继续前进", "不买", "确认离开"),
            exclude_negative=False,
        )
        if leave is not None:
            candidates.append(
                make_candidate(
                    observation,
                    f"shop.leave.{leave.id}",
                    leave.label or "离开商店",
                    "保留资源并离开商店。",
                    click_action(
                        observation,
                        ActionKind.SHOP_LEAVE,
                        leave,
                        reason="leave shop",
                        metadata={"leave": True},
                    ),
                    priority=self.leave_priority(state, observation, config),
                    tags=["strategy", "shop", "leave"],
                )
            )
        if not candidates:
            return self._simple_click(
                state,
                observation,
                config,
                keywords=("离开", "继续", "确认", "完成"),
                permit_any_button=True,
                reason="shop has no affordable item",
            )
        return decision_or_action(
            observation,
            kind="strategy",
            instruction=(
                f"主题 {self.display_name}：选择购买或离开。"
                "比较源石锭、希望、生命与主题资源，避免购买无法负担的物品。"
            ),
            candidates=candidates,
            decision_prefix="shop",
        )

    def _encounter(
        self, state: ThemeState, observation: Observation, config: AppConfig
    ) -> ThemeTurn:
        options = [
            element
            for element in enabled_elements(observation, (ElementKind.OPTION, ElementKind.BUTTON))
            if not any(token in element_label(element) for token in ("取消", "关闭"))
        ]
        if not options:
            return ThemeTurn(
                action=stop_action(
                    observation,
                    "encounter options unavailable",
                    error="no_encounter_option",
                )
            )
        candidates = []
        for element in options:
            candidates.append(
                make_candidate(
                    observation,
                    f"encounter.{element.id}",
                    element.label or f"选项 {element.id}",
                    str(element.data.get("description", "事件选项。")),
                    click_action(
                        observation,
                        ActionKind.EVENT_CHOICE,
                        element,
                        reason=f"choose encounter option {element.label}",
                        metadata={"option_id": element.data.get("option_id", element.id)},
                    ),
                    priority=self.encounter_priority(state, element, observation, config),
                    tags=["strategy", "encounter"],
                )
            )
        return decision_or_action(
            observation,
            kind="strategy",
            instruction=(
                f"主题 {self.display_name}：选择事件选项。"
                "依据已验证的当前资源、生命、希望和主题机制评估后果，不编造选项效果。"
            ),
            candidates=candidates,
            decision_prefix="encounter",
        )

    def _level_up(
        self, state: ThemeState, observation: Observation, config: AppConfig
    ) -> ThemeTurn:
        options = enabled_elements(
            observation, (ElementKind.OPERATOR, ElementKind.OPTION, ElementKind.ITEM)
        )
        if options:
            candidates = [
                make_candidate(
                    observation,
                    f"level.{element.id}",
                    element.label or f"晋升 {element.id}",
                    str(element.data.get("description", "晋升或升级选择。")),
                    click_action(
                        observation,
                        ActionKind.CHOOSE,
                        element,
                        reason=f"choose level up option {element.label}",
                        metadata={"option_id": element.data.get("operator_id", element.id)},
                    ),
                    priority=self.recruit_priority(state, element, observation, config),
                    tags=["strategy", "level_up"],
                )
                for element in options
            ]
            return decision_or_action(
                observation,
                kind="strategy",
                instruction="选择晋升或升级目标，优先核心干员与当前队伍短板。",
                candidates=candidates,
                decision_prefix="level_up",
            )
        return self._simple_click(
            state,
            observation,
            config,
            keywords=("晋升", "确认", "选择", "完成", "继续"),
            permit_any_button=True,
            reason="confirm level up",
        )

    def _settlement(
        self, state: ThemeState, observation: Observation, config: AppConfig
    ) -> ThemeTurn:
        outcome = settlement_outcome(observation)
        completed = state.completed_runs + 1
        failures = state.consecutive_failures + 1 if outcome == Outcome.FAILED else 0
        state.completed_runs = completed
        state.consecutive_failures = failures
        state.values["last_outcome"] = outcome.value
        state.values["completed_runs"] = completed
        state.values["consecutive_failures"] = failures
        remaining = max(0, config.starts_count - completed)
        summary = {
            "theme": self.theme.value,
            "theme_name": self.display_name,
            "outcome": outcome.value,
            "completed_runs": completed,
            "remaining_runs": remaining,
            "consecutive_failures": failures,
            "resources": dict(state.values.get("resources", {})),
            "theme_state": dict(state.values),
        }

        if remaining == 0:
            return ThemeTurn(
                complete=RunComplete(
                    run_id=observation.run_id,
                    outcome=outcome,
                    message=(f"已完成 {completed} 局，最后一局结果：{outcome.value}"),
                    completed_runs=completed,
                    remaining_runs=0,
                    summary=summary,
                )
            )
        if failures >= config.max_consecutive_failures:
            return ThemeTurn(
                complete=RunComplete(
                    run_id=observation.run_id,
                    outcome=Outcome.ERROR,
                    message=f"连续 {failures} 局失败，达到停止阈值",
                    completed_runs=completed,
                    remaining_runs=remaining,
                    summary={**summary, "error": "consecutive_run_failures"},
                )
            )

        button = first_button(
            observation,
            ("确认", "继续", "下一步", "返回", "重新", "再次", "开始", "结算", "完成"),
        )
        if button is not None:
            step = click_step(button)
        else:
            step = InputStep(op="click", x=0.5, y=0.85)
        action = Action(
            observation_seq=observation.seq,
            kind=ActionKind.RESTART,
            steps=[step],
            expected_screen=ScreenKind.SETTLEMENT,
            reason=f"finish {outcome.value} run and start next configured run",
            metadata={
                "run_finished": True,
                "outcome": outcome.value,
                "completed_runs": completed,
                "remaining_runs": remaining,
                "consecutive_failures": failures,
                "theme": self.theme.value,
            },
        )
        return ThemeTurn(action=action)

    def observe_theme(self, state: ThemeState, observation: Observation, config: AppConfig) -> None:
        return None

    def node_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        label = element_label(element)
        node_kind = compact(str(element.data.get("node_kind", "")))
        text = f"{label} {node_kind}"
        if any(token in text for token in ("领袖", "险路恶敌", "boss", "dreadful")):
            return 100
        if any(token in text for token in ("不期而遇", "encounter")):
            return 70
        if any(token in text for token in ("诡异行商", "行商", "trader", "shop")):
            return 60
        if any(token in text for token in ("安全的角落", "safe", "休息", "回复")):
            return 55
        if any(token in text for token in ("紧急", "emergency")):
            return 35
        if any(token in text for token in ("作战", "combat", "战斗")):
            return 45
        return 40

    def node_tags(self, element: Element) -> list[str]:
        label = element_label(element)
        data_kind = compact(str(element.data.get("node_kind", "")))
        text = f"{label} {data_kind}"
        tags = ["node"]
        for name, tokens in (
            ("combat", ("作战", "combat")),
            ("emergency", ("紧急", "emergency")),
            ("encounter", ("不期而遇", "encounter")),
            ("shop", ("行商", "trader", "shop")),
            ("safe", ("安全", "safe", "休息")),
            ("boss", ("领袖", "险路", "boss")),
        ):
            if any(token in text for token in tokens):
                tags.append(name)
        return tags

    def recruit_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        label = element_label(element)
        priority = 50
        if config.core_char and compact(config.core_char) in label:
            priority = 1000
        if "临时招募" in label or element.data.get("temporary"):
            priority += 70
        if any(token in label for token in ("医疗", "重装", "先锋", "术师")):
            priority += 10
        hope = observation.resources.hope
        if hope is not None and hope <= 1:
            priority -= 10
        return priority

    def shop_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        label = element_label(element)
        priority = 50
        if any(token in label for token in ("藏品", "遗物", "收藏")):
            priority += 10
        if any(token in label for token in ("医疗", "生命", "希望")):
            priority += 5
        return priority

    def leave_priority(self, state: ThemeState, observation: Observation, config: AppConfig) -> int:
        ingots = observation.resources.ingots
        if ingots is not None and ingots <= 4:
            return 60
        return 5

    def encounter_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        label = element_label(element)
        if any(token in label for token in ("离开", "放弃", "不", "拒绝", "跳过")):
            return 10
        return 50

    def collectible_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        label = element_label(element)
        priority = 50
        if any(token in label for token in ("攻击", "生命", "希望", "源石锭", "部署", "费用")):
            priority += 10
        return priority

    def battle_priority(
        self,
        metadata: dict[str, Any],
        state: ThemeState,
        observation: Observation,
        config: AppConfig,
    ) -> int:
        action = metadata.get("battle_action")
        if action == "skill":
            return 95
        if action == "deploy":
            return 85 - min(int(metadata.get("cost", 0)), 40)
        if action == "retreat":
            return 55
        if action == "speed":
            return 20
        return 10
