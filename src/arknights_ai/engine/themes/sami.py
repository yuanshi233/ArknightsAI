from __future__ import annotations

from ...config import AppConfig, Theme
from ...protocol import Element, Observation
from ..common import BaseThemePlugin, compact, element_label
from .base import ThemeState, register_theme


@register_theme
class SamiPlugin(BaseThemePlugin):
    theme = Theme.SAMI
    display_name = "萨米肉鸽：探索者的银凇止境"
    theme_aliases = ("萨米", "探索者的银凇止境", "Sami")
    theme_tokens = ("密文板", "坍缩", "抗干扰", "坍缩范式")

    def observe_theme(self, state: ThemeState, observation: Observation, config: AppConfig) -> None:
        values = state.values
        for key, value in observation.resources.values.items():
            normalized = compact(key)
            if any(token in normalized for token in ("坍缩", "collapse")):
                values["sami_collapse"] = value
            if any(token in normalized for token in ("抗干扰", "interference")):
                values["sami_interference"] = value
            if any(token in normalized for token in ("密文", "foldartal")):
                values["sami_foldartals"] = value
        for element in observation.elements:
            if not element.enabled:
                continue
            for key in ("foldartal", "foldartals", "密文板"):
                if key in element.data:
                    raw = element.data[key]
                    values["sami_foldartal_names"] = (
                        [str(item) for item in raw] if isinstance(raw, list) else [str(raw)]
                    )
        values["sami_floor"] = observation.resources.floor
        values["sami_life"] = observation.resources.life
        values["sami_hope"] = observation.resources.hope

    def node_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().node_priority(state, element, observation, config)
        tags = self.node_tags(element)
        collapse = state.values.get("sami_collapse")
        interference = state.values.get("sami_interference")
        if "boss" in tags:
            return 112
        if isinstance(collapse, int) and collapse >= 5:
            if "safe" in tags:
                priority += 30
            if "emergency" in tags:
                priority -= 20
            if "encounter" in tags and "密文" in element_label(element):
                priority += 15
        if isinstance(interference, int) and interference <= 1 and "emergency" in tags:
            priority -= 12
        if "encounter" in tags and state.values.get("sami_foldartal_names"):
            priority += 8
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
        if "抗干扰" in label or "密文" in label:
            priority += 22
        if observation.resources.hope is not None and observation.resources.hope <= 2:
            priority -= 18
        return priority

    def shop_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().shop_priority(state, element, observation, config)
        label = element_label(element)
        if "密文" in label:
            priority += 28
        if "抗干扰" in label:
            priority += 24
        if "坍缩" in label and any(token in label for token in ("降低", "清除", "防护")):
            priority += 20
        return priority

    def encounter_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().encounter_priority(state, element, observation, config)
        label = element_label(element)
        collapse = state.values.get("sami_collapse")
        if "密文板" in label:
            priority += 22
        if "坍缩" in label:
            if any(token in label for token in ("降低", "消除", "压制", "防护")):
                priority += 25
            elif (
                isinstance(collapse, int)
                and collapse >= 5
                and any(token in label for token in ("增加", "加深"))
            ):
                priority -= 55
        if "抗干扰" in label and state.values.get("sami_interference", 3) <= 1:
            priority += 15
        return priority

    def collectible_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().collectible_priority(state, element, observation, config)
        label = element_label(element)
        if "密文" in label:
            priority += 28
        if "抗干扰" in label:
            priority += 24
        if "坍缩" in label and any(token in label for token in ("降低", "防护", "压制")):
            priority += 20
        return priority

    def battle_priority(
        self,
        metadata: dict,
        state: ThemeState,
        observation: Observation,
        config: AppConfig,
    ) -> int:
        priority = super().battle_priority(metadata, state, observation, config)
        collapse = state.values.get("sami_collapse")
        if (
            metadata.get("battle_action") == "retreat"
            and isinstance(collapse, int)
            and collapse >= 5
        ):
            priority += 15
        return priority
