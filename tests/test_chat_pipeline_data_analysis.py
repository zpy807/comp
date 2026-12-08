"""对照 DATA_ANALYSIS：表格识别、计划解析、SQL 结果并入、失败提示。"""

from __future__ import annotations

import json
from pathlib import Path

from ragbase.chat_pipeline.data_analysis import (
    MATCH_TYPE_DATA_ANALYSIS,
    PluginDataAnalysis,
    filter_out_table_chunks,
    is_data_file,
    parse_data_analysis_plan,
    run_data_analysis,
)
from ragbase.chat_pipeline.into_chat import PluginIntoChatMessage, append_data_analysis_failure_note
from ragbase.chat_pipeline.manager import EventManager
from ragbase.chat_pipeline.runner import assemble_pipeline, _build_manager
from ragbase.chat_pipeline.types import ChatManage, EventType
from ragbase.services.util import new_id
from ragbase.store.db import RagbaseKnowledge, RagbaseKnowledgeBase, make_ragbase_session_factory


def test_is_data_file():
    assert is_data_file("a.CSV")
    assert is_data_file("b.xlsx")
    assert is_data_file("c.xls")
    assert not is_data_file("d.pdf")


def test_filter_out_table_chunks():
    rows = [
        {"id": "1", "chunk_type": "text"},
        {"id": "2", "chunk_type": "table_column"},
        {"id": "3", "chunk_type": "table_summary"},
        {"id": "4", "chunk_type": "text"},
    ]
    out = filter_out_table_chunks(rows)
    assert [r["id"] for r in out] == ["1", "4"]


def test_parse_data_analysis_plan_tolerates_prose():
    raw = (
        '说明一下\n{"foo":1}\n'
        '最终：{"needs_analysis": true, "sql": "SELECT COUNT(*) FROM dataset"}'
    )
    plan = parse_data_analysis_plan(raw)
    assert plan["needs_analysis"] is True
    assert "COUNT" in plan["sql"]


def test_parse_plan_not_needed():
    plan = parse_data_analysis_plan('{"needs_analysis": false, "sql": ""}')
    assert plan["needs_analysis"] is False


def test_assemble_pipeline_inserts_data_analysis():
    chat = ChatManage(
        knowledge_base_ids=["kb"],
        query="q",
        data_analysis_enabled=True,
    )
    stages = assemble_pipeline(chat)
    assert EventType.DATA_ANALYSIS in stages
    assert stages.index(EventType.FILTER_TOP_K) < stages.index(EventType.DATA_ANALYSIS)
    assert stages.index(EventType.DATA_ANALYSIS) < stages.index(EventType.INTO_CHAT_MESSAGE)


def test_build_manager_registers_data_analysis():
    mgr = _build_manager()
    names = [type(p).__name__ for p in mgr._listeners[EventType.DATA_ANALYSIS]]
    assert "PluginDataAnalysis" in names


def test_run_data_analysis_executes_sql():
    rows = [{"name": "a", "n": "1"}, {"name": "b", "n": "2"}]

    def chat_fn(messages):
        _ = messages
        return json.dumps(
            {
                "needs_analysis": True,
                "sql": 'SELECT COUNT(*) AS c FROM dataset',
            }
        )

    result = run_data_analysis(
        chat_fn=chat_fn, knowledge_id="k1", query="有多少行", rows=rows
    )
    assert result is not None
    assert result["success"] is True
    payload = json.loads(result["output"])
    assert payload["rows"]


def test_run_data_analysis_not_needed():
    def chat_fn(messages):
        _ = messages
        return json.dumps({"needs_analysis": False, "sql": ""})

    assert (
        run_data_analysis(
            chat_fn=chat_fn,
            knowledge_id="k1",
            query="你好",
            rows=[{"a": "1"}],
        )
        is None
    )


