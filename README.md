# Local Memory V5 · 纯离线多 AI 本地共享记忆库（程序架子 + 插件包）

> **本仓库只包含纯净程序架子、Antigravity 原生插件模板与一键安装器，不包含任何个人记忆数据。**
> 你的所有记忆都透明保存在你自己选择的本地文件夹里，100% 纯离线、零第三方依赖（仅需 Python 3.11+）。

## 核心特性
- **程序架子与个人数据完全分离**：安装时可通过系统原生弹窗**选择已有本地记忆文件夹，或直接新建一个空文件夹**；平时在网页控制台里也能一键热切换/新建文件夹，并保留「最近使用文件夹」列表随时切回。
- **Antigravity 原生插件化**：一键安装后自带插件开关、圆角图标、规则与防卡死 `SessionStart` 钩子——新开对话自动载入你的核心偏好与活跃项目，并后台静默保活中文控制台（`http://127.0.0.1:18765`）。
- **多 AI 共享同一份记忆**：支持 Antigravity、Codex、Claude Code、Cursor 等本地 Agent（MCP stdio / HTTP）以及豆包、千问、GLM 等网页版 AI（一键复制导出 & 粘贴解析导入）。
- **四层防污染与安全兜底**：
  - `01_identity`（核心偏好，永不自动归档） / `02_projects`（活跃项目，支持带一键撤回的快速更新） / `03_experience`（历史有效经验） / `99_archive`（深层归档，默认隔离绝不污染新对话）。
  - 内置 Secret Guard 自动拦截 API Key / 密码 / 私钥；整理前自动本机 Git 快照（无 Git 自动优雅降级）。

## 快速开始

### 方式一：给任意 AI Agent 甩仓库地址（最省事）
把本仓库网址发给你的 Agent，并告诉它：
> “请克隆这个仓库，并严格按照仓库里的 `AGENT_INSTALL.md` 帮我装好本地共享记忆库，记忆文件夹放在 `D:\MyLocalMemory`（或你指定的目录）。”

### 方式二：自己一键安装（支持图形弹窗选/建文件夹）
```bash
git clone <你的仓库地址> local-memory-v5
cd local-memory-v5
python -X utf8 install.py
```
运行后会弹出系统原生文件夹选择窗口（自带「新建文件夹」按钮），选好文件夹即可自动完成：
1. 初始化四层透明 Markdown 记忆目录与离线中文 FTS5 索引；
2. 记录本机目录指针（`~/.local-memory-v5/workspace.json`）；
3. 安装 Antigravity 原生插件（位于 `~/.gemini/config/plugins/local-memory-v5/`）。

如需同时接入 Codex：
```bash
python -X utf8 install.py --codex
```

### 日常使用与切换记忆文件夹
- **启动中文控制台**：Windows 直接双击 `启动记忆控制台.bat`（或运行 `python -X utf8 -m app.launcher start`），浏览器自动打开 `http://127.0.0.1:18765`。
- **随时切换/新建记忆文件夹**：点击控制台顶栏的 **「📂 切换记忆文件夹」** 即可再次弹出系统原生窗口选/建其他本地文件夹，切换后控制台与 MCP 自动同步，无需重启。

## 运行自动化测试
```bash
python -X utf8 -m unittest discover -s tests -v
```
