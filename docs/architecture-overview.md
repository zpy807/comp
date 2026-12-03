# 职责审核平台：架构总览（推荐落地形态）

> 配套：[功能 PRD](./duty-function-prd.md)、[设计说明](./duty-function-design.md)、[文档索引](./duty-list-review-prd.md)、[平台能力地图](./platform-capability-map.md)。  
> 本文写工程形态默认；**组件品牌仍可替换**，适配器边界不要推倒。

---

## 1. 背景与目标

要把内网平台底座 + 职责清单审核竖切尽快跑通，同时满足已拍板约束：

- 组织结构用**树**维护；上传必选树上节点；规则带适用层级 / 部门。  
- **不设批次对象**；联审由审核员勾选材料发起。  
- 材料互核 + 结构硬规则是主裁判；可选「工作覆盖检查规则」增强遗漏发现。  
- 知识库在联审时**补证据**，不当主裁判。  
- 完全内网；机器不定权；结果仅内部使用。

**目标**：最少集成面，可演示、可验收、可回放；避免微服务拼盘，也不把 WeKnora 当整站壳。

---

## 2. 总推荐（已拍板默认）

选 **模块化单体（Modular Monolith）+ 可替换适配器**。

| 决策 | 选择 | 原因（白话） |
| --- | --- | --- |
| 组建方式 | 自建平台骨架，知识/解析/向量用开源拼装 | 审核引擎、组织树、工作台是核心；WeKnora 只覆盖知识层 |
| 部署形态 | **一个后端进程 + 一个前端**，模块按目录切开 | 内网交付、联调、审计最省事 |
| 知识层 | **Python 完整实现范围 A**（知识库全套/权限/解析/检索/Agent 确认）；可另加外部适配器，但默认不是薄壳 | 先知识底座再挂审核；不 fork Go 主仓 |
| 图谱 | 首期不做独立图库；用关系表表达部门—事项—角色 | 竖切不靠图库也能审 |
| Agent | **固定流水线 + 工具注册表 + 置信度升级人工** | 多策略兜底，不做重型自主规划 |
| 模型 | 通用内网文本模型 + 规则/检索；微调占位 | 先把拆条、证据、规则跑稳 |

**首期不做**：微服务拆分、权责/SoD 中台采购、纯大模型一次读完下结论、把 WeKnora 当产品壳、编制表业务规则。

---

## 3. 逻辑架构

```mermaid
flowchart TB
  subgraph L6 [治理层]
    Workbench[审核工作台]
    Report[报告中心]
    Eval[金标评测]
    AuditLog[权限审计]
  end
  subgraph L5 [业务应用]
    DutyApp[职责清单审核]
    RuleMaint[审核规则维护]
    StaffingLater[编制表预留位]
  end
  subgraph L4 [智能编排]
    Pipeline[审核流水线编排]
    Rules[结构硬规则与覆盖规则]
    Embed[近义向量]
    LLM[内网大模型适配器]
  end
  subgraph L3 [知识层]
    KB[知识库搭建]
    RAG[检索补证据]
  end
  subgraph L2 [主数据]
    Org[组织场景与组织树]
    Materials[材料档案与版本]
  end
  subgraph L1 [接入解析]
    Ingest[多格式接入]
    Parse[拆条与溯源]
  end
  Workbench --> DutyApp
  DutyApp --> Pipeline
  Pipeline --> Rules
  Pipeline --> RAG
  Pipeline --> Embed
  Pipeline --> LLM
  RuleMaint --> Rules
  RAG --> KB
  DutyApp --> Org
  DutyApp --> Materials
  Ingest --> Parse
  Parse --> Materials
```

### 审核当场取数（必须硬编码进流水线）

1. **主裁判**：勾选材料上的职责条目互核 + 结构硬规则（按材料归属加载匹配规则）  
2. **可选增强**：工作覆盖检查规则（若该层级/部门已配置）  
3. **补证据**：按需查知识库 / 历史案例；检索结果不得直接当互核结论  
4. **人确认**后才进内部审核意见  

---

## 4. 技术底座（默认选型，可换实现）

| 层 | 默认 | 说明 |
| --- | --- | --- |
| 后端 | Python + FastAPI | 解析、规则、向量、模型编排同一语言 |
| 前端 | React（Vite） / 或现有 weknora-web 壳按模块接入 | 组织树、材料、联审、工作台、报告 |
| 系统库 | SQLite（本地竖切）→ PostgreSQL（内网部署） | SQLAlchemy 统一访问 |
| 向量 | 先可关；需要时 pgvector / 适配器 | 首期互核竖切可不启向量 |
| 文件 | 本地磁盘适配器 | 以后换内网对象存储 |
| 解析 | Word/PDF/PPT/CSV 适配器 | OCR/版面可装 |
| 规则 | `review_rules` 表（可自 YAML 导入） | 每条必须有适用层级 / 部门 |
| 编排 | 显式状态机 | 预检→解析→联审→近义→知识补证→模型难例→工作台 |

### 适配器边界（换件不推倒）

`OrgStore`、`Parser`、`VectorIndex`、`KnowledgeStore`、`LlmClient`、`RulePack`、`FileStore`

---

## 5. 核心数据对象

与 [duty-function-design.md](./duty-function-design.md) 对齐：

- `OrgScene`：组织场景（陆军/大学…）  
- `OrgNode`：组织树节点（`parent_id`）  
- `ReviewRule`：审核规则（含 coverage 类）  
- `Material` / `MaterialVersion`：上传文件与版本（**无 batch_id**）  
- `DutyItem`：拆条后的「谁管什么」+ 原文出处  
- `AuditReview`：一次勾选材料的联审  
- `Finding`：问题组 + 证据链 + 置信度 + 所用规则  
- `KnowledgeBase` / `Chunk` / …：知识库全套  
- `User` / `RoleBinding` / `ApiKey`：权限  

编制表：只预留材料类型 / 扩展字段位，首期不做业务规则。

---

## 6. 仓库模块布局

```
apps/web/                 # 职责审核前端壳
apps/weknora-web/         # 知识层前端（WeKnora 契约）
apps/api/                 # FastAPI 单体入口（含 duty_routes）
packages/org/             # 场景与组织树
packages/ingest/          # 解析注册表
packages/weknora/         # 知识层 Python 1:1
packages/duty_engine/     # 互核与规则命中
packages/orchestrator/    # 审核流水线
packages/report/          # 报告
packages/eval/            # 金标评测
rules/                    # 可导入的规则 YAML（可选）
scripts/                  # 样例与验收脚本
```

知识底座能力清单见 [knowledge-platform-python.md](./knowledge-platform-python.md)。  
职责表结构与接口见 [duty-function-design.md](./duty-function-design.md)。

---

## 7. 交付顺序

1. 知识底座（WeKnora 范围 A）可演示  
2. 组织树 + 材料上传归属 + 预检解析  
3. 审核规则 + 勾选联审 + 工作台  
4. 报告定稿与金标回归  
5. 编制表扩展位（不做业务）  

细节与验收以功能 PRD 为准。
