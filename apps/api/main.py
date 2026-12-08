from __future__ import annotations

import os
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))


def _load_dotenv(path: Path) -> None:
    """读仓库根目录 .env（已 gitignore），不覆盖已有环境变量。"""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


_load_dotenv(ROOT / ".env")

try:
    from apps.api.duty_routes import mount_duty_routes  # noqa: E402
    from apps.api.kb_routes import mount_kb_routes  # noqa: E402
    from apps.api.platform_routes import mount_platform_routes  # noqa: E402
except ImportError:  # uvicorn 以 apps.api.main 加载时
    from duty_routes import mount_duty_routes  # noqa: E402
    from kb_routes import mount_kb_routes  # noqa: E402
    from platform_routes import mount_platform_routes  # noqa: E402
from common.models import make_session_factory  # noqa: E402
from rules_gov.service import RulePackGov  # noqa: E402
from ragbase.api.knowledge_mgmt_routes import mount_knowledge_mgmt  # noqa: E402
from ragbase.api.model_routes import mount_model_routes  # noqa: E402
from ragbase.api.chat_experience_routes import mount_chat_experience_routes  # noqa: E402
from ragbase.api.automation_routes import mount_automation_routes  # noqa: E402
from ragbase.api.memory_routes import mount_memory_routes  # noqa: E402
from ragbase.api.observability_routes import mount_observability_routes  # noqa: E402
from ragbase.api.page_flow_routes import mount_page_flow  # noqa: E402
from ragbase.api.organization_routes import mount_organization_routes  # noqa: E402
from ragbase.api.soft_compat_routes import mount_soft_compat  # noqa: E402
from ragbase.api.v1_routes import mount_ragbase_v1  # noqa: E402
from ragbase.logger.llm_logger import configure_llm_debug_log  # noqa: E402
from ragbase.middleware.auth_public_ratelimit import PublicAuthRateLimitMiddleware  # noqa: E402
from ragbase.middleware.request_logger import RequestIDMiddleware  # noqa: E402
from ragbase.runtime.server import MarkServerStarted  # noqa: E402
from ragbase.runtime.startup import print_startup_env_banner  # noqa: E402
from ragbase.services.audit_log import AuditLogService  # noqa: E402
from ragbase.services.audit_log_retention import AuditLogRetentionRunner  # noqa: E402
from ragbase.store.db import make_ragbase_session_factory  # noqa: E402
from ragbase.tracing.langfuse import Init as InitLangfuse  # noqa: E402
from ragbase.tracing.langfuse.middleware import FastAPIMiddleware as LangfuseMiddleware  # noqa: E402

DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_URL = os.getenv("DUTY_DB_URL", f"sqlite:///{(DATA_DIR / 'duty_platform.db').as_posix()}")
# 本地 SQLite 时默认走内存/分块检索，避免误用未配置的 postgres 检索引擎
if DB_URL.startswith("sqlite") and not os.getenv("RETRIEVE_DRIVER"):
    os.environ["RETRIEVE_DRIVER"] = "memory"
    os.environ.setdefault("RAGBASE_RETRIEVE_DEV_FALLBACK", "1")
SessionLocal = make_session_factory(DB_URL)
RagbaseSessionLocal = make_ragbase_session_factory(DB_URL)
FRAMEWORK_CONFIG = ROOT / "rules" / "framework_config.yaml"


def _active_rule_pack() -> Path:
    with SessionLocal() as session:
        return RulePackGov(session, ROOT / "rules").active_path()


RULE_PACK = _active_rule_pack()

# 可观测性启动：环境横幅、LLM 调试落盘、Langfuse（无密钥则 no-op）
print_startup_env_banner()
configure_llm_debug_log()
InitLangfuse()
MarkServerStarted()


def _purge_audit_older_than(days: int) -> int:
    with RagbaseSessionLocal() as session:
        n = AuditLogService(session).PurgeOlderThanDays(days)
        session.commit()
        return n


_audit_retention = AuditLogRetentionRunner(_purge_audit_older_than)
_audit_retention.Start()

app = FastAPI(title="职责审核平台 API", version="0.5.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
# 后添加的中间件更靠外；RequestID 应包住业务
app.add_middleware(LangfuseMiddleware)
app.add_middleware(PublicAuthRateLimitMiddleware)
app.add_middleware(RequestIDMiddleware)

mount_kb_routes(app, SessionLocal, DATA_DIR)
mount_platform_routes(app, SessionLocal, ROOT, FRAMEWORK_CONFIG)
mount_duty_routes(app, SessionLocal, DATA_DIR, RULE_PACK, ROOT)
mount_soft_compat(app)
mount_organization_routes(app, RagbaseSessionLocal)
mount_page_flow(app, RagbaseSessionLocal, DATA_DIR)
mount_chat_experience_routes(app, RagbaseSessionLocal, DATA_DIR)
mount_memory_routes(app, RagbaseSessionLocal)
mount_automation_routes(app, RagbaseSessionLocal)
mount_ragbase_v1(app, RagbaseSessionLocal, DATA_DIR)
mount_model_routes(app, RagbaseSessionLocal, DATA_DIR)
mount_knowledge_mgmt(app, RagbaseSessionLocal, DATA_DIR)
mount_observability_routes(app, RagbaseSessionLocal)


@app.get("/api/health")
def health():
    # 关键页面对话依赖这些路由；旧进程若缺 agent-chat 会 404。
    # FastAPI 把 include_router 收成 _IncludedRouter，顶层 app.routes 扫不到 path，
    # 用 openapi 展开后的 paths 判断是否挂上。
    try:
        route_paths = set((app.openapi() or {}).get("paths") or {})
    except Exception:
        route_paths = set()
    critical = {
        "agent_chat": "/api/v1/agent-chat/{session_id}" in route_paths,
        "knowledge_chat": "/api/v1/knowledge-chat/{session_id}" in route_paths,
        "continue_stream": "/api/v1/sessions/continue-stream/{session_id}" in route_paths,
    }
    return {
        "ok": True,
        "status": "ok",
        "db": DB_URL,
        "version": "0.5.0",
        "rule_pack": str(RULE_PACK.name),
        "routes": critical,
    }
