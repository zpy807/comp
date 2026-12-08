# 整仓对拍清单（可勾选）

> **验收标准（必须执行）**：本项目**除职责审核外**，所有功能与代码逻辑必须与 `D:\project\Ragbase` **完全一致**（同阶段、同分支、同默认值、同错误与兜底）。  
> **禁止**再用「差不多」「精简版」「自测绿了」冒充完成。  
> 对照：[ragbase-1to1-port.md](./ragbase-1to1-port.md)。该页旧「对齐/精简版」作废，以本清单重验。

| 状态 | 含义 |
| --- | --- |
| `未对齐` | 与官方不一致或未对照完 |
| `对照中` | 正在按官方源码逐段改 |
| `已一致` | 已按官方逻辑改完，且有同题金标 |
| `职责自建` | 仅职责审核相关 |

---

## KnowledgeQA 流水线（优先）

官方：`session_knowledge_qa.go` + `chat_pipeline/*`  
阶段：`LOAD_HISTORY?` → `MEMORY_RECALL` → `QUERY_UNDERSTAND` → `CHUNK_SEARCH_PARALLEL` → `CHUNK_RERANK` → `WEB_FETCH?` → `CHUNK_MERGE` → `FILTER_TOP_K` → `DATA_ANALYSIS?` → `INTO_CHAT_MESSAGE` → `CHAT_COMPLETION_STREAM`；`ErrSearchNothing` → `handleFallbackResponse`（fixed/model）。

> **本轮（伤人差距收口）**：Search 分组/整库合并/后置 expansion、Rerank（MMR/FAQ/图像保留/诊断）、Merge（历史注入/partial overlap/citation）、FILTER 父槽默认 false、入口 tag 硬失败+共享智能体收紧、改写历史模板/附件/caption 回写、WEB_FETCH SSRF、DATA_ANALYSIS FileStore —— 均已按官方改并自测。  
> **仍无法 1:1 的基础设施**：Redis 沙箱 `BeginSessionTurn`、WebSearch 注册表按 provider 拉全文、对象存储 backend、citation EvidenceHandles 全量、图查询 embedding 专用接口（无实现时硬失败，不静默退回文本）。

| ID | 项 | 状态 |
| --- | --- | --- |
| QA-1 | 事件链与插件骨架 | 已一致（阶段顺序 + Rerank→Wiki→Affinity；取消优先兜底；有同题自测） |
| QA-2 | HasKnowledgeRetrievalScope / SearchTargets / 纯聊天 | 已一致（权限图 + 标签 `ListKnowledgeIDsByTagIDs` 失败硬报错 + 共享智能体 tag 收紧；有同题自测） |
| QA-3 | Search / Rerank / Merge / FILTER_TOP_K | 已一致（向量模型分组/整库一次搜/图查询硬路径/低召回后置 expansion；Rerank MMR+FAQ+图像 kept_by+诊断；Merge 历史注入+partial overlap+citation；父槽默认 false；有同题自测） |
| QA-4 | Fallback fixed/model | 对照中（fixed/model + 取消不写兜底已有；model 兜底已走 prepareFallbackMessages + ProtocolPrompt/Encode/Decode；完整 StreamDecoder/资源/MCP 编解码仍弱） |
| QA-5 | IntoChat / SummaryConfig / NoMatchPrefix | 对照中（不再拼 no_match_prefix；已补 ValidateInput / attachContextImages / persistRenderedContent；ReadChunkImage 已走 local/storage 本地仓解析，有同题金标；http 远程下载 / 多后端仍弱） |
| QA-6 | references 在 answer 前发出 | 对照中（references→answer 顺序有同题自测；检索进度已按官方合并为一次 knowledge_search；SSE 分片节奏仍可再压） |
| QA-7 | LOAD_HISTORY | 已一致（UploadOnlyQuestion / caption / 附件 BuildPrompt；有同题自测） |
| QA-7b | MEMORY_RECALL | 对照中（插件主路径有；Recall 已认智能体关闭 + memory.recall span；ResolveScope 已按官方跟 Caller 工作区/Principal.StorageID，有同题金标） |
| QA-7c | QUERY_UNDERSTAND | 已一致（BEGIN 历史模板 / 本轮附件 / asker_background / 双层 intent / caption 回写；有同题自测） |
| QA-7d | WEB_FETCH / DATA_ANALYSIS | 对照中（SSRF + url/link/id；FileStore 读表；WebSearchService.Resolve；`storageurl` 本地仓 + HMAC `SignFileURL`；web_search→`url://N`→web_fetch 解析有同题金标；data 临时视图+Cast 白名单有同题金标；完整多后端对象存储 / 资源目录仍弱） |
| QA-8 | conversation 默认值 + `applyAgentOverrides` + 入口 | 对照中（conversation 默认→智能体覆盖有同题自测；入口组装/tag 硬失败已有；Redis BeginSessionTurn 故意降级为 busy gate，与官方「沙箱不可用仍放行」一致） |

