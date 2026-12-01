"""厂商模型目录子集：覆盖测试与常用厂商关键模型。"""

from __future__ import annotations

from typing import Any

# 每条：id(=远端模型名), name, type, context_window?, dimension?, api?, reasoning?, input?
CATALOG_BY_PROVIDER: dict[str, list[dict[str, Any]]] = {
    "generic": [
        {
            "id": "tencent/WeMM-Embedding-2B",
            "name": "tencent/WeMM-Embedding-2B",
            "type": "Embedding",
            "dimension": 2048,
            "input": ["text", "image"],
            "api": "openai-embeddings",
        },
        {
            "id": "qwen3-vl-embedding",
            "name": "Qwen3-VL-Embedding",
            "type": "Embedding",
            "input": ["text", "image"],
            "api": "openai-embeddings",
        },
    ],
    "openai": [
        {
            "id": "gpt-4o-mini",
            "name": "gpt-4o-mini",
            "type": "KnowledgeQA",
            "context_window": 128000,
            "max_output_tokens": 16384,
            "api": "openai-completions",
            "input": ["text", "image"],
        },
        {
            "id": "gpt-4o",
            "name": "gpt-4o",
            "type": "KnowledgeQA",
            "context_window": 128000,
            "api": "openai-completions",
            "input": ["text", "image"],
        },
        {
            "id": "text-embedding-3-large",
            "name": "text-embedding-3-large",
            "type": "Embedding",
            "dimension": 3072,
            "api": "openai-embeddings",
        },
        {
            "id": "text-embedding-3-small",
            "name": "text-embedding-3-small",
            "type": "Embedding",
            "dimension": 1536,
            "api": "openai-embeddings",
        },
        {
            "id": "whisper-1",
            "name": "whisper-1",
            "type": "ASR",
            "api": "openai-transcriptions",
        },
    ],
    "aliyun": [
        {
            "id": "qwen-plus",
            "name": "qwen-plus",
            "type": "KnowledgeQA",
            "context_window": 131072,
            "api": "openai-completions",
        },
        {
            "id": "qwen-vl-plus",
            "name": "qwen-vl-plus",
            "type": "VLLM",
            "context_window": 131072,
            "input": ["text", "image"],
        },
        {
            "id": "text-embedding-v3",
            "name": "text-embedding-v3",
            "type": "Embedding",
            "dimension": 1024,
        },
        {
            "id": "gte-rerank",
            "name": "gte-rerank",
            "type": "Rerank",
        },
    ],
    "deepseek": [
        {
            "id": "deepseek-chat",
            "name": "deepseek-chat",
            "type": "KnowledgeQA",
            "context_window": 65536,
            "api": "openai-completions",
        },
        {
            "id": "deepseek-reasoner",
            "name": "deepseek-reasoner",
            "type": "KnowledgeQA",
            "context_window": 65536,
            "reasoning": True,
            "api": "openai-completions",
        },
    ],
    "siliconflow": [
        {
            "id": "deepseek-ai/DeepSeek-V3",
            "name": "deepseek-ai/DeepSeek-V3",
            "type": "KnowledgeQA",
            "context_window": 65536,
        },
        {
            "id": "BAAI/bge-m3",
            "name": "BAAI/bge-m3",
            "type": "Embedding",
            "dimension": 1024,
        },
        {
            "id": "BAAI/bge-reranker-v2-m3",
            "name": "BAAI/bge-reranker-v2-m3",
            "type": "Rerank",
        },
    ],
    "weknoracloud": [
        {"id": "chat", "name": "chat", "type": "KnowledgeQA"},
        {"id": "embedding", "name": "embedding", "type": "Embedding"},
        {"id": "rerank", "name": "rerank", "type": "Rerank"},
        {"id": "vlm", "name": "vlm", "type": "VLLM"},
    ],
    "cohere": [
        {"id": "rerank-v4.0-pro", "name": "rerank-v4.0-pro", "type": "Rerank"},
        {"id": "rerank-v4.0-fast", "name": "rerank-v4.0-fast", "type": "Rerank"},
        {"id": "rerank-v3.5", "name": "rerank-v3.5", "type": "Rerank"},
    ],
    "azure_openai": [
        {
            "id": "gpt-4o",
            "name": "gpt-4o",
            "type": "KnowledgeQA",
            "context_window": 128000,
            "api": "openai-completions",
        },
        {
            "id": "text-embedding-3-large",
            "name": "text-embedding-3-large",
            "type": "Embedding",
            "dimension": 3072,
        },
    ],
    "anthropic": [
        {
            "id": "claude-sonnet-4-5",
            "name": "claude-sonnet-4-5",
            "type": "KnowledgeQA",
            "context_window": 200000,
            "api": "anthropic-messages",
            "reasoning": True,
        }
    ],
    "gemini": [
        {
            "id": "gemini-2.5-flash",
            "name": "gemini-2.5-flash",
            "type": "KnowledgeQA",
            "context_window": 1048576,
            "api": "google-generative-ai",
        },
        {
            "id": "text-embedding-004",
            "name": "text-embedding-004",
            "type": "Embedding",
            "dimension": 768,
        },
    ],
    "ollama": [
        {"id": "qwen2.5:7b", "name": "qwen2.5:7b", "type": "KnowledgeQA"},
        {"id": "nomic-embed-text", "name": "nomic-embed-text", "type": "Embedding", "dimension": 768},
    ],
}
