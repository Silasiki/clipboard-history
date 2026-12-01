# 历史剪贴板软件 — 项目工作指引

> 本项目是 Windows 上的「历史剪贴板」工具：记录最近复制的文字与图片，可设保留期，随时找回并再次粘贴。

## 标准文档路径（权威来源）

| 文档 | 路径 | 内容 |
|------|------|------|
| 开发需求 | `docs/requirements.md` | 功能需求、范围、暂不做的 |
| 技术方案 | `docs/technical.md` | 技术选型、架构、数据结构、关键实现 |
| 设计规范 | `docs/design-spec.md` | 配色、布局、组件、交互规范 |
| 执行步骤 | `docs/execution-steps.md` | 里程碑清单（M0–M8），逐条勾选推进 |
| 每日日志 | `devlog/` | 按日期命名，记录当天完成与待办 |

## 工作规则

1. **小步推进**：严格按 `docs/execution-steps.md` 的里程碑逐条推进，每步完成即验证，**不要一次做太多**。
2. **每日日志**：每次会话结束时，自动更新当天的 `devlog/YYYY-MM-DD.md`，记录「已完成事项 + 待办事项 + 下一步」。
3. **遵循规范**：开发时遵循 `docs/design-spec.md`（配色/布局）与 `docs/technical.md`（技术选型/结构）。
4. **不随意加依赖**：坚持少依赖；确需新增时，先更新 `docs/technical.md` 再动手。
5. **先文档后代码**：需求或技术方案有变化时，先改对应的 docs 文件，再改代码。
6. **进度同步**：完成/变更里程碑后，同步更新 `docs/execution-steps.md` 的勾选状态。

## 环境备注
- 技术栈：**Python 3.14 + PySide6 (Qt6)**。原计划 Electron 因环境下载的二进制损坏而弃用（详见 devlog）。
- 运行：`python main.py`；打包：PyInstaller（M8）。
- 剪贴板监听用 Qt 的 `QClipboard.dataChanged` 信号，托盘用 `QSystemTrayIcon`，均为 Qt 内置，无需额外系统配置。
