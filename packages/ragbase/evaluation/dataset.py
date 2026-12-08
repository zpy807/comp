"""数据集加载：优先读 parquet，失败再读 JSON 小样例。"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

from ragbase.evaluation.types import QAPair

logger = logging.getLogger(__name__)

_PACKAGE_SAMPLES = Path(__file__).resolve().parent / "data" / "samples"


def resolve_dataset_dir(explicit: str | Path | None = None) -> Path:
    """查找样例目录：显式路径 > 环境变量 > ./dataset/samples > 包内 data。"""
    if explicit:
        return Path(explicit)
    env = os.environ.get("RAGBASE_DATASET_DIR", "").strip()
    if env:
        return Path(env)
    cwd_samples = Path.cwd() / "dataset" / "samples"
    if cwd_samples.is_dir():
        return cwd_samples
    return _PACKAGE_SAMPLES


def _coerce_int(v: Any) -> int:
    if v is None:
        return 0
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return int(v)
    s = str(v).strip()
    if not s:
        return 0
    try:
        return int(float(s))
    except ValueError:
        return 0


def _load_parquet_rows(path: Path) -> list[dict[str, Any]]:
    try:
        import pandas as pd
    except ImportError as exc:
        raise RuntimeError("pandas unavailable for parquet") from exc
    df = pd.read_parquet(path)
    rows: list[dict[str, Any]] = []
    for _, row in df.iterrows():
        item: dict[str, Any] = {}
        for k, v in row.items():
            if hasattr(v, "item"):
                try:
                    v = v.item()
                except Exception:
                    pass
            item[str(k)] = v
        rows.append(item)
    return rows


def _load_json_rows(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"json fixture must be a list: {path}")
    return list(data)


def _load_table(dataset_dir: Path, name: str) -> list[dict[str, Any]]:
    parquet_path = dataset_dir / f"{name}.parquet"
    json_path = dataset_dir / f"{name}.json"
    if parquet_path.is_file():
        try:
            return _load_parquet_rows(parquet_path)
        except Exception as exc:
            logger.warning("parquet load failed for %s: %s; try json", parquet_path, exc)
    if json_path.is_file():
        return _load_json_rows(json_path)
    # 再试包内 JSON
    pkg_json = _PACKAGE_SAMPLES / f"{name}.json"
    if pkg_json.is_file():
        return _load_json_rows(pkg_json)
    raise FileNotFoundError(
        f"dataset table {name} not found under {dataset_dir} (parquet/json)"
    )


def load_dataset(dataset_dir: str | Path | None = None) -> list[QAPair]:
    """加载 5 张表拼成 QAPair 列表；dataset_id 不切换目录。"""
    root = resolve_dataset_dir(dataset_dir)
    queries_rows = _load_table(root, "queries")
    corpus_rows = _load_table(root, "corpus")
    answers_rows = _load_table(root, "answers")
    qrels_rows = _load_table(root, "qrels")
    qas_rows = _load_table(root, "qas")

    queries: dict[int, str] = {}
    for r in queries_rows:
        queries[_coerce_int(r.get("id"))] = str(r.get("text") or "")

    corpus: dict[int, str] = {}
    for r in corpus_rows:
        corpus[_coerce_int(r.get("id"))] = str(r.get("text") or "")

    answers: dict[int, str] = {}
    for r in answers_rows:
        answers[_coerce_int(r.get("id"))] = str(r.get("text") or "")

    qrels: dict[int, list[int]] = {}
    for r in qrels_rows:
        # qrels 可能多一列 score，忽略即可
        qid = _coerce_int(r.get("qid"))
        pid = _coerce_int(r.get("pid"))
        qrels.setdefault(qid, []).append(pid)

    qas: dict[int, int] = {}
    for r in qas_rows:
        qas[_coerce_int(r.get("qid"))] = _coerce_int(r.get("aid"))

    pairs: list[QAPair] = []
    for qid, question in queries.items():
        aid = qas.get(qid, 0)
        answer = answers.get(aid, "") if aid else ""
        pids = list(qrels.get(qid, []))
        passages = [corpus.get(pid, "") for pid in pids]
        pairs.append(
            QAPair(
                qid=qid,
                question=question,
                pids=pids,
                passages=passages,
                aid=aid,
                answer=answer,
            )
        )

    total_rels = sum(len(v) for v in qrels.values())
    avg_passages = (total_rels / float(len(qrels))) if qrels else 0.0
    coverage = (
        (float(len(qas)) / float(len(queries)) * 100.0) if queries else 0.0
    )
    logger.info(
        "QA System Statistics: queries=%d corpus=%d answers=%d "
        "avg_passages=%.2f answer_coverage=%.2f%% (%d/%d)",
        len(queries),
        len(corpus),
        len(answers),
        avg_passages,
        coverage,
        len(qas),
        len(queries),
    )
    return pairs


def get_passage_list(dataset: list[QAPair]) -> list[str]:
    """按 maxPID+1 生成稀疏段落数组，空洞位置是空串。"""
    pid_map: dict[int, str] = {}
    max_pid = 0
    for qa in dataset:
        for i, pid in enumerate(qa.pids):
            pid_map[pid] = qa.passages[i] if i < len(qa.passages) else ""
            if pid > max_pid:
                max_pid = pid
    passages = [""] * (max_pid + 1)
    for i in range(max_pid + 1):
        if i in pid_map:
            passages[i] = pid_map[i]
    return passages
