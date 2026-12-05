# Agent 自动安装指南（AGENT_INSTALL.md）

当你（AI Agent）收到用户发来的本仓库地址并要求“装好本地共享记忆库”时，请严格按以下步骤安全执行：

## 1. 先确认目标记忆文件夹
- 若用户已经指定了本地记忆文件夹路径（已有目录或想新建的空目录），直接使用该路径。
- 若用户尚未指定路径，请先询问用户希望把个人记忆存放在哪个本地文件夹（或直接运行无参 `python -X utf8 install.py` 弹出系统原生窗口让用户亲自点选/新建）。

## 2. 执行一键安装（零第三方依赖，仅需 Python 3.11+）
在克隆下来的本仓库根目录执行：

```bash
# 为 Antigravity 安装原生插件并初始化/绑定指定本地记忆目录（不存在会自动新建）
python -X utf8 install.py --data-dir "<用户指定的本地记忆文件夹>"
```

- 如果当前客户端是 **Codex**，追加 `--codex` 参数（会自动先备份 `~/.codex/config.toml`、使用单引号字面量安全转义 Windows 路径并用 `tomllib.loads()` 强校验，失败自动回滚），同时将 `<用户指定的本地记忆文件夹>/adapters/generated/CLAUDE.md` 中的统一记忆规则安全合并进 `~/.codex/AGENTS.md`（先备份 `.bak`）：
  ```bash
  python -X utf8 install.py --data-dir "<用户指定的本地记忆文件夹>" --codex
  ```
- 如果当前客户端是 **Claude Code / Cursor / Windsurf 等其他 MCP 客户端**：
  1. 先执行 `python -X utf8 install.py --data-dir "<用户指定的本地记忆文件夹>" --skip-plugin`；
  2. 读取 `<用户指定的本地记忆文件夹>/adapters/generated/mcp_config.json` 与 `CLAUDE.md`；
  3. 先备份原全局配置文件（`.bak`），再将 `local-memory-v5` 与统一记忆规则安全合并进去（务必保留 `PYTHONUTF8=1`、`PYTHONIOENCODING=utf-8` 与 `PYTHONPATH`）。

## 3. 安全红线（必须遵守）
- 严禁把用户的 `memory/`、`queue/`、`runtime/`、`adapters/generated/` 或 `config.json` 提交或推送到 Git 远程仓库。
- 严禁向记忆库写入真实 API Key、Token、密码或私钥。
- 安装完成后运行一次验证：
  ```bash
  python -X utf8 -m unittest discover -s tests -v
  ```
- 提示用户重启客户端后即可在插件页看到「本地共享记忆库 V5」，并在 Antigravity 左侧边栏「本地记忆库」面板（或独立网页控制台 `http://127.0.0.1:18765`）随时查看记忆、审核提案、切换或新建本地记忆文件夹。
