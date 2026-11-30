# 职责审核平台：架构总览（推荐落地形态）

> 配套：[职责清单智能审核需求说明](./duty-list-review-prd.md)、[平台能力地图](./platform-capability-map.md)、[对照框架](./duty-standard-framework.md)。  
> 本文把「最快可落地」的工程形态写死成推荐默认；**组件品牌仍可替换**，适配器边界不要推倒。

---

## 1. 背景与目标

要把内网平台底座 + 职责清单审核竖切尽快跑通，同时满足已拍板约束：

- 没有对照框架也能靠各部门清单互核工作；
- 有框架时只读**已生效版本**做覆盖增强；
- 知识库在联审时**补证据**，不当主裁判；维护时反哺框架建议，人确认再生效；
- 完全内网；机器不定权；结果仅内部使用。

**目标**：最少集成面，可演示、可验收、可回放；避免微服务拼盘，也不把 WeKnora 当整站壳。

---

## 2. 总推荐（已拍板默认）

选 **方向 A 的收敛版：模块化单体（Modular Monolith）+ 可替换适配器**。

| 决策 | 选择 | 原因（白话） |
| --- | --- | --- |
| 组建方式 | 自建平台骨架，知识/解析/向量用开源拼装 | 审核引擎、主数据、工作台是核心；WeKnora 只覆盖知识层 |
| 部署形态 | **一个后端进程 + 一个前端**，模块按目录切开 | 内网交付、联调、审计最省事 |
| 知识层 | **Python 完整实现范围 A**（WeKnora 相关可吸收能力重写：知识库全套/权限/解析/检索/Agent 确认）；可另加外部 WeKnora 适配器，但默认不是薄壳 | 先知识底座再挂审核；不 fork Go 主仓 |
| 图谱 | 首期不做独立图库；用关系表表达部门—事项—角色 | 竖切不靠图库也能审 |
| Agent | **固定流水线 + 工具注册表 + 置信度升级人工** | 多策略兜底，不做重型自主规划 |
| 模型 | 通用内网文本模型 + 规则/检索；微调占位 | 先把拆条、证据、规则跑稳 |

**首期不做**：微服务拆分、权责/SoD 中台采购、纯大模型一次读完下结论、把 WeKnora 当产品壳。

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
    FrameworkMaint[框架维护待审]
    StaffingLater[编制表预留位]
  end
  subgraph L4 [智能编排]
    Pipeline[审核流水线编排]
    Rules[结构硬规则包]
    Embed[近义向量]
    LLM[内网大模型适配器]
  end
  subgraph L3 [知识层]
    KB[薄知识库搭建]
    RAG[检索补证据]
  end
  subgraph L2 [主数据]
    Org[组织场景与部门名录]
    Framework[对照框架版本可选挂载]
    Materials[材料档案与版本]
  end
  subgraph L1 [接入解析]
    Ingest[多格式接入]
    Parse[表格拆条与溯源]
  end
  Workbench --> DutyApp
  DutyApp --> Pipeline
  Pipeline --> Rules
  Pipeline --> Framework
  Pipeline --> RAG
  Pipeline --> Embed
  Pipeline --> LLM
  FrameworkMaint --> Framework
  KB --> FrameworkMaint
  RAG --> KB
  DutyApp --> Org
  DutyApp --> Materials
  Ingest --> Parse
  Parse --> Materials
