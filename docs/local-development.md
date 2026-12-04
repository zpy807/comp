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

### 3.2 职责清单互核竖切（现状仍可用；口径以功能 PRD / 设计为准）

```powershell
python scripts/run_army_sample_slice.py
pytest -q
```

成功时打印 `pass_no_framework_slice: true`（脚本名沿用历史；产品上已不设「挂载对照框架」，规则按组织树归属配置，见 [duty-function-prd.md](./duty-function-prd.md)）。

## 4. 启动 API / 前端

```powershell
# 终端 1
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH="packages;."
# 先看 http://127.0.0.1:8000/api/health 里 routes.agent_chat 是否 true。
# 旧进程缺 agent-chat 时前端对话会 404，需结束旧进程或换端口重启。
uvicorn apps.api.main:app --host 127.0.0.1 --port 8000
# 换端口示例：
# uvicorn apps.api.main:app --host 127.0.0.1 --port 8001
# 前端：$env:VITE_DEV_PROXY_TARGET="http://127.0.0.1:8001"; npm run dev -- --host 127.0.0.1 --port 5174

# 终端 2：统一前台（WeKnora + 职责审核菜单，只起这一个）
cd apps\weknora-web
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

### 4.1 远程模型密钥（DeepSeek / SiliconFlow）

1. 复制 `.env.example` 为 `.env`，填入 `DEEPSEEK_API_KEY`、`SILICONFLOW_API_KEY`（`.env` 已在 `.gitignore`，不要提交）。
2. API 启动后执行：

```powershell
python scripts/configure_remote_models.py
```

会写入：对话用 DeepSeek；向量与重排用 SiliconFlow（`BAAI/bge-m3`、`BAAI/bge-reranker-v2-m3`），并设为空间默认模型。

- 统一前台：http://127.0.0.1:5173 （知识库/对话/智能体/设置 + 侧栏「职责审核」子菜单；代理默认打到 API；浏览器联调会软登录 `admin@local` / `admin`）
- 职责页源码仍在 `apps/web`，由 weknora-web 同源托管 `/duty.html`，**不必再单独起 5173/5174 两个前台**

## 5. Git 与 Project Context

- 重要文档变更：在本目录 `git commit` 并 `git push`。
- Cursor [Project Notes](cursor.agent://project/notes) / [Library](cursor.agent://project/context) 仍可协作；以 Git 为准。
