"""语音识别：OpenAI transcriptions 路径或本地桩。"""

from __future__ import annotations

from typing import Any

from weknora.models.runtime.config import RuntimeConfig


class ASRClient:
    def __init__(self, cfg: RuntimeConfig):
        self.cfg = cfg

    def transcribe(self, *, filename: str = "audio.wav", content_type: str = "audio/wav") -> dict[str, Any]:
        _ = content_type
        if self.cfg.source == "local" or not self.cfg.base_url:
            return {"text": f"[local-asr] transcribed {filename}"}
        # 真实上传留给联调；连接测试只校验配置完整性
        return {
            "ok": True,
            "preview": {
                "url": f"{self.cfg.base_url.rstrip('/')}/audio/transcriptions",
                "model": self.cfg.model_name,
                "filename": filename,
            },
        }
