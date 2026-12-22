from __future__ import annotations

import hashlib
import re

from ..config import AppConfig, Theme
from ..protocol import Element, ElementKind, Resources, ScreenKind
from .ocr import TextLine

THEME_NAMES: dict[Theme, tuple[str, ...]] = {
    Theme.PHANTOM: ("傀影与猩红孤钻", "猩红孤钻", "古堡", "Phantom"),
    Theme.MIZUKI: ("水月与深蓝之树", "深蓝之树", "Mizuki"),
    Theme.SAMI: ("探索者的银凇止境", "银凇止境", "萨米", "Sami"),
    Theme.SARKAZ: ("萨卡兹的无终奇语", "无终奇语", "萨卡兹", "Sarkaz"),
    Theme.JIEGARDEN: ("岁的界园志异", "界园志异", "界园", "JieGarden"),
}

SETTLEMENT_MARKERS = (
    "探索结束",
    "探索成功",
    "探索失败",
    "任务失败",
    "本局得分",
    "最终得分",
    "结算",
)
NODE_KEYWORDS = (
    "作战",
    "紧急作战",
    "不期而遇",
    "安全的角落",
    "诡意行商",
    "先行一步",
    "失与得",
    "得偿所愿",
    "命运所指",
    "险路恶敌",
    "幕间余兴",
    "兴致盎然",
    "狭路相逢",
    "古堡馈赠",
)
BUTTON_KEYWORDS = (
    "开始探索",
    "开始行动",
    "正式调查",
    "开始游戏",
    "进入古堡",
    "确认招募",
    "确定要这么做",
    "确认",
    "确定",
    "取消",
    "继续",
    "跳过",
    "招募",
    "购买",
    "刷新",
    "离开",
    "返回",
    "关闭",
    "下一步",
    "领取",
    "全部领取",
    "选择",
    "结算",
    "再次探索",
    "再来一次",
)
RESOURCE_WORDS = (
    "希望",
    "生命",
    "源石锭",
    "楼层",
    "难度",
    "收藏品",
    "抗干扰",
    "坍缩",
    "构想",
    "负荷",
    "票券",
    "铜钱",
)
BATTLE_MARKERS = (
    "部署费用",
    "费用",
    "撤退",
    "技能",
    "行动中",
    "暂停",
    "倍速",
    "1x",
    "2x",
    "击败",
    "剩余敌人",
)
BATTLE_UI_PREFIXES = (
    "部署费用",
    "费用",
    "击败",
    "击杀",
    "敌人",
    "剩余敌人",
    "技能",
    "撤退",
    "暂停",
    "继续",
    "倍速",
    "行动中",
    "部署",
    "总伤害",
    "行动结束",
    "战斗结束",
    "作战结束",
)


def compact(text: str) -> str:
    return "".join(str(text).split())


def _has_any(text: str, markers: tuple[str, ...]) -> list[str]:
    return [marker for marker in markers if marker and marker in text]


def detect_theme(text: str) -> Theme | None:
    for theme, names in THEME_NAMES.items():
        if any(compact(name).lower() in text.lower() for name in names):
            return theme
    return None


