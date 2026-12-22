from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from arknights_ai.config import AppConfig, OcrConfig
from arknights_ai.protocol import ElementKind, ScreenKind
from arknights_ai.recognizers.battle import detect_tiles, parse_battle
from arknights_ai.recognizers.ocr import TextLine, _parse_tsv, find_tesseract
from arknights_ai.recognizers.templates import list_templates, match_templates, template_label
from arknights_ai.recognizers.text import (
    classify_screen,
    extract_elements,
    parse_resources,
)


def text_lines(*values: str) -> list[TextLine]:
    return [
        TextLine(
            text=value,
            confidence=0.9,
            left=100,
            top=100 + index * 40,
            right=600,
            bottom=130 + index * 40,
        )
        for index, value in enumerate(values)
    ]


@pytest.mark.parametrize(
    "values,screen",
    [
        (("探索结束", "本局得分", "95"), ScreenKind.SETTLEMENT),
        (("行动结束",), ScreenKind.BATTLE_RESULT),
        (("作战", "不期而遇", "诡意行商"), ScreenKind.MAP),
        (("购买商品", "刷新商品", "离开商店"), ScreenKind.SHOP),
        (("不期而遇", "事件选项", "选择"), ScreenKind.ENCOUNTER),
        (("初始招募", "招募一个干员"), ScreenKind.OPENING_RECRUIT),
        (("选择分队", "后勤分队"), ScreenKind.SQUAD),
        (("选择招募组合", "稳扎稳打"), ScreenKind.ROLES),
        (("选择难度", "正式调查"), ScreenKind.DIFFICULTY),
        (("选择主题", "傀影与猩红孤钻"), ScreenKind.THEME_SELECT),
        (("开始探索", "集成战略"), ScreenKind.ROGUELIKE_HOME),
        (("清除缓存", "网络检测"), ScreenKind.TITLE),
        (("终端", "编队", "采购中心"), ScreenKind.MAIN_MENU),
        (("选择收藏品", "收藏品"), ScreenKind.COLLECTIBLE),
        (("获得奖励", "领取奖励"), ScreenKind.REWARD),
        (("等级提升", "干员升级"), ScreenKind.LEVEL_UP),
        (("获得干员", "跳过"), ScreenKind.ANIMATION),
        (("确定要这么做", "确认", "取消"), ScreenKind.CONFIRM),
        (("部署费用 12", "击败 3/10", "技能就绪"), ScreenKind.BATTLE),
        (("完全无法判断的随机文字",), ScreenKind.UNKNOWN),
    ],
)
def test_classify_screen(values, screen):
    classified, confidence, evidence, theme = classify_screen(text_lines(*values), AppConfig())
    assert classified is screen
    assert evidence
    if screen is not ScreenKind.UNKNOWN:
        assert confidence >= 0.5
    if "傀影与猩红孤钻" in values:
        assert theme is not None and theme.value == "Phantom"


def test_classify_empty_text_is_unknown():
    screen, confidence, evidence, theme = classify_screen([], AppConfig())
    assert (screen, confidence, theme) == (ScreenKind.UNKNOWN, 0.0, None)
    assert evidence == ["ocr_empty"]


def test_parse_resources_and_theme_values():
    lines = text_lines(
        "希望 4",
        "生命 8/10",
        "源石锭 12",
        "楼层 2",
        "抗干扰指数 3",
        "组织 票券 5",
    )
    resources, unknown, evidence = parse_resources(lines)
    assert resources.hope == 4
    assert resources.life == 8
    assert resources.max_life == 10
    assert resources.ingots == 12
    assert resources.floor == 2
    assert resources.values["chaos"] == 3
    assert resources.values["tickets"] == 5
    assert unknown == []
    assert "resource:hope" in evidence


def test_parse_resources_reports_missing_fields():
    resources, unknown, evidence = parse_resources(text_lines("没有任何资源数值"))
    assert resources.hope is None
    assert set(unknown) == {"floor", "life", "hope", "ingots"}
    assert evidence == []


def test_extract_elements_classifies_buttons_nodes_and_operators():
    lines = text_lines("开始探索", "不期而遇", "维什戴尔", "希望 4")
    elements = extract_elements(lines, ScreenKind.OPERATOR_SELECT, 1280, 720)
    assert {element.label for element in elements} == {"开始探索", "不期而遇", "维什戴尔"}
    by_label = {element.label: element for element in elements}
    assert by_label["开始探索"].kind is ElementKind.BUTTON
    assert by_label["不期而遇"].kind is ElementKind.NODE
    assert by_label["维什戴尔"].kind is ElementKind.OPERATOR
    assert all(0 <= element.bounds.x <= 1 for element in elements)


