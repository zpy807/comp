# Python 知识底座（范围 A：Ragbase 相关能力重写）

> 配套：[architecture-overview.md](./architecture-overview.md)、[ragbase-capability-absorb.md](./ragbase-capability-absorb.md)、[ragbase-migration-map.md](./ragbase-migration-map.md)。  
> **已拍板**：不是薄知识库；用 Python 完整实现范围 A 能力；**先知识底座，再挂职责审核**。不 fork Ragbase Go 主仓。  
> 本地对照源码：`D:\project\Ragbase`。

---

## 1. 范围 A（必须齐）

| 模块 | 能力 |
| --- | --- |
| auth | 用户、四类角色、RBAC、审计、范围 API Key |
| ingest | 解析器注册表、多格式入库、进度与失败重试；OCR 可增强 |
| knowledge | 建库、分区/标签、导入、切分、索引、片段编辑/diff/回滚、库权限、评测钩子 |
| retrieve | 关键词+向量混合检索、简单重排、引用点回 |
| agent_core | 工具注册、建库质检/检索编排、写操作须人确认 |
| adapters | 模型/向量/文件可替换；默认零外网 |

**不做**：公网搜索、IM 全家桶、公网技能市场、浏览器操控、独立图库（先关系表）、整站 Ragbase 壳。

---

## 2. 模块与包

```
packages/auth/
packages/knowledge/
packages/retrieve/
packages/agent_core/
packages/ingest/          # 解析注册表 + 既有职责 CSV
```

组织场景 `OrgScene` 与知识库共用；联审时 retrieve 只补证据。

---

## 3. API 草图（阶段 1）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/auth/login` | 占位登录，返回角色 |
| GET | `/api/auth/me` | 当前用户 |
| POST | `/api/auth/api-keys` | 创建范围密钥 |
| GET/POST | `/api/kb` | 知识库列表/创建 |
| POST | `/api/kb/{id}/folders` | 分区 |
| POST | `/api/kb/{id}/documents` | 导入文档 |
| POST | `/api/kb/{id}/documents/{doc_id}/process` | 切分+索引 |
| GET/PATCH | `/api/kb/{id}/chunks/{chunk_id}` | 读/改片段（改走确认） |
| POST | `/api/kb/{id}/chunks/{chunk_id}/rollback` | 回滚版本 |
| POST | `/api/retrieve/search` | 混合检索+引用 |
| POST | `/api/agent/actions` | 提出写操作 |
| POST | `/api/agent/actions/{id}/confirm` | 人确认生效 |
| GET | `/api/audit/events` | 审计 |

---

## 4. 验收（阶段 1）

1. 陆军样例文本/CSV 入库 → 切分索引完成。  
2. 检索命中并能点回 document/chunk。  
3. 改片段产生版本，可 diff、可回滚。  
4. 无权限角色被拒绝；操作进审计。  
5. 写操作未经确认不落库。

阶段 2 再把 `duty_engine` 挂上 retrieve（仅补证据）。
