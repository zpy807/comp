from __future__ import annotations

import os
import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages"))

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
from weknora.api.knowledge_mgmt_routes import mount_knowledge_mgmt  # noqa: E402
from weknora.api.model_routes import mount_model_routes  # noqa: E402
from weknora.api.page_flow_routes import mount_page_flow  # noqa: E402
from weknora.api.soft_compat_routes import mount_soft_compat  # noqa: E402
from weknora.api.v1_routes import mount_weknora_v1  # noqa: E402
from weknora.store.db import make_weknora_session_factory  # noqa: E402

DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_URL = os.getenv("DUTY_DB_URL", f"sqlite:///{(DATA_DIR / 'duty_platform.db').as_posix()}")
SessionLocal = make_session_factory(DB_URL)
WekSessionLocal = make_weknora_session_factory(DB_URL)
FRAMEWORK_CONFIG = ROOT / "rules" / "framework_config.yaml"


def _active_rule_pack() -> Path:
    with SessionLocal() as session:
        return RulePackGov(session, ROOT / "rules").active_path()


RULE_PACK = _active_rule_pack()

app = FastAPI(title="职责审核平台 API", version="0.5.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
mount_kb_routes(app, SessionLocal, DATA_DIR)
mount_platform_routes(app, SessionLocal, ROOT, FRAMEWORK_CONFIG)
mount_duty_routes(app, SessionLocal, DATA_DIR, RULE_PACK, ROOT)
mount_soft_compat(app)
mount_page_flow(app, WekSessionLocal, DATA_DIR)
mount_weknora_v1(app, WekSessionLocal, DATA_DIR)
mount_model_routes(app, WekSessionLocal, DATA_DIR)
mount_knowledge_mgmt(app, WekSessionLocal, DATA_DIR)


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "db": DB_URL,
        "version": "0.5.0",
        "rule_pack": str(RULE_PACK.name),
    }
