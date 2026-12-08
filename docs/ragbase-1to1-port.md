# Ragbase → Python 1:1 复刻对照

对照源码：`D:\project\Ragbase`。官方文档：

- [文档解析服务 docreader](https://ragbase.weixin.qq.com/docs/03-features/03-document-parsing)
- [知识库与知识管理](https://ragbase.weixin.qq.com/docs/03-features/02-knowledge-base)
- [模型管理](https://ragbase.weixin.qq.com/docs/03-features/06-models)

实现包：`packages/ragbase/`。

> **复刻标准（用户口径）**：除职责审核外，本仓功能与代码逻辑必须与 `D:\project\Ragbase` **完全一致**。  
> **整仓进度与状态**以 [ragbase-parity-checklist.md](./ragbase-parity-checklist.md) 为准。本页表格里旧的「对齐 / 对齐精简版」**不能**当作已完成；须按清单重验后改为「已一致」。

## 复查结论（2026-12-01）

| 判断 | 说明 |
| --- | --- |
| docreader Python 本体 | **已对齐** |
| 远程引擎主路径 | **已对齐** |
| 入库出处定位 / 图片解析 | **已对齐** |
| 知识库与知识管理（本页） | **已对齐**：配置、入库、过滤、文件夹、标签、分块门禁、活动流、复制/移动预检、画廊、批量下载、spans、巡检、预览安全、配额、FAQ 条目、检索开关 |
| 自适应分块（chunker） | **已对齐**：见下方「分块机制」 |
| 检索引擎（postgres 默认 + 融合） | **已对齐**：见下方「检索引擎与向量存储」；外部引擎为真实适配器（SDK+环境变量门禁） |
| 模型管理 + 所需配置 | **已对齐**：见下方「模型管理与配置」；厂商目录 31 家齐全，模型条目为常用子集 |
| 音频 ASR | **未齐**（文档解析侧；模型侧 ASR 连接测试/桩已有） |
| 组织共享完整 RBAC | 进程内简化（Viewer 入口有软兼容，不做完整组织授权图） |
| gRPC sidecar | **有意不做** |

## 知识库能力对照

| 能力 | 位置 | 状态 |
| --- | --- | --- |
| KB 类型与配置（分块/索引/VLM/ASR/自动标签/画像/FAQ/Wiki） | `knowledge_base.py` + PUT | 对齐 |
| 文件/URL/手工入库 + 上传标签/process_config 覆盖 | `knowledge.py` + Form 字段 | 对齐 |
| 列表过滤全参数 | `KnowledgeListFilter` | 对齐 |
| 文件夹树/重命名合并/归类 | `folder.py` | 对齐 |
| 标签 CRUD + 多标签整体替换 + OR 过滤 | `tag.py` | 对齐 |
| 分块编辑：text/image_ocr/image_caption、空内容拒绝、20万字节、乐观锁 409、禁增图片、删图停用子块、OCR 回写 image_info | `chunk.py` | 对齐 |
| 预览/下载：MIME、nosniff、attachment、路径校验、体量限制 | `preview_security.py` | 对齐 |
| 活动流（JWT；API Key 403） | `kb_activity.py` | 对齐 |
| 复制预检 / duplicate / 移动门禁 SharesStoreWith | `knowledge_base.py` | 对齐 |
| 画廊 / gallery-config / 批量 ZIP | `knowledge.py` | 对齐 |
| spans + TASK_STALLED 巡检 | spans + `HousekeepStalled` | 对齐 |
| 租户存储配额（默认 10GB，超限拒绝，删除回收） | `quota.py` | 对齐 |
| HybridSearch 尊重 indexing_strategy / 图片向量开关 | `retriever.py` | 对齐 |
| FAQ 库条目 CRUD / 标签 / 检索（负例降权） | `faq.py` + FAQ 路由 | 对齐 |
| 检索引擎分层（Registry / Composite / 融合） | `packages/ragbase/retrieve/` | 对齐（见下） |

## 检索引擎与向量存储

对照源码：`Ragbase/internal/application/service/retriever/` + `knowledgebase_search_fusion.go`；文档：[检索引擎与向量存储](https://ragbase.weixin.qq.com/docs/03-features/05-retrieval-engines)。

| 能力 | 位置 | 状态 |
| --- | --- | --- |
| 类型常量 / RetrieveParams / RetrievalConfig（rrfK=60, vw=0.7, kw=0.3） | `retrieve/types.py` | 对齐 |
| Repository 包装 KVHybrid → Composite → Registry（env + storeID + rehydrate） | `kv_hybrid` / `composite` / `registry` | 对齐 |
| 加权 RRF + 单路去重/BM25 缩放 | `retrieve/fusion.py` | 与 Go 公式一致 |
| EngineAwareNormalizer（向量 clamp01） | `retrieve/normalizer.py` | 对齐 |
| CreateRetrieveEngineForKB（未绑定走 RETRIEVE_DRIVER，绑定走 store） | `retrieve/factory.py` | 对齐 |
| 适配器层（postgres/sqlite/ES/Qdrant/Milvus/…） | `retrieve/engines/` | 真实实现；缺 SDK/环境变量时 `ConfigError`，不注册假 stub |
| 本地/测试：memory=分块表引擎；sqlite=lite 表 + 可回退分块表 | `engines/chunk_backed.py` / `engines/sqlite.py` | 可用 |
| `ragbase_vector_stores` + `/api/v1/vector-stores` CRUD；`/vector-stores/types` 列能力矩阵 | `store/db.py` + `v1_routes` | 对齐 |
| 租户 `/tenants/kv/retrieval-config`；`/system/retrieve-engines` 列已注册引擎 + `available_types` | soft_compat + v1 | 对齐 |
| HybridSearch 调度（store 分组 → 按库拆 FAQ/文档向量与关键词 → 归一化 → 融合） | `services/retriever.py` | 对齐 |
| ProcessKnowledge / DeleteKnowledge 同步 BatchSave / DeleteBy* | `retrieve/indexing.py` | 对齐 |
| 绑定 store 按需重建（冷却 30s + 代际防覆盖） | `registry.GetOrLoadByStoreID` | 对齐（无 singleflight 库时串行） |

环境变量：`RETRIEVE_DRIVER` **默认 `postgres`**（与 Ragbase 官方一致）。本地/单测用 `memory` 或 `sqlite`。外部 ES / Qdrant / Milvus / OpenSearch / Weaviate 等通过可选 extras 安装 SDK，并用 `ELASTICSEARCH_*` / `QDRANT_*` / `MILVUS_*` 等环境变量装配；`/vector-stores/types` 仍列出完整能力矩阵，但注册表只挂能真正构造的驱动。

## 分块机制

对照源码：`Ragbase/internal/infrastructure/chunker/`；文档：[分块机制](https://ragbase.weixin.qq.com/docs/03-features/04-chunking)。

| 能力 | 位置 | 状态 |
| --- | --- | --- |
| 策略链 auto/heading/heuristic/legacy + Validator 回退 | `packages/ragbase/chunker/strategy.py` | 对齐 |
| 文档画像 ProfileDocument / SelectStrategy | `chunker/profiler.py` | 对齐 |
| 标题分块 + 面包屑 ContextHeader + coalesceTinyChunks | `chunker/heading_*.py` | 对齐 |
| 启发式边界 + 保护区丢弃 + overlap 对齐 | `chunker/heuristic_splitter.py` | 对齐 |
| Legacy SplitText（包装 docreader TextSplitter） | `chunker/splitter.py` | 对齐 |
| 父子分块 / DeriveParentChildConfigs / merge breadcrumbs | `chunker/strategy.py` | 对齐 |
| TokenLimit → CharsForTokenLimit(0.9) 钳制 | `chunker/tokens.py` + `ensure_defaults` | 对齐 |
| `context_header` 落库 + EmbeddingContent | `store/db.py` + `types.Chunk` | 对齐 |
| ProcessKnowledge 按 enable_parent_child 分流 | `services/knowledge.py` | 对齐 |
| POST `/api/v1/chunker/preview`（64k / 500 块上限） | `api/knowledge_mgmt_routes.py` | 对齐 |

默认值：`chunk_size=512`、`chunk_overlap=80`、分隔符 `["\\n\\n","\\n","。"]`。父子默认父 4096 / 子 384，子重叠 = 子大小/5。父块类型 `parent_text` 只写库不向量；子块 `text` 带 `parent_chunk_id` 与 `context_header`。

## 模型管理与配置

对照源码：`Ragbase/internal/{types,handler,application/service}/model*`、`internal/models/{providers,catalog,runtime,*}`、`config/builtin_models.yaml.example`；文档：[模型管理](https://ragbase.weixin.qq.com/docs/03-features/06-models)。

| 能力 | 位置 | 状态 |
| --- | --- | --- |
| `ragbase_models` 表 + 参数 JSON / 软删 / is_default / is_builtin / managed_by | `store/db.py` `RagbaseModel` | 对齐 |
| 凭据 AES-GCM（`SYSTEM_AES_KEY`）或 base64 标记；列表/详情脱敏 | `models/crypto.py` + `models/dto.py` | 对齐 |
| 31 厂商矩阵 + 官方完整模型目录 | `models/providers/` + `models/data/models.generated.json` | 对齐（自 Ragbase 拷贝） |
| CRUD / copy / credentials / debug | `services/model.py` + `api/model_routes.py` | 对齐 |
| `GET/POST /models/catalog/resolve`、`/models/ragbasecloud/status` | `model_routes.py` | 对齐（云状态为未配置桩） |
| 删除护栏 `ModelUsageDetails`（KB 列+JSON / Agent / LTM） | `ModelService.DeleteModel`，错误码 2300 | 对齐 |
| 初始化探测 remote/embedding/rerank/asr/multimodal + Ollama 异步下载 | `/initialization/*` + `ollama_client.py` | 对齐 |
| 空间默认模型 `GET/PUT /tenants/kv/default-settings` | `model_routes` + `ragbase_tenant_kv` | 对齐（落库） |
| 长期记忆配置 `GET/PUT /tenants/kv/memory-config` | `model_routes` + `ragbase_tenant_kv` | 对齐（落库） |
| 系统管理台 catalog overlay（preview/publish/baseline 409） | `services/model_catalog.py` + `ragbase_model_catalog_configs` | 对齐 |
| 本地 CreateModel/CopyModel → `downloading` 后台 pull | `ModelService` + Ollama `/api/pull` | 对齐 |
| `builtin_models.yaml` UPSERT + yaml 托管漂移软删 | `config/builtin_models.py` | 对齐 |
| 应用配置 loader（并发/Ollama/AES/YAML 路径） | `config/loader.py` | 对齐 |
| 配置样例（builtin_models / config / models.json） | `config/*.example` | 自 Ragbase 拷贝 |
| compat JSON 未知键拒绝；base_url 仅 http(s) | `models/compat.py` / `ssrf.py` | 对齐（内网放行私网） |
| 运行时 Chat/Embed/Rerank/VLM/ASR；本地三种子 | `models/runtime/` | 对齐 |
| KB 校验 embedding/summary；检索/入库优先远程 Embed | `knowledge_base.py` / `model_embed.py` | 对齐 |
| 空库种子 `local-summary` / `local-embedding` / `local-rerank` | `ModelService.EnsureSeedBuiltins` | 测试友好 |
| 自定义智能体落库 `ragbase_agents`（删除护栏可扫） | `page_flow_routes` + `store/db.py` | 对齐 |

## Agent 引擎（Enterprise Scope A）

对照源码：`Ragbase/internal/agent/`、`types/custom_agent.go`、`config/builtin_agents.yaml`、`config/agent_type_presets.yaml`；文档：[Agent 引擎](https://ragbase.weixin.qq.com/docs/03-features/07-agent)。前端契约：`apps/ragbase-web/src/api/agent` + `useChatStreamHandler` SSE。

| 能力 | 位置 | 状态 |
| --- | --- | --- |
| `CustomAgentConfig` / EnsureDefaults / allowed_tools null vs [] | `agent/types.py` | 对齐 |
| 内置智能体 YAML（quick-answer / smart-reasoning） | `agent/data/builtin_agents.yaml` | Scope A 子集 |
| 类型预设 YAML | `agent/data/agent_type_presets.yaml` | 对齐 |
| CRUD + copy + placeholders + tools + type-presets | `services/custom_agent.py` + `api/agent_routes.py` | 对齐 |
| ReAct 引擎（think/act/observe）+ SSE | `agent/engine.py` + `agent/events.py` | 对齐精简版 |
| 快速问答流水线（无假工具时间线） | `agent/quick_answer.py` | 对齐 |
| 工具：search_knowledge / read_document / list_documents / search_conversations / ask_user | `agent/tools/` | 对齐 |
| HITL：read_only / confirm / auto_write + prompts / tool-approvals + 真续跑 | `agent/hitl.py` + `checkpoint.py` + `resume_scheduler.py` + routes | 对齐 |
| 续跑流 `GET /sessions/continue-stream/{session_id}` | `page_flow_routes.py` + `continue_stream_coalesce.py` + `storageurl/` + `stream/` | 对照中（message_id + resume 409 + 首段增量帧聚合已对齐；`resource_urls` + 本地 FileServiceResolver 有同题金标；进程内 MemoryStreamManager 已挂 continue-stream（队列双写 + GetEvents offset 轮询）有同题金标；本地 HMAC `SignFileURL` 有同题金标；Redis 持久回放 / 多后端签名仍弱） |
| 联网 `web_search` / `web_fetch`（DDG 或 `WEB_SEARCH_PROVIDER_URL`） | `agent/tools/web.py` | 对照中（web_fetch 已对齐 items 1~8 / offset·limit / 重复跳过 / 未知句柄拒绝；页面落盘 `full_output_path` + 缓存 8 条驱逐 + 批量 straggler 预算有同题金标；web_search 注册 `url://N`、web_fetch 解析有同题金标；provider 全文拉取仍弱） |
| Wiki 全量（见下方「Wiki」专节） | `services/wiki.py` + `wiki/` + `api/wiki_routes.py` + `tools/wiki_tools.py` | 对齐 |
| 图谱 Neo4j/Memory + graph-search + 抽取 + Agent 工具 | `packages/ragbase/graph/` + `tools/graph_tools.py` + `api/graph_routes.py` | 对齐 |
| 数据分析 `data_schema` / `data_analysis`（SELECT） | `tools/data_tools.py` | 对照中（已对齐仅 SELECT / 禁 CTE / 禁危险读文件函数 / 仅 dataset 表；物理表 + 临时视图 `dataset` + Cast 白名单有同题金标；完整 PG AST 解析器仍弱） |
| 协作 `spawn_agent` / `list_agents` / `wait_agent` 等 | `agent/collaboration/` | 对照中（任务名正则 / 消息 16KB / 16 实例 / 3 并发排队 / timeout_ms / followup 8 轮已对齐；父邮箱 Events + wait flags + Poll + 子→/root；父租约 AcquireParent/CheckParent/过期接管/End 有同题金标；持久 Store 恢复与子 Run 租约仍弱） |
| `ragbase_agents` 增 description/avatar/created_by | `store/db.py` | 对齐 |
| 删除模型仍扫描 agent `model_id` / `rerank_model_id` 等 | `services/model.py` | 对齐 |

## Wiki

对照源码：`Ragbase/internal/handler/wiki_page.go`、`application/service/wiki_page.go`、`wiki_ingest*.go`、`types/wiki_page.go`、`agent/prompts_wiki.go`；文档：[Wiki 知识库](https://ragbase.weixin.qq.com/docs/03-features/14-wiki)。前端契约：`apps/ragbase-web/src/api/wiki/index.ts`（singular `/api/v1/knowledgebase/{kb_id}/wiki/...`）。

| 能力 | 位置 | 状态 |
| --- | --- | --- |
| 表：`RagbaseWikiPage/Folder/Revision/Issue/PendingOp` + SQLite 补列 | `store/db.py` | 对齐 |
| 页面 CRUD / 乐观锁 409 / slug 自动生成 | `services/wiki.py` | 对齐 |
| 目录 List/Create/Update/Delete/MovePage | `services/wiki.py` | 对齐 |
| 修订快照（软 50 / 硬 200）+ Revert | `services/wiki.py` | 对齐 |
| Search / Stats / Index `{intro,groups}` / Graph overview\|ego | `services/wiki.py` | 对齐 |
| RebuildLinks + rename/delete 反向链接联动 | `services/wiki.py` + `wiki/links.py` | 对齐 |
| Lint / AutoFix（死链、孤儿页、空内容、失效引用） | `wiki/lint.py` + routes | 对齐 |
| Issues Flag/List/UpdateStatus | `services/wiki.py` | 对齐 |
| HTTP 全路由（singular prefix） | `api/wiki_routes.py` | 对齐 |
| 入库 Pass0→写页→finalize；`should_run_wiki`；recover | `wiki/ingest.py` + `wiki/prompts.py` | Scope A 同步版对齐 |
| 删知识/删库清 Wiki | `knowledge.py` / `knowledge_base.py` | 对齐 |
| Agent 工具优先 slug，兼容 title/page_id | `agent/tools/wiki_tools.py` | 对齐 |
| 专项测试 | `tests/test_wiki_parity.py` | 对齐 |

## 知识图谱

对照源码：`Ragbase/internal/application/repository/retriever/neo4j/`、`service/extract.go`、`service/graph_search.go`、`agent/tools/query_knowledge_graph.go`；文档：[知识图谱](https://ragbase.weixin.qq.com/docs/03-features/09-knowledge-graph)。

| 能力 | 位置 | 状态 |
| --- | --- | --- |
| 类型 / 公共查询上限 / Normalize | `graph/types.py` | 对齐 |
| `NEO4J_ENABLE` + `graph_database_engine` | `graph/config.py` + `soft_compat_routes` | 对齐 |
| RetrieveGraphRepository + 测试注入 | `graph/repository.py` | 对齐 |
| Memory 后端（SearchNode 种子/行上限、CONTAINS、排序） | `graph/memory.py` | 对齐 |
| Neo4j APOC 写入 / 删除 / SearchNode / SearchGraph | `graph/neo4j_repo.py` | 对齐 |
| 客户端选择（neo4j / memory / null） | `graph/client.py` | 对齐 |
| selectGraphChunks + ParseGraph + ExtractChunk | `graph/extract.py` | 对齐 |
| 公共 graph-search 出处校验 / 截断 | `graph/search_service.py` + `api/graph_routes.py` | 对齐 |
| 查询实体抽取 / SearchNode 增强 | `graph/graphrag.py` + `HybridSearchService._merge_graph_hits` | 对齐 |
| KB 双开关 + legacy sync + capabilities.graph | `graph/kb_flags.py` + KB `to_dict` | 对齐 |
| 入库后抽取、删知识/删库清图 | `services/knowledge.py` / `knowledge_base.py` | 对齐 |
| 初始化 fabri-tag / fabri-text / text-relation | `api/model_routes.py` | 对齐 |
| Agent `query_knowledge_graph` + seed → Memory | `agent/tools/graph_tools.py` | 对齐 |
| 专项测试 | `tests/test_graph_parity.py` | 对齐 |

### 有意不做 / Scope A stub（配置或调用即 `ConfigError`，不装成功）

- MCP（`mcp_selection_mode` / `discover_mcp_tools` / `call_mcp_tool`）
- 沙箱与技能脚本（`sandbox_config_id` / `shell_exec` / `*_sandbox_file` / skills）
- 本地浏览器 / 安全表单
- IM / Embed / Shares：返回空列表或 404 能力关闭

## 评测 / Evaluation

对照源码：`Ragbase/internal/application/service/evaluation.go`、`metric_hook.go`、`metric/*`、`dataset.go`、`handler/evaluation.go`、`types/evaluation.go`；文档：[评估能力](https://ragbase.weixin.qq.com/docs/03-features/15-evaluation)。

前端契约：暂无独立页面；API Key 能力位 `run_evaluations` 已在网页端配置，后端需接受；薄客户端见 `apps/ragbase-web/src/api/evaluation/index.ts`。

| 能力 | 位置 | 状态 |
| --- | --- | --- |
| `run_evaluations` 能力位 | `types/models.py` API_KEY_CAPABILITIES | 对齐 |
| 类型 / JSON（含 EvaluationStatue 拼写） | `evaluation/types.py` | 对齐 |
| Precision/Recall/NDCG/MRR/MAP/BLEU/ROUGE | `evaluation/metric/` | 对齐 |
| HookMetric 12 项 + Avg + 双向 contains | `evaluation/hook.py` | 对齐 |
| Parquet/JSON 样例加载 → QAPair | `evaluation/dataset.py` + `dataset/samples/` | 对齐 |
| 内存任务表 + 后台线程 + 临时 KB | `evaluation/service.py` | 对齐 |
| `CreateKnowledgeFromPassage(Sync)` | `services/knowledge.py` | 对齐 |
| POST/GET `/api/v1/evaluation` | `api/evaluation_routes.py` | 对齐 |
| 网页端 API 客户端 | `apps/ragbase-web/src/api/evaluation/index.ts` | 对齐 |
| 专项测试 | `tests/test_evaluation_parity.py` | 对齐 |

说明：任务结果只在内存；`dataset_id` 只进任务 ID，数据始终读 `dataset/samples/`（或 `RAGBASE_DATASET_DIR` / 包内 JSON 回退）。

## 验证

```powershell
pytest -q tests/test_docreader_phase1.py tests/test_docreader_phase234.py tests/test_docreader_ingest.py tests/test_docreader_feature_matrix.py tests/test_ragbase_v1_compat.py tests/test_knowledge_base_parity.py tests/test_chunker_parity.py tests/test_retrieval_parity.py tests/test_models_parity.py tests/test_agent_parity.py tests/test_agent_advanced_parity.py tests/test_graph_parity.py tests/test_wiki_parity.py tests/test_evaluation_parity.py
```

当前：分块专项见 `tests/test_chunker_parity.py`；检索专项见 `tests/test_retrieval_parity.py`；模型专项见 `tests/test_models_parity.py`；Agent 专项见 `tests/test_agent_parity.py` / `tests/test_agent_advanced_parity.py`；图谱专项见 `tests/test_graph_parity.py`；Wiki 专项见 `tests/test_wiki_parity.py`；评估专项见 `tests/test_evaluation_parity.py`。