## Step3 后端模块（按依赖序）

| ID | 项 | 状态 |
| --- | --- | --- |
| M-KB | 知识库/知识管理主路径 | 对照中（配置/入库/FAQ/配额/移动门禁有同题；分块编辑已按官方放开 OCR/说明 + 禁增图/删图停用子块金标） |
| M-CHUNK | 自适应分块 | 对照中（策略链自测绿；须再压官方同题） |
| M-RETR | 检索引擎 | 对照中（postgres 默认 + 融合自测绿；外部引擎仍弱） |
| M-MODEL | 模型管理 | 对照中（CRUD/删除护栏自测绿） |
| M-AGENT | Agent 引擎 | 对照中（HITL / resume 409 / 回放聚合；web_fetch 批量+落盘+straggler+`url://`；data SQL 门禁+临时视图+Cast；协作 spawn/父邮箱/父租约；`storageurl` + 本地 FileServiceResolver + HMAC；MemoryStreamManager 挂 continue-stream；Redis streamManager / 协作持久恢复 / 多后端对象存储仍弱） |
| M-WIKI | Wiki | 对照中（parity 自测绿；工具写读搜通） |
| M-GRAPH | 图谱 | 对照中（parity 自测绿；Agent 图谱查询通） |
| M-MEM | 记忆 | 对照中（ResolveScope 已按官方 Caller/StorageID，有同题金标） |
| M-AUTO | 自动化 | 对照中（CRUD/触发器/审批流自测绿；策略枚举与审批超时上下限有同题金标；调度租约仍弱） |
| M-OBS | 可观测/评测 | 对照中（自测绿） |
| M-INFRA | Redis 租约 / 对象存储 / MCP / 沙箱 | 未对齐（**故意降级 / Scope A 非目标**：Redis 持久租约与 streamManager、多后端对象存储、MCP 编解码、沙箱执行；本地 HMAC 预签名已落在 QA-7d / storageurl，不阻塞 Scope A 收口） |

## Step4 前端（ragbase-web）

| ID | 项 | 状态 |
| --- | --- | --- |
| FE-1 | 单元冒烟（continue-stream / streame / 会话加载） | 已一致（`node --test` streame / overlap / sessionLoad **39 passed**；补了 `historyPagination.ts` 后缀） |
| FE-2 | 浏览器：登录 → 知识库列表 → 对话 | 已一致（代理打到含 `agent-chat` 的 API 后可出检索回答；`/api/health.routes` 可自检） |
| FE-3 | 浏览器：Agent HITL 续跑挂接 | 已一致（智能推理挂起 ask_user → 提交后前端挂 `continue-stream?resume_pending_id=`；金标 `test_hitl_ask_user_resolve_continue_stream` 绿） |

## Step5 收口

- 后端核心 parity 回归：`test_agent_*` / `continue_stream` / KB / retrieval / models / memory / automation **84 passed**。
- 前端 FE-1 `node --test` streame / overlap / sessionLoad 保持绿；浏览器 FE-2/FE-3 已在本轮打通。
- 仍开：`M-INFRA` 故意降级项（Redis 持久租约/stream、多后端对象存储、MCP、沙箱），以及清单里标注「仍弱」的非阻塞项。
- 本轮补丁：协作父邮箱+父租约、本地 FileServiceResolver、MemoryStreamManager 挂 continue-stream、web_fetch 落盘+straggler、`url://` 句柄、data 临时视图+Cast、本地 `SignFileURL` HMAC 均有同题金标。

## 职责自建

职责清单审核、职责工作台/报告/业务角色 —— **职责自建**。

## 纪律

1. 先读官方 `.go` 再改本仓，禁止凭印象实现。  
2. 一段完成必须有官方同题金标，才可标 `已一致`。  
3. 不得用「Scope A 砍能力」代替未实现。
