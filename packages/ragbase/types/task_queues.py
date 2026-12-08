"""对齐 Ragbase internal/types/task.go 的队列拓扑与运行时统计形状。"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass, field
from typing import Any

WORKER_POOL_CORE = "core"
WORKER_POOL_POSTPROCESS = "postprocess"
WORKER_POOL_ENRICHMENT = "enrichment"
WORKER_POOL_MAINTENANCE = "maintenance"
WORKER_POOL_SHARED = "shared"
WORKER_POOL_WIKI = "wiki"

QUEUE_DEFAULT = "default"
QUEUE_CHAT_ATTACHMENT = "chat_attachment"
QUEUE_POSTPROCESS = "postprocess"
QUEUE_SUMMARY = "summary"
QUEUE_MULTIMODAL = "multimodal"
QUEUE_GRAPH = "graph"
QUEUE_QUESTION = "question"
QUEUE_SYNC = "sync"
QUEUE_MAINTENANCE = "low"
QUEUE_WIKI = "wiki"
QUEUE_MEMORY = "memory"

DEFAULT_CORE_CONCURRENCY = 8
DEFAULT_POSTPROCESS_CONCURRENCY = 2
DEFAULT_ENRICHMENT_CONCURRENCY = 12
DEFAULT_MAINTENANCE_CONCURRENCY = 4
DEFAULT_SHARED_CONCURRENCY = 6
DEFAULT_WIKI_CONCURRENCY = 8


@dataclass
class QueueDefinition:
    name: str
    pool: str
    weight: int
    shared_weight: int = 0
    task_types: list[str] = field(default_factory=list)


_QUEUE_DEFINITIONS: list[QueueDefinition] = [
    QueueDefinition(
        QUEUE_DEFAULT,
        WORKER_POOL_CORE,
        1,
        3,
        ["document:process", "manual:process"],
    ),
    QueueDefinition(
        QUEUE_CHAT_ATTACHMENT,
        WORKER_POOL_CORE,
        3,
        3,
        ["temporary_document:process"],
    ),
    QueueDefinition(QUEUE_POSTPROCESS, WORKER_POOL_POSTPROCESS, 1, 0, ["knowledge:post_process"]),
    QueueDefinition(
        QUEUE_SUMMARY,
        WORKER_POOL_ENRICHMENT,
        2,
        2,
        [
            "summary:generation",
            "datatable:summary",
            "knowledge:auto_tag",
            "knowledge_base:profile",
        ],
    ),
    QueueDefinition(QUEUE_MULTIMODAL, WORKER_POOL_ENRICHMENT, 1, 1, ["image:multimodal"]),
    QueueDefinition(QUEUE_GRAPH, WORKER_POOL_ENRICHMENT, 1, 1, ["chunk:extract"]),
    QueueDefinition(QUEUE_QUESTION, WORKER_POOL_ENRICHMENT, 1, 1, ["question:generation"]),
    QueueDefinition(QUEUE_MEMORY, WORKER_POOL_ENRICHMENT, 1, 1, ["memory:extract"]),
    QueueDefinition(QUEUE_SYNC, WORKER_POOL_MAINTENANCE, 2, 0, ["datasource:sync"]),
    QueueDefinition(
        QUEUE_MAINTENANCE,
        WORKER_POOL_MAINTENANCE,
        1,
        0,
        [
            "faq:import",
            "kb:clone",
            "index:delete",
            "kb:delete",
            "knowledge:list_delete",
            "knowledge:list_reparse",
            "knowledge:move",
        ],
    ),
    QueueDefinition(QUEUE_WIKI, WORKER_POOL_WIKI, 1, 0, ["wiki:ingest", "wiki:finalize"]),
]


def queue_definitions() -> list[QueueDefinition]:
    return deepcopy(_QUEUE_DEFINITIONS)


def known_queue_names() -> set[str]:
    return {q.name for q in _QUEUE_DEFINITIONS}


def queue_for_task_type(task_type: str) -> str | None:
    for q in _QUEUE_DEFINITIONS:
        if task_type in q.task_types:
            return q.name
    return None


@dataclass
class WorkerPoolConcurrency:
    core: int = DEFAULT_CORE_CONCURRENCY
    postprocess: int = DEFAULT_POSTPROCESS_CONCURRENCY
    enrichment: int = DEFAULT_ENRICHMENT_CONCURRENCY
    maintenance: int = DEFAULT_MAINTENANCE_CONCURRENCY
    shared: int = DEFAULT_SHARED_CONCURRENCY
    wiki: int = DEFAULT_WIKI_CONCURRENCY

    def upstream_total(self) -> int:
        return self.core + self.postprocess + self.enrichment + self.maintenance + self.shared


def default_worker_pool_concurrency() -> WorkerPoolConcurrency:
    return WorkerPoolConcurrency()


def resolve_worker_pool_concurrency(read=None) -> WorkerPoolConcurrency:
    allocation = default_worker_pool_concurrency()
    if read is None:
        return allocation

    def positive(key: str, env: str, fallback: int) -> int:
        value = int(read(key, env, fallback) or fallback)
        return fallback if value < 1 else value

    allocation.core = positive("asynq.core_concurrency", "RAGBASE_ASYNQ_CORE_CONCURRENCY", allocation.core)
    allocation.postprocess = positive(
        "asynq.postprocess_concurrency", "RAGBASE_ASYNQ_POSTPROCESS_CONCURRENCY", allocation.postprocess
    )
    allocation.enrichment = positive(
        "asynq.enrichment_concurrency", "RAGBASE_ASYNQ_ENRICHMENT_CONCURRENCY", allocation.enrichment
    )
    allocation.maintenance = positive(
        "asynq.maintenance_concurrency",
        "RAGBASE_ASYNQ_MAINTENANCE_CONCURRENCY",
        allocation.maintenance,
    )
    allocation.shared = positive(
        "asynq.shared_concurrency", "RAGBASE_ASYNQ_SHARED_CONCURRENCY", allocation.shared
    )
    allocation.wiki = positive("asynq.wiki_concurrency", "RAGBASE_WIKI_ASYNQ_CONCURRENCY", allocation.wiki)
    return allocation


def empty_queue_stat(name: str, pool: str, weight: int) -> dict[str, Any]:
    return {
        "name": name,
        "pool": pool,
        "weight": weight,
        "size": 0,
        "pending": 0,
        "active": 0,
        "scheduled": 0,
        "retry": 0,
        "archived": 0,
        "completed": 0,
        "processed": 0,
        "failed": 0,
        "paused": False,
        "latency_ms": 0,
        "memory_usage_bytes": 0,
    }


def pool_payload(allocation: WorkerPoolConcurrency) -> list[dict[str, Any]]:
    counts: dict[str, int] = {}
    for q in _QUEUE_DEFINITIONS:
        counts[q.pool] = counts.get(q.pool, 0) + 1
    shared_n = sum(1 for q in _QUEUE_DEFINITIONS if q.shared_weight > 0)
    return [
        {
            "name": WORKER_POOL_CORE,
            "concurrency": allocation.core,
            "queue_count": counts.get(WORKER_POOL_CORE, 0),
            "instances": 1,
            "cluster_capacity": allocation.core,
            "active": 0,
            "utilization": 0.0,
        },
        {
            "name": WORKER_POOL_POSTPROCESS,
            "concurrency": allocation.postprocess,
            "queue_count": counts.get(WORKER_POOL_POSTPROCESS, 0),
            "instances": 1,
            "cluster_capacity": allocation.postprocess,
            "active": 0,
            "utilization": 0.0,
        },
        {
            "name": WORKER_POOL_ENRICHMENT,
            "concurrency": allocation.enrichment,
            "queue_count": counts.get(WORKER_POOL_ENRICHMENT, 0),
            "instances": 1,
            "cluster_capacity": allocation.enrichment,
            "active": 0,
            "utilization": 0.0,
        },
        {
            "name": WORKER_POOL_MAINTENANCE,
            "concurrency": allocation.maintenance,
            "queue_count": counts.get(WORKER_POOL_MAINTENANCE, 0),
            "instances": 1,
            "cluster_capacity": allocation.maintenance,
            "active": 0,
            "utilization": 0.0,
        },
        {
            "name": WORKER_POOL_SHARED,
            "concurrency": allocation.shared,
            "queue_count": shared_n,
            "instances": 1,
            "cluster_capacity": allocation.shared,
            "active": 0,
            "utilization": 0.0,
        },
        {
            "name": WORKER_POOL_WIKI,
            "concurrency": allocation.wiki,
            "queue_count": counts.get(WORKER_POOL_WIKI, 0),
            "instances": 1,
            "cluster_capacity": allocation.wiki,
            "active": 0,
            "utilization": 0.0,
        },
    ]


def allocation_dict(allocation: WorkerPoolConcurrency) -> dict[str, Any]:
    return asdict(allocation)