```

### 审核当场取数（必须硬编码进流水线）

1. **主裁判**：本批次职责条目互核 + 结构硬规则（不依赖框架）
2. **增强尺子**：若场景挂了框架，只读已生效框架版本
3. **补证据**：按需查知识库 / 历史案例；检索结果不得直接当互核结论
4. **人确认**后才进内部审核意见

---

## 4. 技术底座（默认选型，可换实现）

| 层 | 默认 | 说明 |
| --- | --- | --- |
| 后端 | Python + FastAPI | 解析、规则、向量、模型编排同一语言 |
| 前端 | React（Vite） | 平台级侧栏：知识 / 解析入库 / 审核 / 报告 / 名录 / 权限 |
| 系统库 | SQLite（本地竖切）→ PostgreSQL（内网部署） | SQLAlchemy 统一访问；生产切 Postgres + pgvector |
| 向量 | 先可关；需要时 pgvector / 适配器 | 首期互核竖切可不启向量 |
| 文件 | 本地磁盘适配器 | 以后换内网对象存储 |
| 解析 | CSV/结构化优先；Word/PDF/PPT 适配器 | OCR/版面可装 |
| 规则包 | `rules/` 下版本化 YAML + 库内生效版本号 | 与框架版本同一治理思路 |
| 编排 | 显式状态机 | 预检→解析→对齐名录→互核→可选框架→近义→知识补证→模型难例→工作台 |

### 适配器边界（换件不推倒）

`OrgStore`、`Parser`、`VectorIndex`、`KnowledgeStore`、`LlmClient`、`FrameworkStore`、`RulePack`、`FileStore`

---

## 5. 核心数据对象

- `OrgScene`：组织场景（陆军/大学…）
- `Department`：部门名录 + 别名
- `Material` / `MaterialVersion`：上传文件与版本
- `DutyItem`：拆条后的「谁管什么」+ 原文出处
- `FrameworkVersion`：可选；未挂载时流水线跳过格子检查
- `Finding`：问题组 + 证据链 + 置信度 + 所用策略
- `ReviewTask` / `HumanDecision`：人审与改判
- `KnowledgeBase` / `Folder` / `Document` / `Chunk` / `ChunkVersion` / `IndexJob`：知识库全套
- `User` / `RoleBinding` / `ApiKey` / `PendingAction`：权限与确认门闩
- `FrameworkChangeProposal`：知识库反哺的框架变更建议
- `AuditEvent`：谁、何时、哪版规则/框架/模型

编制表：只预留 `MaterialType` / 扩展字段位，首期不做业务规则。

---

## 6. 仓库模块布局

```
apps/web/                 # 前端平台壳（先知识/权限，再审核）
apps/api/                 # FastAPI 单体入口
packages/auth/            # 角色权限审计 API Key
packages/org/             # 场景与名录
packages/ingest/          # 解析注册表 + 职责 CSV
packages/knowledge/       # 知识库全套（非薄壳）
packages/retrieve/        # 混合检索 + 引用
packages/agent_core/      # 工具编排 + 写操作确认
packages/duty_engine/     # 互核（阶段2挂底座）
packages/framework/       # 可选框架版本与覆盖检查
packages/orchestrator/    # 审核流水线
packages/review/          # 工作台与人审
packages/report/          # 报告
packages/eval/            # 金标评测
rules/                    # 版本化规则包
scripts/                  # 样例与验收脚本
```

知识底座能力清单见 [knowledge-platform-python.md](./knowledge-platform-python.md)。  
WeKnora 本地源码与迁移对照见 [weknora-migration-map.md](./weknora-migration-map.md)（路径 `D:\project\WeKnora`）。

---

## 7. 交付顺序（已调整）

**阶段 1 — 知识底座（优先）**：auth → knowledge 全套 → ingest 解析注册表 → retrieve → agent_core 确认门闩 → 前端知识/权限页 → 样例入库验收。  

**阶段 2 — 挂审核**：组织名录与知识库共用场景；无框架互核竖切接 retrieve 仅补证据；报告/工作台复用 auth。  

陆军样例仍作验收材料，见 [samples/army-military-region/](./samples/army-military-region/)。  


并行后置：独立图库、多媒体模型、重型工作流、微调、编制表 UI。

---

## 8. 风险与刻意不做

- 不做「审核时从知识库现挖尺子」
- 不做「无框架就不能启动」
- 不做首期微服务 / 多套账号拼盘
- 图谱、WeKnora、微调均为可替换增强，不挡竖切

---

## 9. 文档信息

| 项 | 内容 |
| --- | --- |
| 状态 | 推荐默认形态（品牌可换） |
| 与 PRD | 对齐第 4.5、6、7 节；第 7.6 节指向本文 |
| 通编时点 | 2026-11-30 |