def classify_screen(
    lines: list[TextLine],
    config: AppConfig,
) -> tuple[ScreenKind, float, list[str], Theme | None]:
    compact_text = compact("".join(line.text for line in lines))
    lowered = compact_text.lower()
    evidence: list[str] = []
    theme_hint = detect_theme(compact_text)

    def result(kind: ScreenKind, hits: list[str], base: float = 0.62) -> tuple:
        confidence = min(0.99, base + 0.07 * min(4, len(hits)))
        return kind, confidence, [*hits, *evidence][:20], theme_hint

    if not compact_text:
        return ScreenKind.UNKNOWN, 0.0, ["ocr_empty"], None
    settlement = _has_any(compact_text, SETTLEMENT_MARKERS)
    if settlement:
        if any(word in compact_text for word in ("得分", "难度", "结局", "收藏品", "结算")):
            return result(ScreenKind.SETTLEMENT, settlement, 0.78)
        if any(word in compact_text for word in ("失败", "结束", "成功")):
            return result(ScreenKind.SETTLEMENT, settlement, 0.74)
    if any(word in compact_text for word in ("行动结束", "战斗结束", "作战结束", "战斗结算")):
        hits = _has_any(compact_text, ("行动结束", "战斗结束", "作战结束", "战斗结算"))
        return result(ScreenKind.BATTLE_RESULT, hits, 0.78)
    node_hits = _has_any(compact_text, NODE_KEYWORDS)
    unique_nodes = set(node_hits)
    battle_hits = _has_any(compact_text, BATTLE_MARKERS)
    if len(unique_nodes) >= 2 and not battle_hits:
        return result(ScreenKind.MAP, node_hits, 0.72)
    if any(word in compact_text for word in ("选择路线", "路线选择", "节点已刷新", "可通行节点")):
        return result(ScreenKind.MAP, node_hits or ["路线"], 0.75)
    if battle_hits and len(battle_hits) >= 2:
        if "行动结束" not in compact_text and "战斗结束" not in compact_text:
            return result(ScreenKind.BATTLE, battle_hits, 0.72)
    if any(word in compact_text for word in ("确定要这么做", "是否确认", "确认招募")):
        return result(ScreenKind.CONFIRM, _has_any(compact_text, ("确认", "确定")), 0.8)
    if "跳过" in compact_text and any(
        word in compact_text for word in ("获得", "干员", "招募", "奖励")
    ):
        return result(ScreenKind.ANIMATION, ["跳过"], 0.75)
    if any(
        word in compact_text
        for word in ("清除缓存", "网络检测", "开始游戏", "点击进入", "登录", "账号登录")
    ):
        return result(
            ScreenKind.TITLE,
            _has_any(compact_text, ("清除缓存", "网络检测", "开始游戏", "登录")),
            0.75,
        )
    if any(word in compact_text for word in ("购买商品", "刷新商品", "离开商店", "商店")):
        return result(
            ScreenKind.SHOP, _has_any(compact_text, ("购买", "刷新", "离开", "商店")), 0.75
        )
    if any(word in compact_text for word in ("不期而遇", "遭遇事件", "事件选项", "抉择")):
        if len(unique_nodes) < 2:
            return result(
                ScreenKind.ENCOUNTER, _has_any(compact_text, ("不期而遇", "选择", "确认")), 0.7
            )
    if "初始招募" in compact_text:
        return result(ScreenKind.OPENING_RECRUIT, ["初始招募"], 0.82)
    if "选择招募组合" in compact_text or "招募组合" in compact_text:
        return result(ScreenKind.ROLES, ["招募组合"], 0.8)
    if "选择分队" in compact_text or (
        "分队" in compact_text
        and any(word in compact_text for word in ("后勤分队", "指挥分队", "突击分队"))
    ):
        return result(ScreenKind.SQUAD, ["选择分队"], 0.8)
    if any(
        word in compact_text
        for word in ("选择难度", "正式调查", "直面灾厄", "难度选择", "调查难度")
    ):
        return result(ScreenKind.DIFFICULTY, _has_any(compact_text, ("正式调查", "难度")), 0.78)
    if "选择主题" in compact_text or (theme_hint is not None and "主题" in compact_text):
        return result(ScreenKind.THEME_SELECT, ["选择主题"], 0.76)
    if any(word in compact_text for word in ("选择收藏品", "选择一件收藏品", "获得收藏品")):
        return result(ScreenKind.COLLECTIBLE, ["收藏品"], 0.78)
    if any(word in compact_text for word in ("等级提升", "干员升级", "晋升")):
        return result(ScreenKind.LEVEL_UP, ["升级"], 0.75)
    if any(word in compact_text for word in ("获得奖励", "奖励", "领取奖励")):
        return result(ScreenKind.REWARD, ["奖励"], 0.68)
    if any(word in compact_text for word in ("干员的招募", "招募干员", "可招募干员", "确认招募")):
        return result(ScreenKind.OPERATOR_SELECT, ["招募干员"], 0.72)
    if "招募" in compact_text and any(word in compact_text for word in ("招募券", "招募一个")):
        return result(ScreenKind.RECRUIT, ["招募"], 0.68)
    if any(
        word in compact_text
        for word in ("开始探索", "常规行动", "集成战略", "深入调查", "月度小队")
    ):
        return result(
            ScreenKind.ROGUELIKE_HOME, _has_any(compact_text, ("开始探索", "常规行动")), 0.78
        )
    if any(word in compact_text for word in ("终端", "首页", "编队", "采购中心", "任务", "基建")):
        return result(ScreenKind.MAIN_MENU, ["主菜单"], 0.65)
    if any(word in compact_text for word in ("招募", "干员")) and len(lines) >= 3:
        return result(ScreenKind.OPERATOR_SELECT, ["招募"], 0.58)
    if lowered and len(lines) >= 2:
        return ScreenKind.UNKNOWN, 0.2, ["unrecognized_text"], theme_hint
    return ScreenKind.UNKNOWN, 0.0, ["unrecognized_text"], theme_hint


