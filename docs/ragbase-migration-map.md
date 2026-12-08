# Ragbase → 本仓库迁移对照（范围 A）

> 本地源码目录：`D:\project\Ragbase`（GitHub: [Tencent/Ragbase](https://github.com/Tencent/Ragbase)）  
> 策略：**能力形态迁移 + Python 重写**；不整文件抄 Go 业务代码；不 fork 当产品壳。  
> 顺序：先知识底座，再挂职责审核。

---

## 1. 本地源码怎么来的

- 目标路径：`D:\project\Ragbase`
- 因直连 GitHub `git clone` 过慢，已用镜像 zip 展开；`origin` 指向 `https://github.com/Tencent/Ragbase.git`
- 需要完整历史时可在该目录执行：`git fetch --unshallow`（网络允许时）或重新浅克隆

---

## 2. 范围 A 模块对照

| 本仓库包 | Ragbase 主要参考路径 | 迁移方式 |
| --- | --- | --- |
| `packages/ingest` | `docreader/parser/*`（BaseParser、Registry、docx/pdf/pptx…） | **Python 直接对齐接口**；引擎注册表 + 多格式解析 |
| `packages/knowledge` | `internal/types/knowledgebase.go`、`knowledge.go`；`application/service` 知识相关 | **按字段/状态机重写**（document/faq/case；切分/索引/版本） |
| `packages/auth` | `internal/types/tenant_api_key.go`、`principal.go`；`handler/audit_log.go`；`application/access` | **精简重写**：业务四角色 + 范围 API Key + 审计（不做 SaaS 多租户全套） |
| `packages/retrieve` | Go 检索/重排（`internal/reranking`、retrieve 相关 service） | **Python 重写**混合检索+引用；重排先简单融合分 |
| `packages/agent_core` | `internal/application/service/agent_*.go`；执行前确认思想 | **重写**工具注册 + 写操作确认门闩 |
| `packages/common/adapters` | 存储/模型可替换、出站约束 | 适配器位保留；默认零外网 |
| 前端知识页 | `frontend/` 知识库管理观感 | **自建简页**，不搬 Vue 整站 |

**明确不迁**：`im/`、公网 search、browserskill、公网 MCP 市场、云托管渠道。

---

## 3. 类型映射（白话）

| Ragbase | 本仓库 |
| --- | --- |
| Tenant / Workspace | `OrgScene`（组织场景） |
| KnowledgeBase.type = document/faq/wiki | `kb_type` = document/faq/case（wiki→案例/口径库） |
| TenantAPIKey + Capabilities | `ApiKey.scopes`（kb:read/write、agent:confirm…） |
| CreatorID + KB RBAC | `RoleBinding` + 业务角色 |
| docreader Document.content | 解析结果纯文本/markdown，再本地切分入库 |
| Chunk 版本治理 | `KbChunk` + `KbChunkVersion` |

---

## 4. 迁移进度

| 项 | 状态 |
| --- | --- |
| 拉取本地 Ragbase | 已完成 → `D:\project\Ragbase` |
| 解析 BaseParser + 引擎注册表 | **可用** · `packages/ingest/registry.py` |
| 知识库产品页 + 文档状态机 + 片段版本 | **可用** · 加厚块 A；另见 `/api/v1` 1:1 层 |
| 异步解析流水线 + 任务进度 | **可用** · 加厚块 B · `packages/pipeline` |
| 混合检索 BM25+向量 RRF + 引用问答 | **可用** · 加厚块 C；**1:1** `ragbase.services.retriever` |
| Agent 工具 + HITL 待确认 | **可用** · 加厚块 D；**1:1** `/api/v1/agent/actions` |
| 工作空间观感 + 库绑定 + 设置页 | **可用** · 加厚块 E；**1:1** `tenant-api-keys` |
| Ragbase `/api/v1` 契约复刻包 | **可用** · `packages/ragbase/` · 见 [ragbase-1to1-port.md](./ragbase-1to1-port.md) |
| 职责互核挂底座 | 阶段 2（`KnowledgeStoreAdapter` 已预留） |

> 口径：在块 C 完成前曾只是骨架；当前文档以「可用 / 骨架」区分，**不再宣称整站 Ragbase 功能对等**（IM/技能市场/公网渠道仍不做）。

---

## 5. 许可提醒

参考接口与能力清单进行**自行实现**；不要大段粘贴 Ragbase 源码进本仓库。若引入其 Apache/第三方文件，须保留许可证声明。
