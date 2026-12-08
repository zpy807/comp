"""对照 chat_pipeline/data_analysis.go：合并结果里的表格走 SQL 分析。"""

from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Any, Callable

from ragbase.chat_pipeline.errors import PluginError
from ragbase.chat_pipeline.types import ChatManage, EventType

# 对照 MatchTypeDataAnalysis（iota：Embedding=0 … DataAnalysis=9）
MATCH_TYPE_DATA_ANALYSIS = 9
DATA_ANALYSIS_TABLE = "dataset"

_CHUNK_TYPE_TABLE_COLUMN = "table_column"
_CHUNK_TYPE_TABLE_SUMMARY = "table_summary"

_PLAN_PROMPT = """User Question: {query}

The user's question may be answerable from a single CSV/Excel document that is loaded into DuckDB.
Its rows are exposed as the table {table!r}. This is the only table; never reference any other table name.

Table Schema:
{schema}

Determine if the user's question requires data analysis (e.g., statistics, aggregation, filtering) on this table.
If YES, set needs_analysis to true and write one read-only DuckDB SELECT against the table {table!r}
in the sql field. If NO, set needs_analysis to false and leave the sql field empty.

Return your response in the specified JSON format."""

_REPAIR_PROMPT = """The SQL you generated was rejected:

SQL: {sql}
Error: {error}

Fix the query. The table is named {table!r} and column names must match the schema exactly
(quote identifiers with double quotes). Return the corrected plan in the same JSON format;
set needs_analysis to false if the question cannot be answered from this table."""

_SELECT_ONLY = re.compile(r"^\s*(WITH\b[\s\S]+)?SELECT\b", re.I)
_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|ATTACH|DETACH|REPLACE|PRAGMA|VACUUM)\b",
    re.I,
)


def is_data_file(filename: str) -> bool:
    lower = (filename or "").lower()
    return lower.endswith(".csv") or lower.endswith(".xlsx") or lower.endswith(".xls")


