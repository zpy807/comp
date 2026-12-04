# -*- coding: utf-8 -*-
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
    line = line.strip()
    if not line or line.startswith("#") or "=" not in line:
        continue
    k, _, v = line.partition("=")
    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

os.environ["DUTY_LLM_ENABLED"] = "1"
os.environ["DUTY_AUDIT_AGENT_MODE"] = "agent"

from duty_engine.remote_llm import get_duty_chat_client, message_content, resolve_runtime_config

cfg = resolve_runtime_config()
print("cfg", bool(cfg), getattr(cfg, "model_name", None), getattr(cfg, "base_url", None))
client = get_duty_chat_client()
print("client", type(client).__name__)
resp = client.chat([{"role": "user", "content": "只回复：ok"}], max_tokens=16, temperature=0)
print("content", message_content(resp)[:100])
