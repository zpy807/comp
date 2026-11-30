# WeKnora → Python 1:1 复刻对照

对照源码：`D:\project\WeKnora`。实现包：`packages/weknora/`。HTTP 前缀：`/api/v1`。

## 已复刻（契约对齐）

对照摸底见会话内子代理报告（模块图 / docreader）。

| WeKnora | Python |
| --- | --- |
| `internal/types/knowledgebase.go` | `weknora/types/models.py` · `KnowledgeBase` |
| `internal/types/knowledge.go` | `Knowledge` + `ParseStatus` |
| `internal/types/chunk.go` | `Chunk` / `ChunkRevision` |
| `internal/types/tenant_api_key.go` | `TenantAPIKey` + capabilities |
| `internal/types/search.go` · `SearchParams`/`SearchResult` | 同名 dataclass + `match_type` |
| `docreader/parser/registry.py` | `weknora/docreader/parser/registry.py` |
| `docreader/parser/base_parser.py` | 同路径 |
| `docreader/parser/parser.py` | `Parser.parse_file` + OLE 探测 |
| `POST/GET /knowledge-bases` | `/api/v1/knowledge-bases` |
| `.../knowledge/file` | 上传并解析 |
| `.../hybrid-search` | BM25+向量 RRF |
| `POST /knowledge-search` | `/api/v1/knowledge-search` |
| `POST /knowledge-chat` | `/api/v1/knowledge-chat`（extractive 闭环） |
| `/chunks/{knowledge_id}` 等 | 列表/更新/revisions/revert |
| `/tenant-api-keys` | 创建/列表/吊销 |
| `GET /agents/tools` 默认工具 | `search_knowledge` / `read_document` / `list_documents` / `ask_user` |
| Agent HITL | `/api/v1/agent/actions` |

## 有意不做 / 尚未 1:1

- IM、BrowserSkill、技能市场、沙箱、MCP 全量、Wiki 图谱全链路、FAQ 全量导入 UI
- Go 中间件整套 RBAC（当前为简化 Bearer + API Key capabilities）
- 真实云端向量库 / 商用嵌入模型（本地 bag embedding 占位，接口字段已对齐）

## 验证

```powershell
pytest -q tests/test_weknora_v1_compat.py
```
