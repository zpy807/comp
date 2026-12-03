# WeKnora Web（统一前台）

从 `D:\project\WeKnora\frontend` 照抄的知识层前台，并在同一端口挂上职责审核。

- 知识库 / 对话 / 智能体 / 设置：官方 Vue 页面
- 职责审核：侧栏一个菜单，子菜单进各子页（同源 `/duty.html`，源码在 `apps/web`）

**只起这一个前台**，默认 `http://127.0.0.1:5173`，不要再单独起 `apps/web`。

## 联调

1. 后端（仓库根目录）：

```bash
$env:PYTHONPATH="packages;."
.\.venv\Scripts\python.exe -m uvicorn apps.api.main:app --host 127.0.0.1 --port 8001
```

2. 本目录：

```bash
npm install
npm run dev -- --host 127.0.0.1 --port 5173
```

默认代理到 `http://127.0.0.1:8001`。可用：

```bash
$env:VITE_DEV_PROXY_TARGET="http://127.0.0.1:8001"
```

浏览器打开 `http://127.0.0.1:5173`，侧栏点「职责审核」及其子菜单即可。
