# 验收矩阵

| 层级 | 验收内容 | 状态记录 |
| --- | --- | --- |
| 协议 | JSONL 帧往返、边界/唯一 ID/输入步骤校验、错误帧 | 由 `tests/test_protocol.py`、`test_frontend_loop.py` 覆盖 |
| 前端 I/O | 唯一窗口、前台门控、DPI/坐标、dry-run 不发输入、点击/滑动/等待 | 由 `tests/test_win32.py` 与假 user32 覆盖；实机只读采集需本机客户端 |
| 视觉识别 | OCR/模板/颜色、五主题画面分类、未知画面不猜测 | 由合成帧测试覆盖；真实准确率需采集标注帧复核 |
| 后端流程 | 公共状态机、五主题插件、候选合法性、战斗枚举、结算重开/结束 | 离线回放 `tests/test_replay.py` 与主题测试 |
| Jev | 候选选择合同、非法响应、429/5xx 重试、脱敏、Mock | `tests/test_jev.py`；真实请求需设置 `JEV_API_KEY` |
| 资源 | MAA JSON/模板/OCR/地图离线转换、manifest、路径安全 | `tests/test_assets.py`；真实 MAA 资源导入需指定本地路径 |
| CLI | `frontend inspect`、`frontend run` 自动拉起 `backend --stdio`、停止/EOF | 由根级协议与子进程测试覆盖 |
| 实机 | 先只读采集，再 dry-run，再 live 每主题完整一局到结算/重开 | 依赖已登录客户端、模型凭据、匹配资源包；未执行时在交付记录中标注 |

## 验收命令

```powershell
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m ruff check src tests
arknights-ai frontend inspect --config config.example.json --iterations 1
arknights-ai backend --stdio --provider mock --config config.example.json
```

实机步骤：

1. 导入本地 MAA 资源到 `var/assets` 并核对五主题 manifest。
2. `frontend inspect --save-images` 核对标题、肉鸽主页、地图、战斗、招募、商店、事件、结算画面。
3. `frontend run --dry-run --provider mock` 走通五主题离线/只读流程。
4. 设置 `JEV_API_KEY`，逐步切换到 `--live`，确认停止按钮/`Ctrl+C` 立即停止输入。

未完成的真实对局、真实模型请求或真实资源导入必须明确标记，不能用 Mock/合成结果替代。

## 本轮实测记录

- `pytest`: 114 passed；`ruff check src tests`: 通过；源码与测试无 `MaaCore`/`MaaWin32ControlUnit`/`MAA.exe`/`AsstCreate` 等运行时符号。
- CLI 子进程闭环：五个主题分别由 `frontend` 自动拉起 `backend --stdio`，经 Mock 模型完成 2 局并重开、部署、结算，全部通过（`tests/test_cli_integration.py`）。
- 真实 MAA 资源导入：`F:\MAA-v6.16.8-win-x64\resource`（279,983,665 字节）离线转换成功，`cn/maa-v6.16.8` 包含 7,671 个资产、五主题目录及校验通过的 manifest。
- 本地 ONNX OCR：在不安装 Tesseract 的本机，从导入资源包加载 PaddleOCR，合成 1280×720 中文界面识别为 `roguelike_home`，读出希望 4、生命 8/10、源石锭 12、楼层 2。
- Jev 在线合同：设置本机 `JEV_API_KEY` 后，直接请求返回 HTTP 200（`jev-1.13-free`，选择 `node-b`，置信度约 0.36）；经 `BackendSession`/`run_replay` 的真实单步决策返回 `select_node`、`source=jev`、候选 `map.n1`，无错误帧。
- 只读实机入口：本机游戏进程已发现，但窗口最小化且终端未提权，跨权限还原失败；检测代码已支持识别最小化窗口并返回 `game_minimized`，提权后可由 `focus_game` 恢复。未发送任何输入；五主题实机完整对局、真实截图标注回归尚未执行。