def filter_out_table_chunks(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    skip = {_CHUNK_TYPE_TABLE_COLUMN, _CHUNK_TYPE_TABLE_SUMMARY}
    return [r for r in results if str(r.get("chunk_type") or "") not in skip]


def parse_data_analysis_plan(content: str) -> dict[str, Any]:
    """对照 parseDataAnalysisPlan：找带 needs_analysis 的 JSON 对象。"""
    rest = content or ""
    while True:
        idx = rest.find("{")
        if idx < 0:
            break
        candidate = _extract_balanced_json(rest[idx:])
        if candidate:
            try:
                obj = json.loads(candidate)
            except Exception:
                obj = None
            if isinstance(obj, dict) and "needs_analysis" in obj:
                return {
                    "needs_analysis": bool(obj.get("needs_analysis")),
                    "sql": str(obj.get("sql") or "").strip(),
                }
        rest = rest[idx + 1 :]
    raise ValueError("data analysis plan did not contain a JSON object")


def _extract_balanced_json(text: str) -> str:
    depth = 0
    in_str = False
    escape = False
    for i, ch in enumerate(text):
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[: i + 1]
    return ""


def _validate_select(sql: str) -> str:
    text = (sql or "").strip().rstrip(";")
    if not text:
        raise ValueError("sql required")
    if not _SELECT_ONLY.search(text) or _FORBIDDEN.search(text):
        raise ValueError("only SELECT queries are allowed")
    return text


def _rows_from_bytes(raw: bytes, filename: str) -> list[dict[str, Any]]:
    ext = Path(filename or "").suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        from ragbase.agent.tools.data_tools import _rows_from_xlsx

        return _rows_from_xlsx(raw)
    if ext == ".xls":
        raise ValueError("legacy .xls not supported; convert to csv/xlsx")
    text = raw.decode("utf-8-sig", errors="replace")
    return [dict(row) for row in csv.DictReader(io.StringIO(text))]


def _schema_description(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "table dataset (empty)"
    cols = list(rows[0].keys())
    lines = [f"table {DATA_ANALYSIS_TABLE}", f"columns: {', '.join(cols)}", f"row_count: {len(rows)}"]
    sample = rows[:3]
    lines.append(f"sample: {json.dumps(sample, ensure_ascii=False)}")
    return "\n".join(lines)


def _execute_sql(rows: list[dict[str, Any]], sql: str) -> dict[str, Any]:
    from ragbase.agent.tools.data_tools import _connect_dataset

    sql = _validate_select(sql)
    con, engine = _connect_dataset(rows)
    try:
        cur = con.execute(sql)
        if hasattr(cur, "fetchdf"):
            df = cur.fetchdf()
            result_rows = df.to_dict(orient="records")
            cols = list(df.columns)
        else:
            fetched = cur.fetchall()
            if fetched and hasattr(fetched[0], "keys"):
                cols = list(fetched[0].keys())
                result_rows = [dict(r) for r in fetched]
            else:
                cols = [d[0] for d in (cur.description or [])]
                result_rows = [dict(zip(cols, r)) for r in fetched]
    finally:
        con.close()
    return {
        "success": True,
        "output": json.dumps(
            {"engine": engine, "columns": cols, "rows": result_rows[:200], "sql": sql},
            ensure_ascii=False,
        ),
        "error": "",
    }


def _read_knowledge_file_bytes(session: Any, kn: Any) -> bytes:
    """本地路径 + FileStore（对照 KnowledgeService / storage 读正文）。"""
    from ragbase.services.knowledge import KnowledgeService

    fp = str(getattr(kn, "file_path", "") or "").strip()
    if fp:
        path = Path(fp)
        if path.is_file():
            return path.read_bytes()
    svc = KnowledgeService(session)
    store = svc.file_store
    if fp and hasattr(store, "read"):
        try:
            root = getattr(store, "root", None)
            if root is not None:
                root_path = Path(root)
                abs_path = Path(fp)
                if abs_path.is_file():
                    try:
                        rel = abs_path.relative_to(root_path.resolve()).as_posix()
                        return store.read(rel)
                    except ValueError:
                        pass
            return store.read(fp)
        except Exception:
            pass
    raise ValueError(f"file not found for knowledge {getattr(kn, 'id', '')}")


def _load_knowledge_rows(session: Any, knowledge_id: str) -> tuple[list[dict[str, Any]], Any]:
    from ragbase.store.db import RagbaseKnowledge

    kn = session.get(RagbaseKnowledge, knowledge_id)
    if kn is None or getattr(kn, "deleted_at", None) is not None:
        raise ValueError(f"knowledge not found: {knowledge_id}")
    raw = _read_knowledge_file_bytes(session, kn)
    rows = _rows_from_bytes(raw, getattr(kn, "file_name", "") or "")
    return rows, kn


def run_data_analysis(
    *,
    chat_fn: Callable[[list[dict[str, str]]], str],
    knowledge_id: str,
    query: str,
    rows: list[dict[str, Any]],
) -> dict[str, Any] | None:
    """对照 runDataAnalysis。返回 tool 结果 dict，或不需要时 None；失败抛错。"""
    schema = _schema_description(rows)
    messages: list[dict[str, str]] = [
        {
            "role": "user",
            "content": _PLAN_PROMPT.format(
                query=query, table=DATA_ANALYSIS_TABLE, schema=schema
            ),
        }
    ]
    last_err: Exception | None = None
    for _attempt in range(1, 3):
        raw = chat_fn(messages)
        plan = parse_data_analysis_plan(raw)
        if not plan.get("needs_analysis") or not str(plan.get("sql") or "").strip():
            return None
        sql = str(plan["sql"])
        try:
            result = _execute_sql(rows, sql)
            if result.get("success"):
                return result
            err_text = str(result.get("error") or "tool returned no result")
        except Exception as exc:  # noqa: BLE001
            err_text = str(exc)
        last_err = RuntimeError(f"sql={sql!r}: {err_text}")
        messages.append({"role": "assistant", "content": raw})
        messages.append(
            {
                "role": "user",
                "content": _REPAIR_PROMPT.format(
                    sql=sql, error=err_text, table=DATA_ANALYSIS_TABLE
                ),
            }
        )
    raise last_err or RuntimeError("data analysis failed")


class PluginDataAnalysis:
    def activation_events(self) -> list[str]:
        return [EventType.DATA_ANALYSIS]

    def on_event(
        self,
        event_type: str,
        chat: ChatManage,
        next_fn: Callable[[], PluginError | None],
        *,
        session: Any = None,
        retrieve: Any = None,
    ) -> PluginError | None:
        _ = event_type, retrieve
        if not chat.needs_retrieval():
            return next_fn()

        data_files = [
            r
            for r in (chat.merge_result or [])
            if is_data_file(str(r.get("knowledge_filename") or ""))
        ]
        chat.merge_result = filter_out_table_chunks(list(chat.merge_result or []))
        if not data_files:
            return next_fn()

        target = data_files[0]
        kid = str(target.get("knowledge_id") or "")
        if not kid or session is None:
            return next_fn()

        try:
            rows, kn = _load_knowledge_rows(session, kid)
        except Exception:
            chat.data_analysis_failure = {
                "file_name": str(target.get("knowledge_filename") or ""),
                "reason": "failed to load tabular file for SQL analysis",
            }
            return next_fn()

        def chat_fn(messages: list[dict[str, str]]) -> str:
            mid = (chat.chat_model_id or "").strip() or "local-summary"
            if mid == "local-summary":
                # 本地桩：不做分析
                return json.dumps({"needs_analysis": False, "sql": ""})
            from ragbase.models.runtime import get_chat
            from ragbase.services.model import ModelService

            model = get_chat(ModelService(session).GetModelByID(mid))
            resp = model.chat(messages, temperature=0.1, max_tokens=512)
            return (
                ((resp.get("choices") or [{}])[0].get("message") or {}).get("content")
                or ""
            )

        try:
            tool_result = run_data_analysis(
                chat_fn=chat_fn,
                knowledge_id=kid,
                query=chat.query or chat.rewrite_query or "",
                rows=rows,
            )
        except Exception:
            chat.data_analysis_failure = {
                "file_name": getattr(kn, "file_name", "") or "",
                "reason": "SQL query planning or execution failed",
            }
            return next_fn()

        if tool_result is None:
            return next_fn()

        chat.merge_result = list(chat.merge_result or []) + [
            {
                "id": f"analysis_{kid}",
                "content": tool_result.get("output") or "",
                "score": 1.0,
                "match_type": MATCH_TYPE_DATA_ANALYSIS,
                "knowledge_id": kid,
                "knowledge_title": getattr(kn, "title", "") or "",
                "knowledge_filename": getattr(kn, "file_name", "") or "",
                "knowledge_description": getattr(kn, "description", "") or "",
                "chunk_type": "data_analysis",
            }
        ]
        return next_fn()
