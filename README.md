# Arknights AI

自研《明日方舟》集成战略自动化：Windows PC 客户端前端执行器 + JSONL CLI 后端 + Jev 模型决策。

运行时不会加载 `MaaCore.dll`、启动 `MAA.exe` 或调用 MAA 操作游戏。MAA 仅作为研究参照和可选的离线资源来源；资源导入结果带来源与许可证清单。

## 范围

- 仅 Windows PC 客户端，单次只操作唯一识别到的 `Arknights.exe` 窗口。
- 覆盖 Phantom、Mizuki、Sami、Sarkaz、JieGarden 五主题标准流程。
- 前端负责窗口、截屏、识别、输入与停止；后端负责状态、规则、候选枚举、Jev 调用和结算重开。
- OCR 优先使用本地 Tesseract；不可用时自动读取资源包中的 PaddleOCR/PaddleCharOCR ONNX 模型，经 onnxruntime 与自研前后处理识别。
- `--dry-run` 只识别并校验动作，不发送输入；`--live` 才启用真实鼠标键盘。

## 快速开始

```powershell
python -m pip install -e .
Copy-Item config.example.json config.json
arknights-ai frontend inspect --config config.json --output var\captures --save-images
arknights-ai frontend run --config config.json --dry-run --provider mock
```

真实模型运行前设置环境变量 `JEV_API_KEY`（不要写入配置或日志），再运行：

```powershell
arknights-ai frontend run --config config.json --live --provider jev
```

后端也可独立运行，供外部前端通过 JSONL stdio 接入：

```powershell
arknights-ai backend --stdio --provider jev --config config.json
```

导入本地 MAA 资源为自有版本化资源包（离线执行，不联网）：

```powershell
arknights-ai assets import-maa F:\MAA-v6.16.8-win-x64\resource --output var\assets --region cn --game-version 2026-12-22 --license AGPL-3.0
```

## 配置

复制 `config.example.json`。关键字段：`theme`、`squad`、`roles`、`core_char`、`difficulty`、`starts_count`、`model_id`、`asset_dir`、`log_dir`。填写 `asset_region` 和 `asset_game_version` 时，后端启动会校验匹配资源包及哈希，不匹配即退出；留空则只做离线识别回退。`starts_count` 表示完整结算后继续重开的局数；模型不可用时按 `max_model_attempts` 有限重试，再尝试安全退出当前局并重开，连续失败达到 `max_consecutive_failures` 后停止。

## 文档

- [架构](docs/ARCHITECTURE.md)
- [MAA 核心对照](docs/MAA_PARITY.md)
- [安全边界](docs/SECURITY.md)
- [验收矩阵](docs/ACCEPTANCE.md)

当前真实对局验收依赖本机已登录客户端、`JEV_API_KEY` 和与游戏区域/版本匹配的资源包；合成数据与 Mock 仅验证闭环流程，不代表真实识别准确率。
