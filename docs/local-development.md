# 本地开发（Windows）

**目录：** `D:\project\comp`  
**仓库：** https://github.com/zpy807/comp  
**架构：** 见 [architecture-overview.md](./architecture-overview.md)  
**WeKnora 对照源码：** `D:\project\WeKnora`（迁移对照见 [weknora-migration-map.md](./weknora-migration-map.md)）

## 1. 克隆

```powershell
mkdir D:\project\comp -Force
cd D:\project
git clone https://github.com/zpy807/comp.git comp
cd D:\project\comp
```

## 2. 本地 Cursor Agent Worker

```powershell
cursor agent login
cursor agent worker start
```

在 Project **comp** 中，后续任务选择在该 **本地 worker** 执行（与 checkout 同机）。

## 3. Python 环境

```powershell
cd D:\project\comp
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

### 3.1 阶段 1：知识底座验收（优先）

```powershell
python scripts/run_knowledge_base_acceptance.py
pytest -q tests/test_knowledge_platform.py
```

成功时打印 `pass_knowledge_base_phase1: true`。能力说明见 [knowledge-platform-python.md](./knowledge-platform-python.md)。

### 3.2 无框架互核竖切（阶段 2 挂接前仍可用）

```powershell
python scripts/run_army_sample_slice.py
pytest -q
```

成功时打印 `pass_no_framework_slice: true`。无对照框架时金标 **F02** 允许未命中。

## 4. 启动 API / 前端

```powershell
# 终端 1
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH="packages;."
uvicorn apps.api.main:app --host 127.0.0.1 --port 8000

# 终端 2：WeKnora 官方 Vue 前台（知识库/对话/智能体/自动化等）
cd apps\weknora-web
npm install
npm run dev -- --host 127.0.0.1 --port 5174

# 终端 3（可选）：职责审核 / 金标评测等平台页
cd apps\web
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

- WeKnora 前台：http://127.0.0.1:5174 （代理默认打到 `8000`；浏览器联调会软登录 `admin@local` / `admin`）
- 职责审核前台：http://127.0.0.1:5173 ；身份可用 `Bearer admin|approver|reviewer|submitter`

## 5. Git 与 Project Context

- 重要文档变更：在本目录 `git commit` 并 `git push`。
- Cursor [Project Notes](cursor.agent://project/notes) / [Library](cursor.agent://project/context) 仍可协作；以 Git 为准。
