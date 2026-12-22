from __future__ import annotations

from ...config import AppConfig, Theme
from ...protocol import Element, Observation
from ..common import BaseThemePlugin, compact, element_label
from .base import ThemeState, register_theme


@register_theme
class PhantomPlugin(BaseThemePlugin):
    theme = Theme.PHANTOM
    display_name = "傀影与猩红孤钻"
    theme_aliases = ("傀影", "猩红孤钻", "Phantom")
    theme_tokens = ("剧目", "剧作", "收藏品", "猩红")

    def observe_theme(self, state: ThemeState, observation: Observation, config: AppConfig) -> None:
        values = state.values
        values["phantom_floor"] = observation.resources.floor
        collectibles = [
            element
            for element in observation.elements
            if element.enabled
            and (
                element.data.get("kind") in ("collectible", "relic", "collection")
                or "收藏品" in element_label(element)
                or "剧目" in element_label(element)
            )
        ]
        if collectibles:
            values["phantom_seen_collectibles"] = [element.label for element in collectibles[:20]]
        values["phantom_difficulty"] = config.difficulty
        for key, value in observation.resources.values.items():
            if any(token in compact(key) for token in ("剧", "collectible", "relic")):
                values[f"phantom_{compact(key)}"] = value

    def node_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().node_priority(state, element, observation, config)
        tags = self.node_tags(element)
        floor = observation.resources.floor or 0
        life = observation.resources.life
        if "boss" in tags:
            return 110
        if life is not None and life <= 3:
            if "safe" in tags:
                priority += 25
            if "emergency" in tags:
                priority -= 15
        if floor <= 1 and "encounter" in tags:
            priority += 8
        if floor <= 1 and "shop" in tags:
            priority += 3
        return priority

    def recruit_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().recruit_priority(state, element, observation, config)
        label = element_label(element)
        if config.core_char and compact(config.core_char) in label:
            return 1200
        if "临时招募" in label:
            priority += 80
        if observation.resources.hope is not None and observation.resources.hope <= 2:
            priority -= 15
        if "医疗" in label or "重装" in label:
            priority += 12
        return priority

    def shop_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().shop_priority(state, element, observation, config)
        label = element_label(element)
        if "希望" in label:
            priority += 20
        if "收藏品" in label or "剧目" in label:
            priority += 15
        if "生命" in label and (observation.resources.life or 0) <= 3:
            priority += 20
        return priority

    def collectible_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().collectible_priority(state, element, observation, config)
        label = element_label(element)
        if "收藏品" in label or "遗物" in label:
            priority += 18
        if "剧目" in label:
            priority += 12
        if "生命" in label or "攻击" in label:
            priority += 8
        return priority

    def encounter_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().encounter_priority(state, element, observation, config)
        label = element_label(element)
        if "收藏品" in label or "剧目" in label:
            priority += 15
        if "生命" in label and "失去" in label and (observation.resources.life or 0) <= 3:
            priority -= 25
        return priority
