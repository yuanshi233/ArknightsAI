from __future__ import annotations

from ...config import AppConfig, Theme
from ...protocol import Element, Observation
from ..common import BaseThemePlugin, compact, element_label
from .base import ThemeState, register_theme


@register_theme
class SarkazPlugin(BaseThemePlugin):
    theme = Theme.SARKAZ
    display_name = "萨卡兹肉鸽：萨卡兹的羯磨"
    theme_aliases = ("萨卡兹", "羯磨", "Sarkaz", "萨卡兹的羯磨")
    theme_tokens = ("构想", "负荷", "思绪", "年代", "刺", "羯磨")

    @staticmethod
    def _resource_value(observation: Observation, names: tuple[str, ...]) -> int | None:
        if observation.resources.ingots is not None and any(name == "源石锭" for name in names):
            return observation.resources.ingots
        for key, value in observation.resources.values.items():
            normalized = compact(key)
            if any(compact(name) in normalized for name in names):
                return value
        return None

    def observe_theme(self, state: ThemeState, observation: Observation, config: AppConfig) -> None:
        values = state.values
        ideas = self._resource_value(observation, ("构想", "ideas", "idea"))
        burden = self._resource_value(observation, ("负荷", "burden"))
        thoughts = self._resource_value(observation, ("思绪", "thoughts", "thought"))
        if ideas is not None:
            values["sarkaz_ideas"] = ideas
        if burden is not None:
            values["sarkaz_burden"] = burden
        if thoughts is not None:
            values["sarkaz_thoughts"] = thoughts
        values["sarkaz_floor"] = observation.resources.floor
        values["sarkaz_life"] = observation.resources.life
        values["sarkaz_hope"] = observation.resources.hope
        values["sarkaz_ingots"] = observation.resources.ingots
        values["sarkaz_difficulty"] = config.difficulty
        for element in observation.elements:
            if not element.enabled:
                continue
            for key in ("idea", "ideas", "构想", "burden", "负荷", "thought", "思绪"):
                if key in element.data and isinstance(element.data[key], (int, float)):
                    field = {
                        "idea": "sarkaz_ideas",
                        "ideas": "sarkaz_ideas",
                        "构想": "sarkaz_ideas",
                        "burden": "sarkaz_burden",
                        "负荷": "sarkaz_burden",
                        "thought": "sarkaz_thoughts",
                        "思绪": "sarkaz_thoughts",
                    }[key]
                    values[field] = int(element.data[key])

    def _burden_pressure(self, state: ThemeState) -> int:
        burden = state.values.get("sarkaz_burden")
        return burden if isinstance(burden, int) else 0

    def _ideas(self, state: ThemeState) -> int:
        ideas = state.values.get("sarkaz_ideas")
        return ideas if isinstance(ideas, int) else 0

    def _resource(self, state: ThemeState, observation: Observation, name: str) -> int | None:
        value = getattr(observation.resources, name)
        if isinstance(value, int):
            return value
        value = state.values.get(f"sarkaz_{name}")
        return value if isinstance(value, int) else None

    def node_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().node_priority(state, element, observation, config)
        tags = self.node_tags(element)
        label = element_label(element)
        pressure = self._burden_pressure(state)
        if "boss" in tags:
            return 118
        if pressure >= 3:
            if "safe" in tags or "encounter" in tags:
                priority += 22
            if "combat" in tags or "emergency" in tags:
                priority -= 18
        if self._ideas(state) <= 1:
            if "encounter" in tags:
                priority += 12
            if "shop" in tags:
                priority += 8
        life = self._resource(state, observation, "life")
        if life is not None and life <= 3:
            if "emergency" in tags:
                priority -= 25
            if "safe" in tags:
                priority += 18
        if "构想" in label or "思绪" in label:
            priority += 15
        if "负荷" in label and pressure >= 3:
            priority -= 10
        return priority

    def recruit_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().recruit_priority(state, element, observation, config)
        label = element_label(element)
        if config.core_char and compact(config.core_char) in label:
            return 1250
        if "临时招募" in label or element.data.get("temporary"):
            priority += 85
        if "希望" in label or element.data.get("hope_cost", 0) == 0:
            priority += 12
        if any(token in label for token in ("医疗", "重装", "先锋", "术师")):
            priority += 12
        if element.data.get("elite") == 2:
            priority += 20
        elif element.data.get("elite") == 1 and (
            element.data.get("level", 0) >= 55 or element.data.get("level", 0) == 0
        ):
            priority += 8
        if self._ideas(state) > 2 and element.data.get("cost_type") == "idea":
            priority -= 10
        hope = self._resource(state, observation, "hope")
        if hope is not None and hope <= 2:
            priority -= 18
        return priority

    def shop_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().shop_priority(state, element, observation, config)
        label = element_label(element)
        pressure = self._burden_pressure(state)
        price = element.data.get("price")
        ingots = self._resource(state, observation, "ingots")
        if isinstance(price, (int, float)) and ingots is not None and price > ingots:
            return -50
        if any(token in label for token in ("构想", "思绪", "收藏品", "遗物")):
            priority += 24
        if "负荷" in label:
            priority += -18 if pressure >= 3 else 12
        if any(token in label for token in ("生命", "希望", "医疗", "重装")):
            priority += 10
        if "源石锭" in label and (ingots or 0) <= 5:
            priority += 15
        return priority

    def leave_priority(self, state: ThemeState, observation: Observation, config: AppConfig) -> int:
        ingots = self._resource(state, observation, "ingots")
        if ingots is not None and ingots <= 4:
            return 70
        if self._burden_pressure(state) >= 3:
            return 55
        return super().leave_priority(state, observation, config)

    def encounter_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().encounter_priority(state, element, observation, config)
        label = element_label(element)
        pressure = self._burden_pressure(state)
        if any(token in label for token in ("构想", "思绪", "收藏品", "遗物")):
            priority += 20
        if "负荷" in label:
            if pressure >= 3 or any(token in label for token in ("增加", "提升", "承受")):
                priority -= 24
            if any(token in label for token in ("降低", "清除", "减少", "消除")):
                priority += 25
        if "失去生命" in label or "生命" in label and "减少" in label:
            life = self._resource(state, observation, "life")
            if life is not None and life <= 3:
                priority -= 30
        if "失去希望" in label:
            hope = self._resource(state, observation, "hope")
            if hope is not None and hope <= 2:
                priority -= 25
        return priority

    def collectible_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().collectible_priority(state, element, observation, config)
        label = element_label(element)
        pressure = self._burden_pressure(state)
        if any(token in label for token in ("构想", "思绪", "攻击", "生命", "费用", "部署")):
            priority += 16
        if "负荷" in label:
            priority += -20 if pressure >= 3 else 8
        if "源石锭" in label and (self._resource(state, observation, "ingots") or 0) <= 5:
            priority += 12
        return priority

    def battle_priority(
        self,
        metadata: dict,
        state: ThemeState,
        observation: Observation,
        config: AppConfig,
    ) -> int:
        priority = super().battle_priority(metadata, state, observation, config)
        action = metadata.get("battle_action")
        if action == "deploy" and metadata.get("tile_kind") in ("melee", "ranged", "all"):
            priority += 3
        if action == "skill" and metadata.get("operator_name") in (
            config.core_char,
            "维什戴尔",
        ):
            priority += 10
        if action == "retreat" and self._ideas(state) >= 2:
            priority += 5
        if action == "wait" and self._burden_pressure(state) >= 3:
            priority -= 2
        return priority
