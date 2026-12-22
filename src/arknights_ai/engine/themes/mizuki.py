from __future__ import annotations

from ...config import AppConfig, Theme
from ...protocol import Element, Observation
from ..common import BaseThemePlugin, compact, element_label
from .base import ThemeState, register_theme


@register_theme
class MizukiPlugin(BaseThemePlugin):
    theme = Theme.MIZUKI
    display_name = "水月与深蓝之树"
    theme_aliases = ("水月", "深蓝之树", "Mizuki")
    theme_tokens = ("骰子", "骰点", "灯火", "灯火值")

    def observe_theme(self, state: ThemeState, observation: Observation, config: AppConfig) -> None:
        values = state.values
        for key, value in observation.resources.values.items():
            normalized = compact(key)
            if any(token in normalized for token in ("骰", "dice")):
                values["mizuki_dice"] = value
            if any(token in normalized for token in ("灯火", "light")):
                values["mizuki_light"] = value
        dice_elements = [
            element
            for element in observation.elements
            if element.enabled
            and any(token in element_label(element) for token in ("骰子", "骰点", "重掷"))
        ]
        if dice_elements:
            values["mizuki_dice_controls"] = [element.label for element in dice_elements[:12]]
        values["mizuki_life"] = observation.resources.life
        values["mizuki_floor"] = observation.resources.floor

    def node_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().node_priority(state, element, observation, config)
        tags = self.node_tags(element)
        life = observation.resources.life
        light = state.values.get("mizuki_light")
        if "boss" in tags:
            return 108
        if life is not None and life <= 3:
            if "safe" in tags:
                priority += 28
            if "emergency" in tags:
                priority -= 18
            if "encounter" in tags:
                priority -= 5
        if isinstance(light, int) and light <= 2 and "safe" in tags:
            priority += 15
        if "shop" in tags and state.values.get("mizuki_dice", 0):
            priority += 12
        return priority

    def recruit_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().recruit_priority(state, element, observation, config)
        label = element_label(element)
        if config.core_char and compact(config.core_char) in label:
            return 1200
        if "临时招募" in label:
            priority += 75
        life = observation.resources.life
        if life is not None and life <= 3 and ("医疗" in label or "重装" in label):
            priority += 25
        if observation.resources.hope is not None and observation.resources.hope <= 1:
            priority -= 20
        return priority

    def shop_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().shop_priority(state, element, observation, config)
        label = element_label(element)
        if "骰" in label or "灯火" in label:
            priority += 25
        if observation.resources.life is not None and observation.resources.life <= 3:
            if "生命" in label or "医疗" in label:
                priority += 25
        return priority

    def encounter_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().encounter_priority(state, element, observation, config)
        label = element_label(element)
        dice = state.values.get("mizuki_dice")
        if isinstance(dice, int) and dice > 0:
            if "骰" in label or "重掷" in label:
                priority += 18
        if "灯火" in label:
            priority += 10
        if "失去生命" in label and (observation.resources.life or 0) <= 3:
            priority -= 30
        return priority

    def collectible_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().collectible_priority(state, element, observation, config)
        label = element_label(element)
        if "骰" in label:
            priority += 22
        if "灯火" in label:
            priority += 18
        return priority

    def battle_priority(
        self,
        metadata: dict,
        state: ThemeState,
        observation: Observation,
        config: AppConfig,
    ) -> int:
        priority = super().battle_priority(metadata, state, observation, config)
        life = observation.resources.life
        if metadata.get("battle_action") == "retreat" and life is not None and life <= 2:
            priority += 25
        return priority
