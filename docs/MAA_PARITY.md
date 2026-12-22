# MAA 核心对照

本项目的控制、识别与流程代码均为自研 Python 实现。MAA 仅作为研究参照和可选离线资源来源；运行时禁止加载 `MaaCore.dll`、`MaaWin32ControlUnit.dll`、`MAA.exe` 或 MAA 的 C 接口。

## 控制层

| MAA 上游模块 | 作用 | 本项目实现 |
| --- | --- | --- |
| `Controller/Win32Controller`、`Win32ControlUnitLoader` | 绑定 Win32 窗口、创建截屏/输入单元、连接状态 | `win32.py`：枚举唯一 `Arknights.exe` 窗口、客户区/DPI、前台校验、截屏与输入 |
| `Controller/ControlScaleProxy` | 参考分辨率与实际分辨率换算、点击/滑动落点随机化 | `win32.py`：归一化边界与元素中心换算、客户区钳制、滑动插值 |
| `Controller/SwipeHelper` | 带缓入缓出的滑动轨迹 | `win32.py`：分段插值滑动与时长控制 |
| `Controller/AdbController`、`MinitouchController` | Android ADB/minitouch 控制 | 本版不实现；仅支持 Windows PC 客户端 |
| `Assistant` C API | 任务提交、运行状态轮询、停止 | `backend.py` / `cli.py`：JSONL 会话、状态机、停止与结算 |

## 视觉层

| MAA 上游模块 | 作用 | 本项目实现 |
| --- | --- | --- |
| `Vision/Matcher`、`MultiMatcher` | 模板匹配、阈值筛选 | `vision.py`、`recognizers/templates.py`：OpenCV/Pillow 区域匹配与候选元素 |
| `Vision/OCRer`、`RegionOCRer`、`OcrPack` | 区域 OCR、数字/中文清洗与替换、PaddleOCR 检测/识别 | `recognizers/ocr.py` + `onnx_ocr.py`：本地 Tesseract 优先；缺失时用 onnxruntime 运行导入的 PaddleOCR/PaddleCharOCR ONNX 权重，自研 DB 检测后处理、CTC 解码和置信度过滤 |
| `Vision/Battle/BattlefieldMatcher` | 费用、击杀、暂停/加速、部署面板识别 | `recognizers/battle.py`：战场费用/敌人数/干员/格位识别 |
| `Vision/Roguelike/*` | 招募、商店、地图节点识别 | `recognizers/text.py`：通用文本、选项、节点、战场结构化到 `Observation` |
| `Config/Miscellaneous/TilePack` | 关卡地图与可部署格数据 | 资源包导入的 map 数据 + 前端格位识别；未知格保持 `unknown` 不猜测 |

OCR/识别库使用通用开源依赖（Pillow、numpy、OpenCV、onnxruntime、本地 Tesseract）；不移植 MAA 的 C++ 推理代码，导入的 OCR 权重由本项目自研前后处理执行。

## 流程与主题

| MAA 上游模块 | 作用 | 本项目实现 |
| --- | --- | --- |
| `Task/Interface/RoguelikeTask`、`ProcessTask` | 肉鸽主任务与子任务调度 | `engine/common.py` 公共流程状态机与主题插件 `step()` |
| `RoguelikeRecruitTaskPlugin` | 初始招募、助战、候选排序与翻页 | 前端识别候选元素；主题插件生成合法候选，由 Jev 或单候选本地选择 |
| `RoguelikeShoppingTaskPlugin`、`RoguelikeInvestTaskPlugin` | 商店购物与投资 | 主题插件枚举可购买/离开候选；数值合法性后端校验 |
| `RoguelikeBattleTaskPlugin`、`BattleProcessTask` | 部署、技能、撤退、费用与战场判断 | `engine/battle.py` 枚举合法语义候选（干员×格×方向/技能/撤退/等待）；Jev 选择，前端执行后重看 |
| `RoguelikeStageEncounterTaskPlugin`、`RoguelikeSettlementTaskPlugin` | 不期而遇、结算信息 | 主题插件处理事件选项与结算/重开确认 |
| `Sami/*`、`Sarkaz/*`、`JieGarden/*` 主题插件 | 密文/坍缩、构想/负荷、票券/铜钱与特殊节点 | 各自主题插件维护 `ThemeState.values`，后端按观察逐步归约 |
| `Config/TaskData`、`ResourceLoader`、`roguelike/*.json`、模板目录 | 任务 JSON、规则配置、模板 | `assets.py` 离线 import 为自有版本化资源包与 manifest；运行时不依赖 MAA 目录 |

## 不复用的部分

- 不加载 `MaaCore.dll`、`MaaWin32ControlUnit.dll`、`MaaUtils.dll` 或 `MAA.exe`。
- 不调用 `AsstCreate`/`AsstAppendTask`/`AsstAttachWindow` 等 C API。
- 不直接执行 MAA 的 C++ 插件链或使用其模型推理库；导入的 JSON/模板/OCR/地图资产以自有格式校验并附带来源清单。
