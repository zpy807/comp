"""数据分析：把知识库表格载入 dataset，仅允许 SELECT。"""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from weknora.agent.types import ToolResult

_SELECT_ONLY = re.compile(r"^\s*(WITH\b[\s\S]+)?SELECT\b", re.I)
_FORBIDDEN = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|ATTACH|DETACH|REPLACE|PRAGMA|VACUUM)\b",
    re.I,
)


def _load_table_bytes(ctx, knowledge_id: str) -> tuple[bytes, str]:
    if ctx.knowledge is None:
        raise ValueError("knowledge service unavailable")
    kn = ctx.knowledge.GetKnowledge(str(knowledge_id))
    path = Path(getattr(kn, "file_path", "") or "")
    if not path.is_file():
        raise ValueError(f"file not found for knowledge {knowledge_id}")
    return path.read_bytes(), (getattr(kn, "file_name", "") or path.name)


def _rows_from_csv(raw: bytes) -> list[dict[str, Any]]:
    text = raw.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    return [dict(row) for row in reader]


def _rows_from_xlsx(raw: bytes) -> list[dict[str, Any]]:
    try:
        import openpyxl
    except ImportError as exc:  # pragma: no cover
        raise ValueError("openpyxl required for xlsx") from exc
    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    ws = wb.active
    rows_iter = ws.iter_rows(values_only=True)
    try:
        headers = [str(h or f"col{i}") for i, h in enumerate(next(rows_iter))]
    except StopIteration:
        return []
    out = []
    for row in rows_iter:
        out.append({headers[i]: (row[i] if i < len(row) else None) for i in range(len(headers))})
    return out


def _load_rows(ctx, args: dict[str, Any]) -> list[dict[str, Any]]:
    kid = str(args.get("knowledge_id") or args.get("file_id") or args.get("id") or "").strip()
    if not kid:
        raise ValueError("knowledge_id required")
    raw, name = _load_table_bytes(ctx, kid)
    ext = Path(name).suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        return _rows_from_xlsx(raw)
    if ext in (".xls",):
        # 尽量用 openpyxl 失败则提示
        raise ValueError("legacy .xls not supported; convert to csv/xlsx")
    return _rows_from_csv(raw)


def _sqlite_dataset(rows: list[dict[str, Any]]):
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    if not rows:
        con.execute("CREATE TABLE dataset (empty TEXT)")
        return con
    cols = list(rows[0].keys())
    col_sql = ", ".join(f'"{c}" TEXT' for c in cols)
    con.execute(f"CREATE TABLE dataset ({col_sql})")
    placeholders = ", ".join("?" for _ in cols)
    con.executemany(
        f"INSERT INTO dataset VALUES ({placeholders})",
        [[("" if row.get(c) is None else str(row.get(c))) for c in cols] for row in rows],
    )
    return con


def _connect_dataset(rows: list[dict[str, Any]]):
    """优先 duckdb（可选），其次 pandas，最后纯 sqlite。"""
    try:
        import duckdb  # type: ignore
        import pandas as pd

        con = duckdb.connect(database=":memory:")
        con.register("dataset", pd.DataFrame(rows or [{"empty": None}]))
        return con, "duckdb"
    except Exception:
        pass

    try:
        import pandas as pd

        con = sqlite3.connect(":memory:")
        pd.DataFrame(rows or [{"empty": None}]).to_sql(
            "dataset", con, index=False, if_exists="replace"
        )
        return con, "pandas+sqlite"
    except Exception:
        pass

    return _sqlite_dataset(rows), "sqlite"


def _validate_select(sql: str) -> str:
    text = (sql or "").strip().rstrip(";")
    if not text:
        raise ValueError("sql required")
    if not _SELECT_ONLY.search(text) or _FORBIDDEN.search(text):
        raise ValueError("only SELECT queries are allowed")
    return text


def data_schema(ctx, args: dict[str, Any]) -> ToolResult:
    try:
        rows = _load_rows(ctx, args)
    except Exception as exc:  # noqa: BLE001
        return ToolResult(success=False, error=str(exc), output=str(exc))
    columns: list[dict[str, Any]] = []
    sample = rows[:5]
    if rows:
        for key in rows[0].keys():
            columns.append({"name": key, "type": "string"})
    payload = {
        "table": "dataset",
        "row_count": len(rows),
        "columns": columns,
        "sample": sample,
    }
    return ToolResult(
        success=True,
        output=json.dumps(payload, ensure_ascii=False),
        data=payload,
    )


def data_analysis(ctx, args: dict[str, Any]) -> ToolResult:
    sql = str(args.get("sql") or args.get("query") or "")
    try:
        sql = _validate_select(sql)
        rows = _load_rows(ctx, args)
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
    except Exception as exc:  # noqa: BLE001
        return ToolResult(success=False, error=str(exc), output=str(exc))
    payload = {"engine": engine, "columns": cols, "rows": result_rows[:200], "sql": sql}
    return ToolResult(
        success=True,
        output=json.dumps(payload, ensure_ascii=False),
        data=payload,
    )


__all__ = ["data_schema", "data_analysis"]
