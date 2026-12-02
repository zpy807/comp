# 整仓对拍清单（可勾选）

> **验收标准（必须执行）**：本项目**除职责审核外**，所有功能与代码逻辑必须与 `D:\project\WeKnora` **完全一致**（同阶段、同分支、同默认值、同错误与兜底）。  
> **禁止**再用「差不多」「精简版」「自测绿了」冒充完成。  
> 对照：[weknora-1to1-port.md](./weknora-1to1-port.md)。该页旧「对齐/精简版」作废，以本清单重验。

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
| QA-4 | Fallback fixed/model | 对照中（fixed/model + 取消不写兜底已有；model 兜底仍同步执行，缺 modelcontext 编码） |
| QA-5 | IntoChat / SummaryConfig / NoMatchPrefix | 对照中（不再拼 no_match_prefix；仍缺 ValidateInput / attachContextImages / persistRenderedContent） |
| QA-6 | references 在 answer 前发出 | 对照中（顺序对齐；进度仍偏批量吐出） |
| QA-7 | LOAD_HISTORY | 已一致（UploadOnlyQuestion / caption / 附件 BuildPrompt；有同题自测） |
| QA-7b | MEMORY_RECALL | 对照中（插件主路径有；Recall 层 agent/scope/追踪仍弱） |
| QA-7c | QUERY_UNDERSTAND | 已一致（BEGIN 历史模板 / 本轮附件 / asker_background / 双层 intent / caption 回写；有同题自测） |
| QA-7d | WEB_FETCH / DATA_ANALYSIS | 对照中（SSRF + url/link/id；FileStore 读表；无官方 provider fetch 注册表 / 完整 storageResolver） |
| QA-8 | conversation 默认值 + `applyAgentOverrides` + 入口 | 对照中（入口组装 + tag 硬失败 + 共享 tag 收紧已有；Redis 沙箱租约仍仅 busy gate） |

## 其余模块（一律未对齐，直至官方对拍完成）

知识库、分块、检索引擎、模型、Agent、Wiki、图谱、评测、认证、自动化、记忆、可观测、docreader、ASR、IM、MCP、沙箱 —— 状态均为 **未对齐**。

## 职责自建

职责清单审核、职责工作台/报告/业务角色 —— **职责自建**。

## 纪律

1. 先读官方 `.go` 再改本仓，禁止凭印象实现。  
2. 一段完成必须有官方同题金标，才可标 `已一致`。  
3. 不得用「Scope A 砍能力」代替未实现。
