"""31 个内置厂商矩阵，对齐 Ragbase internal/models/providers。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ragbase.models.providers.catalog_loader import models_for_provider

# 类型缩写
_C = "KnowledgeQA"
_E = "Embedding"
_R = "Rerank"
_V = "VLLM"
_A = "ASR"


@dataclass
class ProviderDef:
    id: str
    display_name: str
    display_name_zh: str
    order: int
    model_types: list[str]
    default_base_urls: dict[str, str] = field(default_factory=dict)
    requires_auth: bool = True
    description: str = ""
    extra_fields: list[dict[str, Any]] = field(default_factory=list)
    models: list[dict[str, Any]] = field(default_factory=list)


def _p(
    pid: str,
    name: str,
    zh: str,
    order: int,
    types: list[str],
    urls: dict[str, str] | None = None,
    *,
    requires_auth: bool = True,
    description: str = "",
    extra_fields: list[dict[str, Any]] | None = None,
) -> ProviderDef:
    return ProviderDef(
        id=pid,
        display_name=name,
        display_name_zh=zh or name,
        order=order,
        model_types=list(types),
        default_base_urls=dict(urls or {}),
        requires_auth=requires_auth,
        description=description,
        extra_fields=list(extra_fields or []),
        # 优先走官方 models.generated.json；无文件时为空列表
        models=models_for_provider(pid),
    )


def _builtins() -> list[ProviderDef]:
    aliyun = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    return [
        _p(
            "generic",
            "Custom (OpenAI-compatible)",
            "自定义 (OpenAI兼容接口)",
            0,
            [_C, _E, _R, _V, _A],
            {},
            requires_auth=False,
            description="任意 OpenAI 兼容接口",
            extra_fields=[
                {
                    "key": "score_scale",
                    "label": "Rerank score scale",
                    "type": "select",
                    "required": False,
                    "model_types": [_R],
                    "options": [
                        {"label": "logit", "value": "logit"},
                        {"label": "probability", "value": "probability"},
                    ],
                }
            ],
        ),
        _p(
            "ragbasecloud",
            "Ragbase Cloud",
            "Ragbase 云服务",
            1,
            [_C, _E, _R, _V],
            {_C: "https://ragbase.weixin.qq.com", _E: "https://ragbase.weixin.qq.com", _R: "https://ragbase.weixin.qq.com", _V: "https://ragbase.weixin.qq.com"},
        ),
        _p(
            "aliyun",
            "Alibaba Cloud DashScope",
            "阿里云 DashScope",
            10,
            [_C, _E, _R, _V, _A],
            {
                _C: aliyun,
                _E: aliyun,
                _R: "https://dashscope.aliyuncs.com/api/v1/services/rerank/text-rerank/text-rerank",
                _V: aliyun,
                _A: aliyun,
            },
        ),
        _p(
            "zhipu",
            "Zhipu BigModel",
            "智谱 BigModel",
            11,
            [_C, _E, _R, _V, _A],
            {
                _C: "https://open.bigmodel.cn/api/paas/v4",
                _E: "https://open.bigmodel.cn/api/paas/v4",
                _R: "https://open.bigmodel.cn/api/paas/v4/rerank",
                _V: "https://open.bigmodel.cn/api/paas/v4",
                _A: "https://open.bigmodel.cn/api/paas/v4",
            },
        ),
        _p(
            "volcengine",
            "Volcengine Ark",
            "火山引擎 Volcengine",
            12,
            [_C, _E, _R, _V],
            {
                _C: "https://ark.cn-beijing.volces.com/api/v3",
                _E: "https://ark.cn-beijing.volces.com/api/v3/embeddings/multimodal",
                _R: "https://api-knowledgebase.mlp.cn-beijing.volces.com",
                _V: "https://ark.cn-beijing.volces.com/api/v3",
            },
        ),
        _p(
            "hunyuan",
            "Tencent Hunyuan",
            "腾讯混元 Hunyuan",
            13,
            [_C, _E],
            {
                _C: "https://api.hunyuan.cloud.tencent.com/v1",
                _E: "https://api.hunyuan.cloud.tencent.com/v1",
            },
        ),
        _p(
            "siliconflow",
            "SiliconFlow",
            "硅基流动 SiliconFlow",
            14,
            [_C, _E, _R, _V, _A],
            {
                _C: "https://api.siliconflow.cn/v1",
                _E: "https://api.siliconflow.cn/v1",
                _R: "https://api.siliconflow.cn/v1",
                _V: "https://api.siliconflow.cn/v1",
                _A: "https://api.siliconflow.cn/v1",
            },
        ),
        _p(
            "minimax",
            "MiniMax",
            "MiniMax",
            16,
            [_C, _A],
            {_C: "https://api.minimax.cn/v1", _A: "https://api.minimax.cn/v1"},
        ),
        _p(
            "moonshot",
            "Moonshot AI",
            "月之暗面 Moonshot",
            17,
            [_C, _V],
            {_C: "https://api.moonshot.ai/v1", _V: "https://api.moonshot.ai/v1"},
        ),
        _p(
            "mimo",
            "Xiaomi MiMo",
            "小米 MiMo",
            18,
            [_C, _A],
            {_C: "https://api.xiaomimimo.com/v1", _A: "https://api.xiaomimimo.com/v1"},
        ),
        _p(
            "modelscope",
            "ModelScope",
            "魔搭 ModelScope",
            19,
            [_C, _E, _V],
            {
                _C: "https://api-inference.modelscope.cn/v1",
                _E: "https://api-inference.modelscope.cn/v1",
                _V: "https://api-inference.modelscope.cn/v1",
            },
        ),
        _p(
            "qianfan",
            "Baidu Qianfan",
            "百度千帆 Baidu Cloud",
            20,
            [_C, _E, _R, _V],
            {
                _C: "https://qianfan.baidubce.com/v2",
                _E: "https://qianfan.baidubce.com/v2",
                _R: "https://qianfan.baidubce.com/v2",
                _V: "https://qianfan.baidubce.com/v2",
            },
        ),
        _p(
            "qiniu",
            "Qiniu Cloud",
            "七牛云 Qiniu",
            21,
            [_C],
            {_C: "https://api.qnaigc.com/v1"},
        ),
        _p(
            "longcat",
            "LongCat AI",
            "美团 LongCat",
            22,
            [_C],
            {_C: "https://api.longcat.chat/openai/v1"},
        ),
        _p(
            "lkeap",
            "Tencent Cloud LKEAP",
            "腾讯云 LKEAP",
            23,
            [_C, _R],
            {
                _C: "https://api.lkeap.cloud.tencent.com/v1",
                _R: "https://lkeap.tencentcloudapi.com",
            },
            extra_fields=[
                {
                    "key": "secret_key",
                    "label": "SecretKey",
                    "type": "password",
                    "required": False,
                    "secret": True,
                    "model_types": [_R],
                }
            ],
        ),
        _p(
            "deepseek",
            "DeepSeek",
            "DeepSeek",
            30,
            [_C],
            {_C: "https://api.deepseek.com/v1"},
        ),
        _p(
            "openai",
            "OpenAI",
            "OpenAI",
            30,
            [_C, _E, _V, _A],
            {
                _C: "https://api.openai.com/v1",
                _E: "https://api.openai.com/v1",
                _V: "https://api.openai.com/v1",
                _A: "https://api.openai.com/v1",
            },
        ),
        _p(
            "azure_openai",
            "Azure OpenAI",
            "Azure OpenAI",
            31,
            [_C, _E, _V],
            {
                _C: "https://{resource}.openai.azure.com",
                _E: "https://{resource}.openai.azure.com",
                _V: "https://{resource}.openai.azure.com",
            },
            extra_fields=[
                {
                    "key": "api_version",
                    "label": "API Version",
                    "type": "string",
                    "required": True,
                    "default": "2024-10-21",
                }
            ],
        ),
        _p(
            "anthropic",
            "Anthropic",
            "Anthropic",
            32,
            [_C],
            {_C: "https://api.anthropic.com/v1"},
        ),
        _p(
            "gemini",
            "Google Gemini",
            "Google Gemini",
            33,
            [_C, _E],
            {
                _C: "https://generativelanguage.googleapis.com/v1beta",
                _E: "https://generativelanguage.googleapis.com/v1beta",
            },
        ),
        _p(
            "openrouter",
            "OpenRouter",
            "OpenRouter",
            40,
            [_C, _E, _R, _V, _A],
            {
                _C: "https://openrouter.ai/api/v1",
                _E: "https://openrouter.ai/api/v1",
                _R: "https://openrouter.ai/api/v1",
                _V: "https://openrouter.ai/api/v1",
                _A: "https://openrouter.ai/api/v1",
            },
        ),
        _p(
            "litellm",
            "LiteLLM",
            "LiteLLM",
            41,
            [_C, _E, _R, _V, _A],
            {
                _C: "http://your_litellm_proxy/v1",
                _E: "http://your_litellm_proxy/v1",
                _R: "http://your_litellm_proxy",
                _V: "http://your_litellm_proxy/v1",
                _A: "http://your_litellm_proxy/v1",
            },
            requires_auth=False,
        ),
        _p(
            "requesty",
            "Requesty",
            "Requesty",
            42,
            [_C, _E, _V, _A],
            {
                _C: "https://router.requesty.ai/v1",
                _E: "https://router.requesty.ai/v1",
                _V: "https://router.requesty.ai/v1",
                _A: "https://router.requesty.ai/v1",
            },
        ),
        _p(
            "jina",
            "Jina AI",
            "Jina",
            50,
            [_E, _R],
            {_E: "https://api.jina.ai/v1", _R: "https://api.jina.ai/v1"},
        ),
        _p(
            "nvidia",
            "NVIDIA",
            "NVIDIA",
            51,
            [_C, _E, _R, _V],
            {
                _C: "https://integrate.api.nvidia.com/v1",
                _E: "https://integrate.api.nvidia.com/v1",
                _R: "https://ai.api.nvidia.com/v1/retrieval/nvidia/reranking",
                _V: "https://integrate.api.nvidia.com/v1",
            },
        ),
        _p(
            "novita",
            "Novita AI",
            "Novita AI",
            52,
            [_C, _E, _R, _V],
            {
                _C: "https://api.novita.ai/openai/v1",
                _E: "https://api.novita.ai/openai/v1",
                _R: "https://api.novita.ai/openai/v1",
                _V: "https://api.novita.ai/openai/v1",
            },
        ),
        _p(
            "runcrate",
            "Runcrate",
            "Runcrate",
            53,
            [_C, _E, _V],
            {
                _C: "https://api.runcrate.ai/v1",
                _E: "https://api.runcrate.ai/v1",
                _V: "https://api.runcrate.ai/v1",
            },
        ),
        _p(
            "pinecone",
            "Pinecone",
            "Pinecone",
            56,
            [_R],
            {_R: "https://api.pinecone.io"},
        ),
        _p(
            "cohere",
            "Cohere",
            "Cohere",
            57,
            [_R],
            {_R: "https://api.cohere.com/v2"},
        ),
        _p(
            "gpustack",
            "GPUStack",
            "GPUStack",
            60,
            [_C, _E, _R, _V, _A],
            {
                _C: "http://your_gpustack_server_url/v1",
                _E: "http://your_gpustack_server_url/v1",
                _R: "http://your_gpustack_server_url/v1",
                _V: "http://your_gpustack_server_url/v1",
                _A: "http://your_gpustack_server_url/v1",
            },
            requires_auth=False,
        ),
        _p(
            "huggingface_tei",
            "Hugging Face TEI",
            "Hugging Face TEI",
            61,
            [_R],
            {},
            requires_auth=False,
        ),
    ]


_CACHE: list[ProviderDef] | None = None


def builtins() -> list[ProviderDef]:
    global _CACHE
    if _CACHE is None:
        _CACHE = _builtins()
    return _CACHE


def _with_effective_models(p: ProviderDef) -> ProviderDef:
    """用生效目录（内置+部署+控制台覆盖）替换模型列表。"""
    try:
        from ragbase.services.model_catalog import ensure_effective_loaded, get_effective_models

        ensure_effective_loaded(None)
        models = get_effective_models(p.id)
        if models is None:
            return p
        return ProviderDef(
            id=p.id,
            display_name=p.display_name,
            display_name_zh=p.display_name_zh,
            order=p.order,
            model_types=list(p.model_types),
            default_base_urls=dict(p.default_base_urls),
            requires_auth=p.requires_auth,
            description=p.description,
            extra_fields=list(p.extra_fields),
            models=models,
        )
    except Exception:
        return p


def list_providers(model_type: str | None = None) -> list[ProviderDef]:
    rows = [_with_effective_models(p) for p in builtins()]
    mt = (model_type or "").strip()
    # 前端有时传 chat
    alias = {"chat": _C, "embedding": _E, "rerank": _R, "vllm": _V, "vlm": _V, "asr": _A}
    if mt.lower() in alias:
        mt = alias[mt.lower()]
    if mt:
        rows = [p for p in rows if mt in p.model_types]
    return sorted(rows, key=lambda p: (p.order, p.id))


def get_provider(provider_id: str) -> ProviderDef | None:
    pid = (provider_id or "").strip().lower()
    for p in builtins():
        if p.id == pid:
            return _with_effective_models(p)
    return None


def all_secret_extra_keys() -> set[str]:
    keys: set[str] = set()
    for p in builtins():
        for f in p.extra_fields:
            if f.get("secret") or f.get("type") == "password":
                keys.add(str(f["key"]))
    return keys


def provider_to_dict(p: ProviderDef, *, locale: str = "zh-CN") -> dict[str, Any]:
    name = p.display_name_zh if locale.startswith("zh") else p.display_name
    return {
        "id": p.id,
        "name": name,
        "display_name": name,
        "description": p.description,
        "order": p.order,
        "requires_auth": p.requires_auth,
        "model_types": list(p.model_types),
        "default_base_urls": dict(p.default_base_urls),
        "default_base_url": next(iter(p.default_base_urls.values()), ""),
        "extra_fields": list(p.extra_fields),
        "models": list(p.models),
    }
