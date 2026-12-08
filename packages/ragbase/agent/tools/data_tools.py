"""数据分析：把知识库表格载入 dataset，仅允许 SELECT。"""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from ragbase.agent.types import ToolResult

# 对照官方 validateDataAnalysisSQL：仅 SELECT、单语句、禁 CTE/危险函数、只许 dataset 表
_FORBIDDEN_KW = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|ATTACH|DETACH|REPLACE|PRAGMA|"
    r"VACUUM|COPY|EXPORT|IMPORT|CALL|EXECUTE|GRANT|REVOKE)\b",
    re.I,
)
_SET_OPS = re.compile(r"\b(UNION|INTERSECT|EXCEPT)\b", re.I)
_CTE = re.compile(r"\bWITH\b", re.I)
_FROM_TABLE = re.compile(
    r"""\b(?:FROM|JOIN)\s+("?[A-Za-z_][\w$]*"?|'[^']+')""",
    re.I,
)
_DANGEROUS_FUNCS = (
    "read_text",
    "read_blob",
    "read_csv",
    "read_csv_auto",
    "read_parquet",
    "read_json",
    "read_json_auto",
    "read_ndjson",
    "read_ndjson_auto",
    "read_json_objects",
    "read_xlsx",
    "sniff_csv",
    "glob",
    "st_read",
    "st_read_meta",
    "pg_read_file",
    "pg_read_binary_file",
    "lo_import",
    "lo_export",
)
_SAFE_CAST_TYPES = frozenset(
    {
        "smallint",
        "integer",
        "bigint",
        "real",
        "double",
        "double precision",
        "decimal",
        "numeric",
        "boolean",
        "char",
        "varchar",
        "text",
        "date",
        "time",
        "time with time zone",
        "timestamp",
        "timestamp with time zone",
        "interval",
        "int",
        "int2",
        "int4",
        "int8",
        "float",
        "float4",
        "float8",
        "pg_catalog.int4",
        "pg_catalog.text",
        "pg_catalog.date",
    }
)
_CAST_AS = re.compile(r"\bCAST\s*\(\s*.+?\s+AS\s+([^\)]+)\)", re.I | re.S)
_CAST_COLON = re.compile(r"::\s*(\"?[\w.]+\"?(?:\s*\([^)]*\))?)", re.I)
_PHYSICAL_TABLE = "_physical"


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
    """物理表 `_physical` + 临时视图 `dataset`（对照 executeSingleQuery）。"""
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    if not rows:
        con.execute(f'CREATE TABLE "{_PHYSICAL_TABLE}" (empty TEXT)')
    else:
        cols = list(rows[0].keys())
        col_sql = ", ".join(f'"{c}" TEXT' for c in cols)
        con.execute(f'CREATE TABLE "{_PHYSICAL_TABLE}" ({col_sql})')
        placeholders = ", ".join("?" for _ in cols)
        con.executemany(
            f'INSERT INTO "{_PHYSICAL_TABLE}" VALUES ({placeholders})',
            [[("" if row.get(c) is None else str(row.get(c))) for c in cols] for row in rows],
        )
    con.execute(
        f'CREATE TEMP VIEW dataset AS SELECT * FROM "{_PHYSICAL_TABLE}"'
    )
    return con


def _connect_dataset(rows: list[dict[str, Any]]):
    """优先 duckdb（可选），其次 pandas，最后纯 sqlite；均暴露临时视图 dataset。"""
    try:
        import duckdb  # type: ignore
        import pandas as pd

        con = duckdb.connect(database=":memory:")
        con.register(_PHYSICAL_TABLE, pd.DataFrame(rows or [{"empty": None}]))
        con.execute(
            f'CREATE OR REPLACE TEMPORARY VIEW dataset AS SELECT * FROM "{_PHYSICAL_TABLE}"'
        )
        return con, "duckdb"
    except Exception:
        pass

    try:
        import pandas as pd

        con = sqlite3.connect(":memory:")
        pd.DataFrame(rows or [{"empty": None}]).to_sql(
            _PHYSICAL_TABLE, con, index=False, if_exists="replace"
        )
        con.execute(
            f'CREATE TEMP VIEW dataset AS SELECT * FROM "{_PHYSICAL_TABLE}"'
        )
        return con, "pandas+sqlite"
    except Exception:
        pass

    return _sqlite_dataset(rows), "sqlite"