def parse_resources(lines: list[TextLine]) -> tuple[Resources, list[str], list[str]]:
    text = " ".join(line.text for line in lines)
    compact_text = compact(text)
    values: dict[str, int] = {}
    found: list[str] = []
    unknown: list[str] = []
    fields: dict[str, int | None] = {
        "floor": None,
        "life": None,
        "max_life": None,
        "hope": None,
        "ingots": None,
    }
    patterns = {
        "floor": r"(?:楼层|层数|第)\s*[:：]?\s*(\d{1,3})\s*层?",
        "life": r"(?:生命值|生命|目标生命|life|hp)\s*[:：]?\s*(\d{1,4})(?:\s*/\s*(\d{1,4}))?",
        "hope": r"(?:希望|hope)\s*[:：]?\s*(\d{1,4})",
        "ingots": r"(?:源石锭|源石|ingots?)\s*[:：]?\s*(\d{1,5})",
    }
    for name, pattern in patterns.items():
        match = re.search(pattern, text, re.IGNORECASE)
        if match is None:
            match = re.search(pattern, compact_text, re.IGNORECASE)
        if match:
            fields[name] = int(match.group(1))
            found.append(name)
            if name == "life" and len(match.groups()) >= 2 and match.group(2):
                fields["max_life"] = int(match.group(2))
                found.append("max_life")
        else:
            unknown.append(name)
    theme_patterns = {
        "keys": r"(?:钥匙|密钥)\s*[:：]?\s*(\d{1,3})",
        "chaos": r"(?:坍缩值|抗干扰指数|抗干扰)\s*[:：]?\s*(\d{1,3})",
        "ideas": r"(?:构想)\s*[:：]?\s*(\d{1,3})",
        "burden": r"(?:负荷)\s*[:：]?\s*(\d{1,3})",
        "tickets": r"(?:票券)\s*[:：]?\s*(\d{1,4})",
        "coppers": r"(?:铜钱)\s*[:：]?\s*(\d{1,5})",
        "dice": r"(?:骰子)\s*[:：]?\s*(\d{1,3})",
    }
    for name, pattern in theme_patterns.items():
        match = re.search(pattern, compact_text)
        if match:
            values[name] = int(match.group(1))
            found.append(name)
    resources = Resources(values=values, **fields)
    return resources, sorted(set(unknown)), [f"resource:{name}" for name in found]


def _element_kind(text: str, screen: ScreenKind) -> ElementKind | None:
    compact_text = compact(text)
    if not compact_text:
        return None
    if any(word in compact_text for word in BUTTON_KEYWORDS):
        return ElementKind.BUTTON
    if any(word in compact_text for word in NODE_KEYWORDS):
        return ElementKind.NODE
    if any(word in compact_text for word in RESOURCE_WORDS):
        return ElementKind.TEXT
    if screen is ScreenKind.BATTLE and any(
        compact_text.startswith(prefix) for prefix in BATTLE_UI_PREFIXES
    ):
        return None
    if screen in {
        ScreenKind.OPENING_RECRUIT,
        ScreenKind.OPERATOR_SELECT,
        ScreenKind.RECRUIT,
        ScreenKind.BATTLE,
    } and re.search(r"[\u4e00-\u9fff]{2,8}", compact_text):
        return ElementKind.OPERATOR
    if screen in {ScreenKind.SHOP, ScreenKind.COLLECTIBLE, ScreenKind.REWARD}:
        return ElementKind.ITEM
    if screen in {
        ScreenKind.ENCOUNTER,
        ScreenKind.CONFIRM,
        ScreenKind.THEME_SELECT,
        ScreenKind.DIFFICULTY,
        ScreenKind.SQUAD,
        ScreenKind.ROLES,
        ScreenKind.MAP,
    }:
        return ElementKind.OPTION
    if screen is ScreenKind.BATTLE:
        return ElementKind.TEXT
    return None


def extract_elements(
    lines: list[TextLine],
    screen: ScreenKind,
    width: int,
    height: int,
) -> list[Element]:
    elements: list[Element] = []
    seen: set[tuple[ElementKind, str]] = set()
    for index, line in enumerate(lines):
        text = line.text.strip()
        kind = _element_kind(text, screen)
        if kind is None or kind is ElementKind.TEXT:
            continue
        key = (kind, compact(text))
        if key in seen:
            continue
        seen.add(key)
        digest = hashlib.sha1(compact(text).encode("utf-8")).hexdigest()[:8]
        element_id = f"{kind.value}-{index}-{digest}"
        elements.append(
            Element(
                id=element_id,
                kind=kind,
                label=text,
                bounds=line.bounds(width, height),
                confidence=line.confidence,
                data={"source": "ocr", "line_index": index},
            )
        )
    return elements
