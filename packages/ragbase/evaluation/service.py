"""评估服务：内存任务表 + 后台线程跑检索/生成指标。"""

from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Callable

from ragbase.evaluation.dataset import get_passage_list, load_dataset
from ragbase.evaluation.hook import HookMetric
from ragbase.evaluation.types import (
    EvaluationDetail,
    EvaluationStatue,
    EvaluationTask,
    QAPair,
)
from ragbase.services.knowledge import KnowledgeService
from ragbase.services.knowledge_base import KnowledgeBaseService
from ragbase.services.retriever import HybridSearchService
from ragbase.types.models import SearchParams, SearchResult

logger = logging.getLogger(__name__)


def generate_task_id(tenant_id: int, dataset_id: str) -> str:
    """格式：evaluation_{tenant}_{ms}_{8hex}_{dataset_id}。"""
    ts = int(time.time() * 1000)
    short = uuid.uuid4().hex[:8]
    biz = (dataset_id or "default")[:12]
    biz = biz.replace("-", "").replace("_", "").replace(":", "")
    return f"evaluation_{int(tenant_id)}_{ts}_{short}_{biz or 'default'}"


class _MemoryStore:
    def __init__(self) -> None:
        self._store: dict[str, EvaluationDetail] = {}
        self._mu = threading.RLock()

    def register(self, detail: EvaluationDetail) -> None:
        with self._mu:
            self._store[detail.task.id] = detail

    def get(self, task_id: str) -> EvaluationDetail | None:
        with self._mu:
            return self._store.get(task_id)

    def update(self, task_id: str, fn: Callable[[EvaluationDetail], None]) -> None:
        with self._mu:
            detail = self._store.get(task_id)
            if detail is None:
                raise KeyError("task not found")
            fn(detail)


_GLOBAL_STORE = _MemoryStore()


