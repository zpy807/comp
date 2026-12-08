"""对齐 Go langfuse.Config + LoadConfigFromEnv。"""

from __future__ import annotations

import os
from dataclasses import dataclass, field


def _parse_bool(v: str) -> bool:
    return v.strip().lower() in ("1", "true", "t", "yes", "y", "on")


def _first_non_empty(*values: str) -> str:
    for v in values:
        s = (v or "").strip()
        if s:
            return s
    return ""


@dataclass
class Config:
    enabled: bool = False
    host: str = "https://cloud.langfuse.com"
    public_key: str = ""
    secret_key: str = ""
    flush_at: int = 15
    flush_interval: float = 3.0  # seconds
    queue_size: int = 2048
    request_timeout: float = 10.0
    release: str = ""
    environment: str = ""
    sample_rate: float = 1.0
    debug: bool = False

    def Validate(self) -> None:
        if not self.enabled:
            return
        if not (self.host or "").strip():
            raise ValueError("langfuse: host is required when enabled")
        if not self.public_key or not self.secret_key:
            raise ValueError("langfuse: public_key and secret_key are required when enabled")


def load_config_from_env() -> Config:
    cfg = Config(
        host=_first_non_empty(os.getenv("LANGFUSE_HOST") or "", "https://cloud.langfuse.com"),
        public_key=(os.getenv("LANGFUSE_PUBLIC_KEY") or "").strip(),
        secret_key=(os.getenv("LANGFUSE_SECRET_KEY") or "").strip(),
        release=(os.getenv("LANGFUSE_RELEASE") or "").strip(),
        environment=(os.getenv("LANGFUSE_ENVIRONMENT") or "").strip(),
    )
    enabled_raw = (os.getenv("LANGFUSE_ENABLED") or "").strip()
    if enabled_raw:
        cfg.enabled = _parse_bool(enabled_raw)
    elif cfg.public_key and cfg.secret_key:
        cfg.enabled = True

    if v := (os.getenv("LANGFUSE_FLUSH_AT") or "").strip():
        try:
            n = int(v)
            if n > 0:
                cfg.flush_at = n
        except ValueError:
            pass
    if v := (os.getenv("LANGFUSE_FLUSH_INTERVAL") or "").strip():
        try:
            if v.endswith("s") or v.endswith("m"):
                # simple duration: Ns or Nm
                unit = v[-1]
                num = float(v[:-1])
                cfg.flush_interval = num * (60 if unit == "m" else 1)
            else:
                n = float(v)
                if n > 0:
                    cfg.flush_interval = n
        except ValueError:
            pass
    if v := (os.getenv("LANGFUSE_QUEUE_SIZE") or "").strip():
        try:
            n = int(v)
            if n > 0:
                cfg.queue_size = n
        except ValueError:
            pass
    if v := (os.getenv("LANGFUSE_REQUEST_TIMEOUT") or "").strip():
        try:
            n = float(v.rstrip("s"))
            if n > 0:
                cfg.request_timeout = n
        except ValueError:
            pass
    if v := (os.getenv("LANGFUSE_SAMPLE_RATE") or "").strip():
        try:
            f = float(v)
            if 0 <= f <= 1:
                cfg.sample_rate = f or 1.0
        except ValueError:
            pass
    if v := (os.getenv("LANGFUSE_DEBUG") or "").strip():
        cfg.debug = _parse_bool(v)
    if cfg.sample_rate == 0:
        cfg.sample_rate = 1.0
    return cfg


# 别名，贴近 Go
LoadConfigFromEnv = load_config_from_env
