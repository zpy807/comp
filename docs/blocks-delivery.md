# 分块交付进度（Ragbase 能力 Python 加厚）

对照源码：`D:\project\Ragbase`。验收标准：**能当真知识底座用**（不是接口骨架）。

| 块 | 内容 | 状态 | 主要位置 |
| --- | --- | --- | --- |
| A | 知识库产品页 + 文档状态机 + 片段版本 | 可用 | `apps/web` · `packages/knowledge` |
| B | 解析流水线 + 任务进度 | 可用 | `packages/pipeline` · 解析任务页 |
| C | 混合检索 + 引用问答 | 可用 | `packages/retrieve` · `packages/rag` |
| D | Agent 工具 + HITL | 可用 | `packages/agent_core` |
| E | 工作空间 / 库绑定 / 设置审计 | 可用 | `packages/auth` · 设置页 |
| 后 | 职责互核挂底座 | 未做 | 阶段 2 |

## 本地验证

```powershell
cd D:\project\comp
.\.venv\Scripts\Activate.ps1
pytest -q tests/test_thicken_blocks_a_to_e.py
uvicorn apps.api.main:app --app-dir . --reload --port 8000
cd apps\web; npm run dev
```

浏览器：http://127.0.0.1:5173
