# 架构

## 进程边界

- `arknights-ai frontend run`：游戏侧执行器。负责 Win32 窗口定位、客户区截屏、识别、鼠标键盘输入、停止控制和日志落盘。
- `arknights-ai backend --stdio`：决策侧 CLI。从前端 stdin 接收 JSONL 帧，向 stdout 写协议帧，日志只写 stderr。
- 前端启动时自动拉起后端子进程；后端也可独立运行，对接其它前端。

## 协议 v1

每行一帧：`{protocol_version, id, type, payload}`。类型为 `config`、`observation`、`action`、`action_result`、`run_complete`、`complete`、`stop`、`error`。stdout 只允许协议帧；单帧上限 2 MiB。

- `observation`：当前局 ID、递增序号、时间、窗口尺寸/DPI/前台状态、画面类型与置信度、归一化元素边界与稳定 `element_id`、资源、地图/战场状态、识别证据与未知项。不得包含截图、本地路径或凭据。
- `action`：`action_id`、`observation_seq`、语义类型和输入步骤。点击步骤优先引用当前观察的 `element_id`；滑动/等待可使用归一化坐标和毫秒数。
- 前端执行前校验 `action_id`、序号、元素存在且可用、坐标边界和前台窗口；过期动作、非前台输入和越界输入一律拒绝。
- `action_result` 回传执行结果；失败由后端在下一次观察时转入安全恢复。

## 后端流程

后端 `BackendSession` 持有当前主题插件、主题状态和会话统计。主题插件 `step(state, observation, config)` 只返回三种结果之一：

- 本地 `Action`：确定性界面导航、动画跳过、领奖、结算点击等；
- `DecisionPoint`：需要策略或战斗判断的合法候选集（1–24 个）；
- `RunComplete`：整个请求流程结束。

候选数大于 1 的 `DecisionPoint` 交给 Jev；Jev 只能选择后端枚举的候选 ID。响应会校验问题集合、类型、概率和、最高概率与候选归属。Jev 客户端负责有限重试、超时、脱敏和错误分类。

战斗候选由 `engine/battle.py` 从当前战场观察枚举：可用干员、可部署格、方向、技能、撤退、等待、暂停/加速。没有可执行候选时由本地等待或加速，避免无效模型调用或空转。

结算后：若 `completed_runs + 1 < starts_count`，主题插件生成重开动作并点击确认/返回；后端保留已完成局数；达到次数或连续失败超限时输出 `complete` 并结束。

## 视觉与输入

视觉管线用 Pillow/numpy/OpenCV 做区域裁剪、颜色阈值、模板匹配与网格/战场提取；OCR 优先使用本地 Tesseract，不可用时从 `asset_dir` 发现导入的 PaddleOCR/PaddleCharOCR ONNX 检测与识别模型，由 `onnxruntime` 执行推理并自研 DB 后处理与 CTC 解码；识别失败返回 `unknown` 与证据，不猜测。模板匹配只启用带语义映射的 24 个主题/基础按钮模板，按缩略分辨率快速筛选。

输入层只接受唯一 `Arknights.exe` 窗口。截屏和输入坐标以实际客户区归一化，再按 DPI 换算；不读取游戏内存、不注入进程、不修改游戏文件、不绕过 UAC。窗口不在前台时前端拒绝输入并回传失败。

## 五主题扩展

`engine/themes/` 下每个主题注册一个插件。公共流程在 `engine/common.py`：主菜单、主题/难度/分队/角色、初始招募、地图、战斗入口、奖励、结算。主题插件覆盖主题关键词、节点/事件/商店/招募候选及主题资源（Sami 密文/坍缩、Sarkaz 构想/负荷、JieGarden 票券/铜钱等）。

资源包通过 `assets import-maa` 离线转换本地 MAA JSON/模板/OCR/地图资产，写入版本化目录和 `manifest.json`（来源、提交、哈希、区域、游戏版本、许可证、再分发状态）。后端运行时只读取该自有格式，不加载 MAA 二进制。
