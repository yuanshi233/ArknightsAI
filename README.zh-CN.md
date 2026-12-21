# Arknights AI

面向《明日方舟》集成战略的研究与策略辅助项目。开发样例使用合成数据，真实主题须完成版本、来源与分发审核。

**第一次使用，请打开 [中文使用手册](docs/USER_GUIDE.zh-CN.md)。** 手册从安装和离线演示开始，逐步演示招募分析、历史、截图校对和 Jev 设置。下文供需要使用源码、构建安装包或批量评估的读者参考。

本地交接包位于 `dist/ArknightsAI-0.1.0-handoff.zip`。打开后可直接使用其中的 Windows 安装程序。GitHub 仓库提供源码。

## 离线研究

开发基线为 Windows x64、uv 和 Python 3.13。以下命令在仓库根目录执行。

```powershell
uv sync --locked
uv run --locked arknights-ai --db demo.sqlite3 demo --theme sample.alpha
uv run --locked arknights-ai --db demo.sqlite3 demo --theme sample.beta
uv run --locked arknights-ai --db demo.sqlite3 list-runs
uv run --locked pytest
```

用 `history RUN_ID` 回放，`export RUN_ID --output run.json` 导出，`evaluate RUN_ID` 查看记录统计。`sample.beta` 会按合成规则排除一项希望不足的招募。


## 策略评估

用 `uv run --locked arknights-ai --db demo.sqlite3 benchmark labels.json` 对照历史建议和规则基线。标注文件含 `schema_version`（`1`）、`dataset_id` 和 `labels`。每条标注含 `run_id`、`decision_id`、`split`、`legal_candidate_ids` 和 `acceptable_candidate_ids`。候选 ID 可从战局导出中的快照和候选集核对。先独立标注合法与可接受的选项，再查看模型结果。同一整局只能分到 `development`、`calibration`、`test` 之一。

报告只用校准集选候选阈值，再用测试集比较覆盖率、人工一致率和规则基线。报告也提供候选精确率、召回率、Brier 分数和可靠性分箱。合成与 Mock 结果仅供验证流程。候选阈值须经过独立评估和复核后才可配置。

`analyze --calibration FILE` 接受版本化阈值档案。档案需包含 `calibration_version`、`model_id`、`theme_id`、`region`、`game_version`、`difficulty_id`、`pack_version`、`ruleset_version`、`decision_kind`、`policy_version`、`provider` 和 `minimum_top_probability`。适用条件不全或不匹配时，模型建议保持待复核。

## Windows 桌面

准备 Rust MSVC、Microsoft C++ Build Tools、WebView2 和 Node.js 24 LTS。

```powershell
uv sync --locked
powershell -NoProfile -File scripts/package-core.ps1
Push-Location apps/desktop
npm.cmd ci
npm.cmd run tauri -- build --config src-tauri/tauri.bundle.json -- --locked
Pop-Location
```

安装包位于 `apps/desktop/src-tauri/target/release/bundle/nsis/`。启动后可从总览运行离线演示，再查看历史与评估。当前战局可手动导入主题包、状态 JSON 或 PNG/JPEG 截图。OCR 需要 Tesseract 及所选语言数据（`eng` 或 `chi_sim`）。应用先查 PATH，也会检测 `%LOCALAPPDATA%\Programs\Tesseract-OCR` 和 Program Files 下的默认目录。无 OCR 时仍可手工录入。

Windows release 以管理员清单构建，启动时确认一次 UAC。**自动控制** 页可连接《明日方舟》窗口、自动聚焦、截屏并执行 OCR 读取。自动输入只面向该游戏窗口，不读取进程内存、不注入、不修改游戏文件，也不会在游戏不在前台时点击。

**全自动执行** 使用本机另装的 MAA C 接口作为可选执行后端。MAA 不随本项目打包；程序会从 `ARKNIGHTS_AI_MAA_ROOT`、常见安装目录和磁盘顶层 `MAA*` 目录自动发现其 `MaaCore.dll` 与 `resource/`。当前默认任务为《傀影与猩红孤钻》的「后勤分队 / 稳扎稳打 / 维什戴尔」，可在自动控制页点击 **全自动执行**。若游戏尚未打开，已提权的后台进程会启动本机 `Arknights.exe` 并等待窗口出现，再由独立后台进程持续控制到本轮结束，并可用 **停止全自动** 中止。内置状态机另支持从主菜单推进初始招募、自动跳过干员获得动画和进入古堡；它只对已识别画面发送输入，未知画面安全停止。

要复现手动导入链路，在「当前战局」依次选择 `tests/fixtures/synthetic/theme.json` 和 `tests/fixtures/synthetic/state.json`，然后生成建议。该样例提供两个合法招募选项，默认用离线 Mock，两项都是合成数据。

### 截图识别验收

将实际截图和标注保存在本地同一目录，按对应服务器、游戏版本和主题选择数据包。以下 `labels.json` 为合成格式示例。`fields` 只标注可读的 `floor`、`life`、`hope`、`ingots`。`options` 为该类别画面中所有可选项的实体 ID，类别支持 `operator`、`node`、`collectible`。省略类别表示未标注，空数组表示确认没有。

```json
{
  "schema_version": 1,
  "dataset_id": "sample.ocr",
  "language": "chi_sim",
  "samples": {
    "sample.recruit": {
      "image": "recruit.png",
      "fields": {"hope": 4},
      "options": {"operator": ["sample.operator.a"]}
    }
  }
}
```

通过源码 CLI 运行 `uv run --locked arknights-ai benchmark-ocr labels.json theme.json`。报告区分字段正确、错读和漏读，按类别给出选项精确率与召回率。`status_counts` 记录 OCR 未安装或执行失败的样本，这些样本不计入准确率。该命令只在本地读取截图，既不调用 Jev，也不写战局数据库。

OpenCode 使用 `JEV_API_KEY` 和原生 System One 端点，默认 `jev-1.13-free`。TypeSafe 直连使用 `TYPESAFE_API_KEY` 及显式模型 ID。在线分析须在设置中同意发送结构化决策信息，或在 CLI 指定 `--online`。Windows 自动控制可选启用，默认联网分析不会上传原始截图。

当前为交接验证版。真实数据覆盖、独立策略评估和签名发布需分别验收。

[架构](docs/ARCHITECTURE.md) · [路线图](docs/ROADMAP.md) · [安全边界](docs/SECURITY.md)