class EvaluationService:
    """对齐 Ragbase EvaluationService。

    测试可注入：
    - EvaluationService._retrieve_fn(question, kb_id, params) -> list[dict]
    - EvaluationService._chat_fn(question, search_results) -> dict|None
    - EvaluationService._max_workers: int
    - EvaluationService._skip_ingest: bool  （只跑指标、不真灌库）
    """

    _retrieve_fn: Callable[..., list[dict[str, Any]]] | None = None
    _chat_fn: Callable[..., dict[str, Any] | None] | None = None
    _max_workers: int | None = None
    _skip_ingest: bool = False

    def __init__(self, session_factory, *, data_dir=None, dataset_dir=None):
        self.session_factory = session_factory
        self.data_dir = data_dir
        self.dataset_dir = dataset_dir
        self.store = _GLOBAL_STORE

    def Evaluation(
        self,
        *,
        dataset_id: str = "",
        knowledge_base_id: str = "",
        chat_id: str = "",
        rerank_id: str = "",
        tenant_id: int = 1,
    ) -> EvaluationDetail:
        dataset_id = dataset_id or "default"
        chat_id = chat_id or "local-summary"
        rerank_id = rerank_id or ""

        with self.session_factory() as session:
            kb_svc = KnowledgeBaseService(session)
            if knowledge_base_id:
                src = kb_svc.GetKnowledgeBase(knowledge_base_id)
                emb = src.embedding_model_id or "local-embedding"
                summary = src.summary_model_id or "local-summary"
            else:
                emb = "local-embedding"
                summary = chat_id or "local-summary"
            eval_kb = kb_svc.CreateKnowledgeBase(
                "evaluation",
                description="evaluation",
                tenant_id=tenant_id,
                embedding_model_id=emb,
                summary_model_id=summary,
                is_temporary=True,
            )
            session.commit()
            eval_kb_id = eval_kb.id

        task_id = generate_task_id(tenant_id, dataset_id)
        params = {
            "vector_threshold": 0.0,
            "keyword_threshold": 0.0,
            "embedding_top_k": 10,
            "rerank_top_k": 5,
            "rerank_threshold": 0.0,
            "rerank_model_id": rerank_id,
            "chat_model_id": chat_id,
            "knowledge_base_id": eval_kb_id,
            "source_knowledge_base_id": knowledge_base_id or "",
            "dataset_id": dataset_id,
        }
        detail = EvaluationDetail(
            task=EvaluationTask(
                id=task_id,
                tenant_id=tenant_id,
                dataset_id=dataset_id,
                start_time=datetime.now(timezone.utc),
                status=EvaluationStatue.Pending,
            ),
            params=params,
        )
        self.store.register(detail)

        t = threading.Thread(
            target=self._run_background,
            args=(detail, eval_kb_id),
            daemon=True,
            name=f"eval-{task_id}",
        )
        t.start()
        return detail

    def EvaluationResult(self, task_id: str, *, tenant_id: int | None = None) -> EvaluationDetail:
        detail = self.store.get(task_id)
        if detail is None:
            raise KeyError("task not found")
        if tenant_id is not None and int(detail.task.tenant_id) != int(tenant_id):
            raise PermissionError("tenant ID does not match")
        return detail

    def _run_background(self, detail: EvaluationDetail, knowledge_base_id: str) -> None:
        detail.task.status = EvaluationStatue.Running
        try:
            self._eval_dataset(detail, knowledge_base_id)
            detail.task.status = EvaluationStatue.Success
        except Exception as exc:
            logger.exception("evaluation failed: %s", detail.task.id)
            detail.task.status = EvaluationStatue.Failed
            detail.task.err_msg = str(exc)

    def _eval_dataset(self, detail: EvaluationDetail, knowledge_base_id: str) -> None:
        dataset = load_dataset(self.dataset_dir)
        self.store.update(detail.task.id, lambda d: setattr(d.task, "total", len(dataset)))

        knowledge_id: str | None = None
        try:
            if not self._skip_ingest:
                passages = get_passage_list(dataset)
                with self.session_factory() as session:
                    file_store = None
                    if self.data_dir is not None:
                        from common.adapters import LocalFileStore
                        from pathlib import Path

                        file_store = LocalFileStore(Path(self.data_dir) / "files")
                    kn_svc = KnowledgeService(session, file_store=file_store)
                    kn = kn_svc.CreateKnowledgeFromPassageSync(
                        knowledge_base_id, passages, channel="passage"
                    )
                    session.commit()
                    knowledge_id = kn.id

            metric_hook = HookMetric(len(dataset))
            finished = 0
            lock = threading.Lock()
            workers = self._max_workers
            if workers is None:
                workers = max((os.cpu_count() or 2) - 1, 1)

            def _one(i: int, qa: QAPair) -> None:
                nonlocal finished
                search_results, chat_response = self._run_one_qa(
                    qa, knowledge_base_id, detail.params
                )
                metric_hook.record_init(i)
                metric_hook.record_qa_pair(i, qa)
                metric_hook.record_search_result(i, search_results)
                metric_hook.record_rerank_result(i, [])
                metric_hook.record_chat_response(i, chat_response)
                metric_hook.record_finish(i)
                with lock:
                    finished += 1
                    metric = metric_hook.metric_result()
                    current = finished

                def _upd(d: EvaluationDetail) -> None:
                    d.metric = metric
                    d.task.finished = current

                self.store.update(detail.task.id, _upd)

            with ThreadPoolExecutor(max_workers=workers) as pool:
                futs = [pool.submit(_one, i, qa) for i, qa in enumerate(dataset)]
                for fut in as_completed(futs):
                    fut.result()

            final_metric = metric_hook.metric_result()

            def _final(d: EvaluationDetail) -> None:
                d.metric = final_metric
                d.task.finished = finished

            self.store.update(detail.task.id, _final)
        finally:
            # 清理临时知识与知识库
            with self.session_factory() as session:
                try:
                    if knowledge_id:
                        KnowledgeService(session).DeleteKnowledge(knowledge_id)
                except Exception as exc:
                    logger.warning("cleanup knowledge failed: %s", exc)
                try:
                    KnowledgeBaseService(session).DeleteKnowledgeBase(knowledge_base_id)
                except Exception as exc:
                    logger.warning("cleanup kb failed: %s", exc)
                session.commit()

    def _run_one_qa(
        self,
        qa: QAPair,
        knowledge_base_id: str,
        params: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        search_params = SearchParams(
            query_text=qa.question,
            vector_threshold=float(params.get("vector_threshold") or 0.0),
            keyword_threshold=float(params.get("keyword_threshold") or 0.0),
            match_count=int(params.get("embedding_top_k") or 10),
        )

        # 钩子挂在类属性上；用类引用调用，避免被当成绑定方法多塞 self
        retrieve_fn = type(self)._retrieve_fn
        chat_fn = type(self)._chat_fn

        if retrieve_fn is not None:
            search_results = list(
                retrieve_fn(qa.question, knowledge_base_id, search_params)
            )
        else:
            with self.session_factory() as session:
                hits = HybridSearchService(session).HybridSearch(
                    knowledge_base_id, search_params
                )
                search_results = [
                    h.to_dict() if isinstance(h, SearchResult) else dict(h)
                    for h in hits
                ]

        if chat_fn is not None:
            chat_response = chat_fn(qa.question, search_results)
        else:
            # 没有聊天钩子时：拼一段简单抽取答案，避免生成指标全空
            joined = "\n".join(
                str(r.get("content") or "") for r in search_results[:3]
            )
            chat_response = {"content": joined} if joined else {"content": ""}
        return search_results, chat_response


def reset_evaluation_store() -> None:
    """测试用：清空内存任务表。"""
    with _GLOBAL_STORE._mu:
        _GLOBAL_STORE._store.clear()