def test_parse_tsv_groups_words_into_lines():
    rows = [
        "level\tpage\tblock\tpar\tline\tword\tleft\ttop\twidth\theight\tconf\ttext",
        "5\t1\t1\t1\t1\t1\t100\t200\t80\t30\t95\t希望",
        "5\t1\t1\t1\t1\t2\t190\t200\t20\t30\t90\t4",
        "5\t1\t1\t1\t2\t1\t100\t300\t100\t30\t80\t开始探索",
    ]
    lines = _parse_tsv("\n".join(rows).encode(), 1280, 720)
    assert [line.text for line in lines] == ["希望 4", "开始探索"]
    assert lines[0].confidence == pytest.approx(0.925)
    bounds = lines[0].bounds(1280, 720)
    assert 0.0 <= bounds.x <= 1.0
    assert bounds.width > 0 and bounds.height > 0


def test_find_tesseract_accepts_configured_path(tmp_path):
    executable = tmp_path / "tesseract.exe"
    executable.write_bytes(b"fixture")
    config = OcrConfig(tesseract_path=str(executable))
    assert find_tesseract(config) == str(executable)


def test_ocr_bounds_are_normalized_for_edge_coordinates():
    line = TextLine("edge", 0.9, 1279, 719, 1300, 760)
    bounds = line.bounds(1280, 720)
    assert bounds.x + bounds.width <= 1.0
    assert bounds.y + bounds.height <= 1.0
    assert bounds.width > 0 and bounds.height > 0


def noise_image() -> Image.Image:
    image = Image.new("RGB", (1280, 720), "white")
    noise = Image.effect_noise((1000, 380), 90).convert("RGB")
    image.paste(noise, (140, 140))
    return image


def test_detect_tiles_finds_grid_candidates_from_battle_image():
    tiles = detect_tiles(noise_image())
    assert tiles
    assert len({(tile.row, tile.col) for tile in tiles}) == len(tiles)
    assert all(0.0 <= tile.bounds["x"] <= 1.0 for tile in tiles)


def test_parse_battle_extracts_dp_enemies_operators_and_tiles():
    lines = text_lines("部署费用 12", "击败 3/10", "维什戴尔 技能就绪")
    elements = extract_elements(lines, ScreenKind.BATTLE, 1280, 720)
    battle, tile_elements, evidence = parse_battle(lines, elements, noise_image())
    assert battle.active is True
    assert battle.dp == 12
    assert battle.enemies_defeated == 3
    assert battle.enemies_total == 10
    assert battle.enemies_remaining == 7
    assert len(battle.operators) == 1
    assert battle.operators[0].name == "维什戴尔 技能就绪"
    assert battle.operators[0].skill_ready is True
    assert battle.tiles and tile_elements
    assert any(item.startswith("battle:dp=12") for item in evidence)


def test_template_listing_supports_nested_assets(tmp_path):
    (tmp_path / "templates" / "theme").mkdir(parents=True)
    (tmp_path / "templates" / "theme" / "button.png").write_bytes(b"fixture")
    (tmp_path / "templates" / "ignore.txt").write_bytes(b"fixture")
    assert [path.name for path in list_templates(tmp_path)] == ["button.png"]
    assert list_templates(Path(tmp_path / "missing")) == []


def test_template_matching_maps_semantic_label_and_bounds(tmp_path):
    template = Image.new("RGB", (80, 30), (0, 0, 0))
    draw = ImageDraw.Draw(template)
    draw.rectangle((8, 6, 72, 24), fill=(240, 240, 240))
    draw.rectangle((24, 10, 44, 20), fill=(20, 20, 20))
    directory = tmp_path / "templates" / "Roguelike"
    directory.mkdir(parents=True)
    template.save(directory / "Phantom@Roguelike@Continue.png")

    image = Image.new("RGB", (800, 450), (0, 0, 0))
    image.paste(template, (200, 150))
    matches = match_templates(image, tmp_path, theme="Phantom", threshold=0.7)

    assert len(matches) == 1
    assert template_label(matches[0].name) == "继续"
    assert matches[0].bounds.x == pytest.approx(0.25, abs=0.01)
    assert matches[0].bounds.y == pytest.approx(0.333, abs=0.01)
