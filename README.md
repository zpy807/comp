# comp

comp 是一个围绕“职责清单智能审核”建设的项目文档仓库，当前主要沉淀需求说明、能力框架、样例材料和本地协作说明。

## 主要文档

- 职责功能 PRD：[`docs/duty-function-prd.md`](docs/duty-function-prd.md)
- 职责设计说明：[`docs/duty-function-design.md`](docs/duty-function-design.md)
- 职责文档索引：[`docs/duty-list-review-prd.md`](docs/duty-list-review-prd.md)
- 架构总览：[`docs/architecture-overview.md`](docs/architecture-overview.md)
- 知识底座（Python 范围 A）：[`docs/knowledge-platform-python.md`](docs/knowledge-platform-python.md)
- 本地开发说明：[`docs/local-development.md`](docs/local-development.md)
- 项目偏好说明：[`PROJECT-preferences.md`](PROJECT-preferences.md)

## 应用骨架（模块化单体）

- 后端：`apps/api`（FastAPI）
- 统一前台：`apps/weknora-web`（照抄 WeKnora 官方 Vue；职责审核为侧栏菜单+子菜单，同源挂 `apps/web` 职责页）
- 职责页源码：`apps/web`（React，由 weknora-web 同源托管，日常不必单独起）
- 知识底座：`packages/auth` / `knowledge` / `retrieve` / `agent_core` / `ingest`
- 审核竖切：`packages/duty_engine` 等（阶段 2 挂底座）
- 规则包：`rules/`
- 验收：`scripts/run_knowledge_base_acceptance.py`（优先）、`scripts/run_army_sample_slice.py`

顺序：**先知识底座，再挂职责审核**。见 `docs/local-development.md`。

## 本地目录

- Windows 本地目录：`D:\project\comp`

## 仓库地址

- GitHub：https://github.com/zpy807/comp
