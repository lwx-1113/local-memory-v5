# 本地共享记忆库（Local Memory V5）插件规则

1. **自动载入与按需深查**：
   - 新会话启动时，插件的 `SessionStart` 钩子会自动注入当前记忆文件夹的活跃简报（核心身份 + 活跃项目摘要 + 经验目录）。
   - 若上下文被压缩、或任务需要最新上下文时，优先调用 `memory_get_bootstrap` 刷新；需要历史细节时再按需调用 `memory_search` 与 `memory_read`。
   - **默认严禁加载 `memory/99_archive/` 深层归档**，仅在用户明确要求追溯归档历史时才允许开启 `include_archive=true`。
2. **分级写入与防重复建卡**：
   - 涉及核心身份/偏好变更（`identity`）、历史有效经验（`experience`）、或删除/归档已有记忆时，一律调用 `memory_propose` 提交待审核队列，等待用户在面板中审核。
   - 更新当前项目进度与交接状态时，使用 `memory_propose(layer="projects", direct_if_allowed=true)` 直写活跃层（自动保留上一版撤回快照并标记待复核）。
   - **严禁重复新建同类项目卡**：更新已有项目前，必须先查清其 `id` 并传 `action="update"` 与 `target_id`；仅当项目尚无卡片时才用 `action="create"`。
3. **「存档」与「读档」标准流程**：
   - 用户说「**存档**」时，直接把当前进度（≤120 行，严禁敏感信息，包含：当前目标、已改文件清单、不可回退约束与踩坑、验证状态（区分已实测/未验证）、下一步计划）通过 `memory_propose(layer="projects", direct_if_allowed=true)` 更新对应项目卡，并调用 `memory_log_session` 沉淀会话结论；**严禁再往业务项目目录写入 `HANDOFF.md`**；写完即停，不改其他代码。
   - 用户说「**读档**」时，优先调用 `memory_get_bootstrap` / `memory_read` 读取当前项目最新进度，简述核心约束与下一步计划，待用户确认后再执行。
4. **阶段沉淀与安全红线**：
   - 完成重要阶段性任务后，调用 `memory_log_session` 沉淀 3~8 条精炼结论供离线梦境整理引擎提炼。
   - 严禁向记忆库写入任何真实 API Key、Token、密码、私钥或个人敏感证件号。
5. **可视化面板与切换记忆文件夹**：
   - 当用户想浏览/编辑记忆、审核提案、一键撤回，或切换/新建本地记忆文件夹时，优先引导其打开 Antigravity 左侧边栏「本地记忆库」面板（或调用 `open_memory_console` 唤出面板）；独立网页控制台 `http://127.0.0.1:18765` 作为备选（切换记忆文件夹后，面板、网页控制台与 MCP 自动同步）。
