# WeKnora Web（复用前端）

从 WeKnora 官方前端拷贝，侧栏只保留：新对话、知识库、智能体、设置。

## 联调

1. 后端：`uvicorn apps.api.main:app --app-dir . --host 127.0.0.1 --port 8001`
2. 本目录：`npm install` 后 `npm run dev`（默认代理到 `127.0.0.1:8001`）
3. 浏览器打开 Vite 地址；无桌面壳时会自动用 `admin@local` / `admin` 登录
