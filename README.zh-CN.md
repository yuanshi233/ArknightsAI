# Arknights AI

中文说明见 [README.md](README.md)。

本项目已从桌面研究工具重建为 CLI 自动化系统：前端执行器负责 Windows 游戏窗口采集、识别与输入，后端 CLI 通过 JSONL 协议接收结构化观察、维护状态与合法候选、调用 Jev 并返回语义动作。运行时不调用 MAA DLL 或可执行文件。
