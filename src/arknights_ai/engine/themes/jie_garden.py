from __future__ import annotations

from ...config import AppConfig, Theme
from ...protocol import Element, Observation
from ..common import BaseThemePlugin, compact, element_label
from .base import ThemeState, register_theme


@register_theme
class JieGardenPlugin(BaseThemePlugin):
    theme = Theme.JIEGARDEN
    display_name = "界园肉鸽：岁的界园志异"
    theme_aliases = ("界园", "界园志异", "岁的界园志异", "JieGarden")
    theme_tokens = ("通宝", "铜钱", "票券", "常乐", "岁", "园林", "志异")

    @staticmethod
    def _resource_value(observation: Observation, names: tuple[str, ...]) -> int | None:
        for key, value in observation.resources.values.items():
            normalized = compact(key)
            if any(compact(name) in normalized for name in names):
                return value
        return None

    def observe_theme(self, state: ThemeState, observation: Observation, config: AppConfig) -> None:
        values = state.values
        tickets = self._resource_value(observation, ("票券", "ticket", "tickets", "券"))
        coppers = self._resource_value(
            observation, ("通宝", "铜钱", "copper", "coppers", "coin", "coins", "钱")
        )
        if tickets is not None:
            values["jie_tickets"] = tickets
        if coppers is not None:
            values["jie_coppers"] = coppers
        values["jie_floor"] = observation.resources.floor
        values["jie_life"] = observation.resources.life
        values["jie_hope"] = observation.resources.hope
        values["jie_ingots"] = observation.resources.ingots
        values["jie_difficulty"] = config.difficulty
        for element in observation.elements:
            if not element.enabled:
                continue
            for key in ("ticket", "tickets", "票券", "coin", "coins", "通宝", "铜钱"):
                if key in element.data and isinstance(element.data[key], (int, float)):
                    field = (
                        "jie_tickets"
                        if "票" in key or "ticket" in key.casefold()
                        else "jie_coppers"
                    )
                    values[field] = int(element.data[key])
            if element.data.get("node_kind") in ("Playtime", "常乐", "常乐节点"):
                values["jie_playtime_seen"] = True

    def _number(self, state: ThemeState, key: str) -> int:
        value = state.values.get(key)
        return value if isinstance(value, int) else 0

    def _resource(
        self,
        state: ThemeState,
        observation: Observation,
        name: str,
        fallback_key: str | None = None,
    ) -> int | None:
        value = getattr(observation.resources, name, None)
        if isinstance(value, int):
            return value
        value = state.values.get(fallback_key or f"jie_{name}")
        return value if isinstance(value, int) else None

    def node_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().node_priority(state, element, observation, config)
        tags = self.node_tags(element)
        label = element_label(element)
        tickets = self._number(state, "jie_tickets")
        coppers = self._number(state, "jie_coppers")
        if "boss" in tags:
            return 117
        if "常乐" in label or "playtime" in compact(str(element.data.get("node_kind", ""))):
            return 112 if tickets > 0 or coppers >= 8 else 88
        if "shop" in tags and coppers >= 8:
            priority += 18
        if "encounter" in tags and (tickets > 0 or coppers >= 5):
            priority += 12
        life = self._resource(state, observation, "life")
        if "safe" in tags and life is not None and life <= 3:
            priority += 24
        if "emergency" in tags and life is not None and life <= 3:
            priority -= 22
        if "ticket" in label or "票券" in label or "铜钱" in label or "通宝" in label:
            priority += 14
        return priority

    def recruit_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().recruit_priority(state, element, observation, config)
        label = element_label(element)
        if config.core_char and compact(config.core_char) in label:
            return 1260
        if "临时招募" in label or element.data.get("temporary"):
            priority += 86
        if "票券" in label or "免费" in label or element.data.get("ticket_cost", 0) == 0:
            priority += 15
        if any(token in label for token in ("医疗", "重装", "先锋", "术师")):
            priority += 12
        if element.data.get("elite") == 2:
            priority += 20
        hope = self._resource(state, observation, "hope")
        if hope is not None and hope <= 2:
            priority -= 18
        return priority

    def shop_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().shop_priority(state, element, observation, config)
        label = element_label(element)
        price = element.data.get("price")
        if element.data.get("currency") in ("copper", "通宝", "铜钱"):
            budget = self._resource(state, observation, "coppers", "jie_coppers")
        else:
            budget = self._resource(state, observation, "ingots")
        if isinstance(price, (int, float)) and budget is not None and price > budget:
            return -60
        if any(token in label for token in ("通宝", "铜钱", "票券", "收藏品", "遗物")):
            priority += 23
        if "常乐" in label or "探索" in label:
            priority += 16
        if any(token in label for token in ("生命", "希望", "医疗", "重装")):
            priority += 10
        ingots = self._resource(state, observation, "ingots") or 0
        if "源石锭" in label and ingots <= 5:
            priority += 14
        return priority

    def leave_priority(self, state: ThemeState, observation: Observation, config: AppConfig) -> int:
        if self._number(state, "jie_coppers") < 6:
            return 68
        ingots = self._resource(state, observation, "ingots")
        if ingots is not None and ingots <= 4:
            return 58
        return super().leave_priority(state, observation, config)

    def encounter_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().encounter_priority(state, element, observation, config)
        label = element_label(element)
        if any(token in label for token in ("通宝", "铜钱", "票券", "常乐", "藏品", "遗物")):
            priority += 21
        if any(token in label for token in ("失去生命", "生命减少", "扣除生命")):
            life = self._resource(state, observation, "life")
            if life is not None and life <= 3:
                priority -= 30
        if "失去希望" in label:
            hope = self._resource(state, observation, "hope")
            if hope is not None and hope <= 2:
                priority -= 24
        ingots = self._resource(state, observation, "ingots") or 0
        if "源石锭" in label and ingots <= 5:
            priority += 12
        return priority

    def collectible_priority(
        self, state: ThemeState, element: Element, observation: Observation, config: AppConfig
    ) -> int:
        priority = super().collectible_priority(state, element, observation, config)
        label = element_label(element)
        if any(token in label for token in ("通宝", "铜钱", "票券", "常乐")):
            priority += 22
        if any(token in label for token in ("攻击", "攻速", "生命", "希望", "费用", "部署")):
            priority += 14
        if "负荷" in label or "坍缩" in label:
            priority -= 8
        if "常乐" in label and self._number(state, "jie_tickets") > 0:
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
        if action == "deploy":
            priority += 2 if metadata.get("tile_kind") in ("melee", "ranged", "all") else 0
        if action == "skill" and metadata.get("operator_name") in (
            config.core_char,
            "维什戴尔",
        ):
            priority += 9
        if action == "wait" and self._number(state, "jie_tickets") > 0:
            priority += 1
        return priority