def test_plugin_appends_analysis_hit(tmp_path: Path):
    csv_path = tmp_path / "sales.csv"
    csv_path.write_text("name,amount\nfoo,10\nbar,20\n", encoding="utf-8")
    SessionLocal = make_ragbase_session_factory(
        f"sqlite:///{(tmp_path / 'da.db').as_posix()}"
    )
    with SessionLocal() as session:
        kb_id = new_id()
        kid = new_id()
        session.add(RagbaseKnowledgeBase(id=kb_id, name="kb", type="document", tenant_id=1))
        session.add(
            RagbaseKnowledge(
                id=kid,
                knowledge_base_id=kb_id,
                title="sales",
                file_name="sales.csv",
                file_path=str(csv_path),
                source="local",
                channel="web",
                tenant_id=1,
            )
        )
        session.commit()

        import ragbase.chat_pipeline.data_analysis as da_mod

        orig = da_mod.run_data_analysis

        def fake_run(**kwargs):
            _ = kwargs
            return {
                "success": True,
                "output": '{"rows":[{"c":2}]}',
                "error": "",
            }

        da_mod.run_data_analysis = fake_run  # type: ignore[assignment]
        try:
            mgr = EventManager()
            mgr.register(PluginDataAnalysis())
            chat = ChatManage(
                query="合计多少",
                knowledge_base_ids=[kb_id],
                data_analysis_enabled=True,
                merge_result=[
                    {
                        "id": "h1",
                        "knowledge_id": kid,
                        "knowledge_filename": "sales.csv",
                        "content": "name amount",
                        "chunk_type": "text",
                    },
                    {
                        "id": "h2",
                        "knowledge_id": kid,
                        "knowledge_filename": "sales.csv",
                        "content": "col meta",
                        "chunk_type": "table_column",
                    },
                ],
            )
            err = mgr.trigger(EventType.DATA_ANALYSIS, chat, session=session)
            assert err is None
            # table_column 被滤掉
            assert all(r.get("chunk_type") != "table_column" for r in chat.merge_result)
            analysis = [r for r in chat.merge_result if r.get("id", "").startswith("analysis_")]
            assert len(analysis) == 1
            assert analysis[0]["match_type"] == MATCH_TYPE_DATA_ANALYSIS
            assert analysis[0]["score"] == 1.0
        finally:
            da_mod.run_data_analysis = orig


def test_plugin_records_load_failure(tmp_path: Path):
    SessionLocal = make_ragbase_session_factory(
        f"sqlite:///{(tmp_path / 'da2.db').as_posix()}"
    )
    with SessionLocal() as session:
        kb_id = new_id()
        kid = new_id()
        session.add(RagbaseKnowledgeBase(id=kb_id, name="kb", type="document", tenant_id=1))
        session.add(
            RagbaseKnowledge(
                id=kid,
                knowledge_base_id=kb_id,
                title="missing",
                file_name="gone.csv",
                file_path=str(tmp_path / "no-such.csv"),
                source="local",
                channel="web",
                tenant_id=1,
            )
        )
        session.commit()
        mgr = EventManager()
        mgr.register(PluginDataAnalysis())
        chat = ChatManage(
            query="q",
            merge_result=[
                {
                    "id": "h1",
                    "knowledge_id": kid,
                    "knowledge_filename": "gone.csv",
                    "content": "x",
                    "chunk_type": "text",
                }
            ],
        )
        err = mgr.trigger(EventType.DATA_ANALYSIS, chat, session=session)
        assert err is None
        assert chat.data_analysis_failure is not None
        assert "failed to load" in chat.data_analysis_failure["reason"]


def test_failure_note_in_into_chat():
    note = append_data_analysis_failure_note(
        "问题：合计？",
        {"file_name": "sales.csv", "reason": "SQL query planning or execution failed"},
    )
    assert "Data Analysis Notice" in note
    assert "sales.csv" in note

    chat = ChatManage(
        query="合计？",
        merge_result=[{"id": "1", "content": "x", "knowledge_title": "t"}],
        data_analysis_failure={
            "file_name": "sales.csv",
            "reason": "SQL query planning or execution failed",
        },
    )
    PluginIntoChatMessage().on_event("into_chat_message", chat, lambda: None)
    assert "Data Analysis Notice" in chat.user_content
    assert "Data Analysis Notice" in chat.chat_messages[-1]["content"]
