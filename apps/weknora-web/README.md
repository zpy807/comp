# WeKnora Web（官方 Vue 前端）

从 WeKnora 官方 `frontend` 完整复用，对接本仓 Python 后台。职责审核相关页面在 `apps/web`，不混在这里。

## 联调

1. 后端（仓库根目录）：

```bash
$env:PYTHONPATH="packages;."
.\.venv\Scripts\python.exe -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8000
```

2. 本目录：

```bash
npm install
npm run dev
```

默认代理到 `http://127.0.0.1:8000`。可用环境变量覆盖：

```bash
$env:VITE_DEV_PROXY_TARGET="http://127.0.0.1:8000"
```

3. 浏览器打开 Vite 地址（默认 `http://127.0.0.1:5173`）。无桌面壳时会走 `admin@local` / `admin` 软登录。

## 说明

- 侧栏含：新对话、知识库、产物、智能体、自动化、工具箱、组织、设置等（与官方一致）。
- 职责审核 / 金标评测等平台能力请用 `apps/web`。