def _drop_dataset_view(con: Any, engine: str) -> None:
    try:
        if engine == "duckdb":
            con.execute("DROP VIEW IF EXISTS dataset")
        else:
            con.execute("DROP VIEW IF EXISTS dataset")
    except Exception:
        pass


def _normalize_table_name(raw: str) -> str:
    name = (raw or "").strip()
    if len(name) >= 2 and name[0] == name[-1] and name[0] in "\"'":
        name = name[1:-1]
    return name.lower()


def _normalize_cast_type(raw: str) -> str:
    typ = (raw or "").strip().strip('"').strip("'").lower()
    typ = re.sub(r"\s+", " ", typ)
    # DECIMAL(12,2) / CHAR(5) → 基名
    base = re.split(r"\s*\(", typ, maxsplit=1)[0].strip()
    return base


def _validate_cast_types(text: str) -> None:
    for match in list(_CAST_AS.finditer(text)) + list(_CAST_COLON.finditer(text)):
        typ_raw = match.group(1)
        # 类型名带引号（含分段引号）一律拒绝，对照官方 Cast 白名单
        if '"' in typ_raw or "'" in typ_raw:
            raise ValueError(f"cast type '{typ_raw.strip()}' is not allowed")
        # 类型修饰符里夹危险函数
        for fn in _DANGEROUS_FUNCS:
            if re.search(rf"\b{re.escape(fn)}\s*\(", typ_raw, re.I):
                raise ValueError(f"function '{fn}' is not allowed")
        base = _normalize_cast_type(typ_raw)
        if base not in _SAFE_CAST_TYPES:
            raise ValueError(f"cast type '{typ_raw.strip()}' is not allowed")


def _validate_select(sql: str, *, allowed_tables: set[str] | None = None) -> str:
    """对照官方 WithSelectOnly + SingleStatement + NoDangerousFunctions + AllowedTables。"""
    text = (sql or "").strip()
    if not text:
        raise ValueError("sql required")
    if text.endswith(";"):
        text = text[:-1].rstrip()
    if ";" in text:
        raise ValueError("only a single SELECT statement is allowed")
    lowered = text.lstrip().lower()
    if not lowered.startswith("select"):
        raise ValueError(
            "DuckDB tool only supports read-only SELECT queries. "
            "Modification operations and configuration statements are not allowed."
        )
    if _CTE.search(text):
        raise ValueError("WITH clause (CTEs) is not allowed")
    if _SET_OPS.search(text):
        raise ValueError("compound queries (UNION/INTERSECT/EXCEPT) are not allowed")
    if _FORBIDDEN_KW.search(text):
        raise ValueError("only SELECT queries are allowed")
    for fn in _DANGEROUS_FUNCS:
        if re.search(rf"\b{re.escape(fn)}\s*\(", text, re.I):
            raise ValueError(f"function '{fn}' is not allowed")
    _validate_cast_types(text)
    allowed = {t.lower() for t in (allowed_tables or {"dataset", _PHYSICAL_TABLE})}
    for match in _FROM_TABLE.finditer(text):
        table = _normalize_table_name(match.group(1))
        if not table or table in allowed:
            continue
        raise ValueError(
            'SQL validation failed: table not allowed. The selected document is exposed '
            'as the single table "dataset"; write the query against that table name and '
            "pass the document only through knowledge_id"
        )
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
            _drop_dataset_view(con, engine)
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
